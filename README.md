# BlissAgent

用 Python（FastAPI + SQLAlchemy + AgentScope 2.x）复刻 ragent 的后端与管理端 API。
当前进度：**M1 底座**——统一响应/异常、配置、数据库、JWT + bcrypt 认证、用户管理与审计。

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
  ai/              （M2）模型供应商、档位路由、熔断
  rag/             （M3）知识库、摄取、检索
  agent/           （M4）AgentScope 运行壳、确认与记忆
  mcp_server/      （M4）示例 MCP 工具服务
```

统一响应结构（`ApiResponse`）：`{"code": "0", "message": "success", "data": ...,
"requestId": "..."}`，异常处理器复用同一模型；每个响应带 `X-Request-Id` 头。
