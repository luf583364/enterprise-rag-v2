# 一期入口与当前源码审计（2026-10-23）

## 基线与证据范围

依据本轮任务书的 12 场景和 10 入口，重新读取当前源码，不把历史运行报告作为当前验证。审计初始 HEAD 为 `e1b61af64baaaba9335bf71750bb554c5d9393e9`；负责人基线提交后，修复位于 `codex/enterprise-office-skills-v1` 的 `c9bc4377` 之上。读取了 AGENTS、现执行计划和五层 ADR。本分工只修改 Composer、关联测试与本文，不修改运行配置、授权合同、数据库或共享服务。

以下“已有”表示当前源码存在和接线可追踪；本轮没有浏览器、真实模型或真实文件执行，因此不据此宣布任何入口已完成真实业务验收。部门是任务适用示例，不能作为新增授权规则。

## 当前共用入口和链路

- 实际聊天路由：`apps/web/src/router/index.ts` 的 `/dialogue` → `DialogueView.vue` → `DialogueComposer.vue` → `stores/dialogue.ts` → `api/business.ts` 的 `runBusinessTurn` → `/api/chat`。
- `/` 合并两个目录：`/api/chat/skills`（当前只有 `knowledge.answer-policy` 提问快捷入口）和 `api/managedSkills.ts` 的可用企业技能。快捷提示不构成执行授权；企业技能传精确 pin。
- 企业管理：`modules/console/routes.ts` 的 `/admin/managed-skills` → `views/ManagedSkillsPage.vue` → `api/managedSkills.ts` → 后端 `api/managed_skills.py`。已有登记、GitHub/ZIP导入、bind/check/trial/publish/disable/grants/runs API，不等于导入技能能执行。
- Office 接线：`api/chat.py` → `application/chat_service.py:605` → `OfficeSkillChat.stream/start` → `OfficeSkillPrimary` → `OfficeSkillRuntime`，包含 Execution/Evidence/Analysis/Delivery。不是另建 Agent 聊天主链。
- 附件阅读：`api/chat.py` 的 `attachment_full_text_requested` → `attachment_full_text_primary_runtime.py`，已有执行编译、分析、交付；`attachment_semantic_analysis_strategy.py` 有 map/reduce、结构化记录和证据关联。不能把阅读或信息提取的自然语言结果自动视为可编辑 Office 文件。
- 运行卡：`SkillRunPanel.vue` 2秒查询状态、取消、当前权限下载；失败显示 reason。现有产物卡没有继续修改入口，PNG文案明确为首页预览。

## 12 场景映射一期 10 入口

| 全量场景 | 一期入口 | 当前边界 |
|---|---|---|
| 企业知识检索与问答 | 企业问答 | 保留知识库授权与来源引用 |
| 资料阅读与信息提取 | 阅读资料、提取信息 | 复用附件全文链路；批量字段类型和失败表需单独验收 |
| 写作、修改与翻译 | 写作助手 | 自由改写和原件局部修改不能用逐字摘录门禁冒充 |
| 文件对比与审阅 | 对比审阅 | 已有文本差异适配，复杂版式和语义审阅未验证 |
| Word/PDF 正式文档 | 制作报告、文件工具 | DOCX内容生成与PDF纯转换分别验收 |
| 表格整理与计算 | 处理表格 | 需原工作簿、操作规则及单元格/公式核验 |
| 数据分析与汇报 | 制作报告、制作汇报 | 复用已验证分析；保留现报告快照和导出 |
| 会议与访谈 | 整理会议 | 文字可进入现适配；音频转写另查工具依赖 |
| 邮件、消息与日程 | 写作助手可起草；发送/日程新增不在一期 | 现有报告通知不可删除或禁用 |
| 工作计划与项目跟进 | 写作助手、制作报告 | 文档类计划可纳入；持续项目调度是后续依赖 |
| 调研、问卷与反馈 | 阅读资料、提取信息、制作报告 | 材料整理可复用；外部采集/分发不隐式授权 |
| 批量处理与业务流程 | 各文件入口复用批处理 | 本期需逐项成功/失败清单；OA/CRM/ERP写入和复杂流程仅盘点 |

## 10 入口能力矩阵

通用文件范围 **F**：当前前后端都只接收 PNG/JPG/JPEG/PDF/DOCX/XLSX/TXT/MD，单文件50MiB；没有 PPTX/CSV/XLS/XLSM/音频上传支持。ChatRequest最多32附件；OfficeInvocation最多16来源（当前非空文字占1），每源50万字符、总100万字符。附件提取最多20万字符；旧兼容上下文每附件2万、总4.8万字符；全文链路应另看 manifest/分析预算，不可用旧兼容窗口代替全文承诺。

通用 Office 依赖 **O**：`managed_skills_v1`、`office_skill_execution_v1`、企业发布和当前授权、精确技能/SDK/runtime/工具资源pin、批准模型及出网来源绑定、隔离Worker、任务预算和实际字节核验。源码证明这些条件被检查，不证明本轮运行环境就绪。Office预算240秒；主链编译为单个 `office-generate` 节点，DSH内部可多次工具调用，企业跨任务多产物接续尚未接线。

| 入口/任务/部门示例 | 当前入口/源码与实现状态 | 输入输出、依赖及缺口 | 处理与验收 |
|---|---|---|---|
| 企业问答：制度问答/全员 | `/dialogue`、`api/skill_catalog.py:read_chat_skill_shortcuts` 投影唯一知识问答快捷项；`api/chat.py`、`chat_service.py` 主链接线已有 | 授权KB→含来源回答；依赖knowledge.kb.read、固定E0路径、scope grant和资源授权enforce；未做本轮端到端 | 两身份同问应有不同来源范围；缺证据拒答；引用可定位 |
| 阅读资料：长文摘要/各部门 | 上传附件→`attachment_full_text_primary_runtime.py`，已有结构化分析与交付；非独立OfficeKind | F→回答/已验证分析；依赖附件原件/解析/模型授权；摘要完整性未实测 | 多文件长文、截断显式说明、引用对照、撤权回归 |
| 写作助手：润色翻译/行政营销 | 当前OfficeKind仅3种，无通用写作/修订合同 | F或给定事实→可编辑文件未接完整；O；当前操作文字已补齐并测试通过，原件仍未传Worker | 先补显式指令及目标范围，原文件副本编辑；保留段落、事实、样式，真实文件重开核对 |
| 对比审阅：新旧制度/人事法务 | `policy_comparison`；`office_skill_runtime.py` 对完整预期文本差异验证 | 至少2来源→DOCX；F/O；只验证文本差异，未证明格式差异与语义变化区分 | 新增/删除/修改合成对照，双方位置/版本验证；格式-only变化单列限制 |
| 提取信息：合同字段、反馈记录/采购人事 | 附件语义分析已有 `record_set`，无独立可发布字段抽取OfficeKind | F→结构化分析可能复用；批量字段schema、空值、源行定位、XLSX交付未接完整 | 预期字段/类型/行数断言，缺失与不确定显式，两个用户批次不得串源 |
| 处理表格：A填B、清洗去重/财务销售 | XLSX输出枚举存在，`office_dsh_executor.py` 只物化JSON文本；无原表格操作合同 | F/O；不能保留原公式/样式，缺匹配列/冲突策略/单元格验证 | 合成A/B匹配、重复键、空值、日期/编码/公式保持；原件不变、输出逐格核验 |
| 制作报告：数据报告/管理层 | 原 `api/reports.py` 快照/预览/多格式导出已有，独立Office `verified_report` 当前被拒绝 | 历史分析入口仍拒绝 `skill_analysis_egress_unavailable`；新增source_report复用本次文字/附件，仅严格摘录，真实验证进行中；O | 保留原报告模块；先完成批准分析来源出网绑定，再DOCX/PDF数字单位引用与修订验收 |
| 制作汇报：PPT/销售管理 | 仅verified_report选择PPTX，真实旧PPT输入不受支持 | O；PPTX生成与编辑是不同能力；缺逐页预览/图表证据/可编辑元素核验 | PPTX输入白名单及解析须同合同改；真实模板生成修改，所有页面渲染检查 |
| 整理会议：纪要行动项/全员 | `meeting_minutes` 有选择/执行/事实验证接线 | 文本/F→DOCX；事实块必须逐字来源，不能保证概括质量或行动项完整；音频缺入口 | 负责人/日期不得补造；明确/不明确行动项各一例；修改新版本链路待补 |
| 文件工具：导出预览/全员 | `office_skill_delivery.py` 对已验证产物转换/渲染、下载前后复核 | Office产物→PDF或首张PNG；非通用上传文件转换工具，非PDF编辑；O和当前下载授权 | 多页全部预览仍缺；PDF内容重提取、PNG解析和撤权拒绝；转换/Agent分别验收 |

## 当前实证问题与修复

### P2：单段路径和 Esc 后文本被技能菜单锁住（已修复）

- 原 `DialogueComposer.vue` 的 `slashQuery` 正则会识别 `/workspace`；`canSubmit` 无条件要求查询不存在。Esc只改菜单dismissed，因此关闭菜单后也无法发送原文本。
- 最小修复：非空查询在目录加载结束且没有匹配项时允许普通发送；显式Esc允许原文本发送；有匹配时Enter继续选择，不提交。保留原正则，URL、多段路径、普通含slash文本照旧发送。没有硬编码任何路径名。
- 加入真实SFC setup回归：未知单段路径、匹配查询Esc后发送、IME确认不触发、ArrowDown+Enter选择不提交、URL/多段路径/普通文本。测试先运行失败，修改后通过。已撤销的菜单意图不会成为后台技能授权。

### 测试回归：附件授权后的sendMessage签名断言过时（已修复）

- 初始6文件运行：150通过/1失败，`DialogueView.lifecycle.test.ts` 仍断言三参数；实际运行代码已有五参数（含refresh=false和skillSelection）。
- 只更新测试参数，并新增 `networkGrantsApi.create` 调用先于 `sendMessage` 的断言；不改变运行授权顺序。

### 审计发现的后续实现/验证（下方标明本轮修复）

- **P1 报告入口不可执行**：UI强制历史分析而后端拒绝该源；不能通过关闭来源校验“修好”。
- **P1 编辑指令丢失已修复/测试通过**：原 `OfficeSkillChat.materialize` 在有附件时遗漏request.message。现复用既有owned_text及消息/actor/session/hash校验，Worker通过task_instruction_source_id读取当前要求；没有新增平行事实或授权来源。现有严格摘录门禁保持，原件编辑仍未实现；真实Agent按指令取舍的内容质量仍待验收。
- **P1 原始Office文件未物化**：read_owned_original只用于hash，Worker接收文本JSON。自由编辑/A填B/PPT模板必须先补完整文件授权与物化及独立核验。
- **P2 数量错误分类已修复/测试通过**：普通Chat最多32附件，Office仍最多16来源（非空当前文字占1），单源50万/总100万字符；现在创建任务前返回skill_input_limit_exceeded并有中文提示，不改变普通问答容量、不截断数据。
- 任务级选择已有提交清空、拒绝恢复、换会话/身份清空；但Office调用没有业务澄清/修订任务接续合同。不能把普通聊天续问当Office成果继续编辑。
- IME仅实测合成KeyboardEvent.isComposing路径；未做不同浏览器/输入法真实组合事件验收。

## 本轮验证与限制

在 `apps/web` 运行：

```text
npm test -- --run src/components/dialogue/DialogueComposer.test.ts src/components/dialogue/DialogueComposer.interaction.test.ts src/views/DialogueView.lifecycle.test.ts src/stores/dialogue.business.test.ts src/api/managedSkills.test.ts src/api/chatSkillShortcuts.test.ts
```

修复后 6 文件、157 测试通过。包含真实组件setup/响应式计算和store/API协议测试，模型、网络为隔离替身，不能代替真实业务验收。

`npx eslint src/components/dialogue/DialogueComposer.vue src/components/dialogue/DialogueComposer.test.ts src/views/DialogueView.lifecycle.test.ts`、`npx vue-tsc --noEmit -p tsconfig.json` 和本补丁 `git diff --check` 均通过。首次使用不存在的tsconfig.app.json路径失败，已纠正为仓库实际配置重新执行。

未重启共享服务、未调用模型、未写数据库、未提交推送；本轮没有新增功能开关或跨层合同。完整聊天页面、真实Agent三先行场景、其余七入口仍须主任务独立验收。退回本补丁只撤销Composer的提交门控和新增测试，不涉及数据迁移。

### 追加：真实浏览器中的 Composer 验证

运行 `node scripts/verify_office_composer_v1.mjs`，复用现有 `verify_composer_action_visual.mjs` 的真实SFC+Vite虚拟入口方式；旧脚本只有文档调用者，未改动旧测试。独立Vite缓存与系统分配端口 `59896`，不接触共享5173服务。首轮受沙箱网络限制，提升本地浏览器运行权限后成功；同时修正Vite把port=0当默认5173的行为，改为系统分配空闲端口再严格监听。

- 时间：2026-10-23 10:37:53 +08:00；Windows，Node v24.13.0，Chromium 149.0.7827.55。
- HEAD：`c9bc4377146f417715803001cfd493688850e9cf`；限定源码dirty diff SHA256：`63b96b611c3bc2d00be18c2c68465a4a994e3873f0e290ea7e9d269b7ae09158`。result.json另含逐文件hash（包括未跟踪脚本），并断言执行前后相同。
- 通过：未知单段路径Enter作为普通文字；URL/多段路径/普通含slash文本；匹配技能查询Esc后发送原文；IME合成组合事件Enter不选择/不提交；箭头+Enter选择一次且不提交；所选pin只出现在当次payload；加载期间阻止误提交、Esc可恢复普通输入。
- API请求0，模型请求0，页面错误0，外部请求0；所有业务API/外网均被浏览器路由阻断。
- 证据：`artifacts/office-composer-20261023/result.json`，截图 `selected-skill.png`、`plain-path-after-escape.png`。
- 范围：渲染的是实际 `DialogueComposer.vue`，父组件状态为合成fixture，发送后清空选择也是合成父状态。该浏览器检查证明组件交互及payload；真正 `DialogueView` 的清理/恢复仍以本轮生命周期测试为证据，不能宣称完整后端/Agent任务通过。系统级中文IME设备事件未实测。

理解收尾：已定位“界面列出技能”与“已有可执行合同/授权链路/实际验证”之间的区别；未确认负责人已能独立判断。仍需人工结合源文件检查办公结果正确性，本轮代码审计和测试数不能替代该检查。

## 追加：资料报告前端适配

按主协调者确定的既有Office合同扩展，前端 `OfficeSkillKind` 增加 `source_report`，显示“资料报告”；原 `verified_report` 显示“历史分析报告”，历史分析选择与授权条件不变。管理员登记和试跑明确提示：本次已授权附件、无附件时输入文字，仅生成带来源的摘录，不新增分析结论、不支持任意改写。

共用 `kindOptions` 自动纳入既有登记/适配选择，没有新建按钮系统。Composer和DialogueView原来的 `verified_report` 判定已将历史来源限制在旧适配器；资料报告沿现有非历史分支，仅展示DOCX，不必修改聊天运行代码。API接收白名单由另一独占分工更新，后端由主协调者更新，本文不据此声称其真实执行已通过。

新增真实SSR断言分别验证 source_report 可提交当前文字且不显示历史分析选择器、verified_report 未选历史分析仍禁止提交。3个相关测试文件136项通过，`vue-tsc --noEmit -p tsconfig.json`通过。没有对资料报告进行真实Agent调用或人工发布。

## 追加：已确认表格业务范围的只读接线审计

主协调者传入本轮已确认范围：XLSX/CSV多文件纵向合并、精确单键或组合键左连接补列、两表对账；异常保留，源重复键冲突不妨碍其他正常记录处理，基准重复键允许但不能增加基准行数；0/false不是空值，默认不覆盖、不去重。以下只提供复用点与缺口，本次没有修改上传白名单、配置或跨层合同。

### CSV当前为何不可用以及影响面

| 检查点 | 当前位置与事实 | 最小变更所需联动 |
|---|---|---|
| 浏览器选择/校验 | `apps/web/src/utils/uploadFileValidation.ts` 的suffix列表无csv；50MiB；`DialogueComposer.vue`使用共享accept；`DialogueView.vue:handleFilesSelected`调用校验 | 该工具同时被 `KnowledgeView.vue` 调用。直接加csv会同步开放知识库前端；需明确聊天扩展范围或同步验证知识库后端，不可漏掉调用方 |
| 聊天上传与保存 | `application/chat_attachment_service.py:_validate_upload` 的 `_MIME_BY_SUFFIX` 无csv；`save_original`和处理都经过它 | 定义csv MIME/编码/大小与内容验证；不得仅把后缀当作可解析证明；已存原件、异步处理与授权链都需覆盖 |
| Blob文件名允许集合 | `infrastructure/storage/chat_attachment_providers.py:_NAMES` 只允许original.xlsx等，没有original.csv | 原件写入、读取、删除与路径防护全部联动；保留actor/session授权层 |
| 解析器注册 | `domain/ingestion/parsers/router.py` 默认列表和实际 `infrastructure/ocr/factory.py:build_parser_router` 均无CSV parser；`TextParser`仅声明TXT/MD MIME/后缀 | 单改默认列表不足，Container实际调用factory。CSV应使用标准库csv结构读取而不是按逗号split，固定编码/分隔符或返回需澄清；处理引号、内嵌换行、BOM、坏行 |
| 知识库独立门禁 | `api/upload_security.py` suffix/MIME无csv，`api/documents.py`调用该门禁 | 如果共享前端/解析器同时扩展，需明确保留还是增加知识库支持；不能让前端宣称可上传而后端拒绝 |
| 配置与发布 | 当前没有CSV专项配置；XLSX增强诊断开关为 `enhanced_xlsx_normalization`，聊天附件/异步job/full-text开关另有既有合同 | 新表格执行能力按AGENTS补default-off真实开关及.env/例子/YAML镜像；不能将现有XLSX诊断开关当CSV授权。原有开关是否足够由主协调合同确定 |

必须覆盖的已有测试落点：前端 `utils/uploadFileValidation.test.ts`、`DialogueComposer.test.ts`、`DialogueView.lifecycle.test.ts`、`KnowledgeView.test.ts`；后端 `test_chat_attachments_v1.py`、`test_chat_attachment_originals_api.py`、`test_chat_attachment_office_originals.py`、`test_chat_attachment_jobs_v1.py`、`test_attachment_original_jobs.py`、`test_text_first_ingestion.py`、`test_xlsx_normalization.py`、`test_enhanced_xlsx_normalization_config.py`。增加CSV解析的引号/换行/空值/编码与资源限制用例；知识库是否扩展要有对应回归，而非只测聊天。

### XLSX结构复用与不能复用的部分

`domain/ingestion/parsers/xlsx_parser.py:XlsxParser` 已输出sheet context、raw_matrix、merged_ranges；`XlsxWorkbookInspector`已有ZIP成员数/解压大小/压缩比、sheet/行/列/单元格数量资源门禁，可复用在授权原件读取前。

但该Parser面向检索：`load_workbook(data_only=True, keep_links=False, keep_vba=False)`，`_cell_to_text`把非None全部str化，`ParsedTable.raw_matrix`类型本身就是字符串矩阵。0/false此处未被当空丢弃，但类型信息和公式表达式已失去。`project_attachment_manifest`又逐格strip、用` | `拼接行并裁剪边界；这个文本摘要无法唯一还原空白列、含分隔符单元格、原类型/格式/公式。不能从manifest倒推精确键或重建原工作簿。

最小复用是：原件服务端授权/版本hash → 同一次受控任务的原始字节 → 原工作簿安全检查与精确单元格读取 → 明确表格操作合同 → 实际输出独立核验。复用目录、pin、任务取消与下载，不把新的表格业务变换塞进共享入库Parser；原件必须保留、输出新文件。

### 用户澄清真实路径

`DialogueView.vue` → `ChatContainer.vue` → `MessageBubble.vue`已有“补充查询条件”和候选主体按钮；普通输入框保持可编辑。`stores/dialogue.ts`保存每会话pendingClarification，`utils/clarificationResume.ts`校验有效期并构建pending_route_state_id/resume_token，下一次 `runBusinessTurn`携带恢复引用，服务端 `application/route_clarification_service.py`负责恢复。

可以复用该“服务端挂起任务→输入补充→恢复”的机制；目前候选按钮语义是主体选择，没有工作表、表头行、精确键列、目标补列、源/基准角色的合同或参数UI。Office当前显式skill路径直接启动并消费当前选择，不能仅显示一个聊天问题就假定下轮仍有同一个Office pin和来源快照。若扩展澄清，需要冻结当前文件版本和技能pin、仅更新缺失槽位，并让五层原主链消费同一恢复引用。

### 三操作的最小验收差异

- 纵向合并：所有输入数据行保持，列对应明确；默认不去重；每行能回溯文件/sheet/原行号，异常单列且不会静默丢行。
- 精确左连接补列：明确基准、来源、单/组合键和补入列；基准顺序和行数保持；源重复键进入冲突清单，不能让many-to-many连接乘出新行；其他无冲突键继续。基准重复键可以分别补值；已有值（包括0和false）默认保留。
- 两表对账：双方匹配、不匹配、重复冲突、值差异分别可核对；键/列含空白、字符串前导零、日期与数字类型不得被隐式规则改成同一个值。缺少类型/标准化约定时澄清或显式记录范围，不自行引入模糊匹配。

当前只读代码检索未发现上述三操作的完整Office适配与独立核验器。CSV上传扩展、表格任务执行和核验仍由主任务实施；本追加没有运行表格真实验收，也没有改变原上传范围。

## 追加：批准表格计划后的 CSV 与前端接线（2026-10-23）

上节是实施前状态，本节记录已批准第10节ADR后的增量。ChatAttachmentService 和 ParserRouter/build_parser_router 的 `allow_csv` 均默认 false；主协调者从 `office_table_processing_v1` 传入。聊天 capability 增加默认 false 的 `allow_csv`，前端按当前会话/身份重新读取，加载或失败时保持拒绝；选择文件与实际上传都检查。共享上传校验采用聊天显式 `allowCsv` 参数，KnowledgeView 没有传入，知识库后端白名单也未扩大。原件仍走既有 actor/session 授权与 blob 路径边界。

CsvParser 用标准库 csv.reader 保留字符串、前导零、0/false文本、BOM与引号内换行；严格 UTF-8（可含BOM）、逗号，不做类型推断。字节上限50MiB、10万行、1024列、100万单元格、1600万字符，另受标准库字段长度限制；NUL、无效编码与不闭合引号拒绝。它只提供既有 ParsedTable 检索投影；表格业务不从此文本投影还原数值，继续使用服务端授权原件的专用精确读取器。原件存储允许 original.csv，不改变身份校验。

前端 `WorkbookPlanEditor.vue` 被管理员 ManagedSkillsPage 试跑和员工 DialogueComposer 共用：明确选中的附件ref、XLSX工作表/CSV固定格式、表头行、首末数据行和列；纵向合并支持2–16文件；按键补列支持一个基准和多个来源，每个来源必须分别设置精确单/组合键及列映射；两表对账要求两份文件并明确对账列。未填写范围或映射时输出 null，父组件禁用试跑/发送。字段按原表头填写，不输入内部hash或JSON，不猜列名。默认新增列、不覆盖、不去重；覆写仅由用户显式选择，并提示输出副本变化。界面范围限制为10000行/128列，兼容当前WorkbookPlan合同。

`table_processing` 进入既有目录kind和员工API白名单，标签“处理表格”，输出固定XLSX。管理员请求 `workbookPlan`，聊天请求 `skill_selection.workbook_plan`，都沿原有授权/任务路径；没有增加编排链。历史分析报告要求不变。SkillRunPanel复用共享 `OfficeWorkbookSummaryV1`，展示输入/输出行、匹配/变更项及未解决问题条数；succeeded 且 unresolved_count>0 显示“部分完成”，问题数量明确不是行数。七种表格错误映射到安全中文提示，不回显内部路径。

本轮验证：

- CSV后端4文件42项通过；后补factory默认关闭及capability开启投影的针对测试7项通过（与前述重叠）。pytest使用独立临时目录，未访问业务库、模型或共享服务。
- 前端7文件165项通过；其后仅新增试跑/聊天计划payload与七错误提示测试，managedSkills.test.ts 24项通过（不能与165直接相加）。Vue类型检查与所改文件ESLint通过。
- 真实浏览器运行 `node scripts/verify_office_composer_v1.mjs`：Windows/Node v24.13.0/Chromium149.0.7827.55，隔离端口58182，2026-10-23T04:31:35Z。HEAD `c9bc4377146f417715803001cfd493688850e9cf`，受检工作树diff SHA256 `880174f73bbf76ee976069085329bb29fcae8f9d5bd69483a2efa617b047c4f2`；完整逐文件hash在 `artifacts/office-composer-20261023/result.json`。真实Composer+WorkbookPlanEditor输入、下拉选择、补列映射、清空范围重新禁发、XLSX/append/ref精确payload均通过；同时保留路径/Esc/IME/一次选择回归。截图 `artifacts/office-composer-20261023/workbook-enrich.png` 已目视检查。初次沙箱拒绝localhost，提升同一隔离脚本运行权限后通过。
- 浏览器fixture只有合成父状态、0 API调用、0模型调用、0页面异常，全部API及外部请求被阻断。这证明前端真实SFC交互，不代表真实后端、Agent或人工业务验收；管理员页面使用同组件，但未通过真实管理员账号试跑。未重启共享服务、未发布技能、未提交推送。

仍需主任务验收：真实合成XLSX/CSV从上传授权到Agent执行、Evidence/Analysis复核、部分完成结果文件与授权下载的全链；多来源冲突/基准重复键/0与false/公式副本的实际输出。负责人理解验收尚未确认；可用“为何CSV解析文本不能代替授权原件的精确表格数据”核对这一关键判断。
