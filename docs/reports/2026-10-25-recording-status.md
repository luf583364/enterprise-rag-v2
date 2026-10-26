# 对话执行记录与五层快照：结项状态（2026-10-25）

## 2026-10-26 具体回归：兼容回答被误标为缺记录

仅重新打开已复现的前端状态文案缺陷，不重开原模块验收。用户截图请求 `dddaa18e-7bbf-43b9-880f-738e5ffefc4d` 的正式 GET 和原始 JSONL 均确认：历史回看返回了上一条用户问题，`chat.answer` 已记录；执行/证据明确不适用，交付记录为 `SERVER_OUTPUT_COMPLETED`。Analysis 保留 `legacy/limited` 和 `COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS`，并非主链验证分析成功。原 UI 将所有 `legacy/limited` 一律显示为“记录不完整”，混淆兼容结果与实际采集缺失；此前验收漏掉了这个展示分支。

最小修复仅为 `OperationStageRail.vue` 的文案选择：有兼容回答记录时显示“兼容回答已记录”，模型未配置显示自身原因；真正缺记录、待确认、失败、投影校验拒绝均保留原限制。未修改后端 DTO、记录、状态、权限、业务路径或开关；总体 `partial` 仍显示“部分数据”，不升级完整快照。

验证：新增 8 个状态差异案例，修复前 2 个断言失败；修复后阶段条、快照面板、请求诊断共 23 项通过，`vue-tsc --noEmit` 通过。正式 `5100/5173` 页面使用既有请求只读复验，桌面、刷新及窄屏均显示正确文案，无页面运行错误，登录会话已退出。没有模型调用、业务请求重跑、后端重启或发布。首次浏览器脚本因未设置正常登录恢复提示而停在登录页，保留失败记录；补齐提示后仍由真实 Cookie 和服务端权限验证通过，不使用身份替身。

证据：`logs/recording-compatibility-20261026/shared-snapshot.json`、`browser-result.json`、`browser-first-attempt.json`、`shared-desktop.png`、`shared-mobile.png`；复验脚本 `scripts/verify_compatibility_diagnostic.mjs`。本次正式页面生效证据仅覆盖此 UI 修复，不追认此前全部后端补丁已部署，也不证明聊天答案质量或性能已验收。无需重启 API；关闭旧页再打开或刷新即可读取当前前端。

理解交接：负责人指出现象再次出现；是否能独立区分“兼容回答已记录”与“已验证分析成功”尚未确认，不作为收尾门槛。仍需依赖记录核对的判断是整体 `partial` 的具体来源，可在同请求“版本与采集详情”中查看，而非以单个黄色状态推断请求失败。

**记录与五层快照：本地开发及限定范围定向验收完成，按当前报告结项。** 管理员 trial 诊断关联、旧请求实际 GET、独立运行版本对应及跨运行证据分离均保留为已完成项。共享部署、知识库业务缺陷和会议业务验收分别记录，不再以整体“部分通过”否定已完成模块的结项。

| 项目 | 当前结论 | 证据与剩余缺口 |
| --- | --- | --- |
| 记录与五层快照 | **本地开发及定向验收完成，结项** | 已完成诊断补丁、管理员 trial 关联、旧请求实际 GET、独立运行版本核对和证据分离。下文保留实际范围与证据；不以独立业务成功或共享待加载作为继续开发本模块的理由。 |
| 共享服务 | **补丁生效未确认；部署待办** | 本轮没有受控重启、迁移或发布。历史共享普通聊天成功不证明本轮补丁已加载。后续仅在既有维护授权和约束内加载并复验受影响入口；待加载不等于新增开发需求。 |
| 知识库固定问答 | **独立的现有业务缺陷，未解决** | 固定已授权已发布 PDF、版本/hash、5.3.2 条及灰分上限问题；资料含答案。文件名年份/来源身份修复及定向回归已有证据，但最终真实请求仍因候选校验失败拒绝，无工具执行/答案引用。该缺陷单独跟踪，不再挂在日志结项下，不放宽 Evidence 或追加随机试跑凑成功。 |
| 结构化会议 | **保留实际部分交付及未覆盖流程结论** | 已有真实 trial/员工文件，零模型复核 DOCX 字节/内容 hash 及已有 PDF/授权下载证据。4 项中 3 项通过、1 项拒绝；完整员工聊天浏览器链路尚未覆盖。后续按既有标准答案判断通过或拒绝是否正确，不以全部候选通过为目标；当前不追加验收。旧超时/清理/无产物记录保留。 |

已完成项的实际边界保持如下：

- 本地诊断补丁：trial 创建任务前登记、后台继承观测作用域、受理关联 run；路由/授权终止名称统一投影。工具 attempt、产物、核验、任务终态保持独立。没有新 DTO/SSE、权限、正文采集或开关。
- 独立运行及旧请求 GET：API 5521 启动/就绪/结束指纹一致；实际读取旧 K1/K2 和新拒绝请求，原 JSONL hash 未变。最后投影修改由 34 项回归及新拒绝 GET 覆盖；最后 trial 5 项另含实际源码指纹。独立进程均已停止。
- 管理员 trial：真实 `/api/admin/managed-skills/trial` 路由、后台五层/记录器及快照 GET；网络准备/模型元数据/Agent 相邻替身，0 模型。受理、run、trace、actor、已有真实会话、产物引用及终态可关联。缺失会话不伪造，入口落盘失败不创建任务，准备拒绝保留失败，历史缺失不补造。
- copy.v1 证据分离：真实 trial 文件/下载与确定性 Agent + 固定 Worker 五层证据各自对应独立 run、版本和产物 hash；不跨运行补齐历史 trial 的诊断缺失，不拼成未经验证的真实 Agent 全链路。

## 结项与功能冻结

本轮到此结束，不新建下一轮“有限收口”，不追加真实模型试跑、验收清单或新功能；只有本模块出现具体、可复现的回归才重新打开。现有补丁、证据、历史失败及其他窗口修改全部保留。本次结项更新仅修改此状态表。

后续暂停新增功能，按既定一期范围和验收标准推进，只处理阻断既定验收的具体缺陷；每项修复仅复验受影响范围，达到标准即关闭。知识库候选校验作为独立业务缺陷处理。新建议与额外能力进入后续版本，不自动纳入当前任务。共享服务加载仍待既有维护授权；真实业务验收及生产发布继续遵守原有约束。

## 证据与版本对应

证据根目录 **F** = `logs/recording-followup-20261024/`。完整源文件 SHA、证据 SHA 和本轮范围在 F 的 `final-manifest.json`、`evidence-index.json`、`task-only.patch`。HEAD 为 `c9bc4377146f417715803001cfd493688850e9cf`，工作树含并发修改，HEAD 本身不是运行包版本；源码副本也不全部归为本轮成果。

封存索引中本状态表的 hash 对应封存时的报告版本；本次仅修订结项说明，不重写封存索引或运行证据，也不改变已有源码指纹与验收结果。

| 代号 / 场景 | 实际标识与版本 | 证据性质、预期与实际 |
| --- | --- | --- |
| C 普通聊天 | request `9ebf9849-126b-491d-ab08-23c7d2e27c9d`；release `rel-20260721-073257`，配置 `18c30b07…d452` | 复用共享真实服务证据；主体/会话/24 步及终态关联已核对，执行/证据不适用。非本轮共享加载证明。见旧收口报告、`logs/required-recording-20261024/shared-runtime-result.json`。 |
| K1 / K2 知识库拒绝 | request `d8e1cc79-476c-4552-8fc8-05e839305b65` / `1877a88e-08dc-4af2-91a2-1d01564638f0`；旧独立 API 5520，同 release | K2 实际仍为同一制度报销问题，仅 kb_id 改 null，已纠正旧误写。K2 覆盖当时拒绝投影，未覆盖稍后 Office Worker 守卫；后者复用隔离测试并补 6 项受影响守卫检查。新独立 API 5521 零模型 GET 两条旧 request，Evidence rejected、Analysis/Delivery 不适用、主体/会话/trace 一致；F `old-request-http.json`。 |
| O 员工表格 | request `35e97763-97e1-4c57-965a-efba9ae4c471` / run `0fb81311-ebae-483e-add4-82fbd33b8372`；独立 API 5191，配置 `555b895a…2e8`，GLM-5.1，镜像 C36 | 复用真实合成任务，run succeeded，业务部分完成（2 匹配/1 未解决）；SHA `70c9e3f7…8454`。旧 `retained-evidence.json`，不推广为所有 Office 路径通过。 |
| T 新 trial | request/run 见 F `trial-final-required-http.json`、`trial-final-optional-http.json`；release-test + 文件内配置/源码 SHA | 隔离 ASGI HTTP 实际路由和后台五层，替身边界已明示；5 项通过，受理非成功交付，随后持久化 run succeeded 可经 GET 读取。不能称真实 Agent 全链路成功。 |
| K3 固定来源与最终拒绝读取 | request `44927f74-edad-4731-8eaf-183724f33e03`；业务独立 API 5522，同 release；最终只读 API 5521 指纹在 F `guard-request-http.json` | F `kb-final-result.json` 固定来源校验通过，既有最多两次候选均未满足校验，路由 rejected。最后 GET 显示四个后续阶段不适用、无虚构耗时/产物；原记录保留。不是成功知识问答。 |
| copy 真实 trial | run `5747c6e4-b992-49cc-9b12-c3257e8c0453`，trace `ae66bd08-d0de-49a2-a028-ad6df204ab97`；技能 `298423a7…246`，镜像 `3868f96e…7241` | succeeded；副本 SHA `fa19344c…ccb9`、选区 `490787ff…cee`。`phase3-copy-trial-downloads-20261024/verification.json`，历史 trial 无完整诊断锚点。 |
| copy 固定 Worker | request `request-1` / run `run-1`；plan rev2 `629dac9f…5b13`，同镜像；Agent 替身、0 模型 | `copy-r2-five-layer/normal.json`：Evidence rev2、delivery_ready，SHA `4b2d5e81…f611` / `f3238218…4b1`。与上一行产物不同，不拼接。完整副本公式未重算。 |
| 会议真实部分交付 | trial `2524a718-d231-4996-976d-804ab76b9664` / employee `e1e68067-e58a-4ef4-a994-eac9cf451d3e`；模型 release `b208a92474084ae497554a70959c4958` rev6，GLM-5.1，C36，技能 `a63a4ac3…961` | DOCX SHA `2974fb9b…f744` / `47be829a…aa06`；共同最终内容 hash `a5f44535…085d`。F `meeting-copy-readonly.json` 复核真实文件及身份。原 `r2-targeted-20261024/meeting-literal-generation/verification.json` 保留启动源码 SHA（会议执行器 `471512ca…acd`，与当前磁盘不同）；`meeting-downloads-v2/verification.json` 为同一 run 的零模型下载复核，3/4 通过，跨会话/主体/撤权 404。 |

表内 Office 相对证据目录位于 `docs/reports/skills-v1-synthetic/`。旧会议 run `0a14f339-99fa-4e52-85d9-0b5bcbf6c337` 仍为 timed_out/已清理/无产物；新文件不覆盖其历史结论。

固定知识库来源：KB `pdf`，release `release-17784424f9d447e4b5a584732ce29954`，doc `26440fa054d64fccb8b89f2ceed55df0`，revision `baseline-revision-231872a1dafb6f0a52e494648a13dda8beec7ead2f20af3a`，SHA `70aa2d14…1af`，页 6 chunk `…:prose:5`。标准问题及来源完整 hash 在 F `kb-content-case.json`。该信息仅作为独立业务缺陷的既有复现依据保留；本轮不继续修复或试跑，后续处理不降低证据/权限门禁。

## 补丁范围与回归

本轮生产文件仅 6 个：`apps/api/app/api/office_trial_runtime.py`，`application/query_log_stream.py`、`operation_span_projection.py`，`domain/agent_run/resolver.py`，`domain/query_routing/semantic_task_context.py`、`intent_taxonomy.py`（后五者均在 `apps/api/app/`）。测试 4 个：新增 `test_office_trial_recording.py`、`test_document_identity_version.py`，补 `test_recording_closeout.py`，既有 `test_required_conversation_recording.py` 的 3 个 begin 调用点同步。文档清单见 F `evidence-index.json`。没有前端改动。

本轮相关回归按 classname/name 去重 **226 项通过**，XML/逐项映射见 F `test-summary.json`。早期预期失败和夹具失败保留，后续同例通过覆盖；最后投影 34 项、最后 trial 5 项通过。复用上一轮工具/记录故障、取消、损坏尾行证据；未重跑 305 项、无关前端构建或全仓审计。`.env` 起止 hash 相同：既有 `FF_V2_OPERATION_RECORDING_REQUIRED_V1=true`、`FF_V2_OBSERVABILITY=true`，新代码需受控重启；关闭前者并重启恢复原尽力记录，不删除日志。

初始已存在 sink/会议执行器相对上轮指纹漂移，属于其他窗口；其余并发工作均保留。本轮未 reset/stash、未提交/合并、未重跑文件生成。回退只撤销 F `task-only.patch` 对应增量并核对并发修改，不恢复整文件。

理解交接：已解决 trial 无诊断锚点和终止命名导致的交付误标。负责人已确认结项、功能冻结及状态分离；是否能独立区分受理、核验与最终交付，尚未通过交流确认，不作为结项或后续推进门槛。知识库候选不合格的具体原因仍需诊断，属于独立业务缺陷；后续验证沿用既有固定来源和标准问题，不重新打开记录与五层快照任务。
