# 新增 GLM 模型校验兼容修复

日期：2026-10-26。状态：源码修复、定向回归、受控真实合成探针及共享 API 加载后复验完成。未发布 GLM-5.2/5.3，未切换默认模型。

## 问题与依据

模型配置保存后报 `MODEL_PROVIDER_REJECTED`。原草稿 revision 22，activation revision 7；GLM-5.3 的历史测试 `65ad03a5398e493b8a0e18539d7e7b42` 于 2026-10-26 05:48:12 UTC 失败（891ms）。同批前面的 GLM-5.1、OCR、Embedding 成功；前端遇失败中断，因此不能把未执行的 GLM-5.2 也说成失败。

原始提供商错误正文未保存，不能还原其具体文本。代码确认连接探针及已发布模型适配器均无条件传 `thinking.type=disabled`。[智谱 GLM-5.3 官方协议](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3)明确不再允许禁用思考，迁移要求 enabled + reasoning_effort low。合成协议回归在修复前稳定复现：6 项失败、9 项兼容用例通过，见 red.xml。

## 最小修改及覆盖

- `apps/api/app/infrastructure/llm/generator.py`：复用已有 `_apply_thinking`；仅对已证实的 glm-5.3 禁用请求转换为 enabled + low，不猜测未来型号能力，不改变已有显式 enabled/unset 行为。
- `model_access_probe.py` 与 `model_access_generator.py`：共同使用该参数适配，覆盖连接测试、普通回答、流式回答、结构化分析及 Office 工具回合；旧 GLMGenerator 调用也覆盖。
- `apps/web/src/modules/console/pages/ModelConfigPage.vue`：保存后失败说明具体 model_id，并说明本次未发布、原发布配置继续生效。继续在失败时阻止自动发布。
- 原有授权、目的地/TLS、凭据、来源、发布版本、调用次数、输出上限及超时均保留。探针仍为固定合成输入、64 输出 token、10 秒；没有新增 UI 思考开关、DTO、配置项、用途、协议或依赖。
- 未改动其它任务的补丁。API 本次专属差异见 runtime-only.patch，哈希及 HEAD 见 patch-manifest.json。回退只逆向该专属补丁并核对字节，不使用 reset/clean，不覆盖他人工作。

## 验证结果（各批独立，不跨批累计）

| 证据 | 本批结果 | 范围 |
|---|---|---|
| backend-final2.xml | 238 passed | probe、published generator、legacy streaming、Office broker、模型管理 API；包括无权限、预算、发布保护、错误及隐私回归 |
| frontend.json | 76 passed | 配置页与连接抽屉；添加、保存、测试失败定位及发布保护 |
| evaluation.xml | 71 passed | 既有查询理解冻结门禁；无外部模型、无业务查询 |
| vue-tsc --noEmit | exit 0 | 前端类型检查 |
| shared-before.json | GLM-5.2 answer 1/1 passed | 原共享 API，说明该模型原本可用，并非与 5.3 一起失败 |
| source-probes.json | 6/6 passed | 修复后本地服务代码，5.3/5.2/5.1 各两轮 answer 固定合成文本 |
| source-structured.json | 1 passed，1 timeout | 5.3 JSON 通过；5.2 JSON 在 headers 阶段触及 10 秒超时 |
| source-structured-repeat.json | 2/2 passed | 5.2 JSON 定向复测，分别 1358ms、6327ms；不抹除前一次超时 |
| shared-probes.json | 6/6 passed | 重启后的共享 API：5.3/5.2/5.1 各两轮固定 answer 输入 |
| shared-structured.json | 2/2 passed | 重启后的共享 API：5.3/5.2 各一次固定 JSON 输入 |
| shared-loaded.json、restart.json | passed | 正常 shutdown、全新进程及字节一致性；health/readyz 均 200，发布/草稿 revision 和数据库 schema revision 不变 |

真实验证走正常管理员登录、服务当前身份复核、同一 saved connection/revision、用途权限、目的地和 GovernedHttpClient；只增加正常测试及登录审计，不修改模型草稿、发布状态或默认用途。各批均核对 publication_unchanged=true、draft_unchanged=true。没有发送用户附件。服务级验证不是共享进程已加载，也不是浏览器发布全链路或业务内容验收。

加载前实际外部探针 11 次：原共享 1 次，源码 answer 6 次，源码 JSON 4 次；其中一次 10 秒超时，其余通过，无内部自动重试。加载后独立复验 8 次全部通过，见上述两个 shared 结果，不替代或掩盖加载前失败。脚本最初缺少 schema_version 被共享 API 422 拒绝，以及脚本字典访问错误，均在模型调用前终止，不计外部调用。首次最终测试因缺少 pytest import 收集失败，已修正并保留 backend-final.xml；最终有效结果以 backend-final2.xml 为准。

## 加载与保留限制

重启前确认共享 API 5100/PID 24140，启动时间 1792996071.0681736，命令 `E:/python3.12.8/python.exe -m app.main --no-reload`，cwd=apps/api。前端 5173/PID 31780 为当前工作区 Vite。API 启动后生产 Python 文件变化仅为本次三个 LLM 文件（另有测试文件变化）。

负责人本轮明确授权“允许受控重启并复验”。已核对无在途聊天、办公/附件/导入/报告任务、活动排程及 Office 容器，绑定 API/父进程/控制台身份后仅发送一次 CTRL_BREAK，日志确认正常 shutdown，无强杀。保留原进程环境，使用新缓存路径从当前工作区启动，未修改配置、数据库结构、模型草稿或发布。新 API PID 34728，启动时间 1793001828.8968318，端口 5100；当前源码三个哈希与验证字节一致。前端未重启，继续由当前工作区 Vite 提供。加载后固定探针和健康复验均通过，未声称已做员工浏览器发布全链路。patch-manifest.json 保留加载前基线，实际加载状态以 shared-loaded.json 为准。

GLM-5.3 强制思考，隐藏推理仍可能占用输出预算；未通过提高预算掩盖此限制。5.2 存在一次已记录的结构化超时，不能承诺云服务永久稳定。新增型号只有协议兼容且当前账号实际测试通过才可发布；目录出现或元数据填好不等于可用。本次不自动赋予新模型流式/工具等未知能力、不改用途分配，复杂业务正确性需按原业务场景另验。

负责人理解状态未确认；本次需掌握的判断是“页面没有选项，不代表后端未发送该参数”。后续定位仍可依赖测试记录中的具体模型、用途、错误码和 request/test ID；先区分参数拒绝与超时，再决定修复范围。

## 桌面启动回归修复（同日 16:36）

用户重开桌面后，`logs/desktop-runtime/20261026T081919Z-58276/launcher.log` 在 08:19/08:20 UTC 记录 `Port 5100 is occupied by an unidentified process; refusing to reuse it.`。API 本身健康，原因是本次受控重启引入 `-B -X pycache_prefix=...`，而 `start-dev.ps1::Get-OwnedApiRoots` 仅接受 `python -m app.main`，未识别工作区 venv 的合法 Python 缓存参数。这是上一轮加载验证未覆盖桌面启动而遗漏的兼容问题。

修复仅扩展原工作区进程所有权识别：精确匹配同一 venv 可执行文件、允许可选 `-B` 和 `-X pycache_prefix`，缓存必须为仓库内规范化绝对路径，命令必须以 `-m app.main [--no-reload]` 结束。其他可执行文件、未知参数、相邻目录、相对路径和 `..` 越界均拒绝；原冻结维护运行时的 hash/manifest 检查和停止范围不变。

`scripts/maintenance/test_dev_startup.ps1` 新增回归先在旧实现复现 `Workspace Python flags rejected: -B`，修复后所有原测试及新增检查通过。2026-10-26 08:36:12–08:36:15 UTC 实际执行 `start-dev.ps1 -LauncherMode -StructuredOutput -NoBrowser`，exit 0；数据库 current=head=`20261022_0059`，API 与 Web 均 reused=true/created=false，`/readyz` 与 `/login` 成功，最终事件 `READY/success`。该轮不带 RestartApi，未再次重启、升级数据库或调用模型；实际桌面按钮尚未代点，用户可点击“重新检查”让当前错误画面继续进入应用。
