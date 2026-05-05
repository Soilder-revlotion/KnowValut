from fastapi import FastAPI, Request, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import uvicorn
import os
import re
import unicodedata
import shutil
import json
import zipfile
import time
from datetime import datetime

from database import init_db, get_db, VAULT_DIR

app = FastAPI(title="KnowVault", version="0.1.0")

app.mount("/static", StaticFiles(directory="static"), name="static")

templates = Jinja2Templates(directory="templates")


# 启动时初始化数据库
@app.on_event("startup")
async def startup():
    init_db()


def slugify(text: str) -> str:
    """将标题转换为安全的文件夹名"""
    text = unicodedata.normalize('NFKC', text)
    text = re.sub(r'[^\w\s-]', '', text).strip()
    text = re.sub(r'[-\s]+', '-', text)
    return text.lower()[:50] or "untitled"


# ========== 页面路由 ==========

def get_theme(request: Request) -> str:
    theme = request.cookies.get('kv-theme', 'light')
    return theme if theme in ('light', 'dark') else 'light'


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"theme": get_theme(request)})


@app.get("/notes", response_class=HTMLResponse)
async def note_list(request: Request):
    return templates.TemplateResponse(request, "note_list.html", {"theme": get_theme(request)})


@app.get("/tags", response_class=HTMLResponse)
async def tags_page(request: Request):
    return templates.TemplateResponse(request, "tags.html", {"theme": get_theme(request)})


@app.get("/stats", response_class=HTMLResponse)
async def stats_page(request: Request):
    return templates.TemplateResponse(request, "stats.html", {"theme": get_theme(request)})


@app.get("/templates", response_class=HTMLResponse)
async def templates_page(request: Request):
    return templates.TemplateResponse(request, "templates.html", {"theme": get_theme(request)})


@app.get("/notes/new", response_class=HTMLResponse)
async def note_new(request: Request):
    return templates.TemplateResponse(request, "note_edit.html", {"note_id": None, "theme": get_theme(request)})


@app.get("/notes/{note_id}", response_class=HTMLResponse)
async def note_detail(request: Request, note_id: str):
    return templates.TemplateResponse(request, "note_detail.html", {"note_id": note_id, "theme": get_theme(request)})


@app.get("/notes/{note_id}/edit", response_class=HTMLResponse)
async def note_edit_page(request: Request, note_id: str):
    return templates.TemplateResponse(request, "note_edit.html", {"note_id": note_id, "theme": get_theme(request)})


# ========== API 路由 ==========

class NoteCreate(BaseModel):
    title: str
    content: str
    category: str = 'other'
    tags: list[str] = []


class TagUpdate(BaseModel):
    tags: list[str]


class FolderCreate(BaseModel):
    name: str
    icon: str = '📁'


@app.post("/api/notes")
async def create_note(note: NoteCreate):
    if not note.title.strip():
        raise HTTPException(status_code=400, detail="标题不能为空")
    if not note.content.strip():
        raise HTTPException(status_code=400, detail="内容不能为空")

    now = int(datetime.now().timestamp())
    folder_name = f"{slugify(note.title)}-{now}"
    note_id = folder_name
    content_preview = note.content.strip()[:200].replace('\n', ' ')
    category = note.category.strip() if note.category else 'other'

    # 1. 写入数据库
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO notes (id, title, folder_name, content_preview, category, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (note_id, note.title.strip(), folder_name, content_preview, category, now, now))

        # 插入 FTS5 索引
        cursor.execute("""
            INSERT INTO fts_notes (rowid, title, content)
            VALUES (?, ?, ?)
        """, (cursor.lastrowid, note.title.strip(), note.content.strip()))

        # 处理标签
        if note.tags:
            for tag_name in note.tags:
                tag_name = tag_name.strip()
                if not tag_name:
                    continue
                cursor.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
                cursor.execute("SELECT id FROM tags WHERE name = ?", (tag_name,))
                tag_row = cursor.fetchone()
                if tag_row:
                    cursor.execute("INSERT OR IGNORE INTO note_tags (note_id, tag_id) VALUES (?, ?)", (note_id, tag_row["id"]))

        # 解析双向链接 [[笔记标题]]
        wiki_links = re.findall(r'\[\[(.+?)\]\]', note.content.strip())
        seen = set()
        for link_title in wiki_links:
            link_title = link_title.strip()
            if not link_title or link_title == note.title.strip():
                continue
            if link_title in seen:
                continue
            seen.add(link_title)
            # 查找目标笔记（精确匹配标题）
            cursor.execute("SELECT id FROM notes WHERE title = ?", (link_title,))
            target_row = cursor.fetchone()
            if target_row:
                cursor.execute("""
                    INSERT OR IGNORE INTO links (source_note_id, target_note_id)
                    VALUES (?, ?)
                """, (note_id, target_row["id"]))

        conn.commit()
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"数据库错误: {str(e)}")
    finally:
        conn.close()

    # 2. 创建文件夹和写入 .md 文件
    note_dir = os.path.join(VAULT_DIR, folder_name)
    os.makedirs(note_dir, exist_ok=True)
    os.makedirs(os.path.join(note_dir, "assets"), exist_ok=True)

    md_path = os.path.join(note_dir, "note.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {note.title.strip()}\n\n")
        f.write(note.content.strip())
        f.write("\n")

    return {
        "id": note_id,
        "title": note.title.strip(),
        "folder_name": folder_name,
        "category": category,
        "tags": [t.strip() for t in note.tags if t.strip()],
        "message": "笔记创建成功"
    }


def _get_note_tags(conn, note_id: str) -> list[str]:
    cursor = conn.cursor()
    cursor.execute("""
        SELECT t.name FROM tags t
        JOIN note_tags nt ON t.id = nt.tag_id
        WHERE nt.note_id = ?
        ORDER BY t.name
    """, (note_id,))
    return [row["name"] for row in cursor.fetchall()]


@app.get("/api/notes")
async def list_notes(q: str = "", tag: str = "", star: str = "", folder: str = ""):
    conn = get_db()
    cursor = conn.cursor()

    if tag.strip():
        cursor.execute("""
            SELECT n.id, n.title, n.folder_name, n.content_preview, n.category, n.created_at, n.updated_at, n.is_star
            FROM notes n
            JOIN note_tags nt ON n.id = nt.note_id
            JOIN tags t ON nt.tag_id = t.id
            WHERE t.name = ?
            ORDER BY n.is_star DESC, n.updated_at DESC
        """, (tag.strip(),))
    elif star == "1":
        cursor.execute("""
            SELECT id, title, folder_name, content_preview, category, created_at, updated_at, is_star
            FROM notes WHERE is_star = 1 ORDER BY updated_at DESC
        """)
    elif folder.strip():
        # 按文件夹名筛选（folder_name 包含文件夹名）
        cursor.execute("""
            SELECT id, title, folder_name, content_preview, category, created_at, updated_at, is_star
            FROM notes WHERE folder_name LIKE ?
            ORDER BY is_star DESC, updated_at DESC
        """, ('%' + folder.strip() + '%',))
    elif q.strip():
        # FTS5 全文搜索（子查询方式避免JOIN列名问题）
        cursor.execute("""
            SELECT id, title, folder_name, content_preview, category, created_at, updated_at, is_star
            FROM notes
            WHERE rowid IN (
                SELECT rowid FROM fts_notes WHERE fts_notes MATCH ?
            )
            ORDER BY is_star DESC, updated_at DESC
        """, (q.strip(),))
    else:
        cursor.execute("""
            SELECT id, title, folder_name, content_preview, category, created_at, updated_at, is_star
            FROM notes ORDER BY is_star DESC, updated_at DESC
        """)

    rows = cursor.fetchall()

    notes = []
    for row in rows:
        notes.append({
            "id": row["id"],
            "title": row["title"],
            "folder_name": row["folder_name"],
            "content_preview": row["content_preview"],
            "category": row["category"],
            "is_star": row["is_star"],
            "tags": _get_note_tags(conn, row["id"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"]
        })
    conn.close()
    return {"notes": notes, "query": q.strip(), "tag": tag.strip(), "star": star, "folder": folder}


@app.get("/api/notes/{note_id}")
async def get_note(note_id: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM notes WHERE id = ?", (note_id,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    # 读取 Markdown 文件内容
    md_path = os.path.join(VAULT_DIR, row["folder_name"], "note.md")
    content = ""
    if os.path.exists(md_path):
        with open(md_path, "r", encoding="utf-8") as f:
            content = f.read()

    tags = _get_note_tags(conn, note_id)

    # 出链（此笔记链接到哪些笔记）
    cursor.execute("""
        SELECT n.id, n.title FROM notes n
        JOIN links l ON n.id = l.target_note_id
        WHERE l.source_note_id = ?
    """, (note_id,))
    links = [{"id": r["id"], "title": r["title"]} for r in cursor.fetchall()]

    # 入链（哪些笔记链接到此笔记）
    cursor.execute("""
        SELECT n.id, n.title FROM notes n
        JOIN links l ON n.id = l.source_note_id
        WHERE l.target_note_id = ?
    """, (note_id,))
    backlinks = [{"id": r["id"], "title": r["title"]} for r in cursor.fetchall()]

    conn.close()

    return {
        "id": row["id"],
        "title": row["title"],
        "folder_name": row["folder_name"],
        "content": content,
        "category": row["category"],
        "is_star": row["is_star"],
        "tags": tags,
        "links": links,
        "backlinks": backlinks,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"]
    }


@app.put("/api/notes/{note_id}")
async def update_note(note_id: str, note: NoteCreate):
    if not note.title.strip():
        raise HTTPException(status_code=400, detail="标题不能为空")
    if not note.content.strip():
        raise HTTPException(status_code=400, detail="内容不能为空")

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, folder_name FROM notes WHERE id = ?", (note_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    now = int(datetime.now().timestamp())
    folder_name = row["folder_name"]
    content_preview = note.content.strip()[:200].replace('\n', ' ')
    category = note.category.strip() if note.category else 'other'

    try:
        # 更新笔记
        cursor.execute("""
            UPDATE notes SET title = ?, content_preview = ?, category = ?, updated_at = ?
            WHERE id = ?
        """, (note.title.strip(), content_preview, category, now, note_id))

        # 更新 FTS5
        cursor.execute("SELECT rowid FROM notes WHERE id = ?", (note_id,))
        rowid_row = cursor.fetchone()
        if rowid_row:
            cursor.execute("DELETE FROM fts_notes WHERE rowid = ?", (rowid_row["rowid"],))
            cursor.execute("INSERT INTO fts_notes (rowid, title, content) VALUES (?, ?, ?)",
                         (rowid_row["rowid"], note.title.strip(), note.content.strip()))

        # 更新标签
        cursor.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
        if note.tags:
            for tag_name in note.tags:
                tag_name = tag_name.strip()
                if not tag_name:
                    continue
                cursor.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
                cursor.execute("SELECT id FROM tags WHERE name = ?", (tag_name,))
                tag_row = cursor.fetchone()
                if tag_row:
                    cursor.execute("INSERT OR IGNORE INTO note_tags (note_id, tag_id) VALUES (?, ?)", (note_id, tag_row["id"]))

        # 更新双向链接
        cursor.execute("DELETE FROM links WHERE source_note_id = ?", (note_id,))
        wiki_links = re.findall(r'\[\[(.+?)\]\]', note.content.strip())
        seen = set()
        for link_title in wiki_links:
            link_title = link_title.strip()
            if not link_title or link_title == note.title.strip():
                continue
            if link_title in seen:
                continue
            seen.add(link_title)
            cursor.execute("SELECT id FROM notes WHERE title = ?", (link_title,))
            target_row = cursor.fetchone()
            if target_row:
                cursor.execute("INSERT OR IGNORE INTO links (source_note_id, target_note_id) VALUES (?, ?)",
                             (note_id, target_row["id"]))

        conn.commit()
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"数据库错误: {str(e)}")
    finally:
        conn.close()

    # 更新 Markdown 文件
    md_path = os.path.join(VAULT_DIR, folder_name, "note.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# {note.title.strip()}\n\n")
        f.write(note.content.strip())
        f.write("\n")

    return {
        "id": note_id,
        "title": note.title.strip(),
        "folder_name": folder_name,
        "category": category,
        "tags": [t.strip() for t in note.tags if t.strip()],
        "message": "笔记更新成功"
    }


@app.get("/api/note-titles")
async def list_note_titles():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, title FROM notes ORDER BY updated_at DESC")
    rows = cursor.fetchall()
    conn.close()
    return {"titles": [{"id": row["id"], "title": row["title"]} for row in rows]}


@app.get("/api/tags")
async def list_tags():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT t.id, t.name, COUNT(nt.note_id) as count
        FROM tags t
        LEFT JOIN note_tags nt ON t.id = nt.tag_id
        GROUP BY t.id
        ORDER BY count DESC, t.name
    """)
    rows = cursor.fetchall()
    conn.close()
    return {"tags": [{"id": row["id"], "name": row["name"], "count": row["count"]} for row in rows]}


@app.get("/api/notes/{note_id}/tags")
async def get_note_tags_api(note_id: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM notes WHERE id = ?", (note_id,))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")
    tags = _get_note_tags(conn, note_id)
    conn.close()
    return {"tags": tags}


@app.post("/api/notes/{note_id}/tags")
async def set_note_tags(note_id: str, data: TagUpdate):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM notes WHERE id = ?", (note_id,))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    # 删除现有标签关联
    cursor.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))

    # 插入新标签
    for tag_name in data.tags:
        tag_name = tag_name.strip()
        if not tag_name:
            continue
        cursor.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
        cursor.execute("SELECT id FROM tags WHERE name = ?", (tag_name,))
        tag_row = cursor.fetchone()
        if tag_row:
            cursor.execute("INSERT OR IGNORE INTO note_tags (note_id, tag_id) VALUES (?, ?)", (note_id, tag_row["id"]))

    conn.commit()
    tags = _get_note_tags(conn, note_id)
    conn.close()
    return {"tags": tags}


@app.post("/api/notes/{note_id}/star")
async def toggle_star(note_id: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, is_star FROM notes WHERE id = ?", (note_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")
    new_star = 0 if row["is_star"] else 1
    cursor.execute("UPDATE notes SET is_star = ? WHERE id = ?", (new_star, note_id))
    conn.commit()
    conn.close()
    return {"is_star": new_star}


@app.delete("/api/notes/{note_id}/tags/{tag_name}")
async def remove_note_tag(note_id: str, tag_name: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM notes WHERE id = ?", (note_id,))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    cursor.execute("""
        DELETE FROM note_tags
        WHERE note_id = ? AND tag_id = (SELECT id FROM tags WHERE name = ?)
    """, (note_id, tag_name))
    conn.commit()
    tags = _get_note_tags(conn, note_id)
    conn.close()
    return {"tags": tags}


@app.delete("/api/notes/{note_id}")
async def delete_note(note_id: str):
    conn = get_db()
    cursor = conn.cursor()

    # 获取笔记信息
    cursor.execute("SELECT rowid, * FROM notes WHERE id = ?", (note_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    # 删除 FTS5 索引（contentless表使用特殊删除语法）
    cursor.execute("INSERT INTO fts_notes(fts_notes, rowid, title, content) VALUES('delete', ?, '', '')", (row["rowid"],))

    # 删除数据库记录（关联表会级联删除）
    cursor.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    conn.commit()
    conn.close()

    # 删除文件夹
    note_dir = os.path.join(VAULT_DIR, row["folder_name"])
    if os.path.exists(note_dir):
        import shutil
        shutil.rmtree(note_dir)

    return {"message": "笔记已删除"}


@app.patch("/api/notes/{note_id}/category")
async def update_category(note_id: str, category: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM notes WHERE id = ?", (note_id,))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="笔记不存在")

    cursor.execute("UPDATE notes SET category = ? WHERE id = ?", (category.strip(), note_id))
    conn.commit()
    conn.close()
    return {"message": "分类已更新", "category": category.strip()}


@app.post("/api/upload/{note_id}")
async def upload_image(note_id: str, file: UploadFile = File(...)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT folder_name FROM notes WHERE id = ?", (note_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="笔记不存在")

    folder_name = row["folder_name"]
    assets_dir = os.path.join(VAULT_DIR, folder_name, "assets")
    os.makedirs(assets_dir, exist_ok=True)

    # 生成安全文件名
    original_name = file.filename or "image"
    ext = os.path.splitext(original_name)[1].lower()
    if ext not in ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.bmp']:
        ext = '.png'
    safe_name = f"img-{int(datetime.now().timestamp())}{ext}"
    file_path = os.path.join(assets_dir, safe_name)

    # 保存文件
    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    return {
        "filename": safe_name,
        "url": f"/static/vault/{folder_name}/assets/{safe_name}",
        "markdown": f"![{original_name}](assets/{safe_name})"
    }


# 挂载 vault 下的 assets 为静态文件
@app.on_event("startup")
async def mount_vault_assets():
    """动态挂载 vault 目录下的 assets 文件夹"""
    pass  # 通过 StaticFiles 动态路由处理


@app.get("/static/vault/{path:path}")
async def vault_static(request: Request, path: str):
    """提供 vault 目录下的静态文件访问"""
    file_path = os.path.join(VAULT_DIR, path)
    if os.path.exists(file_path) and os.path.isfile(file_path):
        from fastapi.responses import FileResponse
        return FileResponse(file_path)
    raise HTTPException(status_code=404, detail="文件不存在")


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": "KnowVault"}



# ========== 模板 API ==========


class TemplateCreate(BaseModel):
    name: str
    icon: str = '📝'
    content: str = ''


class TemplateUpdate(BaseModel):
    name: str | None = None
    icon: str | None = None
    content: str | None = None



@app.get("/api/templates")
async def list_templates():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, icon, content, is_system, created_at FROM templates ORDER BY is_system DESC, created_at ASC")
    rows = cursor.fetchall()
    conn.close()
    return {
        "templates": [
            {
                "id": row["id"],
                "name": row["name"],
                "icon": row["icon"],
                "content": row["content"],
                "is_system": bool(row["is_system"]),
                "created_at": row["created_at"]
            }
            for row in rows
        ]
    }



@app.post("/api/templates")
async def create_template(tpl: TemplateCreate):
    if not tpl.name.strip():
        raise HTTPException(status_code=400, detail="模板名称不能为空")
    conn = get_db()
    cursor = conn.cursor()
    now = int(datetime.now().timestamp())
    cursor.execute(
        "INSERT INTO templates (name, icon, content, is_system, created_at) VALUES (?, ?, ?, 0, ?)",
        (tpl.name.strip(), tpl.icon, tpl.content or '', now)
    )
    tpl_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return {"id": tpl_id, "name": tpl.name.strip(), "message": "模板创建成功"}


@app.put("/api/templates/{tpl_id}")
async def update_template(tpl_id: int, tpl: TemplateUpdate):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT is_system FROM templates WHERE id = ?", (tpl_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="模板不存在")
    if row["is_system"]:
        conn.close()
        raise HTTPException(status_code=403, detail="系统模板不可修改")
    updates = []
    params = []
    if tpl.name is not None:
        updates.append("name = ?")
        params.append(tpl.name.strip())
    if tpl.icon is not None:
        updates.append("icon = ?")
        params.append(tpl.icon)
    if tpl.content is not None:
        updates.append("content = ?")
        params.append(tpl.content)
    if updates:
        params.append(tpl_id)
        cursor.execute(f"UPDATE templates SET {', '.join(updates)} WHERE id = ?", params)
        conn.commit()
    conn.close()
    return {"message": "模板更新成功"}




@app.delete("/api/templates/{tpl_id}")
async def delete_template(tpl_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT is_system FROM templates WHERE id = ?", (tpl_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="模板不存在")
    if row["is_system"]:
        conn.close()
        raise HTTPException(status_code=403, detail="系统模板不可删除")
    cursor.execute("DELETE FROM templates WHERE id = ?", (tpl_id,))
    conn.commit()
    conn.close()
    return {"message": "模板已删除"}


# ========== 笔记统计 ==========
@app.get("/api/stats")
async def get_stats():
    conn = get_db()
    cursor = conn.cursor()

    # 总笔记数
    cursor.execute("SELECT COUNT(*) as total FROM notes")
    total = cursor.fetchone()["total"]

    # 各分类数量
    cursor.execute("SELECT category, COUNT(*) as count FROM notes GROUP BY category ORDER BY count DESC")
    categories = [{"name": r["category"], "count": r["count"]} for r in cursor.fetchall()]

    # 标签数量
    cursor.execute("SELECT COUNT(*) as count FROM tags")
    tag_count = cursor.fetchone()["count"]

    # 链接总数（出链）
    cursor.execute("SELECT COUNT(*) as count FROM links")
    link_count = cursor.fetchone()["count"]

    # 最近7天新建笔记数
    import time
    week_ago = int(time.time()) - 7 * 86400
    cursor.execute("SELECT COUNT(*) as count FROM notes WHERE created_at > ?", (week_ago,))
    week_new = cursor.fetchone()["count"]

    conn.close()

    return {
        "total": total,
        "categories": categories,
        "tagCount": tag_count,
        "linkCount": link_count,
        "weekNew": week_new
    }


# 导出笔记（单条或全部）
@app.get("/api/export")
async def export_notes(ids: str = "", fmt: str = "json"):
    """导出笔记，支持单个或批量导出
    ids: 逗号分隔的笔记ID，空表示全部
    fmt: json 或 markdown
    """
    conn = get_db()
    cursor = conn.cursor()

    if ids.strip():
        id_list = [id.strip() for id in ids.split(",") if id.strip()]
        placeholders = ",".join(["?" for _ in id_list])
        cursor.execute(f"SELECT * FROM notes WHERE id IN ({placeholders})", id_list)
    else:
        cursor.execute("SELECT * FROM notes ORDER BY updated_at DESC")

    rows = cursor.fetchall()
    conn.close()

    if fmt == "markdown":
        # 导出为 Markdown 文件列表
        notes_data = []
        for row in rows:
            md_path = os.path.join(VAULT_DIR, row["folder_name"], "note.md")
            content = ""
            if os.path.exists(md_path):
                with open(md_path, "r", encoding="utf-8") as f:
                    content = f.read()
            notes_data.append({
                "title": row["title"],
                "content": content,
                "category": row["category"],
                "id": row["id"]
            })
        return JSONResponse({
            "format": "markdown",
            "notes": notes_data
        })
    else:
        # 导出为 JSON
        notes_data = []
        for row in rows:
            md_path = os.path.join(VAULT_DIR, row["folder_name"], "note.md")
            content = ""
            if os.path.exists(md_path):
                with open(md_path, "r", encoding="utf-8") as f:
                    content = f.read()
            # 获取标签
            cursor2 = get_db().cursor()
            cursor2.execute("""
                SELECT t.name FROM tags t
                JOIN note_tags nt ON t.id = nt.tag_id
                WHERE nt.note_id = ?
            """, (row["id"],))
            tags = [r["name"] for r in cursor2.fetchall()]
            get_db().close()

            notes_data.append({
                "id": row["id"],
                "title": row["title"],
                "content": content,
                "category": row["category"],
                "tags": tags,
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"]
            })
        return JSONResponse({
            "format": "json",
            "exportedAt": datetime.now().isoformat(),
            "total": len(notes_data),
            "notes": notes_data
        })
# ========== 备份与恢复 ==========
BACKUP_DIR = os.path.join(os.path.dirname(__file__), "backups")

@app.get("/api/backup")
async def create_backup():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    name = f"knowvault_backup_{ts}"
    path = os.path.join(BACKUP_DIR, name)
    os.makedirs(path, exist_ok=True)
    shutil.copy2(os.path.join(os.path.dirname(__file__), "data", "notes.db"), os.path.join(path, "notes.db"))
    vs = os.path.join(os.path.dirname(__file__), "data", "vault")
    if os.path.exists(vs):
        shutil.copytree(vs, os.path.join(path, "vault"))
    with open(os.path.join(path, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"version": "1.0", "created_at": datetime.now().isoformat()}, f, indent=2)
    return {"message": "备份创建成功", "name": name}


@app.get("/api/backup/list")
async def list_backups():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bl = []
    for n in sorted(os.listdir(BACKUP_DIR)):
        p = os.path.join(BACKUP_DIR, n)
        if os.path.isdir(p):
            mp = os.path.join(p, "manifest.json")
            ct = "未知"
            if os.path.exists(mp):
                with open(mp, "r", encoding="utf-8") as f:
                    ct = json.load(f).get("created_at", "未知")
            bl.append({"name": n, "created_at": ct})
    return {"backups": bl}


@app.get("/api/backup/download/{name}")
async def download_backup(name: str):
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(p):
        raise HTTPException(status_code=404, detail="备份不存在")
    zp = os.path.join(BACKUP_DIR, f"{name}.zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
        for r, ds, fs in os.walk(p):
            for f in fs:
                fp = os.path.join(r, f)
                zf.write(fp, os.path.relpath(fp, BACKUP_DIR))
    return FileResponse(zp, filename=f"{name}.zip", media_type="application/zip")


@app.post("/api/backup/restore/{name}")
async def restore_backup(name: str):
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(p):
        raise HTTPException(status_code=404, detail="备份不存在")
    d = os.path.dirname(__file__)
    db = os.path.join(p, "notes.db")
    if os.path.exists(db):
        shutil.copy2(db, os.path.join(d, "data", "notes.db"))
    v = os.path.join(p, "vault")
    if os.path.exists(v):
        vt = os.path.join(d, "data", "vault")
        if os.path.exists(vt):
            shutil.rmtree(vt)
        shutil.copytree(v, vt)
    return {"message": "恢复成功"}


@app.delete("/api/backup/{name}")
async def delete_backup(name: str):
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(p):
        raise HTTPException(status_code=404, detail="备份不存在")
    shutil.rmtree(p)
    return {"message": "备份已删除"}


# ========== 文件夹管理 ==========
@app.get("/api/folders")
async def list_folders():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, icon, sort_order FROM folders ORDER BY sort_order, id")
    rows = cursor.fetchall()
    folders = [{"id": r["id"], "name": r["name"], "icon": r["icon"], "sort_order": r["sort_order"]} for r in rows]
    conn.close()
    return {"folders": folders}


@app.post("/api/folders")
async def create_folder(data: FolderCreate):
    if not data.name.strip():
        raise HTTPException(status_code=400, detail="文件夹名称不能为空")
    conn = get_db()
    cursor = conn.cursor()
    now = int(datetime.now().timestamp())
    try:
        cursor.execute("INSERT INTO folders (name, icon, created_at) VALUES (?, ?, ?)", (data.name.strip(), data.icon, now))
        folder_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return {"id": folder_id, "name": data.name.strip(), "icon": data.icon}
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="文件夹已存在")


@app.delete("/api/folders/{folder_id}")
async def delete_folder(folder_id: int):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM folders WHERE id = ?", (folder_id,))
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="文件夹不存在")
    cursor.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
    conn.commit()
    conn.close()
    return {"message": "文件夹已删除"}


if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
