# KnowVault - 个人知识库

一个基于 FastAPI + SQLite 的本地个人知识库管理系统，支持 Markdown 笔记、分类管理、全文搜索、双向链接等功能。

## 功能特性

- **Markdown 笔记** - 支持 Markdown 格式编写和实时预览
- **分类管理** - 按分类整理笔记，快速筛选
- **全文搜索** - 基于 SQLite FTS5 的全文检索
- **双向链接** - Wiki 风格的笔记互链 `[[笔记名]]`
- **模板系统** - 预设笔记模板，快速创建
- **图片上传** - 支持拖拽上传图片附件
- **深色模式** - 支持亮色/深色主题切换
- **数据导出** - 支持备份与导出笔记数据
- **统计面板** - 可视化笔记统计信息
- **标签管理** - 灵活的标签体系

## 技术栈

- **后端**: Python + FastAPI + Uvicorn
- **数据库**: SQLite (FTS5 全文搜索)
- **前端**: HTML + CSS + JavaScript (原生)
- **模板引擎**: Jinja2

## 快速开始

### 环境要求

- Python 3.8+

### 安装依赖

```bash
pip install fastapi uvicorn jinja2 python-multipart
```

### 启动服务

```bash
cd KnowVault
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

或直接运行启动脚本（Windows）：

```bash
start.bat
```

启动后访问 http://127.0.0.1:8000 即可使用。

## 项目结构

```
KnowVault/
├── main.py            # FastAPI 主应用
├── database.py        # 数据库操作层
├── start.bat          # Windows 启动脚本
├── data/
│   ├── notes.db       # SQLite 数据库
│   └── vault/         # 笔记文件存储目录
├── static/
│   ├── css/           # 样式文件
│   └── js/            # 前端脚本
├── templates/         # Jinja2 模板
│   ├── base.html
│   ├── index.html
│   ├── note_list.html
│   ├── note_detail.html
│   ├── note_edit.html
│   ├── stats.html
│   ├── tags.html
│   └── templates.html
└── backups/           # 备份目录

```
项目展示
<img width="1913" height="934" alt="image" src="https://github.com/user-attachments/assets/6fa97b9c-c6af-4b8b-a193-e2827955bfca" />

<img width="1917" height="926" alt="image" src="https://github.com/user-attachments/assets/1a183d01-3dd9-45ec-a0dc-6d7746dabd1b" />

<img width="1920" height="939" alt="image" src="https://github.com/user-attachments/assets/2a38d2a8-7fb3-47ab-991e-0edbbe60867a" />




## 许可证

MIT License
