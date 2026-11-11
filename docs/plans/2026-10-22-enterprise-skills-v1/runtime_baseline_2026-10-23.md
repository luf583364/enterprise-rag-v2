# 阶段 0：运行基线核对（2026-10-23）

核查窗口：2026-10-23 10:04–10:18，UTC+08。仅核对运行状态与配置；Docker 恢复后运行既有精确候选镜像的无模型健康检查。不重启共享服务，不迁移运行库，不改镜像标签或配置，不读取/输出凭据。

## 代码基线与并行环境

- 工作区：`E:/TraeWorkStation/enterprise-rag-v2`。
- 初查 HEAD：`e1b61af64baaaba9335bf71750bb554c5d9393e9`，分支 `feature/chat-screenshot`。
- 根代理按用户指令保存基线后，本报告对应 HEAD：`c9bc4377146f417715803001cfd493688850e9cf`，分支 `codex/enterprise-office-skills-v1`。本核查代理没有执行 Git 写操作。
- `git worktree list` 初查共 14 个工作树，包括 `.tmp/main-regression-20261020`、`.tmp/enterprise-agent-integration-20261022`、`.tmp/data-service-hub-ui`、其他 Codex/Claude 工作树。存在工作树不等于该目录正在提供服务；禁止批量清理。
- 宿主进程列表发现当前工作区 API、Vite、Electron 与多组 `scripts/mcp/readonly_server.py`。未见其他工作树提供 API/Vite 的证据，不据此宣称已排除所有后台任务。

## 当前前后端服务

| 项目 | 实际观察 | 证据边界 |
| --- | --- | --- |
| API | `127.0.0.1:5100`，PID `11104`，父 PID `27236` | 宿主 CIM 与监听端口相互对应 |
| API 启动命令 | 本工作区 `.venv/Scripts/python.exe -m app.main --no-reload`；实际子解释器 `E:/python3.12.8/python.exe` | 启动时间 `2026-10-23 08:43:25 +08`；磁盘后续修改不会由 reload 自动加载 |
| API 存活 | GET `http://127.0.0.1:5100/health` → 200，`{"status":"ok","version":"0.0.0"}` | 仅存活，不是完整能力就绪，更不能确认进程加载了当前提交 |
| 前端 | `127.0.0.1:5173`，PID `28124`；命令指向本工作区 `apps/web/node_modules/.../vite/bin/vite.js` | 前端首页 GET 200；没有浏览器业务验收 |
| 前端代理配置 | 磁盘 `apps/web/vite.config.ts` 默认 `http://127.0.0.1:5100` | `VITE_DEV_API_PROXY_TARGET` 可覆盖；未读取现进程内存环境 |

首轮沙箱 CIM 返回不可访问，沙箱 Get-Process/netstat 空结果；随后提升至宿主只读查询确认上述服务存在。不得将沙箱可见性限制解释成服务停止。

没有调用 `/readyz`：该路由会执行 `get_container()`，可能触发运行容器构造，不能把此操作当成严格无副作用读取。也没有注入现有 Python 进程检查模块/配置，因此现进程的实际 `app.__file__`、Settings 缓存、环境变量覆盖仍未确认。

## 配置与迁移（只读）

在独立审计进程中，以当前工作区 `apps/api/.venv/Scripts/python.exe -B -` 导入正式 `get_settings()`、`FeatureFlags()`，只打印以下允许字段：

| 字段 | 本次新进程解析结果 |
| --- | --- |
| 配置实现 | `apps/api/app/core/config.py` |
| dotenv | 仓库根 `.env` |
| 持久化 | `sqlite` |
| 数据库 | `sqlite:///E:/TraeWorkStation/enterprise-rag-v2/data/app.db` |
| `FF_V2_MANAGED_SKILLS_V1` | true |
| `FF_V2_OFFICE_SKILL_EXECUTION_V1` | true |
| `OFFICE_AGENT_IMAGE` 最终值 | `enterprise-rag-dsh:0.2.1rc2` |
| 审计进程四项相关环境覆盖 | 无（DATABASE_URL、OFFICE_AGENT_IMAGE、上述两开关） |

这些是当前磁盘配置经正式解析所得，不冒称是 08:43 启动进程的内存配置。没有打印完整 Settings、完整 `.env`、模型密钥或凭据。

数据库使用 `sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)`，随后 `PRAGMA query_only=ON`。仅执行：

```sql
SELECT version_num FROM alembic_version;
SELECT name FROM sqlite_master
WHERE type='table' AND (name LIKE '%skill%' OR name LIKE '%office%')
ORDER BY name;
-- 下列四张表分别读取总数，无行正文：
SELECT count(*) FROM managed_skills;
SELECT count(*) FROM managed_skill_versions;
SELECT count(*) FROM managed_skill_runs;
SELECT count(*) FROM managed_skill_grants;
```

结果：运行配置指向的库 revision 为 `20261022_0059`；`alembic.script.ScriptDirectory.from_config(...).get_heads()` 返回唯一 head `20261022_0059`，两者一致。五张表 `managed_skills`、`managed_skill_versions`、`managed_skill_package_files`、`managed_skill_runs`、`managed_skill_grants` 均存在；上述四个 COUNT 均为 **0**。

这解释了当前企业技能目录为空：旧合成验收并没有把技能、发布授权或任务写进该库。没有执行 `alembic upgrade`，也没有执行会加载 `alembic/env.py` 的普通 current 命令；当前 env.py 含目录创建逻辑，本次直接只读查询 revision。

## Docker 恢复后的最新实测

10:05 宿主 Docker 查询曾返回 Server null、找不到 `dockerDesktopLinuxEngine` 管道。用户随后启动 Docker Desktop；**以下 10:16–10:17 复核结果取代早先不可用状态**。

- Docker Desktop：`4.90.0 (238679)`；Client/Engine：`29.7.2`，API `1.55`。
- Context：`desktop-linux`；Engine linux/amd64，WSL2 kernel `6.6.87.2-microsoft-standard-WSL2`。
- 已有 WeKnora、RAGFlow、Redis/Valkey、MySQL、Postgres、MinIO、Elasticsearch 容器运行；没有停止、重启、修改它们。
- `docker image inspect sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939` 成功，标签声明 SDK `0.2.1rc2`、profile `enterprise-office-sdk.v1`。
- 默认 `enterprise-rag-dsh:0.2.1rc2` **仍指向** `sha256:f3c3061319b3f98ed40635726f140eab5ee1a5a5f319c4261a4256bda7f2b72a`。候选存在且通过检查，不等于默认服务已切换；本次未改 tag/config。

### 现有正式健康检查

在执行前检查该 health 名称不存在；复用 `apps/api/app/infrastructure/office_dsh_executor.py` 的 `DshOfficeRuntime(candidate_image).manifest()`，未复制 Worker 或自制健康替代品。既有实现使用：`--pull=never`、`--network none`、`--read-only`、`--cap-drop ALL`、`no-new-privileges`、UID/GID 10001、2 CPU/2 GiB、128 PID、私有 task/tmp tmpfs、无宿主挂载，运行 `--health` 后自动清理。

实测完成时间：**2026-10-23T10:17:45.300330+08:00**。

| 检查 | 结果 |
| --- | --- |
| 精确 image | `sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939` |
| SDK/runtime | `0.2.1rc2` / `0.2.1rc2` |
| profile | `enterprise-office-sdk.v1` |
| 任务预算 | 240 秒、8,388,608 字节 |
| 资源清单 | 19 项 hash，与磁盘候选清单逐项全等 |
| 技能 | office、office-docx、office-xlsx、office-pptx、office-export-pdf、office-recalculate、office-render；另 1 份 sidecar 参考文档 |
| 模型调用 | 0 |
| 清理 | 正式 finally 清理结束；再次按精确 health 名查询，返回空 |

磁盘清单 `apps/api/.dsh-image-build/manifest-641e4ac7.json` 当前 SHA256：`5aec31710762c1d4b5e722cec4aa8e6af881b5ef4a4c5ae97e69df930e18fc13`。Worker health 执行容器约束检查、运行资源检查、Worker hash 与技能内容 hash 检查；没有执行办公任务、转换、模型或真实数据。

主 `.venv` 中没有 DSH SDK/runtime 分发包；隔离 `.venv-dsh` 中两包元数据均为 `0.2.1rc2`。容器执行方案不要求主 API 环境也安装 SDK，不能据此判定缺陷。

## 本次命令索引与限制

1. `git rev-parse HEAD`、`git branch --show-current`、`git worktree list`：初始及保存基线后身份。
2. 宿主 `Get-CimInstance Win32_Process`：仅相关 PID/项目启动命令；`Get-NetTCPConnection -State Listen`：筛选相关端口。无关命令省略，不输出凭据。
3. `Invoke-WebRequest -UseBasicParsing`：GET `/health` 与前端首页，8 秒超时。
4. Python `-B`：正式 Settings 安全字段投影、只读 SQLite revision/表名/COUNT、Alembic ScriptDirectory heads。未创建应用容器。
5. `docker version --format`、`docker ps --format`、两次 `docker image inspect`：Engine、候选与默认标签身份。
6. Python `DshOfficeRuntime(...).manifest()`：既有无模型、无网络健康检查；只打印版本、资源数量、清单相等布尔值和技能路径，不输出 base64 资源内容。

目前已证明前后端存活、配置库迁移匹配、目录库为空、Docker 已恢复、精确候选健康通过。未证明现有 API 已加载最新补丁或候选镜像，未完成业务任务验收；普通问答、管理员试跑、真实 Agent 生成/下载需在后续各自授权边界内验证。不存在本次新增付费模型调用、业务数据读取、运行库写入或生产发布。

## 10:33 当前固定工具重验（新的实际输出）

新证据目录：`docs/reports/skills-v1-synthetic/fixed-office-20261023/`；可重复探针 `probe.py`，本次结果 `verification.json`。执行命令：

```powershell
apps/api/.venv/Scripts/python.exe -B docs/reports/skills-v1-synthetic/fixed-office-20261023/probe.py
```

探针复用当前 `DshOfficeRuntime` / `PinnedOfficeOperations`，每次操作使用正式隔离 Docker 路径与精确 `641e…6939` 镜像；内部运行镜像已打包的 `skills_v1_office_operations.py`。没有直接运行旧 `skills_v1_dsh_probe.py` 的宿主 Office 分支。宿主仅做输入/输出解包核验，不运行 Office CLI、DSH runtime 或模型。

合成输入复用 `apps/api/.dsh-validation/office-native-synthetic/input.docx` 和 `input.xlsx` 的字节，并在执行前重新检查真实内容：DOCX 标题为“会议纪要”，正文为 `Synthetic delivery amount: 150 CNY`；XLSX A1=100、A2=50、A3=`=SUM(A1:A2)`，原缓存值为空。复用的是测试材料；旧转换产物和旧结果标记没有参与本次判断。输入 SHA256 与原件不变检查保存在新 JSON。

执行窗口 `2026-10-23T10:33:25.247248+08:00` 至 `10:33:37.463711+08:00`：

| 操作 | 新产物与实际核验 | 实耗 |
| --- | --- | --- |
| DOCX→PDF | `docx_pdf-1.pdf`，16,989 字节、1 页；重新用 PyMuPDF 提取实际 PDF 正文，包含完整事实 `Synthetic delivery amount: 150 CNY` | 4.179 秒 |
| XLSX 重算 | `xlsx_recalculate-1.xlsx`，6,274 字节；重新用 openpyxl 以 data_only 与公式模式分别读取：A1=100、A2=50、A3 缓存=150，公式仍为 `=SUM(A1:A2)` | 3.146 秒 |
| DOCX 渲染 | `docx_preview-1.png`，11,372 字节、816×1056；PIL 完整解码成功，人工查看中文标题与英文事实清晰可见、未截断 | 3.531 秒 |

三项 backend 均为 `wasm`。XLSX 重算报告 `missing_fonts=["Calibri"]`，已保留该降级，不宣称复杂版式一致；DOCX 两项 missing_fonts 为空。所有返回字节 SHA256 已独立重算且与返回声明一致，来源摘要与输入一致。原始两文件未改变，本次 namespace 的残留容器列表为空，模型调用 0。

结果标为 **`passed_fixed_operations_only`**：证明这份合成 DOCX 的转换/预览和这份已知答案 XLSX 的重算实际通过。它不能代替官方 Agent 生成、跨文件填表、复杂公式/图表、全部字体、多个页面或真实业务质量验收；没有切换默认 tag、改共享配置、写运行数据库或重启共享服务。

## 10:50 有界 profile 修复与独立候选

主线程本轮真实 DOCX 试跑 `docs/reports/skills-v1-synthetic/phase1-20261023-docx/verification.json` 的准确失败码为 `OFFICE_MODEL_CALL_BUDGET_EXCEEDED`：16 轮模型均成功，模型合计 150.234 秒，没有返回候选。`todo_write` 在第 6、9、11 轮各独占一轮，分别耗时 5.578、6.344、7.953 秒，共 19.875 秒。此处是模型调用次数耗尽，不是 240 秒墙钟超时；删去冗余待办工具可减少一种无必要调用，但不能保证任务总轮数必然减少或业务成功。

官方 `0.2.1rc2` 默认 profile 单独注册 `tool-todo`，上游 `agent-loop` 另行注册。最小修复只把 `scripts/skills_v1_dsh_agent_worker.py` 的 `tool-todo` 从允许集合移入已知但禁用集合。完整 `KNOWN_PLUGINS` 保持一致，既有 SDK/profile 漂移门禁仍启用；未复制修改上游循环、提高预算或替换工具框架。现有 `test_office_dsh_agent_worker.py` 补充禁用断言，同时保留全部已知 ID 和 agent-loop/办公工具启用检查。

测试命令（普通系统 pytest 临时目录存在 ACL 问题，改用独占新目录；并非修改业务代码绕过失败）：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_office_dsh_agent_worker.py -q --basetemp apps/api/.pytest-tmp-worker-notodo-20261023
```

结果 **19 passed**。初次沙箱测试在 test.env 创建处失败；宿主默认 pytest temp 有两个 setup PermissionError；上面指定独占目录后全部通过。

离线构建沿用既有增量候选方式：仅 Dockerfile 和两个 Worker 脚本进入 `apps/api/.dsh-image-build/candidate-0.2.1rc2-no-todo-20261023/`，上下文 42.35 kB；FROM 固定 `641e…6939`，没有安装或下载。构建时断言 SDK/runtime/profile/预算与已有清单一致，固定 Office operations 脚本 hash 未变，只更新 Worker 与 profile-policy 内容 hash。

```powershell
docker build --network=none --pull=false -f apps/api/.dsh-image-build/candidate-0.2.1rc2-no-todo-20261023/skills-v1-dsh.Dockerfile -t enterprise-rag-dsh:0.2.1rc2-no-todo-20261023-candidate apps/api/.dsh-image-build/candidate-0.2.1rc2-no-todo-20261023
```

- 新独立候选：`sha256:c36dac09488f1a6855afb5ddf17b5b011e34127a6cf2c09853d012fae7ac3675`。
- 正式健康清单：`apps/api/.dsh-image-build/manifest-c36dac09.json`。
- 与 641e 候选相比，资源仅 `agent-worker.py`、`profile-policy`、`dsh-image-sha256` 三项变化；其余资源逐项相等。SDK/runtime `0.2.1rc2`、240 秒和 8 MiB 保持。
- 10:50:51 实际官方 SDK 依赖检查：使用正式 `container_command`、合成 prompt/会话和精确技能文件，运行 Worker 到首个 `model_request`。请求实际工具列表为 bash、edit、glob、grep、job_kill、job_list、job_output、load_workspace_dependencies、read、read_image、skill、working_directory、write；不存在 todo_write/todo_read。说明移除该插件后 SDK 与上游循环仍能启动到模型边界。
- 宿主没有转发任何请求，也没有注入 Mock 成功回复；stdin 关闭使 broker 在边界停止，退出码 1 为预期。结果标记 `profile_bootstrap_verified_only`，模型调用 0，专属容器 finally 清理确认。证据：`apps/api/.dsh-image-build/profile-notodo-20261023.json`。

默认 tag、`.env`、运行服务和旧镜像均未修改。此候选交给主线程做真实 Agent 验收；单测与启动检查不能证明自然模型行为、文件生成或业务质量已通过。

## 管道断开后的超时分类修复

本轮 `phase1-20261023-docx-no-todo/verification.json` 显示管理员阶段 `delivery_ready`，员工阶段失败为 `ConnectionResetError`，清理已确认。该记录未保存进程退出码；容器已清理，不能事后宣称实际退出 124。员工耗时接近预算仅是定位线索，不是超时退出证据。

当前 Worker 定时器触发 `os._exit(124)`；宿主原先仅在 stdout EOF 后检查该退出码。若 Worker 在宿主等待模型期间退出，返回模型响应时 stdin write/drain 可先抛 `ConnectionResetError` 或 `BrokenPipeError`，跳过既有 EOF 分类。因此在 `DshOfficeExecutor.execute` 异常边界补齐同一判断：

- 优先保留已发生的取消；不会误写为超时。
- 只对这两种管道断开异常额外等待 **最多 1 秒** 的真实进程退出。
- 确认退出码 **124** 才触发 `TOOL_TIMEOUT` 与 `OFFICE_EXECUTION_TIMED_OUT`。
- 其他退出码、进程未在短等待内退出，原异常保持；没有将未知故障吞掉或映射成功。
- 原 finally 停止/清理和授权、产物验证路径保持；不改预算、镜像或共享服务。

新增 16 个参数化回归覆盖初始任务/模型响应两个 drain 阶段、两种断管异常、124/退出 1/未退出/用户取消；未知故障断言保留原异常对象，所有分支断言正式清理确认。命令：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_office_dsh_executor.py -q --basetemp apps/api/.pytest-tmp-worker-pipe-20261023
apps/api/.venv/Scripts/python.exe -m ruff check --select F apps/api/app/infrastructure/office_dsh_executor.py apps/api/app/tests/test_office_dsh_executor.py
```

当前该文件 **60 项全部通过**，Ruff F 通过。本次只有实现/单测证明，不把前一个真实样本追认为超时已验收；没有新增模型调用，未重新构建镜像。
