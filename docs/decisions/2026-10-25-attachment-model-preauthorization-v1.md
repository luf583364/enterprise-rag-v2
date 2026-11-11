# ADR：附件模型企业预授权与登录后准备 v1

状态：`ACCEPTED_FOR_IMPLEMENTATION`。负责人于 2026-10-25 明确要求按已讨论方案调整计划并开始实施，授权子 agent 协作。该授权覆盖下面的有限实现，不表示共享服务已启用或批准业务材料试跑。

## 背景及边界

员工把模型作为办公工具使用，不应逐文件等待人工批准。现有精确文件许可保留供旧模式使用，新增的企业批准依据只覆盖部署指定范围内的对话附件。

复用 [网络合同](../api/network_policy_v1.md)、[五层边界](2026-07-26-five-layer-runtime-delivery-boundary-v1.md) 和 [执行计划](../plans/2026-10-25-attachment-model-preauthorization.md)。不修改五层职责，不增加业务分析、文件生成能力或权限管理平台。

## 决策

1. 使用服务端 typed 部署配置，而不是给员工管理权限、前端自动创建 grant、正文关键词分类或任意来源通配。
2. 新能力开关默认关闭，规则默认空。规则精确限定 workspace、runtime data profile、登记目的地 ID/版本、现有模型用途，附政策 ID/版本和批准记录引用。规则不含密钥或正文。
3. 每次实际调用沿原 `authorize_egress` 复核当前身份、用途、来源、父来源、读取权、绑定及接收方。只有服务端来源解析已经证明的附件原件可使用新批准依据；派生内容继承全部父来源。它不是对 `kind=attachment` 或 `original:` 字符串的无条件放行。
4. 适用企业政策的附件不需要精确文件 grant，也不必查询其 grant 列表；其他来源和未匹配附件继续按原规则。检查不提前结束，明显凭据、预算和审计门禁仍执行。
5. 知识库、数据库记录、业务工具结果、web search 等不因此新增许可。Skill 包、合成规划和已有分析摘要的特殊许可继续保持原语义。
6. 登录后异步准备既有网络可用性投影；复用应用壳与 dialogue store，不阻塞登录、不额外调用模型。同身份/会话去重，身份变化同步失效。准备结果只服务 UI，不是授权令牌。

## 最小合同增量

- `AttachmentModelPreauthorizationRuleV1`（服务端配置/事实）：`policy_id, revision, approval_ref, workspace_id, data_profile_version, destination_id, destination_revision, purposes`。字段均有类型及界限；有限集合不允许 web_search。具体用途沿现有真实附件调用核对，不新增用途枚举。
- `NetworkPolicyFactsV1` 增加默认空的 `attachment_preauthorizations`，由服务端配置提供，不接受客户端输入。
- `NetworkAvailabilityV1` 增加可选 `attachment_preauthorization`，未启用/不适用为 null；新对象版本 `attachment-model-preauthorization.v1`，包含 `policy_hash` 与 `recipients[{destination_id,destination_revision,purposes}]`。只显示当前作用域、有效发布接收方和当前账号可用云端方式的交集；其摘要参与既有 availability revision。
- 旧客户端可以忽略新增只读投影；新客户端缺少字段时保留原路径。HTTP 可用性投影扩展同步 Python、shared-types、前端类型及测试，不变更 QueryEnvelope、RoutePlan、SSE。
- 已有会话仅在当前实际接收方集合与其绑定 hash 一致时提供预授权提示（使用现有 `models.recipients` 算法，含选择的 answer 模型）；旧绑定与新发布不一致时返回 null，避免用新服务的批准提示旧会话。未绑定登录准备保持有效。
- 审计沿现有事务保存政策摘要和该次来源/接收方关联摘要；关联 request/call ID，不假造文件批准人、不存正文。保持原 `EgressDecisionV1` 的公开形状，无新数据库表。

## 撤销和回退

企业政策与精确文件许可是独立批准依据；撤销单个旧 grant 不等于撤销仍有效的企业政策。管理界面须说明其作用范围。永久逐文件禁止名单不在此版。

合法新版本仍可按企业政策自动获准，旧上下文的 hash 不匹配仍拒绝；接收方变化不继承旧版本政策。关闭新开关回到旧许可机制，不能视为紧急停发。紧急停发沿用当前连接禁用控制；已经传输的内容无法撤回。

规则按当前配置加载机制更新，真实启用/重启单独安排。多实例必须核对版本一致，不能把磁盘配置更新当作运行实例已更新。

## 验证与可观察性

证明普通员工无需管理权或新 grant 即可处理允许的附件，同时逐项拒绝跨身份/租户/profile、坏来源、未知父来源、目的地变化、用途越界、撤权、审计失败及预算失败。新策略命中时测量 grant 查询数，前端测量许可请求数与准备请求去重。

独立合成接收端证明拒绝调用未发出、允许调用确实到达；普通对话和技能入口分别验证，不能互相代替。隔离性能结果只说明授权开销，不代表真实模型端到端速度或业务正确性。

不新增缓存基础设施、DLP、逐任务令牌、逐文件审批流或新安装依赖。没有可信密级标记时不承诺自动辨别商业机密或追溯手工上传文件的历史业务出处；已知父来源仍必须完整保留。云端处理仍涉及内容传输。
