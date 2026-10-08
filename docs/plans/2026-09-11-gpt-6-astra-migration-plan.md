# GPT-6 Astra 项目迁移计划

日期：2026-09-11。状态：`PROPOSED`，用于实施评审；不是切流批准。

建议通过现有模型接口接入 `gpt-6-astra`，按附件 Analysis、Query Understanding、通用生成三个批次迁移。保持五层主链和服务器治理，保留轻量任务的现有模型。文档 RAG 主链引入 Astra 语义分析另列扩展批次，因为目前该路径使用确定性分析策略，单改模型配置不会改变它。

本次只制定计划、核对官方资料和代码，不修改运行配置、不调用付费模型、不执行迁移。检查基于 `main` / `df349ae6` 加当前未提交工作区；配置、路由、容器、文档和前端均已有其他改动，不能将该 HEAD 单独视为可复现基线。未运行测试，未验证账号权限、区域可用性或实际延迟。

## 1. 已核实的兼容要求

官方目标 ID 为 `gpt-6-astra`；支持流式输出、结构化输出。推理档位为 `low / medium / high / xhigh / max`，不支持 `none`。本项目从 GLM 的关闭 thinking 配置迁移，应从 `low` 开始实测，不能把两个厂商的推理设置视为等价。[模型说明](https://developers.openai.com/api/docs/models/gpt-6-astra)

Astra 请求需移除 `temperature`、`top_p`、`top_logprobs` 等不支持的参数。Chat Completions 可用于兼容调用；Astra 工具调用需要 Responses。本计划选择独立 Responses 适配器，首轮不向模型开放工具。[官方迁移指南](https://developers.openai.com/api/docs/guides/latest-model)

Responses 的结构化格式使用 `text.format`，响应使用 typed output，不能沿用 `choices[0]` 解析；显式 `store: false` 关闭 response storage。它不等于账号获得 Zero Data Retention。本项目保持服务器单次记忆读取，不引入 `previous_response_id` 或 Conversations 作为第二套会话记忆。[Responses 迁移说明](https://developers.openai.com/api/docs/guides/migrate-to-responses)

## 2. 仓库现状与迁移边界

| 现有接入点 | 检查结果 | 迁移处理 |
|---|---|---|
| `apps/api/app/infrastructure/llm/generator.py` | 自行用 urllib 调 GLM Chat Completions；发送 `temperature/max_tokens/thinking`；解析 choices/delta；具备 GLM/Ollama fallback | 新增独立 Astra 适配器，复用 `Generator` 协议，保留旧 provider |
| `apps/api/app/infrastructure/llm/factory.py` | 多个 builder 硬绑定 GLM；`provider_order` 当前不是通用的顺序路由器 | 在现有 factory 按用途显式选 provider；只改模型名或追加 provider_order 不足以完成迁移 |
| `build_semantic_understander` | 专用 `glm-5.1`，JSON 输出，默认 45 秒、1024 输出 token，无内部重试 | 独立迁移候选生成；服务器 resolver/validator 继续决定正式路由 |
| `build_attachment_semantic_completion` | 专用 `glm-5.1`；`AttachmentSemanticCompletionPort`；不截断、每次调用有预算、无静默 fallback | 优先接入 Astra；保留 complete(request) 接口和 no-truncation 保证 |
| 通用 `self.generator` | 注入 `AnswerService`、`BusinessService`，也可能被兼容语义理解路径使用 | 接线验收先区分 active/compatibility；切换前验证影响范围 |
| 文档 RAG primary | container → `AnalysisShadowRunner` → `StructuralAnalysisStrategy`，不注入通用 generator | 不得宣称改 `GLM_MODEL` 已升级该路径；见独立扩展批次 |
| 改写、标题、工作区分类、知识库候选重排、Profile 草稿 | 具有独立用途、模型和短预算；例如标题 5 秒/64 token，工作区分类约 3 秒 | 首轮保留；确有质量收益后逐项评测，禁止统一替换为高成本旗舰 |
| Embedding、向量库、CrossEncoder、OCR | 独立能力；本地 `.env` 的 embedding 为 `embedding-3` | 不属于生成模型迁移，不重建索引，不替换 OCR 或检索模型 |

本地 `.env` 已确认 `GLM_MODEL=glm-5.1`。本地 YAML 中 understanding/attachment 也为 `glm-5.1`，decompose 为 `glm-4.5`，rewrite 为 `glm-4-flash`；通用生成预算为 2048 token、字符上限 65536。以上是文件配置检查，不是运行中进程有效配置证明；环境变量和 `V2_CONFIG_FILE` 仍需在实施前核验。

架构依据：[五层 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)、[可替换边界](../architecture/experimentable_rag_boundaries.md)、[运行手册](../architecture/system_operating_guide.md)。历史类名含 Shadow 不表示当前流量也是 shadow；以容器真实接线和运行手册为准。

## 3. 目标接线与实施规则

主链继续是 `Query Routing → Execution → Evidence → Analysis → Delivery`。

- Query Routing：Astra 只返回语义候选；订单号、时间槽、授权资源、Goal 和澄清终态继续由服务器决定。保持单次记忆读取。
- Execution：现有 PlanExecutor 执行已授权能力。首轮 Astra 请求不含 tools，不引入托管检索、自动 SQL、模型自主循环或第二套 agent 编排。
- Evidence：保留来源、版本、授权、充分性及唯一引用身份。换模型不改变证据准入。
- Analysis：通过已有 completion/strategy 边界使用 Astra，候选必须再验证；缺证据走现有 typed limitation/refusal/replan。
- Delivery：继续消费验证结果；前端不接收供应商原始事件，不从 Astra 自由文本推导事实或第二套引用。

新增文件建议为 `apps/api/app/infrastructure/llm/openai_responses.py`，提供同步 generate/stream_generate 所需的薄适配器；附件 complete 适配器独立保留预算与失败语义。无需重写所有 provider，也不扩建通用插件框架。

优先沿用现有 HTTP 依赖方式完成最小传输实现；若 SSE 解析、取消或 SDK 支持使官方 SDK 更合适，在该适配器批次选择并固定经验证的版本，同时更新依赖。不能把全项目异步重构混入迁移；也不能在事件循环中新增阻塞 HTTP。测试必须覆盖当前调用方的线程/取消边界。

请求构造和响应归一化集中在基础设施层：

1. 发送独立 OpenAI 凭据、目标 model、input、`reasoning.effort`、输出上限和 `store: false`；不发送 GLM 专用 `thinking`。凭据只从 `.env` 读取，不暴露给 health、trace 或前端。
2. 内部预算明确“可见答案预算”和“提供方总输出预算”的关系。先保留当前调用总预算，实测是否被 reasoning 挤占；需要提高预算必须同时审查成本和时限，不能将 64/1024/2048 原样当作可见输出保证。
3. JSON 请求先保持当前 DTO 语义和 JSON 校验。若启用 strict JSON schema，从既有契约生成 provider 兼容 schema；不能为了通过 schema 而删除业务字段。模型 refusal、缺失字段、截断和空输出不算成功。
4. 普通文本解析 typed output；流式只消费文本增量，处理成功、失败、不完整和异常断流。禁止把 reasoning 内容作为答案发送。供应商事件在后端归一化，既有 SSE 合同保持一致。[官方流式说明](https://developers.openai.com/api/docs/guides/streaming-responses)
5. 401/403、无权限模型、参数错误不重试；429/暂时故障在剩余总时限内有限重试。避免 HTTP SDK、适配器、业务层三重重试。附件沿用每次 completion 单次尝试。
6. 现有 FallbackGenerator 会在流异常后调用次 provider，新 Astra 路径不得因此把两份答案拼接。未发送正文时才可按批准策略降级；已经输出正文时显式终止，或使用已批准的整体替换协议。当前协议不支持安全替换就终止。
7. 记录 model/provider、调用用途、配置/提示词版本、token usage、reasoning tokens、可用的缓存统计、TTFT、总耗时、失败和重试；沿用 request/trace/release/scope/profile 身份。失败尝试的费用不能当作零，usage 缺失标记 unknown。

## 4. 分阶段工作包与验收

阶段编号 M0–M5 只属于此次模型迁移，不替代仓库 P0–P5 阶段门禁。工作量为计划估算，非实测承诺；核心迁移预计约 6–10 个工程工作日，另计 owner 审核、账号开通和观察窗口。

| 阶段 | 交付内容 | 主要文件/接入点 | 完成门禁 | 估算 |
|---|---|---|---|---|
| M0 基线与设计 | 确认当前未提交修复基线；保存非敏感配置及 frozen dataset hash；明确三个用途的契约、出口、预算和失败策略；形成短 ADR | `docs/decisions/`、factory/container、既有 domain ports | Owner 确认用途与阈值；可复现基线；账号/端点/数据范围具备验证条件 | 1 天 |
| M1 Responses 适配器 | 薄 provider、typed 配置、请求/响应/usage 转换、流错误与预算处理、工厂选择；所有开关完备 | 新 adapter、factory、config/app_config、两份 YAML、`.env`/example、适配器测试 | fake HTTP 覆盖完整；默认关闭完全恢复旧路径；少量脱敏真实请求验证成功 | 1–2 天 |
| M2 附件 Analysis | Astra complete 实现与用途专用配置；复用 proposal/verification/targeted 调用边界 | attachment completion、container、附件策略/验证测试 | 全文不截断；claims/citations 闭包；超时/缺证据失败封闭；GLM/Astra 同证据对照 | 1–2 天 |
| M3 Query Understanding | Astra JSON 候选接入 LlmSemanticUnderstander；保持服务器裁决 | factory、understanding prompt/resolver tests、container wiring tests | 模型不能覆盖业务号/时间/授权；无第二次记忆/模型调用；真实理解评测达标 | 1–2 天 |
| M4 通用生成与端到端 | 分清实际调用路径后切通用 generator；完成 streaming/fallback/usage 兼容 | factory、Generator、AnswerService/BusinessService 接线及既有 SSE 测试 | 不重复输出；引用一致；禁用回退通过；整体成本和响应时间达标 | 1–2 天 |
| M5 发布与回滚演练 | 按用途、按已批准环境逐步开启；记录发布版本与验证报告；演练关闭与重启 | 配置、`docs/reports/`、运行手册 | 所有必需门禁绿色；Owner 批准流量切换 | 1 天及观察期 |

M2、M3、M4 每批只变一个用途。M1 允许向测试工具显式注入 Astra adapter，但不得因 provider 可构造就默认切换线上所有 builder。每批按一个模块拆分约 300–500 行的可评审改动，必要时再分传输、配置与接线补丁。

三方分工：Claude Code 按既定治理产出/确认接口、配置契约、测试骨架和 ADR；Codex 实施边界内 provider、factory、SSE 适配和回归补丁；Owner 决定业务语义、关键路由/隔离/引用审查、阈值及切流。该分工是未来执行安排，本次未启动其他代理。

## 5. 文档主链语义分析扩展：单独立项

如果目标还包括“知识库回答由 Astra 完成新的证据分析与解读”，M0 必须明确该目标，随后执行独立扩展批次 D1。它不属于仅替换现有 GLM provider 的完成条件。

目前 `AnalysisShadowRunner.__init__` 将 strategy 标为具体 `StructuralAnalysisStrategy`，默认预算为 15 秒。不能直接替换为一个可能运行 60 秒的生成器，也不能把旧 AnswerService 插入 Delivery 绕过验证。

D1 先由 Claude Code 定义/收紧 Analysis strategy protocol 和现有 DTO 映射，Owner 确认业务范围与时限；Codex 再实现受 Evidence 约束的 Astra 候选策略。复用 ClaimVerifier、VerifiedSnapshotBuilder、Evidence citation identity 和确定性 Delivery。结构化策略保留为经批准的关闭路径，provider 故障是否允许降级必须有显式结果。跨两个层合同的改动必须有新 ADR 和 Owner 审查。

为 D1 单独设置默认关闭的 `FF_V2_ASTRA_DOCUMENT_ANALYSIS_V1`（建议名），测试缺证据拒绝、事实/推断分类、数字来源、引用校验、15 秒现状与新预算的兼容、关闭回退及真实文档评测。预计另需 3–5 个工程工作日，契约审查后再细化。

## 6. 配置与回滚设计

建议按三个现有用途分别增加开关：

| 建议开关（尚未实现） | 实际守卫位置 | 关闭后 |
|---|---|---|
| `FF_V2_ASTRA_ATTACHMENT_ANALYSIS_V1` | `build_attachment_semantic_completion` | 恢复原专用 GLM，继续不截断、无自动 fallback |
| `FF_V2_ASTRA_QUERY_UNDERSTANDING_V1` | `build_semantic_understander` | 恢复原专用 GLM 和原路由失败策略 |
| `FF_V2_ASTRA_GENERATION_V1` | `build_llm_generator` | 恢复原 GLM/Ollama 配置和对应兼容路径 |

每个开关都须有 FeatureFlags typed default false、根 `.env` 紧邻中文说明、`.env.example=false`、local/example YAML 完整镜像，以及 default-off/local-on/on/off/依赖与同步测试。本地该阶段完整验证时 `.env=true`，其余阶段按明确意图保持关闭；本计划没有创建或设置这些开关。

建议参数含 `OPENAI_API_KEY`、`OPENAI_MODEL=gpt-6-astra`，以及各用途的 reasoning effort、总输出预算、deadline。密钥只在 `.env`，示例留空；不要改写 GLM_API_KEY/GLM_MODEL 充当 OpenAI 配置。reasoning 首轮统一 low 以建立基线，附件复杂分析单独比较 medium，达标才选用。

配置注意：FeatureFlags 由 Settings 环境变量守卫；当前 AppConfig 会实际读取 example/local YAML 并展开 `.env` 和进程环境变量。因此“YAML 仅审计镜像”适用于开关，不代表现有 llm YAML 不参与运行。新增用途参数通过明确的环境变量引用接入，不改变旧 GLM 配置优先级。

回滚流程：关闭对应 Astra 开关 → 恢复该用途的批准配置快照 → 重启 API 及实际持有配置缓存的相关 worker → 发起新请求确认 provider/模型/引用及终态。对已经开始的请求保持配置快照；发生越权或证据验证问题立即终止并 fail closed。旧 provider 保留到 Owner 批准切流和回滚窗口完成。

## 7. 验证、阈值和真实模型评测

现有 `tests/evaluation/test_query_understanding_v1.py` 明确禁止模型/数据库/检索调用，只校验冻结语义候选下的策略。它通过不能证明 Astra 理解准确。新增一个显式执行的离线 provider 对照入口（建议 `scripts/evaluation/compare_llm_providers.py`）；不恢复运行手册中已退役的 live shadow sidecar，不在每个用户请求旁额外跑一条链。

离线对照固定同一组已授权、脱敏输入及 Evidence，保存数据集 hash、实际工作区版本、模型、prompt/config 版本、每例结果、token/cost 和延迟。第一轮仅更换 provider 及必须的参数；第二轮才单独调 prompt 或 reasoning。新坏例进入独立回归集，不修改 frozen eval；train 隔离仍执行原有重叠检查。

| 验证维度 | 关键样例 | 建议通过标准 |
|---|---|---|
| 授权和确定性 | RD 业务号、时间缺槽、多租户/角色、未授权源、字段隔离、附件过期 | 保护用例 100% 通过；发现任何绕过立即阻止发布 |
| 协议完整性 | JSON 异常、拒答、空输出、输出耗尽、流中断、断网、429、401/403 | 成功必须完整有效；失败有明确终态；无拼接/重复输出 |
| 路由质量 | 单问、复合问、澄清恢复、目标资源、报告请求、模糊实体 | 相同评测集不低于批准的 GLM 基线；各关键类别单独达标 |
| 证据质量 | 附件全文/定点、冲突、数字单位、跨文件引用、恶意文档指令 | 引用可解析和关键数字可追溯；无无证据实质性结论 |
| 生成体验 | 中文短答、结构化结果、长证据、首字和完成时延 | 无新增截断；TTFT/p95 不超过用途 SLA；提升项由盲评证明 |
| 开关与回滚 | 缺 key、错 model、关闭、依赖缺失、重启 | Astra 关闭时零 Astra 请求；旧路径可工作；失败不放宽数据范围 |

保护条件继承仓库约束；语义准确率最低值、允许的延迟/成本涨幅、样本量和观察周期，由 M0 记录基线后交 Owner 确认，不能由本计划虚构为已批准阈值。质量评估避免只让 Astra 自评；附件 proposal 与 verifier 使用同模型时，需额外检查相关性漏检和人工抽检。

实施阶段的定向测试至少包括：`test_llm_streaming.py`、`test_generation_budget.py`、`test_semantic_understander_factory_v1.py`、`test_query_understanding_prompt_v1.py`、`test_understanding_resolver.py`、`test_route_model_failure_policy.py`、`test_attachment_semantic_completion_adapter.py`、附件分析/蕴含验证相关测试，以及新增 Astra adapter/config tests。

合并前在已准备好的项目环境执行仓库门禁：

```powershell
# 工作目录 apps/api：后端全量
python -m pytest
# 工作目录 apps/api：仓库冻结评测（app 可导入的项目环境）
python -m pytest ../../tests/evaluation
# 工作目录 apps/web：前端全量
npm test
```

如改前端/共享类型，补类型与构建检查；如改任何 SSE/DTO 字段，同一批更新 events.py、shared-types、web events.ts、sseParser.ts 和回归用例。本计划优先在 adapter 内兼容，不预设要改公共事件。记录基线已有失败与本次新增失败，不能以已有失败为理由宣称全量绿色。

## 8. 成本、前置条件与最终交付

截至检查日，官方标准价每百万 token：输入 $10、缓存读取 $1、缓存写入 $12.50、输出 $50；输入超过 272K 的整次请求存在额外倍率。[价格与长上下文说明](https://developers.openai.com/api/docs/models/gpt-6-astra)

用于预算直觉的假设：无缓存写入/命中、普通长度、一次调用 6000 输入和 1500 总计费输出 token，费用约 $0.135；1 万次这样的调用约 $1350。此为按公开单价计算，不是项目账单预测。附件 map/reduce/verification 可有多次调用，预算必须按成功任务汇总所有尝试和验证调用；不得把 reasoning tokens 从总计费输出中漏掉或重复相加。

实施前置条件：可用的 OpenAI API 项目和凭据、模型访问权限、可用端点/区域、已批准的数据外发范围、各用途费用上限，以及确定的当前代码基线。仅本 Codex 任务可选 Astra，不能证明后端 API 账号也能访问。首次验证使用脱敏样例；本轮不读取或展示凭据、不调用模型。

完成交付应包含：批准的 ADR 与配置版本；用途到 provider/model 的实测接线表；后端/前端/冻结评测结果；真实模型 A/B 逐例报告；成本与时延报告；开关当前 `.env` 值和前置依赖；重启清单；回滚演练结果；Owner 的切流结论。若未执行 D1，明确标注“文档主链仍使用 StructuralAnalysisStrategy”。
