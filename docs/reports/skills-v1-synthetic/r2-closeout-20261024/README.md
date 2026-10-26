# Office Skills R2：证据与受控收口

状态：部分能力已验证，一期尚未完成。基于已批准integration.v1 / copy.v1 R2 / structured_meeting.v1 R2，没有新权限、模型用途、计算范围或跨层合同。真实业务仍暂停；共享实例和生产技能未切换。

本轮最终相关源码摘要为`source-provenance-final.json`，较`source-provenance.json`无相关源码漂移；工作区仍有未提交且含其他任务的变更，未提交、未推送。该清单不冒充全仓不可变发布包或共享已加载源码。

## 证据层级

| 层级 | 本轮结论 | 证据 |
| --- | --- | --- |
| 已实现 | 会议严格JSON包装兼容、独立核验函数复用；副本派生身份防绕过；历史与管理员未重算/部分完成说明；参数可访问名称；验收观测与恢复修正 | 当前工作区、source-provenance.json相关34文件、worktree-status.txt；不代表提交或发布 |
| 自动化测试 | 最终会议/DSH执行/预算取消/正反例/探针/表格fixture 127通过；下载/前端其他受影响测试见cache-delivery.md及copy-browser/README.md | 各批有交集，不相加；Ruff F和相关diff检查通过 |
| 独立实例加载 | B正式5191/5192员工任务与恢复实际通过；另有每次新CLI真实运行 | copy-browser/runtime-state.json；meeting-after-json-fix含启动时源码摘要。常驻B API早于最后会议补丁，不宣称全部加载 |
| 真实模型通过 | B员工API；多来源员工；对账管理员/员工（含明确匹配、值差异）；会议独立核验5正5负50字段一致 | copy-employee-transport、multi-employee-transport、reconcile-mixed、meeting-semantic-format/offline-replay.json |
| 员工流程通过 | B完整副本正式登录→上传→选参→Agent→部分完成→双文件/选区PNG→刷新历史；原单来源CSV/XLSX浏览器证据继续有效 | copy-browser；旧employee-browser-20261024。其他员工后端与页面复查分别记录，不冒充完整端到端 |
| 共享实例验证 | 本轮只有只读状态核查，无共享业务验收；5100实际OpenAPI仍缺历史字段 | runtime-state.json、copy-browser/runtime-state.json、rollout.md |
| 未完成/受阻 | 会议生成首轮等待响应头60秒超时、无最终文件；PDF异常页裁切；其余十入口业务缺口；共享维护/发布门禁 | timeout-analysis.md、pdf-diagnosis/findings.md、capability_gap_matrix.md、rollout.md |

## 真实任务与可交付范围

- B员工API `82d65048-6703-44e4-bf5b-4b1282e52bf9`：完整副本/选区下载，当前权限及原件版本拒绝，历史恢复通过；B浏览器`a71bef1e-c594-4231-bbbb-8b8747d2690a`单独通过正式界面路径。2基准+1来源→2结果，1修改格、1未匹配，不丢基准行。
- 多来源员工`1cab79a2-5444-4e09-b90e-5a348250d1c2`：14输入→6基准结果、5匹配关系/5修改格/9异常；复验`multi-downloads-v2`模型0次，XLSX/PNG200，漂移/跨会话/跨用户/撤权404，恢复原件后200同hash。PDF409，不能标所有格式通过。
- 原对账`846f4d03-22d1-48e9-a7c0-963fb93f85e8`异常样本通过后，发现其0可靠匹配不能覆盖正例，保留原样本并新增`reconcile_mixed`。员工`5883cc94-8da1-4f4a-aadc-b050935316c0`：8+8→8，2可靠匹配（一个相等、一个值不同），10异常；XLSX/PNG、历史、版本/权限拒绝通过，PDF409。
- 会议真实独立核验request`1305284b-0e08-4dd8-bc60-9c8745beceaa`响应完整保存并与输入、candidate/source hash绑定。真实模型判定5正例entail、5负例contradict，与50字段标准答案一致；不属于模型生成候选或最终文件验收。最后完整生成task`c0ca814d-8330-41bb-a875-64b2205db229`仍timed_out、清理已确认，不能降级为成功或没有事项。

对账“changed_count=0”表示没有写业务单元格，不代表无差异；实际差异保存在异常页并追溯双方记录。多来源matched_count是匹配关系数，不是去重基准行数；unresolved_count是问题数，不是失败行数。页面明确这些口径。

最后零模型页面补验见[multi-history-browser](multi-history-browser/README.md)及[reconcile-history-browser](reconcile-history-browser/README.md)：原成功任务在独立一致性快照中保留owner/run/source身份，通过现有身份机制设置合成登录密码；先实际验证撤权404和页面拒绝，再仅快照恢复原USERgrant，正式历史页面/部分完成/XLSX/PNG/刷新通过，文件hash与原任务相同、任务数不增。没有新模型或外发grant。旧fixture会话availability409仍在，新上传提交全链不以历史复验代替。对账10个独立问题有13条来源明细，口径分别核对。

完整副本缓存样本范围：本轮浏览器XLSX的C2实际为`<f>B2*2</f><v/>`，原缓存为空并保持，没有计算出24，也没有实际清缓存；运行`cache_state=invalidated`只表示计算结果不可据此确认。一般旧非空缓存的规则由既有合同/差分测试约束，本浏览器样本不扩大为所有缓存形态都实测。

## 源码变更与既有证据有效性

旧r2-code-state快照与本轮相关摘要有8个已记录文件变化，详见source-provenance.json；其余本轮新增纳入摘要的文件没有旧摘要，不猜测是否改变。

| 修改范围 | 受影响证明 / 复测 | 保留而无需重跑的证明 |
| --- | --- | --- |
| managed_skill_run_service + office_skill_delivery | 原格式/派生权限、改名/别名、实际下载、漂移/撤权、历史；本轮真实零模型与定向回归 | 业务表格算法及既有原文件hash；没有重算或重生成 |
| office_dsh_executor会议分支 + office_meeting_execution | 严格解析、共享预算/取消、模型核验实际响应离线重放、一次完整生成（超时） | 表格非会议分支不改变；新对账及B实际运行亦保留 |
| SkillRunPanel/ManagedSkillsPage/WorkbookPlanEditor | 前端单测/类型检查，B真实页面当前及历史说明 | 已完成任务内容核验与源版本不因文案变化作废 |
| 验收脚本/固定合成fixture | 探针2项、表格4种fixture、会议案例完整性；实际恢复/对账新正例 | 原对账fixture未覆盖，旧失败与成功证据均保留；probe改动不宣称生产功能变化 |

新解析只改变单一完整包装的接受，不改变强类型字段、来源hash或语义阈值；旧语义规则测试仍适用，受影响边界已重跑。未新增配置开关；现有开关默认/example false、本地env/local YAML true。当前磁盘配置不是共享进程环境证明，发布版本也不是所有入口可用的证明。

## 剩余最小任务与交接

1. 会议生成等待：取得提供方/网关分阶段证据或明确的新实施依据后再实验；不增加预算、不继续同失败重试。完整最终文件及员工会议流程仍需真验。
2. PDF派生布局：在受控派生工作副本修复异常页裁切，保持原件、值、类型、公式及严格全内容检查，再实际视觉/下载验收；本轮保持拒绝，不掩盖缺字。
3. 表格页面：多来源/对账的零模型正式历史/文件核对已经完成，见multi-history-browser及reconcile-history-browser；不再作为待办。2026-10-24后续新上传提交流程也已分别完成，新增员工run为60337d10与6f062cf4，详见`../r2-targeted-20261024/employee/README.md`。各格式交付尤其PDF按新报告单独验收，不从XLSX/PNG通过推断。
4. 其他入口：资料阅读/字段提取的代表性标准答案、多页PPT布局/源数、复杂文档与批量等仍按十入口表。自由改写/自由报告摘要、新计算、历史分析外发需其具体合同或许可，不从R2扩大解释。
5. 共享：后续完整目标与兼容降级回退已冻结并完成最终启动演练，见`../r2-targeted-20261024/release/README.md`。共享旧进程完整已加载源码仍不可精确还原；真正剩余为可靠暂停/全路径排空、维护前重新核对与授权。外部后来更换了共享PID，Office代理没有操作共享重启、DB变更或生产发布，真实业务仍暂停。

本轮解决的是证据混用、真实解析误拒、权限/缓存提示遗漏与超时位置不清。负责人能否独立判断尚未确认；建议后续用同一run的候选hash、下载hash与页面限制解释“部分完成”和“未重算”的不同含义，不把理解检查设成开发门槛。
