# RAGFlow 跨库检索与答案稳定性溯源

日期：2026-10-12。目标：解释跨知识库检索和答案交付，识别 enterprise-rag-v2 的实际差距，并落实既有合同内的小修。

## 结论与调查边界

本系统已有授权跨库、请求级 embedding、RRF、全局重排、Evidence/Claim/Citation 核验与独立 Delivery。主要差距是普通全文召回、稀疏库候选预算、真实失败/降级的可观测性、同步工作响应预算和质量验收，不能概括为“缺跨库能力”或“全部是网络故障”。

使用所有者指定的 reverse-engineer-anything 技能。该技能要求完整源码仓库使用普通源码工具；本次检查官方固定版本源码和本地源码，未部署 RAGFlow，也没有反编译或 REA runtime 观测。RF/LOCAL 编号是本报告来源索引，不是工具 Evidence ID。不能从静态代码声称 RAGFlow 的生产成功率、准确率或 P95。

“跨库”指多个知识库/dataset；业务数据库 governed lookup/SQL scope 是不同能力，仍须保留本系统只读、行/字段与业务槽位控制。

## 固定版本

| 索引 | 版本 | 固定 commit | 对照范围 |
| --- | --- | --- | --- |
| RF026 | v0.26.4 | `cb93883f3f8c975eecb2fed81210effeb3bdb06f`，2026-07-07 | 本项目 2026-07-20 ADR 的参考版本 |
| RF100 | v1.0.0-rc1 | `14bb02ee4584c1ab18f0c722c48beecd6bbf9860`，2026-09-29 | 当前 release candidate 标准 Go 聊天与检索源码 |

本地检查当前脏工作树；不能假设 main/v0.5.1 包含所有修复。21 份上游源文件的路径、字节数、SHA256 与版本 commit 存在忽略目录 `artifacts/ragflow-audit-20261012/`。只读取相关 FF 配置和安全诊断，未导出密钥、Cookie 或私有正文。

## RAGFlow 怎么实现

**RF026-1：多库绑定与模型兼容。** `get_models:344` 载入 dialog.kb_ids，多 embedding model ID 不一致直接失败；`async_chat:717` 把完整 KB 列表及可选 doc_ids 传给一次 retrieval，再生成答案。[固定版聊天源码](https://github.com/infiniflow/ragflow/blob/cb93883f3f8c975eecb2fed81210effeb3bdb06f/api/db/services/dialog_service.py#L344)

**RF026-2：正文与向量共同召回。** `get_filters:121` 限定 KB/doc；`search:199` 组合 MatchText、dense 与加权融合。`retrieval:549` 对统一候选集重排、稳定排序、阈值过滤与分页，available 条件限制可用块。它不是本系统逐库 RRF，不能照抄权重或推断所有库均衡覆盖。[固定版检索源码](https://github.com/infiniflow/ragflow/blob/cb93883f3f8c975eecb2fed81210effeb3bdb06f/rag/nlp/search.py#L549)

**RF100-1：标准聊天链与输出门槛。** `getModels:2327` 校验 embedding；`:895` 构建多 KB RetrievalRequest；`:1027` 装配知识上下文，`:1055` 处理已配置空响应，`:2809` 裁剪预算，`:1272` 发模型增量，`:1479` 最终装饰引用。可选 query refinement 失败记录并保留原问题。该标准链没有本系统同等逐 Claim 交付闸门，两者“有文本返回”与“事实核验成功”的口径不能直接比较。[当前聊天源码](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/chat_pipeline.go#L895)

**RF100-2：稳定排序的含义。** `Retrieval:214` 对同分稳定排序；`:617` 依后端选择融合，再重排、阈值过滤和分页；`:1002` 传 KB/doc filter。它确保排序规则，不能保证模型答案、语料版本或供应商波动不影响内容。[当前检索源码](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/nlp/retrieval.go#L94)

**RF100-3：引用定位不是事实证明。** `InsertCitations:68` 比较句子与 chunk 向量以插入定位标记，编码失败或无向量时可保留答案；不等于本系统逐 Claim 拒绝机制。适合参考编号和引用定位，不能替换权限、数字约束与事实核验。[当前引用源码](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/citation.go#L55)

**RF100-4：正文增量、最终引用和错误分开。** `streamChatbotTurn:498` 区分 delta、最终引用和 pipeline error；已增量发完整正文时 final 可只带引用和完成信息，避免重复正文。生成异常走明确分支；源码不能证明代理传输不合批或所有持久化故障均恢复。[当前交付源码](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/bot_completion.go#L482)

当前版本还有可选 agentic harness。本次仅补查 dataset/model 绑定桥接，未完整审计 Agent 平台；标准链和 agentic 链不能混为同一条已实测流程。

## 本系统实际链路

```text
Query Routing：一次服务器记忆 → Goal → 精确请求范围
  → Execution：授权/Active Release固定 → 请求embedding → 逐库召回
      → RRF/身份去重 → 全局重排 → Coverage/token budget
  → Evidence：来源/版本/范围/充分性 → CitationCatalog
  → Analysis：候选Claim → 独立核验 → 移除不支持内容
  → Delivery：确定性AnswerView → 已核验正文SSE → 持久化
```

以下代码路径均以 `apps/api/app/` 为根。

| 本地索引 | 源码依据 | 已确认行为 |
| --- | --- | --- |
| LOCAL-SCOPE | `application/eligible_knowledge_base_resolver.py:53,128`；`authorized_knowledge_base_snapshot_service.py:103,229` | 已确认、未停用、有 Active Release 的库，绑定逐库制品与 source/index lineage |
| LOCAL-ENTRY | `application/goal_knowledge_search_tool.py:318` → `application/agent_tools.py:756` | Goal 与 Fixed E0 复用 retrieve_scoped，没有第二套五层编排 |
| LOCAL-FANOUT | `agent_tools.py:794,837,882,902` | 一次请求 embedding、逐库并发、一个全局重排；任一选中库运行失败整体拒绝 |
| LOCAL-FUSION | `retrieval_service.py:426,453,473` | per-KB Top20/Global Top30 配置意图，RRF k=60、lineage 去重、一次 global rerank，再 Coverage |
| LOCAL-LEXICAL | `domain/retrieval/planner.py:182,197,200` | 词法路径是 identifier；命中时选 exact，否则 dense，不是普通全文 BM25+dense |
| LOCAL-CONTROL | `agent_tools.py:941,949`；`fixed_e0_primary_runtime.py:196,264,543` | partial pack、Evidence/Citation/Claim/Delivery 控制保留 |

旧 Fixed E0 scope 最多 3 库，新 Goal scope 最多 10 库；画像语义 Top3 不是整个系统跨库上限。正式 retrieve_scoped 选中库运行失败整体拒绝是 2026-09-23 所有者决定；旧 AnswerService 兼容路径最多 3 worker，可披露局部运行失败，不能误认为正式链已支持这种降级。

相关 `.env` 意图均 true：snapshot pinning、semantic routing、identifier hybrid、authorized routing、global rerank、skill multi-KB、Fixed E0、multi-goal route/execute、evidence bundle/judge、普通无日期知识/主题匹配。配置不等于某条在线请求覆盖证明。9 月 Phase7“未接正式链”是历史结论，须结合后续接线 ADR 与当前源码。

## 实证差距与改进顺序

| 优先级 | 问题 / 差距 | 影响与处理 |
| --- | --- | --- |
| P0，已修 | 普通聊天吞掉模型/流异常及 EgressPolicyDenied，输出文案后正常 Done | 失败可能保存 complete。删除内层吞错，复用原 typed Error→Done 和 memory.fail_turn |
| P0，已修 | 两处日志把 direct_answer_no_tools 占位事件记成检索 | 共用 skipped-planner 常量；正式详细日志与 wrapper 一致，真实零命中检索仍 invoked |
| P1，所有者批准并已修 | 空库/稀疏库占均分配额，无候选回填 | 公平首轮后只从原授权候选稳定回填；保留 protected facts/identifier、所有选中库记录及运行失败整体拒绝 |
| P1，待 Retrieval 扩展评审 | 缺通用全文稀疏召回 | 用公司全名、稀有词、缩写/型号和改写 gold 测漏召回，再补范围内全文索引 |
| P1，待适配验证 | run_sync cancellation shielding 与外层 fail_after 响应不一致 | 优先 provider 原生 timeout 和受控慢工作测试；不能全局 abandon 后放任后台继续读 |
| P1，待预算/能力评审 | Routing 的严格 JSON 解析无格式恢复，知识候选/验证异常终止；附件已有一次有界恢复 | 结构化协议是额外可靠性要求。可评估只对格式错误在原预算/范围内恢复一次，恢复后完整重验；不能丢弃业务字段或重试拒权 |
| P1，待内部结果合同评审 | CrossEncoder 失败保留输入顺序，pack.reranked 却按类判定 | 区分 attempted/applied/degraded，既有 trace 记录固定安全原因，不泄漏 provider 文本 |
| P2，测量后决定 | SQLite 在 Python 全量过滤/cosine | 扩库/并发先测 rows scanned、CPU/内存/P95，不凭源码直接换平台 |
| 验收缺口 | frozen retrieval set 仅10条、pdf单库 | 无法覆盖跨库、来源覆盖、部分证据、拒绝正确性；不能估计相差多少准确率 |

**配额最小复现（只读合成，无模型调用）：**

```python
from app.domain.evidence.rank_fusion import reciprocal_rank_fusion
from app.tests.test_cross_kb_rank_fusion import _item

full = tuple(_item("kb-a", "rel-a", f"c{i}", raw_score=1) for i in range(20))
for extra in ((), (("kb-b", ()),), (("kb-b", ()), ("kb-c", ()))):
    print(len(reciprocal_rank_fusion(
        (("kb-a", full), *extra), max_items=30, require_lineage=True,
    )))
# 修复前实测：20、15、10；修复后：20、20、20。
# 可用候选一直20，全局预算一直30。
```

`domain/evidence/rank_fusion.py:49` 按所有 group 均分，`:63` 超额跳过；`retrieval_service.py:439` 保留空 group。空库必须保留 attempted scope/授权/Release 证明，不能通过删除 selected KB 或忽略运行失败解决。

**响应预算复现：** `anyio.fail_after(.01)` 内默认 `to_thread.run_sync(lambda: time.sleep(.2))` 未在10ms退出。`domain/agent_run/budget.py:157` complete 仍核累计消耗，问题是响应晚，不能据此断言超预算可成功交付。

**重排降级依据：** `infrastructure/rerank/cross_encoder.py:92,102` 失败保留输入；`domain/retrieval/rerank.py:20` 结果无 outcome/reason；`retrieval_service.py:529` 按是否 Noop 判 reranked。应补内部可观测性再调模型。

**结构化协议依据：** `domain/agent_run/understanding.py:311,460` 一次模型调用、严格解析/置信度/原文范围检查；`application/attachment_semantic_analysis_strategy.py:402` 已有一次剩余预算内恢复；`application/knowledge_semantic_analysis.py:158` 仍要求关键语义字段、候选/验证故障终止。不能把普通文本模型直答的低协议门槛等同本系统核验质量。

**多目标拒绝依据：** `application/goal_delivery_projection.py:229` 任一目标 refused 会扣留其它成功目标。这是现有整体拒绝规则，不是本次网络/输出小修能自行改变的业务语义。

## 本次实施与验证

删除 `_generate_reply` 内部吞错，共用 `query_log_stream.RETRIEVAL_SKIPPED_PLANNERS`。生成调用前/部分正文后失败及非流式政策拒绝通过外层原安全 Error 投影；server memory 因 Error 不会写 complete assistant，并释放 writer。普通故障日志只保留 request_id/异常类型，避免 exception 链携带敏感 provider 信息。

所有者随后明确批准空闲配额回填，已修共同 RRF 函数：保留首轮结果身份与排序，预算不满时对已校验溢出候选按原 RRF/tie-break 稳定回填。集成回归确认20条候选传入一次全局 reranker，三个选中库（含两个空库）的 resource trace/attempted scope 完整，无局部运行失败标记。见 [配额决策](../decisions/2026-10-12-cross-kb-unused-quota-backfill.md)。

没有新模型、依赖、开关、DTO/SSE 字段或数据库迁移。API 重启加载；回退两个应用模块与 RRF 纯函数的小修并重启即可。关闭 Global 不等于回退共同 RRF，因为兼容 Evidence 也复用该函数。

最终整合：170项后端回归通过（10.55秒），包括聊天运行/线程/关闭/SSE、成功/失败 direct-answer、query log、空/稀疏/重复/受保护 RRF、全局重排、Fixed E0 多库与授权/故障隔离及 Execution/Evidence 冻结评估；46项前端 api/chat、sseParser 和 chat 状态回归通过。Ruff 检查及格式通过。测试数量不与前置重复运行相加。上游是静态溯源，本地合成/附件成功是单点证据，均不是长期稳定性或准确率验收。

通过已有桌面启动脚本 `-RestartApi -SkipMigrations` 重启加载；新的 API 进程 PID17992，`/readyz` 返回 config/runtime=true。随后真实 MCP `list_knowledge_bases` 成功返回7个库（mcp-knowledge-bases.v1），没有 MCP 写操作或新增私有模型调用。该在线检查证明重启和管理 API 连通，不冒充真实模型故障注入、语义准确率或性能基准。

```powershell
$env:PYTHONPATH='apps/api'
E:/python3.12.8/python.exe -m pytest `
  apps/api/app/tests/test_chat_service.py `
  apps/api/app/tests/test_chat_runtime_safety.py `
  apps/api/app/tests/test_sse_delivery_frames.py `
  apps/api/app/tests/test_direct_answer_no_tools_v1.py `
  apps/api/app/tests/test_query_log_stream.py `
  apps/api/app/tests/test_cross_kb_rank_fusion.py `
  apps/api/app/tests/test_multi_kb_global_rerank.py `
  apps/api/app/tests/test_fixed_e0_multi_kb_execution.py `
  apps/api/app/tests/test_knowledge_skill_selected_scope.py `
  tests/evaluation/test_execution_evidence_frozen_eval.py `
  -o addopts='' -q --disable-warnings `
  --basetemp artifacts/ragflow-audit-20261012/pytest-final
# apps/web 内：npm test -- src/api/chat.test.ts src/utils/sseParser.test.ts src/stores/chat.test.ts
```

当日 UTC query log 有16个唯一运行请求、9个 refused，原因包含路由无效、证据不足、资料许可和目的地址拒绝。这是混合代码/许可版本的排错样本，不计算可用率；多个原因码可能来自同一请求，不能加总。

## 下一轮验收

固定 code、模型、语料、角色、Release 与许可，纯聊天/单库/跨库/附件/数据库分别分桶，区分 success、partial、refused、error、cancelled。gold 覆盖空库/稀疏库、精确词/改写、多主体/版本、数字冲突、撤权/到期，标签由所有者审核，原 frozen eval 保持不变。

测 Recall/MRR/nDCG、必要来源覆盖、Claim 引用支持、正确拒答；不能只看 HTTP200/done。分段记录 routing、embedding、recall、rerank、verification、Delivery；首个进度、首个已核验正文与完成分别测量，重复样本后才报告 P50/P95。注入单库/模型失败、超时和断开，检查明确 terminal/error、worker 回收和持久化。

“公平首轮后回填空闲配额”已按所有者批准落实。下一项候选是范围内的一般全文召回，之后是有界格式恢复、真实重排降级指标与 provider timeout。新增能力、降级/拒绝及上线门槛继续按 AGENTS.md 所有者分工审核，不把调查推断自动改成业务规则。

## 2026-10-13：Router 分类、历史与确定性分支补查

复用上面的两个固定 commit，补查 Agent DSL 的 Categorize、Switch 和 Canvas 分支。
新增 12 份文件见本地 `artifacts/ragflow-audit-20261012/routing-source-manifest.json`，
逐份字节数和 SHA256 已核对；原标准聊天调查与本节各有来源清单。本节仍是静态源码
分析，没有部署 RAGFlow、重放它的真实配置或测分类准确率。上文“未完整审计 Agent”
现在补充到这些指定组件，不能据此宣称覆盖整个平台。

| 机制 | 固定源码行为 | 本项目对应边界及采用决定 |
| --- | --- | --- |
| 有限类别 | rc1 Categorize 把配置的类别、描述和示例写入提示，要求只输出类别；返回再与配置标签匹配 | 补齐现有 V2 family 的语义边界及 Goal 交付形状；模型不产生工具、数据范围或授权结果 |
| 版本差异 | v0.26.4 Python 按回答中标签子串计数择类，没命中选最后一类；同版 Go 已有精确匹配逻辑。rc1 Go 对引号/Category 前缀做规范化后精确、不区分大小写匹配，未知标签走配置默认类，未配置默认时取第一类 | 不采用子串计数或未知标签自动归类，也不能把 Python/Go 差异说成单一版本升级效果。本项目未知/无效输出保持明确终止 |
| 历史输入 | rc1 Categorize 从运行时取 history window，以 query 替换末条内容；默认窗口 1，只保留当前输入，更大窗口会带旧历史 | 先进行最小历史依赖判断，正文和父来源同步选择。窗口大小不能代替来源用途/有效期校验 |
| 决定下一步 | Switch 按配置顺序匹配第一组 AND/OR 条件，输出配置目标；未命中走默认。Canvas 把 `_next` 限定在声明的下游节点 | 保留现有确定性 RoutePlan、注册 Goal、能力允许集和 ScopeGrant，不引入 Canvas 或第二编排链 |
| 分类故障 | rc1 模型调用错误返回 Error；成功返回未知类才使用默认。其 scores 为选中类别 1、其它 0，未证明是校准置信度；没有合法 `_next` 会结束分支 | 保留真实失败码；不得把模型失败当拒权，也不照搬默认类别、静默结束或把 one-hot 当真实概率 |
| 标准聊天与 Agent 分开 | 标准 chat_pipeline 按 KB/Web/knowledge 配置控制检索，refine_multiturn 可选，生成仍可能带全历史并按 token 预算裁剪；它不是所有请求都先调用 Categorize | 当前入口继续使用本项目单份服务端上下文。当前 query 无旧内容不等于最终模型输入无旧内容，必须核对完整来源闭包 |

对应固定源码：
[rc1 Categorize 配置与提示](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/categorize.go#L174)、
[rc1 历史选择](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/categorize.go#L254)、
[rc1 标签与默认处理](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/categorize.go#L336)、
[v0.26.4 Python](https://github.com/infiniflow/ragflow/blob/cb93883f3f8c975eecb2fed81210effeb3bdb06f/agent/component/categorize.py#L105)、
[v0.26.4 Go](https://github.com/infiniflow/ragflow/blob/cb93883f3f8c975eecb2fed81210effeb3bdb06f/internal/agent/component/categorize.go#L83)、
[rc1 Switch](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/switch.go#L83)、
[rc1 Canvas 下游约束](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/canvas/multibranch.go#L121)、
[rc1 标准聊天历史](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/chat_pipeline.go#L1135)。

### 本次路由优化与实测

所有者提出公开常识走轻量回答、办公与敏感数据走核验。沿现有 approved taxonomy 和
direct_answer_no_tools 边界落实：以是否实际使用企业资料或工具区分，而非一句话是否
带“工作”字样。公开常识、问候和助手身份保留当前输入、原登录/敏感输入/模型网络
核验，选一个完整 conversation.social_reply Goal，使用 answer_only、不请求私有证据。
解释加例子是一个回答目的；业务指标原因、报告或其它独立目的保留原分类及所有约束。
附件、资料、订单等照原授权与 Evidence/Analysis 闸门；不能删除其条件来套轻量路径。

这次只补现有 shared V2 提示和安全诊断，没有按具体问题新增 if、弱化解析/权限、
切换模型或增加 provider 格式恢复调用。内部历史依赖输出收窄为 needs_history/confidence，
不是用缩小后的对象替代正式 RoutePlan。无效/低置信度明确 QUERY_HISTORY_SELECTION_UNAVAILABLE，
不再恢复旧资料重试；单个完整 JSON 代码围栏只做格式规范化，之后完整严验。

原会话实际验证：问候请求 `cad5cf1c-21a5-4c44-8c1f-ad76ee5713f4` 完成；
公开常识请求 `74649b05-f6fd-44b2-971d-c9cc50213240` 完成，日志明确
general_conversation / social_reply / DIRECT_ANSWER_NO_TOOLS，Execution/Retrieval=false。
SQLite 只读核验为 complete，552 字符，来源仅当前 conversation_turn，
document_lineages/attachment_bindings 均 0。依赖旧图片的
`ea64380e-9393-486c-8d67-e3b8c4ace282` 保留父来源并仍正确 egress_source_denied。
这是代表性运行证据，不能推广为分类准确率或所有办公任务均已验收。

最终分类/映射检查 221 项与前端相关 47 项通过；历史预判、网络、scope 和冻结评估的
201 项整合检查已通过，之后耗时测试文件 20 项通过，最终 QueryLog/聊天网络/收尾/scope
整合 109 项通过。多次运行有重叠，不累计总数。
未修改冻结评估数据。新的业务/知识库/附件成功任务没有在本节通过原账号重新发布
或扩大用途许可；其成功质量仍需带合法资料的实际验收。根因与逐次失败记录见
[连续会话调查](2026-10-12-assistant-availability-audit.md)。

## 2026-10-13：连续回答与记忆机制对比

按所有者“联系回答”的上下文，将目标理解为连续回答、多轮追问及记忆选择。
仍对照固定 rc1 commit `14bb02ee4584c1ab18f0c722c48beecd6bbf9860`；本轮补查
14 份源文件的路径、字节数和 SHA256 在 `artifacts/ragflow-audit-20261012/memory-source-manifest.json`。
这是源码结论，未运行 RAGFlow、未确认某个部署实例的配置或质量。

| 内容 | RAGFlow 实际机制 | 本项目已有实现及落地判断 |
| --- | --- | --- |
| 补全追问 | 标准聊天取最近 3 条用户问题；关闭 refine_multiturn 时只取当前问题，开启时用 FullQuestion 补全，失败保留原问题列表。Agent 有另一条可选 optimize_multiturn，默认取最近 3 条历史 entry 补全，不是 3 个完整对话回合。[标准聊天](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/chat_pipeline.go#L329)，[Agent 改写](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/agent.go#L643) | ConversationQueryAgent/QueryPlan 已做独立、近期追问、历史回忆与澄清，复用现有模块；业务编号与槽位继续确定性优先，不复制 RAGFlow 另一条改写链或拒权后降级 |
| 给模型的短期历史 | 标准聊天仍装配 messages 后按 token 预算裁剪。Agent 的 message_history_window_size 可控，当前源码默认 13；输入按 `2*N-1` 条 prior entry 取窗口，再加入当前输入；Categorize 默认窗口 1。不同组件窗口的单位及包含当前输入的语义不能混用。[生成历史](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/chat_pipeline.go#L1135)，[Agent 输入](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/agent.go#L309) | 本项目已有五轮窗口、working_memory 的相关回合选择/规则压缩与 atomic context budget。优先统一其选择和来源绑定；不能直接把窗口从 5 改 13 来解决来源拒绝 |
| 正在处理的当前轮 | CanvasState 用 activeHistoryIndex 记录本轮用户输入，SnapshotPriorHistory 去掉这条精确 entry，避免当前输入重入历史；History 与工具摘要 Memory 分开。[状态实现](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/runtime/state.go#L382) | ServerMemoryService.begin_turn 已提供请求前 owned snapshot、单写者、correlation/revision；失败不能完成 assistant。继续复用它，网络绑定同样在一轮内保持不变。本轮实际修复前端切换锁与后端失效原因 |
| 工具记忆 | Agent 成功后可将工具调用总结为简短句子，放入 CanvasState.Memory，不加入会话 History。[工具摘要](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/component/agent.go#L974) | 现有 typed ToolResult/Evidence/trace 已承载执行事实；不让模型另写无来源的工具结论供下轮当事实。若摘要压缩，仍绑定原 Evidence/版本/父来源 |
| 可选长期记忆 | 独立 memory store 保存 raw，并异步按配置抽取 semantic/episodic/procedural；服务代码有任务状态和抽取处理，不是每次聊天都自动开启。[保存入口](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/memory_message_service.go#L25)，[抽取](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/memory_extractor.go#L472) | 当前问题先修短期链。未要求跨会话偏好、长期任务复用时不新建长期 store。若明确需要，再定义存什么、谁可用、过期/删除、来源和核验边界，按 AGENTS 的合同/开关与 owner review 落地 |
| 记忆召回与隔离 | SearchMessage 先过滤 accessible memories/embedding 兼容，支持 memory/user/agent/session 过滤，词法+向量加权融合；默认排除 forgotten。Agent bridge 要求 tenant 与 memory_ids，user 过滤是可选。[查询](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/service/memory.go#L1144)，[bridge](https://github.com/infiniflow/ragflow/blob/14bb02ee4584c1ab18f0c722c48beecd6bbf9860/internal/agent/retrievalbridge/memory.go#L45) | 不能把可选 user filter 等同本项目 owned actor/session/profile、接收方/用途/有效期闭包。长期检索如有需求应由 Execution 注册能力接入，返回 Evidence；不能由 Analysis 自行检索 |

memory_save.go 的默认 saver 是 stub，但 memory_saver_adapter.go 已有真实服务适配器。
不能只据文件头宣称“长期记忆没实现”，也不能据适配器存在宣称部署已启用；本轮未核对
启动安装路径或运行队列。标准聊天、Agent window、工具摘要和长期 store 是不同机制。

### 当前采用与下一步的具体边界

本轮已落实的是当前输入的历史依赖预判、正式普通问答类别/交付形状、正文和父来源
同步排除、Error/Done 与实际耗时，以及同一请求期间的回答方式/模型切换锁。它们使用
现有 QR/ServerMemory/ModelRuntime/前端状态，不增加记忆 store 或新编排。

仍须单独改进的共同边界：ChatModelSources 当前在 needs_history=true 时保留原安全
窗口的整个来源闭包；ConversationContextTool 随后再做相关回合选择，QueryAgent 的
部分改写又使用 recent_window。这样不能仅凭 packet.selected_turns 断言所有模型调用
都只收到该集合。换话题后追问公开内容，是否仍牵连早期私有资料，必须用闭包实测，
不能把 greeting/new-question 单点成功当全部连续会话已验收。

推荐的最小下一项是对齐现有选择结果与准入来源，而非另做一套记忆：

1. 复用服务端一次 owned snapshot；现有 QR selector 选择相关回合时保留原 message_id/
   version/hash，压缩文本仍指向原回合及其父来源，不能靠摘要文本重建授权。
2. 所有 rewrite/understanding/answer 使用同一份明确的历史选择投影；真正回忆旧文件
   仍保留旧来源，不能只取最后一轮而误丢旧目的。没有可确定对象时澄清，不猜。
3. QueryPlan/ContextPacket 负责“在问什么、引用哪轮”；本轮新 Execution/Evidence 负责
   事实与数值。旧助手叙述不自动成为新业务证据，权限也不由记忆继承。
4. 验收链固定为“附件→独立公开问题→公开追问→问候→明确回忆附件”，逐步核对
   内容、选择的 message IDs、来源闭包、用途、最终状态；再做业务编号/多目标与
   模式/模型切换、超时、断开。仅最后一句成功不算整条链成功。

这项选择投影尚未实现/启用：当前压缩 selection 只有文本，不能用字符串相似匹配
冒充 message identity。若需要修改 ContextPacket/模型来源边界合同，先形成对应 ADR
并交 owner review；现有控制、冻结评估和部署不因本节建议而变更。

本轮真实短期链补证：原账号刷新后“你好啊？”→“解释一下惯性，举一个生活中的例子。”
→“换一个例子。”依次完成，最后请求 `b24432f7-f35d-4095-876f-a0e8c17568dd`
将追问补为“换一个惯性生活中的例子”，并从公交刹车换成拍打衣服除尘。独立公开
问题只留当前输入，追问保留 4 条公开会话历史及完整来源；三轮均零工具/检索，
没有企业文档/附件来源，网络绑定为 3。这里验证了既有 QueryPlan 的连续追问，
不是长期记忆启用或所有跨话题历史的精准选择验收。

## 2026-10-14：重新读取 GitHub 当前 main，核对 Query 改写与工程文字污染

本轮按负责人要求直接读取 GitHub REST API，而非把前文固定版本当作最新源码。
当前默认分支为 main，本次读取固定到 `629938cc1615c9631ef583a133268282c86b20d9`，
commit 时间为 2026-10-14 05:07:05 UTC（北京时间 13:07:05），提交为
`fix(web): support audio and video citations in source locate (#20932)`。
这是本次查询时的 main，不能称为已发布稳定版，也不能推断提交标题代表改写逻辑发生变化。

14 份相关 Go 源码/测试已按固定 commit 下载；完整路径、字节数、SHA256 在
`artifacts/ragflow-query-rewrite-20261014/source-manifest.json`，另存未截断文件树与 commit 元数据。
本轮为静态调用链分析和上游测试阅读，未部署 RAGFlow、未运行其测试、未测模型准确率。
没有修改本项目运行代码、模型配置、权限或冻结评估。

### 当前代码的实际行为

| 位置 | 实际行为 | 对工程追加文字的意义 |
|---|---|---|
| `internal/service/chat_pipeline.go:361,616` | 收集最近三条用户问题；开启 refine_multiturn 时把 messages 交 FullQuestion，关闭时只保留最后问题；随后可做跨语言和关键词扩展 | 三条用户问题是触发条件/原检索问题列表，并不意味着 FullQuestion 只读取三条。标准聊天不是必经 Categorize 的统一分类链 |
| `internal/service/generator.go:223,296` | FullQuestion 只取 user/assistant 的 content；提示要求完整问题不变、追问补齐、相对日期绝对化、只输出问题；清除思考标签、检查空输出/错误标记并保留原问题 | 角色过滤会排除独立 system 消息，不能剥离已经拼进 user/assistant content 的工程备注；语义不变主要依赖提示，未见与本项目相同的原 Goal/主体闭包校验 |
| `internal/agent/component/categorize.go:95,254,293,536` | 分类 query 独立解析，显式 inputs.query 优先，再取配置变量，默认 sys.query；注册节点默认历史窗口 1，取窗口后用 query 替换最后 content | 可以为分类绑定原问题变量、为检索绑定改写输出，具体由工作流接线决定；没有自动识别“用户确认/分别核验”工程文本的规则 |
| `internal/service/chat_pipeline.go:48,2645` | 模型消息字段白名单保留 role/content/tool 等协议字段，过滤 id、created_at、doc_ids 等内部管理字段 | 是结构字段过滤，content 原样保留；不可据此宣称正文污染已解决。该白名单在前次 rc1 缓存中也已存在 |
| `internal/agent/component/agent.go:691,1012,1530` | 可选 optimize_multi_turn 使用默认最近三条 prior history entry 与当前 UserPrompt 改写；运行输入的 reasoning/context/query 有分段标签 | 历史 entry 不等于完整回合；带标签仍是文本，若绑定混合 UserPrompt 到分类仍可能污染。没有发现默认永远只分类原始业务问题的保证 |
| `internal/agent/runtime/state.go:416,441` | 精确排除本轮活跃输入，Conversation History 与工具摘要 Memory 分开保存 | 避免当前输入重复和工具摘要混入会话窗口；不等于按语义筛选所有必要历史或按本项目用途许可选择来源 |

与前次 v1.0.0-rc1 缓存逐字节对比：categorize.go、completion_question.go、kb_prompt.go 未变；
chat_pipeline.go、agent.go、state.go 有变化。但 query 变量读取、FullQuestion 调用、关键词追加、
消息白名单和 History/Memory 分离并非全由这次新增，不能把文件变化直接说成防污染机制升级。
上游 Categorize 测试覆盖输入变量优先、历史窗口与覆盖末条内容；它们是测试存在的证据，不是本轮执行结果。

固定源码：
[标准聊天](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/service/chat_pipeline.go#L610)、
[FullQuestion](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/service/generator.go#L296)、
[分类输入](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/agent/component/categorize.go#L293)、
[消息字段过滤](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/service/chat_pipeline.go#L2645)、
[Agent 输入分段](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/agent/component/agent.go#L1530)、
[工具摘要隔离](https://github.com/infiniflow/ragflow/blob/629938cc1615c9631ef583a133268282c86b20d9/internal/agent/runtime/state.go#L439)。

### 本项目差距与建议边界

当前 `SubjectRoutingContextV1.select` 已有 subject_mentions，但仍把确认说明追加进 standalone_query；
`RetrievalPolicy.for_query` 再从字符串调用 classify_query。已修正单主体“分别核验”导致 list 的共同缺陷，
但更换为中立文字只能减少本次触发，不是彻底分离输入。
建议复用现有 QueryPlan、原 Goal 和主体绑定：业务分类消费保留的原查询意图与已确认主体数量；
检索 query 消费必要的主体/时间补全；工程元信息独立保存，不进入分类字符串。
澄清时仅按最新原始文本分类也不完整，因为回复可能只有公司名称，仍须恢复“法人是谁”的原目标。
不通过删除“分别/分析”等关键词实现清洗，它们也可能是用户真实要求。

以上为建议，未实现新的跨层合同或第二条改写链。若进一步改动 Goal/Execution 入参，
按既有合同审查具体字段和共享调用方，再实施；不能照搬上游模型失败/未知类别的默认降级来绕过本项目控制。
