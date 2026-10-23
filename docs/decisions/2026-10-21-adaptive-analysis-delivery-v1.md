# Adaptive Analysis Delivery V1：已批准实施边界

负责人在本会话审阅 A–M 方案后明确要求“按照这个计划开始执行”，并补充 Agent 回答直接输出、不使用气泡。
本记录承接该授权，持续进度复用综合方案第 17 节；不创建第二份进度台账。

## 目标与唯一主链

保持 Query Routing → Execution → Evidence → Analysis → Delivery。复用当前
AnalysisDirectiveV2、VerifiedAnalysisSnapshotV3、AnalysisOutputEnvelopeV2、VerifiedDataViewV2、
DeliveryPlanV2、AnswerViewModelV2、ReportSnapshotV4。原 V1 及历史快照继续可读。
不改变 ScopeGrant、Evidence、Citation、只读查询与数据外发语义，不重建 Agent、报表或组件体系。

## 本次合同增量

- Routing 的四种交付意图仍由既有 typed directive/output shapes 表达；没有指标的“销售情况”先澄清，
  不默认增加指标。期间比较仅支持明确同年自然上半年与下半年，以上半年为基准；
  不完整月份不补零，零基准不输出百分比。两个月比较继续保留。
- Analysis 的计算与发现绑定复用现有 Calculation、Claim 和 DataView，不把 Calculation 或模型正文
  冒充已核验 Claim。计算结果仅在 Analysis 产生，Delivery 不重算。
- 模型解释继续位于现有受治理 explanation 输出中，保持原快照不变；它引用的快照 hash 不得因解释反向改变。
  保留数字 token、独立核验、answer 用途和原外发拒绝。没有新许可时不调用云模型解释数据库内容。
- PresentationPolicy 在现有 Delivery 投影点选择 direct/overview/comparison/report 的已注册块，
  使用 directive、已核验结果、DataView 与 DeliveryRequest，不再理解原始问题。主次和折叠由后端计划决定。
- 所有新增指标展示投影必须来自已验证 DataView；既有快照读取和关闭兼容路径不重新计算、不改 hash。
- “把刚才结果生成报告”从精确历史分析引用生成冻结 V4，不重新查询或调用模型；新建标准报告沿原入口。
  年度窗口和月度观测粒度分开表达。解释进入报告时需有真实来源绑定，不冒充 claim_text_hash。

## 前端与流式

沿用系统字体、配色、背景、侧栏和输入框，只调整回答内容。结构化回答与 SSE 草稿外层透明、无边框、无气泡。
复用现有块组件和 delivery-stream.v1；只按真实已核验 SSE 到达推进，保留停止、失败、会话隔离、历史与引用。
不新增事件时不扩协议；如需修改 DTO，必须同步后端、共享类型、前端类型、解析和回归。
不扩大当前受治理 V2 图形白名单，不引入因果、预测、Shadow、旁路对照、灰度、回滚演练或性能平台。

## 配置、验证和撤回

优先复用现有 FF_V2_ANALYSIS_DELIVERY_COMPOSITION_V1；只有无法安全隔离的新运行能力才增加默认关闭开关，
并遵守 root .env、example、两个 YAML 镜像及关闭测试的完整标准。不得用开关绕过控制面。
每批复现 → 最小修补 → 专项测试 → 自查 → 更新原方案；冻结评测不改。
撤回仅限本批 diff 或关闭对应开关后在获准时重载开发 API，不 reset 其他窗口修改，不删除快照。
测试和合成数据只证明技术行为；四个真实场景、模型与数据外发许可单独记录，不自行提交、推送或发布。

## 最小实现落点

保留 fact-only 候选/核验器与原事实 Snapshot，不扩大其接受的正文集合。
同一个 AnalysisOutput 的可选 findings 复用 VerifiedClaimV2：计算发现经已有 Calculation 重建核验，
解读发现经原 Explanation 票据与数字 token 核验，绑定原事实前提；原快照 hash 不会反向改变。
空字段不序列化，旧输出与 Directive 的 hash 形状保持；期间比较只增加受控可选 period_comparison 字段。
Delivery inventory、AnswerView 校验及报告均消费这些实际 Claim，不把 Calculation ID 当 Claim ID。
