# ZeHao's Personal Agent

FastAPI + AgentScope + DeepSeek，面向本机单用户、单进程运行。正常聊天即自动保存上下文并提取长期记忆。

## 本地运行

1. 在 backend 目录创建并激活 Conda 环境 `conda env create -f environment.yml`、`conda activate personal-agent`。已有环境可以运行 `python -m pip install -r requirements.txt`。
2. 确认 PostgreSQL 正在运行且数据库已存在。仅首次配置时从 .env.example 复制 .env，填写 PG_* 与 DEEPSEEK_API_KEY。系统环境变量优先。
3. 在 IDE 选择 personal-agent 解释器，右键运行 backend/main.py，或在 backend 目录执行 `python main.py`。服务监听 http://127.0.0.1:8000，启动时自动执行 Alembic 迁移。接口文档见 /docs。
4. 在 frontend 目录运行 `npm run dev`，由 Vite 将 /api 请求转发给本地后端。

## 自动记忆

- 短期：thread_id 对应 AgentScope 的 session_id。每次恢复 AgentState，按照 ContextConfig 触发长上下文压缩。正常完成后，消息、状态快照和提取任务在同一个 PostgreSQL 事务提交，再发送 SSE done。失败或中断的回复可以展示，不进入下一轮推理。重试时同一 turn_id 和相同问题会复用已完成的结果。
- 缓存：Redis 只缓存已提交的状态，键为 agent:memory:short:{user_id}:{thread_id}。MEMORY_REDIS_TTL 默认 86400 秒，每次写入重置，读取不续期。过期、版本不符或 Redis 不可用时从 PostgreSQL 恢复。可通过 MEMORY_REDIS_ENABLED=false 禁用缓存。
- 长期：后台异步任务调用同一个 DeepSeek 服务，使用本轮用户陈述、最多三轮近期用户原话和已有主题识别偏好与项目约定。无需保存指令。过滤明显凭据、仅本次要求及过长粘贴等；这种过滤只针对长期提取，原始聊天记录仍按会话保存。提取会产生额外模型调用，最多尝试三次。进程重启后恢复未完成任务。
- 召回：按用户、项目、智能体过滤，默认通过关键词、重要性和时间等选择最多 MEMORY_TOP_K 条，临时加入系统提示。长期整理异步完成，新会话在任务完成后才能使用结果。设置页支持查看、搜索、忘记。删除聊天会删除其消息、快照和待处理任务，已提取的长期记忆独立保留。忘记长期记忆不会删除原聊天。
- 可选语义召回：配置 EMBEDDING_BASE_URL、EMBEDDING_MODEL、EMBEDDING_DIM、Milvus 地址及需要的凭据后再设置 MEMORY_VECTOR_ENABLED=true。向量放在单独的 MEMORY_COLLECTION，正文以 PostgreSQL 为准，向量服务离线时回退到关键词召回。

## 删除会话历史

在侧栏选择一条会话的垃圾桶图标并确认。前端通过 `/api` 代理调用 `DELETE /chat/threads/{thread_id}`，路径参数为会话 UUID，无需请求体。

- 删除成功返回 `204`。PostgreSQL 在一个事务中删除会话、快照、消息及提取任务，保留已提取的长期记忆。提交后清理该会话的 Redis 缓存，Redis 离线时旧缓存依靠 TTL 过期。
- 会话不存在、已删除或不属于当前工作空间时返回 `404`，会话忙时返回 `409`，UUID 非法返回 `422`，数据库操作失败返回 `503`。

## 上下文用量与自动压缩

- 输入框中 DeepSeek 左侧的圆环可悬停或点击。页面通过 `GET /chat/context?thread_id=<UUID>` 读取已提交快照的估算用量，包含固定系统提示、历史摘要和保留的近期消息。原始聊天记录、临时召回的长期记忆及计费用量不参与这项统计。
- 草稿与新增流式文本在浏览器按 UTF-8 字节数除以 4 估算，输入时不上传草稿。实际推理会额外考虑临时注入的内容，触发时间可能略早于圆环显示的阈值。
- `MEMORY_CONTEXT_SIZE` 默认 65536，`MEMORY_COMPRESS_RATIO` 默认 0.8，达到 52429 Token 时触发。AgentScope 在推理前检查输入，后端在回复完成后再检查一次。压缩使用模型生成摘要，可能产生额外调用费用，近期上下文预留预算为窗口的 10%。
- 回复结束后的压缩通过 SSE `compressing` 通知页面，最多等待 45 秒。成功提交后 `done.context` 返回用量，`done.compression` 为 `compressed`、`deferred` 或空。压缩失败或没有节省空间时保留压缩前快照。推理前摘要生成失败时本轮可能失败，原有快照仍保留。完整聊天记录与长期记忆独立保存。

## 验证

在项目根目录执行 `python -m unittest discover -s backend/tests`。数据库集成用例需要单独指定 MEMORY_TEST_DATABASE_URL（postgresql+asyncpg 测试库地址），在随机 schema 中运行并清理；未设置时自动跳过。
