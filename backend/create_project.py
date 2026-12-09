import os

# 项目根目录
ROOT_DIR = r"E:\Code\PYTHON_PRO\ZeHao'sPersonal Agent"

# -------------------------- 1. 创建所有目录 --------------------------
dirs = [
    "app/api/v1",
    "app/core",
    "app/db/migrations",
    "app/vector_store",
    "app/cache",
    "app/schemas",
    "app/utils",
    "scripts",
    "tests",
]

for d in dirs:
    full_path = os.path.join(ROOT_DIR, d)
    os.makedirs(full_path, exist_ok=True)
    # 创建 __init__.py
    init_path = os.path.join(full_path, "__init__.py")
    if not os.path.exists(init_path):
        with open(init_path, "w", encoding="utf-8") as f:
            f.write("")

# 根目录 app 的 __init__.py
with open(os.path.join(ROOT_DIR, "app", "__init__.py"), "w", encoding="utf-8") as f:
    f.write("")

# -------------------------- 2. 根目录配置文件 --------------------------

# environment.yml
env_yml = """name: personal-agent
channels:
  - conda-forge
  - defaults
dependencies:
  - python=3.11
  - pip
  - psycopg2
  - redis-py
  - pymilvus
  - numpy
  - pip:
      - fastapi>=0.110.0
      - uvicorn[standard]>=0.27.0
      - pydantic>=2.6.0
      - pydantic-settings>=2.2.0
      - sqlalchemy>=2.0.25
      - alembic>=1.13.0
      - agentscope
      - anthropic>=0.21.0
      - python-dotenv
      - tqdm
      - python-multipart
"""
with open(os.path.join(ROOT_DIR, "environment.yml"), "w", encoding="utf-8") as f:
    f.write(env_yml)

# requirements.txt
requirements = """# Web 框架
fastapi>=0.110.0
uvicorn[standard]>=0.27.0

# 数据校验 & 配置
pydantic>=2.6.0
pydantic-settings>=2.2.0

# ORM & 数据库
sqlalchemy>=2.0.25
alembic>=1.13.0
psycopg2-binary>=2.9.9

# 中间件
redis>=5.0.0
pymilvus>=2.4.0

# Agent & LLM
agentscope
anthropic>=0.21.0

# 工具
python-dotenv
tqdm
python-multipart
numpy
"""
with open(os.path.join(ROOT_DIR, "requirements.txt"), "w", encoding="utf-8") as f:
    f.write(requirements)

# .env.example
env_example = """# FastAPI 服务
APP_ENV=dev
APP_HOST=0.0.0.0
APP_PORT=8000
APP_DEBUG=false

# PostgreSQL
PG_HOST=localhost
PG_PORT=5432
PG_USER=postgres
PG_PASSWORD=postgres
PG_DB=personal_agent

# Redis
REDIS_URL=redis://localhost:6379/0

# Milvus 向量数据库
MILVUS_HOST=localhost
MILVUS_PORT=19530
MILVUS_COLLECTION=personal_agent_docs
EMBEDDING_DIM=1536

# Claude LLM
ANTHROPIC_API_KEY=your_api_key_here
ANTHROPIC_MODEL=claude-3-sonnet-20240229
"""
with open(os.path.join(ROOT_DIR, ".env.example"), "w", encoding="utf-8") as f:
    f.write(env_example)

# docker-compose.yml
docker_compose = """version: '3.8'
services:
  postgres:
    image: postgres:16
    container_name: pa_postgres
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: personal_agent
    ports:
      - "5432:5432"
    volumes:
      - pg_data:/var/lib/postgresql/data

  redis:
    image: redis:7
    container_name: pa_redis
    ports:
      - "6379:6379"

  milvus:
    image: milvusdb/milvus:v2.4.0
    container_name: pa_milvus
    command: ["milvus", "run", "standalone"]
    ports:
      - "19530:19530"
      - "9091:9091"
    volumes:
      - milvus_data:/var/lib/milvus

volumes:
  pg_data:
  milvus_data:
"""
with open(os.path.join(ROOT_DIR, "docker-compose.yml"), "w", encoding="utf-8") as f:
    f.write(docker_compose)

# -------------------------- 3. README.md（含项目结构） --------------------------
readme = """# ZeHao's Personal Agent

基于 FastAPI + AgentScope + Claude 构建的个人智能 Agent 系统，支持 RAG 知识库检索、会话记忆持久化。

## 技术栈

| 模块 | 技术选型 |
|------|----------|
| Web 框架 | FastAPI + Uvicorn |
| 数据校验 | Pydantic v2 + pydantic-settings |
| ORM | SQLAlchemy 2.0 + Alembic |
| 关系型数据库 | PostgreSQL |
| 向量数据库 | Milvus |
| 缓存/会话 | Redis |
| Agent 框架 | AgentScope |
| LLM | Claude (Anthropic SDK) |

## 项目目录结构
ZeHao'sPersonal Agent/
├── .env.example                 # 环境变量模板
├── environment.yml              # Conda 环境配置文件
├── requirements.txt             # pip 依赖清单
├── docker-compose.yml           # 本地依赖服务一键启动
├── README.md                    # 项目说明文档
├── app/
│   ├── **init**.py
│   ├── main.py                  # FastAPI 服务入口
│   ├── config.py                # 全局配置（Pydantic Settings）
│   ├── api/
│   │   ├── **init**.py
│   │   └── v1/
│   │       ├── **init**.py
│   │       ├── agent.py         # Agent 对话接口
│   │       ├── rag.py           # RAG 知识库接口
│   │       └── health.py        # 健康检查接口
│   ├── core/
│   │   ├── **init**.py
│   │   ├── agent_runtime.py     # AgentScope + Claude 运行时封装
│   │   ├── rag_engine.py        # RAG 检索与文档处理引擎
│   │   ├── memory.py            # 会话记忆管理
│   │   └── embedding.py         # 向量嵌入模型封装
│   ├── db/
│   │   ├── **init**.py
│   │   ├── base.py              # SQLAlchemy 引擎与会话管理
│   │   ├── models.py            # ORM 数据模型
│   │   └── migrations/          # Alembic 数据库迁移目录
│   ├── vector_store/
│   │   ├── **init**.py
│   │   └── milvus_client.py     # Milvus 向量库客户端
│   ├── cache/
│   │   ├── **init**.py
│   │   └── redis_client.py      # Redis 缓存客户端
│   ├── schemas/
│   │   ├── **init**.py
│   │   ├── common.py            # 通用响应模型
│   │   ├── agent_schema.py      # Agent 接口数据模型
│   │   └── rag_schema.py        # RAG 接口数据模型
│   └── utils/
│       ├── **init**.py
│       ├── logger.py            # 日志工具
│       └── exceptions.py        # 全局异常处理
├── scripts/
│   ├── init_milvus.py           # Milvus 集合初始化脚本
│   └── init_pg.py               # 数据库初始化脚本
└── tests/
├── **init**.py
├── test_agent.py
├── test_rag.py
└── test_cache.py
"""