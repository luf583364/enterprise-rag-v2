# 代码命名、目录归属与部署整理规划

**目标**：新增文件有明确归属，存量文件按职责归整，搬迁后调用方和启动资源定位一起修正，避免部署依赖开发工作区的偶然布局。

**架构**：保持现有五层主链和 API / Application / Domain / Infrastructure 代码组织。目录归组不改变能力、模型、权限、协议和业务行为，不建立新服务或新运行链。

**技术栈**：Python / FastAPI、Vue / TypeScript / Vite、Electron、现有 npm 与 setuptools。

**授权与状态**：用户先要求写规则和深度规划，随后明确要求可以移动文件并同步修改引用。本轮落实后端 `application` 目录搬迁；其余目录的逐步整理和部署补齐在下文明确区分。没有 Git 提交、发布、共享服务重启或在线模型验收。

## 1. 依据与盘点口径

命名、目录职责和迁移规则的权威入口为 [AGENTS.md](../../AGENTS.md#文件命名目录归属与部署边界)。本文件记录本轮发现、实际迁移映射、剩余调整顺序和验收，不复制另一套规则。

借鉴的是 DSH 按职责分组、包入口和消费者同步的做法，来源为 [官方 AGENTS](https://github.com/deepseek-ai/deepseek-harness/blob/master/AGENTS.md) 和 [建包指南](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cookbook/adding-a-package.zh.md)，查阅于 2026-11-09。Python 命名、Vue 组件命名、测试位置均依本项目调整，没有引入 DSH 的包布局或插件系统。

扫描基于当前工作树，不只读 HEAD。使用 Git 跟踪文件与未忽略的新增文件去重，排除已经删除的路径。代码依赖检查包含 Python 静态导入、模块对象导入、patch 字符串、源码检查路径以及 `__file__` 相对定位。静态引用数不是全部动态依赖，也不是禁止迁移的理由。

开始时工作树已有 437 项修改、44 项删除和 809 项未跟踪条目；这些是本轮之前的工作，不将其归成本次成果。对应文件原始字节保存在本机 `.tmp/verification/code-organization/originals/`，仅供本批对照和受控回退。

| 盘点对象 | 本轮初始观察 | 判断与处理 |
| --- | --- | --- |
| 后端 `application/` | 309 个直接文件，含空 `__init__.py` | 308 个业务模块按职责分组，保留原文件名并同步引用 |
| 后端 `domain/` / `infrastructure/` | 已有领域与基础设施子目录 | 保持已有结构，不因归整 Application 重建另一套领域层 |
| Web `src/` | 444 个 Git 可见文件，含测试和资源；已有 `modules/console/` | 保留有效分组，后续整理跨页组件和专属逻辑 |
| `scripts/` | 150 个 Git 可见文件，86 个位于直接目录 | 分开发布输入、维护脚本、可复用验证和一次性验收 |
| `tests/` | 20,969 个 Git 可见文件，其中三个回放目录合计 14,501 个 | 包含源码副本与运行产物，不代表两万份正式测试；先迁移输出生成方，不清空测试目录 |
| 根目录 | 631 个名称匹配 `.pytest*` / `.tmp*` / `.codex-tmp*` 的目录 | 含已有忽略目录，属于本机卫生问题；收敛新输出，不擅自删旧证据 |
| API / Web Compose | 构建上下文为各自 `apps/`，但对应默认 Dockerfile 缺失 | 当前是骨架，不能作为可部署性证明；另按第 5 节补齐 |

计数仅代表扫描时刻。共享工作树后续变化应重新核对，不把本文件作为运行版本凭证。

## 2. 后端目录归整

本轮只改变模块位置、必要的调用方路径和文件相对定位。保留 `apps/api/app/main.py`、`app.main:app`、CLI、API URL、DTO、能力 ID、数据库 revision 和所有业务算法。

目标目录均位于 `apps/api/app/application/`。每个目录内保留原模块 basename，方便搜索和与历史记录对照；不同时进行全量函数改名或业务拆分。

| 子包 | 模块数 | 应包含内容与代表文件 |
| --- | ---: | --- |
| `bootstrap/` | 1 | 依赖装配入口 `container.py`；独立放置是为了明确装配权威 |
| `query_routing/` | 17 | QueryEnvelope、目标/路由计划、澄清及上下文解析 |
| `execution/` | 44 | `plan_executor.py`、执行计划编译、工具调用、结果校验 |
| `evidence/` | 14 | 证据组装、读取、来源/关系绑定和证据状态 |
| `analysis/` | 38 | 候选分析、事实校验、附件全文/目标分析、核验后快照 |
| `delivery/` | 29 | 确定性结果投影、交付规划、流式呈现、导出投影及 SSE 适配 |
| `orchestration/` | 35 | 现有跨阶段运行协调及显式兼容路径，不增加编排权威 |
| `access/` | 21 | 身份、角色、部门、资源/数据库/网络/报告访问控制 |
| `knowledge_base/` | 23 | 知识版本、索引描述、检索用例、保留和可读范围管理 |
| `ingestion/` | 6 | 解析入库、索引重建/发布、状态对账 |
| `model_access/` | 8 | 模型发布、用途、请求上下文和流适配 |
| `data_services/` | 24 | 数据目录、实体/映射注册、受控查询用例与已有管理投影 |
| `conversation/` | 14 | 会话消息、附件管理、短期记忆服务、聊天入口及历史适配 |
| `skills/` | 9 | 已有受管 Skill 的检查、目录、加载和生命周期 |
| `reporting/` | 14 | 报告定义、计划、受控生产协调与版本管理 |
| `observability/` | 11 | 操作记录、追踪、回放、概览与通知 |

这些是源代码职责目录，不是新增的运行层。`knowledge_base` 等功能组仍须服从既定五层职责；`orchestration` 只容纳既有协调实现，不能自行取代 Query Routing 或绕开 Evidence。存量跨层耦合不因换目录自动算修好。

完整原路径与目标路径在[逐文件迁移清单](2026-11-09-code-organization-inventory.csv)中。清单的 hash 记录本轮搬迁时的输入/输出版本，不是共享工作树的实时 hash。每次搬迁检查如下接缝：

1. `from app.application.<模块>`、模块对象导入及 `unittest.mock.patch` / `monkeypatch` 中的字符串引用。
2. API 路由、Domain 中的现有引用、Infrastructure、CLI、脚本、报告 Skill 脚本、测试和回归入口。
3. 用 `Path(... / 'application' / '<文件>.py')` 检查源码的测试。
4. `container.py`、`index_rebuild_service.py`、`business_service.py`、`report_service.py` 的 `Path(__file__).resolve().parents[n]`。增加一层包后增加一级定位，保持原配置和数据根不变。
5. 当前运行指南和入口说明。历史报告保留当时路径和证据，不批量改写成新历史。

高扇入模块仍可搬迁。例如初始静态扫描中 `container.py` 有 105 个引用文件，`chat_service.py` 有 67 个，`plan_executor.py` 有 66 个；因此同步改消费者并跑回归，不保留旧位置的第二份实现。

## 3. 全系统后续放置规划

本节目标路径为后续批次建议，不能解释为本轮已经改好。优先沿现有目录扩展，不一次创建所有空目录。

| 现有对象 | 放置/拆分方向 | 必须一起检查 |
| --- | --- | --- |
| `apps/api/app/infrastructure/office_*.py` | 确认适配职责后归 `infrastructure/office/`，保留文件名 | Office 镜像 COPY、worker 导入、独立构建上下文；现有反向 Application 依赖另列治理，不能直接删掉 |
| `apps/api/app/domain/query/`、`routing/`、`query_routing/` | 先区分旧兼容分类与当前路由合同，再决定是否合并 | 默认/开关回退、冻结路由评测、调用方；不按相似目录名认定重复 |
| `apps/web/src/components/MessageBubble.vue`、`ChatContainer.vue`、`AnswerFooter.vue`、`SessionRail.vue` | 移入现有 `components/dialogue/`，相邻测试同批移动 | `DialogueView.vue`、全局组件引用、测试 mock、滚动/复制/流式输出 |
| `DynamicResultTable.vue` 等跨聊天与报告消费者组件 | 继续公共组件归属，可在有实际同类组件时设 `components/data/` | 历史恢复、聊天和报告入口；不能跟随某一页面搬进私有目录 |
| `views/KnowledgeView.vue`（初始 4,073 行） | 保留页面入口，按上传/版本/检索等可独立职责抽取 | 请求状态、权限、上传任务、刷新恢复；行数仅是审查信号 |
| `views/DialogueView.vue` 与 `stores/chat.ts`、`stores/dialogue.ts` | 保留唯一共享会话状态，按组件和 composable 复用需要拆分 | 请求/会话生命周期、SSE、取消和重载；不生成第二个聊天 store |
| `modules/console/` | 保留功能模块，专属 API/组件/页面继续就近放置 | 全局与控制台 API 不重复创建鉴权客户端 |
| `utils/deliveryStream.ts`、`sseParser.ts` | 是聊天交付流程，迁移前确认共同消费者；不再向 utils 塞完整业务用例 | 实时/历史与共享合同，不仅是 TS 导入 |
| `scripts/verify_*.mjs` | 通用 UI 验证归 `scripts/verification/verify-*.mjs` | `import.meta.url`、工作目录、夹具导入、报告路径、npm 调用 |
| `scripts/audit_*_readonly.py` | 归已有 `scripts/audit/`，保持 snake_case | `parents[n]`、只读控制、测试中 `spec_from_file_location` 路径 |
| `scripts/skills_v1_dsh_agent_worker.py`、`skills_v1_office_operations.py`、`skills-v1-dsh.Dockerfile` | 先作为现有办公镜像构建输入保留；完成镜像入口/清单核对后再规划专属资源位置 | `scripts/release/office_maintenance_bundle.py` 和 `office_bundle_boot.py`，不能作为临时脚本清理 |
| `apps/api/scripts/bootstrap_admin.py` 等 | 保留后端管理入口，复用 Application 用例 | `scripts/start_local.py` 的工作目录和启动命令 |
| 根 `start-dev.ps1`、`start-desktop-dev.ps1`、`scripts/start_local.py` | 保留已公开入口；可抽小实现，不先改用户入口 | Electron `launcher-process.mjs`、Windows 快捷方式、跨平台启动 |
| `packages/shared-types/` | 保持现有双层目录和 exports | `apps/web/vite.config.ts` 的 `@shared` 与 `tsconfig.json` paths；不能照搬 DSH 的三级包目录 |
| 测试与日报 | 正式测试保留现有发现规则，日报归文档；新输出写 `.tmp/verification/` | 不删除冻结评测/历史证据；查清生成方后再迁移旧回放空间 |

源码目录改名与巨型文件拆分分批进行。前者证明导入和资源定位等价，后者才涉及状态归属和内部边界；混在一次大改里会使回归原因难以归属。

## 4. 测试产物与工作区治理

`tests/dsh_comparison_runtime/ws/`、`tests/agent_comprehensive_runtime/ws/`、`tests/ca27/ws/` 是盘点时发现的副本。未逐份检查其来源和可丢弃性，本轮不删除、不移动它们，也不修改副本代码来假装正式源码迁移完成。

后续批次应：

1. 从 `tests/agent_acceptance/` 入口定位具体副本、DB、日志的创建者和读取者。
2. 用同一任务内的运行目录参数把新输出统一到 `.tmp/verification/<task>/<run>/`，保留源夹具和脱敏证据的稳定入口。
3. 明确哪些历史回放测试仍读取旧输出，再安排复制/迁移，不先补一个宽泛忽略规则掩盖误放源码。
4. 收敛根 `conftest.py` 的临时目录策略时保留其 Windows 权限问题规避；验证 `tmp_path`、并行与清理行为。
5. 不自动删除旧原件、真实 DB、冻结评测、回滚脚本。清理动作有独立的对象清单和授权。

## 5. 部署必须单独补齐的接缝

命名规范不能修复以下实际部署缺口。当前没有执行 Docker 构建，也没有证明生产部署可用。

| 项目 | 静态证据 | 补齐要求 |
| --- | --- | --- |
| API/Web 镜像入口 | 根 Compose 与 `deploy/compose/docker-compose.prod.yml` 指向 `apps/api`、`apps/web`，没有对应默认 Dockerfile | 明确可构建的 Dockerfile、基础镜像、锁定依赖、启动命令和健康检查 |
| Web 跨目录依赖 | Vite/TS 通过 `../../packages/shared-types/src` 读取共享合同 | 构建上下文必须能访问 shared-types，或先形成明确打包输入；仅 COPY apps/web 不完整 |
| API 非 Python 资源 | `pyproject.toml` package-data 明确包含业务词典和 reporting templates | 构建包检查模板、字体/图片和词典真实存在，运行不读取开发机目录 |
| Office 构建链 | Dockerfile COPY worker、office operations 和 workbook copy core | 区分构建上下文准备与运行源码路径，维护打包清单，同步验证无网络沙箱和权限 |
| nginx 运行方式 | Compose 用独立 nginx 容器，而 `deploy/nginx/v2.conf` upstream 为 `127.0.0.1:5100/5173` | 同一 Compose 网络内需按实际服务寻址；保持 SSE 禁缓存/禁缓冲，不以本机代理配置代替容器配置 |
| 排除私有文件 | 当前未发现 `.dockerignore`；本轮 wheel 实测含 901 个 `app/tests/` 文件 | 按实际 context 设置排除，镜像不可包含 `.env`、DB、日志、回放副本或开发环境；另核对 wheel 的测试排除规则 |
| 配置和持久化 | `.env` 是当前配置权威；状态/附件/发布/密钥有原控制面约束 | 外置配置和受控持久化挂载，按已有文档备份与恢复；不能全塞镜像 |

这一批的完成标准是干净构建上下文能构建、运行输入完整、服务启动正确、授权/SSE/静态资源可用、持久化数据不随替换丢失。服务重启、生产切换和镜像发布仍遵守当前授权，不因为目录整洁就自动进行。

## 6. 验证、回退与执行顺序

执行顺序：规范及文件映射 → Application 搬迁和调用方修正 → 测试发现/回归 → 前端与脚本小批整理 → 输出目录治理 → 部署构建补齐。每批可独立验证与回退。

后端本批检查：

- 搬迁前后测试发现集合一致，未丢测试；Python 语法与新模块导入有效。
- 路由、控制面、证据、分析、Delivery、历史消息等受影响测试及 `tests/evaluation/` 回归。
- 配置与数据根路径保持等价；API/CLI/启动脚本公共入口没有改名。
- 正式源码无旧 `app.application.<模块>` 引用，需区分历史文档和隔离副本。
- 对照迁移前字节和 AST，除 import、路径字符串、必要的相对层级外不更改执行算法。

计划命令（使用项目虚拟环境，具体结果另记，不把命令列出当运行成功）：

```powershell
$env:PYTHONPATH = (Resolve-Path apps/api).Path
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests tests/evaluation --collect-only -q
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests tests/evaluation -q
```

Windows 测试将 `TEMP` / `TMP` 定向本任务 `.tmp/verification/code-organization/`，不更改系统环境。不调用在线模型。与目录迁移无关的既有失败需用迁移前对应文件回放确认，不仅凭猜测归为旧问题。

回退按本批映射和备份整体恢复文件与消费者。恢复前比较当前文件和本批完成时 hash，遇到后续改动先合并，不用全仓 `git reset`，不覆盖原有未提交工作，不回退业务数据库。

## 7. 本轮验证记录

- 已完成 308 个模块的物理搬迁，Application 根目录只保留 `__init__.py` 和职责 README；16 个包均有明确归属。映射 CSV 是本轮已实施清单，不是自动搬迁工具。
- 同步调整了 964 个既有文件中的引用/路径（包含移动模块自身、测试与当前运行指南），不是新建 964 个文件。963 个 Python 文件逐一做 AST 对照，仅出现允许的导入、源码路径和 `__file__` 层级调整，没有额外算法变更。
- 搬迁前后均发现 898 个测试文件、11,919 项测试，逐文件数量一致。10 处配置/数据根定位逐一核对，移动前后解析到相同位置。
- 本地离线构建 API wheel 成功。包内包含全部 308 个新位置模块，旧位置模块为 0，业务词典和 4 个报告模板资源均存在。这不代表 Docker/生产部署已验收。
- 构建还暴露了既有打包范围问题：wheel 含 901 个测试文件。本轮记录在部署批次，不随目录搬迁修改包分发范围。构建临时 `apps/api/build/` 已移回本任务忽略目录，避免再次污染源码树。
- 普通沙箱的 Windows `socketpair` 阻塞会让 FastAPI TestClient 挂起，独立最小 FastAPI 也复现；不加载项目代码仍阻塞。后续通过工具审核在沙箱外运行本地隔离 pytest，没有改应用网络策略。
- 首批失败四个文件共 100 项测试，在本轮改动前的隔离源码和迁移后源码中均为 83 通过、17 失败，具体失败集合一致。包括旧核验夹具缺少 parts/relations、`ChatModelSources` 测试对象缺少 `instruction_sources`、历史 DTO 预期落后、原文核验模型调用计数断言。未修改这些业务规则或断言来制造通过。
- 目录迁移定向回归与全部 `tests/evaluation/` 入口合计 476 项：443 通过、31 跳过、2 失败。失败分别是 `test_chat_service.py::test_clarify_route_skips_citations`，以及知识发布冻结评测内部调用的 3 个知识变更断言。用迁移前隔离源码执行这 4 个底层断言，全部复现相同失败；不降低评测预期、不改业务行为。冻结评测门禁仍未通过。
- 扩大的全量运行先在 10 项失败处停止并进行对照；排除单独对照的四个文件后继续运行时，共享源码又出现并行变更，因此停止该全量运行，保留 `remaining-tests.log`，改做上述定向检查。不能宣称全量 11,919 项通过，也未完成所有其它业务失败的归因。
- 发现 8 个文件在本轮变换后发生并行修改：附件语义核验器及 7 个相邻测试。未覆盖这些变更；具体 hash 保存在 `concurrent-drift.json`。原 AST 对照和 wheel 构建证明的是本轮目录迁移版本，不能作为后续并行算法改动的验收。再次扫描正式 Python 消费者，没有发现退回旧模块导入路径。
- 共享服务加载、在线模型效果、Web/Electron 真机启动、生产部署未验证。前端/脚本物理归整与部署配置补齐仍按第 3～5 节规划实施，不属于本轮已完成迁移。

本机证据位于 `.tmp/verification/code-organization/`：`applied.json`（变更前后 hash）、`originals/`（原始字节）、`ast-verification.json`、`before-collection.log` / `after-collection.log`、`baseline-comparison.xml` / `current-comparison.xml`、`migration-tests.xml`、`migration-baseline.xml`、`wheel-verification.json`、`concurrent-drift.json`。这些运行产物不纳入提交；原始模型回放内容未输出到本文件。
