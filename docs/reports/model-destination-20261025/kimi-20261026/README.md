# Kimi 接收地址与模型目录修复

2026-10-26。状态：**本地配置与接线修复、隔离回归完成；共享 API 加载待批准，不宣称当前页面已生效。**

**17:50 更新：用户随后自行重启，当前共享 PID4204 已加载第五个 Kimi 中国站目的地；下文首次“四目的地”仅为历史证据。新发现的 K2.6 探针/生成参数修补已通过一次真实固定探针，但该修补尚未加载到共享 API。未代用户发布或切换模型。**

实际问题：添加 Kimi 服务时没有获准接收方，用户无法进入选择模型。完成标准是正式页面匹配正确的获准地址，使用既有权限读取目录；不自动保存、测试、发布或更换默认模型。本轮只补该接入路径，未改附件分析、Office 或其他运行功能。

## 已确认原因

- `shared-before.json` 是正式登录后的接口与进程核对：API PID24140，只有智谱、Bing、360、DeepSeek 四个目的地；Kimi provider 已登记，但 `catalog_discovery=unsupported`。根 `.env` 同样没有 Kimi 地址，前端“重新读取”不能生成缺失的服务器配置。
- `ModelConnectionDrawer.vue` 的已批准地址归属表缺少 `api.moonshot.cn`，因此仅在后端增加地址仍不会自动选中；未知代理原有的手动选择规则未变。
- 原始回归保留在 `frontend-red.json`、`backend-red.xml`：地址未自动选中；正式目录路由仍返回 unsupported，未执行目录传输。

## 最小修复

1. 根 `.env` 只在原 `MODEL_ACCESS_DESTINATIONS` 中追加 `moonshot-cn-official@1`，connected、`https://api.moonshot.cn/v1`。原四项、其他环境值不变，示例仍是安全空清单；未增加其他站点、IP 段、资料许可、模型用途或开关。
2. 前端只识别服务器已经返回的 Kimi 官方 origin，自动匹配该接收方；切换供应商仍清空未保存 Key。未登记时保持阻断，不硬塞前端地址。
3. 维护的 provider 描述将 moonshot 的目录发现改为 authenticated，复用 `ModelAccessProbe` 原有 GET `/models`、凭据、权限及目的地复验。目录仅提供候选，不推断模型能力、容量或账号推理权限，不改变公共 DTO。

官方依据：[中国站快速开始](https://platform.kimi.com/docs/get-api-key)、[鉴权模型目录](https://platform.kimi.com/docs/api/list-models)。官方 API 文档已核对 `https://api.moonshot.cn/v1/models`；这里使用中国站，其他站点的 Key 与接收方不能混用。

## 验证

| 范围 | 结果与边界 | 证据 |
| --- | --- | --- |
| 后端定向合同/API/探针/配置 | 145 通过，0失败/跳过；临时 SQLite 与合成传输。Kimi 合法目的地可读目录，伪造相近域名及旧 revision 403且零探针，不保存草稿或发布，不预填未知容量。 | `backend-final.xml` |
| 前端连接抽屉/配置页 | 77 通过，0失败/跳过；包含刷新保留未保存 Key、选择正确地址、供应商切换和既有保存约束。 | `frontend-green.json` |
| 实际 Vue 浏览器、合成 API | 桌面及手机检查通过：缺地址阻断、刷新后地址自动选择、目录请求绑定正确服务；0真实提供方调用、0共享写入。 | `browser-result.json`、`moonshot-ready.png`、`mobile-ready.png` |
| 类型与静态检查 | vue-tsc、定向 Ruff 与 diff 空白检查通过。 | 本次执行记录 |
| 配置加载准备 | 独立 Settings 导入通过，实际 URL 检查接受精确 `/v1/models`。本地目标和提供方描述已绑定摘要；未启动 API 生命周期。 | `local-settings-verified.json`、`config-change.json` |
| 共享当前状态 | 正式只读核对仍为四目的地；本轮未重启、未保存或发布模型，登录检查会话已退出200。 | `shared-before.json` |

首次广范围回归中有两个已有合同测试假设过时：DeepSeek 已有内置候选，部分 GLM 条目没有可选 metadata。将 Kimi 发现恢复 unsupported 的独立内存基线仍复现同样两项失败，保留在 `preexisting-contract-failures.xml`；仅修正普通测试对已存在候选与可选字段的断言，保留未获账号权限的检查，未修改冻结评测。中间结果 `backend-green.xml` 保留，不与最终145项累加。

首次浏览器执行因沙箱阻断本机页面未运行验收，保留 `browser-initial-network-failure.json`；解除本机浏览器限制后原脚本通过，没有改为访问真实供应商。

## 待执行的共享加载范围

- 后端产品代码只涉及 `apps/api/app/domain/model_access/catalog.py` 中 moonshot 的目录声明；目标 SHA256为 `c0e6c83db2f048306b4a504d25f55d36980af9de2109740ee1576b50055fa6b9`。
- 新目的地清单摘要 `3874663177de29fc9c9bb74a69e760750b37b6ccd1f2ac99c75ae2cce0cf97e2`，原四项与新增项保存在 `config-change.json`；不得把这个文件当作可重放的网络许可。
- 当前进程为常规本地启动器进程，已不是此前附件修复冻结运行时；当次读取的三个 Office/Instruction 开关均为 true。这里仅记录，不重新启用、停用或复用旧维护脚本假定的 false。维护前重核当前身份、活动请求/任务、源码和其他配置漂移；存在其他任务则等待，不取消用户工作。
- 按[已批准 ADR 的共享重启规则](../../../decisions/2026-09-14-model-access-network-policy-v1.md)取得本次具体加载授权后，正常停止并重启5100，明确将新目的地值传给新进程，避免继承旧环境；5173保持。对当前工作区其他晚于启动的改动先列明，不盲目整体加载。
- 加载后正式读取 `/destinations` 与 `/providers`，应出现 Kimi 中国站和 authenticated；正式页面空 Key 下核对自动选择，不调用真实供应商。模型发布应仍为 `888decec367c46ef820a71912c8ce94d`、revision7；若期间其他任务合法更新则先核对，不能回退覆盖。
- 必要回退只撤销本轮 Kimi 目录声明与新增目的地，保留其余源码、配置及模型发布；实际回退同样需要重核和正常重启，不 reset/clean、不删除已有配置。

未验证真实 Kimi Key、账号模型列表、推理兼容性或文件分析；未扩大既有智谱附件许可到 Kimi。“目录可读”不能替代连接测试和显式发布。

负责人独立判断尚未确认。交接要点：供应商目录、部署批准地址、进程加载、账号权限及模型发布是不同状态；当前仍依赖 AI 的检查是加载后用正式接口证明配置生效。

## 后续截图：K2.6 保存版本测试失败与能力空白

已有只读记录：`kimi-k2.6` 在 16:48:06 的 answer 测试失败，test_id=`527fe1863a804da6bd1653f73733cbe2`，request_id=`7b4dd878ed0c4885b6f1056c88ebcc56`，错误为 `MODEL_PROVIDER_REJECTED`。其地址确为 `https://api.moonshot.cn/v1`，provider=moonshot、adapter=openai_compatible。原始失败只保存泛化错误，不能捏造其原始响应内容或断定 Key 无效。

代码与[官方参数参考](https://platform.kimi.com/docs/api/models-overview)核对确认：K2.6 默认启用思考，非思考温度固定0.6；原探针给64token但没有关闭思考，正式结构化请求还发送 temperature=0。前者可使有限预算只生成推理、可见内容为空，随后被探针归为拒绝；这是定向夹具复现的机制，并非此前原始响应的还原。后者是独立可确认的协议不兼容。

修补集中在既有协议实现：`generator.py` 的 `_apply_chat_protocol` 被 `ModelAccessProbe`、`PublishedModelGenerator._prepare` 和工具回合的最终参数投影共用。仅对 moonshot/kimi-k2.6 关闭思考并省略温度；GLM 继续原逻辑，其他 provider、未知型号、K3与K2.7均不推断此选项。请求正文、来源检查、预算、超时、调用次数与模型 ID 保持。工具回合仅做相同协议适配，不增加 Office 能力或执行工具。

能力预填沿用 `documented_model_defaults`，增加 K2.6 官方候选和已确认的262144上下文、流式/图片/JSON/工具调用声明，附官方来源；不等于账号测试或能力验收。未查证最大输出硬上限，故该值保持未知，前端明确区分默认输出长度与最大上限。已保存的手工值不被自动覆盖；截图后草稿中的204800/131072不是本次验证确认的容量，连接测试不验证它们。新增候选不授予账户、用途或文件许可。

| 本次后续验证 | 结果 | 证据 |
| --- | --- | --- |
| 修补前定向机制复现 | 6个 node ID 失败，均未触网 | `protocol-red.xml` |
| 探针/生成/目录/正式管理 API | 201通过，0失败/跳过；合成提供方，包含3种生成方式及未知型号不扩展 | `protocol-green.xml` |
| 工具回合相邻调用兼容 | 65通过，0失败/跳过；新Kimi回合保持完整授权输入、128token及单次调用，既有Office模型代理测试通过，无真实Office运行 | `tool-compat.xml`；与201不是同一批，不累加 |
| 前端 | 77通过，类型检查通过 | `protocol-frontend.json` |
| 当前保存连接的一次真实固定探针 | patched source-service、answer、Reply OK、max_tokens=64，passed、672ms；无文件、无原始模型诊断保存、无重试 | [完整结果](../../model-addition-20261026/kimi-20261026-protocol-source.json)；request=`cc041b37356d40bb865ff241815ee673`，test=`9f11bd4b16214843affb448c0654d238` |

真实探针沿既有交互式认证、当前授权、目的地/凭据复验和审计，不绕过发布/来源控制；其正常测试记录写入既有观测表。记录证明 draft 与 publication 均未变化。这不是员工文件分析、共享页面测试、结构化输出、流式生成或 Office 生产验收；上述路径仅做隔离回归。

当前待加载范围已从初次的目录声明扩为四个现有后端文件：`catalog.py`、`generator.py`、`model_access_probe.py`、`model_access_generator.py`，沿用原模型接入开关，无新增配置、DTO、模型预算或外发授权。此前一次目录加载提案不能代替本次具体维护授权；操作前重核当前进程及其他任务改动。共享加载后仍须正常页面复核，不能直接宣称已恢复。
