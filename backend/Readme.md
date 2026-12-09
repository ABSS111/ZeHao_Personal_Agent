# ZeHao's Personal Agent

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
```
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
```

## 环境搭建

### 1. 创建 Conda 环境
```bash
conda env create -f environment.yml
conda activate personal-agent
docker-compose up -d
# 复制环境变量模板
copy .env.example .env

# 执行数据库迁移
alembic upgrade head

# 初始化 Milvus 集合
python scripts/init_milvus.py
uvicorn app.main:app --reload
