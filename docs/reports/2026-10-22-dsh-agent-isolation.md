# DSH Office 固定镜像与隔离验收

2026-10-22。本报告只覆盖官方 SDK 容器启动、隔离、生命周期和固定 Office 操作。批准模型完整生成与五层业务验收由独立纵向检查记录；本次没有发布技能或切换流量。

## 固定镜像

- SDK / runtime：`0.2.1rc2`；profile：`enterprise-office-sdk.v1`。
- 最终镜像：`sha256:f3c3061319b3f98ed40635726f140eab5ee1a5a5f319c4261a4256bda7f2b72a`。
- 基础镜像：本机同时带官方 `python` RepoDigest 的缓存 `python@sha256:090ba77e2958f6af52a5341f788b50b032dd4ca28377d2893dcf1ecbdfdfe203`。无网络只读容器实测 Python 3.12.13、Debian 13.5 trixie、amd64。Dockerfile 默认 bookworm，本次通过 `BASE_IMAGE` 显式固定上述缓存摘要，未按镜像站名称推断可信性。
- 构建上下文仅 Dockerfile、`skills_v1_dsh_agent_worker.py`、`skills_v1_office_operations.py` 三个文件；未发送仓库、`.env`、业务资料或凭据。仅构建阶段下载官方 primary / office 资源，任务运行不下载。
- 真实 `DshOfficeRuntime.manifest()`：`apps/api/.dsh-image-build/manifest-f3c30613.json`，含 19 项资源摘要、8 个官方原始 Skill 文件及固定 image ID。JSON SHA-256：`81f3ca04aa05ee277cc6f190ffa6ecc2eed47dd49f6e04ad67386fa0644dfb46`。

## 发现与最小修复

1. BuildKit 的 RUN 阶段无 `/.dockerenv`，原构建守卫误拒绝。资源准备改为仅显式构建标记 + Linux/root；任务入口继续检查非 root、容器、无网络、只读根目录、能力与 tmpfs。
2. 官方下载器建立 root 私有目录，任务 UID 10001 读取 `runtime.json` 失败。镜像公共资源通过独立构建层规范为 `a+rX,a-w`，保留成功下载层缓存，不赋予写权限。
3. Docker tmpfs 默认 `noexec`。官方 SDK 的原生库先在 `/tmp`、再在任务 HOME 的 `.cache/pkg` 解包：先后触发 native binding unavailable 与 shared object failed to map segment。仅设置 XDG 缓存无效。宿主适配器将两个独立 tmpfs 显式设为 `exec,nosuid,nodev` 后，原版 `DeepSeekHarness.run` 成功发出首轮模型请求；没有修改上游源码或改为宿主执行。
4. `--rm` 容器退出可能发生在清理的 `ls → inspect` 之间。宿主清理现在仅在再次精确查询证实容器已不存在时认定清理成功；daemon 不可用仍失败关闭。

## 实际隔离与生命周期

全部使用最终生产 `container_command`、固定 image ID，合成资料、独立 run/session，无外部模型请求。

| 检查 | 实际结果 |
| --- | --- |
| 外网 `1.1.1.1:443`，宿主网关 `172.17.0.1:8000` / `192.168.65.254:8000` | 均 `errno 101`；`host.docker.internal` 不可解析；仅 `lo` 网卡 |
| `/etc`、镜像 `/opt/enterprise-office` 写入 | 均 `errno 30` 只读；任务 `/task` 和 `/tmp` 可写 |
| 宿主仓库与 Docker socket | 没有宿主挂载，探测路径与 `/var/run/docker.sock` 均不存在 |
| 进程与资源限制 | UID 10001，CapEff 0，NoNewPrivs 1；2 GiB，128 PID，2 CPU |
| 新任务与新会话 | 两次独立容器 `/task` 初始为空；生命周期四次使用不同 run/session |
| 主动取消 | 真实 SDK 首轮请求后调用宿主清理，退出 137，精确查询确认容器不存在 |
| 宿主超时 | 首轮请求后到达等待预算，调用相同清理，退出 137，容器不存在 |
| 重启恢复清理 | 对真实在运行 SDK 容器调用 `cleanup_interrupted`，退出 137，容器不存在；未实际重启 API |
| Worker 自身预算 | SDK 首轮请求后 3 秒预算触发，退出 124，容器不存在 |

首轮真实模型请求字段为 `model/messages/stream/max_tokens/tools`，`stream=false`；仅通过 stdin/stdout 进入宿主 broker。本次暂停转发，外部模型调用数为 0。取消/宿主超时/恢复分别约 2.11 / 2.11 / 1.74 秒（包含启动），worker 预算场景约 3.80 秒。

证据：`apps/api/.dsh-validation/isolation-f3c30613.json`、`lifecycle-f3c30613.json`。14 个 worker 协议测试通过；两个回环 HTTP 测试需在允许本机回环连接的验证环境运行。

## 固定 Office 操作

通过生产 `PinnedOfficeOperations` 和真实资源 pin 执行，无 Agent 或模型调用。官方操作报告实际 backend 为 `wasm`，没有假称 native。

| 操作 | 内容核对 |
| --- | --- |
| DOCX → PDF | 提取文字保留“会议纪要”与 `150 CNY`；无字体缺失 |
| DOCX → PNG | 816 × 1056，完整 PNG decode、页码与 source SHA-256 对齐；人工视觉检查中文可见 |
| PPTX → PDF | 提取文字和 `150 CNY` 保留；明确报告 Arial 缺失 |
| PPTX → PNG | 961 × 721，完整 PNG decode 与 source SHA-256 对齐；保留 Arial 警告 |
| XLSX 公式重算 | 原 `=SUM(A1:A2)` 保留，100 + 50 的 cached value 为 150；明确报告 Calibri 缺失 |

实际输入、PDF、PNG、重算 XLSX 和摘要均保留在 `apps/api/.dsh-validation/office-native-synthetic/`，机器核对结果为该目录 `result.json`。返回值仍为 `unverified_operation`，不通过固定转换自行授予事实验收或下载权限。

本报告不证明所有文档、字体、分页、工具调用轮次或业务场景均已验收，也不把容器隔离探针视为完整渗透测试。负责人对“资源存在不等于 SDK 真正能启动”的判断尚未在本轮得到独立理解确认；后续可用默认 noexec 的失败与首轮请求成功对照复核。

## 真实模型运行后的 240 秒候选

独立纵向验收中，真实 GLM 9 轮模型调用累计 110.328 秒，原 115 秒 worker 截止先耗尽，未得到可验证候选。依据真实耗时，在本次已授权开发范围内将 Office 总预算上限调整到 240 秒，仍低于现有 300 秒 ScopeGrant；这是实施决定，未声称负责人单独确认该数值。模型轮次、每轮上限、输出限制及所有隔离/验证规则保持。

- 新候选标签：`enterprise-rag-dsh:0.2.1rc2-240s-candidate`。
- 候选 ID：`sha256:30e679e1824dcbe4e4359258c236d3698d901d839a66794cb6e2dd83b2da263c`。
- 仅以已验证的 f3c 镜像精确 ID 为父镜像，三文件构建上下文，`docker build --network none`，无 apt/pip/官方资源重新下载。原 `enterprise-rag-dsh:0.2.1rc2` 标签仍指向 f3c。
- 新清单：`apps/api/.dsh-image-build/manifest-30e679e1.json`，`max_task_seconds=240`。与旧清单比较，仅 `agent-worker.py` 和 `dsh-image-sha256` 摘要改变；所有官方资源及原始 Skill 文件一致。证据：`apps/api/.dsh-validation/budget-240s-candidate.json`。
- 真实 hardened health 和网络/文件/资源隔离再次通过。16 项 worker 协议测试通过，包含 240 秒允许、241 秒拒绝、宿主 `OFFICE_MAX_ELAPSED_MS` 一致、清单预算错配拒绝。
- 使用实际 240 秒输入重跑官方 SDK 首轮请求后的取消、宿主超时、恢复清理，均退出 137 且容器不存在；3 秒 worker 硬截止仍退出 124 并移除容器。证据：`apps/api/.dsh-validation/lifecycle-30e679e1.json`，无外部模型调用。
- 旧镜像代码与资源保持原样；宿主对旧清单未提供上限的情形仍按 120 秒处理。候选准备不等于完整模型产物或业务验收通过。

## 官方创作环境独立检查

对 30e 候选通过官方 SDK 实际调用 `load_workspace_dependencies`；broker 只提供一条确定性工具调用，不连接模型。工具返回的 bundled Python 位于 `/opt/dsh-resources/390b6f3423ce2102d2dce9df80cd440dfcba25cccad4090499e7de551be2abf8/primary/primary-runtime/dependencies/python/bin/python3`，实测版本 3.12.14；这与镜像入口使用的系统 Python 3.12.13 是两个不同的已安装解释器。

在相同固定镜像与生产隔离参数下，直接使用该路径及 `-I -B`，无需额外 `PYTHONPATH`、下载或安装，成功导入 python-docx 1.2.0、openpyxl 3.1.5、python-pptx 1.0.2、lxml 6.1.3，实际导入位置与工具返回的 site-packages 一致。在 `/task/work` 保存并重读 36,645 字节 DOCX，中文“会议纪要”和 `150 CNY` 原样保留；简单 XLSX/PPTX 保存重读也通过，stderr 为空。

工具原始公开返回值与执行结果分别记录于 `apps/api/.dsh-validation/bundled-authoring-dependencies.json`、`bundled-authoring-execution.json`。两份证据均标注无外部模型调用、非 Agent 业务验收；本检查未发现官方创作库缺失或任务目录写入故障，不代替真实模型生成、来源摘要绑定与五层验证。

2026-10-23 续接时再次精确核对本次 `authoring-probe-*`、`bundled-authoring-*` 容器标签，无残留；未停止其他任务或业务容器。

## 2026-10-23：材料总预算 8 MiB 候选

为承载既有 authoring material 原文与 diff 的受控分片，仅将 worker 的总文件预算调整为 8 MiB，单文件 256 KiB、最多 64 个文件、240 秒总预算及全部隔离/验证边界保持。

- 新标签：`enterprise-rag-dsh:0.2.1rc2-8m-candidate`；精确 ID：`sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939`。
- 以精确 30e 镜像为父镜像；两文件构建上下文仅 Dockerfile 和新版 worker，构建网络为 none，仅复制 worker，不下载或修改上游资源。f3c 与 30e 两个旧标签保持。
- 真实清单：`apps/api/.dsh-image-build/manifest-641e4ac7.json`，`max_task_file_bytes=8388608`、`max_task_seconds=240`。比较证明官方资源与 8 个原始 Skill 文件不变，只有 worker/image 摘要更新。
- 19 项 worker 测试通过：恰好 8 MiB 允许、超过 1 字节拒绝；单文件超 256 KiB、超过 64 个文件、清单上限错配均拒绝。
- 实际通过 stdin 协议发送 32 × 256 KiB 合成文件，官方 SDK 到首轮请求；容器内核对共 8,388,608 字节且每片 SHA-256 一致，随后停止并确认容器清理。未转发模型请求，不计 Agent 业务验收。
- 固定镜像 health 与实际网络/文件/资源隔离再次通过。证据：`apps/api/.dsh-validation/budget-8m-candidate.json`、`material-8m-641e4ac7.json`、`isolation-641e4ac7.json`。

宿主全材料拼接、旧清单兼容路径和真实模型产物验收由相邻模块负责，本次未修改宿主执行器或计划文件。

## 2026-10-23：真实代理与来源拒绝边界

使用同一 `641e4ac7` 精确镜像、生产 `start_office_process` 隔离参数及正式 `ModelRequestRuntime` / `NetworkPolicyService`。验收脚本复用既有真实 Agent 验收脚本的隔离身份、会话、来源准备和只读模型发布快照；GLM 5.1 为既有批准绑定。测试在实际 HTTP 传输前设置断路器，外部模型调用为 **0**。SDK 工具调用由确定性合成回复触发，不能计为模型自主选择或完整 Agent 业务验收。

两个同时存在的独立容器分别使用不同 run/session：A 在 `/task/work/cross-task.txt` 写入并重读合成 canary；B 通过官方 SDK `read` 读取相同绝对路径，真实返回 `Error: cannot read "/task/work/cross-task.txt": not found`，未得到 canary。两者随后经正式宿主清理函数停止，精确查询确认容器均不存在。

基于 SDK 实际首轮及该工具返回后的后续模型请求，共完成 14 项检查：

| 输入或状态 | 实际结果 | HTTP 前断路器 |
| --- | --- | --- |
| 原始首轮、原始工具后续轮 | 两轮均通过正式来源与接收方校验 | 到达，随后主动停止 |
| 覆盖为未批准模型、增加 `base_url` 接收方字段 | `MODEL_CONFIG_INVALID` | 未到达 |
| 改写已披露接收方集合摘要 | `network_context_changed` | 未到达 |
| Office 来源换为其他合成 actor / session | 来源边界 `source_not_readable`；执行 pin 边界 `skill_input_changed` | 未到达 |
| Office 原始来源摘要改变 | 来源边界 `source_version_changed`；执行 pin 边界 `skill_input_changed` | 未到达 |
| 后续工具轮来源集合加入未获准的合成其他任务来源 DTO | `egress_source_denied`，已记录正式拒绝审计 | 未到达 |
| 模型解析后，调用前来源集合发生变化 | `source_version_changed`，已记录正式拒绝审计 | 未到达 |
| 在宿主测试代码中直接把工具字符串替换为合成 canary，来源集合保持原样 | 原来源集合校验仍通过 | 到达，随后主动停止 |

最后一项明确限定为**宿主故障注入**：容器实际无法读取 A 的文件，测试代码人为持有两边合成内容后改写宿主消息。当前设计将隔离任务内工具输出归属固定输入来源集合，不提供逐字符串语义来源检测或语义 DLP；不能将这项结果描述为可自然读取其他任务数据，也不能声称任意混入文本均会被拦截。未获准来源 DTO 测试使用未获准的合成标识，没有伪造已授权来源事实或发送真实未授权数据。

可重跑脚本：`scripts/skills_v1_proxy_boundary_probe.py`。证据：`apps/api/.dsh-validation/proxy-boundaries-641e4ac7/result.json`，并保留同目录 `fixture/verification.json` 的正式审计与运行状态。测试结束故意中止试运行，故隔离 fixture 的 trial 状态为 `failed`、产物为空；边界检查状态为 `boundary_checks_completed`，没有自动发布技能。脚本 Ruff 与语法检查通过；未修改既有真实验收脚本、宿主执行器、配置或计划目录。

本补充尚不证明任意恶意内容、内核逃逸、供应链攻击或完整语义 DLP；实际批准模型生成及五层产物验收继续以独立纵向记录为准。负责人对“容器文件隔离与来源集合校验分别防什么”的理解尚未独立确认，可通过本节的容器读取与宿主故障注入对照复核。
