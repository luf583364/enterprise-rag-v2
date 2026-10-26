# Enterprise Skill Ingress V1

Status: **Owner-approved; interfaces implemented, synthetic acceptance only** (2026-10-08).
AIHOT 尚未部署，未激活真实 Provider，普通聊天入口未切换。
ADR: `docs/decisions/2026-10-08-unified-skill-ingress-and-aihot-v1.md`.
Existing runtime authority: `docs/api/enterprise_skill_runtime_v1.md`.

## 1. Package compatibility

外部格式遵循 [Agent Skills specification](https://agentskills.io/specification)：
目录中的 `SKILL.md` 使用 YAML frontmatter 和 Markdown 正文。
首版仅接收管理员明确提交的目录快照，不自动 clone、扫描用户目录或安装依赖。
标准包可带 scripts/references/assets；这些内容只封存供审核，不在运行时执行。
正文只供审核，不自动注入路由、Analysis 或系统提示。

2026-10-25 有界增量：符合受管 `instruction` profile 且已显式开放的文本包，可在原普通聊天
Execution 加载点作为方法材料使用；摘要和正文均适用 skill_package 模型来源控制。
这不适用于任意外部包、工具或插件，详见
`docs/decisions/2026-10-25-managed-instruction-skills-v1.md`。

`SkillPackageInspectionV1` (`enterprise-skill-package-inspection.v1`)：

| 字段 | 合同 |
| --- | --- |
| `package_ref` | 包 ID、revision、schema version、SHA-256 精确身份 |
| `source_ref` | 所有者提交的仓库 URL、完整 commit、相对目录；未知可空 |
| `name`, `description` | 严格校验标准要求；不直接成为模型可见安全摘要 |
| `license`, `compatibility`, `metadata` | 可选来源声明，不等于审查通过 |
| `files` | 排序后的相对路径、字节长度、SHA-256；包含 SKILL.md |
| `format_status` | `compatible` / `invalid` |
| `runtime_status` | `needs_review` / `needs_adapter` / `unsupported` |
| `reason_codes` | 稳定代码，无私有绝对路径或敏感正文 |

包摘要为排序文件表的规范 JSON SHA-256；自身摘要不参与哈希。
路径拒绝绝对路径、父目录逃逸、符号链接/重解析点、规范化后重复和大小写冲突。
读取后重新核对大小与摘要，发布只使用已封存字节，不能重读可变来源目录。
首版限制：最多 128 个常规文件、512 个目录与文件条目，总量 10 MiB，SKILL.md 最多 256 KiB。
YAML 必须安全解析，拒绝重复键、自定义 tags 和缺失必填项；正文严格 UTF-8。
`allowed-tools` 仅保存来源声明，不转换为权限或自动工具注册。
解析失败不能猜修 YAML、删改内容后宣称原包兼容。

## 2. Reviewed runtime binding

`ReviewedSkillBindingV1` (`enterprise-skill-reviewed-binding.v1`) 是控制面审核产物：

- 精确 `package_ref`、适配器版本/摘要、输入/输出 schema ref、批准 plan template ref。
- 明确 functional permission、Execution capability、source capability 三类注册 ID。
- 明确 owning layer=`execution`、effect=`E0_READ_ONLY` 和预算上限。
- 审核主体/时间、许可证与供应链审查回执 ref、政策版本和内容摘要。
- 不包含密码、物理连接、SQL、Python/JS 代码或任意工具执行指令。

兼容报告不能签发此绑定；模型和包内容不能填写审核或控制字段。
审核绑定必须引用真实可解析工件；不得沿用 P1 的声明指纹冒充可执行工件。
首次实现先使用随应用发布的审核工件和明确配置的激活 pin，避免新增安装后台。
运行时撤销配置作为显式控制状态；撤销不修改旧工件，不允许重启后自动复活。
若改为数据库持久化发布/激活管理，须另补数据合同、权限和 Alembic 迁移。

`SkillManifestV2` (`enterprise-skill-manifest.v2`) 保留 V1 的能力/预算/工件字段，
新增精确 `reviewed_binding_ref`、`source_package_ref`，origin 可为 `external_curated`。
外部 origin 必须同时带这两个 ref；原内置 V1 不转换、不改哈希。
`SkillCatalogReleaseV2` 的 entry 显式引用 V1/V2 schema 与完整 pin，不按名称或 latest 回退。
授权快照、选择和编译请求若需携带 V2 catalog ref，使用新版本 DTO；旧 V1 不放宽 schema。
模型仅接收经过服务器审核的安全摘要和可用输入，不接收源文件、路径或原始 Markdown。

## 3. Unified provider and compiler boundary

统一 `SkillCatalogProvider`：

```python
class SkillCatalogProvider(Protocol):
    def get_release(self) -> SkillCatalogReleaseV1 | SkillCatalogReleaseV2: ...
    def resolve_manifest(self, pin: SkillPinV1) -> SkillManifestV1 | SkillManifestV2: ...
```

两种实现：现有内置 provider 与只读的已审核封印 provider。
接口不负责安装、联网、选 Skill、授予权限或创建另一套 executor。
解析必须验证 Catalog closure、工件摘要、激活/撤销状态和当前注册能力。
固定内置编译器保持原入口；新绑定以显式注册的批准模板接入原编译/校验边界。
没有模板时返回 `SKILL_ADAPTER_NOT_REGISTERED`，不能默认变成知识检索。
不得通过包中 `allowed-tools`、正文或 JSON 接受任意 tool name。

运行 lineage 保留 request/trace、actor/workspace、data profile、当前 Grant、
精确 Catalog/Manifest/binding/package/adapter ref 和数据源版本。
审核工件检查属于控制面；请求结果仍只经过原五层主链。

## 4. AIHOT binding V1

Skill ID：`external.aihot.read`。本批已注册并模拟测试以下 ID：
functional permission=`network.news.read`；Execution capability=`external_news_read`；
source capability=`external_news_public_read`。权限不从已有知识库访问权推导。
重用 `NetworkPolicyService.authorize_call`、既有 source/egress 控制与 `AgentToolV2`。
显式路由目的为 `knowledge.news.lookup`，只在 AIHOT 开关开启时扩展原 GoalRegistry。
首版编译入口接收已经由原 Routing 签发的 RoutePlan V1、AnalysisDirective 和
AnalysisDirectiveDecision；必须是一个独立资讯目标，目的、Grant、请求与指令身份完全一致。
混合目标不会被截取后执行，不新增理解调用或会话记忆。
服务 URL 和 source ID 由控制面绑定，用户、模型和 Skill 不能填写目标 URL。

`AIHotReadInputV1` (`aihot-read-input.v1`)：

| operation | 输入 | 上游固定 GET |
| --- | --- | --- |
| `latest` | `window=24h/7d`、`limit=1..10` | `/api/v1/items`，mode=selected、by=published |
| `search` | 非空公开主题 `q`：2..200 Unicode code points；window、limit | 同上，额外 q |
| `hot` | 无自由 URL/参数 | `/api/v1/hot-topics` |

预算：单节点最多一次请求，最长 20 秒，最多 10 条，未压缩 JSON 最多 1 MiB。
沿用原传输的 identity encoding 边界，首版不接受压缩响应。
不自动翻页、重试、读取原文、下载图片或执行 Markdown 指令。
取消与超时沿用原执行器；429/503 保留安全限流结果，不在节点内长时间等待。
收到 304 而没有同范围、未过期缓存时明确失败；首版不请求条件缓存。
HTTPS 与主机解析受原网络策略约束，不因本地部署而新增内网访问豁免。

`ExternalNewsResultsPayloadV1` 是原 ToolResultEnvelopeV2 的类型化载荷扩展：

- operation、已验证查询参数、provider/source ref、retrieved_at、response SHA-256。
- 上游 schemaVersion 必须为 1；items/hot 的已知字段校验类型与长度。
- 每项保留上游 item ID、服务页面 URL、原文链接、来源名、标题、可空摘要。
- item 保留可空 publishedAt 和 discoveredAt；hot 保留 latestAt、上游 rank/count 字段。
- 标题/摘要标记 `provider_generated`；热点数值标记 `provider_reported`。
- 未知可选扩展不进答案 DTO；缺失/畸形必填字段返回合同错误，不生成空成功。
- 页截断、可空日期、聚合来源和非原文验证状态作为明确 limitations。

Evidence 新增版本化新闻内容类型，使用既有 `public_web` provenance 类别，
精确绑定当前授权源、适配器、抓取响应摘要、逐项 ID 与目标 membership。
不能把上游生成摘要塞进旧 `fetched_text` 声称原文完整读取；
也不能用另一目标的知识库 Evidence 证明新闻条目。
原文链接只是未抓取的参考链接；公开 citation 指向实际读取的服务内容身份。
新增 `read-only-skill-scope-binding.v1` / `read-only-skill-execution-control.v1`：
沿用原 enforce Grant、PlanValidator 和 ExecutionControlContext，同时封印精确
Catalog/Manifest/review/package/input hash、原 Routing 指令与决定及 RuntimeLineageRefV1。
`skill-invocation-authority.v1` 将精确审核身份及指令/决定哈希封入原 ExecutionNode inputs；
准入时重算并核对原 execution plan hash，不能在交接后替换已批准指令。
它是原 ToolExecutionContextV2 的受限 E0 扩展，不伪造分析 QuerySpec、行策略或企业数据源。
原 PlanExecutor 的 V2 调度器执行；没有第二个 scheduler 或 orchestration chain。
调用前、HTTP 连接前、返回后和 Evidence 准入均检查开关、当前权限、批准源和激活/撤销。

Evidence 输出 `external-news-evidence.v1`，逐条绑定原 requirement、响应 SHA-256、
原 V2 batch 身份、Grant/Runtime 及 Routing 指令；使用独立新闻准入模块，
不放宽旧知识片段/原文 Evidence 类型。空结果有真实执行来源，但没有事实或引用条目。
Analysis 仅能证明服务返回的报道/排名；原文真实性未经核验时明确限制，
不得输出“已证实”的事件事实。Delivery 继续消费既有验证结果和唯一 citation 映射。
Analysis 消费该版本化 Evidence，输出原 AnalysisOutputEnvelopeV1 与
VerifiedAnalysisSnapshotV2；directive_id 取原 Routing 工件，不在 Analysis 生成指令。
普通单节点采用确定性字段核验，不增加模型调用。未知 data_as_of 明确保留
`ANALYSIS_DATA_AS_OF_UNKNOWN`，原 DeterministicDeliveryPlanner/AnswerViewProjector 继续交付。

## 5. Failures and rollback

`SKILL_PACKAGE_INVALID`、`SKILL_PACKAGE_LIMIT_EXCEEDED`、`SKILL_BINDING_NOT_REVIEWED`、
`SKILL_ADAPTER_NOT_REGISTERED`、`SKILL_RELEASE_INACTIVE`、`SKILL_PACKAGE_HASH_MISMATCH`、
`EXTERNAL_NEWS_SOURCE_DENIED`、`EXTERNAL_NEWS_CONTRACT_MISMATCH`、
`EXTERNAL_NEWS_RATE_LIMITED`、`EXTERNAL_NEWS_TIMEOUT` 为候选稳定失败码。
关闭任一入口开关不能解除授权；关闭 AIHOT 开关后原内置问答仍可工作。
撤销使新执行及旧结果续接重新准入失败；正在执行的结果进入 Evidence 前再次检查。
审计只记安全身份、摘要、操作、耗时、预算与失败码，不记凭证或私有文本。
公开 SSE 保持原合同；若后续需要新字段必须同步既有五处合同和回归。

## 6. Implementation files and targeted checks

2026-10-08 已实施的接口和合成验收范围：

1. 包 DTO/检查：新增 `domain/skill_runtime/ingress.py`、
   `application/skill_package_inspection.py` 与 `tests/test_skill_package_inspection.py`。
   使用现有安全 YAML 依赖；测格式、限额、路径逃逸、文件变更和资源不执行。
2. V2/ref 兼容：修改 `domain/skill_runtime/manifest.py`、`catalog.py`，
   `application/skill_catalog_provider.py`；新增统一 provider 的契约用例。
   测 V1 pin 不变、双 Provider closure、缺审核、失效 pin、撤销和 schema 版本。
3. 适配器：新增 `application/aihot_read_tool.py`；HTTP 客户端依赖注入，
   重用 `application/agent_tools.py` 和 `domain/agent_run/registry.py` 的注册边界。
   合成上游 JSON 与相邻层 fakes 验证三个 GET、限流、超时、取消和源隔离。
4. 载荷/准入：扩展 `domain/agent_run/execution_result_v2.py`；新增
   `domain/evidence/external_news.py`、`application/external_news_evidence.py`、
   `domain/analysis/external_news.py`，保持旧 Evidence 类型不变。
   测逐项引用、未知发布时间、派生摘要、不能跨目标借证；不得直接驱动 Delivery。
5. 显式路由/编译/DI：新增 `reviewed_skill_plan_compiler.py` 和受限 E0 控制合同，
   Container 提供默认关闭的 package inspector、reviewed compiler、AIHOT tool 工厂。
   它们是宿主的明确接入端口，不自动构造或激活审核清单，也不把普通聊天切入新路径。
   没有改动 chat/goal routing 的并行补丁。服务部署和宿主聊天接线验收仍待后续。
6. 开关/文档：`core/config.py`、根 `.env`/`.env.example`、两份配置 YAML，
   更新 operating guide；补默认关、本地状态、enabled/disabled 和回滚测试。

定向命令（从 `apps/api`；测试仅用合成服务，不读取私人本地配置）：

```text
python -m pytest app/tests/test_skill_package_inspection.py app/tests/test_skill_catalog_provider.py app/tests/test_skill_runtime_contract_v1.py app/tests/test_fixed_e0_skill_plan_compiler.py app/tests/test_aihot_read_tool.py app/tests/test_plan_executor_v2.py app/tests/test_governed_http.py
python -m ruff check <本批受影响文件>
python -m ruff format --check <本批受影响文件>
```

外部真实验收另需所有者确认 URL、授权来源/网络策略和可引用内容许可。
导入、激活、真实 GET、证据和引用、撤销/回滚均通过后才能称首版完成。

## 7. Configuration and operator entry

`FF_V2_SKILL_PACKAGE_INGRESS_V1=false`、`FF_V2_AIHOT_READ_V1=false`：
代码默认、根 `.env`、`.env.example`、local/example YAML 均已补齐中文注释和关闭值。
AIHOT 开启需包接入、authorized_scope_grant、resource_authorization_v2/enforce、
network_modes_v1、model_access_v1、web_search_v1；原 web_search 依赖和用途权限照常校验。
`network.news.read` 只是新注册权限，不自动授予已有角色，也不替代 `network.web_search.use`。
合法源必须显式注册 `external_news_public_read`，一般 public_web 的默认能力不够。

AIHOT 声明包装在 `apps/api/config/skills/aihot-read/SKILL.md`。它由本项目维护，
不是把 AIHOT 仓库伪称为标准 Skill。元数据固定上游 commit，包本身只处于 needs_review。
所有供应链回执在用例中均明确是 synthetic；仓库没有生成可激活的真实审核绑定。

检查入口（仓库根目录）：

```text
apps/api/.venv/Scripts/python.exe scripts/inspect_skill_package.py apps/api/config/skills/aihot-read
```

当前返回 `SKILL_PACKAGE_INGRESS_DISABLED`；获准打开包检查开关后才封印显式目录。
命令不会联网、执行脚本、安装依赖、发布或启动 AIHOT。包检查与运行启用分别受控。
启用/回滚更改根 `.env` 后重启 API；关闭 AIHOT 拒绝编译、执行和新证据准入；
关闭包接入亦使外部 Provider 不可读，原 BuiltInSkillCatalogProvider 继续独立工作。
原执行器取消会停止调度并禁止结果准入；阻塞的标准库 HTTP 工作线程至传输期限结束。
若真实验收要求立即中断在途 socket，需补协作关闭；当前不能宣称已通过在途连接取消验收。
验证记录见 `docs/reports/2026-10-08-skill-ingress-mock-acceptance.md`。
