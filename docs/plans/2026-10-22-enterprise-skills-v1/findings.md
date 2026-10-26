# 基线与差距（持续更新）


## 2026-10-23 表格三操作独立实现与核验

业务合同按负责人完整回复更新，不再沿用“两文件/重复键整批失败”。新增Execution内部 office_table_operations / office_table_files，未接运行入口；合并、精确键补列、对账保留matches/changes/issues，源码候选unverified。安全复查修复重复键N×M复制（源冲突组一次保存）、类型漂移未拦截、输出前内存预算和补列来源说明。48项表格及复用Office产物安全测试通过，Ruff F通过；共享快照模块编辑期语法错误曾阻止setup，未覆盖该文件，恢复后重跑通过。

真实文件证据：docs/reports/skills-v1-synthetic/table-candidate-20261023-final/verification.json。5基准+4来源合并9行，补列保持5行与顺序；2匹配/1源重复冲突/1未匹配/1空键，原始hash不变。实际XLSX重开及固定c36d镜像PDF转换成功，模型0次，容器清理。v1试验空字符串断言不符合XLSX空单元格表示，已修正；v3完整文件超4页服务图片预览失败保留，v5不提高页限，交付完整PDF并单独作视觉检查。

明确未完成：CSV聊天上传链路、冻结表格计划/澄清、选区投影逐轮出网授权、Worker接线、表格Evidence/Analysis/下载、B模式公式样式保留以及真实Agent表格闭环。具体DTO/模块/开关/回退草案写入ADR第10节，已单独请求负责人审查；本次业务确认不作为该未展示跨层接线批准。新helper没有配置或入口，不能宣称上线能力；未来开关按仓库规范完整配置。既有两个Office开关和默认镜像未改动。

理解收尾：本次解决精确类型/重复键与文件写出损失的可验证问题；尚未确认负责人能独立判断匹配与冲突结果。仍依赖AI的点是跨层证据字段核对，下一步用原始单元格与输出变更清单逐项复核。

前部保留初查时点的发现；当前运行结果以本文末尾及同目录 `progress.md`、`task_plan.md` 为准。

## 已核验

- 分支 `feature/chat-screenshot`，HEAD `e1b61af64baaaba9335bf71750bb554c5d9393e9`。
- 本机 Windows 11 x64，系统 Python 3.12.8（E:/python3.12.8/python.exe）；项目另有 apps/api/.venv，待核对使用版本。
- 后端 pyproject 采用 setuptools/Python>=3.11、FastAPI、Pydantic、SQLAlchemy/Alembic。已依赖 python-docx/openpyxl/PyMuPDF/Playwright，可用于独立产物检查。
- 已存在 docs/api/enterprise_skill_runtime_v1.md、enterprise_skill_ingress_v1.md、chat_skill_shortcuts_v1.md 和相应 domain/skill_runtime、api/skill_catalog、应用编译/目录模块；不能从零重建。
- 实际聊天入口 DialogueView.vue 已读取技能列表，DialogueComposer.vue 已有严格起始 `/` 匹配、搜索、键盘/输入法相关控制；是否只是提示词快捷入口待追踪。
- 五层 ADR 仍为当前主链权威。此次用户已明确各层职责，不得让办公 SDK 跨越授权或证据门禁。

## DSH 官方资料初查（不等于安装验证）

- PyPI JSON 实际核对：SDK/runtime 均为 `0.2.1rc2`（预发布，上传 2026-10-17）；SDK Python>=3.10，依赖 pydantic>=2.12,<3。Windows wheel 大小 83,860,784 bytes，SHA256 `d38c18f5117859feedaaa791a0eea37b8644bc187118e7e6f3afa231a5381cb7`。
- 项目 .venv 实测 Python3.12.8、pydantic2.13.4、FastAPI0.138.1；为避免影响运行服务，SDK 先装到 apps/api/.venv-dsh。
- `GET /api/admin/skill-catalog` 只有固定只读目录；`GET /api/chat/skills` 仅发布 knowledge.answer-policy 的提示词快捷入口。它检查现有用户/知识库权限，但不执行技能或管理动态版本。
- `inspect_skill_package()` 已检查路径/链接、文件数/大小、YAML 重复键/别名、资源hash并保留许可；scripts 标记 needs_adapter，导入不执行。复用此检查器。
- `PublishedSkillCatalogProvider` 已有不可变hash闭包、active/revoked回调和精确版本检查；未见动态存储/发布/授权管理API，需补持久化控制面。
- PWF 通用 resolver 对 docs/plans 根未返回结果；依仓库要求将计划显式固定在本目录，不使用其他任务的 .planning 默认指针。

- PyPI README 描述 SDK 精确依赖同版本 runtime wheel；平台列出 Windows x64。
- 办公转换/重算/预览为独立 API；authoring 和 Office 两类资源需显式预下载，启动不自动下载。
- 完整 sdk profile 支持 Office provider，sdk-minimal 不包含该 provider。
- 显式 DSH_HOME 必需；默认技能加载优先级允许项目/用户技能覆盖官方同名技能，需要在实际 profile 中关闭这些 provider。
- 实际发行版本、hash、运行包/资源匹配及批准模型兼容性尚待安装核验。

参考：官方 [SDK](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk/README.md)、[Runtime](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk-runtime/README.md)、[PyPI SDK 元数据](https://pypi.org/pypi/deepseek-harness-sdk/json)。

## 受控 Agent 接线复核

- 正式实现复用 CurrentFiveLayerRuntime/PlanExecutor 与现有审批模型；没有复制上游执行循环。官方SDK run只存在容器worker，不在宿主回退运行。
- 官方配置dump实际通过：100个插件ID与允许集合逐项对齐；默认技能扫描关闭。该证据不是Agent实跑或网络阻断证明。
- 已发布大上下文GLM允许输出高于Worker安全上限，原metadata直接转发会被Worker拒绝；现统一取模型/绑定/上下文/32768较小值。普通generate/stream不改变。
- `docker run`在创建阶段取消，先查无容器再kill客户端可能留迟到容器；改为create确认后start，取消创建期间等待创建结束再清理。派生容器不在未完成主任务列表，另按部署范围标签恢复回收，不删除无关容器。
- 旧技能版本不能比较当前候选资源集后失效，必须按该版本记录的镜像digest重新解析。运行中任务保留原pin/publication provenance；当前停用/撤权仍可立即阻断后续调用和下载。
- 严格摘录与文本diff验证是当前内容能力边界，不能支持任意自由改写。历史verified分析不代表其原始资料可以出网；自定义技能包的私有说明同样不能按公开wrapper放行。
- Docker Linux引擎2026-10-22恢复，但首个正式构建遇Docker Hub鉴权网络超时；在可信本地缓存或官方源核对后继续，不使用未知镜像或裸跑替代验收。
- 镜像 health 只能证明 SDK 与资源可读，不能证明 runtime 原生模块可以启动；实际 initialize 已捕获原生绑定错误，须修复后重新跑 Agent。
- Docker --rm 的自动删除与宿主检查有正常竞态。不能把任意 inspect/rm 失败当作成功；必须成功向 daemon 精确查询无对应容器，网络/daemon 不可用仍不能宣称已停止。

## 2026-10-23 真实运行发现

- Docker/官方 SDK 原生启动问题已解决。候选 `641e4ac7…` 已实际完成批准 GLM 的 DOCX/PPTX 和制度对比内容验证与授权下载；固定 Office 操作仍与真实 Agent 证据分开保存。
- 完整原文必须服务端物化供脚本读取。仅让模型手抄 hash、locator 或按句重建原文，曾被 Evidence 的摘要/整行引用检查拒绝。128KiB 分片拼接保留原始字节，独立门禁未放宽。
- 模型使用许可、附件当前可读性、原件出网许可相互独立。合成制度对比在补齐正式附件 catalog 和出网 grant 前均被拒绝，管理员身份没有绕过这些检查。
- 附件授权集合规范化不能改变制度一/二顺序；解析 manifest 摘要必须与解析文本摘要比较，不能与 DOCX 等原件 bytes 摘要混用。两处共享修复已通过逆序双附件及篡改拒绝回归。
- 真实运行中撤权已经验证：SDK 已启动但尚未调用模型，当前技能授权撤销后任务失败、无产物且容器清理确认。后续完整 API 取消、独立进程异常重启清理和代理拒绝矩阵已有实测记录，详见 progress.md；不等于业务断点续跑或语义 DLP 验收。
- V1 字节/整行摘录核验不覆盖摘要语义完整性；早期会议 DOCX 存在空分区、已知负责人标未知的质量问题，提示修正后的复测单独记录。历史分析及私有导入包仍缺完整来源出网策略，失败关闭；不因模型可调用而放行。

## 2026-10-23 办公能力盘点

- 详细场景、源码依据和验收标准见[能力缺口矩阵](capability_gap_matrix.md)。当前主要共同缺口是原始文件进入隔离任务、明确的编辑/映射规则、实际文件的操作级独立核验，以及版本化产物接续。
- 当前 Office 输入物化只传递解析文本；读取原件核对 hash 不等于把原始工作簿交给 Agent。聊天上传暂未包含 PPTX/CSV；PPTX 生成通过不代表已有 PPTX 编辑入口。
- Office 任务内部已有官方多工具循环，但主链 Office 适配仍为单能力节点。后续多阶段任务应复用已有 PlanExecutor，不新增另一套编排或 DSH 长期记忆。
- 建议第一条新增验收是合成 A.xlsx→B.xlsx：按明确键和列映射更新目标副本，独立检查修改与未修改区域、公式及异常行。建议不自动等于范围批准或阶段推进。

## 当前基线复核与本轮修复（2026-10-23）

- 当前运行库技能/版本/授权/任务均为空；旧隔离库中的成功证据不会自动出现在当前管理页。Docker恢复只恢复运行依赖，不自动登记、试跑、发布或授予员工权限。
- 四个已复现模式：UTF-16 XML绕过字节DOCTYPE扫描；无缓存XLSX公式未检查；slash菜单关闭后仍拦截文本提交；Office存在附件时丢掉当前操作文字。修复沿各自共享调用点实施，当前测试及范围见progress和三个审计文档。
- 指令保留复用既有owned_text，按当前身份/会话/消息摘要绑定，不复制指令正文到另一字段。制度对比优先选择附件对，不能将指令凑成第二份制度；旧无附件内部两文本合同保留。
- 最新实际Agent失败原因是16轮模型调用上限，不是Docker启动失败；不应无差别提高预算。todo_write三轮可作为缩减非必要工具的证据，需候选profile实测证明可移除。
- 原件进入Worker、自由编辑/跨表格操作、版本接续和历史来源外发仍为独立缺口；本轮指令修复、固定转换和组件浏览器测试不能冒充这些能力完成。

- 当前资料报告实际失败已定位为候选声明遗漏文档标题：文件比blocks多“资料报告”4字。标题也必须纳入实际内容覆盖；不能因为正文事实正确就放行额外可见文本。生成端现把任务标签与已允许文档标题分开，原核验不变。
- 跨工作簿contract提案已被负责人要求调整范围，尚未批准实现，待具体修改方向；不把一般一期授权理解为已接受此次新增的单元格合同细节。

## 2026-10-23 资料报告真实闭环与表格范围确认

资料报告真实证据：`docs/reports/skills-v1-synthetic/phase1-20261023-source-report-heading/verification.json`。官方 DeepSeekHarness.run，候选镜像 c36dac09，既有批准 GLM-5.1；管理员9轮、员工9轮，实际 DOCX/PDF/PNG 下载200，跨用户/跨会话/撤权9项404，历史重开成功，容器清理。人工查看PNG确认12/10/2和单位正确、未印入操作指令。前两次正文覆盖失败保留，修复 task_label/document_heading 分工后通过；严格实际字节核验未放宽。合成独立库，不是线上发布、真实业务或完整浏览器到后端验收。

负责人已详细确认表格三操作及默认规则，合同改为 BUSINESS_SCOPE_CONFIRMED / INTEGRATION_CONTRACT_PENDING。旧两文件/重复即整批拒绝范围被替代。新跨层精确DTO仍未批准；先做Execution纯变换及真实合成文件检查。XlsxParser/manifest为检索字符串投影，不可作为精确编辑输入；CSV共享上传校验影响知识库，不能只改一处。未新增权限、模型、外部操作或运行配置。
# 2026-10-24 新增回归案例：多来源同目标列

`test_actual_xlsx_multisource_keeps_frozen_keys_and_intermediate_number_formats` 曾将两个来源写入同一amount列，并按inputs顺序接受末次值9.25。计划没有来源优先级合同，不能以数组顺序决定冲突值。现OfficeWorkbookPlanV1对enrich重复目标列预检拒绝，UI给出明确建议；不同来源补充不同目标列仍通过。新增append/fill_empty/overwrite三模式拒绝用例，原冻结键与格式测试改为不同目标列，53项实际文件/核验回归通过；concat同名列对齐不受影响。
