# BlissAgent

用 Python（FastAPI + SQLAlchemy + AgentScope 2.x）复刻 ragent 的后端与管理端 API。
当前进度：**M1 底座**（统一响应/异常、配置、数据库、JWT + bcrypt 认证、用户管理与审计）与
**M2 AI 层**（Provider 配置、OpenAI 兼容 Chat/Embedding/Rerank 客户端、档位路由、首包探测、熔断降级与配额）。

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

## 离线创建用户

```powershell
uv run blissagent-admin create-user --username alice --role user
```

## 测试

`pytest` 需要一个可清空的 PostgreSQL 测试库（`BLISSAGENT_TEST_DATABASE_URL`，可从 `.env` 读取）：

```powershell
uv run pytest
```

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
  rag/             （M3）知识库、摄取、检索
  agent/           （M4）AgentScope 运行壳、确认与记忆
  mcp_server/      （M4）示例 MCP 工具服务
```

统一响应结构（`ApiResponse`）：`{"code": "0", "message": "success", "data": ...,
"requestId": "..."}`，异常处理器复用同一模型；每个响应带 `X-Request-Id` 头。
