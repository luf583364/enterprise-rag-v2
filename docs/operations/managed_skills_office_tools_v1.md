# 企业技能受控 DSH Agent 部署与回退

当前方案见 [Agent ADR](../decisions/2026-10-22-managed-skills-office-agent-v1.md) 与 [API 合同](../api/managed_skills_v1.md)。DSH SDK/runtime `0.2.1rc2` 的官方 `DeepSeekHarness.run` 在既有 Execution 层运行，宿主保留权限、预算、来源和交付控制。确定性 Office 转换、重算、预览继续复用。

## 当前验收状态

2026-10-23 状态为合成闭环部分通过。控制面、聊天、模型 broker、Worker 协议、验证和离线包已有实现与合成回归；Docker、目标 Linux 镜像、primary/Office 资源和实际隔离可用。真实 Agent 使用批准 GLM 的 DOCX/PPTX 与制度对比已通过内容门禁和授权下载，其他格式及完整生命周期仍在验证。不能退回宿主裸跑 Agent 来替代隔离验收。

[真实 Office 操作报告](../reports/2026-10-22-dsh-office-probe.md) 证明了合成文件的确定性转换、重算和预览，模型调用为 0；不证明 Agent 或模型来源边界已通过。完整DSH的120秒旧镜像及240秒候选已通过生产离线CLI导出转入，镜像身份和标签保持不变、未自动激活；尚未断开宿主业务网络演练整体更新回退。最新进度见[同一执行计划](../plans/2026-10-22-enterprise-skills-v1/task_plan.md)。真实业务验收仍暂停。

## 独立更新与最小构建上下文

只在独立更新/构建环境准备 SDK、primary runtime、Office 资源与系统依赖。该环境不挂载业务文件、数据库、任务历史或提供方密钥。构建上下文固定为下面三个文件，不能把仓库根目录、`.env` 或用户目录交给 Docker：

- `scripts/skills-v1-dsh.Dockerfile`
- `scripts/skills_v1_dsh_agent_worker.py`
- `scripts/skills_v1_office_operations.py`

以下为管理员准备候选镜像的示例命令，尚不是本机成功构建记录；在仓库根目录执行时，只复制这三份文件到新建目录：

```powershell
$buildContext = Join-Path $env:TEMP ("dsh-build-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $buildContext | Out-Null
Copy-Item -LiteralPath @(
  "scripts/skills-v1-dsh.Dockerfile",
  "scripts/skills_v1_dsh_agent_worker.py",
  "scripts/skills_v1_office_operations.py"
) -Destination $buildContext
docker build --file (Join-Path $buildContext "skills-v1-dsh.Dockerfile") --tag enterprise-rag-dsh:candidate-0.2.1rc2 $buildContext
docker image inspect --format '{{.Id}}' enterprise-rag-dsh:candidate-0.2.1rc2
```

Dockerfile 在构建阶段显式调用 `--prepare-resources`；任务提交不下载、不安装依赖。使用目标平台资源，不复制 Windows 缓存冒充 Linux runtime。新 SDK/profile 若改变插件集合或资源合同必须重新适配和验收；不自动放行未知插件。

运行前保存实际 `DshOfficeRuntime.manifest()` 检查结果，含精确 image_id、sdk_version、runtime_version、profile_id、resource_hashes 和原始官方资源身份。不得手填 hash 或用 mock 清单替代健康检查。`OFFICE_AGENT_IMAGE` 仅用于选择待登记的候选镜像；已发布版本按 `resource_hashes["dsh-image-sha256"]` 找回原始镜像，缺少旧依赖时明确不可用，不自动换成新 tag。

`OFFICE_ARTIFACT_ROOT` 是现有产物与输入快照存储位置；生产执行与派生操作都使用固定镜像，不依赖宿主 Office Python 或资源缓存。员工不能提交命令、脚本、工具路径或指定提供方地址。

## 离线镜像转移

复用标准 Docker save/load，不创建部署平台。脚本为 [skills_v1_offline_bundle.py](../../scripts/skills_v1_offline_bundle.py)，仅标准库，不导入 API 或读取 `.env`。在已完成构建、隔离与资源检查的环境中，以检查出的真实精确 ID 替换下列占位符；`checked-runtime.json` 必须来自上一节真实检查。

```text
python scripts/skills_v1_offline_bundle.py export --image-id sha256:<64位小写镜像摘要> --runtime-manifest checked-runtime.json --bundle office-bundle-candidate
python scripts/skills_v1_offline_bundle.py import --expected-image-id sha256:<独立批准记录中的同一摘要> --bundle office-bundle-candidate
```

导出目录必须是新目录，固定只有 `manifest.json` 和 `image.tar`。清单记录 `enterprise-office-offline-bundle.v1`、image_id、SDK/runtime、profile、资源 hash、镜像 tar 的 SHA256 与字节数；不复制 runtime 清单中的 skill_files、未知字段或任何仓库文件。镜像本身是否安全仍依赖批准来源与构建审查，hash 只证明完整性。

导入先检查版本、管理员独立指定的精确镜像 ID、完整文件集合、普通文件/无链接、大小与 SHA256。只读取 Docker 归档元数据，不提取归档成员；要求单一精确镜像、Config 摘要匹配、SDK/profile 标签匹配、无 RepoTags 或 OCI tag annotations，拒绝路径越界、额外脚本和未知包结构。随后把同一已核验文件描述符交给 `docker image load`，再 inspect 精确 ID 与 SDK/profile 标签。

导入不运行容器、安装脚本或任务，不下载网络资源，不自动 tag 当前镜像、不发布技能、不授权、不修改配置或切流。导出失败不产生可用清单；导入后核验失败不视为可用版本。当前 CLI 仅接受已实现的 SDK/profile 版本，升级它们须先更新兼容检查并重新验收。

断开业务环境公网后的真实导入、确定性检查、旧版本回退尚未验证。离线更新成功也不代表云模型任务能离线运行。

## 配置、身份与来源前提

- `FF_V2_MANAGED_SKILLS_V1`：目录、导入、检查、发布授权与运行记录。
- `FF_V2_OFFICE_SKILL_EXECUTION_V1`：正式 ScopeGrant 后的受控 Agent 执行与交付。

两枚开关的代码与 `.env.example` 默认 false；本地 `.env` 和 local YAML 当前为 true，example YAML 为 false。YAML 是审计镜像，实际配置以 `.env` 为准。配置/依赖调整后需重启 API，文件值不证明运行进程已加载；本次不自动重启、发布、授权或切流。

需要持久状态库与对应迁移、当前身份和本人会话、shared context/conversation memory、QueryEnvelope、强制资源授权、当前 ModelRequestRuntime、来源/网络绑定以及就绪的精确镜像资源。迁移前沿既有流程备份并在副本演练；保留版本、任务、审计与产物，不能靠删表回退。

只有当前文本、本人附件原件及未截断解析可形成目前支持的 Agent 输入来源集合。宿主每轮核对其 owner/session、版本、hash 和当前权限，完整 messages/tools/工具返回计入模型预算并在凭据读取前及实际发送边界授权。任务内派生内容继承完整来源集合；不自动引入聊天旧历史、其他任务材料或环境 Evidence。

历史分析虽 verified，仍缺完整模型出网来源许可，当前返回 `skill_analysis_egress_unavailable`。自定义导入包缺少受治理的模型输入策略，当前返回 `skill_package_model_scope_unavailable`；导入或绑定适配器不授予其云端运行权。官方 wrapper 与公开参考文件也在每次运行前按原版本核对。

批准 GLM 模型不等于所有资料均可发送。容器无网络仍可能经宿主代理把获准材料发给云模型；若要求业务数据完全不出公网，模型、OCR、文档/图像处理及遥测都须满足内网边界并另行实测，当前不作此承诺。

## 隔离、取消和恢复

执行使用无网络、非特权、只读根文件系统容器，限制 PID、内存、CPU、文件描述符、时间和临时空间；每次独立 `/task`、session、HOME/DSH_HOME。不得挂载宿主项目、用户目录、Docker socket、数据库凭据或模型密钥。profile 关闭默认技能扫描、未批准 Web/下载/安装/遥测；实际网络阻断与运行初始化须分别验证。

服务器在再次授权后将完整任务JSON分片物化至任务目录，生成脚本拼接读取原文及来源定位，避免模型手抄哈希、拆分原始行。`641e4ac7…`候选清单声明`max_task_file_bytes=8388608`，用于承载既有字符额度内的UTF-8材料；单文件256KiB、文件数64及公开包导入检查保持。旧镜像仍按2MiB运行，过大文件材料保留原inline输入路径。此变化不放宽Evidence/Analysis事实与真实字节校验。

官方 SDK 经容器内 loopback 适配发出模型请求，Worker 通过 stdin/stdout 请求宿主 broker；宿主复用已发布模型与 GovernedHTTP，不把提供方 URL/key 交给 Worker。GLM 关闭 thinking，普通生成接口不受新 tool-turn 分支影响。未知请求字段、替换模型/接收方、不可解析工具参数或越预算输出明确拒绝，无隐式模型回退。

Worker metadata 输出预算上限为 32768 token，实际仍取已发布模型、绑定、单次请求及 Worker 上限的较小值；不得因 SDK 参数归一化扩大额度。全量工具定义和消息历史都占用上下文，不截断后伪称满足原始来源要求。

真实 GLM 多轮办公耗时超过原 115 秒 worker 截止，现准备独立 240 秒候选镜像；旧镜像保留120秒。总预算仅注入办公 PlanExecutor，普通请求上限不变，最多16次模型请求、每次90秒且不能超过剩余时间。`/task` 与 `/tmp` 的独立限额 tmpfs 显式允许执行，供官方SDK解包原生库；仍有 nosuid/nodev、UID10001、无能力、只读根目录和无网络，不能把 noexec 当作解释器任务的隔离边界。

取消和超时核对并删除带 run 身份的实际容器，再进入终态；重启恢复确认旧容器停止，迟到文件不能发布。清理无法确认时停止模块接纳新任务，保留未完成记录和普通聊天。不能只凭 API 请求结束或子进程退出码宣称清理成功。

正式API取消和独立服务进程崩溃恢复已用真实SDK容器实测。取消后宿主在消息等待和模型调用返回边界重查状态；已在途的远端请求不能撤回，终态须等待本任务清理。恢复验收分别记录自然退出、冻结专属Worker再终止宿主的故障注入；新进程正式recover确认清理、持久失败、下载拒绝并重新接纳任务。证据见[执行记录](../plans/2026-10-22-enterprise-skills-v1/progress.md)，不代表已重启线上API。

PDF/PNG 等派生容器按产物根目录的摘要标记部署范围，启动与关闭时检查范围标签、运行身份和实际容器名后回收，覆盖已经终态主任务的遗留派生容器。当前调度器使用单个 API 协调进程，同一状态库/产物目录不能启动多个独立协调器；多进程租约调度不在 V1 范围。清理接线与真实进程中断/重启实验分别报告。

## 候选版本、验证与回退

按“导入/官方登记 → 兼容检查 → 本人合成材料真实试跑 → 文件与事实验证 → 发布 → 显式授权 → 员工选择 → 当前权限下载”验收。会议纪要、制度对比、已验证分析报告是初始适配器；报告当前仍被来源许可阻断。检查、fixture 或文件生成成功不能代替真实试跑。

2026-10-23，`641e4ac7…` 候选已在隔离合成库完成真实批准 GLM 的 DOCX 管理员试跑、发布授权和员工 DOCX/PPTX 生成，原件/PDF/PNG 下载及跨账号/会话/撤权拒绝均有证据。新候选仅由验收脚本显式选择；本地 `.env` 未新增 `OFFICE_AGENT_IMAGE` 覆盖，默认 `enterprise-rag-dsh:0.2.1rc2` 标签仍保留旧镜像，未迁移 live 库或部署切流。详细成功、失败和待验收项见[执行记录](../plans/2026-10-22-enterprise-skills-v1/progress.md)。

初版只交付通过严格原文摘录或确定性文本差异核对的内容，不支持任意 paraphrase。Agent 可编写、修复与预览文件，但正文、数字、单位、否定和来源定位必须保留；未知负责人/日期为“待确认”。独立检查实际文件 bytes，candidate.json 和成功文本都不是事实证明。PDF/PNG 派生失败明确返回，不能冒充已验收预览。

更新创建候选版本，固定技能 pin、镜像 ID、SDK/profile 与资源 hash。新版本需相同合成案例、权限/取消/事实验证及兼容检查；旧任务继续使用原依赖，回退期保留旧镜像和资源。离线加载不改变当前已发布版本。回退首先关闭执行开关并协调重启，必要时关闭目录开关；保留普通问答和原 prompt 快捷入口。回退后仍不得绕过当前撤权或公开候选产物。

阶段推进前补齐真实 Agent、Worker 网络拒绝、代理允许/拒绝及后续工具结果来源、跨账号/会话、运行中撤权、取消/超时/恢复、幂等、旧 pin 保持和离线更新回退证据。负责人对权限/来源边界的独立理解尚未确认；用一次运行中撤权的实际案例核对，不以测试通过代替产品或理解验收。
