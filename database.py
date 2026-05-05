import sqlite3
import os
from datetime import datetime

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
DB_PATH = os.path.join(DATA_DIR, "notes.db")
VAULT_DIR = os.path.join(DATA_DIR, "vault")


def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(VAULT_DIR, exist_ok=True)


def get_db():
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    ensure_dirs()
    conn = get_db()
    cursor = conn.cursor()

    # 笔记主表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notes (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            folder_name TEXT NOT NULL UNIQUE,
            content_preview TEXT,
            project_path TEXT,
            category TEXT DEFAULT 'other',
            created_at INTEGER,
            updated_at INTEGER
        )
    """)

    # 迁移：为旧表添加缺失的列
    try:
        cursor.execute("ALTER TABLE notes ADD COLUMN category TEXT DEFAULT 'other'")
    except sqlite3.OperationalError:
        pass  # 列已存在
    try:
        cursor.execute("ALTER TABLE notes ADD COLUMN is_star INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # 列已存在

    # 标签表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            color TEXT DEFAULT '#3B82F6'
        )
    """)

    # 笔记-标签关联
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS note_tags (
            note_id TEXT REFERENCES notes(id) ON DELETE CASCADE,
            tag_id INTEGER REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (note_id, tag_id)
        )
    """)

    # 双向链接关系
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS links (
            source_note_id TEXT REFERENCES notes(id) ON DELETE CASCADE,
            target_note_id TEXT REFERENCES notes(id) ON DELETE CASCADE,
            PRIMARY KEY (source_note_id, target_note_id)
        )
    """)

    # FTS5 全文搜索虚表
    cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS fts_notes USING fts5(
            title,
            content,
            content='',
            content_rowid='rowid'
        )
    """)

    # 文件夹表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            icon TEXT DEFAULT '📁',
            sort_order INTEGER DEFAULT 0,
            created_at INTEGER
        )
    """)

    # 模板表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            icon TEXT DEFAULT '📝',
            content TEXT,
            is_system INTEGER DEFAULT 0,
            created_at INTEGER
        )
    """)

    # 插入默认系统模板（如果不存在）
    cursor.execute("SELECT COUNT(*) FROM templates WHERE is_system = 1")
    if cursor.fetchone()[0] == 0:
        default_templates = [
            ('环境配置', '🔧', '''## 环境信息

### 操作系统

### 软件版本

### 安装步骤

```cmd

```

### 配置说明

```code

```

### 验证命令

```result

```''', 1),
            ('项目笔记', '📁', '''## 项目路径

### 启动命令

```cmd

```

### 依赖环境

### 关键配置

```code

```

### 常见问题

```tip

```''', 1),
            ('学习笔记', '📖', '''## 学习来源

### 核心要点

### 代码示例

```code

```

### 实践记录

### 总结''', 1),
            ('踩坑记录', '⚠️', '''## 问题描述

### 复现步骤

### 报错信息

```result

```

### 解决方案

### 注意事项''', 1)
        ]
        now = int(datetime.now().timestamp())
        cursor.executemany(
            "INSERT INTO templates (name, icon, content, is_system, created_at) VALUES (?, ?, ?, ?, ?)",
            [(n, i, c, s, now) for n, i, c, s in default_templates]
        )

    # 创建索引提升查询性能
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_updated_at ON notes(updated_at DESC)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_category ON notes(category)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_note_tags_note ON note_tags(note_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_note_tags_tag ON note_tags(tag_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_links_source ON links(source_note_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_links_target ON links(target_note_id)")

    conn.commit()
    conn.close()
