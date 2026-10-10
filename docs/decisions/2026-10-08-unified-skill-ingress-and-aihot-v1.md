# Unified Skill Ingress and AIHOT Read Adapter V1

- Status: Accepted for implementation — runtime enablement remains separate
- Date: 2026-10-08
- Decision owner: repository owner
- Owner approval: 2026-10-08 conversation; implement interfaces and simulated acceptance,
  AIHOT not deployed, no real provider traffic authorized.
- Contract: `docs/api/enterprise_skill_ingress_v1.md`

## Context

用户要求统一智能客服的 Skill 接入，并指定 AIHOT 为第一个候选。
当前 `BuiltInSkillCatalogProvider` 只有固定内置清单；
`SkillManifestV1.origin` 固定为 `builtin`，固定编译器仅批准知识问答模板。
现有 Catalog 读取接口不具备导入、审核、发布或执行权限。

根 `AGENTS.md` 要求跨层合同变更经所有者审核。
已接受的 `2026-09-01-third-party-skill-marketplace-deferred-v1.md`
还明确推迟外部 Provider，不能把本提案当作既有批准。

### AIHOT 核验结果

- 上游：<https://github.com/KKKKhazix/AIHOT>。
- 核验提交：`6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48`。
- Git tree 非截断，共 695 个条目；未发现 `SKILL.md`。
- 它是独立应用，公开提供 JSON API、RSS 和 MCP。
- 架构含 API、worker、web 三个进程；不是可直接载入本项目的声明式技能包。
- 本次只核验仓库结构、README、架构和公开 API 合同；没有完成全仓供应链审计，
  没有安装依赖、执行上游代码、部署服务或验证真实新闻查询。

来源：[上游 README](https://github.com/KKKKhazix/AIHOT#readme)、
[架构](https://github.com/KKKKhazix/AIHOT/blob/6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48/docs/architecture.md)、
[公开 API 模板](https://github.com/KKKKhazix/AIHOT/blob/6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48/site/public/openapi-v1.json)。

## Options

| 方案 | 结果 | 选择 |
| --- | --- | --- |
| 只导入元数据 | 能检查格式，不能执行 AIHOT 查询 | 保留为导入阶段 |
| 标准包 + 审核绑定 + 原执行器适配 | 统一接入，保留原控制面和五层链 | 推荐首版 |
| 扫描任意目录并运行脚本/MCP 工具 | 需要独立的代码隔离、凭证、依赖和动态工具治理 | 本提案不批准 |

## Proposed decision

### 1. 统一接入的含义

控制面统一接收 Agent Skills 标准目录中的 `SKILL.md`，生成不可变包身份和兼容报告。
导入成功、格式兼容、可执行、已启用分别表达；没有适配器时明确 `needs_adapter`。
脚本、提示正文、`allowed-tools` 和资源文件不能改变授权或生成执行代码。

运行时统一消费经审核的精确 Skill/Catalog pin，由批准模板编译为原 `ExecutionPlan`，
经原 `PlanExecutor` 和 `AgentToolV2` 执行；结果仍进入 Evidence → Analysis → Delivery。
不新增直接执行 Skill 并返回自由文本的业务入口。

### 2. 版本边界

新增 V2 Manifest/Catalog，保留 V1 的封印、字面量和内置行为。
外部来源明确标为 `external_curated`，不能伪装为 `builtin`。
包身份、审核绑定、Catalog 发布身份与激活状态分离。
Provider 接口只读取发布清单和解析精确 Manifest；内置与已封印外部清单使用同一接口。
注册表仍决定真实能力和实现，Manifest 不能声明一个新能力就获得执行权。

### 3. AIHOT 首版边界

由本项目维护声明包与只读 HTTP 适配器，上游作为独立的数据服务。
首批支持最新资讯、关键词搜索、当前热点；日报、周报、月报与自动定时采集暂不接入。
API 比动态 MCP 发现少一个工具协商面，首版只绑定明确的三个 GET 操作。
AIHOT 的部署方式、服务 URL、信源和实际访问权限另由所有者确认，
不能默认为已经部署或把公开演示站当作已批准生产数据源。

外部模型生成的标题和摘要只能作为“AIHOT 报道/摘要”来源陈述，
不能冒充原始全文或已核验的企业事实。
资讯发布时间、本站发现时间、抓取时间分别保留；没有发布时间时保留未知。
该时间不进入知识库业务生效日期审核，也不解除原文档日期准入。

### 4. 控制、失败和撤销

实际请求前核对当前 Grant、注册能力、发布/激活身份、网络策略和授权源。
只发送已验证的公开主题参数；不发送会话历史、附件、企业文档或凭证。
每次网络请求和重定向均经原网络控制面；首版不自动访问返回的原文 URL。
限流、超时、撤回、合同不匹配或撤销均返回明确结果，不回退到未批准源。
远端内容不能触发新工具调用、加载资源或更改指令。

首版供给审查必须覆盖精确包/适配器身份、许可证、锁定依赖与扫描记录、
许可目的域名、请求隔离、响应限额、审核人、撤销与回滚测试。
摘要发布和内容转载权不能由仓库代码许可证推导。

### 5. Feature flags and rollout

新增 `FF_V2_SKILL_PACKAGE_INGRESS_V1` 与 `FF_V2_AIHOT_READ_V1`，代码默认 false。
前者仅控制包检查与封印接入，后者控制 AIHOT 的真实编译/执行入口。
实现时必须完成 `.env` 中文注释、示例 false、两份 YAML 镜像和开关一致性测试。
未获明确启用批准前保持 false；恢复旧内置路径不应依赖外部服务。
启用还要求已发布适配器、当前网络授权和有效审核绑定；重启后生效。

## Scope of approval

接受本 ADR 只批准上述版本合同和三个只读操作的实施。
它对 2026-09-01 的“外部 Provider 延后”决定作此有限扩展；
不批准任意外部代码执行、动态 MCP、服务部署、自动发布或业务流量切换。
所有者已批准此范围的接口实施与合成验收；真实服务、审核清单激活和聊天切换尚未批准。

## Implementation / acceptance sequence

1. 补齐严格包检查与合成样例；只读解析，不执行包内容。
2. 新增版本 DTO、双 Provider 精确解析及审核绑定；内置 V1 用例保持通过。
3. 实现 AIHOT 三个只读操作、原执行器注册及逐目标 Evidence 准入。
4. 接入现有路由合同的显式目的；模型提议不具有授权权威，禁止额外理解链。
5. 补开关、超时、取消、撤销、数据隔离、审计、回滚与定向回归。
6. 所有者提供服务地址及批准来源，再做真实案例验收；未验收不标完成。

具体接口、文件和测试在配套合同中。2026-10-08 已实现标准包封印、V2 审核清单、
AIHOT 固定 GET 适配器、原执行器编译端口、版本化 Evidence/原 Analysis 与 Delivery 对接。
已完成三种操作的全链合成用例和受影响兼容性验证；没有真实 AIHOT 服务或生产激活工件。
两个新开关在实际 `.env` 与镜像均为 false；普通聊天尚未切换。
后续接入其它开源包可以复用同一检查与发布合同，业务执行仍需明确的审核适配器。
详见 `docs/reports/2026-10-08-skill-ingress-mock-acceptance.md`。
