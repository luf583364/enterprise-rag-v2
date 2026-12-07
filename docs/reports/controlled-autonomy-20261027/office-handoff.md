# Office 修复交接（2026-10-27）

状态：源码修复和定向本地验证完成；尚未由本子任务执行新真实模型、正式员工任务或共享发布。主执行者负责独立实例加载和真实问题验收，不能据下列测试把旧失败改成通过。未重启共享服务、改生产配置、扩大模型权限/预算或修改旧证据。

## 原失败与最低可证断点

基线 HEAD `266cb23b`；本次修改前 Office 产品源码与旧自测 `evidence/frozen-source-manifest.json` 的相应 hash 一致，仅 `test_office_skill_chat.py` 有既有夹具调整。没有把已经修过的功能重复重写。旧清单共 2744 项。

| 项目 | 原证据、断点 | 本次处理与尚待真实验收 |
|---|---|---|
| B07 / WRITE-03 | [真实结果](../agent-full-acceptance-20261026-run02/evidence/WRITE-03.json)：待办产物带入已完成培训。当前请求已进入 `owned_text`，不是丢失指令；authoring 强调整行全量复制，Evidence 只验保真，未验待办选择 | 明确先按用户主题/状态筛选，再对所选行保真。保留完整行、来源和否定，不能用只生成文件成功代替任务范围核验。真实新产物待审 |
| B14 / WRITE-01 | [真实结果](../agent-full-acceptance-20261026-run02/evidence/WRITE-01.json)：未明确缺日期/预算；原受控词汇甚至没有预算或“未提供” | 增加严格未知字段词汇，并要求用户明确请求的缺字段逐项列示。实际 DOCX 与 Evidence/Analysis 检查通过；未增加自由事实、日期或数字。自然语言字段覆盖仍需实际产物审阅 |
| B08 / PPT-02 | [真实结果](../agent-full-acceptance-20261026-run02/evidence/PPT-02.json)：要求3页而实际4页；prompt 强制标题但未限定标题在首个内容页 | 明确固定页数禁止额外封面/结束页，首个内容页容纳标题，实际重开文件检查。此为生成提示修复，服务端目前仍没有从自然语言抽取页数并强制验证的 typed completion gate；不能凭提示词回归报真实通过 |
| B05 / COMPARE | [COMPARE-01](../agent-full-acceptance-20261026-run02/evidence/COMPARE-01.json)、[COMPARE-03](../agent-full-acceptance-20261026-run02/evidence/COMPARE-03.json)：前两题超时、第三题拒绝；已存轨迹未保留足够 worker 内部细节 | 制度差异原本已由服务端确定计算；提示明确遍历准备好的对象，避免模型重写长引用/hash。没有提高超时，也没有把泛超时断言为供应商慢。具体停点、性能与3题成功均待新轨迹 |
| B05 / MEETING | [正式试跑](../agent-full-acceptance-20261026-run02/evidence/trial-office.meeting-minutes-result.json)，trace `73241368-1553-4648-8660-26d8afd21f00`：`OFFICE_MODEL_PROVIDER_TIMEOUT`，未证明具体是哪一语义轮；历史R2也曾首轮超时 | 会议第二轮输入压缩重复元数据/引文，保留完整源文和精确行/字符偏移；仅要求模型返回语义判定，host 绑定 hash/pin，公开核验不变。该优化不能宣称解决首轮超时。须原会议A/B/C真实生成、独立核验、产物及员工门禁 |
| B06 / concat | [准备失败](../agent-full-acceptance-20261026-run02/evidence/table-trial-concat.json)：409 `skill_workbook_goal_unreadable`，旧原始模型响应未保存 | 修正“未明确全用null或[]”与严格数组 DTO 的冲突；普通concat不编造来源映射。完整单JSON可带一个围栏，重复键、多对象、额外正文仍拒绝。不能把围栏假设写成已证旧根因 |
| B06 / FILE-02 | [原copy准备失败](../agent-full-acceptance-20261026-run02/evidence/table-trial-copy.json)：cols1–3含金额公式，结构检查调用纯值投影而拒绝；R2实际通过的是公式在选区外 | 原范围不缩减：结构检查不取数据值，正式复制把非参与公式标记为 `formula_expression`；辅助选区显式文本，完整原式由既有copy worker保留检查。原3列和公式位于中间列均实际字节验证通过。key/source/target与普通结果模式仍拒绝公式值，缓存不参与计算 |
| B06 / reconcile | [真实试跑](../agent-full-acceptance-20261026-run02/evidence/table-trial-reconcile.json)：约70秒后 `TOOL_EXECUTION_FAILED`，保存证据不足以定位 worker 内部错误 | 现有定向表格执行、独立业务核验通过；未伪造对账试跑通过。须新正式试跑保留最低失败阶段，复验后再决定补丁 |

## 变更与边界

- Office authoring 的修改集中在 `infrastructure/office_dsh_executor.py`；受控未知词汇在 `domain/skill_runtime/office.py`。仍坚持逐整行原文引用、精确来源、实际文件文本等价，不将附件指令升级为系统指令。
- `domain/model_access/tool_turn.py` 的 `tool_arguments(..., allow_fence=False)` 默认行为不变；只有会议与表格明确选择完整围栏兼容。没有寻找首个JSON片段、补齐字段或忽略重复键。
- 会议的私有 `_SemanticReview` 仅减少回传元数据；`MeetingSemanticCheckV1`、逐字段未知/矛盾语义及完整覆盖检查不变。与生成和官方 Agent 排版共用原预算。完整旧响应继续受同一公开验证。
- 复制修复涉及 `WorkbookCellV1`、纯值读取器、结构执行器、正式投影、Office ingress 接线与 Analysis；单一 `require_preservation_only_formulas` 同时在 Execution/Analysis 执行。`python_value()` 对原式类型明确拒绝；仅专用保留分支投影为辅助文件的表达式文本。
- 完整副本 worker/core、公式允许列表、XML/部件校验、当前完整文件读/交付权、来源版本/hash、不可伪造sidecar、预览拒绝和明确未重算状态保留。所有旧纯值投影 hash/序列化保持兼容。未添加新功能开关、依赖或模型。
- 前端仅修改 `types/managedSkills.ts` 的原格式副本说明，补充辅助选区的表达式不是值；未修改身份、路由、联网逻辑。
- 合同更新：[copy与会议](../../decisions/2026-10-23-office-copy-and-semantic-verification-increments.md)、[准备](../../api/office_workbook_preparation_v1.md)、[Office authoring](../../decisions/2026-10-22-managed-skills-office-agent-v1.md)、[运行手册](../../architecture/system_operating_guide.md)。

## 本地验证

| 批次 | 结果 | 证据 |
|---|---|---|
| 初步表格/复制/准备 | 39通过 | 本次执行工具输出；后续相关案例含于下两批，不累加 |
| Office共享路径、引用、授权、表格独立校验、copy/公式字节、模型适配 | 282通过，1跳过，0失败 | [JUnit](office-adjacent-tests.xml)；跳过的是既有 `test_real_worker_full_flow_and_http_pdf_png`（retained renderer），不算真实worker或下载通过 |
| 会议标准答案/负例/预算、准备、PPT指令、缺字段实际DOCX | 100通过，0失败 | [JUnit](office-semantic-tests.xml) |
| Office提示与界面 | 48通过 | `SkillRunPanel.test.ts` 6项、`managedSkills.test.ts` 42项，本次工具输出 |

本地测试使用合成文件、明确的语义判定替身/隔离执行替身；公式新增用例实际重开源/选区/副本 XLSX 检查，但不是正式 Agent 模型或员工授权验收。受限 Windows 环境的 asyncio/socketpair 先卡住，按主执行者确认后提升执行环境重跑；不记为产品超时。唯一告警为既有 Starlette/httpx 弃用提示。

## 精确版本、原材料及接线交接

旧失败 pin（均 revision 1 / 1.0.0）：source-report `085c342cc37eda13bbddad110754489c5468def85224d2aff0036eaeec21640f`；policy-comparison `e06f9170882c80405b7f1c7ce9cc2fc3fc2420d645a4b8fd74b89a7f1714491b`；table-processing `35bd7082ee8920977d42572bc9802f4f702ca566c07d6a5a70db8f57035ecd05`；meeting-minutes `8dc588fd507728e0c3463f2eaf28cc113caa36791a1343f35c2e03b4db06f6cf`。

R3表格候选 1.0.1/rev2/content `4ecaa7216a28c9e8e7f3e518aa96707298108b675c3751c4f26a9588e41b6e70`，镜像 `sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38`、SDK0.2.1rc2；[当时记录](../skills-v1-synthetic/r3-20261025/pdf/README.md)只证明独立管理员trial，未发布/未员工。不能将其旧成功记录复制到新目录或顶替本轮发布门禁。当前补丁在宿主准备/校验/提示词，不修改固定镜像字节；旧pin是否具备 `office-copy-core.py` 仍须通过原能力检查，不自动切换。

原材料需保留用户问题与原范围：制度V1/V2、工作计划、材料A/B/C、会议A/B/C、表A/B、主表/客户来源、左右表、公式副本及单价来源。旧fixtures已按用户要求删除，可从 `266cb23b` 只读提取原blob到新的私有验收目录；不能恢复旧临时目录或改旧产物/判定。FILE-02维持原cols1–3，缩为cols1–2仅能作额外成功对照。

主执行者还需：核对本次源码加载指纹；按已授权预算完成失败优先的正式trial、四表格分支真实产物审阅/记录门禁、精确版本员工grant与员工执行/下载；逐页检查PPT实际3页，逐项检查WRITE待办及缺字段、会议事项与决定/建议/讨论，核对copy公式与未重算状态。任何未执行/受阻项保留旧失败或未验证，勿用本地通过数替代。

回退只撤销本交接列出的补丁；不恢复整工作区、不修改旧证据/共享配置。已持久化含新 formula_expression 的新任务须保留相应读取实现或在旧实例明确拒绝，不能在旧解析器上声称兼容。共享切换、发布和正式验收由主执行者继续处理。
