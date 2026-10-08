# 2026-09-10 知识问答与牌号查询故障诊断

> **最终进展**：T03 原问题已通过真实数据链路验收，19 行 × 7 列、133 个单元格与 19 条行引用均与原 Excel 一致。完整故障链、Owner 单独批准的 admin 采购款权限和最新验证边界以[正式修复验收报告](2026-09-10-record-query-runtime-repair.md)为准。

> **后续深查纠正（同日）**：本报告首轮没有追到实际文件来源，关于“T03 需要重新确认来源和字段”的结论不完整。T03 的 19 行与七个字段均已存在于已发布“采购款”知识库《7.22采购款.xlsx》，原文件和现有只读精确检索相符。根因是普通聊天清除显式选库参数，而业务文件分支仍要求这些参数，导致已有文件查询能力无法进入。Owner 已接受[自动来源绑定修复](../decisions/2026-09-10-automatic-record-source-binding-repair.md)；数据证据见[追溯报告](2026-09-10-t03-published-data-trace.md)。以下保留首轮诊断过程，不应把首轮的能力缺口描述当作最终结论。

结论：这是多个模块的问题叠加，不能用“服务健康”或“测试通过”宣告问答可用。已确认并修复检索冷启动超时、业务标识被重复要求、未注册查询被误报缺条件，以及知识检索底层失败记录缺失。知识问答的语义回答能力、按牌号查询的数据接入仍有缺口。

## 真实证据与结果

所有时间为 Asia/Shanghai。用户已明确授权“按现有权限复现并验证修复”。诊断使用实际 `apps/api/.venv`、原账号当前有效身份、原会话归属和原授权资源；模型目的地为系统已配置智谱，本地检索保持固定发布版本与权限校验。诊断关闭会话写入、受限 replay 捕获和 bad-case 自动写入，结果单独放在 `logs/knowledge-runtime-diagnosis/`。这是隔离进程中的真实 API 函数/服务链复现，不等于浏览器完整交互验收；未伪造模型响应、放宽授权或改用其他数据源。

| 症状 | 证据 | 结论与状态 |
| --- | --- | --- |
| 张三问出差住宿标准，返回知识问答失败 | 原请求 `a1c503e2-f06a-4797-840c-c8af85ead776`，16:49:20；授权通过，最终 `KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE` | 原日志没有保存底层工具错误，不能事后声称读取到原请求的 `TOOL_TIMEOUT`。同问题在真实复现中确定出现冷启动超时，详见下表。 |
| 同问题间歇成功 | 诊断 `38ad76c9-64c3-4728-adac-2d30e429851a`，工具耗时 9.34 秒，`DELIVERY_PLAN_READY` | 发生在修复前，说明问题不是永久不可达；单次成功不能视为修复。 |
| 冷启动失败被复现 | 诊断 `021731c8-ba97-4988-ae0c-ee5c6fd59116`，工具 `timeout / TOOL_TIMEOUT` | 明确落在 Execution 的检索/重排阶段。 |
| 提前初始化后验证 | 诊断 `7c5cebb1-9bc3-491e-be3e-ba247f7f5cbd`，工具 6.52 秒，`DELIVERY_PLAN_READY`，4 个引用 | 确认此问题在本次修复后检查中通过检索与交付，未证明所有知识问题、并发与多库负载都通过。 |
| admin 提供 T03 仍被追问分析对象 | 原请求 `0dff2751-f479-4db3-bd2d-b9514cb30ee1`，16:50:42；pending 中业务标识存在，但缺失 `entity` | 已修复确定性槽位解析。详见独立[路由诊断](2026-09-10-business-identifier-routing-diagnosis.md)。 |
| 修复路由后仍提示缺少订单号/牌号 | 真实诊断 `ad0fc771-e29e-493b-be35-f048d259f0ba`，已进入 `db` | 当前 Catalog 没有 `order_by_brand`。已修复错误提示和失败投影；未新增该查询能力或来源绑定。 |
| 张三问“你好啊？你是谁啊？”被要求补充任务 | 截图对应 9 月 3 日旧请求；本次诊断 `ef6e4bef-f95a-4b42-a7be-bf3d0033830a` 返回正常自我介绍 | 当前此次验证通过，无工具调用。不能把历史候选失败归为今天模型整体离线。 |

沙箱内的一次 `KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE` 不计入真实服务故障，因为相同调用在获得授权的网络环境中可以成功。

### 知识检索耗时

| 阶段 | 失败复现 | 修复后检查 |
| --- | ---: | ---: |
| 本地重排模型加载 | 12.31 秒，在工具调用内 | 11.49 秒，在请求开始前 |
| 召回 Planner | 0.51 秒 | 0.42 秒 |
| 重排（包含该阶段内的加载） | 18.66 秒 | 5.97 秒 |
| RetrievalService | 19.41 秒 | 6.45 秒 |
| 知识工具终态 | `TOOL_TIMEOUT` | `ok`，6.52 秒 |
| 全请求耗时 | 33.03 秒 | 18.64 秒（不含初始化） |

`knowledge.answer-policy@1.1.0` 的共享执行预算为 10 秒。本地模型以前在首次调用时才加载，该成本算入预算。anyio 的同步工作线程默认受取消屏蔽，因此 UI 等待时间还可能超过名义 10 秒，随后在下一次异步检查处收到取消。原请求进程日志也出现首次 CrossEncoder 初始化，但没有持久化工具终态，因此原请求的低层错误仍只能作为有力关联，不能还原为已记录事实。

## 已实施的最小修复

1. **Execution / 重排初始化**：启用且非 shadow 的现有重排实例在 API lifespan 完成前加载，并使用固定合成文本做首次预测。关闭或 shadow 时不加载。预热幂等，失败记录明确降级并在本进程内保留原候选顺序，避免每次问答重试冷加载；符合原可选 reranker 的降级语义。10 秒预算未改变。
2. **Query Routing / 确定性槽位**：仅当 Goal 全部为 `business.order.lookup`，且候选实体 mentions 完整匹配已确定的业务标识时，不再增加额外 `entity` 要求。未知企业、错误标识、复合分析仍按原门禁处理。
3. **DB 查询结果与交付提示**：已识别有效条件但 Catalog 未注册对应查询时，返回并审计 `query_not_registered`，提示“已识别查询条件，但当前数据源尚未配置对应查询能力。”执行投影为失败且 0 次调用。真正缺条件仍使用原 `no_db_slots` 语义。
4. **运行诊断日志**：在知识批次被释放前记录安全的 request/trace ID、tool ID、status、error_code。对外仍为既有失败结果，不记录问题、证据正文、scope、凭据或异常正文。

没有新增业务能力、开关、SQL、DB schema 或 SSE/DTO 字段。现有开关与 `.env` 值保持不变；沿用 `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=true`、`FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=true` 及已启用非 shadow 的重排配置。依赖原授权、快照、Evidence 和重排模型。初始化修复需要 API 重启或开发服务完成热重载；无需重建索引。回滚应撤销本次对应代码补丁并重启；不得关闭数据控制或偷偷恢复旧问答链。

## 尚未恢复的能力

### 1. 面向问题的知识回答

当前 Container 给 Fixed E0 装配默认 `BatchFirstDocumentAnalysis`，内部是 `StructuralAnalysisStrategy`。文档分支把 `content.text` 直接作为 `exact_excerpt` Claim，随后进行证据核验和交付。它能够给出原文片段，却没有接入针对用户问题的语义归纳、适用条件区分及必要澄清。路由和选库调用了模型，不代表最终回答调用了语义回答策略。

本次住宿问题的引用实际包含境外差旅规定、出差规定、单行地区标准和考勤审批；仅有相关原文不能证明已经正确回答“普通员工住宿标准”，也不能在没有地点/适用条件的情况下直接认定某一个金额。

另外，本次隔离验证采用兼容 `stream=False`；当前 `chat_response_from_stream` 只收集 `AnswerDeltaEvent`，不把 `AnswerView` 转成 answer 字符串，因此成功结果的 `answer` 为空、引用非空。正式页面消费 AnswerView，不能据此断言页面为空。本次确认的是链路终态与引用，尚未完成页面回答质量验收。

后续应在现有 Analysis 端口补齐经过证据核验的知识回答策略，继续通过统一 Delivery；先形成可审阅的策略/验证方案，不能简单切回旧链或绕过 Claim 校验。

### 2. 按牌号查询订单与销售记录

实际 QueryCatalog 仅注册 `sales_order`、`express_order`、`express_by_order`、`express_by_driver`，没有 `order_by_brand` 或 `brand_info`。现有查询来源为配置的只读 Oracle 槽位。`all_authorized` 没有显式 KB/document/attachment refs 时走 DB，与当前 `GoalExecutionResolver` 合同一致。

需要 Owner 确认 T03 记录的权威来源及成交方式、销售/采购金额等字段口径，再注册对应受控查询；如实际数据来自已发布文件，应按经确认的资源选择/绑定合同接入。不能用自动跨库回退或任意 SQL 代替这个缺口。

### 3. 其他运行风险与证据限度

- 主 GLM 合成请求 HTTP 200（3.94 秒）、云 embedding 合成请求 HTTP 200（0.47 秒）；本地 Ollama 健康端点仍在 8.14 秒超时，但它不直接参与专用路由/附件 GLM-only 调用，不能据此解释这两条链失败。
- 15:46 的附件分析失败记录为 `proposal_map / glm-5.1 / LLMGenerationError`，总耗时 64.344 秒；日志未保留低层原因，不能仅凭耗时认定超时。此附件分析问题不在本次冷启动补丁的覆盖范围。
- API ready/health 200 仅说明服务和容器状态；不验证回答质量，也不验证每种真实业务查询能力。
- 预热消除了首请求加载成本，不保证 CPU 并发、多库共享锁或更多候选时仍满足 10 秒预算。尚未调整已批准预算，也没有宣布这些负载验收通过。

## 验证口径

仅运行受影响模块测试，使用实际 `.venv`，未运行全量测试。每个修复分别覆盖故障分支与原授权/关闭/降级行为。真实服务验证与单元测试分开报告，不能以局部绿灯代替全系统可用性。

| 局部验证组 | 结果 |
| --- | --- |
| `test_reranker_startup.py`、`test_container_wiring.py`、`test_multi_kb_parallel_retrieval.py` | 92 passed |
| `test_reranker_startup.py`、`test_health.py`、`test_api_boundary_authorization_p0.py`、`test_query_log_stream.py`、`test_report_schedules_api.py`、`test_understanding_resolver.py`、`test_goal_routing_service.py`、`test_operating_analysis_service.py`、`test_routing_preference_policy.py` | 186 passed；包含之前全局 Python 验证过的 115 条路由用例在实际运行环境中的复验 |
| 安全失败日志、selected scope、Fixed E0 primary contract | 47 passed |
| 未注册 DB 查询、Catalog/policy、legacy projection 等相邻模块（两轮） | 40 passed + 60 passed |

以上批次有重叠，不累计为不重复测试数。Python 改动通过 Ruff，相关差异通过 `git diff --check`。预热独立说明见[启动预热报告](2026-09-10-reranker-startup-warmup.md)。

运行服务日志已观察到重排模型加载/合成预测完成后 `Application startup complete`；本地 `127.0.0.1:5100` 的 healthz、readyz 均返回 200。开发服务会随其他并行工作继续重载，此处状态只代表检查时刻，不能代替真实页面或完整功能验收。
