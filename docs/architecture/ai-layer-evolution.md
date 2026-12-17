# AI 层演进原则：借鉴、自研与按需引入

- 状态：已确认（2026-12-17，与项目负责人讨论结论）
- 适用范围：`src/blissagent/ai/`（模型接入层）及后续 M3 RAG、M4 Agent 的 AI 能力
- 相关文档：`README.md`、`docs/security/blissagent-backend.md`
- 决策记录：ADR-001

## 1. 结论

BlissAgent 的 AI 层采用“**框架做参考系、不做依赖项**”的策略：

> 借鉴成熟框架的抽象与契约语义，自己实现接口和核心逻辑，保留产品差异化能力；对通用、易错、与业务无关的基础件，按需引入并封装在自有接口之后，随时可替换。

一句话：**接口自己定，语义向成熟框架对齐，脏活按需借库。**

## 2. 现状定位

- `src/blissagent/ai/` 已实现：OpenAI 兼容 Chat / Embedding 客户端、DashScope 风格 Rerank 客户端、档位路由、流式首包提交语义、内容审核不计熔断、按候选三态熔断、进程内用户/租户配额与日 token 预算、管理端只读配置（密钥掩码）。
- 它定位为**模型网关 / 能力层**：对外只暴露稳定的小接口，是模型调用的唯一出口；它不承担 Agent 编排（循环、工具调度、记忆）。
- 与业界组件的对应关系：大致相当于 `langchain-core` 的 chat model 抽象 + `langchain-openai` 的适配 + LiteLLM 式路由/熔断/配额，但更窄、更贴合本项目的安全基线。
- LangChain 1.x 本身是分层的：`langchain-core`（消息/模型/工具/Runnable 抽象）、provider 包（`langchain-openai` 等）、`langchain`（`create_agent` + middleware）、`langgraph`（运行时/状态/持久化）、`langchain-classic`（旧 chain）。
- M4 计划使用 AgentScope 2.x 作为 Agent 运行时；模型调用仍以 `ai/` 为唯一出口（倾向“ai/ 做唯一网关 + 薄 model adapter”的方案，最终方案随 M4 设计确认）。

## 3. 三条工作线

### 3.1 借鉴：借语义、契约与测试，不搬代码和依赖树

对照成熟框架的接口约定与测试场景来设计自己的接口；类型、实现和依赖自己定；不直接复制代码（有许可证与维护包袱问题）。

| 能力 | 成熟框架的做法（参考） | 在 BlissAgent 的落点 |
|---|---|---|
| 消息与内容模型 | `langchain-core` 的 Message / ContentBlock：system / human / ai / tool 分角色，内容块化 | 现状 `ChatMessage` 仅有 system / user / assistant 三种角色与纯文本 `content`。补充 `tool` 角色、`tool_call_id`、内容块与原始字段透传；工具返回不拼进系统提示词（P2） |
| 工具调用 | `bind_tools`、ToolMessage、并行 `tool_calls`、流式增量拼装、`finish_reason="tool_calls"` | `ChatRequest` 增加 `tools` / `tool_choice`，`ChatResult` 与流式输出增加 `tool_calls` 及增量聚合；M4 前置能力 |
| 结构化输出 | `with_structured_output`：JSON Schema 约束 + 校验 + 失败重试 | 做独立的 `structured()` 组合层，解析与重试逻辑不放模型客户端里；当前仅支持 `json_object` |
| 错误分类与重试 | 429 / 5xx / 超时 / 网络错误可重试；401、400、上下文超限、内容拦截不可重试；遵守 Retry-After，指数退避 + 抖动；同候选重试与切换候选分离，带总时限 | 改造 `service/failover.py` 与 `service/llm.py`：目前“候选失败即换候选”，需拆成两级重试并加总时限 |
| 回调与可观测 | callbacks：`llm_start` / `new_token` / `end` / `error`、`tool_start` / `tool_end` | 定义内部事件钩子，用于审计（P13）、配额记账与 OpenTelemetry 导出；不绑定具体观测平台 |
| 能力声明与路由 | 模型对象声明 tools / structured / vision 等能力，调用方按能力选择 | 现有 `supports_thinking` 扩展为 `supports_tools`、`supports_json_schema`、`context_window`；路由按“档位 + 能力”筛选 |
| Agent 状态与可靠性 | LangGraph 的 state / checkpoint / interrupt / resume；AgentScope 2.x 的 runtime context、权限系统、middleware | M4 使用显式状态机、每步 checkpoint、写操作先中断等待用户确认（P4）、最大步数与 token/费用预算（P14），不写裸循环 |
| 缓存与上下文 | prompt cache / response cache、上下文裁剪与摘要、可插拔 tokenizer | 缓存 key 必须包含租户（P10）；上下文预算做成配置策略，tokenizer 可替换 |

### 3.2 自研：保持接口小、薄、可测

- `ai/` 是模型调用的唯一出口；上层（Agent、RAG、业务）不直接调用供应商 SDK。
- 接口按真实用例演进：至少有一到两个真实调用场景，再抽象成稳定接口，避免预支复杂度。
- 不预支插件体系；不为每个供应商预先建专用类（仍以 OpenAI 兼容窄协议面为主）。
- 保留供应商原始信息：raw usage、finish_reason、error code（错误只保留 code/type，不回显上游正文，已实现）。
- 重试、超时、熔断、配额策略集中在一处，避免与上层框架的同类逻辑叠加。
- 管理端只读、密钥掩码、`api_key_env` 注入等既有安全约束保持不变。

### 3.3 按需引入：什么时候算“必要时”

引入外部件须**同时**满足：

1. 与业务无关（通用基础设施）；
2. 自己实现容易出错（边界情况多，例如各协议分片、编码细节）；
3. 成熟库已长期用于生产（社区、维护、测试有保障）。

候选示例（仅作示例，不是预批准）：tokenizer 库、MCP SDK、模型供应商官方 SDK、AgentScope 运行时（M4 规划内）。

引入时的约束：

- 只经适配器暴露，外部类型不泄漏进业务层与 `ai/` 的公开接口，保留退出路径。
- 锁定版本，按依赖核查清单确认：内部制品源、包名真实性、许可证、已知漏洞、维护活跃度、必要性（对应 D5 / P8 / P16）。查不到或无法核实时应报告“依赖未核实”，不改用公网源。
- 不因一个小功能引入整包框架。
- 记录 ADR：借鉴/引入自谁、为什么、什么条件下替换或移除。
- 引入组件带来的重试/回退不得与 `ai/` 的策略叠加。

## 4. 明确不照搬

- `Runnable` / LCEL 管道 DSL：显式 async 服务调用更可读；照搬会带来一套更难调试的 mini-framework。
- 巨型集成 registry、为每个供应商预建专用类：保持窄协议面，接入第二、三个非 OpenAI 兼容供应商时再做协议适配层。
- 旧 chain / loader / vectorstore 全家桶：RAG 阶段按需实现，不为“像框架”而造轮子。
- 隐藏供应商原始返回：原始 usage、finish_reason、error code 要保留（用于排障与计费），但泄露敏感内容的上游正文不回显。
- 过早插件化：接口至少经两个真实实现或用例验证后再稳定。

## 5. 差异化能力（自建重点）

功能取舍时优先保护以下自建能力，不追求与框架功能对齐：

- 流式首包提交语义：首个有效包后即视为已提交，后续断流不重放、不换候选；
- 内容审核拦截（`CONTENT_REJECTED`）只释放探测、不计入熔断；
- 按候选项三态熔断（CLOSED / OPEN / HALF_OPEN，半开仅一个探测）；
- 用户/租户 RPM 与日 token 预算，usage 缺失时估算兜底；
- 审计脱敏、管理端只读配置与密钥掩码；
- OpenAI 兼容窄协议面（Chat / Embedding）+ DashScope 风格 Rerank；
- 复刻 ragent 的后端与管理端 API 语义。

## 6. 安全基线约束

本层设计与后续演进须满足 `docs/security/blissagent-backend.md` 中的安全条款，重点：

- **P2** 用户输入、文档、工具返回均不可信；用结构化消息与角色隔离，不拼进系统提示词，不直接触发高危操作。
- **P3** 系统提示词不写密钥、内部地址与敏感规则；授权不依赖提示词。
- **P4** 工具/MCP 最小权限，以当前用户身份鉴权；写入、删除、对外发送、资金类操作须用户确认并展示真实参数。
- **P6** 模型输出进入 SQL / Shell / HTML / URL 前须参数化、转义、沙箱或域名限制。
- **P7** 模型 Key 只在服务端，经网关调用，按用户/租户限额。
- **P10** 对话、记忆、知识库与缓存（含语义/prompt 缓存）的隔离键必须包含租户。
- **P13** 审计脱敏与保留期限；**P14** 限流与输入长度、循环次数、token、费用、超时限制。
- **P16** 新增/升级 AI 组件依赖须检查已知高危漏洞；**P17** AI 组件默认内网或本地监听并带鉴权。

## 7. 待办

| 事项 | 说明 | 阶段 | 状态 |
|---|---|---|---|
| 消息模型扩展 | tool 角色、`tool_call_id`、内容块、原始字段透传 | M4 前 | 待做 |
| 工具调用协议 | `tools` / `tool_choice` / `tool_calls`、流式增量、`finish_reason` | M4 前置 | 待做 |
| 能力声明与路由 | `supports_tools`、`supports_json_schema`、`context_window` | 随工具调用 | 待做 |
| 重试分层 | 同候选重试 + 切换候选 + 总时限 + Retry-After/退避抖动 | M3/M4 前 | 待做 |
| 结构化输出 | 独立 `structured()` 组合层 | M4 | 待做 |
| 事件钩子 | 审计、配额记账、OpenTelemetry 导出 | M4 | 待做 |
| M4 架构 A/B | `ai/` 为唯一网关 + 薄适配器 vs 直接使用 AgentScope 模型类 | M4 设计时 | 待定 |
| 部署形态 | 单进程或多 worker；多 worker 时进程内熔断/配额需共享状态 | M4 设计时 | 待定 |
| Agent 状态与确认 | 显式状态、checkpoint、写操作确认（P4）、最大步数/预算（P14） | M4 | 待做 |
| 依赖引入流程 | 每次引入补 ADR 与依赖核查记录 | 持续 | 待做 |
| 最小 schema 扩展草案 | `tool_calls` / `structured` / `retry` / `event` 最小接口 | 可选 | 待定 |

## 8. 决策记录

### ADR-001 模型接入层自研与借鉴策略

- 日期：2026-12-17
- 状态：已确认
- 决策：`ai/` 模型接入层保持自研，不整体引入 LangChain 或其他 Agent 框架作为模型层依赖；以成熟框架的抽象与契约为参考，按需引入通用基础件并封装在自有接口后。
- 理由：
  - `ai/` 的差异化在流式首包提交、审核不计熔断、按候选熔断、租户配额、安全合规与窄协议面，框架不直接提供；
  - 依赖面小、单层可测、可解释，符合项目安全基线对依赖与 Key 管理的要求；
  - LangChain 与 AgentScope 在模型/编排层存在重叠，引入会多一层适配与排障成本。
- 代价：工具调用、结构化输出、重试分级、事件钩子等能力需自己补齐；各供应商的边界情况由项目自行覆盖。
- 复审触发条件：需要接入多个非 OpenAI 兼容供应商；自研补齐成本明显高于引入成本；Agent 编排层选型变化；团队或维护节奏变化。
- 相关讨论：2026-12-17 会话，模型层自研与 LangChain 对比。

## 9. 参考

- 内部：
  - `README.md`
  - `docs/security/blissagent-backend.md`
  - `src/blissagent/ai/schema.py`、`config.py`、`service/llm.py`、`service/failover.py`、`health.py`、`quota.py`、`clients/transport.py`
- 外部：
  - LangChain v1 文档：https://docs.langchain.com/oss/python/releases/langchain-v1
  - LangChain / LangGraph 1.0 发布：https://www.langchain.com/blog/langchain-langgraph-1dot0
  - AgentScope 2.0 发布：https://java.agentscope.io/v2/zh/blogs/agentscope-v2-release
  - AgentScope FAQ：https://agentscope.io/blog/agentscope-faq/
