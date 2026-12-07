# 真实过程展示与历史恢复交接

## 11月3日只读复核：已有三态证据的适用范围

运行中、完成收起、完成展开可继续直接引用实际员工页面的 `evidence/dsh-comparison-integrated13-3-running.png`、`-completed-collapsed.png`、`-completed-expanded.png`；文件均仍存在。该run的run/progress状态都为completed，实际elapsed_ms=14818。真正失败截图仍为 `evidence/dsh-comparison-integrated6-missing-ui-completed-expanded.png`，run/progress均failed、elapsed_ms=20369；文件名completed只是采集阶段。另integrated10-1的completed截图对应36922ms。不能用limited截图充当完整完成，也不能用上述不同运行拼出当前业务三轮通过。

本次重新校对root与独立runtime副本：ExecutionTaskProgress.vue=`f24bff7fba0eb8872198ca861580465be717b3ac6f6d7bd4a191b40bba35eb11`、MessageBubble.vue=`901b2d0dcc17eaf187df3b3842ee1b5c73e4df53b59f53f8a82944b1d42c52e1`、ChatContainer.vue=`bd5ae7b99ff18a5b9714a51057a6e98329c34851fd7804c34a6435394475e9ff`、agentConversation.css=`e1359ac37fbefcca3afcd18d54589f7fb894f6c5bafa711a9cd75e554f039b75`，均一致且与4/6/7历史同步manifest一致。因此旧三图仍支持相同轻量过程组件、单列样式、开合/滚动展示机制。AnswerViewRenderer当前root/runtime一致，hash为`7e06826c718aeda60a21bd14af372ce9eaed6d3c9f1be7e5866ddcd1db1c472a`；它包含15轮概览修复，所以不把13旧图称为当前整套前后端完全同版本，也不以13图证明28后建议来源label。后者有29R1真实只读历史图 `dsh-comparison-integrated29-1-after-rollback-recommendation-visible.png` 单独留证。未重启服务或操作浏览器。

## integrated28 建议来源类别在文本历史中的保留

28R1 的 `dsh-comparison-integrated28-1-state.json` 中已有纯 `statement_kind=recommendation` 块，label 仅为“读者”，正文未自行写“补充”。原 `attachment_compatibility_text` 只复用此 label 输出“行动建议/读者”，没有把 typed 来源类别带入纯文本历史。既有 UI 的 actionGroup 同样显示主标题“行动建议”和该 label。28R2 虽取得建议正文，文本中缺少明确的补充类别；这证明交付信息缺口，不能证明它是模型后续分类错误的唯一内部原因。

唯一生产修改为 `answer_view_projector_v1.py`：只在附件文档模板开启的 chat、非空纯 recommendation 组、每项 typed document.slot 为 recommendation、且各项引用非空并全部属于 temporary_attachment 时，于 KeyFindingsBlock 构建前把 label 设为“补充建议 · 原受众”；原 label 为“行动建议”时只用“补充建议”。既有 UI 和 Markdown 投影共用此 label，主标题仍为“行动建议”。正文、kind、ID、引用和 Analysis 判定不改；一般报告、混合事实组、无引用组、旧持久 view 均不重写。所有新内容仍在正常 create/hash 封存前确定，没有修改封存对象。

修前 `recommendation-label-before.xml` 为3项中2项失败；最终 `recommendation-label-final.xml` 为54项通过（排除 flag 命名用例，未修改开关断言）。覆盖没有“补充”文字的建议、普通/默认受众、历史 JSON 往返及 canonical hash、正文与引用身份不变、旧 view 仍可读取和一般报告 label 兼容。生产 hash：`282ba2a49aefb12d379e531e34ed4ee0f27fea9e08b35fcb99a9802e053aceb4`。没有新模型请求、没有改历史数据或前端外壳；真实新输出由下一轮独立验收核对。

## integrated18 不足结论主显示

真实 run `becb5c5fa12969e39a8ca823cd72dd72df1b9b16105fe00fed5a239fa8b21cbe` 的 `dsh-comparison-integrated18-missing-ui-state.json` 最终 view 已含 `ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE` 及原文“当前已核验材料不足以回答该问题。”，但与另外三项 warning 同在 secondary limitations 块。已目视 `-completed-collapsed.png`：默认只显示泛化限制说明，具体不足在“查看详情 · 4项”内。首次偏离是 Delivery 将 Analysis 的无语义答案决定合入普通限制；不是模型遗漏或历史内容丢失。

最小修复仅涉及 `delivery_planner_v1.py` 与 `answer_view_projector_v1.py`：把该既有 typed 限制独立绑定为首个 primary 单条限制块，其余限制保持 secondary。复用现有单条限制直接显示的前端，不改 DTO、严重性、正文事实、partial 状态、过程区或样式；普通有用部分结果仍沿用原限制块。既有持久历史不会被自动重写。

`unavailable-visibility-before.xml` 保存 6 项中 2 项失败；修后 `unavailable-visibility-after.xml` 的 55 项相邻 Analysis/Delivery 回归通过，`unavailable-visibility-frontend.xml` 的 28 项 renderer 检查通过，覆盖实时与历史序列化后不足在折叠详情外、其它限制仍可展开。以上为离线受控检查，无新模型调用；18 实际历史同数据重投影/页面验证单独记录，不能冒充新请求。

后续只读检查确认独立库 `historical_analysis_artifacts` 没有该 request 的完整 Analysis artifact，因此不宣称完成原 Analysis 重投影。`dsh-comparison-integrated18-missing-ui-visibility-replay-view.json` 与 `-visibility-replay-proof.json` 仅将实际最终 view 的四项限制按相同 message/ID/severity 重分为 primary 一项和 secondary 三项；使用独立 replay identity/hash，旧 plan_ref 只为 UI 兼容，不修改持久历史。这是受控呈现预览物料，生产行为证明仍来自上述测试；19 新 missing 请求才能验证新真实全链输出。`vue-tsc --noEmit` 通过；两个生产文件 hash 分别为 `f398cf93dac4eb287d252c0ba60d4533b4234f1a5834268205f99fb74dea1c38`、`1449ee19460ce0cadb7c1af262388f9afc76f0ef0cb1bb8143d78feed9ebe596`。

## integrated15 概览可见性接缝

`evidence/dsh-comparison-integrated15-1-overview-render-proof.json` 证明最终answer_view、history content与structured_result都含完整概览，服务端summary的visibility为primary；实时页面可见，刷新后仅余标题。`-overview-disclosures.json` 进一步确认实际DOM中“文件概览”的details为open=false，textContent有258字而innerText只有4字标题。正文没有丢失，用户仍能手动展开，但默认折叠违反primary并造成实时/历史不一致。

首次偏离在 `AnswerViewRenderer.vue:isDisclosure` 按中文label“文件概览”强制折叠；实时 `DeliveryDraftRenderer` 则按服务端visibility决定折叠。修复仅删除前者label特判，保留服务端details可见性规则，不修改history hydrate、事实内容、引用或轻量过程区。

`overview-visibility-before.xml` 保存27项中2项失败；修后 `overview-visibility-after.xml` 为AnswerViewRenderer27、MessageBubble49、messageStructuredResult1共77项通过，新增primary/details经过历史序列化恢复后的展示检查。`vue-tsc --noEmit`通过。生产delta仅 `apps/web/src/components/delivery/AnswerViewRenderer.vue`，hash `7e06826c718aeda60a21bd14af372ce9eaed6d3c9f1be7e5866ddcd1db1c472a`。

修后真实只读核对已落盘：`evidence/dsh-comparison-integrated15-1-ui-fixed-ui-history.json` 的before与after实际DOM文字均含原概览完整首段，errors=[]；`-ui-fixed-overview-disclosures.json` 中disclosures=[]、readOnly=true、newModelCalls=0，确认不再强制折叠。对应ui-history.png当前视口停在第三轮表格，只作页面证据，不把它当作概览区域可见截图。没有重跑首轮模型。

随后只读滚至首轮的 `dsh-comparison-integrated15-1-ui-fixed-viewport-overview-visible.png` 已独立目视：完整页面中概览正文与四条结构列表直接可见，下面连续进入核心发现；对应DOM补证overviewVisible=true。该目标视口图可作为概览修复的最终视觉证据。

## 七项要求收尾复核（当前源码与 integrated8/10）

| 用户要求 | 独立复核结果 |
|---|---|
| 无卡片、边框、底色、圆角、阴影、徽章、时间线 | 当前 `ExecutionTaskProgress.vue` 与父级 `agentConversation.css` 未恢复旧装饰。已目视 integrated8-3 实际完整页面展开图，记录单列且无行横线；`-final-style.json` 的6行同x、y递增32px、border=0。正文限制提示和引用入口仍属于原回答主题，未借此改壳。 |
| 助手下默认仅一行 | `choices.all ?? false`，摘要仅真实动作/终态、计时和箭头，无完成数量；展开属于用户选择。 |
| 完整真实操作与错误、补查可查 | 直接遍历服务端 `operations`，未按成功过滤；失败/补查细节保留。每项状态和真实耗时可见，错误码与source_ref在“技术详情”内；非原始JSON或模型推理。新增修订动作仍由同一操作快照消费者显示。 |
| 默认易懂，来源轻量入口 | 普通中文动作名、小单色图标；读取行直接显示文件名，只有合法来源引用及会话才生成既有原件链接。技术标识默认折叠。 |
| 手动开合、滚动、刷新 | request ID对应的会话存储保留开合；实际上滚或点击过程暂停跟随，回到底部/已有按钮恢复。integrated8-3真实 top 3502→3482，完成仍3482；手动展开、终态冻结、历史一致均true。 |
| 页面外壳与正文主题保留 | 实际完整页面仍有原侧栏、页头、消息主体和输入区；修改限于过程区及移除重复核验计数，没有替换正文/引用渲染。 |
| 实际页面三态截图 | 运行中用 `dsh-comparison-integrated8-3-running.png`；真正 completed 现有 `dsh-comparison-integrated10-1-final-style-collapsed.png` / `-expanded.png`（已目视，显示“已完成 用时37秒”）；失败用 integrated6-missing 的真实失败截图。都是实际聊天或同会话历史页，不是组件重放。三个状态来自不同真实运行，只证明UI状态覆盖，不能拼成业务三轮通过。 |

此轮未发现七项展示要求的新增缺口。完整completed的 integrated10 首轮没有触发候选修订，不将该截图当修订机制运行证据。integrated11的失败后恢复记录有独立真实历史截图，但该业务最终limited。

integrated13同链第三轮实际UI现已完成：`evidence/dsh-comparison-integrated13-3-completed-expanded.png` 已目视确认完整员工页面中的6条单列轻量记录、直接文件名入口与“已完成 用时15秒”；同前缀的running、completed-collapsed、history截图均由runtime真实页面采集。`dsh-comparison-integrated13-3.json.liveObservations` 显示实际上滚3000→2980、完成仍2980，手动展开/终态计时冻结/刷新历史一致均true，过程区域透明、边框/圆角0、无阴影，`operationsSingleColumn`、`operationBordersAbsent`为true，完成及刷新后瞬态verified sections数量为0。业务表格核对见 `integrated4-workbook-review.md` 的 integrated13 节：R3成功不能覆盖R1/R2的缺项。

## 最新实际页面验收（integrated7）

以下证据来自普通员工实际聊天页面及同会话刷新后的服务端历史，包含完整侧栏、页头、正文和输入区；不是独立组件重放。截图已逐张目视复核。integrated8 仍由 runtime 执行，不计入本次结论。

| 状态 / 检查 | 实际证据（本目录 `evidence/`） | 结论 |
|---|---|---|
| 运行中 | `dsh-comparison-integrated7-missing-ui-running.png` | 助手下显示真实当前动作、实际耗时和箭头；展开记录为次级文字与小单色图标，无过程卡片、徽章或时间线 |
| 终态折叠 / 展开 | `dsh-comparison-integrated7-3-final-style-collapsed.png`、`dsh-comparison-integrated7-3-final-style-expanded.png`、对应 `-final-style.json` | 单行“部分完成 用时25秒”；展开后 6 条记录单列排列，读取行直接显示文件名链接。所有行 x=379.1875，y 每次增加32px，边框为0；`singleColumn`、`noRowBorders` 均为 true |
| 真实失败终态 | `dsh-comparison-integrated6-missing-ui-completed-expanded.png`、对应 `-state.json` | 页面显示“处理未完成 用时20秒”，保留已读取记录与最后失败核对操作。run/status 与 progress/status 均为 failed，耗时20369ms；文件名中的 completed 仅指采集阶段，不代表业务成功 |
| 刷新历史 / 下载 | `dsh-comparison-integrated7-3-history.png`、`dsh-comparison-integrated7-3-ui-history.json` | 刷新后保留同一单列过程和展开状态；下载链接前后均为1，浏览器错误为空，实际下载 SHA-256 为 `300c80612e5af3d7aec0cebb5dd12c7ca5a69f275ec2541a6e9354760512cd79` |
| 阅读位置 / 手动开合 / 时间 | `dsh-comparison-integrated7-3.json` 的 `liveObservations` | 实际上滚 top 4166→4146，终态仍为4146；`readerPositionPreserved`、`manualExpansionPreserved`、`terminalTimeFrozen`、`historyProgressMatches` 均为 true。过程区域背景透明、border/radius为0、shadow=none，6条操作无行边框，浏览器错误为空 |

第三轮 run 为 `4a8446ddb08cdaa45306d11102eba2c495f6494f520fa35df41dd077b034c1fe`，服务端 run 为 completed，但 `execution_progress.status=limited`、`elapsed_ms=25311`，因此只证明真实部分完成状态的正确展示，不能称为全量业务成功。integrated7 missing 同样是 limited，不能用它充当失败截图；失败示例明确取自 integrated6（run `5f47c294a56a83ef00ffe57656e6b96ad43b74d54184f1b61b8b847120b653b6`）。正文已有的数据限制提示保留，与本次移除的过程装饰区分开。

源码复核：`apps/web/src/styles/agentConversation.css` 已没有 `.execution-progress` 规则；原过程四列网格和逐行顶部细线均已删除。仍存在的四列 `metric-block` 规则属于正文指标，未修改。以下组件重放只作为定位与回归依据，最终视觉结论以本节实际页面为准。

## 当前实现

复用 `task_progress / execution-task-progress.v2`，追加可选 `started_at`、`elapsed_ms`、`operations`，保留旧 `nodes` 和没有过程字段的历史兼容。操作来自服务端真实调用；前端不从回答文本推断步骤、不补固定步骤、不展示原始推理或工具参数。

助手下默认仅一行次级动作、实际耗时与展开箭头。展开为单色线图标和普通操作记录，无卡片背景、边框、圆角、阴影、徽章、时间线或完成数量装饰。当前运行操作默认展开，其余折叠；失败记录保留，技术字段另折叠。手动开合按 request ID 保存在当前浏览器会话，快照更新和刷新不重置；组件不调用滚动方法。终态耗时冻结为服务端值；旧事件缺少计时且无 trace 耗时时不编造数字。

补充文件来源入口：展开后的操作行直接显示真实 `source_name`，无需再展开单步。存在当前会话且 `source_ref` 严格为 `att_` 加 32 位小写十六进制时，文件名使用轻量链接访问既有 `/api/chat/attachments/{attachment_ref}/content?session_id=...` 原件端点；端点仍重新校验 actor/session ownership。无有效引用或会话仅显示名字，不推造 Citation ID。链接不嵌套在 button 内，技术引用仍在折叠详情。用户主动展开的单步在 completed 后仍保持展开。

实时事件继续使用既有 request/run/sequence/revision/terminal 守卫。历史从 typed `structured_result.execution_progress` 恢复，校验 message request ID。成功快照保存在助手消息；失败、取消快照保存在本轮失败用户消息，UI 在该用户消息后展示独立助手过程区域，不写入失败助手事实。

失败持久化允许同 actor、同 correlation、已经失败的本轮在释放租约后补写更晚终态快照；校验 request/run 身份，终态及旧序号不能覆盖。同 key 重试比较原始请求 metadata 时仅剥离服务端过程字段及它引入的空包装；附件、请求 digest 等仍严格比较。合法重试清除旧展示快照，避免它妨碍请求幂等性或错配新 request ID。

## 受影响路径

- shared / parser：`packages/shared-types/src/events.ts`；`apps/web/src/types/events.ts`、`types/sessions.ts`、`utils/sseParser.ts`、`utils/messageStructuredResult.ts`。
- UI / stores：`apps/web/src/components/ExecutionTaskProgress.vue`、`components/MessageBubble.vue`、`stores/chat.ts`、`stores/dialogue.ts`。保留既有 `agent_files` 下载契约，页面外壳与正文主题未改。
- 持久化：`apps/api/app/schemas/sessions.py`、`domain/context/session_store.py`、`application/session_message_service.py`、`application/server_memory_service.py`、`infrastructure/persistence/sqlite_session_message_store.py`。
- 主任务负责 producer、Python progress schema 与取消 finalize；本子任务只在 `bounded_agent_online.py` 的最终失败持久化调用传递 `execution_progress`。
- 合同说明：`docs/api/execution_task_progress_v2.md`。

## 定向验证与边界

| 验证 | 证据 | 结果 |
|---|---|---|
| UI 展示、parser、历史、实时去重与终态守卫 | `progress-ui-tests-03.xml` 中非 dialogue 四文件 135 项；`progress-dialogue-tests.xml` 33 项 | 初版168个不同测试通过；后续组件扩充见下方最新文件证据，不累计重复执行数量。前一次 dialogue fixture 在自动刷新后检查已被替换的对象而失败，调整到事件消费当时断言；保留原失败记录 |
| 初次成功/失败/取消历史与既有下载、server memory 相邻路径 | `progress-history-tests-02.xml` | 39 项通过；其中过程文件后续增加重试边界，以下行是它的最新证据 |
| 失败后重试误拒绝的修前复现 | `progress-retry-before.xml` | 保存过程字段后原输入触发 `IdempotencyConflict` |
| 修后重试、请求绑定、附件身份、失败用户意图 | `progress-retry-after.xml` | 17 项通过，含 5 个最新过程持久化测试；未将前面的历史重复测试相加 |
| 前端类型与受影响源码 lint | 本轮命令结果 | `vue-tsc --noEmit`、定向 ESLint 通过 |
| 操作行来源入口补充 | `progress-source-links-tests.xml` | 两个组件文件最新 63 项通过（替代此前两文件 56 项）；包括严格引用/无会话拒绝链接、无嵌套交互、手动展开终态保留。类型检查和定向 ESLint 再次通过 |

`scripts/verify_actual_progress_ui.mjs` 使用保存的真实 `*-state.json` 中 operation 快照，在独立临时本地页面重放真实组件，阻断业务 API 与外网，验证三状态截图、手动开合跨更新/刷新、终态计时冻结。此重放不调用模型，也不等同真实端到端验收。实际页面证据现已补齐于本文首节。

已用 `dsh-comparison-integrated-readgap-state.json` 的真实补读中/最终失败快照，以及 `dsh-comparison-noexecute3-state.json` 的真实 completed 快照，完成三状态组件重放：`progress-actual-ui-check.json`、`progress-actual-{running,completed,failed}[-collapsed].png`。浏览器检查无错误，操作区域背景透明、边框/圆角为零、无阴影；手动折叠跨快照更新及刷新保留，终态时间不增长。目视确认折叠态仅次级单行，补读时显示实际缺口、核对目的、目标范围、停止条件，展开保留操作及技术详情。completed 来自零工具的解释回答，仅证明该真实运行达到 completed；不代表原三轮或补读任务成功。

以上 `progress-actual-*` 截图是独立挂载实际消息组件，不是完整聊天页面截图。本文首节另列 runtime 实际页面三态和滚动证据；两类证据均不证明完整三轮业务任务全部通过。

## 手动阅读位置补查

实际页面 `DialogueView -> ChatContainer -> MessageBubble` 的 SSE sequence、正文、完成状态更新原本均经 `scrollToBottomIfNeeded`，并非每次无条件拉底；初始化/切换会话/显式“回到最新输出”有明确拉底。但原暂停规则只处理上滚 wheel、特定键和选文：无 wheel 的触摸/滚动条小幅上移仍在 120px 跟随范围，下一正文/终态会拉底；较远上移后消息数增加也因 readerPaused 未设置而被 force 拉底。`progress-scroll-before.xml` 保存这两项真实组件 watcher 的受控失败（两例均实际调用了 scrollTo）。

最小修复：`ChatContainer.updateScrollState` 检测实际 scrollTop 向上即暂停跟随；用户主动点击过程区域（含展开、单步及文件入口）通过 `ExecutionTaskProgress -> MessageBubble -> ChatContainer` 的 `readingInteraction` 显式暂停。没有改变页面布局或添加第二套滚动状态。滚动到底部继续复用原 movedDown/接近底部判定恢复跟随，原“回到最新输出”按钮也保留。

`progress-scroll-after.xml`：4 个相关组件测试文件 73 项通过；新增 4 项覆盖无 wheel 小幅上移后的更新/完成、消息新增、展开阅读暂停后新 progress/Done、主动滚到底或点击已有按钮恢复。`vue-tsc` 与定向 ESLint 通过。生产 delta 为上述三个组件；已交 runtime 在第三轮普通员工真实 UI 前统一同步，本子任务未热更其正在运行的实例。

最终装饰检查还发现 `VerifiedSectionsRenderer.vue` 独立显示“已核验 N 段，正在继续分析与核验”。已删除该可见计数状态段及无用样式，保留已核验正文、引用、section 的可访问名称与真实操作单行状态。现有相关测试没有依赖该装饰，不需要改预期；`progress-no-count-decoration-tests.xml` 的 MessageBubble/DeliveryBlocks 共 66 项通过。已通知 runtime 在下一窗口同步此单文件，不在其第三轮真实页面运行中热更。

## 实际父级样式补验

主执行者目视真实页面发现操作被排成四列且每项有顶部细线。根因在 `styles/agentConversation.css` 的五条旧 `.dialogue-page.agent-report .execution-progress...` 全局规则；原组件单独重放未加载实际父级样式，早期截图不足以证明真实页面无装饰。现仅删除这五条过程专属规则，正文列表和页面外壳规则保留。

重放脚本现加载实际 `agentConversation.css`、父 class 与 reportMode，并检查每个操作 `li` 的 x/y 坐标、边框、背景、圆角、阴影。`progress-parent-style-before-ui-check.json` 及同名前缀 PNG 留下四列布局断言失败；修后 `progress-actual-ui-check.json` 三态均为单列连续 y、相同 x，`gridTemplateColumns=none`，section 与每个 li 均无边框/底色/阴影/圆角，开合刷新与终态计时检查仍通过。本文首节已用实际员工完整页面再次确认该修复，组件重放没有替代真实页面验收。

收尾只读复核重新读取了上述 JUnit：`progress-scroll-after.xml` 为4文件73项零失败，来源入口63项包含在其中；`progress-dialogue-tests.xml` 为33项零失败；parser72项和历史解析7项保留在初版XML中且通过；`progress-no-count-decoration-tests.xml` 为2文件66项零失败（其中MessageBubble49项与前述重叠）。原件上传相邻路径的最新 `original-ocr-pending-after.xml` 为2文件72项零失败。类型检查及定向lint此前在相关源码修改后已通过；随后父级样式删除亦有真实页面与含父样式重放验证。本次仅改交接文档，无新增运行或类型变化，不重复执行这些检查。
