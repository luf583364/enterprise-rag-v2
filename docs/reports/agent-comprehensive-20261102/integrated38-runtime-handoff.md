# 当前可交付与未完成

## 最新：要求—候选—修订—交付接缝已修，首例原判正确但协议失败，测后修复已回放

[本轮补丁及边界](integrated49-requirement-seams.md)：复用现有覆盖核验传递 Directive 和 Evidence
读取边界；v2 回执锚定实际候选及具体约束，细项缺失覆盖整体正判，未知必须实际答出。
修订新增内容走正常 read_required，表格修订补读的分块可进入 Analysis；Delivery 核对实际内容
及 finding 身份，允许正常分段。没有默认切换模型、修改推理强度或新增编排。
整合 265 项通过；相邻 77 项有 76 项通过，唯一失败为既有 `.env` 开关基线断言，未修改配置。
冻结 10 文件不变。用户随后授权两资料60分钟：实载8cec0a55…，首个C01两次原判均正确给出
R2/R3缺项，但 answered 的可选空 explanation 使程序整体协议失败；按首偏差停止，未进入后续
案例或四轮。已修复可选空说明归一化及可信字段错误透传，测后7b4ef856…的161项检查和两份
原回包重放通过，但未新实测。8项许可全撤，临时权限0，5128监听/测试进程0，窗口提前关闭。
模型语义准确性及原四轮仍未完成；本地回放不能替代真实验收。下文为历史。

## 最新：Flash high真实验收首项覆盖失败，已完成正常回退

[连续验收结果](controlled-high-acceptance-result.md)：6项正常接入探针各一次通过；独立附件专用Flash high实际启用。一项真实覆盖C01中，只有五月内容的候选被判作已回答截至六月一日状态，原冻结预期是缺项。完整输入/证据、enabled/high载荷和有效回包已独立审查；判为覆盖误判，不是接入或协议失败。实际1次案例核验、约38秒/8661 tokens；C02、语义反例、保留案例及原件四轮全部未执行，没有新业务产物。

按首偏差停止，未改提示或重跑。8项许可及临时权限全撤，正常5项回退探针通过；原配置内容已恢复到回退release a6c3b915…/activation38，原未发布草稿内容恢复至revision67，5128及测试进程均已退出。新窗口已提前关闭。源码df53083d…在独立核验进程实际加载，完整Agent链未进入，共享服务未改。Pro high独立核验条目作为具体替代候选，尚未执行，不宣称改善。原任务不结项。

## 当前跟进：推理配置优先级及备份接线完成，本地验证通过

[具体接线与验证](integrated48-reasoning-wiring.md)：复用并行已有推理字段、保存、发布与工具历史续接；两个发布生成入口改由同一共享协议函数接收显式等级，None旧行为保留。修复当前验收草稿备份/恢复投影遗漏reasoning_effort的问题。临时库/API贯穿证明已发布high到达实际附件核验及修复载荷，草稿max不影响发布；实际安全载荷已保存。没有外部调用、发布或服务启动。

基础探针仍仅检验固定合成协议，不消费模型默认等级；合同已明确不能把passed当作推理配置验证。原Flash返回ok=5的失败没有被本次改动解决，不重试、不放宽。源码清单 `b0128dac…` 仅已本地测试；独立库仍为ee0117/activation36/draft64，停机副本仍a1a2ac61，未加载本轮改动。附件专用独立模型条目的离线候选已准备，避免误改answer共用默认值；新的真实调用仍需明确许可。语义准确性和原四轮任务未完成，主任务不结项。

## 当前：第48轮实施补齐，Flash 发布探针未通过

[实施与验证记录](integrated48-implementation.md)：覆盖核验现已复用同一个可信协议反馈路径，避免只给修复请求笼统错误；保留前轮 JSON 指令、供应商拒绝分类和三处需求覆盖检查。已验证受控 Agent 补齐/未完成/越界路径，并在冻结发布适配器检查8个实际请求体。测试采集保留脱敏供应商失败，覆盖技术失败会停止批次。

语义两例未发现丢字、绑定或负判归约错误，当前证据仍是模型直接误判；没有为交付代码新增分词或时间词规则。用户已批准两资料60分钟及条件通过后的四轮。本轮先执行3次合成正常探针，Flash普通回答及Pro结构化通过，Flash结构化返回 `{"ok":5}` 而非要求的 `{"ok":true}`，未通过发布门禁。回包为正常完整JSON，本地严格布尔检查正确拒绝；不是HTTP拒绝或截断。依照“门禁失败即停”，没有第四次外部请求，覆盖/语义/四轮均未进入。[真实请求和独立审查](evidence/coverage48-probe-independent-review.json)。

候选 `a1a2ac61…` 保留在停机副本，管理API已启动并退出，文件核验和Agent业务路径未真实执行。原发布ee0117/activation36未变；未发布草稿内容已原样恢复至revision64；两份资料未上传或外发，本轮许可/临时权限记录为0，5128无监听、测试进程为0。[清理证明](evidence/coverage48-cleanup-proof.json)。工作树同期新增推理配置不纳入本批；启用推理的Flash是待按合同核对和授权的下一候选，不宣称已改善。语义准确性、真实覆盖判定和原四轮仍未完成，主任务不结项。

## 第47轮：需求覆盖代码完成，真实诊断未通过

[修复与验证记录](integrated46-coverage-repair.md)：已接入请求→候选覆盖、核验删减后重算、原修订循环补齐及最终实际展示检查；有依据的未知可以交付，泛化“无法完成”不能算完成。旧回答复用键随覆盖合同版本失效。技术错误保留原原因，未增加词语黑名单、未绕过语义核验。

已按本轮两资料、30分钟、8诊断授权完成9次供应商尝试。[独立审查](integrated47-independent-review.md)：合法改写、增加对象和新建议三例符合预期；增加月份仍误放行；“给未来写信”仍被模型支持，只因另一处格式错误正式失败；当前状态拒绝安全但 uncertain 分类不一致。两例覆盖遇到供应商请求拒绝，没有取得语义判定。当前Pro实测为 thinking disabled，不能把这些结果泛化到所有模型配置。恢复条件未满足，四轮业务未执行。

实测候选 `9987ec87…` 的15个相关模块已加载并匹配，完整 bounded agent 循环未在此次固定候选诊断导入。[加载及清理证明](evidence/request-coverage-real-loaded-cleanup-proof.json)。测后补齐JSON请求指令、区分服务拒绝、保留一次协议修复的具体可信错误；本地检查通过，当前停机候选 `711b4105…` 尚未真实复测。[测后源码及回退清单](evidence/request-coverage-post-diagnostic-source-manifest.json)。8项许可、临时角色已撤，进程退出、5128无监听；没有改发布配置、共享服务或冻结预期，不结项。下文聚焦检查及各轮结果为历史证据，不能作为当前状态重复引用。

## 第46轮后聚焦检查结论

[聚焦检查](integrated46-focused-review.md)已分别复现正确性、完整性与协议问题。两次“过去/未来”误判在完整证据下仍获模型支持，当前回包校验仍接受；展示标签补丁可以通过8个旧建议回执，但不证明内容准确。受控案例证实，草稿只要有建议槽，仍可漏交当前状态和待确认事项。因此两项测后补丁不是完整实测充分条件。当前缺少明确用户要求到候选及最终已核验交付的覆盖绑定，须复用既有AnalysisDirective、draft/review及limitation接缝补齐，不能靠增加词表或重复批次替代。

本次仅增加诊断回放和受控检查，未改产品逻辑、未重启或外发。语义准确性和完整四轮链均未通过；最后实载仍为第46轮，实例已停、许可已撤。机器证据见 [focused-review.json](evidence/integrated46-focused-review.json)。绿色诊断检查包含“确认缺陷仍存在”，不代表用户验收通过。

## 第46轮实测结果与后续本地修复

[14个模块已在独立5128实际加载并核对哈希](evidence/dsh-comparison-integrated46-loaded-proof.json)，包括频率校验与诊断完整透传。两份原件各执行一次。第46轮未出现第45轮的同形超长拒绝诊断或已提交的同形频率改写，不能用实载证明这两种修复在新实测中被触发。

- **原件首答未通过。** 主模型初始提交就遗漏了线上联系的频率事实，还加入原文没有的“给未来写信”，后者被两次核验误放行。两条建议的正文候选均存在。原始核验及其一次协议修复把独立段尾标签和通用读者标签当作需引用的正文，整批建议最终没有交付。第一处偏差、实际模型输入、回包和最终交付见[独立审查](evidence/dsh-comparison-integrated46-1-independent-review.json)。制表、筛选加列与据表续写均未发送。
- **维保方案未通过。** 53个文字块都进入主模型，服务分组、数量和超融合括注正确交付。合法提交的五个候选缺少待确认段和补充建议，五个候选均到达最终正文，因此本轮遗漏出现在主模型提交，和第45轮只选两行后被核验拒绝不同。当前续约与MMS期限仍待确认。[冻结八项审查](evidence/integrated46-maintenance-independent-review.json)
- **测后本地修复。** 仅对独立的补充建议段尾标签和通用读者标签按展示字段处理，正文断言继续按原合同核验。明确请求建议时，缺少建议槽位的草稿在提交阶段收到补齐反馈。核验指引明确要求分别核对括号内各项及各自的时间。[保存的实际回包离线回放](evidence/dsh-comparison-integrated46-followup-offline-replay.json)通过两条建议的回执合同，[129项相关本地测试](evidence/file-flow46-followup-local.xml)通过。测后修复尚未加载，内容遗漏和时间误判仍需独立验收。

第46轮使用了2/5个业务请求。四项资料许可和临时管理角色已撤，5128无监听。[清理证据](evidence/dsh-comparison-integrated46-final-cleanup-proof.json)

## 第46轮验收准备

核验修复沿用同一候选、证据、逐项回执和修订路径。频率校验在中英文事实表达中使用局部主语与谓词锚，保留同类频率改写，遇到词面锚不足或多义时交回原语义核验。程度、否定、适用范围与时间通过原逐项合同核验，证据无法区分时返回不确定。受控替身用例验证这些判定能否正确传到拒绝和修订，无法替代真实语义判断。

拒绝诊断从回包经决策、快照到候选修订完整保留。回放45原件的两次频率误判均进入内容修订，维保首次负回包的两条有效诊断合计425字符，包含末尾的限定条件。没有新模型调用。维保53块已进入主模型，待确认候选却只选择第40和41块后断言全篇缺项。核验识别证据范围不足，旧回包协议先因226字符诊断、再因正判缺证据拒绝，Delivery未收到已核验的待确认段。文字内的历史日期不确定当前续约状态，MMS服务行描述7×24运维而没有明确合同期限，嵌入图像未检查。新候选指引要求按已读范围表述未知、列明待确认项并绑定相关章节，不从相邻条目推断期限。

[328项本地检查](evidence/file-flow46-local.xml)覆盖语义回执、完整诊断、表格续写、纯筛选与原证据复用。[停机候选清单](evidence/dsh-comparison-integrated46-source-manifest.json)记录4个变更文件、14个预期加载模块及回退副本。原冻结验收保持原值。第46轮真实语义与四轮任务链尚未验证。

## 第45轮：通用文件链已实载，内容验收未通过

第45轮使用同一源码版本实际加载了[13个模块](evidence/dsh-comparison-integrated45-loaded-proof.json)。只发出获准5次中的2次：原件干净会话首答及独立维保验收。没有重跑，也没有把44的结果拼进45。四项许可和临时角色均已撤，独立5128已停；见[清理证明](evidence/dsh-comparison-integrated45-final-cleanup-proof.json)。共享服务与发布配置未改。

| 验收范围 | 实际结果 |
| --- | --- |
| 原件总结 | 四栏及四主题、两项原文做法均已交付；原文“往往”被改写丢失，两次核验把同一句误判为有原文支持。唯一修订改了概览选源，未改这处事实；结论另有未经证实的材料出处描述。该次不通过，后续制表、筛选、表转正文均未发送。见[独立内容审查](evidence/dsh-comparison-integrated45-1-independent-review.json)。 |
| 不同结构 | 维保方案实测用下一页游标读完53个文字块（32+21），设备5/4服务分组及超融合数量正确进入最终正文。当前续约状态和MMS期限归属仍不清楚，待确认段因核验回包协议失败未交付；未检查嵌入图像。见[独立冻结审查](evidence/integrated45-maintenance-independent-review.json)。 |
| 核验耗时 | 原件67.384秒，3次主调用/10次核验；维保73.860秒，4次主调用/6次核验。两份所有核验均返回，最慢分别6.084/9.084秒，无绑定60秒超时。保留发布绑定，未增大时间或输出预算。 |
| 会话与产物承接 | 本地已核对原文、旧表、新表身份，按实际工作簿和哈希复用原来源，纯筛选保留旧格与原序，表转正文走原核验。历史入口组合[60项回归](evidence/typed-history-target-final.xml)，含重开会话、权限撤销和文件缺失。真实四轮仍未证明。 |

第45轮结束后的本地补充：同一条已选引文中，明确频率限定与候选有可定位的同一子句和双重文本锚时，遗漏或改变频率触发原语义修订；其他情况仍依赖独立核验，不宣称解决任意转述、关系、出处或当前状态。对有效的长拒绝诊断仅在发给后续修订时收敛到200字，未知证据、缺项及其它坏回包继续严格拒绝。[三条真实回包离线回放](evidence/dsh-comparison-integrated45-followup-offline-replay.json)拦住原件两次漏检，且维保真实长诊断不再因描述字数单独作废；[244项核验回归](evidence/file-flow45-verification-followup-final.xml)通过。该补充未加载、未做新模型实测；维保当前续约状态与MMS期限仍是开放质量问题。

## 第44轮：首答实测通过，四轮文件链未通过（历史）

| 范围 | 当前实际证据 |
| --- | --- |
| 原件总结 | 第44轮首次候选已实际修订但仍漏限定词并误描述结构；受授权的干净会话重验通过冻结内容检查，49.299秒，3次主调用、7次核验，最慢核验4.101秒。保留两处非阻断措辞风险，不能把“短视频文案”或无条件“过程比结局更重要”带入后续事实。见[独立审查](evidence/dsh-comparison-integrated44-1-recheck-independent-review.json)、[实际调用](evidence/dsh-comparison-integrated44-1-recheck-model-wire.json)和[运行加载](evidence/dsh-comparison-integrated44-1-recheck-loaded-proof.json)。 |
| 制表 → 筛选/转换 → 文本 | 44实际工作簿只有1条补充建议，遗漏两项原文方法。首次偏差出现在主模型提交的候选中；原首答仍在完整历史，另投影只标出补充建议，核验和导出没有删除缺失行。制表[独立审查](evidence/dsh-comparison-integrated44-2-independent-review.json)未通过；依赖筛选未请求，新增的表转文本也尚未真实运行。 |
| 不同结构材料 | 维保方案已实际读取53/53文字块，但未核图像。服务聚合候选漏绑多行；有效语义拒绝与回包无效共存时，旧修订门禁拦住全部修订。最终缺关键服务段、待确认事项及有效结论；时间建议亦有语义缺口。见[八项冻结审查](evidence/integrated44-maintenance-independent-review.json)和[实际调用](evidence/dsh-comparison-integrated44-maintenance-model-wire.json)。 |
| 当前配置与权限 | 第44轮发出4/5请求，已撤六项许可和临时管理角色；复核PID38928不存在、5128无监听。没有新模型发布或共享服务改动；60秒绑定仍保留，已停的原Flash回退仍须正常通过发布门禁。见[清理回执](evidence/dsh-comparison-integrated44-cleanup.json)和[停机复查](evidence/dsh-comparison-integrated44-final-cleanup-proof.json)。 |

当前源码沿原五层链做四项共享修复：定位当前历史结果和原有产物，投影真实显示的原文事实及补充建议，检测显式要求的来源类别缺项；长文件按游标补读并区分本次实际读取和复用证据；通过同会话和哈希校验读取既有工作簿、复用其已确认来源，支持纯筛选及续写正文；分别保留语义拒绝、格式错误和超时，可在原范围内补读、修订，只有限制而没有实质内容时标为失败。这些改动尚未实际加载运行，不改变冻结期望，不能把本地替身回归和44不同阶段结果拼成四轮通过。

第42、43轮是历史反例：42的虚构对应关系和协议错误、43的供应商无回包，分别用于事实与恢复回归。44没有再次撞到60秒，未扩大供应商预算。DSH继续使用已保存的安装版循环与会话，只借鉴实际工具返回、重新选择及产物承接，详见[对照](dsh-comparison.md#dsh-可见执行轨迹核对11月3日只读既有证据)。

下次验收沿用原三个冻结提示和逐轮内容门禁。第四轮仅在筛选结果通过后，用同会话表格写执行提醒：逐行对照真实导出的训练动作、具体做法、完成标准，核对事实与补充建议的归属；不增人、日期、要求，不另出文件。另用原维保冻结八项独立验证不同结构。新验收准备未写入任何外发窗口，也未启动测试服务。普通 Agent 尚无任意公式、排序、格式转换或任意文件编辑能力；这些不能从 Office 显式技能已有能力直接推断。

本地检查保留实际 [172项执行、权限与恢复回归](evidence/file-flow-local45-final.xml)及最后 [40项交付回归](evidence/file-flow-local45-delivery.xml)，两组有重合，不累加。共享根目录 `.env` 已启用 Agent，历史配置测试要求该文件为 `false`，因此有一条配置断言单独失败；本轮未更改根 `.env` 或放宽断言。[停机候选源码清单](evidence/dsh-comparison-integrated45-source-manifest.json)记录独立副本的10处变化、3处与上次通过的首答版本一致的核验文件和逐文件回退路径。复制源码不等于服务已加载。

## 第43轮结束时的首答优先级（历史）

43使用了2/4业务请求。原件旧候选9次核验均在约30秒无正文；取消固定300秒和4096后，维保实载任务`deadline:null`，两批核验用实际发布额度393216、低档推理，仍在绑定60秒处无正文/usage，最终只有限制说明。[原件审查](evidence/dsh-comparison-integrated43-1-independent-review.json)与[维保审查](evidence/dsh-comparison-integrated43-maintenance-independent-review.json)保留真实结果。维保只读33/53，候选对服务分组有所改善不能算交付改善。原件后两轮未发。四许可和临时角色已撤，PID13108停止；[清理证明](evidence/dsh-comparison-integrated43-final-cleanup-proof.json)和两个不同代码版本的实际加载记录分开保留。

当前本地候选先修首答：逐字、显式标注且唯一已选原文的事实用同一Evidence链本地核验；剩余综合解释和建议走严格JSON核验，不再强制使用两份真实材料都超时的思考模式。未更改现有发布绑定60秒。离线验证即使语义超时也能保留安全原文，结果仍明示部分完成；只交原文不能通过四栏完整分析验收。[首答核验/交付回归](evidence/attachment-first-answer-exact46.xml)。接续顺序：先真实验证原件首答；若仍有绑定超时依据，则按负责人授权和发布合同处理限制并重新核验；首答通过后再推进原任务的Excel、取消、恢复和权限链路。

## v4整链修复候选：本地通过，待双文档真实验收

当前修复一起覆盖三处：独立核验使用证据优先的逐项判断与可信核验日期；适用的已发布DeepSeek V4 Pro核验调用启用有预算的推理；格式或截断等技术故障在同证据和期限内只恢复一次，语义拒绝才进入既有主图修订。服务端归约总判定，完整核验和原文边界不变。未新增接收方、共享开关、正式DTO或发布；外发许可仍须查有效期。

[本地整链及调用方回归](evidence/verification-v4-chain43-final.xml)通过：真实证据准入、坏回包恢复、明确语义拒绝、同图定点修订、复核、正文和实际Excel。模型使用受控替身；已保存的42关系假阳性仍是反例，兼容旧协议形状不能证明语义修复。真实门禁沿用冻结标准，原件首答完整且事实准确才继续两轮Excel；维保方案独立检查服务分组、时间、期限和未读边界。两份材料均不得把部分交付当完整通过。

43原件首答实载结果：主模型完成读取和候选提交，9次独立核验均实际发出低档推理、4096总输出请求，但在单次约30秒、正文0字节处超时，未得到语义决定。仅限制说明可交付，未开始R2/R3。[原件审查](evidence/dsh-comparison-integrated43-1-independent-review.json)记录了尚未交付的候选问题和9次完全相同的来源组；[成本](evidence/dsh-comparison-integrated43-1-costs.json)只统计有usage的2次主调用，九次失败核验成本未知。42维保历史回放亦显示6次核验的已选来源完全相同。该重复可消除，但未证明是超时的唯一原因。

## 42真实复验：v3未解决语义准确性，已清理

用户批准两份原字节文件30分钟4业务，固定窗口为2026-11-04 09:54:40至10:24:40（硬停10:23:40）。实际仅执行两份材料各一次首答，2/4业务，无重试或重复批次；原件首答不合格，R2/R3未执行。两份文件各自结果与冻结预期核对，不用另一份通过局部项目替代整体通过。

| 实际结果 | 首次偏差与影响 | 证据 |
| --- | --- | --- |
| 原件42.524秒，2主+7核验，51,850 tokens | 原文两事与两感仅并列；候选item强配成爱人—归属感、事业—价值感。核验U6以Q2/Q4判source_support，程序验证引文存在后放行，错误进入实时片段与最终正文。概览写五个却列四个；其核验输出512截断，未交付。过程/社交/建议核验返回非法aggregate_outcome，概览与建议最终空缺。 | [实际请求](evidence/dsh-comparison-integrated42-1.json)、[原始模型输入输出](evidence/dsh-comparison-integrated42-1-model-wire.json)、[独立审查](evidence/dsh-comparison-integrated42-1-independent-review.json)、[成本](evidence/dsh-comparison-integrated42-1-costs.json) |
| 维保54.067秒，3主+6核验，95,414 tokens | 交付服务段改善：明确5项特征库+软件与4项仅软件各一年；缺失项改为合同生效起止日期。四段因aggregate_outcome被拒，整体完整度未通过。候选仍把历史到期说成当前临近，并将MMS服务泛归一年；模型仍判supported，不能把协议拒绝误称语义拦截成功。 | [实际请求](evidence/dsh-comparison-integrated42-maintenance.json)、[原始模型输入输出](evidence/dsh-comparison-integrated42-maintenance-model-wire.json)、[冻结标准独立审查](evidence/dsh-comparison-integrated42-maintenance-independent-review.json)、[成本](evidence/dsh-comparison-integrated42-maintenance-costs.json) |

这次失败区分三项共用原因：模型把相关引文误判成完整蕴含（程序目前只证明覆盖和来源闭包）；私有输出合同不够明确而产生aggregate_outcome变体；完整回执与512输出预算不匹配，尤其多余的正判fact_fragment耗尽空间。原件四个拒绝实际为三个RESPONSE_INVALID及一个OUTPUT_BUDGET_EXCEEDED；attachment_draft_review.py只接受全部为NOT_ENTAILED的语义错误，因此返回None。primary不调用receive_review，bounded没有写入draft_review/修订反馈，直接部分交付。不是次数上限，也不是工具图结束时意外丢失；图结束是进入外部Analysis的正常交接。

现有Execution delta replan只消费Evidence补查需求，没有可直接复用的核验协议恢复任务。核验协议错误需要由主编排在原候选、已选Evidence和期限内恢复核验；有效语义拒绝才进入候选修订。不能把技术错误改成NOT_ENTAILED让主模型乱改正文，也不能让Analysis偷偷重试增加调用。该接缝尚未修通，语义假阳性也不能靠增加同类回执或修改冻结预期解决。

另已核对真实接线：verification_reduce经结构化complete进入公共DeepSeek JSON协议，42两文档13次核验全部显式thinking.disabled；UI的High不改变该用途。512直接成为外发max_tokens，本地没有独立推理预算合同；本次length发生在可见JSON本身，不能归因于推理消耗，也没有证据证明单纯启用推理便能修复语义。供应商未返回reasoning_tokens时本轮成本表记未知null，不补零；其它实际usage照录。

主实例实际PID23436/launcher13328。一次沙箱可见性误判触发第二启动9840，端口绑定失败并退出；42专用[加载证明](evidence/dsh-comparison-integrated42-loaded-proof.json)仅记录主实例最初真实观察的四个模块，不将第二进程模块清单冒称主实例。办理许可首次因审计理由超过256字被422拒绝；缩短同义理由后复用同一两份上传，不增加业务请求，四许可办理后管理角色立即撤除。这些准备级失败与模型失败分开保留。

已提前[撤销本轮四项许可及临时管理权限](evidence/dsh-comparison-integrated42-cleanup.json)，核对两个run均终态后按进程命令行和5128归属停止23436。无新模型发布、探针、共享重启或业务数据变更；active36仍待正常回退。当前未通过通用事实核验及完整三轮验收，不继续消耗模型预算或自动恢复已撤许可。

## 41及后续本地准备记录

**11月4日当前结论：41真实验收仍未完整通过，已结束并清理；通用核验v3候选已完成本地调用方整合，尚不能算真实业务通过。** 41窗口累计2/4业务：原《视频总结.docx》首答1次、新指定维保方案独立首测1次；原件R2/R3及合成通知均未执行，未用名额不转成重复批次。原截止北京时间09:43:20、硬停09:42:20没有延期。

| 可交付项目 | 实际结果与证据 | 验收边界 |
| --- | --- | --- |
| 原件真实首答 | 116.357秒，18次主调用、8次核验，340,492 tokens。真实发生重复键拒绝后的纠错、候选核验和一次修订。见[完整请求](evidence/dsh-comparison-integrated41-1.json)、[独立审查](evidence/dsh-comparison-integrated41-1-independent-review.json)、[成本](evidence/dsh-comparison-integrated41-1-costs.json)。 | 结论/概览被移除，核心发现仍将并列关系强制逐项对应；新四项回执仍误判全P。修订环路又反复遇到文档格式错误。首答不合格，不能继续依赖轮次或声称事实核验已修。 |
| 新真实维保方案首测 | 正常员工两次读取：32块再补21块，累计53/53文本块；3次主调用、7次核验，37.060秒，88,745 tokens。见[实际正文](evidence/dsh-comparison-integrated41-maintenance-delivered-text.json)、[冻结预期下的独立审查](evidence/dsh-comparison-integrated41-maintenance-independent-review.json)。 | 范围数量与建议分类有用，但漏5项特征库加软件一年与4项仅软件一年的服务分组，履约期限缺失表述过宽；未锚方案时点，未限定未检查截图。仅部分完成。53/53文本不等于11张截图或所有页面视觉已核验。 |
| 取消次数限制的摘要API接线 | 首次18次主调用暴露摘要DTO仍有le=3，GET返回500；只备份同步schema后，用同一普通员工读取原记录列表/详情均200、model_calls=18，新维保记录亦200且不暴露私有字段。见[500原因](evidence/dsh-comparison-integrated41-1-summary-api-failure.json)、[真实只读修后结果](evidence/dsh-comparison-integrated41-summary-api-readonly-proof.json)。 | 未重发POST、resume或模型。此次只读修复不改变41已发生的生成结果，也不证明新事实核验准确。 |
| 可审阅代码与过程页面 | [取消次数限制补丁](evidence/unlimited-main-loop-39.patch)、[参数错误恢复补丁](evidence/tool-argument-recovery-local.patch)、[四项回执候选补丁](evidence/verification-receipts-41.patch)；原轻量过程[运行中](evidence/dsh-comparison-integrated15-3-running.png)、[终态折叠](evidence/dsh-comparison-integrated15-3-completed-collapsed.png)、[终态展开](evidence/dsh-comparison-integrated15-3-completed-expanded.png)。 | 三截图是同一旧版15R3的真实部分完成页面，不是41成功截图。四项回执可保证显式回执覆盖与协议一致性，无法保证模型语义正确；41不支持将其写成准确性修复完成。 |

资料替换与外发边界：原合成通知已冻结但未发送业务，替换后两条许可立即撤销。新维保doc SHA256为`001f139ae4d1e4521624e8ae26bd18577991afc057c5f5fc221563a19242a2cf`；自动审核最初因缺少明确外部目的地授权而阻止首测，未启动该请求。用户随后明确授权“这份合同发往DeepSeek验证”，才重建仅answer/attachment_analysis两用途许可并发唯一首测；没有其它接收方、OCR授权或expected输入。原拒绝、临时许可撤销和后续明确授权证据分别保留，未将拒绝绕过或删除。

当前清理：18条历史及本轮资料许可全部REVOKED，临时管理角色不存在，无pending run。11份旧下载HTTP200/hash一致，历史可读，旧19文件mtime不变。业务API PID8672已停；摘要只读验收API PID23448也已核归属停止，5128无监听；710个只读实载文件hash均一致。active36/draft62保持原待正常回退状态，无探针、发布或共享服务变更。见[最终清理](evidence/dsh-comparison-integrated41-final-cleanup-proof.json)、[额度](evidence/dsh-comparison-integrated41-batch-ledger.json)、[单schema备份回退](evidence/dsh-comparison-integrated41-summary-schema-manifest.json)。

最新根源码和最终停机快照已整合三项通用确定性修复，均与41原业务版本分开记录：

| 公共机制 | 最新改动 | 验证与当前边界 |
| --- | --- | --- |
| 取消次数限制的全部消费端 | 摘要schema去掉model_calls上界；前端恢复判断及提示不再保留三次限制。 | 摘要列表/详情已用原18次记录真实只读验收；前端61项及类型检查通过，未运行新的浏览器业务。 |
| 提交与修订的格式一致性 | 两入口复用同一文档格式规范化依据，避免模型在提交可接受的形式下、到了修订却反复撞不同格式规则。 | 本地提交/修订兼容与呈现检查通过；尚无新真实修订结果，不把格式一致性当作建议覆盖或事实正确性的保证。 |
| 可信请求时间packet | 只读取既有QueryEnvelope的received_at与timezone接入Agent当前请求上下文；journal恢复时保持同一时间锚，不用文件日期或新取墙钟替代。 | [8项定向检查](evidence/bounded-request-time-41.xml)通过；该时间packet未进入41实际模型输入，不能倒填并声称本轮过去日期问题已解决。 |

以上时间、修订与观察接线在最终共同代码版本下完成[80项集成检查](evidence/bounded41-integrated-final.xml)。前端61项及类型检查另记，原提交兼容32项与其它定向检查存在交集，不累计为独立覆盖总数；这些本地结果不替代两份文档未通过的真实内容验收。

最终停机整合只备份同步4文件：`apps/api/app/api/chat.py` SHA `503abf267458297a4747b7914e9fe7ec0e9110f31b5a2458d541d1ecb48ff2b2`、`apps/api/app/application/bounded_chat_agent.py` SHA `0b76204542fd8d5e7438c67e6ad25b9c58f905bb556a24ed23f0d59d29dae2d3`、`apps/api/app/domain/agent_run/attachment_analysis_draft.py` SHA `efd412ae40d39e36f38f1aadadf5720db974caa279632cb1faee9cb2e5c9f3e4`、`apps/web/src/stores/dialogue.ts` SHA `04fd2df68001adafc5e018d60593ca1b05a0c686e9afd67237b4ce43898a1f9b`。摘要schema保持已真实只读验收的版本，未重复修改。

单独保留[四文件增量补丁](evidence/dsh-comparison-integrated41-final-local.patch)、[逐文件备份与回退](evidence/dsh-comparison-integrated41-final-source-manifest.json)、[停机导入/漂移与控制状态证明](evidence/dsh-comparison-integrated41-final-stopped-proof.json)。11个关键模块离线导入指向自有ws，710个此前实载文件按本次4项允许差异核对，其余无漂移；18条许可全撤、manager不存在、active36/draft62及env/wire hash前后相同。没有启动、网络、模型、探针、发布或新权限操作。代码回退仅恢复`code-rollback/integrated41-final/`下同相对路径4份备份并核对before_sha256；摘要schema的备份单独记录。根源码、停机快照、41业务实载和摘要只读实载不得混称同一版本。

后续v3引用对照候选已停机准备，**替换41未证明语义改善的四位回执，不与其叠加**。只新增同Analysis纯helper `attachment_verification_alignment.py`（SHA `88425b309b91e2a94938abc5c06911c851bda62173aac513a07f0e085e9dc27d`）并更新既有verifier（SHA `ce95bf413b612540d962c063c5b9b8e5acc124e2e7de2c5486ac0827e1f19cca`），上述四文件公共修复保持不变。原文片段库及候选对照的[59项定向检查](evidence/verification-alignment-v3-strict.xml)、[10项解析检查](evidence/verification-alignment-v3-parser.xml)与[15次41输入的离线预算投影](evidence/verification-alignment-v3-integrated41-budget-projection.json)分别留证；完整调用方已通过[286项整合检查](evidence/verification-v3-callers-main.xml)及其余[121项调用方检查](evidence/alignment-v3-callers-six-ready.xml)，均无失败或跳过。这些检查包含前述定向项，存在交集不累计为独立覆盖总数；本地通过不等于真实语义改善。

可审阅[v3两文件补丁](evidence/verification-alignment-v3-local.patch)、[备份及新增文件回退清单](evidence/verification-alignment-v3-source-manifest.json)、[停机导入证明](evidence/verification-alignment-v3-stopped-proof.json)。12个关键模块离线导入及此前710文件按批准差异核对通过，控制状态和env/wire hash前后相同；API保持停止，18条许可全撤，无模型或网络调用。回退仅恢复旧verifier备份；新增helper原先不存在，须核对其绝对路径位于自有ws且hash与清单一致后才删除该单文件。此候选尚未真实模型验收，不改变41两份材料的失败/部分结论；新外发验证必须另有明确有效窗口，旧许可不自动恢复。

本地[224项核验调用方检查](evidence/review-checks-41-callers.xml)、[40项核验定向检查](evidence/review-checks-41-final.xml)、[前端恢复检查](evidence/frontend-resume-cap-after-41.xml)、[共享修订规范化检查](evidence/revision-presentation-41.xml)、[提交修订兼容检查](evidence/revision-submit-compat-41.xml)各自留证，存在重叠不累加，不替代上述真实内容验收。

## 42显式窗口与验收脚本准备（由主执行者顺序执行）

只准备一个[受控脚本](../../../tests/agent_acceptance/dsh_comparison_acceptance.py)，复用原`login`、`upload`、`query`、`inspect_result`与原始三轮PROMPTS，不再复制多套窗口/请求/清理脚本。窗口、请求、精确撤许可和核归属停机是同文件子命令。默认[配置模板](evidence/dsh-comparison-integrated42-authorization.template.json)为`authorized=false`，批准记录、批准时间、截止、硬取消时间与本轮自有PID均未填写；缺少本轮显式授权立即失败，不从当前时间自动生成新窗口，也不复用41的未用名额。

未来仅支持最多30分钟、4业务（原件三轮及新真实维保doc首测一次），固定两份SHA、DeepSeek与answer/attachment_analysis，不触发OCR、探针或发布。ledger独占预留且各case只能一次；第2/3轮还要求前置结果已被独立验收为`content_accepted=true`，不以传输完成自动判通过。请求复用原正式取消守卫，截止前停止接收结果；清理仅撤本轮记录的grant并立即撤管理角色，确认无在途、PID/命令行/端口归属后才停自有API。脚本不包含启动命令。

已做离线AST、`--help`、未授权默认拒绝及ledger排他自检。用户随后明确批准两份原文件30分钟4请求，批准起点`2026-11-04T01:54:40Z`、硬停`02:23:40Z`、截止`02:24:40Z`，已另存[本轮批准配置](evidence/dsh-comparison-integrated42-authorization.json)；代码也锁定此唯一窗口、两SHA和4请求，模板仍未授权。准备者没有执行窗口/请求/清理/停机子命令，没有HTTP或模型；由主执行者按顺序启动自有实例后，把`loaded-modules.json`的实际API PID填入配置（不能用launcher PID），再运行命令。下例`authorization.json`指本轮批准配置的路径，不含凭据：

```powershell
$env:PYTHONPATH='tests/agent_acceptance;tests/agent_comprehensive_runtime/python-packages'
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 check --config authorization.json
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 window --config authorization.json
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 request --case 1 --config authorization.json
# 第2/3轮须先由独立审查更新前置结果的content_accepted；maintenance独立首测不依赖原件成功。
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 request --case maintenance --config authorization.json
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 cleanup --config authorization.json
& apps/api/.venv/Scripts/python.exe tests/agent_acceptance/dsh_comparison_acceptance.py dsh-comparison-integrated42 stop --config authorization.json
```

## 40及以前的历史记录（以下“当前”均指对应时点）

**40 真实复验已结束，首答内容未通过，当前已清理停机。** 用户仅把同一原件窗口总业务上限从 3 调整为 4，截止仍为北京时间 16:46:30；实际累计仅用了 39 R1 和 40 R1 两次，未发 R2/R3，也未另开批次。40 首答虽有四栏目，但把爱人/事业与归属/价值强制逐项对应、漏掉线上联系效果的“往往”限定，概览还增加制作方式推断；不能凭 ready 状态或核验通过判内容合格。

40 实际用时 38.920 秒，3 次主调用、7 次独立核验，共 52,282 tokens。本轮第 2 主调用是普通 JSON 语法错误（第 1 行第 700 列），第 3 次收到原图的低信任错误反馈后重新提交合法参数，随后进入原核验。**真实观察到了语法恢复，没有触发重复键恢复**；重复键恢复的证明仍是前述本地替身贯穿检查。见[实际正文](evidence/dsh-comparison-integrated40-1-delivered-text.json)、[完整模型记录](evidence/dsh-comparison-integrated40-1-model-wire.json)、[恢复类型证明](evidence/dsh-comparison-integrated40-1-recovery-proof.json)、[成本](evidence/dsh-comparison-integrated40-1-costs.json)。原有语义错误未人工修改。

40 只同步 `application/bounded_chat_agent.py`（`46c045aaa8d295b7c892ae6c742237fe565d62f0e84516180966775fe3d1072e`）、`domain/model_access/tool_turn.py`（`1983d4b9ce48254842c0db2d5728285d1dab8c668bc84621d912fcc50bd02ea6`）、`infrastructure/llm/model_access_generator.py`（`317b85b77dec3b11777cddafe45af97890e7bcc6f3315f6b35b5c5a52ce65801`），其它已同步文件核对无漂移。备份在 `tests/dsh_comparison_runtime/code-rollback/integrated40/`；如需代码回退，只恢复同相对路径三个备份并核对旧 hash，不改变配置或许可。先完成离线导入，后经新明确授权启动自有 PID 10640，八关键实际导入 hash 一致；证据为[清单与回退](evidence/dsh-comparison-integrated40-source-manifest.json)、[停机准备](evidence/dsh-comparison-integrated40-stopped-proof.json)、[实际加载](evidence/dsh-comparison-integrated40-loaded-proof.json)。没有重跑本地测试或更改模型配置。

内容失败后已撤销当前两项许可，连同旧许可共十项均 REVOKED；临时管理角色 absent，无 pending run。11 份既有下载 hash 一致，历史可读，旧 19 文件 mtime 未变。自有 PID 10640 已停止并确认不存在；5198 和共享服务未变。active36/draft62 保持原待正常回退状态，没有探针、发布或绕过门禁。见[最终清理](evidence/dsh-comparison-integrated40-final-cleanup-proof.json)、[本窗口累计额度记录](evidence/dsh-comparison-integrated40-batch-ledger.json)。下面的 39/38 状态是各自历史时点，原失败保持，不当作当前正在运行。

**最新本地修复已完成，真实验收尚未完成。** 取消次数限制之外，39暴露的重复键错误已接回同一调度循环：严格拒绝该次调用，保留原始参数作为不可信诊断，要求模型重新提交，不替它选择首值/末值，也不删除null。其它结构、数值、身份、权限和预算错误继续终止。该机制没有针对文件名、`document`字段或特定答案写分支。

可直接审阅[取消次数限制补丁](evidence/unlimited-main-loop-39.patch)与[错误恢复补丁](evidence/tool-argument-recovery-local.patch)。新增贯穿检查使用不同的合成输入，连接真实PublishedModelGenerator、真实create_agent、工具及实际Excel：读取→重复键拒绝且零执行→错误回传→完整合法重生→只写一次→结束，共4次替身模型响应。见[贯穿结果](evidence/duplicate-transport-graph-40-final.xml)。正式输入和既有工具历史仍拒绝非法参数；[结构/策略组合检查](evidence/duplicate-tool-arguments-39.xml)及[共享传输调用方检查](evidence/duplicate-transport-adjacent-40.xml)分别通过。它们证明公共恢复路径，**不证明真实模型一定修正，也不把39改判通过**。

**39 已因首轮协议失败结束并清理：实际只执行原 R1，R2/R3 未执行。** 本批获准仅原文件、最多 3 个业务请求，无主模型调用次数上限，固定截止北京时间 16:46:30。干净员工会话的第 2 次主调用把七个候选的 `document` 键重复写为对象和 null，严格重复键检查在执行前拒绝，因此没有最终正文或文件；这不是第三次次数限制，也不是供应商 HTTP 拒绝。没有重试或另开批次。本轮两项许可和临时管理角色已撤，独立 API 已停止，模型配置待正常回退状态保持。

已交付的是代码修复、可复查的页面与文件证据；原文件“分析→完整行动清单→筛选后保留旧格并新增标准”的整条链仍未通过。此前 38 准备阶段保持停机且未外发；下方原 90 分钟拟案已停止，不是此次新授权的执行依据。

| 项目 | 当前可交付的成果 | 尚不能据此声称的结果 |
| --- | --- | --- |
| 取消主调用次数上限 | 已完成主循环、模型适配与持久计数三处修改；不以更大固定次数替代，保留真实计量、300 秒、取消和权限检查。39/40 均核实际导入 hash，离线图11轮后交付正确。 | 40真实首轮用了3次主调用，尚未实证真实任务超过三次后成功；取消次数限制不等于内容或文件链通过。 |
| 参数错误恢复闭环 | 语法错误与仅重复键错误均保持拒绝执行，原样诊断进入原循环；合法重生后才执行。离线贯穿覆盖传输、图、工具、真实工作簿；40实际加载并观察到普通语法恢复。 | 新重复键恢复尚无真实触发，不能用40的普通语法恢复或本地替身替代；共享服务未更新。 |
| 错误恢复与工具选择 | 参数失败保留原诊断、JSON 形状与消息关联，补充工具用途及条件性下一步；合法旧表编辑仍可修参，重建清单可选择提交候选。权限、取消和期限异常继续终止。见[本地机制回归](evidence/generated-tool-feedback-37-portable.xml)。 | 替身能沿正确路径继续，不等于真实模型已稳定选对工具。 |
| 原建议覆盖与历史边界 | 已实现从选中历史中提取已展示的推荐原文，以低信任 JSON 交给当前转换请求；检查保存视图与来源绑定，不新建记忆、不把历史建议当已核验事实。见[集成检查](evidence/coverage-feedback-38-final.xml)、[投影边界](evidence/transformation-recommendations-38-scope-final.xml)。 | 40首答内容失败，未进入转表；尚未验证真实清单是否完整保留所有动作，也不承诺任意较早历史对象已被准确选择。 |
| 真实页面三态 | 已确认现有 15 R3 员工页面的[运行中](evidence/dsh-comparison-integrated15-3-running.png)、[终态折叠](evidence/dsh-comparison-integrated15-3-completed-collapsed.png)、[终态展开](evidence/dsh-comparison-integrated15-3-completed-expanded.png)三张截图真实存在并可读；同一请求通过员工浏览器发送，终态明确显示“部分完成”，展开显示真实操作记录。 | 这是旧版 15 的实际页面，不是 38 截图；当时只保留了应选 4 行中的 3 行，不能当作完整文件质量通过。 |
| 历史与实际文件 | 15 R3 的[刷新/下载记录](evidence/dsh-comparison-integrated15-3-ui-history.json)保留前后正文、相同下载链接与 hash；37 清理时再次验证 11 份既有下载 hash 一致。 | 旧文件可下载、旧格保留等局部成果，不能替代最新版本的完整三轮验收。 |
| 最新真实结果与本地检查边界 | 39 在干净新会话从原 R1 开始，但模型重复键参数被拒，无正文或文件。此前 37 回指识别已实际生效，仍误用旧表；匿名场景验证反馈、合法编辑和控制边界，失败分别保留。 | 39 没有走到候选核验或转换，不能证明建议覆盖、工具选择和完整文件链已经修复，也不能把本地检查数量当真实结果。 |
| 清理与待维护状态 | 39 两项及此前六项相关许可均 REVOKED，临时管理角色 absent，独立 5128 已停止。草稿保持原语义；11 份既有下载 hash 一致、历史可读、无在途任务。 | 临时 Pro 配置 active36 保留，原 Flash 正常回退因探针门禁失败待维护，不能写成全部回退。 |

三截图对应同一旧版 run `9fb336ce5b478196f2bf44f60c587acef7562eac24cb639b5f416f6302f3ee58`；[原始页面请求记录](evidence/dsh-comparison-integrated15-3.json)注明 `ordinary employee browser send button`。本次仅核对现有文件与记录，没有重拍、重测或新请求。

## 39 取消次数限制的准备与实载

本批实际原 R1 用时 21.606 秒，2 次主调用、0 次独立核验，共 15,136 tokens；没有最终答案、工作簿或新下载。原安全响应保留完整工具名、调用 ID、原始 arguments 和 `finish_reason=tool_calls`。只读重放明确得到 `ValueError: duplicate JSON key`，重复路径为 `$.draft.claims[0..6].document`，每处先对象后 null；没有采用 first/last-wins 或人工修正后执行。见[原请求/SSE](evidence/dsh-comparison-integrated39-1.json)、[原模型响应](evidence/dsh-comparison-integrated39-1-model-wire.json)、[精确协议失败证明](evidence/dsh-comparison-integrated39-1-protocol-failure-proof.json)、[成本记录](evidence/dsh-comparison-integrated39-1-costs.json)。

依赖失败后按本次授权停止 R2/R3，未用两个名额不另行重试。正常 API 撤销本轮两项许可并立即撤管理角色，未做探针或配置发布；只读确认旧六项许可继续撤销、active36/draft62 不变、历史 200、11 份下载 hash 一致及旧 19 文件 mtime 未变、没有 pending run。自有 PID 41892 已停止并经后续 PID/CIM 检查确认不存在；5198 和共享服务未变。见[清理证明](evidence/dsh-comparison-integrated39-final-cleanup-proof.json)。后续本地修复与本次冻结实载版本分别记录，不能倒改本批失败。

相对 38 只同步三个生产文件：`application/bounded_chat_agent.py`（`46dbc1a73ab2b3190657c0491c91b25f431801c94f1c6925f84544150ea02fa5`）、`infrastructure/llm/bounded_agent_model.py`（`7b03267fe37c5f21ef8b11d6fc9087f8f2bc508d88c897589dd13bcdbcef4c96`）、`infrastructure/storage/bounded_agent_runs.py`（`cc3caf7705b4d0fded53731857345f59b8d37e3dabdbd58f2bd26182cdc15c16`）。建议投影、resolver、verifier 保持已批准版本。先核此前全部已同步文件无额外漂移，再备份到 `tests/dsh_comparison_runtime/code-rollback/integrated39/` 同相对路径。代码回退仅恢复这三份备份并核对清单的旧 hash，不修改模型配置或许可。

[取消次数限制的独立审阅补丁](evidence/unlimited-main-loop-39.patch)仅对应上述变更，不包含本批失败后正在本地处理的重复键恢复机制；该机制尚不能计入 39 实载或通过结果。

本地检查分别为[调用方 48 项通过](evidence/bounded-unlimited-callers-38.xml)、[核验接线 44 项通过](evidence/unlimited-verification-local-38.xml)、[主文件 28 项通过及 1 项既有根 .env 默认 false 断言失败](evidence/bounded-no-call-limit-38.xml)，存在重叠，不累加为独立覆盖总数，也不当作业务通过。新的根配置断言差异未通过修改共享开关规避。

停机准备之后，按新的原件授权启动自有 PID 41892，health 200，六个关键模块实际导入路径和 hash 已核。active36/draft62 未变，无探针或发布。干净会话为 `4dc8f2f999694e0fa43a824fb6f92fc5`，附件为 `att_ab859a24d6404b51b688383b00746c57`，原字节 SHA256 仍为 `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`；仅 answer/attachment_analysis 两项 DeepSeek 许可至 `2026-11-03T08:46:30Z`。实际结果随逐轮审查留证，不借旧首答或旧表补齐本批次。

证据：[三文件清单](evidence/dsh-comparison-integrated39-source-manifest.json)、[停机准备](evidence/dsh-comparison-integrated39-stopped-proof.json)、[实际加载](evidence/dsh-comparison-integrated39-loaded-proof.json)、[精确许可与立即撤角色](evidence/dsh-comparison-integrated39-window-renewal.json)、[本批次请求记录](evidence/dsh-comparison-integrated39-batch-ledger.json)。

## 38 冻结快照的离线准备记录（历史）

只备份并复制两个批准文件到自有停机快照：`application/bounded_chat_agent.py` 为 `c567f04466cc756dd1e155352057fba86ac3f1065bc8c3c63b36f691bfafc175`，`application/chat_model_sources.py` 为 `0b4a24af9fd5f52e20aa8edaa5ad8049035aa1abf5e6cccc076651adbad21340`。resolver 保持 `83de40ed…`，verifier 保持 `908ac74d…`。同步前核对上次实际加载清单的全部快照文件，未见额外漂移；四个关键模块离线导入均指向 `tests/dsh_comparison_runtime/ws`，hash 一致。这是离线导入证明，不是服务实载或业务通过证明。

自有 API 上次 PID 43440 在准备前后均不存在，未启动 5128；5198 和共享服务不变。SQLite 以只读方式核对：active 仍为 `ee0117a1d5844551a7aec37b25b109d4`、activation36，原语义 draft62 的 hash 前后相同；六条相关资料许可均 REVOKED，临时资料管理角色 absent。配置、模型安全传输记录 hash 前后相同；没有网络、模型、探针、发布、会话、上传、角色或许可操作。

备份位于 `tests/dsh_comparison_runtime/code-rollback/integrated38/` 下相同两个相对路径。代码回退仅复制这两个备份回快照并核对 manifest 的 `before_sha256`，不改变模型配置、草稿或权限；保持停机，重启另依授权。尚未执行代码回退。父任务的 53 项集成、14 项投影边界及匿名 9 项工具回归各自保留，不相加为独立覆盖；本准备没有重复测试或新增模型结果。

证据：[两文件清单与回退](evidence/dsh-comparison-integrated38-source-manifest.json)、[停机、离线导入和控制状态证明](evidence/dsh-comparison-integrated38-stopped-proof.json)。

## 已停止推进的历史拟案（未执行，不再申请）

用户已明确反对继续预算和无休止复测。下列 90 分钟、8 请求方案仅保留为原讨论历史，不是当前待批步骤，本轮不申请、不执行。

拟申请一次最多 90 分钟、最多 8 个业务请求的窗口，仅限《视频总结.docx》原字节 SHA256 `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`。包括既有受控 ref `att_9336fe5fda934037b92138d03fe8c1e2`，以及在干净员工会话按正常上传流程生成的同字节副本。新 session/ref 尚未创建，不能预填或复用跨会话标识；取得授权后以 API 持久化结果及 hash 精确办理许可。已冻结的合成变体不重跑。

1. 获批后固定 UTC 截止时间、提前业务硬停止时间和独立额度 ledger。仅启动自有 5128；核实际导入路径、四关键 hash、已有 active36/draft62 和文件 hash。沿用已正常发布的主模型及核验 Pro，不发布新配置或探测 Flash。
2. 在正常身份机制下临时办理既有原件及新同字节副本的精确 `answer`、`attachment_analysis` DeepSeek 许可，期限不超过新窗口，随后立即撤销管理角色。业务始终使用普通员工身份；记录两个 ref 所有本轮 grant ID 供结束清理。
3. 在干净新会话、同一冻结 38 快照，从原 R1 开始，依次原话 R2、原话 R3，每轮各一个业务请求。逐轮保存真实输入、SSE、状态、模型传输、正文、历史、成本和文件；父任务与独立审查通过当前依赖后才继续。不能复用 35 首答或旧两行表宣称新的完整链通过。
4. R2 以本轮 R1 实际已交付动作及原文方法核对覆盖。R3 前先按本轮实际基表冻结应保留的表达相关行，不预设数量或向模型塞行号；核对所有应选原行、旧格/旧列顺序和样式、新标准及补充来源标注。R3 优先普通员工浏览器一次发送，保存真实三态、展开保持、上滚保持、计时冻结、刷新与下载 hash；如入口改为 API，明确标记并且不重复发送来补截图。
5. 前三次以外的剩余名额，只在新的真实失败有明确诊断、本地修复通过且父任务发出执行令后用于受影响复验，或经批准的已知旧会话误用场景对照；不无依据重复，不为截图另占业务请求，不超过 8 次。保留失败、版本及跨版本复用边界，不把不同批次拼作一次成功。
6. 每请求仍最多 3 次主调用、300 秒；每次请求前启动现有精确 session/correlation/run 取消守卫，硬停止时调用正式取消 API，不能靠断开 SSE。晚到结果只保留证据，不作为接受的交付。时间不足即停止新请求，不自动延长许可。
7. 完成、依赖失败或到期后，撤销两个 ref 的全部本轮许可；清理若需临时管理角色，仅用于撤销并立即删除。核 role absent、grant REVOKED、无在途 run、下载 hash/历史可读，然后停止自有 5128。active36 的原 Flash 正常回退仍作为待维护状态保留，本轮不以失败探针循环阻塞清理。

上述拟案从未执行，现已停止推进；原文件链整体仍未通过最终验收。
