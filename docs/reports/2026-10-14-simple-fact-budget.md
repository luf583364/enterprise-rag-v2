# 简单事实问答第0～5步实施与核对记录

状态：第0～2步的合同内代码修复、定向验证和完整测试集合已执行；初跑唯一失败的旧断言已修正并单独复测通过，41项跳过不计为通过。另一任务完成后，本轮进一步核对了真实主体澄清续答的预算及阶段trace。第3～5步现有机制验收与离线阅读实验已执行，尚未启用新的分块或摘录能力；完整业务矩阵及性能对比仍待验证，不据此宣告阶段门禁通过。没有提交、发布、切流、重建或激活索引。

## 实际问题与基线

真实问题是“东华能源碳纤维的法人是谁？”。32.22 秒截图引用 ID 与会话记录已对应。

| request_id | 总耗时 ms | 每库召回 / 全局重排输入 / 选出 | 重排阶段 ms | 已知结果 |
|---|---:|---|---:|---|
| ec6fe11d-b4fa-4d97-b1c1-cc00861cd02b | 32218 | 四库各20 / 30 / 23 | 8172 | 母公司确认后使用子公司事实，不能作为成功验收 |
| 32fd177e-1499-43b2-a49b-bc89e83d96ba | 31860 | 四库各20 / 30 / 4 | 8281 | 发起主体澄清 |
| e1f063d0-b7c5-4935-bed1-2f6e4a2ed7b4 | 25328 | 四库各20 / 30 / 23 | 8608 | 恢复原目标后拒绝缺乏所选主体事实的答案 |

依据为 `logs/query_log/queries.jsonl`、`spans.jsonl`、保存的会话引用和主体修复运行日志。
查询汇总候选/重排字段为 0 与详细 span 不符。上述三次队列等待均为 0，不能据总耗时推断
其余时间都是重排。最终引用数、选出块数和单次模型实际读取块数不是同一指标。

MCP 本轮核对 pdf 库 active release 为 `release-17784424f9d447e4b5a584732ce29954`，
《项目信息.docx》document_id=`e3f2b7844593441d90fd2645b5890e21`、revision_number=1，
active/enabled，25 块。截图 b0 文本 428 字符；本轮不修改分块或索引。

使用现有 SqliteBadCaseStore.capture_pending 登记，label 为空，仅供负责人审核：

| request_id 前缀 | case_id | 状态 |
|---|---|---|
| ec6fe11d | d2fc62f2-8627-4792-95fc-e5f52143cb00 | pending |
| 32fd177e | ca7c1edd-3ba6-4874-ab8f-a004317d0c38 | pending |
| e1f063d0 | 305882a8-4390-4d99-acfe-e8b1350d9d75 | pending |

## 最小修改与调用方

1. QueryLogStream 在原请求作用域采集 `retrieval.result`，跨 AnyIO 和 copy_context 工作线程
   汇总到既有 QueryLogRecord 字段；不在 Evidence DTO 或前端创建第二份指标/引用映射。
   新 span 记录路由、Evidence 处理、Analysis、Delivery、模型适配器调用尝试的实际边界。
   模型失败保留 error；span 不写 prompt/响应/主体/原文；观测故障不改变业务结果。
   嵌套和并行阶段不能相加当总耗时，model.completion 不是纯 provider 推理耗时。
2. SubjectRoutingContextV1.select 对单主体只追加中立的名称说明。原先所有选择都追加
   “分别核验”，被 shared classifier 的“分别”规则识别为 list；纯函数复现从 15/8/4
   变成 40/30/30。修复同时覆盖法人、成立时间、介绍；真实列表、产品完整表格和多选保留。
   不改变 pending 授权、一次性续接、原 requirement 或主体事实独立核验。
3. RetrievalProfile.effective_limits 统一计算每库与每 Goal 上限，retrieve_raw 和
   finalize_multi_kb 共享；检查所有 raw budget 相同。AnswerService 多库、KnowledgeSearchTool
   及 Goal 工具入口复用该实现，后者单库也生效。原直接 retrieve、业务调用和显式 top_k
   保留各自合同，补充兼容路径真实数量观测。

四库简单事实的名义预算为：每库 min(15,20)=15，总召回上限60；全局 min(8,30)=8；
上下文默认4。介绍仍按自己的30/20/10与Profile求交集，不统一为简单事实预算。
无 QueryPolicy 的老调用方保留 Profile 默认值。RRF 来源覆盖、空库额度回填及编号/完整
表格保护保留；保护超过名义重排预算时记录 `protected_budget_expanded=true`。

请求总量仍由既有 max_calls/max_elapsed_ms 及获准 Goal/库范围约束；query log 累计各次
实际用量。**没有新增跨 Goal 候选数硬上限**：若要共享硬候选预算及定义保护冲突的拒绝语义，
应单列合同审查。本轮不加第二套调度、路由模型、规则引擎、记忆或配置平台。

## 配置与回退

未新增开关或改配置。本轮只读确认 `.env` 中 OBSERVABILITY、GLOBAL_KB_RERANK_V1、
SUBJECT_CLARIFICATION_V1、AUTHORIZED_RESOURCE_ROUTING、MULTI_GOAL_EXECUTION_V1 对应
FF_V2 开关均为 true；依赖仍按现有配置验证器和各 ADR 执行。

新代码需重启 API 才会加载。桌面后端为 http://127.0.0.1:5100，前端为5173，健康检查通过；
默认沙箱网络不可达不等于服务未启动。MCP 当前开放知识库读取/文档管理，没有聊天或审计工具；
聊天 resolve_role 要求交互式登录会话及 knowledge.query.execute，不能以部署 API key 冒充。
首次交付时共享工作区正由另一任务修改逐主体部分交付合同，本轮当时没有重启加载未完成的共享改动。
负责人随后确认该任务完成，本轮在第3～5步补核了它重载后的真实trace，详见后文。

预算回退：沿用 GLOBAL_KB_RERANK_V1=false 或 profile per_resource，重启恢复原逐库路径。
统计/单主体文字修复可分别撤销本轮 hunk；不能整文件 restore，以免丢掉其他任务改动。
关闭观测不关闭强制审计；关闭全局检索不关闭授权、版本、证据或引用核验。

## 验证记录

- 首批定向后端153项通过：主体恢复/多选、权限/到期/模型失败、预算、覆盖率、日志及模型上下文。
- 前端全量131文件、864测试通过，见 `artifacts/simple-fact-budget/frontend-tests.log`。
- 首次全量后端/评测在收集时失败：并行任务的 GoalAnalysisResultV3 先于父类声明；
  已告知负责人，负责人确认另一任务正在修改该合同，本轮未覆盖它。后续完整运行结果见下。
- 本轮后续补充：编号完整行集的全局路径、兼容 top_k 指标、模型尝试/错误与观测失败隔离；
  追加52项全部通过，见 `artifacts/simple-fact-budget/final-focused.xml`；与首批有重叠，不相加
  当作独立用例数。涉及本轮核心文件的 Ruff 和 diff whitespace 检查通过。
- 第二次全量发现两个旧附件入站夹具没有消费延迟事件流，导致捕获字典为空；修正两个夹具
  让它们实际迭代事件，未改变生产附件行为。全量改用四个隔离进程和独立临时目录验证，
  记录为 `artifacts/simple-fact-budget/backend-shard-*.xml`；没有增加测试依赖。
- 分组回归中的 P7 退役文档测试仍期待空回答，与工作区现有的非流式 `ChatStreamError` 行为不符。
  单独复现后只更新测试：明确断言 `document_rag_primary_runtime_missing`，继续断言无证据入库及读取404；
  未改变生产错误处理。修正后单项通过，见 `artifacts/simple-fact-budget/gate-p7-recheck-02.xml`。
- 完整后端与 evaluation 集合于12:30前跑完：四组共6982项，6940通过、1失败、41跳过、0错误。
  唯一失败就是上述P7旧断言，修正后的单独复测已通过；未重复跑全部6982项，不表述为完整初跑全绿。
  跳过原因包括既有阶段占位、未安装的可选PDF/OCR依赖、Windows符号链接限制和夜间容量用例；
  没有为本轮减少测试、修改冻结集合或安装新依赖。工作区另有并行修改，结果仅代表各次运行的代码状态。
- 实际以 MCP 同源部署 API key 调用 `/api/chat` 返回401（authentication required），
  见 `artifacts/simple-fact-budget/chat-auth-probe.json`。未关闭认证，未伪造登录会话。
  MCP 读取成功不能当作聊天链路验收通过。

首次交付时新代码真实模型会话结果仍待验证；第3～5步补核了另一任务已完成的法人澄清续答及逐主体部分交付样例。
仍需要相同主体、权限、版本及配置下的成立时间/介绍/多公司比较/订单附带分析矩阵；
正向、无答案、无权限、模型失败和澄清均独立报告。
不能将合成模型夹具或候选数减少称为真实答案更准确或延迟改善，暂不设置性能百分比目标。

## 协作收尾

已确认负责人理解“最终4块不代表只重排4块”；进一步解释了真实80→30→4链路。
新的待理解点是问题预算、Profile部署上限与编号完整性保护如何同时生效。
仍依赖AI的部分是跨入口统计和模型阶段归因；下一步用新真实请求的分阶段span与最终答案核对。

## 第3～5步：本轮已执行内容与接线边界

负责人确认另一任务已经完成，本轮重读了最新AGENTS和逐主体部分交付合同。复用执行计划及ponytail技能，
本轮只增加一个离线审计脚本及两项停止条件回归测试，未新增运行时模块、配置项、开关或编排路径。

### 真实续答补充核对：第0～2步已有样例运行证据

核对另一任务已由负责人回贴确认的真实请求，并重新读取本地query log和spans；这不是本轮新发起的聊天请求。
汇总见 `artifacts/simple-fact-budget/steps-345-runtime.json`。

| request_id前缀 | 结果 | 召回 / 重排 / 上下文 | 总耗时 | 已测阶段 |
|---|---|---|---:|---|
| 66652dd8 | 两Goal逐主体部分交付 | 请求120 / 16 / 8；每Goal60 / 8 / 4 | 56,889ms | 路由19,452ms，分析20,639ms；两次重排分别1,766ms及4,547ms，后者含排队 |
| 8752bbb9 | 主体澄清 | 60 / 8 / 4 | 25,264ms | 路由13,360ms，重排推理2,672ms |
| bcdadace | 原目标续答ready | 60 / 8 / 4，仍为single_fact | 26,360ms | query_rewrite适配器3,235ms，路由1,531ms，重排推理2,655ms，分析12,782ms |

上述真实预算和统计已生效；续答没有第二次query_understanding适配器调用，但仍有query_rewrite、一次分析提议和一次独立核验。
不能把三个不同请求当成同条件A/B，也不能叠加嵌套或并行span。当前样例提示分析阅读和模型成本值得优先测量，
不据此删除独立核验或自动增加高置信度快速路径。法人之外的成立时间、介绍、多公司比较、订单附带分析完整矩阵仍待真实验收。

### 第3步：范围确实传递，但主体名称本身不能创造文档关系

核对链路：GoalGrant → GoalNodeScopeBinding/ExecutionNode → GoalKnowledgeSearchTool的sources.document_ids →
KnowledgeSearchTool.retrieve_scoped → RetrievalService的文档过滤 → planner/backend where。
单库、普通多库和Goal工具复用过滤与实时权限检查，召回前使用file_id；planner结果另有范围核验，
错误文件不能送进rerank。后续Evidence再核对KB、文档与Release，不以最终截断代替前端范围控制。

已验收：指定文档的召回前过滤、泄漏候选拒绝、跨Goal文档范围隔离、选库不扩大请求范围、权限撤销和过期/版本拒绝。
没有机械把Top-3改成Top-1。公司仅有确认名称而缺少受治理来源/文档绑定时，仍在授权库集合内搜索；
不能从名称或用户选择推导授权关系，更不能把母公司的确认作为子公司事实归属证明。

已复现边界：同一KB的binding包含两个document_id时，现有`_with_authorized_document_filter`明确返回
`KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED`。本轮保留该拒绝，未删保护、未退回全库检索。
若下一批要支持同库多文档，先核对当前文档能力版本和获批范围，再补后端集合过滤、召回预算、rerank前范围核验、
Evidence及逐主体归属测试；一个tuple字段的存在不能代替完整能力验收。这是能力缺口，不能宣称第3步已支持所有场景。

### 第4步：真实分布与A/B候选，均未接入在线链路

审计脚本：`scripts/evaluation/audit_chunk_reading.py`。数据库以SQLite `mode=ro`打开，读取单一事务快照；
active Release及descriptor一致，原DOCX SHA256与启用manifest相符，索引块revision/content_version/hash亦核对。
只写审计JSON，不初始化数据库、不调用模型、不生成向量、不写索引。

- active pdf索引2748块：p50=195、p95=679、最大1952字符，302块超过600；不与kb_default或其他Release混算。
- 《项目信息.docx》25索引块：p50=467、p95=593、最大602字符。其73原文本段最长346字符，另有2表。
- 428字符的引用是合并后的索引块；首个原文本段189字符。它并不是428字符的单个原段落。

方案A仅复用现有chunker形成prose候选，表格不参与这些计数，原表格索引完全不动：

| 目标字符 | 原段落合并：块数 / 最大 / 超目标数 | 既有结构分块候选：块数 / 最大 / 超目标数 |
|---:|---|---|
| 600 | 19 / 602 / 1 | 19 / 595 / 0 |
| 200 | 58 / 346 / 16 | 67 / 200 / 0 |
| 300 | 39 / 346 / 3 | 42 / 299 / 0 |
| 400 | 31 / 398 / 0 | 31 / 400 / 0 |

这证明只调整参数不能保证原段落合并策略按目标拆开；也说明更小块会增加数量。
既有结构分块是候选实现，其标点拆分和DOCX主题/标题保持尚未做答案评测，不能据长度选择“最佳200”。

方案B保留索引块，按“法定代表人”定位句及相邻句，输出一个109字符离线窗口，相对父块428字符，
范围为该索引record的chars[0:109]。记录Release、revision、原文hash、父块text_hash、窗口hash及字符范围；
独立重新读取父块后逐字切片核对通过。候选保留了公司名称及原文成立日期，但业务日期审核和当前任职证明仍按原限制。
全文父块仍需检查主体关系、日期、否定、变更与遗漏条件；这个规则不保证任何语料都能安全裁剪。

输出 `artifacts/simple-fact-budget/chunk-reading.json` 标记`offline_review_only`；它不是新Evidence，不生成引用或审核标签。
字符范围对应不可变索引块文本，不冒充DOCX字节偏移。前端折叠不会改变后端模型输入；本轮未把该候选送入模型。

若B要成为在线阅读视图，所需ADR/合同缺口应单独评审：父Evidence/record身份、版本与文本hash、可验证字符跨度、
完整上下文回退、提议与独立核验各自读取的文本，以及引用始终解析到原Evidence。若改动Execution/Evidence两层合同，
按AGENTS由合同负责人起草与所有者审查，不直接截断现有DocumentExcerpt.text或在前端另造引用映射。
若选择A重建，先形成候选IndexVersion并在相同冻结集合/权限/版本下对比，确认来源覆盖、表格完整性与回答正确性后，
再由负责人决定激活；回退保留旧active Release和原始资产。本轮未创建或激活该候选版本。

### 第5步：原停止条件成立，不能把兼容路径当成当前Goal接线

`ExecutionEvidenceOrchestrator`先判断具体未满足requirement，再以剩余调用/时间预算形成一次delta。
`DeltaReplanner`禁止终止调用指纹重执行，只保留最小目标与已证明依赖；累计Bundle先去重，
`calculate_evidence_gain`与Judge随后判无增量或一次上限，最多两轮，不进入第三轮。

本轮增加两项意义明确的验收：同一事实换tool_call_id返回仍去重且无增量；Judge抛异常保持系统失败，
执行一次即终止，不把检查不可用改成证据不足或继续delta。原空结果、预算、scope及trace用例同时通过。

当前多Goal聊天使用`assemble_goal_governance`和逐主体Analysis；`missing_fact`进入已批准的insufficient/partial交付，
没有自动调用上述兼容delta循环。本轮不把兼容Judge存在写成该活跃入口已执行补检索。
如需要针对Analysis缺属性做delta，须先明确类型化缺项、原Goal/Grant预算与终止接线，复用获批最多一次机制；
不因该功能缺口增加调用轮数或复制研究循环。

### 验收结果与首批落地建议

- 本轮14个相关后端模块136项通过，0失败/跳过；记录`steps-345.xml`。
- 新增停止条件后，相关三个模块14项通过，0失败/跳过；记录`steps-345-stopping.xml`，与前批重叠，不相加为独立用例数。
- 离线脚本自检、原文版本核对、独立父块跨度核对、Ruff和diff whitespace通过。无前端改动，未重复前轮864项前端测试。
- 本轮没有新发起真实桌面会话；已核对另一任务的三个真实请求，完整业务矩阵及同条件性能比较仍未完成。

首批最小范围已交付：验收现有范围与停止机制、补两项真实行为回归、建立可复现分块/摘录实验，
没有证据表明需要重建选库、记忆或补检索模块。下一批优先审查相关句阅读视图及其提议/核验输入预算；
是否改分块或接缺属性delta由同条件评测决定。第2步预算一致性保持原位置和实现。

理解验收：负责人已能说明属性需要主体和时间约束。本轮进一步澄清否定/变更条件是保留原文有效性，
没有单独验证负责人能复述这一点。仍待理解的是“相同调用返回不等于新增有效证据”及当前Goal路径与兼容delta的区别；
可对照本轮两个测试及新真实trace继续核对。
