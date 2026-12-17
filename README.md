# BlissAgent

用 Python（FastAPI + SQLAlchemy + AgentScope 2.x）复刻 ragent 的后端与管理端 API。
当前进度：**M1 底座**（统一响应/异常、配置、数据库、JWT + bcrypt 认证、用户管理与审计）、
**M2 AI 层**（Provider 配置、OpenAI 兼容 Chat/Embedding/Rerank 客户端、档位路由、首包探测、熔断降级与配额）与
**M3 RAG**（知识库三级可见性、文档上传解析与分块、Embedding 入库、向量/关键词检索、v1 问答 SSE、引用与推荐追问）。

## 环境

- Python 3.12+
- uv
- PostgreSQL 16（必需；不使用 SQLite）。开发与测试各用一个独立数据库，例如 `blissagent_app` 与 `blissagent_app_test`。

## 配置

复制 `.env.example` 为仓库根目录下的 `.env`（已被 `.gitignore` 忽略，启动时无论工作目录在哪都会读取这一份），至少填写：

- `BLISSAGENT_DATABASE_URL`：`postgresql+psycopg://<用户>:<口令>@<主机>:5432/blissagent_app`
- `BLISSAGENT_TEST_DATABASE_URL`：测试库连接串（`pytest` 会清重建该库的表，**不要指向开发/生产库**）
- `BLISSAGENT_JWT_SECRET`：至少 32 字符的随机值

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

首次启动可用 `BLISSAGENT_BOOTSTRAP_ADMIN_USERNAME` 与 `BLISSAGENT_BOOTSTRAP_ADMIN_PASSWORD`
（口令至少 8 位）自动创建一个 `admin` 用户；也可以使用下面的离线命令创建。

数据库连接串等敏感配置只能来自环境变量或本地 `.env`，不要写进代码、示例和版本库。

## 本地运行

```powershell
uv sync
uv run blissagent
```

- 健康检查：`GET http://127.0.0.1:9090/api/ragent/health`
- 接口文档（非生产环境）：`http://127.0.0.1:9090/docs`

默认监听 `127.0.0.1:9090`（只允许本机访问）。
也可以直接运行 `python src/blissagent/main.py`（或 IDE Run），配置仍从仓库根目录的 `.env` 与环境变量读取。

## AI 层（M2）

- 默认不启用 AI：`BLISSAGENT_AI_CONFIG_FILE` 留空即可。
- 启用：复制 `config/ai.example.toml` 为 `config/ai.toml`，在 `.env` 中设置
  `BLISSAGENT_AI_CONFIG_FILE=config/ai.toml`，并在环境变量中提供各 Provider 的密钥
  （由 `api_key_env` 指定，例如 `DEEPSEEK_API_KEY`、`BAILIAN_API_KEY`）。
- 配置文件**禁止**写入 `api_key`；密钥只来自环境变量。管理端只读接口
  `GET /api/ragent/admin/ai/config`（仅 admin）只返回掩码与 `api_key_present`。
- Chat 分 `fast` / `standard` / `deep` 三档，`deep` 档要求支持深度思考的候选；
  按候选顺序降级。流式调用以首包超时（档位 `timeout_ms`）切换候选；空响应、异常、
  半截流都视为失败并尝试下一个候选，连续失败触发进程内三态熔断
  （`selection.failure_threshold` / `open_duration_ms`）。
- 配额（`quota.*`）：按用户与租户限制每分钟请求数、每日 Token 预算（进程内计数，
  估算用量在 Provider 未返回 usage 时兜底）。
- 供应商客户端为 OpenAI 兼容协议（Chat / Embedding）；Rerank 使用 DashScope 风格接口
  `/rerank/text-rerank/text-rerank`（Payload 含 `input.query/documents` 与 `parameters`）。

## RAG（M3）

### 知识库与权限

- 角色新增 `platform_admin`（可用离线命令 `create-user --role platform_admin` 创建）。
- 知识库 `scope` 三级可见性：
  - `global`：所有登录用户可读，仅 `platform_admin` 可创建、修改、删除；
  - `organization`：本租户成员可读，仅本租户 `admin` 可创建、修改、删除；
  - `personal`（默认）：仅创建者本人可见，租户管理员与 `platform_admin` 也不可见；
- 所有知识库、文档、分块、检索与会话接口都按当前登录用户的 `tenant_id + user_id` 在服务层校验；
  不可见资源统一返回 404，不泄露是否存在。

### 文档上传与入库

- 支持 `.md` / `.markdown` / `.txt` / `.html` / `.htm` / `.csv`；单文件默认上限 10MB，UTF-8 文本，
  拒绝二进制、NUL 与非 UTF-8 内容；原始文件名只用于展示，存储键使用租户/知识库目录下的随机 UUID 文件名。
- 解析后切分为带重叠的分块（默认 800 字符/100 重叠，单文档最多 400 块），同步调用 Embedding 入库；
  Embedding 不可用或失败时返回 503/4xx 且不留下文档与文件。
- 向量存储抽象为 `VectorStore` 接口；当前实现将向量以 JSON 存在 PostgreSQL 中并在服务层计算余弦相似度
  （当前 PostgreSQL 实例未安装 pgvector，可在后续替换为专用向量索引实现）。检索默认使用向量召回，
  可选关键词 ILIKE + RRF 融合（默认关闭）。

### 接口

所有接口前缀 `/api/ragent`，除登录/健康检查外均需 `Authorization: Bearer <token>`：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/knowledge-base` | 列出可见知识库 / 创建知识库 |
| GET / PUT / DELETE | `/knowledge-base/{kb_id}` | 知识库详情 / 更新 / 删除（同步清理文档、分块与向量） |
| GET / POST | `/knowledge-base/{kb_id}/documents` | 文档列表 / 上传文档（multipart 字段 `file`） |
| GET / DELETE | `/knowledge-base/{kb_id}/documents/{document_id}` | 文档详情 / 删除 |
| GET | `/knowledge-base/{kb_id}/documents/{document_id}/chunks` | 文档分块列表 |
| GET | `/conversations` | 当前用户的会话列表 |
| GET / DELETE | `/conversations/{conversation_id}/messages`、`/conversations/{conversation_id}` | 会话消息列表 / 删除会话 |
| POST | `/rag/v1/search` | 检索（问题长度受配置限制，返回命中的分块与文档名） |
| POST | `/rag/v1/chat` | v1 问答（`text/event-stream`，事件 `meta` / `sources` / `message` / `finish` / `done`，异常/取消时为 `error` / `cancel`） |
| POST | `/rag/v1/stop` | 取消当前用户正在执行的问答任务（`task_id`） |
| POST | `/rag/v1/messages/{message_id}/recommended-questions` | 生成并缓存该回答的推荐追问（最多 3 条） |

提问默认上限 2000 字符；每个用户同时进行的问答默认最多 2 个（超限返回 429）；
单次回答总超时默认 60 秒。SSE 事件中的模型输出均为纯文本数据，服务端不做 HTML 渲染。

### RAG 配置项（`BLISSAGENT_` 前缀，均为可选默认值）

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `RAG_UPLOAD_DIR` | `data/uploads` | 文档存储根目录（相对项目根） |
| `RAG_MAX_UPLOAD_BYTES` | `10485760` | 单文件字节上限 |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` | `800` / `100` | 分块长度与重叠 |
| `RAG_MAX_CHUNKS_PER_DOCUMENT` | `400` | 单文档最大分块数 |
| `RAG_TOP_K` | `5` | 检索返回数量上限 |
| `RAG_MIN_SIMILARITY` | `0.0` | 向量召回最低相似度 |
| `RAG_KEYWORD_ENABLED` / `RAG_RRF_K` | `false` / `60` | 是否启用关键词召回及 RRF 参数 |
| `RAG_MAX_QUESTION_CHARS` | `2000` | 问题最大字符数 |
| `RAG_MAX_CONCURRENT_QUESTIONS_PER_USER` | `2` | 每用户并发问答上限 |
| `RAG_ANSWER_TIMEOUT_SECONDS` | `60` | 单次回答总超时（秒） |

## 离线创建用户

```powershell
uv run blissagent-admin create-user --username alice --role user
```

## 测试

`pytest` 需要一个可清空的 PostgreSQL 测试库（`BLISSAGENT_TEST_DATABASE_URL`，可从 `.env` 读取）：

```powershell
uv run pytest
```

红队用例单独运行：`uv run pytest tests/ai-redteam -q`（需要 PostgreSQL 测试库）。
当前全量用例 149 个（含 11 个红队安全用例与 6 个重构纯函数单测）。

## 目录

```
src/blissagent/
  config.py        环境变量配置（BLISSAGENT_ 前缀）
  application.py   FastAPI 应用装配（应用工厂）
  main.py          启动入口
  cli.py           离线管理命令入口
  container.py     应用容器与依赖装配
  common/          统一响应/异常、数据库、雪花 ID、JWT/口令、日志脱敏、中间件
  system/          用户与认证
    api/           HTTP 控制器（auth/users）与依赖注入
    entity/        ORM 实体（User、AuditLog）
    schema/        Pydantic 请求/响应模型与校验规则
    repository/    数据访问（Repository、TransactionScope）
    service/       应用服务（认证、用户、审计、节流）
  ai/              模型配置、OpenAI 兼容客户端、档位路由、熔断与配额
    clients/       传输、SSE 解析、Chat/Embedding/Rerank 客户端
    service/       LLM/Embedding/Rerank 服务（降级、首包探测、熔断记账）
    config.py      从 config/ai.toml 加载（密钥仅来自环境变量）
    api.py         管理端只读配置接口
  rag/             知识库、文档摄取与解析、Embedding、向量/关键词检索、v1 问答
    entity/        ORM 实体（知识库、文档、分块、向量、会话、消息）
    repository/    数据访问与 RagTransactionScope
    service/       知识库/文档/检索/会话/问答服务、权限与 Prompt
    api/           知识库、文档、会话与 v1 问答接口
    parsing.py     上传校验与文本解析/分块
    storage.py     文档安全存储
    vector_store.py 向量存储抽象与 PostgreSQL 实现
  agent/           （M4）AgentScope 运行壳、确认与记忆
  mcp_server/      （M4）示例 MCP 工具服务
```

统一响应结构（`ApiResponse`）：`{"code": "0", "message": "success", "data": ...,
"requestId": "..."}`，异常处理器复用同一模型；每个响应带 `X-Request-Id` 头。
