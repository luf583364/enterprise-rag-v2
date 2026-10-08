# P6 合成目的理解模型就绪检查

日期：2026-09-30。范围：现有目的理解 factory/provider 的只读检查，以及最多三个合成输入的隔离探针。没有 A/B、冻结评测、客户输入、真实 SQL、安装下载、开关调整或切流。

## 现有适配路径

`Container` 通过 `build_query_understanding_runtime` 选择当前配置的目的理解器；专用路径为 `build_semantic_understander`，共享路径为 `build_llm_generator + LlmSemanticUnderstander`。P6 v2 的提示词与验证沿用原 `build_understanding_prompt` 和 `parse_understanding_candidate_v2`，不建立新模型客户端或绕过模型访问控制。

独立探针：`scripts/smoke/p6_goal_model_probe.py`。默认只检查就绪；`--execute` 仅在既有模型访问守卫允许时执行三目的、八目的、十目的三个合成样本。只输出类型、意图、需求数和依赖数等安全合同投影；不输出凭据、端点、原始模型响应或异常载荷。发生 provider/access 不可用即停止，不连续尝试其余样本。

## 本次实际结果

执行 `python scripts/smoke/p6_goal_model_probe.py`：

```json
{"stage":"readiness","outcome":"unavailable","reason":"CURRENT_PUBLISHED_MODEL_SCOPE_REQUIRED","adapter_source":"dedicated","model_calls":0,"runtime_flags_changed":false}
```

当前模型访问启用了请求范围控制；孤立脚本没有经过原认证/网络控制入口签发的 published model scope，因此在访问模型前明确停止。没有给探针补造授权、关闭控制面或使用底层客户端直连。实际模型调用数为零，未获得真实模型理解响应，不能作为真实模型验收通过记录。

Ruff 与此文件范围的 diff 检查通过。脚本恢复执行需先有可用的原认证请求与既有模型访问授权范围；模型控制面的审批和实际运行入口不由该脚本替代。P6 与真实运行时验收状态保持未完成。


## 后续只读核对：发布配置存在，缺请求作用域

重新检查本机正式 `http://127.0.0.1:5100/health`，结果仍不可用；原独立探针仍返回 `CURRENT_PUBLISHED_MODEL_SCOPE_REQUIRED`、`model_calls=0`。这只能说明独立脚本没有请求授权，不能证明配置缺失或模型服务不可用。

子 agent 直接复用现有 `SQLiteModelAccessStore.get_state/get_draft/get_release/list_releases`，SQLAlchemy SQLite 连接强制 `mode=ro`，未创建 Container、init_db、Cipher，也未读取 secret。当前配置的安全计数为：草稿存在、活跃模型 Release 存在、发布版本数 **6**、激活修订 **5**。不记录 Release ID、端点、会话令牌或客户内容。

合法真实验证入口依次为：

1. 原认证身份调用 `GET /api/model-access/v1/availability`，消费 `NetworkAvailabilityV1`。
2. 原 `NetworkPolicyService.create_session` 绑定当前 availability revision、回答方式与发布接收方。
3. 原 Chat `resolve_context` → `prepare_chat_models` → `ModelRequestRuntime` → `model_runtime_stream`；每次实际调用由 `authorize_call` 重核身份、用途、来源、目的地、预算和审计。

仍缺可用的原 API / 真实登录会话、当前 availability、自有会话绑定及 Chat 的会话 / 网络修订输入。现有发布配置不证明用途绑定、凭据解密、服务连通或模型质量；没有签发伪 actor / scope，也没有直连模型。已向所有者请求可用环境与安全本地会话位置，不要求在聊天粘贴凭据。P6 开关继续 false，未自动启用或改变生产运行状态。


后续本地入口已恢复：原 SQLite 备份 / 预演后正式升级 0054，修复 runtime pin 后原 API factory 在 5100 的 health / readyz 均 200；Vite 5173 已运行。模型 availability 未登录仍 401，缺口已收敛为真实登录 / 自有会话 / 当前授权及业务审核输入，而非 API 无进程。九个 P6 开关仍 false，模型调用仍 0。细节见 [完成审计](2026-09-30-p6-completion-audit.md) 最新启动节。
