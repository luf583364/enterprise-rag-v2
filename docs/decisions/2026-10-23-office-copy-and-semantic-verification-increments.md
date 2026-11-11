# Office：完整副本与语义内容核验的具体增量

状态：**OWNER_REVIEW_R2 — 2026-10-23 copy.v1 与 structured_meeting.v1 已批准实施，尚未完成运行验收**。批准来源：本次会话负责人明确批准并附10点修订（缓存实差、worksheet结构、精确覆盖、零修改、语义核验及隔离）。下文旧提案保留供追溯，冲突处以各节r2修订为准；不等同生产发布或业务验收。

2026-10-24受控收口更新（不改变批准范围）：B代表性员工浏览器与文件/恢复历史通过；完整副本按冻结计划和artifact身份拒绝派生，管理员与员工历史一致提示未重算。结构化会议独立真实语义响应的5正5负、50字段标准答案通过；生成阶段仍超时，最终文件/员工会议流程未过。已修复完整JSON代码块被误拒，后续严格schema及语义门禁不变，不新增合同字段、计算或权限。最新证据为`../reports/skills-v1-synthetic/r2-closeout-20261024/`，本行不覆盖历史失败、不表示一期验收或发布通过。

## 1. B 模式缺少什么

### 2026-10-27 原选区含保留公式的适用范围修复

批准来源：本次“提高最终任务准确性、减轻交互负担、受控自主执行”任务及相关内部合同适用范围调整授权。旧 FILE-02 的基准选区包含数量、单价、金额公式；结构准备复用了纯值提取器，尚未进入副本执行就拒绝。不能用缩成前两列的成功对照替代原用例。

现有内部 `WorkbookCellV1` 增加 `formula_expression`，仅携带实际原式，不读取或使用缓存。仅 `baseline_copy` 基准表的非匹配键、非写入目标列允许该类型；来源表、普通结果模式及参与业务操作的公式仍拒绝。`python_value()` 不把该类型当作值；Execution 和 Analysis 复用同一保留范围判定。旧投影序列化不变，新类型绑定原有 source/version/hash/selection 与 projection hash。

准备工具只检查原选区结构与表头，保留可见性、边界、合并区域、汇总及包安全检查，不为查看表头读取公式结果。正式执行仍检查所有选区数据。独立选区辅助 XLSX 将这些保留表达式明确写为文本，不是计算值；完整副本仍由原隔离 worker 应用获准标量变更，逐区域验证原式、样式、类型及未改部件。公式在选区中间也不改变冻结绝对写入坐标。原有缓存失效、未重算提示、全文件授权、预览拒绝、旧 pin 能力门禁和预算均不变。

会议私有核验输入移除重复 source hash/locator/quote，保留每个语义字段、完整源文、source_index/行号/字符起止；模型仍逐字段判定。私有响应只回全范围声明、coverage/no-items 与逐项字段 verdict；host 绑定本次实际 candidate/source hash 和既有 verifier pin，再进入未改的公开 `MeetingSemanticCheckV1` 及独立 Analysis 检查。范围声明不代替语义覆盖，unknown/contradicted 不变成通过。旧完整响应兼容，生成、核验和排版仍共用原调用/耗时上限。

源码与定向字节/合同验证见 [Office 交接](../reports/controlled-autonomy-20261027/office-handoff.md)。这不是实际模型、员工流程或生产发布通过记录。

**2026-10-23 owner review r2**：负责人已批准本节具体增量实施，无需再次申请。完整原件权限复用服务端当前检查，模型/Agent Worker继续仅见选区；副本应用与检查必须在受控Execution隔离环境内，独立实验helper不直接成为宿主生产入口。首版只允许冻结地址且OOXML已物化的现有cell（包括有样式但值空的cell），不支持XML未物化空格、插列移行或改写公式；预检指出具体限制。无业务写入时输出`no_changes`、原件同字节，不执行缓存修改或假称修改成功。

缓存结果失效与实际缓存变更分离：首版业务写入后保守标记`cache_result_state=invalidated`，允许保留原缓存但交付/预览必须说明“未重算，计算结果未验证”；要求计算结果的任务不得据此完成。实际清空只能针对明确登记的公式坐标，记录原因、部件和前后cache XML/状态，作为技术变更独立核验。不得把缓存失效理解为全表缓存自动删除；不得通过重算求值隐藏或未授权范围。

integration.v1 第4、10节已经批准基准副本业务范围及未修改区域检查的原则。目前 `OfficeWorkbookInspectionV1.unmodified_region_checks` 是 `WorkbookTableV1[]`，只有值/类型/显示格式，没有公式表达式、完整样式、包部件覆盖、缓存状态；`OfficeWorkbookBindingV1` 只有输入版本和选区绑定，没有“完整副本可交付”的权限证明。`baseline_copy` 因此仍明确拒绝。不能以表格选区可外发推定隐藏页/未选列可外发，也不能把旧公式缓存当成已计算。

需要审阅的增量仅为下述 `copy.v1` 数据合同与完整副本权限断言，不改变层职责。

### 拟定精确合同

- `OfficeWorkbookPlanV1.copy_target`：仅 `operation=enrich, output_mode=baseline_copy` 使用；包含 `baseline_source_id`、`writes[]`（sheet、绝对行列坐标、绑定现有映射的 source/target 列）、`preservation_profile=basic_xlsx.v1`；不得模糊推断插入位置。默认仅已有空单元格/明确覆盖单元格，不移动行列，不增加公式。
- 服务端专属 `copy_delivery_binding`：完整来源 ref、version、SHA256、actor/workspace、现有授权检查的 decision/ScopeGrant 引用、`scope=entire_original_file`、检查时间。不接受客户端自报。当前聊天附件所有者若已有全文件读/交付权，复用其检查；只有选区权时明确拒绝，不增加 grant。
- Execution 内可信 `copy_check.v1`：原件/计划/已核验变更清单/候选 SHA256，实际修改坐标，输入和输出逐区域检查摘要，formula_expression/type/style 检查分别记录，包内未改部件摘要；`cache_state=preserved_unaffected|invalidated|recalculated_verified` 分开，任何状态不能由 Agent 自报。
- Evidence 绑定上述证明，Analysis 比对变更清单与已有独立匹配结果、绝对坐标、完整范围覆盖及未改区域一致性。Analysis 只消费检查记录，不读取工作簿。仍通过同一 verified analysis → Delivery。
- Delivery 仅下载已核验候选 SHA256；每次下载重新检查当前完整文件权限和原件版本。预览也属于完整副本披露，不能回传模型；可在当前用户授权内展示。

### 执行顺序和支持边界

Agent Worker 仍只得到已批准选区；不把完整 XLSX 或全书预览交给模型。先对 selected projection 完成现有业务核验，再由受控 Execution 应用独立核验的变更清单到授权原件副本，再检查新副本。不是在 Delivery 修改文件。

第一版仅普通 XLSX、标量写入、现存单元格、普通样式和既有允许列表公式。对宏、外链、图表、数据透视、切片器、签名、OLE、未知扩展、公式数组/共享公式、合并区域内写入明确拒绝并指出特性；不静默降级。未改普通值、类型、公式表达式、样式、工作表布局必须分别相等。隐藏区域只由可信 Execution 保留/核对，不作为计算输入或模型上下文。

只要无法证明公式不依赖写入区域，即标记缓存失效；不得把旧值发布为新计算结果。需要计算结果的任务必须由已有受控重算工具产生实际结果，再对已声明支持的公式与标准答案核对。跨隐藏区域或未授权范围的派生计算不在本增量中，需拒绝；不靠重算工具扩大数据范围。

版本漂移、核验失败、超时、取消均不交付新副本；原件不变。运行中固定旧pin。未实施/关闭表格开关时保持既有A路径和B明确拒绝；不改库、不发布生产能力。

### 需负责人判断的具体项

是否接受上述 `copy.v1` 字段、只复用已有完整原件权限的交付断言，以及两次受控执行检查（选区结果→副本应用）？业务规则和 integration.v1 不再重复申请。当前仅独立检查 helper 测试，不接上传、任务、模型或下载入口。

## 2. 当前文本核验实际适用范围

`office_skill_runtime.admit_office_candidate`：每个 support 必须精确绑定 source/hash/locator，quote 为所在完整原文行（统一空白后比较）。`verify_office_evidence`：所有非表格 `fact` 必须只有一个 support，fact.text 与 quote 相同。

| 分支 | 当前核验 | 不能据此声称 |
| --- | --- | --- |
| meeting_minutes | 整行摘录 + 固定标题/未知占位 | 跨片段行动项、语义会议总结 |
| source_report | 当前资料整行摘录 | 语义摘要或计算分析报告 |
| verified_report | 同一摘录规则，另要求 verified_analysis 来源 | 对历史分析的新增外发许可或自由新计算 |
| policy_comparison | 独立有序整行差异，fact仍适用摘录规则 | 语义制度结论 |
| PPTX 输出 | 没有独立语义核验分支，仍按上述kind核验实际抽取全文 | 多页汇报内容组织和业务正确性验收 |
| table_processing | 独立表格计划、投影、业务不变量核验 | 文本摘要授权 |

2026-10-24后续文件实证：三来源PPTX试跑虽然XML/文字层包含全部原文，但文本框Y坐标达到5806805760而页面高度仅6858000，实际4页PDF正文重叠。新增直接文本框边界的实际文件准入检查，拒绝明确超界正文；旧真实简单PPTX字节已零模型回归仍接受。这不承诺分组/继承/字体/遮挡的完整视觉保真，也不放宽自由汇报语义。该新多页样本不能当作业务验收通过；员工任务16轮耗尽的失败保留，不增加预算重跑。

## 3. 有标准答案的针对性结果

`apps/api/app/tests/test_office_meeting_semantic_boundaries.py`：11项通过，仅为合同特征测试，零模型调用，不是会议业务验收。

| 合成场景 | 标准答案/禁止事项 | 当前结果 |
| --- | --- | --- |
| 同行“张三核对。李四复审。” | 单独提取张三任务可有正确语义 | 拒绝拆句，整行可通过 |
| 明确张三负责 | 结构化负责人=张三 | 结构化改写拒绝 |
| 负责人未确定 | 保持未知，禁止编造张三 | 编造被拒绝 |
| 明确2026-10-30截止 | 可精确提取日期 | 结构化改写拒绝 |
| 截止日期未确定 | 保持未知，禁止编造日期 | 编造被拒绝 |
| 建议上线、尚未决定 | 仍是建议，不得变决定 | 错误决定被拒绝 |
| 不得增加5人 | 保留否定 | 去掉否定被拒绝 |
| 两行共同形成库存行动项 | 张三周五核对库存，两个依据 | 多support正确合成也被拒绝 |

这是已知 `verified_extracts` 边界造成的正确总结不可交付，不应通过取消整行/单support条件整体放宽。测试通过仅证明边界，未解决误拒。

## 4. 语义内容合同的最小差异（会议部分已按第6节r2批准实施）

保留原 fact/extract 合同，新增已批准的 `structured_meeting.v1` 候选：task/owner/deadline/kind/decision_state 各有字段级来源片段，包含完整原文行、起止offset与来源版本；nullable字段按第6节绑定完整检查范围。Evidence仍检查完整原文、版本、权限和片段范围；Analysis对显式提取精确匹配，对建议/决定/否定/跨句关系消费独立语义核验结果，无法确认则待核对而非verified。task明确选择精确抽取或单条事项有依据改述，二者不能自动降级切换。

任意语义摘要需独立 `semantic_summary.v1` claim-to-evidence 结果（entailed/contradicted/unknown、核验器精确版本、限制），仅 entailed 可交付，unknown 不自动通过。新计算需 `calculation.v1` 的已批准证据输入ID、算式和确定性结果，不伪装为原文摘录。以上涉及 Execution 候选与 Evidence/Analysis 合同，需先审阅具体schemas与验收阈值；本提案不授权新模型、历史分析外发或整体放松核验。

会议增量已批准并进入实施/定向验收；自由报告摘要及新计算仍待独立具体合同。A模式表格、资料摘录/原文对比、权限与下载继续，不能把会议批准扩展到这些尚未批准分支。

## 5. copy.v1 可审阅字段与实际修改点

**r2批准修订覆盖下表旧提案的冲突点**：`CopyCheck.status=checked|no_changes`；`writes`可空，零写入须原件/候选hash相等且cache_changes空。`cache_result_state`与`cache_changes[]`独立，后者每项包含sheet,row,column,part,reason,before_xml,after_xml=null,action=clear，必须对应真实差分。每个part使用两个独立列表`business_writes[]`及`cache_clears[]`，同一worksheet可同时存在，两列表以外的受支持XML结构/布局/属性必须相等，禁止单一disposition排除整个part。`regions[].excluded_writes`为强类型绝对坐标集合，恰好等于writes与part.business_writes，不重复、不整列/整页排除；区域之间不重叠，真实物化单元格覆盖由文件检查器全量核对，不能仅信DTO计数。超过32区域/100000单元格等当前预算直接预检拒绝。首版不生成`recalculated_verified`，重算需单独受控计算检查与原有权限约束。

已新增独立内部合同 `domain/skill_runtime/workbook_copy.py`，避免改动原integration.v1结构；暂未因此开放B运行入口。当前helper升级只检查明确的缓存清空，其余缓存及XML节点必须严格保留，保留缓存可报告结果失效，不等同计算已验证。

以下为r2已实施强类型内部合同（`workbook_copy.py`），`extra=forbid`，hash均为64位小写十六进制，count均严格非负整数；不把自由JSON判断当作证明。

| 合同/字段 | 类型、约束与含义 |
| --- | --- |
| CopyDeliveryBinding.schema_version | literal `office-copy-delivery-binding.v1` |
| actor_id / workspace_id / source_ref / source_version | 非空既有标识；与当前任务及基准来源一致 |
| original_sha256 / plan_sha256 / scope_grant_hash | hash；原件读取前后及每次交付重新检查 |
| permission | literal `entire_original_file`；只能由服务端已有所有权/下载检查确认 |
| checked_at / expires_at | UTC datetime；过期重查，不作为永久许可 |
| CopyCheck.schema_version / profile | `office-copy-check.v1` / `basic_xlsx.v1` |
| original_sha256 / candidate_sha256 / plan_sha256 / change_set_sha256 | hash；完整字节、冻结计划及已独立核验的变更清单绑定 |
| format | literal `xlsx`；CSV不能是完整工作簿副本 |
| writes[] / cache_changes[] | 各0..100000项；writes含sheet、绝对row/column、before/after类型化WorkbookCell值、source_ref；cache_changes单独记录part/原因/前后cache XML/action。每坐标唯一，精确对应受控核验的变更；运行入口cache_changes为空 |
| regions[] | 1..32项；sheet、first/last row/column、excluded_writes[]、materialized_cell_count；unchanged_values/types/formulas/styles_sha256分别记录检查相等后的摘要。超范围拒绝，不截断 |
| region coverage | 所有已物化单元格及样式空单元格恰好覆盖一次；排除集合只能是精确approved_writes，不能把整列/整页排除；隐藏页同样计入可信检查但不进入模型 |
| package_parts[] | OOXML安全相对part名、before/after SHA256、business_writes[]、cache_clears[]、unchanged_structure_sha256；两种变更独立登记，可以发生于同一part；部件集合必须一致，不能省略未知部件 |
| counts | formula_count及各region的materialized_cell_count；业务变更数量由writes和已核验选区changes严格对应，部件/单元格集合由实际文件检查器核对，不接受候选自报总数代替覆盖证明 |
| formula_count / cache_result_state / recalculated | 公式总数；状态仅not_applicable/invalidated/preserved_unaffected；recalculated固定false。公式表达式与缓存XML由实际部件差分核对，区域保留独立公式摘要；本版不产生已重算声明 |
| formula result rule | 缓存失效可交付仅作为“公式表达式保留、计算结果未验证”的副本；本版计划没有重算操作，不承接需要新计算结果的任务。旧缓存不能当新结果，绝不自产recalculated_verified |
| status | `checked`/`no_changes`；失败由执行拒绝返回，不生成成功CopyCheck。no_changes要求零写入、零缓存修改及原件/候选hash相等 |

拟修改模块：`domain/skill_runtime/workbook.py`增加上述内部DTO；`office_skill_chat.py`冻结绝对写入位置并绑定完整原件当前权限；`office_workbook_execution.py`/既有OfficeExecutor增加受控apply与实际检查；`office_workbook_verification.py`验证scope、清单、coverage；`office_skill_runtime.py`追加明确的计划节点及candidate分支；`managed_skill_run_service.py`重用授权下载的精确字节检查。现有权限入口为 `ChatAttachmentService.read_original/download` → store的 `read_owned_uploaded_original/read_owned_original`，`OfficeSkillChat.require_inputs` 与 `ManagedSkillRunService.download` 前后重查；不新增独立ACL数据库。

两次执行通过既有五层编排的typed计划节点/有界反馈：第一次候选只核验选区变更；满足条件后返回携带同一ScopeGrant/hash和change_set_ref的有界需求，由Execution调度第二次apply/check；再次经过Evidence→Analysis才交付。Analysis不直接调用apply/check，不向具体OfficeExecutor传隐藏回调。若当前宏节点不能承载二次有界需求，先扩其已审阅typed plan，再接线，不能自行构造平行链路。

独立实验 `office_workbook_copy_check.py` 只接受原件/候选字节、期望原件hash及明确变更，输出 `candidate_copy_structure_checked`（**不是业务或授权验证通过**）。8项合成字节测试已通过：原件版本、实际错值/类型、隐藏页改动、公式表达式改动、样式改动以及旧缓存拒绝。未实现apply、重算、授权或runtime接线；helper不可替代上述DTO/coverage和真实Agent验收。

### 5.1 r2 实施记录（2026-10-24，替代本节旧的“尚未接线”状态）

实施严格关联顶部负责人对 copy.v1 的 r2 explicit owner review，不新增授权。内部强类型 `CopyRequirementV1` 绑定 invocation、冻结计划、原件版本、选区候选 hash 和逐格写入；`OfficeWorkbookCandidatePayloadV1` 追加配套的 `copy_check`、`copy_delivery_binding`、`selected_artifact`，三者必须同时存在。Analysis 先按 integration.v1 核验真实选区候选，再返回有界需求；Execution 使用同一 ScopeGrant、第二版计划及原任务剩余时间，调用既有固定 Office 隔离 worker；Evidence/Analysis 核对完整副本证明与最终 hash 后交付。没有 Analysis 直接工具调用。第二次执行的独立编排状态在 finally 释放，取消、超时、版本漂移和证明篡改均无成功交付。

首版 B 仅支持 `enrich` 的 `fill_empty` / `overwrite` 和已经存在的目标列/物化单元格，默认 append 不能用于 B；同一目标坐标不接受多次写入。写入业务标量取自已核验变更，显示格式及样式取自基准目标单元格，不能用来源格式冒称保留。XML 未物化空白、公式改写、复杂部件及无法完整覆盖的工作簿均预检拒绝，不截断证明。源、产物文件数量/格式/media/hash、检查报告 hash、修改格数和缓存状态分别绑定。

本运行入口保留缓存，不实际清除或重算：`cache_changes=[]`；存在公式和写入时为 `invalidated`，零写入为 `no_changes` 且原件与副本同字节。独立 checker 的显式清缓存能力不等于此运行入口启用了清缓存。交付两个独立文件：`result-copy-unrecalculated.xlsx` 为完整副本；`result-selection.xlsx` 为已核验选区结果及异常明细，绝不向完整副本额外添加异常页。摘要中的输出行数指选区结果，完整副本保留原工作簿范围。完整副本当前拒绝 PDF/PNG 派生预览，防止原生转换器求值未授权公式；员工入口显示写入/保留检查通过、公式未重算及计算结果未验证。下载仍走已有当前身份、输入版本和精确产物 hash 复核。

功能开关 `FF_V2_OFFICE_WORKBOOK_COPY_V1`：类型默认 false，根 `.env` / local YAML 为 true，example 环境及 YAML 为 false；依赖表格、技能执行及既有权限开关。旧候选没有固定资源 `office-copy-core.py` 时在模型/任务执行前拒绝，不自动切换 pin。关闭开关明确拒绝B请求，已有选区结果能力保持，不把B静默改成A。本轮代理未重启共享服务，当前磁盘配置不表示共享进程已完整加载（最新只读进程观察见progress）；需要人工固定新候选、完成实际 Agent 验收及发布门禁后才可切换。

隔离固定 worker 候选为 `sha256:3868f96edb2645ebc98d62c54e069654f3006114d1fa58f090bf6efa74d57241`。`docs/reports/skills-v1-synthetic/copy-r2-five-layer/` 保存正常、零变更、版本漂移、权限失效四种五层流程结果；`copy-r2-five-layer-format/normal.json` 另保存来源格式 `0.00` / 基准格式 `000` 的真实容器复核。模型调用均为 0，第一轮生成使用明确标记的确定性测试 fixture，第二轮使用真实隔离固定 worker；这些证据本身不代表官方 Agent 验收。旧 `copy-r2-isolated/` 不覆盖。

**2026-10-24 后续真实 Agent 验收**：同一固定候选经官方执行器及现有批准模型，在独立合成库完成管理员试跑 `5747c6e4-b992-49cc-9b12-c3257e8c0453`：7 轮模型调用累计 99.422 秒，真实选区候选经 Evidence/Analysis、受控副本第二轮到 `delivery_ready`。基准选区 2 行 + 来源 1 行，选区输出 2 行；匹配 1、修改 1 单元格、未匹配 1。仅修改 `Data!B2` 的 0→12；基准目标 `000`、粗体、列宽及选区外 `C2 =B2*2` 保留，缓存结果失效但未实际清空/重算。输入给 Agent 的材料不包含未选列或公式，另有定向合同测试。证据：`phase3-copy-agent-20261024/verification.json`。

同一次流程的员工任务 `468cca09-b649-49a3-91d1-306f5b0f86d7` 第一轮模型成功，第二轮供应方请求 60.000 秒超时；宏返回 `OFFICE_MODEL_PROVIDER_TIMEOUT`，任务 `timed_out`，无可下载产物。两任务执行器清理均已确认；没有重试模型、扩充预算或权限。故管理员 B 真实生成/核验通过，**员工 B 与完整 B 浏览器业务闭环尚未通过**。

随后 `--trial-downloads-only` 从持久化成功试跑恢复，零模型补验 B 专用 HTTP：完整副本和独立选区结果均 200，分别绑定 SHA256 `fa19344c15fadcebcfe1a2f20293bcc7cf6b5a281f410c7f7e3651f78108ccb9`、`490787ffa120edbef5b8cc0026d012b8ae8643a1cb373e8d7448c9832ab60cee`。实际副本 XML/业务写入/样式/布局/公式缓存差分及选区异常内容再次核对通过；完整副本 PDF/PNG 均 409 明确拒绝；原件版本漂移、跨会话和跨 actor 的原格式/PDF/PNG 均 404；恢复原件后重新下载 200 且字节/hash 一致。证据及实际文件：`phase3-copy-trial-downloads-20261024/`。这是管理员试跑下载验收，不冒充员工授权撤销或员工浏览器闭环；共享服务与生产发布仍未切换。

## 6. structured_meeting.v1 最小增量（2026-10-23 owner review r2 已批准，以下修订优先）

2026-10-24执行内修复：已证实相同完整材料1024输出上限可在29.062秒返回明确截断，原生成长输出多次60秒等待响应头。生成节点改用Execution私有紧凑引用（source_index、line、该原行唯一字面片段text），由服务端对冻结输入确定性补齐source_id/hash/完整quote/locator及Unicode偏移；scope只接受明确的all_sources完整检查声明并绑定本次全部实际输入。初版索引偏移引用真实生成34.953秒返回后因模型算错偏移、nullable范围不全而拒绝，原失败保留，未修正模型事实后冒充原响应通过。当前不存在/重复片段、越界、伪造元数据或不完整scope均拒绝，绝不默认取第一处。外部仍只输出原`MeetingCandidateV1`；字段值、nullable reason、task模式、分类及独立语义核验不变。私有schema复用原schema，仅替换不可变来源元数据的引用形状。不引入摘要/计算/新权限，不改变Evidence/Analysis合同，也不由此声称真实生成验收通过。关闭既有structured_meeting开关恢复原回退。本修复属于已批准R2 Execution实现，原owner review继续适用。

负责人本轮明确回复“同意在以下明确修订范围内实施第5节 copy.v1 和第6节 structured_meeting.v1”，构成本修订的 explicit owner review。批准实现不表示验收通过；不包括共享服务重启、共享数据库变更、生产技能发布、真实业务验收恢复、自由报告摘要、新计算或历史分析外发。下列约束替代第4节与本节早期草案中不精确的描述，命名统一使用 `kind`、`decision_state`。

- task 必须明确 `mode=exact_extract|grounded_rephrase`；前者匹配已绑定字符片段，失败不得自动转后者。后者仅对单条事项有依据改述，不新增主体、动作、条件、数量或决定状态。kind 与 decision_state 各自携带字段级支持片段，枚举按语义核验，不要求与中文原文字面相同。
- owner/deadline 使用 `{value: field|null, reason: not_stated|ambiguous|explicitly_undetermined|null, checked_scope: [...]}`；有值时reason为空，无值时reason必填。字段值未知与核验 verdict=unknown 不同。not_stated 必须绑定本次全部获准材料实际检查范围；局部supports缺失不是证据。明确未定可核验为有依据但值仍为空；覆盖不足、未解冲突、调用失败或预算不足归unknown，禁止把已知值降成未知。
- items允许0项，`no_items` 必须有完整获准范围检查及无事项的独立判定；失败/unknown不是没有事项。逐项状态分别为verified/pending/rejected。最终文件只含已核验事项及确定性“待核对/被拒绝事项数量”说明，不直接发布未核验候选事实。若需过滤重组，Execution重新生成最终候选并检查实际抽取全文与最终hash；Delivery不改文件。
- 生成、独立核验、修复与重试使用同一任务总16轮/240秒预算、当前actor/来源与派生内容/接收方/用途授权；没有许可的分支明确受阻，不复用结束许可。
- 定向标准答案必须有稳定case ID与期望字段，正例真实通过；错误负责人/日期、建议变决定、否定反转、数字变化拒绝。unknown、partial、no_items以及最终文件hash一致分别验证；全拒绝不算零误接受通过。

不是泛化“允许摘要”的批准请求。先只支持会议结构化行动项，保留旧fact/verified_extracts；制作报告的自由摘要、计算结果和多页汇报语义后续分别评审。

| 字段 | r2已实施强类型合同（meeting.py） |
| --- | --- |
| schema_version / outcome / checked_scope | structured_meeting.v1；items或no_items；实际全部获准来源及首末行，与服务端输入精确对应 |
| items[] | 0..200项且唯一item_id；items分支非空，no_items分支必须为空 |
| task | value + spans[] + mode=exact_extract/grounded_rephrase；每个span含source_id/text_sha256/完整line locator/完整quote/start/end，offset使用Unicode码点半开区间；仅单条事项有依据改述，不是自由摘要 |
| owner / deadline | 对象包含value=字段或null、reason=null/not_stated/ambiguous/explicitly_undetermined、checked_scope、reason_spans；null必须有reason，后两种原因必须有片段。不猜日期或负责人，原文“周五”保持周五 |
| kind / decision_state | 各自为value+spans[]；kind=discussion/proposal/decision/action；decision_state=proposed/decided/not_decided/unknown；独立核验分类语义，不要求枚举字面等于中文 |
| 字段spans | 每字段1..16个完整行来源片段；直接绑定获准source/hash/locator/quote，无第二份item级supports映射 |
| semantic_check | meeting-semantic-check.v1；candidate_sha256、source_bundle_sha256、verifier_pin、checked_scope、coverage_verdict、no_items_verdict；items按唯一item_id包含5字段verdict=entailed/contradicted/unknown |

Evidence继续精确来源/版本/权限/完整quote/offset检查。Analysis先校验所有显式提取字段与原文片段的完全一致（必要空白归一化沿用唯一规则，不改数字/否定/日期）。跨片段关系和摘要的独立核验调用由Execution受控节点使用**既有批准模型**通过现有模型网关/预算完成；其typed结果经Evidence后供Analysis判定，Analysis不直接调用模型工具。核验结果必须符合严格schema并与实际文件抽取内容及candidate hash绑定，不以生成模型自报成功通过；模型判断仍有误判风险，由明确标准答案阈值及人工业务验收约束。缺少调用预算时unknown/拒绝，不增加16轮或240秒预算、不启用新模型。

最小通过阈值：所有已输出item的5个field verdict均entailed（null字段仅在明确未知/不存在来源证据且符合null规则时entailed）；任一contradicted拒绝整项，任一unknown整项不作为验证结果交付，仅列待核对；不能把模型置信度替代字段判定。未完整覆盖原输入不声称“全部行动项”。标准答案集覆盖本节前述8个样例及相反例：7类业务边界安全例100%字段正确、编造负责人/日期/建议变决定/否定反转/数字变更的反例误接受数必须0；任一不满足保持候选禁用，负责人决定是否进入下一门禁。

上述具体范围已获负责人r2审阅，不重复申请。通过这些条件也只证明合成回归和候选可用，不等同真实会议业务验收。历史分析独立外发许可仍拒绝；不复用结束的一次性许可。

### 6.1 r2运行证据（2026-10-24）

标准答案定向用例包括正确拆句、跨片段关联、明确/未知/明确未定字段，以及编造负责人日期、建议变决定、否定反转、数量变化反例；这些测试的语义判定使用显式fixture，不能代替实际模型准确率。会议与副本合并边界回归91通过。

真实验收首轮因Docker未启动而未调用模型；恢复后v2首次模型请求60.016秒超时。随后真实员工表格任务成功提供模型恢复的新依据，仅做一次v3会议复验，仍在首次请求60.016秒超时。v3正确记录timed_out/skill_run_timeout、无产物、清理已确认；未到语义核验或官方Agent制作文件，不声称结构化会议通过。不增加16轮/240秒总预算或现有提供方60秒绑定，不继续无依据重试。证据分别保留于phase3-meeting-structured-20261024、-v2、-v3目录。
