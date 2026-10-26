# 对话记录与五层快照：定向验收收口

结论：基础诊断能力已实现，普通聊天真实本地证据已复核；一条既有员工 Office 合成任务的真实成功与追溯已复核。新增两次知识库真实服务验证均到达 Evidence 后因证据不足拒绝，**不能称为知识库成功问答通过**。业务路径、全部 Office 与结构化会议最终交付仍未整体验收。

## 本轮修复与状态含义

初始定向测试复现三个失败断言、归为两类根因：

1. 记录失败标记已置位后，直接 PublishedModelGenerator 仍能发起调用。它绕过了已观测的 PurposeModelProxy。现于共用模型授权及实际 HTTP 授权回调复查同一标记；Office 授权、Worker 启动和后续指令也复查。已在途动作按原有取消/清理退出，不自动重跑。
2. Office Evidence/Analysis 已拒绝，但返回说明的 transport Done 把交付显示为成功。现保留各层独立结果；明确终止后没有执行的层不适用，无虚构耗时、指标、产物。无法证明跳过时保持未记录/未确认。

| 事实 | 可以证明 | 不能推导 |
| --- | --- | --- |
| execution.tool outcome=ok | 这一次工具尝试返回成功 | 文件已核验、Evidence/Analysis 通过、最终交付成功 |
| Office 文件生成 | 生成了候选产物 | 内容和来源正确、可下载 |
| Evidence/Analysis 通过 | 对应边界核验通过 | ManagedSkillRun 最终状态已持久化 |
| 宏节点 delivery_ready | 该次宏链已有交付产物与引用 | ManagedSkillRun 后续授权复查/存储必定成功 |
| 聊天 OFFICE_TASK_ACCEPTED + Done | 任务受理回执已记录，关联 run ID | 后台任务已成功 |
| ManagedSkillRun succeeded + 已验证 artifact | 任务最终成功已持久化，并有独立授权下载入口 | 所有业务问题均已解决、完整副本公式已重算 |
| cancelling / 仅有开始登记 | 取消已请求或步骤开始曾被记录 | 仍在运行、已失败或实际已取消 |

成功请求日志保存后才发送 Done；最终写入失败、失败终态也无法保存时保留此前登记的终态待确认。已发送文字与已完成动作不能撤回。磁盘永久不可写时无法承诺在同一磁盘保存故障本身。历史没有记录的结果不补造。

## 实际版本与证据

本轮起始 HEAD `c9bc4377146f417715803001cfd493688850e9cf`，分支 `codex/enterprise-office-skills-v1`，包含大量既有未提交修改。HEAD 不是本轮完整运行包版本。
源文件起止指纹与并发漂移在 `logs/recording-closeout-20261024/baseline.json`、`final-baseline.json`；这些记录只证明磁盘快照，不声称是每个旧进程的完整加载指纹。

下表版本简称：

- **C**：已有共享普通聊天真实记录，release `rel-20260721-073257`；configuration `18c30b07…d452`。
- **K**：本轮独立 API 5520，真实认证/模型/检索/重排，SQLite backup 隔离副本，无迁移、无共享重启；同 release，配置与绑定版本以快照完整值为准。第一次在补丁前运行，随后只读重投影；第二次已加载修复，可直接看到后续阶段不适用。
- **O**：既有独立员工 API 5191 的真实任务；release 相同，configuration `555b895a…2e8`，GLM-5.1、固定 C36 镜像。不是当前共享进程验收。
- **T**：当前本地源码、真实编排/记录/核验边界与合成相邻替身，未调用真实模型；pytest XML 为执行证据。

| 场景 | 版本 / request 或 run | 证据类型 | 预期 / 实际 | 证据位置 | 剩余缺口 |
| --- | --- | --- | --- | --- | --- |
| 普通聊天关联复核 | C；request `9ebf9849-126b-491d-ab08-23c7d2e27c9d` | 复用真实服务，只读复核 | 主体/会话/请求一致，24 条去重步骤；执行/证据不适用，生成与服务端输出有终态 | `logs/required-recording-20261024/shared-runtime-result.json`；本轮 `retained-evidence.json` | 不代表所有业务路径 |
| 知识库制度问答 | K；request `d8e1cc79-476c-4552-8fc8-05e839305b65` | 本轮真实服务 | 预期成功或可解释拒绝；实际检索/重排执行完成，Evidence `GOAL_EVIDENCE_INSUFFICIENT`，覆盖 0/1，未进入 Analysis | 本轮 `kb-result.json`、`kb-logs`、`retained-evidence.json` | 成功问答尚未通过；原快照交付误标已由只读重投影纠正，原证据未覆盖 |
| 知识库制度问答第二次（K2，纠正原“指定标准问答”误写） | K；request `1877a88e-08dc-4af2-91a2-1d01564638f0` | 本轮真实服务 | 脚本实际仍发送同一制度报销问题，仅 kb_id 改为 null；实际 Evidence 拒绝，Analysis/Delivery 不适用 | 本轮 `verify_kb2.py`、`kb2-result.json`、`kb2-logs` | 不是标准文档验收；原始记录不改写 |
| 员工表格补列 | O；request `35e97763-97e1-4c57-965a-efba9ae4c471`；run `0fb81311-ebae-483e-add4-82fbd33b8372` | 复用真实服务，本轮零模型复核 | 主体/会话/trace/run 一致，五层引用/hash/revision 可读；run succeeded，保留部分完成；实际文件 SHA `70c9e3f7…8454` 与记录一致 | `docs/reports/skills-v1-synthetic/employee-browser-20261024`；本轮 `retained-evidence.json` | 仅此合成场景，非真实业务验收 |
| Office Evidence 拒绝 | T；request `request-1` / run `run-1`，以 testcase 区分 | 隔离真实核验，合成 DOCX 候选 | attempt=ok，但 invocation hash 不匹配，Evidence rejected，Analysis/Delivery 不适用，无文件交付 | `test_recording_closeout.py::test_office_attempt_artifact_and_layer_outcomes_are_independent[evidence]`；`tests-final.xml` | 非真实模型生成的拒绝样本 |
| Office Analysis 拒绝 | T；同上 `[analysis]` | 同上 | attempt=ok、候选文件存在，但独立读到未获支持内容，Analysis rejected、Delivery 不适用 | 同 testcase `[analysis]` | 非线上业务事实 |
| Office 回执 | T；request `request-1` / run `office-run` | 隔离记录入口 | Done 前保存回执，保留 office_run_id；交付为 limited/任务已受理 | `test_office_chat_receipt_retains_run_link_without_claiming_delivery` | 管理员 trial 入口没有接入 QueryLogStream，本轮未将其标为完整聊天诊断覆盖 |
| 工具故障/记录故障 | T；固定隔离 request | 复用测试 + 新接线测试 | 工具失败保留原结果；完成记录失败后不重跑 first、不调度 second；直接模型在预检/传输处均被阻断 | `tests-core.xml`、`tests-final.xml` | 未向真实供应商/业务工具注入磁盘故障 |
| Office 在途模型后记录失败 | T；现有 DSH 协议测试 `recording` 参数 | 隔离 Worker/模型 | 保留一次已完成模型调用，不发送后续工具指令、不启动第二次模型，容器清理确认 | `test_office_dsh_executor.py`；`tests-final.xml` | 不声称在途外部动作已回滚 |
| 取消、清理未确认、尾行损坏 | T | 复用真实入口所调用模块的隔离测试 | 未确认清理保持非终态；最终日志失败不发 Done；损坏尾行前记录可读且新写入被拒绝 | `tests-office.xml`、`tests-final.xml` | 未杀共享进程，不做破坏性磁盘演练 |
| copy.v1 真实 trial | run `5747c6e4-b992-49cc-9b12-c3257e8c0453`；trace `ae66bd08-d0de-49a2-a028-ad6df204ab97`；技能 hash `298423a7…246`；镜像 `3868f96e…7241` | 既有真实 trial 与下载复核 | run succeeded；完整副本 SHA `fa19344c…ccb9`，选区 SHA `490787ff…cee` | `phase3-copy-trial-downloads-20261024/verification.json` | 该运行未具有完整 trial 诊断锚点；不使用另一运行的 execution/Evidence 引用补齐 |
| copy.v1 固定 Worker | request `request-1` / run `run-1`；execution plan revision 2；镜像 `3868f96e…7241` | 独立真实固定 Worker，Agent 为确定性替身，0 模型调用 | agent→copy 两次 execution batch；Evidence revision 2；delivery_ready；产物 SHA `4b2d5e81…f611`、`f3238218…4b1` | `copy-r2-five-layer/normal.json`；本轮 `retained-evidence.json` | 只能证明该固定 Worker 的五层边界；不跨运行拼成真实 Agent 全链路成功；完整副本公式未重算 |
| structured_meeting.v1 | 已接入；request `c3dda9e4-c3b2-4125-a87d-c3cd292cb007` / run `0a14f339-99fa-4e52-85d9-0b5bcbf6c337` | 既有真实生成与隔离核验 | 实际供应商超时，run timed_out，清理确认，无最终文件/hash；核验拒绝由隔离测试覆盖 | `phase3-meeting-structured-20261024-v3/verification.json`；`tests-gap-fixed.xml` | 结构化会议成功生成、员工完整链路与对应最终产物追溯未通过 |

本轮目录为 `logs/recording-closeout-20261024/`；表中 Office 增量相对目录均位于 `docs/reports/skills-v1-synthetic/`。
`retained-evidence.json` 只保存 ID、版本/hash、状态、数量和白名单快照，没有新增检索正文、模型完整输入输出或完整工作簿采集。合成保留文件 hash 检查是本地只读验收，不使用诊断权限授予下载或外发。

## 回归、范围与生效

后端四批最终通过 81 / 111 / 93 / 142，按 classname/name 去重 **305 个用例**，包含冻结回归 **18 项**。最后一批覆盖最后一次生产代码修改。前端定向 **12 passed**，`vue-tsc -b` 与 Vite build 通过。证据为本轮 `tests-core.xml`、`tests-office.xml`、`tests-gap-fixed.xml`、`tests-final.xml`、`test-summary.json`。
最初基线因 Windows 过长临时路径造成 37 项文件发布失败；保留失败 XML，改用短临时路径后对应 Office 回归通过。初始真实缺陷的失败证据在 `tests-gap.xml`。没有把环境失败或未运行的入口算通过。

实际修改文件：

- 后端：`domain/observability/sink.py`、`application/model_request_runtime.py`、`office_skill_chat.py`、`query_log_stream.py`、`current_five_layer_runtime.py`、`operation_span_projection.py`、`infrastructure/office_dsh_executor.py`（均在 `apps/api/app`）。
- 后端测试：新增 `apps/api/app/tests/test_recording_closeout.py`，修改 `test_office_dsh_executor.py`。
- 前端及测试：`apps/web/src/modules/console/components/operations/OperationStageRail.vue` 与 `.test.ts`；`apps/web/src/components/dialogue/SkillRunPanel.vue` 与 `.test.ts`。
- 文档：本报告、既有强制记录 ADR、`docs/api/operation_snapshot_v1.md`、`docs/architecture/system_operating_guide.md`。验收辅助脚本与输出集中在本轮 logs 目录。

无新依赖、数据库迁移、SSE/DTO 字段、元数据白名单或开关。现有 `FF_V2_OPERATION_RECORDING_REQUIRED_V1=true`、`FF_V2_OBSERVABILITY=true`，本轮没有改变 `.env`。依赖既有身份/模型/来源权限。后端修改需要按原约束受控重启才能进入共享服务，本轮未重启、未提交/合并/发布、未操作共享技能或业务数据。关闭强制记录开关并重启恢复既有尽力记录；修复回退仅回退本轮补丁，保留其他会话修改与日志，不 reset/stash。

还有其他窗口修改路由、Office 排版与会议等文件，最终 baseline 保留这些漂移；不将它们归为本轮开发成果。没有开展无关全仓审计或全仓测试。

理解交接：本轮解决直接调用未被记录故障拦住、回执/拒绝说明被误认为交付成功的问题。负责人已确认记录范围与故障策略；独立区分 attempt、核验、任务终态的掌握情况尚未确认。下一步可用表中 Office 成功和拒绝两例，对照同一 request 的步骤与 run 最终状态解释差异。知识库成功答案及会议生成仍需另行针对现有 Evidence/供应商条件验收，不以本轮诊断通过替代。

2026-10-25 有限跟进：本报告保留该轮历史结论；K2 问题映射和 copy 跨运行证据拆分已纠正。新 trial 接线、旧请求实际 GET、后续会议部分交付证据及共享服务未加载确认分别见 [最新一页状态表](2026-10-25-recording-status.md)，不追写为旧运行当时已具备的能力。
