# Batch 1：LoRA Router 加载与 Shadow 双流

> 依赖：无（Router Shadow 计划的第一批，可在 Batch 0 计划文档合入后立即开始）。
> 阻塞下游：Batch 2 需要本批产出的 Shadow 调用结果（先以 span 形式存在）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §3、§4、§5、§9、§12（第 2/3/4 项）。

## 1. 任务目标

在 `decide_route()` 调用点插入一个不可变 `RouterInputSnapshot`，用它同时驱动现有 Main Router
（零改动）和新的 Shadow LoRA Router（异步、非阻塞、独立 timeout/并发限制、失败绝不外溢）。
本批**不建持久化表**——Shadow 结果先写入 span attributes（复用现有 `_start_span`/
`_finish_span` 机制），验证"异步不拖慢主链路、失败不影响用户"这两条最关键的硬约束后，
Batch 2 再把这些数据升级为正式表。Feature Flag 默认关闭。

## 2. 背景

主计划 §3 已确认：`decide_route()` 只在 `workspace_mode="knowledge"` 时可达，Shadow 插在
这里天然、自动地把生效范围限定在 Knowledge Workspace，不需要额外的 workspace 判断代码。
主计划 §4 已用真实加载测试确认 LoRA 可用，官方 prompt 格式（"格式 B"：单条 user 消息，
`instruction+"\n"+input` 拼接，不显式传 system）、CPU-only 单次延迟 3.2–3.4 秒、输出契约
三字段 `{route, need_clarification, clarification_question}`。

## 3. 当前代码位置

- Router 调用点：[`apps/api/app/application/chat_service.py`](../../../apps/api/app/application/chat_service.py)
  的 `run_chat_stream()` 编排段，`router_query = plan.effective_query or plan.raw_query`
  产生之后、`decide_route()` 调用之前。
- Router 决策函数：[`domain/routing/router.py:30-61`](../../../apps/api/app/domain/routing/router.py)
  `decide_route()`（**只读只调用，不改**）。
- Container 装配惯例：[`application/container.py`](../../../apps/api/app/application/container.py)
  （参照 Batch 5 report_service 和会话查询规划批次的服务装配写法）。
- Feature Flag 机制：[`core/flags.py`](../../../apps/api/app/core/flags.py) `require_flag()`，
  `FF_V2_*` 环境变量前缀。
- Span 机制：`chat_service.py` 的 `_start_span`/`_finish_span`，`chat.route` span 现有
  attributes 见主计划 §3.2。

## 4. 冻结契约

```python
# apps/api/app/domain/routing/shadow.py（新文件）
class RouterInputSnapshot(BaseModel):
    request_id: str
    router_query: str
    kb_id: str | None
    dialogue_act: str
    has_valid_db_slot: bool
    workspace_mode: Literal["knowledge"]
    created_at: datetime

class ShadowRouteResult(BaseModel):
    route: Literal["doc","db","chat","hybrid","clarify"] | None
    need_clarification: bool | None
    status: Literal["ok","timeout","error","invalid_output"]
    latency_ms: int
    adapter_version: str
```

**LoRA 推理契约（不可自行发挥，必须逐字实现，主计划 §4.2 已核实的官方格式）**：

```python
INSTRUCTION = (
    "你是企业智能客服系统的意图路由器。请根据用户问题判断 route 与 need_clarification，"
    "并只输出 JSON。可选 route：doc, db, chat, hybrid, clarify。"
)
def build_prompt(query: str) -> str:
    user_content = f"{INSTRUCTION}\n用户问题：{query}\n可选 route：doc, db, chat, hybrid, clarify"
    return [{"role": "user", "content": user_content}]   # 不传 system，让模板套默认值
```

输出解析：`json.loads()` 后校验 `route` 属于五值枚举、`need_clarification` 是否与
`route=="clarify"` 一致，任一失败即 `status="invalid_output"`，`route=None`。

## 5. 允许修改文件

- `apps/api/app/domain/routing/shadow.py`（新文件：`RouterInputSnapshot`、`ShadowRouteResult`、
  纯函数 prompt 构建与输出解析/校验）
- `apps/api/app/infrastructure/llm/lora_router.py`（新文件：`LoraRouterClient`，封装
  transformers+peft 加载与单次推理，异步包装用 `anyio.to_thread.run_sync`，参照
  `_generate_reply`/`LlmQueryRewriter` 现有的"同步模型调用扔进线程"模式）
- `apps/api/app/application/chat_service.py`（在 `router_query` 产生后、`decide_route()`
  调用前，插入 Shadow 任务的 fire-and-forget 触发；`decide_route()` 调用本身和其后的分支
  逻辑不改一行）
- `apps/api/app/application/container.py`（按 Feature Flag 条件装配 `LoraRouterClient`
  单例；Flag 关闭时不加载模型，不占用内存/启动时间）
- `apps/api/config/application.example.yaml`（新增 `router_shadow.*` 配置块：
  `enabled`(默认 false)、`adapter_path`、`base_model_path`、`timeout_seconds`(默认 8)、
  `max_concurrency`(默认 1)、`sample_rate`(默认 1.0)）
- `apps/api/pyproject.toml`（新增 `peft` 依赖；`torch`/`transformers` 已通过
  `sentence-transformers` 传递依赖存在，不必重复声明，但需要在报告里写清楚版本兼容性
  核实结果）
- 对应测试文件

## 6. 禁止修改文件

- `apps/api/app/domain/routing/router.py`（Main Router 决策逻辑，只调用不改）
- `apps/api/app/schemas/events.py`（SSE 契约 FROZEN，Shadow 不产生任何用户可见事件）
- `apps/api/app/domain/context/`（会话查询规划已交付面，只消费 `plan.effective_query`，
  不改内部实现）
- `apps/api/app/domain/db/`、`domain/retrieval/`、`domain/generation/`
  （Shadow 物理上不 import 这些模块，工单验收时会检查 import 语句）
- `apps/api/app/application/business_service.py`（业务分支不可达，不需要也不允许碰）

## 7. 实现要求

1. **RouterInputSnapshot 一次构造，两边共享**：在 `router_query` 产生的同一位置构造快照，
   Main Router 沿用现有代码路径（不经过快照对象，快照只是"证据"，不是 Main 的新输入源，
   避免任何行为改变风险）；Shadow Router 消费快照对象的字段。
2. **Shadow 异步不阻塞**：用 `asyncio.create_task()`（或等价机制）触发 Shadow 调用，
   **不 `await` 它**，`run_chat_stream` 的 SSE 事件序列（`start→context→route→retrieval→
   answer_delta*→citations→done`）逐位不变，`done` 事件不等待 Shadow 完成。
3. **超时与并发**：`asyncio.wait_for(shadow_call, timeout=config.timeout_seconds)`；
   `asyncio.Semaphore(config.max_concurrency)` 限流，拿不到信号量时直接标记
   `status="error"`（reason="concurrency_limit"）而不是排队等待（排队等待会让 Shadow
   延迟不可控，间接影响资源）。
4. **异常隔离**：Shadow 调用整体包在 `try/except Exception`，任何异常（模型加载失败、
   CUDA/内存错误、JSON 解析异常）都落到 `status="error"`，绝不重新抛出、绝不写入任何会被
   主流程读取的状态。
5. **模型单例**：`LoraRouterClient` 在 `Container` 初始化时按 Flag 加载一次（懒加载也可，
   但同一进程内只加载一次，不得每次请求重新 `from_pretrained`）。
6. **采样**：`sample_rate` 配置项决定按比例触发 Shadow（用 `request_id` 做确定性哈希取模，
   不用 `random`，保证同一请求本地可复现）。
7. **Span 记录（本批的"持久化"替代品）**：Shadow 完成后写入一个新 span
   `chat.router_shadow`，attributes 至少含 `shadow_route/need_clarification/status/
   latency_ms/adapter_version/agreement`（`agreement` 需要能拿到 Main 的 `route` 才能算，
   若 Main 早于 Shadow 完成，直接比较；若时序上 Shadow 先完成，span 记录 Shadow 自己的
   结果，`agreement` 留空，Batch 2 建表后统一在持久化层计算，不强求本批的 span 完全对齐）。

## 8. 测试要求

- `test_shadow_router_contract.py`：prompt 构建函数逐字符匹配官方格式；输出解析对合法/
  非法 JSON、缺字段、`need_clarification` 与 `route` 不一致等场景的校验逻辑。
- `test_shadow_router_isolation.py`：**核心验收项**——注入一个抛异常/超时的假
  `LoraRouterClient`，断言 `run_chat_stream` 的 SSE 事件序列和最终回答内容与 Shadow 关闭时
  **逐字节一致**（Shadow 失败不可见）；断言 Shadow 抛出的异常不会传播到 `run_chat_stream`
  的调用方。
- `test_shadow_router_concurrency.py`：并发限制生效（超过 `max_concurrency` 的请求 Shadow
  直接 `status="error"`，不排队阻塞）。
- `test_shadow_router_flag.py`：Flag 关闭时，`LoraRouterClient` 不被装配（容器里没有这个
  实例，或实例存在但从不被调用——用 mock 断言调用次数为 0），不引入任何延迟。
- 全量 `pytest -q` 0 failed/error；`ruff check` 全绿；`ruff format --check` 对本批文件全绿
  （仓库级既有 32-33 文件格式漂移不属于本批）。

## 9. 手工验证

1. 起真实服务，Flag 关闭，跑一遍 Knowledge Workspace 黄金问题，确认行为和响应时间与本批
   改动前的基线（截图/trace 对比）逐字节/近似一致（模型未加载，无额外开销）。
2. 起真实服务，Flag 打开，实测一次真实 doc 类问题和一次真实 db 类问题（带订单号），确认
   用户收到的回答/SSE 序列不受 Shadow 影响，同时在日志/span 里能看到 Shadow 的预测结果、
   延迟、`agreement` 判断。
3. 人为构造 Shadow 超时场景（如临时把 `timeout_seconds` 调到 0.01），确认用户请求正常完成，
   Shadow span 记录 `status="timeout"`。
4. 对比 Flag 开启前后的 Main 路径 p95 延迟（哪怕只是本地手工测 10-20 次取分布），确认无
   显著劣化（异步不阻塞的设计假设需要用真实数据验证，不能只信代码逻辑）。

## 10. Gate

- [ ] Shadow 关闭时零行为/零延迟影响（手工验证 1 项 + 专项测试）
- [ ] Shadow 失败/超时/非法输出不影响用户可见结果（专项测试 `test_shadow_router_isolation.py`
      全绿 + 手工验证 3 项）
- [ ] 并发限制生效
- [ ] 官方 prompt 格式逐字符落地，输出解析校验完整
- [ ] 全量测试 + lint 全绿
- [ ] Knowledge Workspace 零回归（`/qa`/`/dialogue` 手工回归）

## 11. 阶段报告格式

`docs/reports/router-shadow-flywheel/batch1_report.md`：改动文件清单、Shadow 关闭/开启
两种模式的手工验证 trace、p95 延迟对比数据、真实 Shadow 调用的 span 记录截图/日志摘要、
遗留问题。

## 12. 提交纪律

Codex 完成实现后不得 `git add`/`commit`/`push`，完成后停止并等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：本计划已获业主批准。

```text
# Codex 任务书：Router Shadow Batch 1 — LoRA Router 加载与 Shadow 双流

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 1，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/router-shadow-flywheel/00_master_plan.md（总纲，重点 §3、§4、§5、§9、
   §12 第 2/3/4 项——里面有真实测得的 LoRA 延迟数据和官方 prompt 格式，不要自己另外猜测）。
2. 通读 docs/plans/router-shadow-flywheel/01_shadow_router.md——本批唯一实施依据。
3. 复读 apps/api/app/domain/routing/router.py 的 decide_route() 和
   apps/api/app/application/chat_service.py 里 router_query 产生的那一段编排代码。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动（向量去重组、business.*
   前端组、Business Workspace Batch 6 相关文件等）不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- decide_route() 函数体一个字不改；SSE 事件契约（schemas/events.py）FROZEN，Shadow 不产生
  任何用户可见事件。
- LoRA 推理 prompt 必须用工单 §4 给出的官方格式（单条 user 消息，不传 system），这是主计划
  §4.2 实测验证过的格式，不要自创或使用"更常见"的 system+user 分离格式（那个格式实测准确率
  只有 78%，比官方格式低 15 个百分点）。
- Shadow 调用必须 fire-and-forget（不 await），失败/超时/异常必须被完全吞掉，绝不能让用户
  请求因为 Shadow 出问题而变慢、报错或收到不同的回答。这是本批最重要的验收项，测试要往狠了写
  （故意让 Shadow 抛异常、故意让它超时，确认主流程纹丝不动）。
- 并发限制用 Semaphore，拿不到信号量直接标记失败，不排队等待。
- Feature Flag 默认关闭；关闭时不加载模型、不占用任何额外资源。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警（本批文件）
- git diff --check 无空白错误
- Shadow 隔离性专项测试全绿（异常/超时注入场景）
- 工单 §9 手工验证 4 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. docs/reports/router-shadow-flywheel/batch1_report.md（格式按工单 §11）。
3. 停止，等待 Claude 复核。
```
