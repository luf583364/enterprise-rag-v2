# 企业办公 Skills 输入与产物边界审计（2026-10-23）

范围：当前 managed skills ZIP/GitHub 导入、元数据、版本发布授权、下载及 Worker 文件输出。基于当前代码和本次测试，不沿用旧测试数量。未调用云模型、未修改配置/迁移/共享服务；没有真实业务材料。修复基线为 `c9bc4377`。

## 本次确认并修复

### SA-01：候选 XLSX 的危险公式未在共同产物检查入口拒绝

- 复现：内存生成工作簿，A1 为普通授权文本，B1 分别为 WEBSERVICE、HYPERLINK、DDE、外部工作簿引用。`inspect_office_bytes` 原实现全部接受；`data_only=True` 下无缓存公式没有出现在抽取文本中。
- 根因：已有公式 allowlist 仅在 `office_document_executor._validate_operation_input` 的转换/重算入口执行；`OfficeArtifactStore.stage` 和原件交付路径未共享它。内容文本验证不能代替公式安全检查。
- 修复：原 allowlist/字符限制原样移入 `office_artifacts.inspect_office_bytes`，在解析实际 OOXML 时检查公式；删除原处重复规则，并保留 operation 入口的 `OfficeDocumentError("office_formula_not_allowed")` 错误语义。正常 SUM 及已有缓存值抽取回归通过。没有扩展支持公式集，没有把缓存值当成重新计算证明。
- 调用面：DSH executor → `OfficeArtifactStore.stage`；确定性 executor → 同一 stage；`office_skill_delivery.derive_office_artifact` 原件检查；`office_document_executor._validate_operation_input` 原生工具前检查；探针脚本的 PPTX 检查。`ManagedSkillRunService.download` 在 hash/size 校验后使用已存 media_type 精确匹配格式并复用检查，覆盖历史入库原件；格式不由扩展名推断，保留前后权限和源绑定复检。没有改动 store.read 或内容 DTO 合同。
- 证据强度：已证明候选文件过滤绕过，未运行公式，不声称已发生网络外传或命令执行；Excel 客户端行为取决于其安全策略。

### SA-02：UTF-16 XML 可绕过 DTD/实体字节串过滤

- 复现：合成 DOCX 的 XML part 使用 UTF-16（含 BOM、LE、BE）并声明内部实体；原检查接受并展开实体。UTF-8 负例按预期被拒绝。
- 根因：原 `b"<!DOCTYPE" / b"<!ENTITY"` 检查与 XML parser 的编码理解不一致。
- 修复：使用标准库 `ElementTree.XMLParser` 的 TreeBuilder `doctype` 回调拒绝 DTD，在实体解析之前生效；不新增依赖。当前虚拟环境没有 defusedxml。非 DTD UTF-16 XML 仍可解析。
- 调用面：`office_artifacts._xml` 解析所有 Office XML/relationships；确定性操作前复检也复用它。
- 证据强度：已证明禁止实体声明的边界绕过；未证明任意文件读取、外部实体访问或资源耗尽，因此不将其标注为这些漏洞。

## 其他边界核对结果

| 边界 | 当前代码依据 | 本次结论 |
| --- | --- | --- |
| ZIP 路径/链接/体积 | `managed_skill_import` 检查原始与归一化路径、Windows 特殊路径、case collision、symlink/特殊类型、加密、条目及展开大小 | 相关本地测试通过；未执行完整模糊测试 |
| 元数据 | `skill_package_inspection` 使用 SafeLoader、重复键/非字符串键拒绝、alias 拒绝、字段类型和大小限制 | 当前负例测试通过；不执行上传脚本 |
| GitHub 来源 | 固定 api.github.com policy、resolve ref 到 commit、后续按 hash 获取 tree/blob、校验 Git blob SHA1、重新授权、HTTP 非 200 拒绝而不跟随 redirect | 源码核对及本地替身 HTTP 单测通过；未做真实 GitHub 请求，不计真实联网通过 |
| 同名/精确版本/发布 | store 不可变 revision + CAS；发布核对成功 trial 的精确 pin；升级不改已启动任务 pin | 当前 catalog 17 项单测通过 |
| 当前权限下载 | `ManagedSkillRunService.download` 前后 owned_run/source 校验；成功状态、artifact id、hash/size、actor/run 作用域；派生文件同样复查 | 当前 runs/delivery 单测通过，新增直接写入历史合成文件的测试覆盖安全 SUM 允许、WEBSERVICE 拒绝；未新跑真实 API/Agent 全链 |
| Worker 输出路径 | `read_output` resolve 后限制 task root，O_NOFOLLOW、fstat 普通文件、限长读取 | 源码核对；未新跑真实容器竞态/跨任务测试，不声称完备证明 |

## 本次验证记录

PowerShell 子进程仅将 TEMP/TMP 指向仓库 `apps/api`，避免默认 sandbox 临时目录不可写；未修改 `.env` 或系统级环境。以下 pytest 均使用 `apps/api/.venv/Scripts/python.exe`，工作目录 `apps/api`。

1. 修复前新增回归：`pytest app/tests/test_office_artifacts.py -k 'encoding or unsafe_uncached or safe_formula' -o addopts='' -q` → **7 failed / 2 passed / 7 deselected**，证明两个缺陷。
2. 修复后：`pytest app/tests/test_office_artifacts.py app/tests/test_office_document_executor.py -k 'not staged and (office_artifacts or operation_formula_gate)' -o addopts='' -q` → **17 passed / 13 deselected**。
3. 导入/解析回归：`pytest app/tests/test_managed_skill_import.py app/tests/test_skill_package_inspection.py app/tests/test_office_artifacts.py -k 'not github and not staged' -o addopts='' -q` → **51 passed / 1 skipped / 7 deselected**。与第 2 组重叠，不相加。
4. `pytest app/tests/test_managed_skill_catalog.py -o addopts='' -q` → **17 passed**。
5. 历史原件下载修复前：`pytest app/tests/test_managed_skill_runs.py -k historical_workbook -o addopts='' -q --basetemp ../../.p/sa1` → **1 failed / 1 passed / 22 deselected**。
6. 修复后完整相关集合（host 环境运行，短独立临时目录）：`pytest app/tests/test_managed_skill_import.py app/tests/test_skill_package_inspection.py app/tests/test_managed_skill_catalog.py app/tests/test_managed_skill_runs.py app/tests/test_office_artifacts.py app/tests/test_office_skill_delivery.py app/tests/test_office_document_executor.py -o addopts='' -q --disable-warnings --maxfail=1 --basetemp E:/TraeWorkStation/enterprise-rag-v2/.p/sa2` → **117 passed / 1 skipped，40.72s**。含真实本地 Office CLI 转换/重算测试；不含真实 Agent 或业务数据。
7. Ruff 检查本次 6 个 Python 文件 → **All checks passed**；`git diff --check` 无空白错误。

环境过程：初次默认 sandbox TEMP 写入失败，另有异步用例未完成，已终止本次启动的两个测试会话。host 重试遇到既有默认 pytest 目录 ACL，再因仓库内过长 GUID 临时路径触发 Windows `os.link` 路径失败；改用短独立 `.p/sa2` 后完整集合通过。未改动不可变存储规则，这些环境失败不判定为产品缺陷。真实 Agent、API 原件授权下载全链、全仓测试均未重跑。

## 交付边界与后续验证

本次只修复共同产物校验及下载复检，未更改 DTO、功能开关或五层职责。回退应成对回退共享检查与调用者迁移，不能只删共享拒绝逻辑。历史工作簿在后续下载时按当前共同规则检查；历史原文件不被自动覆写或批量扫描，危险公式文件会拒绝交付。公式支持范围与原先确定性操作入口一致，未增加公式能力或验证缓存值重新计算的真实性。

负责人理解状态未确认。建议后续判断练习：为什么“缓存值与源文本一致”仍不能证明工作簿公式安全，以及为何转换入口的过滤不能替代原件交付前的共同检查。

## 追加：历史已验证报告的来源许可阻塞（只读核对）

`OfficeSkillChat.start`、`ChatModelSources.__init__`、`require_office_inputs` 分别对历史 ref / verified_analysis 来源明确返回 `skill_analysis_egress_unavailable`。历史物化并非不存在：`HistoricalAnalysisAccessService.require_exact` 已执行当前可读性与冻结范围复核；`verified_report_text` 已提取 verified claims、数据视图、限制和安全引用。缺失的是允许这份历史投影进入当前办公 Agent 的外发许可。

不能直接复用现有月度 `analytics_summary`：其 scope 只允许单销售指标的月度封闭投影；许可绑定当次 request、query envelope、授权/lineage、目的地和精确 prompt hash；DSH 多轮请求与历史报告的内容范围不同。更关键的是 `docs/decisions/2026-10-20-monthly-chat-explanation.md` 的“单次授权已结束”明确禁止后续请求继承那次真实汇总外发授权。不能通过重开 flag、删除拒绝、复制为用户文本、压平父来源等方式接线。

最小解除条件和两种产品范围见 [PROPOSED ADR](../../decisions/2026-10-23-office-verified-report-source-boundary-v1.md)：A 为先限定当前授权上传资料的报告、历史 ref 继续拒绝；B 为另行审查历史 Analysis 办公投影许可合同，复用精确历史读取/任务快照/现有模型治理，只以合成数据在隔离环境验证，真实资料继续拒绝。选项 B 需要原始精确历史 ref 和全量父来源闭包、新任务/当前授权/精确目的地、批准投影版本及每轮实际正文绑定，不继承旧许可。

本轮追加只读代码/合同并起草提案；没有运行新的模型或测试，也没有实现新许可。所列测试是现有可复用验收路径，不计为本次追加通过。

## 追加：办公模型调用次数耗尽的安全错误展示

负责人提供真实 `phase1-20261023-docx` 的 `OFFICE_MODEL_CALL_BUDGET_EXCEEDED` 失败线索。本次用真实 `OfficeSkillPrimary` 和合成失败执行器复现：异常先被通用 `PlanExecutor` 转成 `TOOL_EXECUTION_FAILED`，随后运行记录仅存 `skill_primary_refused`，因此单改前端或持久化层无效。`AgentRunStateV2.reason_codes` 是代码 tuple，`safe_errors` 是无正文 `SafeRunErrorV2` tuple；没有可安全解析的内部异常文本。

经根代理确认，最小修复在 Office 工具 `execute` 边界捕获且仅接受精确 `OFFICE_MODEL_CALL_BUDGET_EXCEEDED`，通过已有工具结果 `error_code` 返回，由现有调度适配形成 `SafeToolError`。未放宽全局异常透传；其他异常继续原有泛化。运行服务保留超时优先处理，将该唯一已知预算代码映射到 `skill_run_budget_exceeded`。前端说明调用次数到顶、没有可下载文件、可减少或拆分任务；不提高预算、不暗示生成成功。根代理已有 `skill_input_limit_exceeded` 提示保持。

当前真实 Primary → 持久运行回归覆盖：预算耗尽、TimeoutError、普通拒绝。最初 3 项失败揭示上游代码丢失，修复后 3 项通过；完整 `test_managed_skill_runs.py` + `test_office_skill_runtime.py` **48 passed，6.25s**。调用方仍为同一五层主链，未修改字段、开关或迁移。Ruff 通过。

配合根代理的 `source_report` 增量，仅在客户端显式 adapterKind allowlist 添加该值，未知 kind 仍拒绝；`src/api/managedSkills.test.ts` **15 passed**，包含预算中文提示、原资料限制提示和 source_report/未知 kind 对照。未再次运行真实 Agent；根代理提供的真实失败不计为本次重新验收。
