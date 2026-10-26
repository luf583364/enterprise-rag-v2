# 附件企业预授权、登录准备与发送复核

更新：2026-10-26 13:44独立内容审查（Asia/Shanghai）。**XLSX四部分空白展示已恢复并在刷新后保留，但内容准确性未全通过，整体未完整结项。** 当前artifact11/sourceaba9 / API6724已加载，三个相关进程开关明确关闭，根`.env`未改。仅一次新授权的正常浏览器请求已执行并用完：结论、概况、3条发现及2项建议可见，正式状态仍partial、1条候选拒绝；独立审查另确认列定位和“主要兼职”判断不准确。Word未重新验收。不追加模型、诊断或任务，历次失败保持原样。

## 首次授权加载与用户验收（2026-10-25 历史）

负责人随后明确回复“授权，完成用户级验收吧”。首次启用企业附件预授权，优雅重载 API，并通过实际 5173 页面登录当前 admin 账号、在原“智能对话73”上传《工作计划表.xlsx》及发送原提问。未使用模拟 API 或模拟模型。首次配置启用批次未修改业务源码；后续源码修复见下一节。数据库结构、模型发布、模型预算及其他供应商授权未改变，未提交或推送。

- 配置：`FF_V2_ATTACHMENT_MODEL_PREAUTH_V1=true`；一条规则，精确限定 `organization-default`、当前 runtime profile `data-profile.sha256:3bad2e745340d7f6abb6829abfab17e2cd1b0263ccda901f9afbab6a3de6bebc` 和 `glm-current@1`。七个现有附件用途均核对了当前真实发布绑定；不覆盖 DeepSeek、知识库、数据库或网页来源。根 `.env` 与本地 YAML 已同步，安全示例仍关闭。
- 首次加载：旧 API PID53272 正常退出，新 API PID43496，启动器 PID48876；Web PID10820 保持。源码摘要为 `590fe53664c0c2bd397f3488052794d52978284cbfbd1c5e72348ee5aa79766b`。`/health`、`/readyz` 均正常；实际进程环境、原会话 availability 和页面提示均确认新规则已生效。`artifacts/r2-release/attachment-preauth-20261025/loaded.json` 记录本次历史加载；`launch.json` 的继承字段 `shared_restart_performed:false` 只反映准备阶段，不能否定随后加载。当前加载见下一节。
- 两次完整附件请求：`a6030158-72de-475a-b9c0-984892198ada`、`21b8f05c-e779-4aef-a51b-fa598615ca18`，均在原 session73、原绑定 revision1 中执行。重新上传的字节与原件完全相同，附件均就绪，聊天请求均包含附件引用，无文件 grant 创建/续期。两次审计均有企业政策命中和最终 `egress_allowed`，故原许可阻塞已解除。
- 失败发生在 `Analysis` 的 `proposal_map`：两次均为 `ATTACHMENT_SEMANTIC_PROPOSAL_TIMEOUT`，没有最终分析结果。已发布单次调用上限为60秒；日志中的约90秒是剩余分析总预算，调用取更小上限。首次记录不能进一步区分网络子阶段，不能归咎于供应商，也没有提高预算或换模型。后续增加安全阶段诊断，见下一节。
- 另发现既有历史状态缺陷：实时页面正确显示失败，但保存的 assistant 消息为 `delivery_status=complete, error_code=null`，刷新历史会显示“回答已完成”。首次启用批次未修此缺陷；随后已修复失败持久状态及历史兼容投影，保留原始失败证据，不将失败记录改写为成功。

首次验收结论：**免逐文件审批生效；两次文件分析失败。** 本次仅验证真实 admin 用户，普通员工仍只有前批隔离证据；没有文件生成或下载成功证据。后续部分交付不抹去本批失败。

证据：`shared-acceptance-verdict.json`、`shared-model-timeout-attempt.json`、`shared-user-acceptance.json`、两份 request-ID 命名的审计记录，以及 `shared-model-timeout.png` / `shared-result.png`。加载证据位于 `artifacts/r2-release/attachment-preauth-20261025/`。1个独立文件/提问输入，2次有效附件重复请求；授权检查多次不等于模型调用多次，不据此统计模型内部调用数。额外保留脚本定位器失败（未发模型）和一次未附文件引用的错误验收请求 `6c57ddf1-64c8-4d4e-a041-4baab3969d7f`，它返回澄清，不计为附件验收。未删除用户历史或这次失败尝试。

回退仅将本轮两项配置恢复为关闭/空并重新加载，恢复原逐文件许可；它不是紧急全局停发。负责人理解能力未独立确认。

## 后续修复、当前加载与真实结果（截至 2026-10-26 01:46）

本阶段保存的加载证据为 `artifacts/r2-release/attachment-workflow-20261026-05/loaded.json`：API PID `52408`，源码摘要 `79c90be9166106e9c5fb13d5f751a179df6fe83ed17bc1e07be1fc6b8f37e4a2`，`/health` 为 ok、`/readyz` 为 ready，配置未在本次重载改变；模型发布仍为 `888decec367c46ef820a71912c8ce94d`（发布记录 7）。截至01:46，独立核验一致性补丁（`verifier-symmetry-green.xml`）仅在磁盘完成定向回归、尚未加载。后续诊断与 source95ac 加载另见下一节，不能倒写为本阶段已经生效。

已实施的后续修复包括：失败持久状态与历史显示、安全 HTTP 阶段诊断、模型私有短证据引用及文件元数据去重、已知 chunk 格式的原阅读顺序、普通分析与完整审阅的表达粒度、完整处理覆盖与展示引用的区分、Delivery 引用投影及概况前提绑定。正式证据 ID、全文输入、来源范围、独立事实核验、调用预算和权限不因这些修复放宽。map 只有实际输入且成功响应的组才能计入处理覆盖；不要求标题等每段必须成为展示结论，reduce 仍保留已有语义结论的支持 ID。源状态与语气须保留，计划/需求不能写为已经实施。

以下证据均位于本报告目录。每次结果只读取该次最后一条 assistant，不把 `history_after` 中旧请求重复算作新试验。

| 保存尝试 | request ID | 真实结果及边界 |
|---|---|---|
| `workflow-docx-01/result.json` | 无 | 页面定位器失败，未发送有效附件聊天请求 |
| `workflow-docx-02/result.json` | `7d22fada-ca9c-478b-8c52-7259c4053cbf` | Analysis 通过，但 Delivery 投影失败，持久状态 failed |
| `workflow-docx-03/result.json` | 无 | 重载期间登录连接拒绝，未发送有效附件聊天请求 |
| `workflow-docx-04/result.json` | `4e20de33-ce26-4e7e-890a-ff8c792c3424` | 部分交付，结论与文件概况缺失 |
| `workflow-docx-05/result.json` | `818a51f4-f8e1-48e7-a77b-b87e7cf8ad2e` | 部分交付，文件概况及5条发现，结论缺失 |
| `workflow-docx-06/result.json` | `6d9d08e5-54f4-41e1-9768-d527e8f07b2b` | 部分交付，文件概况、8条发现及3条建议，结论缺失；候选剔除限制可见 |
| `workflow-xlsx-01/result.json` | `612d5862-7bdf-49b6-9926-8cfbe8a4898d` | proposal 超时，未完成分析 |
| `workflow-xlsx-02/result.json` | `da949130-1464-422f-a303-c710eec57bb8` | proposal 超时，未完成分析 |
| `workflow-xlsx-03/result.json` | `291000f0-d253-4718-b4b3-40347120e34f` | 约59秒返回候选，原过严的全语义引用覆盖检查拒绝；原始候选未保存，不能推断具体漏了哪些 ID |
| `workflow-xlsx-04/result.json` | `4262bd81-8ebe-411f-a280-1f43ab01f292` | proposal 超时；安全诊断为等待响应头约59733ms、收到0字节 |
| `workflow-xlsx-05/result.json` | `c54ca972-ba16-4529-b22f-fc6cb8fd0a88` | 部分交付，仅岗位职责/临时工作两条发现；结论、概况与建议缺失；候选核验剔除提示可见，完整验收未通过 |

2026-10-26 01:46 对存档只读复核：`workflow-*` 共11次保存尝试、9次有效附件聊天请求、2个独立原始文件/任务；最早 result 存档修改时间为 2026-10-25 23:55:30+08:00，最晚为 XLSX05 的 2026-10-26 01:31:02+08:00。存档修改时间不是模型调用时间。9次有效请求均未模拟响应、未写文件 grant；前述首次两次 XLSX 请求另列，不与本表混合。授权审计数、重复请求数和模型内部调用数不同，本次不据前两者推算后者。

后续安全日志已将部分超时定位到等待响应头、响应体尚无字节；这不能进一步证明供应商在排队还是生成，也不证明连接各子阶段耗时。不得通过盲目重复请求或提高预算宣称问题解决。一次拟进行的真实 Excel 诊断曾被自动审批连续两次拒绝，当时尚未执行，随后请求用户精确授权；用户后续批准及实际执行另见下一节，不计入上述截至01:46的请求数。

本阶段结论：预授权生效已有真实证据，原文件从上传到部分交付的链路已有证据；完整内容验收仍未通过。XLSX05 的4项 NOT_ENTAILED 与2项前提拒绝保留，后续核验修补不能倒写为此请求已通过。普通员工真实流程、Office 文件生成下载及生产验收没有因此获得成功结论。

## 获准诊断与正常浏览器复验（截至 2026-10-26 09:00）

用户在2026-10-26明确允许一次真实诊断。`logs/attachment-capture-20261026T003316Z/` 的初次初始化失败为 `OriginalGoalContextUnavailable`：诊断 ASGI runner 未像正常 uvicorn 启动过程加载 `.env`，未发送聊天、零模型调用，登录与登出记录单独保留。修正仅为 runner 加载 `.env`，没有为此修改生产配置或预算。

随后 `logs/attachment-capture-20261026T003451Z/` 完成请求 `6d59fd38-5758-4b25-8c0c-b234e9274f14`。本地调用记录含完整候选/核验输入输出，供授权诊断使用；公开说明只记录来源结构和证据位置，不复制人员与业务正文。`version.json` 记录 ASGI 依赖替换为0、未进入后台 lifespan、未绑定监听端口；沿用其声明的既有 `InstructionSkills=false` 进程设置，不笼统称所有运行参数均无override。`logout.json` 为200且会话撤销确认。本次使用磁盘verifier，其摘要与当时 source79c 已加载版本不同，不能称为XLSX05的原响应重放或共享版本验收。

**调用数纠正：** `summary.json.model_calls=10` 是捕获器仅包装 `PublishedModelGenerator.complete` 的范围，包含1次proposal和9次verify，原始summary不改。按 `logs/query_log/spans.jsonl` 中同一 trace 的 `model.completion`、以 span_id 去重，还包含 `query_understanding/generate` 的 `c194e92f1e184f05`（13891ms），故该完整请求实际为 **11次模型调用：1次路由+10次附件分析**。不把 `operation.started` 和完成记录重复计数，也不以网络政策事件数量计模型调用。

诊断候选共9条，真实拒绝3条：结论仅引用E1标题，概况引用E1–E4但陈述超出其周期范围，季度/年度组合仅引用E40–E43而缺年度支持；见 `call-001-output.json` 的 `claims[0]`、`claims[1]`、`claims[5]` 及 `verification.json`。另有责任主体没有来源、任务本职/兼岗关系混淆被模型核验放过，独立核对未将其算作正确。原始记录与这次诊断独立保留，不据此编造XLSX05未保存的候选。

本阶段受控加载证据为 `artifacts/r2-release/attachment-workflow-20261026-06/loaded.json`：API PID `51252`，源码摘要 `95acdf3d6a049eb00db9c4f9c86feeef49d739f3bde3e5a035fc17e669700307`，健康/就绪正常，配置与模型发布未改变。此版本不包括其后实施的私有来源组补丁；后续source190dda加载另列。

正常浏览器复验 `workflow-xlsx-06/result.json` 使用原件，request `a112bbba-cdc0-44c5-a074-036b5d92f7cd`，起止记录为2026-10-26 08:48:17–08:50:09（Asia/Shanghai），模拟响应0。实际仍为部分交付，仅两条发现，6项 NOT_ENTAILED 与2项前提拒绝，**完整用户验收未通过**。同trace去重后的10条 `model.completion` 为 **1次路由+9次附件分析（1次proposal、8次verify）**；路由span `5d37cb9140834ebb`，proposal span `f09b32a402fb4163`。不将诊断结果和本次正常浏览器结果拼为一次通过。

截至09:00，`workflow-*` 另增XLSX06，成为12次保存尝试、10次有效浏览器附件聊天请求、2个原始文件任务；此前11/9为明确时点的历史统计，不覆盖。初始化失败与一次有效ASGI诊断另列，不纳入浏览器计数。当时Analysis私有显式来源组正在实施，以改善41段/61行碎片引用；不改chunk manifest、正式DTO、权限、全文或预算。其后加载与真实结果另列，不能倒写为本批已经通过。

## 私有来源组加载及原件复验（截至 2026-10-26 09:25）

`citation-groups-joint-final.xml` 保存137项联合定向测试全部通过；前序 red、context、cross-map、regression 等批次保留，存在重叠，不累计。Analysis私有G来源组属于模型输入/输出的内部表示，正式Evidence/引用身份、原文、chunk manifest、DTO、权限与预算保持原边界。测试证明隔离结构与兼容性，不证明模型的完整内容效果。

最新加载为 `artifacts/r2-release/attachment-workflow-20261026-07/loaded.json`：source `190dda0353949f6b4ebd00498977e5a54131fb4971ea9595d8a1db2aec919a9e`，API PID `46800`，parent PID `52632`，健康/就绪正常；配置未改变，模型发布仍为 `888decec367c46ef820a71912c8ce94d`。该记录已包含私有来源组补丁，不能继续描述其为未加载。

| 正常浏览器原件复验 | request ID | 实际交付 | 全请求模型调用（同trace、model.completion按span_id去重） |
|---|---|---|---|
| `workflow-xlsx-07/result.json`，09:17:11–09:19:03 | `5ff6f7a9-af2b-401d-bd19-694605b1d312` | AnswerView为partial，5条发现，结论/概况/行动缺失，剔除限制可见；完整验收未通过 | 13次＝query_understanding/generate 1次＋attachment_analysis/complete 12次 |
| `workflow-docx-07/result.json`，09:21:29–09:23:39 | `9d06c723-4a69-4c82-a8cd-f4a8bc1e18c4` | AnswerView为partial，4条发现，结论/概况/行动缺失；完整验收未通过 | 9次＝query_understanding/generate 1次＋attachment_analysis/complete 8次；其中1条模型完成记录为error/STEP_FAILED，仍计为调用 |

两次均使用原件、模拟响应0、grant写入为空；保留ready/live/history/answer-start截图。历史消息的 `delivery_status=complete` 仅为消息终态，不能覆盖AnswerView的partial或内容缺失。DOCX07曾被自动审批拒绝，用户明确允许本次后才执行；不将此前拒绝计作模型调用。上述调用数来源为 `logs/query_log/spans.jsonl`，不依据耗时猜测具体repair分配，不把started/完成重复计数。

截至09:25，`workflow-*` 共14次保存尝试、12次有效浏览器附件聊天请求、2个原始文件任务；历史统计按各时点保留，诊断仍另列。用户又明确允许一次补充XLSX诊断，`logs/attachment-capture-20261026T012444Z/` 在本次核对时运行中；不填写最终状态、调用总数或验收结论。已加载来源组尚未解决完整内容问题，后续仍需依据真实证据定位，不能把两个文件或多个请求的部分内容拼接为一次完整通过。

## 补充XLSX诊断完成与待完成修补（2026-10-26 09:34）

`logs/attachment-capture-20261026T012444Z/` 的请求 `9aea486a-a44c-4017-980f-2d3ce9c636c1` 已完成；`version.json` 保存的关键生产文件摘要与source190dda加载记录一致，`logout.json` 为200且会话撤销确认。本次是用户明确允许的补充诊断，不是新增浏览器验收；workflow仍为14次保存/12次有效浏览器请求，诊断另列。原summary、候选和核验记录不改写。

`summary.json.model_calls=11` 仍仅为complete捕获范围：1次proposal（47.984秒）和10次verify。按 `logs/query_log/spans.jsonl` 同trace的model.completion、span_id去重，包含路由generate的 `4f6f24534db3498e`（14859ms），完整请求实际为 **12次模型调用＝1次路由＋11次附件分析**。本次为 `verified_with_limitations`；11个候选中7条finding通过，conclusion、overview和第一项recommendation为 `ATTACHMENT_SEMANTIC_NOT_ENTAILED`，第二项recommendation为 `ANALYSIS_PREMISE_EVIDENCE_MISMATCH`。后者的两条finding前提虽通过，但核验后的证据集合收窄、不再包含该建议引用的E27，不能仅凭前提通过宣称建议有完整支持。

本次原始候选11条均未选择任何G组，仍逐段选择E引用；摘要或受众表述缺少实际支持来源。证据见 `call-001-output.json`、`verification.json` 与各call记录，只公开来源结构，不复制敏感原文。当前可确认的拒绝属于引用支持/前提关系问题，未表现为本次调用超时、预算耗尽或ID解码错误；不据此否定此前真实超时历史。

正在修补的最小范围为Analysis私有来源单元：proposer仅显式选择G或未归组E，完整原文事实前提绑定规则扩展到recommendation。独立复核正在核对该局部绑定修复与既有Analysis合同的一致性，不新增跨层字段、用途、预算或开关，不改变chunk manifest、原文和权限。修补尚未加载、尚未取得后续真实浏览器完整验收；7条发现通过不代表整份分析已完成。

## 最终有限请求与当前未完成项（2026-10-26 12:03）

后续修补包括私有来源上下文不再按2000字符拆散、完整原文事实前提、原阅读顺序、重复引用安全规范化及proposer引用权限边界，保持正式合同、来源权限、预算和开关范围。`attachment-final-context-verifier-joint.xml` 为单批169项后端定向测试全通过；此前137项等批次存在重叠，不累计为全仓通过。最新受控加载见 `artifacts/r2-release/attachment-workflow-20261026-09/loaded.json`：source `e3d2d329402313ef197e595b9363c6847d859de3022f1fab91e916eeaeeaa27f`，API PID `20352`、parent PID `58268`，健康/就绪正常，配置和模型发布未变。下述前端小修后API未再重启。

| 独立运行 | request ID | 实际结果 | 完整请求模型调用 |
|---|---|---|---|
| `workflow-xlsx-08/result.json`（前一版本失败保留） | `fddcc31e-4460-44a8-b0da-5ee90d71d065` | partial，有概况，缺结论及行动；不是artifact09成功证据 | 10＝路由1＋分析9 |
| 有限请求1：`logs/attachment-capture-20261026T022844Z/` | `53329fa0-e2cf-455d-9746-4d03238af236` | XLSX诊断；7项NOT_ENTAILED、1项VERIFIER_RESPONSE_INVALID，带限制；logout200 | 10＝路由1＋分析9，原summary9仅complete |
| 有限请求2：`logs/attachment-capture-20261026T023227Z/` | `a12617f0-59ee-4779-bd75-c01eccfa41d2` | DOCX诊断；2项NOT_ENTAILED，带限制；logout200 | 10＝路由1＋分析9，原summary9仅complete |
| 有限请求3：`workflow-xlsx-09/result.json` | `f5d0d6c6-2f8a-4080-b915-e2ac464c4dfb` | 概况、4条finding和2项action交付；conclusion仍为“—”，1项NOT_ENTAILED，整体未通过 | 10＝路由1＋分析9 |
| 有限请求4：`workflow-docx-09/result.json` | `33c8abba-7f56-411d-b28d-b04ff5da8686` | conclusion、overview、4条finding、1项action交付；另1项action被拒，partial，不宣称整份全部通过 | 10＝路由1＋分析9 |

DOCX08被自动审批拒绝、未执行，没有有效请求或结果目录，不计调用。用户随后明确允许的有限4请求已全部执行。表内模型数均按 `logs/query_log/spans.jsonl` 精确trace、model.completion、span_id去重，包含generate与complete；原始summary不改。两次诊断用于发现问题，不能替代或拼接最后两次正常浏览器结果；raw输入输出仅在授权本地证据目录引用，不复制业务正文。

截至12:03，`workflow-*` 为17份result、15次有效浏览器附件聊天请求、2个原件任务；2份工具/环境失败未发请求。诊断独立统计：4次有效ASGI诊断、1次初始化失败；首次共享两次超时另列，不混合。后续追加2次的结果另见下一节。请求数不是独立输入数，也不等于模型调用数。

历史概况默认折叠是既有renderer行为，展开后正文存在，不是数据丢失。历史partial消息头误显示“已完成”已在 `apps/web/src/components/MessageBubble.vue` 最小修复，通过Vite热加载；该文件SHA256为 `cd62bea2dec90d272f37ad0c0130b999eadafe1bd267710158a5ec34397da9a7`。`history-outcome-green.xml` 单批74项前端测试全通过（48+13+13），与169项后端分别记录，不相加宣称全仓通过。

`history-ui-final-05/result.json` 的只读真实浏览器验证已通过：2个上述最终请求的历史消息均显示“部分交付”，概况展开后正文可见；model_requests为0，POST `/api/chat` 阻断，logout200。这只验证历史展示，不增加模型调用或改变内容验收结论。前四次脚本失败原样保留：`history-ui-final` 的宽路由误拦GET聊天元数据，其model_requests=1为阻断计数而非完成的模型调用；02/03为会话刷新/初始化侧栏定位问题、04为aria-expanded匹配多个菜单按钮，均非产品回归且未调用模型。不能删除这些记录或将其写成通过。

**12:03阶段结论：未完整修好、未结项。** 当时追加2次请求的授权尚待答复；用户随后明确批准并已执行，事实另见下一节。历史展示修复不掩盖内容缺口。

### 用户追加2请求后的最终停点（2026-10-26 12:19）

用户随后明确允许追加2次请求，两次均已执行，没有新增API源码或再重启。`logs/attachment-capture-20261026T041114Z/` 为诊断请求 `000c3356-e50f-44db-b72f-e80e75c40d86`：summary10仅覆盖complete，按同trace的model.completion、span_id去重，实际 **11次＝路由1+分析10（1proposal+9verify）**，logout200。结论、概况、3条finding及2项action获支持，另2条finding被拒；9次核验输入的61段原文、顺序及ID范围正确，未发现新的交接缺陷。结论仍存在本职/兼职AI任务分类歧义，模型supported不等于内容已正确，不能据此宣称结论质量通过。原始内容只引用本地证据位置，不复制业务正文。

最后正常浏览器 `workflow-xlsx-10/result.json`，request `75ea72d1-735e-434d-a413-b70f47e136e2`，12:14:59–12:16:38，模拟响应0、grant写入为空；同trace独立去重 **10次模型调用＝路由1+分析9**。结果仍为partial：conclusion“—”，overview、4条finding、1项action非空；不能与诊断中获支持的结论拼接成完整成功。

最终workflow为 **18份保存结果、16次有效浏览器请求、2个原件任务**；**5次有效ASGI诊断、1次初始化失败**另列，首次共享两次超时仍另列。有限6请求（先4后2）全部用完。当前无有证据的新补丁，剩余候选/独立核验质量不稳定；技术补丁已加载，但整体用户收尾未通过、未结项。不追加诊断、模型请求或新任务。

### 最后本地稳定性修补及未加载边界（2026-10-26 12:34）

之后本地确定性复现发现：verifier的E别名在源排序前按canonical hash分配，相同内容重新上传产生新UUID会改变模型输入，文件表中的raw附件引用也不是语义内容。私有稳定性修补使可信同内容单源的prompt字节一致，并仍映回每次各自的正式ID；不放宽来源范围。verifier文件SHA256为 `96fa2d5abe81a8bef594596da8ec5160dd8d9cebc01ebf353c736045f07cbf4c`。`verifier-stable-red.xml` 2例失败 → `verifier-stable-green.xml` 41项通过 → `verifier-stable-joint.xml` 184项通过，另有独立复核；这些是重叠的隔离批次，未新增模型请求，不证明此前NOT_ENTAILED的根因或完整内容已正确。

仅冻结的artifact10快照为 `ca6ff78694100a91ecbceeb78781b3fb96a769871a1f343bc6c4b421d5e7591c`，相对09有41条路径变化，含另一Office任务的共享API、配置和DTO。`2026-10-26-office-natural-language-plan-proposal-v1.md` 为PROPOSED待审，`2026-10-26-office-trial-business-acceptance-v1.md` 明确共享启用另排，因此没有prepare、重启或加载artifact10。证据为 `artifacts/r2-release/attachment-workflow-20261026-10/not-loaded.json` 与 `read-only-current.json`：12:34 API20352、parent58268、加载身份与sourcee3d2记录一致，ready。最新稳定性补丁仅工作区完成，待协调加载；不得笼统称全部当前补丁均已生效。未增加模型请求，用户完整收尾仍未通过、未结项。

### 续修加载及一次正常浏览器验收（2026-10-26 13:44）

用户随后明确继续修复。补齐proposer文件表rawref的同类私有输入稳定性遗漏，strategy文件hash为 `9bbc033a3cd060309fb3fd4a7ed5247f4dece64ec24ff84f3cd07069c54b6049`。`proposer-stable-final.xml` 170项通过；原red2失败及命名green但仍含2失败的中间批保留。`verifier-stable-joint.xml` 184项、`pending-office-off-compat.xml` 53项、`history-outcome-green.xml` 74项为独立且有重叠批次，不累加为全仓通过。53项覆盖默认关闭、旧接口兼容、两个新prepare入口关闭时不读取原件、不调模型、不建任务。

`artifacts/r2-release/attachment-workflow-20261026-11/loaded.json` 确认source `aba9b0ed049ca773ea2db11970b5bf47c4ab47d646090baaa8189989d3bb1546`、API PID6724、parent59356，health/ready正常；`stopped.json` 记录原进程正常停止一次。维护进程显式保留 `FF_V2_MANAGED_INSTRUCTION_SKILLS_V1=false`、`FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1=false`、`FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1=false`，其中后两项为新增明确关闭键；根`.env`对应三项true未修改，不能用根配置推断当前进程启用。新的Office功能未启用，模型发布仍未变。预检曾因并行测试/CLI探针漂移停止，确认非运行文件后在prepared/loaded记录差异；生产API源码漂移仍严格阻止加载，没有覆盖其他任务文件。

首次拟执行XLSX11被自动审批拒绝、未执行，不计请求。用户随后仅授权一次正常浏览器请求，已执行并用完：`workflow-xlsx-11/result.json`，request `d9b8c268-124e-4c22-896e-d5ebbfbafeb3`，13:21:40–13:23:24。原件19191字节、SHA256 `ec02452d9dce0685b7dc6a6de745d64df866fc0c9f62ec5729cc416a5ca63780` 一致；chat1、HTTP200、mock0、grant0。按同trace的model.completion去重span_id，实际10次模型调用＝路由generate1+附件complete9。正式AnswerView为partial，`api.stdout.log:80` 记录1项 `ATTACHMENT_SEMANTIC_NOT_ENTAILED`。结论/概况非空、3条finding、2项action，刷新四部分及“部分交付”保留；展开概况属于既有展示行为，非数据丢失。

独立内容审查单独保存为 `workflow-xlsx-11/semantic-review.json`，不改原result或截图，结论为 `display_restored_content_accuracy_not_fully_passed`：实际 `#VALUE!` 位于M45/L49，备注K45/K49为空，不能归因到备注列；L29/L30/M29是未标注计算的公式缓存值，不能当作确定日期。桌面/接待对应20小时，对比全部非本职80小时，不能支持“主要是桌面”概括；本职AI与非本职AI事项须区分，负荷评价须标为有边界的解释而非已测量事实。模型supported和展示非空不等于内容独立验收通过。

当前workflow **19份保存结果、17次有效浏览器请求、2个原件任务**；5次有效ASGI诊断与1次初始化失败另列，无新增Word复验或原始模型诊断。本次新增的一次正常浏览器授权已用完，未追加请求。当前状态是四部分展示恢复、内容准确性未全通过、整体未完整结项；不写“所有功能已好”，不以追加试跑替代剩余问题记录。

### 后续定向验证（分批记录，存在重叠，不累加）

| 证据 | 结果 | 范围 |
|---|---|---|
| `attachment-history-green.xml` | 77通过 | 失败持久状态、聊天历史与记忆兼容；保留 red/context-red |
| `http-diagnostics-compat.xml` | 68通过 | 受控 HTTP 与模型生成入口；诊断不记录正文 |
| `private-ids-green.xml` / `private-ids-compatibility.xml` | 69 / 47通过 | 私有编码、canonical 回填、越界/重复拒绝及全文/定向兼容 |
| `private-ids-primary-runtime-fixedtmp.xml` | 11通过 | primary runtime；TEMP/Windows socketpair 原失败另存 |
| `prompt-files-green.xml` / `prompt-purpose-green.xml` / `prompt-granularity-green.xml` | 76 / 78 / 82通过 | 文件元数据去重、输入完整性、分析粒度、详尽要求与源语气；三批重叠 |
| `coverage-semantics-green.xml` | 102通过 | 全部源处理、失败 map 不算覆盖、引用范围与最终 closure；保留 red |
| `delivery-projection-green.xml` | 71通过 | 引用投影、文档模板、全文/定向交付与 planner；原失败保留 |
| `overview-narrowing-regression.xml` / `overview-safe-diagnostic.xml` | 132 / 14通过 | 概况前提与安全诊断；两批重叠 |
| `verifier-symmetry-red.xml` / `verifier-symmetry-green.xml` | 4失败 → 57通过 | 此批当时仅磁盘回归；随后诊断与source95ac浏览器结果另列，不以57项通过代替真实验收 |
| `workflow-frontend-regression.json` | 71通过 | 前端受影响回归，不代替真实最终内容验收 |
| `workflow-attachment-evaluation.xml` | 3通过 | 原冻结附件检索评测，未改预期 |
| `citation-groups-joint-final.xml` | 137通过 | 私有来源组联合回归；source190dda已加载，但XLSX07/DOCX07完整用户验收仍未通过 |

原始失败、夹具修正、环境阻塞和每批 XML 均保留。测试只证明对应补丁与隔离输入，不把跨版本、不同文件或不同阶段的成功拼成一次完整链路成功。

## 已交付行为

1. 企业通过精确 workspace/profile、目的地版本和用途规则批准附件模型使用。普通员工不需要 `network.egress_grant.manage`、逐文件 grant 或逐请求确认。
2. 所有实际发送继续验证当前身份、来源/父来源、读取权、版本、用途、服务状态、预算、凭据及审计。企业规则只成为适用附件的批准依据，不是无条件放行。
3. 登录后非阻塞准备，进入对话复用，同身份/会话/绑定版本的进行中请求去重；退出、换身份、换绑定和显式刷新正确处理。缓存只是显示数据，不是发送令牌。
4. 命中企业政策的上传/发送用途不再创建或续期 15 分钟许可。服务端不查适用来源的 grant 列表；部署规则在服务构造时读取，不增加每次模型调用的 `.env` 解析。
5. 原精确许可模式、内网模式及各类来源的原限制保留。旧 grant 撤销提示明确企业预授权仍可能独立允许，已发送内容不能撤回。
6. 独立复核发现并修复历史会话提示问题：会话绑定接收方与新发布不一致时不给企业预授权提示，实际发送也不能使用不匹配上下文。

源码基线 HEAD `c9bc4377`，含大量原有 dirty 修改；`baseline.json` 只记录相关文件摘要，不是完整原始快照。没有重置/覆盖 Office、Instruction Skill、启动器和其他任务修改。下表为最初预授权增量，后续附件处理增量与证据见上节；不将工作树其他修改归为本轮成果。

## 主要修改位置

| 模块 | 文件 |
|---|---|
| typed 部署规则与只读投影 | `apps/api/app/domain/network_policy/contracts.py`、`packages/shared-types/src/networkPolicy.ts` |
| 唯一策略匹配及调用前事实 | `apps/api/app/domain/network_policy/policy.py`、`apps/api/app/application/network_policy_service.py` |
| 真实构造接线 | `apps/api/app/api/network_policy.py` |
| 既有审计事务 | `apps/api/app/infrastructure/persistence/sqlite_network_policy_store.py` |
| 配置及镜像 | `apps/api/app/core/config.py`、根 `.env`/`.env.example`、`apps/api/config/application.local.yaml`/`application.example.yaml` |
| 登录准备与请求复用 | `apps/web/src/components/AppShell.vue`、`apps/web/src/stores/dialogue.ts` |
| 接收方精确匹配、上传/发送与说明 | `apps/web/src/api/networkPolicy.ts`、`apps/web/src/views/DialogueView.vue`、`apps/web/src/components/SourceEgressGrants.vue` |

合同与决策：[网络合同](../../api/network_policy_v1.md)、[ADR](../../decisions/2026-10-25-attachment-model-preauthorization-v1.md)、[计划](../../plans/2026-10-25-attachment-model-preauthorization.md)、[操作手册](../../architecture/system_operating_guide.md)。

## 验证证据（按保存批次，不跨批累加）

| 证据 | 结果 | 实际边界 |
|---|---|---|
| `backend-red.xml` | 原始 1 个用例失败 | 无文件 grant 普通员工的合法附件原先不能按企业政策获准 |
| `backend-final.xml` | 单批 204 个独立 node 全通过 | 9 个后端文件，涵盖策略、来源、OCR、实际服务、审计存储与受控 HTTP；包含早期 matrix/service 覆盖，不再次计数 |
| `backend-bound-hint-red.xml` / `backend-bound-hint-green.xml` | 先复现，再 4 项通过 | 历史会话接收方提示修复；只有 1 个新增 node，另 3 项与前批重叠 |
| `independent-after.xml` | 单批 16 项通过 | 真实临时 SQLite、真实 owned 原件/派生来源、授权服务和 HTTP 控制流程；DNS/socket 替换成捕获 fake，不是外部服务 |
| `independent-time.xml` | 独立 1 项通过 | 固定时钟推进 20 分钟无需续期文件许可；实际调用 deadline 过期仍拒绝 |
| `independent-audit.xml` | 独立 1 项通过 | 新政策来源审计写入失败，发送捕获为空 |
| `frontend-final.json` | 单批 6 文件、117 项通过 | Vitest，包括准备复用/身份失效、精确接收方匹配及旧 grant 兼容 |
| `frontend-summary.md` | vue-tsc + Vite build 通过 | 不等于浏览器运行或共享环境已加载 |
| `compatibility.xml` | 192 项中 190 通过、2 失败 | 另列网络/模型/聊天/配置/试运行兼容及附件检索评测；2 项失败发生在 Office 临时文件 hard-link 长路径，短路径复核另存，不覆盖原失败 |
| `compatibility-short-path.xml` | 同一 Office 文件的 5 项全通过 | 使用明确不存在且位于工作区内的短 pytest basetemp，未改业务代码或断言；覆盖前批 2 个失败 node 及 3 个已通过 node，不重复累加 |

`compatibility.xml` 中受影响冻结附件检索评测的 3 项均通过：`test_catalogue_schema_guard_bindings_and_safe_content`、`test_strategy_and_ranker_meet_v1_thresholds`、`test_catalogue_is_isolated_from_training_candidates`。没有修改冻结评测预期。

初始测试环境问题单独记录：Windows 沙箱内 TestClient 初始化卡在 asyncio socketpair；TEMP 路径不可写曾导致 independent-initial.xml 的 setup errors。后续在获准的本机隔离测试权限、专用可写临时目录执行。不修改安全校验或测试期望来掩盖这些问题。

兼容批的 2 项 Office 失败为嵌套临时路径下 `os.link` 的 WinError 3；仅缩短 basetemp 后同文件 5 项全部通过（23.18 秒），原兼容 XML 保留。本轮没有借机修改文件存储实现；这不构成任意 Windows 长路径均可工作的承诺。最终涉及本轮的测试节点均有通过结果，没有把重跑伪装成原 192 项单批全绿。

前端 `frontend-before.json`/`frontend-after.json` 保留早期状态；旧 lifecycle 断言与先前 Instruction Skill 的第六个参数不一致，按已有调用精确补齐，没有删除断言。浏览器早期环境、fixture 文字及动画测量失败也保留，成功结果以明确文件为准。

## 实际浏览器范围

`frontend-browser.json`：真实 AppShell、DialogueView、Pinia 和文件输入，所有 API 拦截为合成数据。登录准备 1 次，进入对话和重复 prepare 复用；上传合成 TXT 后 ready，输入/发送按钮可用；显式刷新再请求 1 次，退出清空状态。共 15 个 API 请求，文件许可管理请求 0；没有发送分析请求。

`frontend-browser-send-denied.json`：另一独立运行，真实前端点击发送，捕获 `/api/chat` 中附件、会话、cloud 模式及绑定 revision；合成后端返回 403 后显示拒绝、保留草稿附件、不显示完成、不自动重发。共 18 个 API 请求，availability 3 次（准备、拒绝后刷新、显式刷新），文件许可管理请求 0。

对应截图 `frontend-browser-ready.png`、`frontend-browser-send-denied-rejected.png` 已由前端 agent 目视检查，并检查提示与输入框的对齐。两次都没有真实后端/模型，不拼接成一次完整员工到最终文件的验收。

## 性能：实测收益与不能声称的收益

独立合成授权各执行 8 次，原样本在 independent-after.xml 的 `synthetic_authorization_measurement`：

| 模式 | grant 查询 | SQL SELECT | 身份检查 | 来源检查 | 中位耗时 |
|---|---:|---:|---:|---:|---:|
| 旧精确许可 | 8 | 112 | 8 | 8 | 16.105 ms |
| 企业预授权 | 0 | 104 | 8 | 8 | 16.517 ms |

确定收益是减少逐文件许可请求/查询、免去创建续期流程、提前准备并复用前端可用性。增加政策审计也有成本，本组后端授权中位数没有改善。后续已记录真实模型尝试及超时，但没有同条件整体延迟对照、OCR测量或完整内容交付通过证据；不能由授权微基准、私有输入压缩或某次部分交付推导整个回答显著加速。没有建立新的常驻授权缓存。

## 部署状态与回退

启用前仅新增关闭/空的两项配置及中文说明；该历史状态已被明确授权后的加载取代。当前根 `.env` 为 `FF_V2_ATTACHMENT_MODEL_PREAUTH_V1=true`、精确企业规则一条，本地 YAML 同步；`.env.example` 与示例 YAML 仍关闭/空。没有给实际账号新增角色或创建逐文件许可。规则精确限制本报告记录的 workspace、runtime profile、`glm-current@1` 及七个既有用途，不扩展其他接收方或知识库/数据库来源。

共享预授权已有真实允许证据，最新API加载为 `attachment-workflow-20261026-11/loaded.json`（sourceaba9、PID6724）；三个相关进程开关明确false、根`.env`未改，新Office功能未启用。artifact10未加载保留为历史，稳定性补丁现已在artifact11加载。XLSX11展示恢复但独立内容审查未全通过，Word未新复验；不能以测试、加载或非空展示替代完整内容验收。

回退关闭新开关后回到旧精确许可模式，旧有效 grant 可能继续允许；紧急停发使用既有连接禁用。已外发内容不能撤回。正文关键词不决定商业秘密，手工上传文件的历史出处也不会被自动识别；企业批准范围需接受该边界。

## 交付限制

未运行无关全仓测试。已进行管理员真实页面、原始 DOCX/XLSX、真实云模型的附件分析尝试，部分内容可以交付，但完整用户验收未通过；没有本轮文件生成或下载成功证据。没有新增依赖、数据库表、SSE/Envelope 字段、模型用途或业务能力。最初隔离批次的独立复核见 [review.md](review.md)，后续证据以上文逐批记录为准。

artifact11技术补丁与免逐文件许可已生效；XLSX11四部分显示恢复，列定位、分类/负荷概括仍未全通过独立内容审查，整体未完整结项。Word未新复验，普通员工真实流程仍只有隔离证据，负责人技术理解未独立确认。历史有限6请求和续修本次新增的一次正常浏览器授权均已用完；不追加模型、诊断或新任务。
