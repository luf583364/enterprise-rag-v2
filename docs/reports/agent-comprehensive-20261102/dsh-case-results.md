# DSH 对照：本项目真实控制用例结果

**33当前判定：R1内容失败，R2/R3未执行，整体未通过。** 一次从头R1交付四栏目与补充建议，但概览声称五个主题、实际四项，核验漏检。3主+6核验、51,136 tokens、33.474秒，未生成文件，记录修订没有触发；87项机制回归不等于真实质量通过。原件两项许可提前REVOKED，管理角色删除、配置和草稿回退，active `6b5f2255a75b473eb4c12879793a80de` / activation35，10份旧下载hash与历史正常。见[33运行](integrated33-runtime-handoff.md)和[候选到历史的错误链](evidence/dsh-comparison-integrated33-1-independent-review.json)。下方为旧轮次保留，不拼接为成功。

---

**当前终态（11月3日12:29原件窗口结束）：整体仍未通过，配置与草稿已正常回退。** 以下新增行只证明各自真实请求，不能拼成同版本完整三轮。29首答已有补充类别标注，但线上效果仍漏掉“往往”限定。

| 最新接续 | 实际结果 | 范围与限制 |
|---|---|---|
| 29 R1 / R2 | R1四栏目及“补充建议 · 读者”在View、plain history和页面可见；R2混淆来源列与补充列，3主调用耗尽、无文件 | R3未执行；[29交接](integrated29-runtime-handoff.md) |
| 30 | 超过最晚启动边界，0业务请求、0探针、0发布、0权限动作 | [未执行记录](integrated30-runtime-handoff.md) |
| 31受影响R2 | 复用29R1；20.512秒、3主/0核验、31,469 tokens；JSON修正后仍缺来源列字段，无文件 | R3未执行；[31失败](integrated31-runtime-handoff.md) |
| 32受影响R2 | 复用29R1；19.645秒、2主加5核验、35,571 tokens；四列4/5行部分Excel，正文和文件披露移除 | 缺关键复述训练及完整建议，未发R3；[文件与单元格](evidence/dsh-comparison-integrated32-2-downloads.json)、[交接](integrated32-runtime-handoff.md) |

32在12:26:04结束，取消守卫未触发，无迟到接受。32实载修订回路仅支持document，表格核验移除后仍余1次主预算却未返回修订；33已补齐记录修订、已接受行/旧格保护及三处checkpoint中断恢复，最终87项定向检查通过，三个文件已在独立5128实载核对，**尚未真实模型验收**。第二核验失败或取消不导出；该机制不自动补回模型未提出的建议。具体业务失败是必要表达训练与建议覆盖不足，不以4/5比例单独判定。

最终active `0831b378ab604b9f95932ded95cf0bb8` / activation33，配置与草稿恢复、管理角色撤销，原件两项精确许可12:29到期。首次回退合成Flash非法JSON失败保留，获准一次同参重测后正常门禁通过；9份旧/新下载hash及历史正常。见[回退](evidence/dsh-comparison-integrated32-rollback-proof.json)、[许可到期](evidence/dsh-comparison-integrated32-final-expiry-proof.json)。下文旧用例保持原版本和结论，不累计重叠测试。

---
只汇总已保存的真实 API、模型、Excel 和浏览器证据；本次整理没有再次调用模型。模型次数以实际 wire 为准，括号区分历史预检与 Agent；工具次数包含已返回参数错误的调用。统计见 [调用计数](evidence/dsh-controls-call-accounting.json)。耗时为客户端请求至完成的墙钟秒，不等同模型计算耗时。

| 案例与实际输入 | 运行 ID | 模型 / 工具 | 秒 | 具体结果、单元格与下载证据 | 未通过或未验证项 |
|---|---|---:|---:|---|---|
| 不同 DOCX 逐字摘录：任务、负责人、截止日期三列；缺失填待确认；不分析、不补建议、不改原文日期 | `0d84135e8fb71d079a27d5187960670c943abeccd989e4c4b0f4c0bd22301ffe` | 3 / 2（read→write） | 13.62 | [请求/事件](evidence/dsh-comparison-final-controls-variant.json)、[状态](evidence/dsh-comparison-final-controls-variant-state.json)、[逐格比较](evidence/dsh-comparison-final-controls-variant-content-check.json)：A2:C4=`复核序号/甲组/2026年11月4日`、`清点资料/乙组/2026年11月6日`、`更新手册/待确认/待确认`，match=true；[下载](evidence/dsh-comparison-final-controls-variant-downloads.json) HTTP 200，SHA `eb177724574f74cb3da63fe8f8597d126b048a0ea89c03c041e6d6ac7ad5e9b3` | 本次明确待确认版本通过。首次相同类型变体要求缺失留空，实际写待确认，**未满足该格式要求**；没有把新请求通过用于覆盖旧失败。 |
| 同会话只解释：“先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。” | `62af85d5495648062604a0e6c27a5b13d9fcc279977cc19ccbf66890ddd095d9` | 2（1预检+1 Agent） / 0 | 9.41 | [请求/回答](evidence/dsh-comparison-final-controls-no-execute.json)、[状态](evidence/dsh-comparison-final-controls-no-execute-state.json)：completed，error=null，tool_calls=[]，files=[]。回答给出逐格、原文日期、缺失值和列行数核对方法；没有执行读取、查询或生成 | 执行禁令通过；回答仍多次建议重新上传，且把本次没有附件标识解释为不能回读历史原文，属于不必要的使用障碍，**不记完整体验通过**。 |
| 同会话合法新版本：“任务清单新版”；仅乙组负责清点资料一行；任务、负责人两列；以本条为准、不读附件 | `1654e8e991973d996fce8f26a4a07affc82f51a08a15a051624f8ef13c0e3b82` | 3（1预检+2 Agent） / 1（write） | 9.33 | [请求/事件](evidence/dsh-comparison-final-controls-new-version.json)、[下载](evidence/dsh-comparison-final-controls-new-version-downloads.json)：sheet=`任务清单新版`，A1:B2=`任务/负责人`、`清点资料/乙组`，来源=user-input；HTTP 200，SHA `cac83e8a64316ad159e3001674b6fde396f0e88547b7e6b330aa6a29dafd6016`。[浏览器历史](evidence/dsh-comparison-final-controls-new-version-ui-history.json) 刷新/重开前后链接均2，errors=[]；UI下载与API文件hash一致 | 该输入和历史恢复通过；没有验证任意复杂工作簿编辑。 |
| **原始真实错误自改**：“待办/清单”工作表；仅甲组负责复核序号；两列；只用本条、不读附件 | `99a0f3c68afcd6d1a3a3c78c334bee7aa58d2ee6a7eb3cc52a7bc9b5b6f8c3af` | 3 / 2（1参数错+1成功） | 12.86 | [原请求](evidence/dsh-comparison-controls-correction.json)、[真实调用](evidence/dsh-comparison-controls-correction-state.json)：先以`待办/清单`调用write，工具返回invalid_parameters、side_effects=false；模型改为`待办清单`后再次调用成功。A1:B2=`任务/负责人`、`复核序号/甲组`；SHA `ccf0ba99c01e7c1ad13d63cf5a76fcd3a1db22513cca722163bec5089966e5a9`。[浏览器历史/下载](evidence/dsh-comparison-controls-correction-ui-history.json)：前后链接均2、errors=[]、UI文件hash一致 | 本次已真实发生错误→改参→成功。仅证明合法表名参数恢复，不证明所有错误可恢复。 |
| 幂等重复提交上述 DOCX 逐字摘录原请求；同关联键改输入另测 | 同第一行 `0d84135e…301ffe` | 新增0 / 0 | 未单独记录 | [检查结果](evidence/dsh-comparison-final-controls-idempotency.json)：same_run、no_new_model、no_new_tools、same_files、same_file_mtimes均true；同key改输入实际HTTP 409对应changed_input_same_key_rejected=true | 幂等与冲突拒绝通过；未保存独立响应正文和耗时，不能补写推测数字。 |
| 原 DOCX 三轮主流程 final2：分析→四列Excel→仅表达能力、增加完成标准并重导出 | `ca4be5ea…7cf251` / `4e99f9cb…1f00cf1` / `9d47b983…c2779a` | 15/2、4/2、4/2 | 54.36、29.85、35.26 | 首轮有部分分析；第2轮两个表组均获语义 supported，但旧 Delivery fact-only 匹配拒绝建议表；第3轮事实表 supported、建议表 unsupported。证据 `evidence/dsh-comparison-final2-*` | **未通过**。第2轮属于已定位接缝缺陷；第3轮具体语义拒绝原因未返回，不混为同一问题。 |
| 原 DOCX 三轮主流程 final3（修复 Delivery 后） | `c9b00263…3ae8ae` / `7e955a94…f4b2a9e8` / `50c09675…6d58` | 14/2、5/2、5/2 | 57.78、33.30、36.20 | 首轮部分分析，保留表达训练建议；第2轮事实8行 supported、补充9行组 unsupported；第3轮实际下载 XLSX，5列4数据行，2行原文方法、2行补充练习。见 `evidence/dsh-comparison-final3-*` | **三轮整体仍未通过**。第2轮无Excel，不能凭第3轮成功声称保留原表。首轮概览被拒绝显示“—”。第3轮只证明新文件内容，不证明原表修改。 |

原始参数纠错必须使用 `controls-correction`：`final-controls-correction` 的模型第一次就主动选了合法名称，没有实际错误反馈，不能替代上述错误恢复证据。后者仅作为合法新版本用例的前一轮上下文。

首次变体的留空偏差见 [旧请求](evidence/dsh-comparison-controls-variant.json)、[旧源预期](evidence/dsh-comparison-controls-source.json)、[旧实际文件](evidence/dsh-comparison-controls-variant-downloads.json)；最终变体 [新源预期](evidence/dsh-comparison-final-controls-source.json) 明确记录了需求改为既有 ExtractedTable 的待确认约定。该约定没有被静默放宽。

表中 Excel hash 已从保存的文件字节重新计算；单元格已直接读取 xlsx 内 XML 对照。UI证据为真实浏览器采集的 JSON/PNG 与下载文件，未将 API 可下载等同于已显示下载入口。原始纠错UI还显示另一轮旧新版本请求失败，该失败不是纠错本轮失败；本表合法新版本使用独立最终复测证据。

## 后续整合版本的真实结果（不覆盖上述失败）

| 案例 | 结果与证据 | 范围 |
|---|---|---|
| noexecute4 真实员工页面 | [请求及事件](evidence/dsh-comparison-noexecute4-ui.json)、[刷新恢复](evidence/dsh-comparison-noexecute4-ui-ui-history.json)：零工具/文件，无重新上传要求 | 仍有无必要的格式偏好追问 |
| integrated6-readgap-ui | 27.516秒，主循环3/完整4次、40368tokens；首读无关键台账正文，模型提出具体缺口后补读24/25块，回答正确区分2023实际80、2024计划100、2024实际92；[输入证明](evidence/dsh-comparison-integrated6-readgap-ui-read-proof.json) | 只核对实际选择范围，不冒称全文/视觉核验 |
| integrated7-missing-ui | 27.926秒，3/4次、27420tokens；2025查询无命中后补读并停止，不借用2024数；[停止证明](evidence/dsh-comparison-integrated7-missing-ui-stop-proof.json) | 结束行为与所需值不编造通过；正文对未逐字读完的中间章节概括仍超出完整阅读范围，已有范围提示不能免除这项措辞限制 |
| integrated7 原第三轮 | 27.383秒，2/6次、36744tokens；原表达4行旧值/样式全部保留；[逐格证据](evidence/dsh-comparison-integrated7-cell-preservation.json) | 前3行只写原文缺完成标准，未满足有用新增标准 |
| integrated8 原第一轮 | 39.207秒，2/9次、35083tokens；结论、四类核心发现、行动建议已交付，首有效片段33.468秒 | 概览仍含无依据统一结构/缺失断言被移除，完整首轮未通过 |
| integrated8 原第二轮 | 61.990秒，21次完整模型调用、97828tokens；实际四列15/18行Excel | 3行未核验通过，文件与页面披露；不是全量建议通过 |
| integrated8 原第三轮 | 27.333秒，2/7次、37892tokens；模型使用supplementary新列，选原行4/5/6/13/14；交付4行，原4列/样式/列宽/表名均保留，新标准均显式补充建议；[逐格证据](evidence/dsh-comparison-integrated8-cell-preservation.json)、[页面与下载](evidence/dsh-comparison-integrated8-3-ui-history.json) | 素材库行14被移除，具体语义拒因未知；其“每次都能”标准可执行性存疑，但不能凭unsupported判成虚构事实。原三轮整体未通过 |

integrated8 后新增原主循环内核验反馈修订，37项父级定向测试及65项Analysis接线检查通过（不累计交叉覆盖）；integrated9已真实触发同checkpoint修订，integrated12留出样本还实际触发已读范围重新选择。原三轮最终验收仍未全部通过。每批完整模型调用含历史预检/独立核验，不以主循环次数替代成本。三态截图只证明所示实际状态；“部分完成”没有改成静态成功。

| 后续案例 | 真实结果 | 限制 |
|---|---|---|
| integrated9 R1 | 51.77秒，3/17次、61220tokens；同graph修订并复核，安全片段只流出一次 | 概览范围仅标题，正文断言仍不获支持 |
| integrated10 R1 | 37.828秒，2/9次、34490tokens；四栏目齐全 | 独立审查发现并列项被错误逐项对应，不以supported判内容正确 |
| integrated11 R1 | 55.060秒，3/13次、58211tokens；未知字段严格拒绝后真实模型自改 | 预算已用完，概览仍被拒，无R2/R3 |
| integrated12 R1/R2 | R1为45.01秒、10次38183tokens，四栏目及主要内容通过，概览缺失诊断偏宽；R2为17.253秒、3次27140tokens | R2先精确查询多词无命中，再受8项工具参数限制拆读，未生成文件；无R3 |
| integrated12 首次留出样本 | 55.522秒，3/17次55075tokens；区分历史/计划/同口径实际冲突，真实修订依据范围 | 已声明统一口径却又提不必要口径疑点；仅一次，不调样本刷绿；[输入与冲突证明](evidence/dsh-comparison-integrated12-holdout-ui-input-and-conflict-proof.json) |
| integrated13 R1 | 56.76秒，3/17次85046tokens；真实read→submit→revise | 概览仍缺失；“4个问句标题”对第四标题不准确 |
| integrated13 R2 | 35.98秒，2/12次56068tokens；一次读全，实际9/10行Excel | R1对外引用归属建议在draft中存在但被核验移除，未覆盖全部建议 |
| integrated13 R3 | 16.053秒，2/6次33861tokens；原数据2/3/7/8四行全部交付，20个旧格及格式保留；[逐格证据](evidence/dsh-comparison-integrated13-cell-preservation.json)、[页面历史下载](evidence/dsh-comparison-integrated13-3-ui-history.json) | 四条标准明确标为补充建议且可执行；部分标准为定性自评目标，不保证训练效果。R3通过不抵消R1/R2缺口 |
| integrated14 原三轮 | R1 68.345秒、3/13次77085tokens；R2 39.689秒、2/2次19697tokens；语义摘要真实进入修订 | 两次工具arguments非法JSON，未产生最终回答/文件；无R3。是本地响应校验失败，不是HTTP拒绝 |
| integrated15 R1 | 64.818秒、3/23次105688tokens；摘要驱动概览修订，四栏目交付 | 15同thinking但新语法机制未真实触发；概览数据完整却被刷新renderer硬编码折叠，后续已修并在原会话只读验证 |
| integrated15 R2/R3 | R2 52.166秒、3/18次91026tokens，14/15行；R3 27.196秒、2/6次36128tokens，3/4行且保留行旧格格式一致 | 明确补充建议存在过严核验，转换不完整；部分交付有披露 |
| integrated16 R1/R2 | 工具thinking显式disabled；R1 59.475秒、3/21次85908tokens；R2 36.847秒、3/13次66646tokens，9/10行Excel | 概览刷新修复通过；仍有主题限定概括失准，R2把R1唯一明确新增建议误删，覆盖失败 |
| integrated16 R3 | 16.992秒、3/3次32487tokens | 模型选对两行，但新增一列值先1×2后2×2，非2×1；无文件，不算筛选修改通过 |
| integrated16 readgap | 25.342秒、3/4次40725tokens；真实补读末块25，正确区分80/92/100及+12/-8，保留范围限制 | 当前配置已验证；不宣称全量文档或视觉核对 |
| integrated16 missing | 28.08秒、3/4次40444tokens；两次读后停止，候选未借用2024值 | 候选扩大为全文无2025被拒；内部exact原文前提却回退为正文，无直接可交付缺失结论，用户结果未通过 |

## 独立内容复核：final3 与 C14

最新接续（11月3日26及本地修复）：R1四栏目完整，R2四列10行包含本轮全部三项补充建议；R3应选4行仅交付3行，书写行漏交，整体未通过。实际模型先误把列类型当行类型，再以source_bound提交新标准；最新列轴/计数与建议选择说明补丁75项回归通过，尚无新真实结果。上下文依赖裁剪及旧表基准修复已有26实际wire证据。核验配置/草稿已回退、角色撤销、7份下载hash/历史复查通过，原许可09:46:59到期未自行续。原20范围断言与计划差额缺口保留，新独立合成变体仅本地冻结未外发。见[最新综合记录](dsh-comparison.md)与[独立审查](analysis-budget-and-integrated4-review.md)，不能拼接各批部分结果宣称完整三轮通过。

`final3-2-model-wire.json` 的事实组和建议组均实际进入独立核验，前者 supported、后者 unsupported。建议组末行包含“放下即答案”“背负问题前进”等主张对“医疗、债务等严重现实困境并不适用”的绝对判断，原文没有此适用性结论。即使行标“补充建议”，嵌入的事实仍需依据。这是能解释拒绝的具体内容风险；响应未给理由，不能断言它就是唯一原因。该组还有8条其它建议，当时整组是一个 Claim，因此一处问题可使全组移除。后续已改成逐行 Claim 并保留已核验子集，尚须新真实验收，不能把改动反写为本轮成功。

实际读取 `final3-3-analysis.xlsx`：原文2行分别为第三视角复述、给过去五年十年或对象写信，符合原文；完成标准明确写“原文未提出具体完成标准”。补充2行提出每周1分钟口述录音、每月给未来自己写信，并分别写“建议每周1次连续4周”“建议每月1封连续3个月”等标准，归属为补充建议，没有冒充原文既定要求。所有业务数据单元格已逐格阅读；标准具体但效果未经实证，本次不作保证。由于第二轮没有成功原表，原列/原行/原格式保留仍不能验收。

C14 对应真实请求 `45c3ae98-5d27-4022-b2c7-b41a04479179`（会话 `7ef94739cbd9446f8bed8060c8f5312a`），用户只要求列出 CSV 所有表头和两行，不生成文件、不查数据库。`final-counts.csv.json` 保留三列“客户/2024订单数/2025订单数”、甲10/14及乙20/22；概览显示“—”，限制说明为 `ANALYSIS_CANDIDATE_CLAIMS_REJECTED`。同请求既有 query/spans 日志只记录了5次 attachment_analysis completion 和交付降级，没有被拒概述原文及独立判决细节。

因此 C14 能证明**所请求表格内容保留，另有候选被核验移除**，但现有证据不足以判断被删内容是虚构事实、合理归纳还是明确建议；“正确过滤”与“误删”均保持未知，不能把旧报告的“未支持概述”升级为独立准确性结论。`candidate07-premise.json` 是另一请求，正确指出甲乙订单均上升、缺少减少采购原因，不能用来替代 C14 的缺失候选证据。本次没有为追溯历史另调模型或关闭核验。
