# DSH Skill 安装、管理与应用：源码研究及 V2 适配建议

日期：2026-10-25。性质：研究与设计建议，**不是已批准的新运行合同，不代表已实现或已发布**。本轮仅新增本报告，未修改产品代码、配置、数据或共享服务。

## 结论

当前产品的痛点不是按钮太多这么简单：管理员在“安装一种工作方法”时，被要求完成一次具体业务任务的输入配置和验收；而外部包即使走完部分管理流程，也未被当前运行合同允许执行。继续只改抽屉或合并按钮会掩盖这些限制。

建议借鉴 DSH 的完整机制：**技能包提供方法；目录负责发现；按需加载正文与资源；已有工具负责执行**。企业侧保留不可变版本、权限、来源与结果验证。让同一已支持运行环境承载多个相容技能，避免每增加一个技能名称就新增专用适配器。

不建设插件市场，不新增一套 Agent Loop，不把所有 Skill 都改装成 Office 表单。不承诺任意网上下载的 Skill 都能直接运行。

## 1. 研究范围、证据与版本

上游：官方 `deepseek-ai/deepseek-harness`，固定 commit **22ddee3792402c3e70ec5f86a63c3e3e895a2f60**，提交时间 2026-10-23T11:48:59Z。阅读了下列源码、对应文档及核心测试源码：

| 编号 | 固定源码 | 本次核查 |
| --- | --- | --- |
| U1 | [Skill 总体文档](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/docs/subsystems/skills.zh.md) | 包格式、提供方、目录、调用关系 |
| U2 | [filesystem provider](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/skill-filesystem/src/index.ts) | 根目录、发现、frontmatter、监视与失效 |
| U3 | [Skill registry](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/skill/src/index.ts) | scope、同名覆盖、缓存、正文资源路径 |
| U4 | [skill 工具](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/tool-skill/src/index.ts) | 摘要注入、显式调用、模型加载、目录替换 |
| U5 | [会话目录 RPC](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/api/session-controller/src/skill-catalog.ts) / [客户端](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/client/ui-skill/src/client/index.ts) | 会话寻址、/ 菜单、缓存与预览 |
| U6 | [Office 提供方](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/skill-office/src/index.ts) / [说明](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/skill-office/README.zh.md) | 技能与操作、依赖的分离 |
| U7 | [office-xlsx/SKILL.md](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/skill-office/assets/office-xlsx/SKILL.md) | 一个完整真实技能如何应用 |
| U8 | [Desktop Office 装配](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/apps/desktop-host/src/office.ts) / [工作区依赖工具](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/skill/tool-workspace-dependencies/src/index.ts) | 桌面载体准备依赖；Skill 本身不安装库 |

阅读了 `skill-filesystem/tests/skill-filesystem.spec.ts`、`skill/tests/skill.spec.ts`、`tool-skill/tests/tool-skill.spec.ts`。这是测试**源码证据**，本轮没有执行上游测试。

本地 HEAD 为 `c9bc4377146f417715803001cfd493688850e9cf`，存在大量并发未提交修改；结论针对读取到的工作区源码，不能用 HEAD 单独代表运行版本。当前受控 Office 合同固定 SDK/runtime `0.2.1rc2`，**不能将上述上游 commit 的全部行为视为本地已部署能力**。

本轮使用 reverse-engineer-anything 的源码优先方法。公开源码足以回答本次机制问题，未进行二进制逆向。未启动 DSH 桌面端实际安装技能；桌面结论属于源码装配证据。定向查阅未发现独立 Skill ZIP/Git GUI 安装器，不能据此断言全仓所有版本都没有该功能；插件安装器不当作 Skill 安装器。

## 2. DSH 的完整生命周期

### 进入与发现

普通文件技能可为 `<root>/<name>/SKILL.md`，或根目录下的单个 Markdown 文件。目录包可带参考资料与脚本。发现是规定根目录的一层扫描，不是遍历电脑全部文件。

默认来源顺序为项目 `.dsh/skills`、项目 `.agents/skills`、配置的 customSkillDirs、用户 DSH skills、用户 agents skills、bundled 根目录；注册表先考虑作用域，再处理提供方优先级与同名候选。也可通过提供方直接注册运行时技能。

因此，文件被放入受发现根目录，就能成为目录候选；无需为每个 Markdown 单独写工具实现。这个动作不等于安装 Python 库，不等于获得数据库权限，也不等于技能完成过任务。[U2/U3]

### 管理与更新

注册表统一提供 list/snapshot/get。元数据列表可缓存；正文在加载时读取。目录新增、删除、改名及元数据变化可使目录失效，正文变化不必让整个目录重新发布。提供方注销可以移除其候选。

两个声明分别控制“允许模型主动调用”和“允许用户显式调用”，不是企业部门权限。禁止模型调用的技能可以保留用户显式入口。

普通文件提供方允许文件变化，不提供本项目所需的企业发布版本/hash闭环。同名覆盖是本地开发便利，不能直接复制到多用户企业系统。[U2/U3]

### 使用与上下文

初始模型上下文得到名称、用途等摘要，完整正文不会全部塞入提示词。模型需要时调用 `skill(name)`，工具再校验可调用性并返回正文及相对资源基址。引用资料按需读取，不把全部 references 一次展开。

用户直接输入合法 `/name` 可触发显式装载。当前源码实际识别用户文本中以空白为边界的标记，不限句首；文件路径和分数不应误识别。只处理直接用户消息，不让工具返回冒充用户选择。客户端选择与宿主装载是两个环节。[U4:128–205、405–432]

目录变更通过替换目录消息反映到模型历史；发现不完整时不把错误当作“所有技能已删除”。正文加载记录仍在历史中，所以删掉文件或目录项并不能撤回模型已经读到的说明。[U4]

### 如何完成实际任务

Skill 提供方法，执行仍使用已有 read、shell 等工具。加载 Skill 成功不是文件生成成功，更不是内容验证通过。

Office 是很直接的例子：总技能引导选择 docx/xlsx/pptx；需要重算、渲染、导出时，再加载对应操作技能。XLSX 技能明确指导使用预备的 openpyxl/pandas、保留类型与公式、另存文件、重新打开核对；公式写入不代表已重算。外观任务需要相应渲染检查。[U6/U7]

Desktop 由宿主挂载 Office 提供方及预置依赖；SDK/桌面载体分别完成环境装配。技能提供方不安装创作库，默认任务流程不运行 pip/npm 安装。**“一个技能文件夹很轻”依赖于“工具和环境已经具备”**，不是所有能力都藏在 Markdown 中。[U8]

### 不值得照搬的限制

- DSH 文件技能正文被当作可信本地说明；我们接收外部包，不能沿用这个信任假设。
- 客户端文档明确：部分磁盘目录变化未转发给已打开菜单的缓存；模型目录更新与菜单更新不是同一条链。
- 技能目录 RPC 失败时客户端可丢弃该菜单组；企业端应区分加载失败与没有授权技能。
- 本地同名优先覆盖和可变文件，不适合直接充当企业发布管理。

## 3. 我们为什么显得繁琐

### 真实入口并不是通用 Skill 运行环境

当前路径为：

```text
官方登记 / GitHub / ZIP → 封存版本 → 检查 → 当前版本 trial
→ 发布及授权 → 员工选择 OfficeSkillSelectionV1
→ Office 路由与执行 → DSH Worker → Evidence/Analysis → Delivery
```

已有导入检查和不可变存储是有价值的，但外部包默认 `unadapted`。更关键的是：

| 位置 | 当前限制 | 实际含义 |
| --- | --- | --- |
| `managed_skill_catalog_service.py:146–228` | 外部导入默认未适配；适配只接受已有 Office kind | 导入与绑定并非通用装载 |
| `managed_skill_setup.py:62` | 非 dsh_official 不通过 health | 没有已批准的外部包模型使用策略 |
| `office_skill_chat.py:269` | 员工执行再次校验 origin | 不能靠前端启用绕过 |
| `office_dsh_executor.py:399–441` | 只允许服务端规范 wrapper 与固定参考文件，逐字节比较 | 改前两个判断也不能使自定义包正常执行 |
| `schemas/chat.py` | skill_selection 是 Office 专用选择 DTO | 普通方法类 Skill 不能假装成办公产物任务 |

`docs/api/enterprise_skill_ingress_v1.md` 还明确：外部正文只封存审核，不自动注入路由、Analysis 或系统提示；allowed-tools 不授予权限。现有 Office ADR只批准特定受控包的执行，不能解释为通用外部 Skill 已批准。

### 几种目录只是名字相近

固定 SkillCatalogProvider、已审查 PublishedSkillCatalogProvider、SQL managed Skills 各有职责；前端还有提问快捷项。视觉上都放进“/”菜单，不代表它们共享一个安装和执行协议。

SkillResolverShadowV1 有定义和测试，但本轮生产源码调用搜索未找到实时接线，不能说普通对话已能自动选择任意已安装 Skill。DSH Worker内部能加载任务提供的技能，也不等于企业聊天入口已经完成自动选用。

### 安装与任务输入混在一起

管理员只是想装一个处理表格的方法，却被要求选附件、工作表范围、列映射、输出格式并完成一次业务 trial。这里至少混合了包安装、运行环境适配、业务效果验证、单次任务参数四件事。

此前前端已经将按钮串成三步，但没有改变上述合同与执行限制。继续只优化页面无法得到 DSH 式使用体验。

## 4. 推荐的产品流程

### 管理员：来源 → 自动识别 → 确认使用

推荐界面只有一条连续流程：

1. 粘贴技能目录链接或上传包，保留已有内置入口。
2. 系统自动读取名称、用途、文件、来源版本，执行包结构与环境兼容检查。
3. 显示简短安装摘要，确认开放范围，完成安装或清楚显示具体阻碍。

正常摘要示意：

```text
表格整理
按指定字段合并与整理工作簿

来源：某仓库 / 固定版本
运行环境：现有办公环境
检查：结构通过、所需运行能力已具备
使用范围：销售部

[查看说明与检查详情]                  [确认使用]
```

这是目标设计，不是当前已可用状态。不要在正常界面要求管理员选择 adapter、填 SDK 版本或自己构造合成样本。未知依赖不能靠模型猜测为已安装；无法判定时明确“需核对”，只问影响运行的部分。

检查结构与运行条件不能宣称业务质量通过。对于需业务验收的受控能力，自动技术检查与业务验证分别显示；验收放在“验证效果”，不是让所有技能安装都强制套表格试运行表单。

**现有 Office 发布合同仍要求同版本成功 trial。** 若将普通指令类 Skill 的安装启用改为无需生成业务文件，这是需要明确修订的发布规则，不能只在前端删除校验。既有 Office 的业务门禁在新合同批准前保持。

### 员工：直接描述任务，/ 是可选入口

“把这两份表按客户编号合并，保留原始数据。”

系统应从当前主体可用目录中选候选；显式选择 /技能 则省去模型选型。两条入口使用相同的精确版本、权限及运行条件校验。读取正文和资料后，使用既有受控能力执行。

工作表与列名应先从附件识别，只有确有歧义的关联字段、冲突处理或业务语义才向用户确认。不能把静态猜测视为已批准映射，也不能用取消所有确认来获得表面简洁。

运行界面保留“使用了哪个技能”“正在执行什么”“结果或限制”；技术展开项记录 pin、步骤、产物与失败原因，复用已有诊断，不重建日志体系。

### 生命周期必须一起处理

- 更新创建候选版本，对比来源/内容/运行要求；旧版本继续可用，不自动采用远端 latest。
- 启用新版本后新请求使用新 pin；在途任务保留原 pin，同时持续执行当前撤权、停用规则。
- 停用影响新使用和既有授权检查；保留历史运行与依法可读产物，不伪装撤回已经读过的说明。
- 菜单、模型可见目录、执行器使用同一授权版本事实，不能一个刷新、一个继续显示旧结果。
- 回退复用已保留版本与对应环境；资源缺失则明确不可用，不能回退成另一个未声明的执行方式。

## 5. 推荐的工程落点：复用现有系统，补齐通用装载边界

不引入新的插件系统。当前已经有官方 SDK、隔离 Worker、目录存储和五层链路，重建一套执行框架没有必要。

| 环节 | 复用 | 需要完成的变化 |
| --- | --- | --- |
| 包进入 | managed_skill_import、skill_package_inspection | 保留安全解包/commit/hash；自动呈现可支持与缺失能力，避免每个技能名称单独适配 |
| 生命周期 | ManagedSkillCatalogService、SQL store | 指令方法与受控任务的检查/启用条件分别表达；统一用户投影，不立即推翻所有历史目录 |
| 选择 | 原 Query Routing、员工目录、显式 pin | 接通基于授权摘要的选择；选中不等于授权，服务端复验；无匹配按原路径或澄清 |
| 正文加载 | 现有 DSH Skill loader + 固定任务目录 | 只装载已批准精确包；外部包内容与模型接收方的准入需完整定义 |
| 执行 | 现有 OfficeExecutor/DSH Worker | 先支持现有环境能承载的 Skill；同一运行配置供多种方法复用，保留预算、无宿主访问及取消清理 |
| 结果 | 现有 Evidence、Analysis、Delivery | 按实际结果种类核验；不要求所有技能输出 Office，但也不把任意模型文本标记为已核验事实 |
| 管理/使用 UI | ManagedSkillsPage、现有 / 菜单 | 安装与任务输入分离；正常流程自动化，异常有具体下一步 |
| 追溯 | 现有 request/run/trace、版本与产物 | 覆盖选择、加载、执行、核验、交付；加载成功与最终成功分开 |

运行主链保持：

```mermaid
flowchart LR
    A[管理员导入包] --> B[封存版本与兼容检查]
    B --> C[已启用且已授权的目录]
    C --> D[Query Routing 选择并校验]
    D --> E[Execution 按需加载 Skill 与已有工具]
    E --> F[Evidence]
    F --> G[Analysis]
    G --> H[Delivery]
```

模型变强后可以更好地选方法、理解表结构、减少追问；系统仍负责真实权限、固定来源、工具环境和结果追溯。企业 Skill 应主要保存企业独有的工作规范、模板和判断依据，避免将通用模型本来能完成的每个动作包装成一个专用表单。

### 必须一次明确的兼容边界

1. **指令和参考资料**：支持标准说明包的目标是合理的，但本系统尚缺外部正文运行准入合同。先明确谁批准包、允许哪些模型接收方、私有参考资料如何授权和逐轮校验，再替换当前仅官方字节白名单。不能把 origin 改成 official。
2. **现有工具依赖**：Skill 可以要求已注册工具；最终集合必须是系统支持、当前主体允许、任务范围允许的交集。allowed-tools 不能注册工具或扩权。
3. **脚本和第三方依赖**：脚本是可能的 Skill 资源，不等同于插件；但当前导入脚本没有批准执行路径。本轮方案不承诺任意脚本可运行。需要的新运行库由受控环境准备一次，不能让每次用户任务联网安装。
4. **不同结果种类**：办公生成、只读查询、写作方法不能共用一个“生成 XLSX 才算成功”的门槛。复用已存在的对应结果合同；没有验证合同的能力明确尚不支持，不能人为全标成功。
5. **跨技能引用**：包内参考文件按相对路径读取；引用另一技能需解析授权目录并固定其版本，不允许名称回退到宿主用户目录。缺少依赖就明确指出。
6. **同名/更新**：名字只作显示和发现，执行使用稳定 ID+pin；不复制本地文件覆盖规则。基础目录与 managed目录统一呈现必须保留各自实际后端和运行可用性。

涉及 `enterprise_skill_ingress_v1.md`、`managed_skills_v1.md`、选择 DTO、模型来源策略和发布门槛的变化，应作为同一份有界设计评审，不逐个错误码临时放宽。现有五层控制面保持；方案未批准前本轮不修改这些合同。

## 6. 一次完整交付的验收定义

“完整”指以下生命周期闭环，不是一次支持全部网上技能。建议固定一个只依赖现有运行能力、带一份参考资料的外部指令包，另选一份具有明确缺失依赖的包作反例；不再用服务端规范 Office wrapper 冒充外部包成功。

| 场景 | 应看到的结果 |
| --- | --- |
| 标准包安装 | 自动识别与检查，不要求填写工作表选区；来源 commit/包 hash 固定 |
| 不支持的依赖 | 清楚指出具体缺口；不执行脚本、不下载库、不显示已可用 |
| 员工显式调用 | 正确 pin 的正文和参考资源在受控加载点读取；不是只替换 prompt 文案 |
| 自然语言自动使用 | 从授权候选选择、服务端校验、同一执行路径；无匹配不过度猜测 |
| 结果与核验 | 工具完成、文件生成、Evidence/Analysis、最终交付各自有真实状态 |
| 未授权与恶意包指令 | 不可借包说明读取其他会话、宿主目录、数据库或自行扩展工具 |
| 更新与冲突 | 新旧版本分明，名称不覆盖身份，失败更新保留旧版，在途 pin 不漂移 |
| 停用/撤权/恢复 | 菜单与运行校验一致；继续旧会话不会恢复已撤销权限；历史保持原版本 |
| 丢失参考资料/环境 | 定位具体缺失项，不静默改用其他版本或裸跑宿主 |
| 超时/取消/失败 | 复用现有停止与清理、终态语义；不因 Skill 重载重复执行已完成动作 |

以上是建议的交付标准，**本轮未执行、未宣称通过**。实施时按受影响路径定向验证，不重复全仓审计或已经收口的诊断验收。可以用确定性测试覆盖生命周期，再在既有授权内完成代表性真实路径；两类证据分别记录。

## 7. 本轮收口与仍未证明的部分

完成：固定上游版本的 Skill 发现、管理、装载、Office 应用与桌面依赖研究；对照本地三道外部包限制、目录与选择机制；形成统一目标流程及完整验收边界。

未完成或未声称：DSH 桌面 GUI 亲自安装验证、上游测试执行、本地外部 Skill 真实执行、自动选择真实服务验收、运行服务加载版本确认。上游最新源码与本地 0.2.1rc2 的完整行为差异也未做全量比对。不能据此建议直接升级 SDK 或启用外部包。

已确认的产品判断：负责人希望管理员安装简单、员工直接用、优先复用 DSH 完整方法，插件暂不需要。负责人对具体技术边界的独立掌握尚未确认，不作为推进门槛。仍需技术验证的核心点：同一运行环境能否让两个不同的相容技能包在不新增专用适配器的情况下完成各自任务，同时保留授权与真实核验。

## 附：本地关键源码指纹

这些摘要对应本轮读取时的文件，不代表并发会话之后不会再修改；本轮没有改动它们。

| 文件 | SHA-256 |
| --- | --- |
| apps/api/app/application/managed_skill_import.py | df580159062383bafd5fa88ff88b1b7b33ffcedfbc5d6dc45b7d7c45b9d435ab |
| apps/api/app/application/managed_skill_catalog_service.py | 97e7f17fe1c874bfeb536c320fe524f832c240b655558c8080022bd0bb78f4d4 |
| apps/api/app/application/managed_skill_setup.py | 3242627f3cb586b6d41a8b00565e66fc3149d1e0fb2f9589cd6390e6c2acef36 |
| apps/api/app/application/office_skill_chat.py | 56e48292b94349bdf31ceefeee08b32708fa636881288abafa61670c39cb8e20 |
| apps/api/app/infrastructure/office_dsh_executor.py | 904949321b49477f47fb681958b4a5007845402792320741c5eac24d9256a087 |
| scripts/skills_v1_dsh_agent_worker.py | dc03717bf4545fddbb3cdf46d319844621eb6de86b708ea7ead98be1995ff370 |
| apps/api/app/domain/skill_runtime/managed.py | e747cd16f6e3b38a52b19638d20d959937bf4cc9c7de526da9aa450ae0de8715 |
| apps/web/src/views/ManagedSkillsPage.vue | db542356feb292b668408770866081dcef9f3cbd81c119e488b98885639db62c |

