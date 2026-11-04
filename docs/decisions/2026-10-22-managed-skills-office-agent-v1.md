# 企业技能：Execution 内的受控 DSH Agent V1

状态：负责人于 2026-10-22 明确恢复并批准受控 DSH Agent 方向；2026-10-23 合成 DOCX/PPTX 真实生成、验证与授权下载通过，其余验收进行中。本 ADR 替代同日 [确定性办公工具中间方案](2026-10-22-managed-skills-office-tools-v1.md) 对“禁用 Agent”的决定。真实业务验收仍暂停，技术合成验收不等于阶段门禁通过。

## 问题与决定

企业技能需要导入、精确版本、检查、真实试跑、发布授权和员工 `/` 入口，并在受授权任务中编写、修复和检查办公文件。只调用确定性转换不能完成这一 Agent 需求；另建独立 Agent 主链会丢失现有权限、来源和交付约束。

复用官方 SDK/runtime `0.2.1rc2` 与 `DeepSeekHarness.run`，通过受控 profile 和进程隔离接入既有 `OfficeExecutor`。上游负责任务内 Agent 循环；企业系统负责目录、身份、ScopeGrant、来源、预算、任务状态、事实验证与交付，不复制第二套通用 Agent 框架。不新增独立账号、桌面入口、跨任务记忆或常驻业务 Agent。

## 五层归属与合同

主链仍为 `Query Routing → Execution → Evidence → Analysis → Delivery`，前端只消费合同。

| 边界 | 本能力职责 |
| --- | --- |
| Query Routing | 显式精确 skill pin、一次共享上下文、本人当前输入与来源绑定；不让技能正文授予权限 |
| Execution | 原 CurrentFiveLayerRuntime/PlanExecutor 调用登记的 OfficeExecutor；DSH 在一次有界任务内调用允许工具、生成及修复候选文件 |
| Evidence | 保留输入版本/hash/定位和引用身份，读取实际候选文件字节，构造受治理证据 |
| Analysis | 核对原文摘录或完整确定性文本差异、数字、单位和实际文件内容；拒绝无依据内容 |
| Delivery | 只交付验证通过的文件，当前权限下下载，确定性派生 PDF/首页 PNG；不增添事实 |

扩展点为现有 `OfficeExecutor`/`office_skill_execute`，输入 `OfficeSkillInvocationV1` 与当前绑定，输出 `OfficeCandidatePayloadV1`；候选文件和路径不进入公开 SSE。运行状态、幂等、取消、超时、持久化与审计复用 managed Skills 服务；`office_skill_run` 事件及非流式/历史恢复合同见 [API](../api/managed_skills_v1.md)。失败显式返回，禁止静默退回固定模板并宣称 Agent 成功。

初版验证只接受严格原文摘录和确定性差异，不支持任意 paraphrase。Agent 能编写文件不代表任意语义重写已通过验证。会议纪要缺失负责人/日期为“待确认”；制度对比保留两份原文定位与完整增删改。candidate.json、模型成功文本、退出码均不能替代实际字节与事实核验。扩展表达范围必须增加相应验证合同，不能放宽门禁来迁就生成结果。

## 模型与来源控制

Worker 不获得提供方密钥或真实提供方 URL。容器内 loopback 仅适配 SDK 协议，跨容器调用由 stdin/stdout 转发到宿主 `PublishedModelGenerator.complete_tool_turn`；宿主复用 ModelRequestRuntime、已发布绑定、secret broker 与 GovernedHTTP。

Worker metadata 的输出 token 上限固定为 32768，仍与模型能力、已发布绑定及单次调用预算取较小值。完整工具定义、任务内消息和工具返回共同占用输入预算，不能用 SDK 参数覆盖或截断来源扩大执行空间。

当前本人文本、本人会话附件原件及未截断解析构成服务端固定来源集合。每轮检查身份、会话、版本/hash、当前访问权与出网许可；工具结果、任务内历史与派生内容继承完整来源。完整 messages、tools、tool_calls 及工具返回进入预算和实际发送授权，不仅检查初始 prompt。不得把其他任务内容、环境 Evidence、数据库或知识库暗中加入来源。官方 wrapper 和公开 DSH 参考文件按原 pin/资源 hash 逐字节核对，自定义包不能因此获得等价许可。

历史 AnalysisOutput 当前尚无完整历史来源的模型出网许可，返回 `skill_analysis_egress_unavailable`；已验证不等于可发送。自定义导入包缺少模型来源策略，返回 `skill_package_model_scope_unavailable`，保留导入和版本但不能仅凭适配器绑定上云。当前批准 GLM 模型是候选调用基线，不是全资料外发授权。GLM 保留关闭 thinking 的既有参数，未知 SDK 请求字段、模型/接收方替换、参数错误或预算超限失败关闭。

三类网络用途分别治理：更新环境获取 SDK/资源；宿主根据当前许可调用模型；Agent 的额外 Web、下载、安装和遥测路径默认禁止。容器无网络不保证材料不外发，宿主代理仍可将获准内容发送至云模型。全内网目标需要所有相关模型、OCR、文档/图像和遥测路径满足出口限制并另行验收，当前不作此承诺。

## 隔离与生命周期

每次尝试使用独立 session、工作区、HOME/DSH_HOME。执行要求非特权用户、无网络、只读根文件系统、允许工具/profile、CPU/内存/PID/时间/临时空间限制；关闭默认用户/项目 Skills 扫描。禁止挂载宿主项目、用户目录、Docker socket、数据库凭据和模型密钥，禁止任务时自动下载或安装资源。容器不可用时失败关闭，不回落宿主裸跑。

取消、超时和重启恢复以实际容器停止与清理为准；无法确认时模块停止接纳新任务，保留未完成记录，不发布迟到候选。回退或新发布不能改变在途精确 pin，当前停用、撤权及输入不可读仍可阻断旧任务与下载。真实隔离和生命周期验证不能由配置检查或 fake 进程替代。

重启清理同时覆盖主 Agent 容器与 PDF/PNG 等派生操作容器，以各自运行身份核对；补齐该接线不等于真实恢复实验通过，剩余验收状态仍按本文末尾记录。

## 版本更新、离线部署与回退

每版固定技能内容、精确 `sha256:<64hex>` 镜像 ID、SDK/runtime、profile、资源和适配器 hash。`DshOfficeRuntime` 按已发布版本的 `dsh-image-sha256` 读取原依赖，不能改用最新 tag。更新先建候选，再兼容检查、相同合成样例真实试跑、发布和显式授权；保留旧镜像及资源，缺失时明确不可用。未知包、插件或新权限不自动准入。

构建环境与业务执行环境分离，构建上下文仅 Dockerfile 和两份 worker 脚本，不发送仓库或 `.env`。离线脚本仅导出/导入 `manifest.json + image.tar`，校验版本、精确 ID、资源 hash、tar SHA256/大小、文件边界与未 tag 的单镜像归档；只读取元数据，不解包、不运行安装脚本。`docker load` 后 inspect 精确 ID 与 SDK/profile，不自动 tag、发布、授权、启用或切流。具体 CLI 与限制见 [操作指南](../operations/managed_skills_office_tools_v1.md)。hash 不是安全审查或来源可信证明。

使用既有 `FF_V2_MANAGED_SKILLS_V1` / `FF_V2_OFFICE_SKILL_EXECUTION_V1`，不增加新开关。代码与示例默认 false，本地 `.env` 与 local YAML 当前 true；YAML 仅镜像，修改后需重启 API，不能据此推断当前进程已加载。关闭执行开关并协调重启停止新执行接线；必要时关闭目录，保留普通问答、旧 prompt 快捷入口及审计/版本/产物。回退不绕过权限或删除有数据的迁移表。

## 验收状态与下一步

2026-10-22 实跑发现原 115 秒 worker 预算在 9 轮获准 GLM 调用后耗尽（模型累计 110.328 秒）。Office 内部上限调整为 240 秒，仍低于原 300 秒授权期限；单次主链调用、16 次模型请求、每轮不超过90秒及现有输出/资源/验证门禁保留。PlanExecutor 接受由 Execution 装配注入的预算类型，默认 AgentExecutionBudget 的120秒上限不变；OfficeExecutionBudget 仅在办公适配器内使用。旧镜像依其清单缺省值保持120秒，不随候选升级延长授权或预算。这是已有执行预算的受控适配，不新增调度循环。

已实现并有合成测试：目录/授权/版本、五层接线、tool-turn DTO 与 broker、Worker 协议、候选验证、SSE/非流式/历史恢复、任务交互和离线包检查。fixture覆盖与目标环境实际运行分开记录，不能相互替代。

真实通过：固定镜像的合成文件转换、重算、预览，非特权/网络/文件系统隔离，SDK启动后的实际取消、超时和恢复清理，完整DSH镜像离线CLI导出转入。详见[隔离与生命周期证据](../reports/2026-10-22-dsh-agent-isolation.md)和[执行记录](../plans/2026-10-22-enterprise-skills-v1/progress.md)。固定Office操作模型调用为0；离线CLI验收没有断开宿主业务网络或切换已发布版本。

2026-10-23，服务端完整原文分片物化修复后，真实 `DeepSeekHarness.run` 已通过批准 GLM 完成管理员 DOCX 试跑、隔离库发布授权和员工 DOCX/PPTX 执行。Evidence/Analysis 读取实际文件后通过，原件/PDF/PNG 均实际下载并检查，三种形态的跨账号、跨会话、撤权下载均 404；重开持久 store 后历史一致。详见[DOCX](../reports/skills-v1-synthetic/managed-real-agent-docx-downloads/verification.json)和[PPTX](../reports/skills-v1-synthetic/managed-real-agent-pptx-downloads/verification.json)，各记录关联原始真实模型任务。

SDK 启动后撤销员工技能授权也已实测：正式任务在首轮模型边界拒绝，无模型出网、无产物，实际容器停止确认通过，[撤权证据](../reports/skills-v1-synthetic/managed-real-agent-running-revocation/verification.json)。另用独立合成库和真正父子进程实测崩溃恢复：新进程经正式 recover 清理仍存活的孤儿容器、持久化失败状态、拒绝下载、重复恢复不重复处理，并再次接纳新任务，[恢复证据](../reports/skills-v1-synthetic/managed-process-recovery-641e4ac7-orphan/verification.json)明确记录了冻结专属容器的故障注入。二者是控制验收，均无外部模型调用，不是业务生成成功；未重启线上 API。断开业务环境公网后的整体更新回退仍待验收，最新结果见[执行计划](../plans/2026-10-22-enterprise-skills-v1/task_plan.md)。

内容门禁通过只证明 V1 整行摘录/差异与实际文件对应。实看 DOCX 曾出现空分区、已知负责人仍标待确认；改进提示后的真实复测虽14轮模型成功，候选正文却未满足整行事实合同，被 Analysis 以 `OFFICE_FACT_NOT_VERIFIABLE` 拒绝。因此存在成功样本不代表稳定或会议语义完整性通过，质量改善尚未通过验收。未提高既有模型绑定的60秒调用上限，XLSX最后一次实际尝试仍触及任务预算，无已验证产物。保留失败证据，不自动发布、切流或推进真实业务验收。

后续在隔离环境用合成材料完成允许/拒绝和恢复证据，再由负责人判定阶段门禁。负责人对权限/来源/取消边界的独立判断尚未确认；交付后以运行中撤权案例验证理解，不新增逐步审批流程。

## 2026-10-23 当前资料报告适配补充

负责人一期任务明确包含根据本次资料制作报告；现有verified_report要求历史Analysis，而其独立外发许可尚未具备。新增source_report是同一office.document.create扩展点内的独立适配条目，复用已有owned_text/owned_attachment、任务/模型授权、严格verified_extracts与下载验证；不新增主链或来源权限，不改变verified_report语义及旧wrapper。

输入为本次文字/已授权资料，输出DOCX/XLSX/PPTX候选；仅在实际文件文本与逐行来源通过Evidence/Analysis后交付。当前仅报告摘录，不承诺自由改写、任意分析、历史经营分析或原件局部编辑。失败使用既有拒绝/超时和预算错误。维护/关闭仍由既有目录授权与两枚Skills开关负责；没有新增flag、模型、迁移或自动发布。精确source_report pin需要独立检查和真实试跑；本轮验证状态见progress.md。

该补充不能替代历史已验证分析报告的原验收项；历史来源外发合同仍按2026-10-23提案等待审查，真实业务暂停及人工发布门禁不变。

2026-10-27 摘录交付修复：authoring 明确先按本次请求筛选主题/状态，再对已选择材料逐整行保真；待办不自动收录已完成事项。用户明确要求但资料未提供的负责人、日期、完成时间、预算可使用固定“未提供”占位，不生成新事实。PPT 明确页数时标题放在首个内容页，不额外增封面或结束页；实际文件须重开核对页数。制度比较用代码遍历服务端已准备的差异对象，避免手工重抄引用与 hash。此处只修正生成指令及受控词汇，现有逐行事实门禁不等同语义目标覆盖或页数的服务端自动核验；真实内容仍须按原问题检查实际产物，不能凭提示词回归声称验收通过。
