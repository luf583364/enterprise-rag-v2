# 智能选材接入合同 v1

能力标识为 `material.lookup`。对话仍走现有 Chat 入口、服务端 QueryEnvelope、共享上下文、路由计划、监督执行和交付。选材是独立智材服务的只读数据源。RAG 不存储 PDF、不直连智材数据库、不修改发布数据。4.2 未接入销售或库存的复合分析。

## 用户可以怎样问

- 详情可以问“MT12 的物性表”“T30H 的熔指是多少？”“宁波二期 T03 的物性表”。
- 对比可以问“对比 T30H 和 M151H 的物性”“对比茂名 T03 和宁波二期 T03 的熔指”。支持 2 到 3 条资料。没有明确物性关键词时使用“选材：对比 T30H 和 M151H”。
- 筛选示例为“透明容器，熔指至少 10，雾度不超过 12%，不要茂名”。分隔条件使用逗号、顿号或分号。区间支持熔指、雾度、拉伸屈服应力、弯曲模量、23℃ 和 −20℃ 缺口冲击强度。物性表可读取 pp1 字典的 17 个授权字段，缺项不推断为零。
- 采用完整句式匹配，使用标准用途和工艺词。遇到同名多基地时返回候选基地，用户应重新提交带基地的完整问题。尚未实现跨轮省略追问或任意自然语言组合。
- 未匹配、订单号、销售和选材混合请求、显式资源、附件、已有澄清、报表及云端或联网问答均保留原行为。只有内网普通问答且工作区为 knowledge 或 auto 时可调用智材。

## 五层交接

| 层 | 处理 |
| --- | --- |
| Query Routing | RoutePlanService 在已有澄清检查后，基于共享 ContextPacket 和 QueryEnvelope 形成互斥的 MaterialPlan。绑定请求摘要。关闭开关时原路由的序列化结果不增加空字段 |
| Execution | 容器注入 MaterialLookupTool。对每次外呼和交付重查授权。GET /v1/materials/catalog 固定 release_id、rules_version，再 POST /v1/materials/query 搜索，按需补一次 detail 或 compare。单次任务至多三次调用 |
| Evidence | 核对请求编号、授权摘要、条件回显、版本、条数、完整分页、资料顺序、字段、单位、区间和逐项来源。复查详情和对比必须与前次筛选证据一致。工艺按智材的过滤条件回显核验，v1 回执未提供逐条工艺字段 |
| Analysis | 仅从通过核验的记录选取原值、比较符、测试方法和条件，逐行绑定引用，保留缺项。多基地、无结果和缺少对比对象分别处理 |
| Delivery | 通过已有 answer_delta、table、citations 和 done 传送，非流式调用使用原 ChatResponse。引用含手册标题和页码。未开放跨系统原页跳转，不将智材修订号冒充知识库文件编号 |

内部合同见 [material_lookup.py](../../apps/api/app/domain/agent_run/material_lookup.py)。没有新增公共 DTO、SSE 类型或前端字段。材料服务回执和授权配置仅在后端使用。每次请求使用独立的请求号和同一 RAG trace_id，日志可按 trace_id、回执号和发布版本关联两端。审计不记录密钥、签名、用户原文和响应正文。

## 部署前配置

默认关闭。该版本用于两套服务位于同一主机网络空间的内网部署。固定访问 https://127.0.0.1:8867，可在受控配置中更改端口。客户端禁用环境代理与重定向，验证服务端 CA 和地址，使用双向 TLS，并用 Ed25519 签名。端口、路径和授权主体都由服务端配置或当前登录态确定。

1. 准备 RAG 已受控的专用知识库资源作为选材查询的授权对象。无需导入手册。给获准用户授予该资源查询权及 knowledge.query.execute。当前会话、用户、部门、授权修订、数据环境和运行快照都必须有效。这个资源授权不会自动授予任何智材字段。
2. 为每个获准的 actor_id 与 workspace 建立唯一配置项。用可信的绝对路径配置根目录 .env 中的 MATERIAL_PROVIDER_CONFIG。以下为配置文件结构示例。data_profile_version 必须取部署环境的 RuntimeSnapshot.data_profile_version，不能填资料发布号。

```json
{
  "resource_id": "materials-pp",
  "data_profile_version": "data-profile.sha256:<实际数据环境摘要>",
  "port": 8867,
  "clients": [
    {
      "actor_id": "example-user",
      "workspace": "knowledge",
      "directory": "C:/protected/materials/example-user",
      "bases": ["宁波二期", "茂名"],
      "fields": ["mfr", "haze"]
    }
  ]
}
```

3. 目录下放置 ca.pem、client.pem、client.key、signing.key，限制文件访问权限。仅由受控管理员在智材端登记对应授权，subject 等于 RAG 的 actor_id，workspace、bases、fields 必须与上述配置一致，数组顺序保留。peer_sha256 是客户端证书 DER 摘要，public_key 为原始 Ed25519 公钥的十六进制。客户端会据此重算 scope_ref。4.1 默认的 local-reader 调试授权不可直接冒充 RAG 用户。一个账号需要两种工作区时分别授权。
4. 确认智材 4.1 服务已启动，使用内网问答，已启用 QueryEnvelope、共享上下文、会话记忆动作、RoutePlan、授权范围、资源授权 V2 和 enforce 模式。经批准将根 .env 的 FF_V2_MATERIAL_LOOKUP_V1 改为 true，再重启 RAG 后端。YAML 仅供配置核对。禁用时改回 false 并重启，保留原对话路由。
5. 如需紧急撤权，先移除智材端对应授权，或撤销 RAG 资源授权。已保存的选材计划不能在运行能力不可用时改走其他数据源。

管理员可在 apps/api 目录运行以下命令，按实际路径替换参数。输出是需在智材端审核登记的授权数组，仅包含身份、范围、证书指纹和公钥。命令不发送网络请求、不写授权文件，不能用它的输出覆盖其他调用方的授权。

```powershell
.\.venv\Scripts\python.exe -m app.cli.material_provider --config C:\protected\materials\bindings.json
```

## 错误与限制

每轮选材执行预算 10 秒，HTTP 读写等阶段超时 4 秒，签名截止时间为签发后约 8 秒。无自动重试。最多接收 100 条资料和 512000 字节，出现下一页时要求收紧条件。401/403、409、超时、服务不可用、回执不可核验分别给出明确提示，均不返回部分指标或转交模型补写。只有受控查询成功且零行才表示没有匹配。

从 apps/api 目录运行 `.\.venv\Scripts\python.exe -m pytest app/tests/test_material_lookup.py app/tests/test_material_provider_client.py`。测试使用隔离授权、合成回执和模拟 HTTP 传输。正式环境的账号映射、证书、服务网络及页面表现应在后续联合验收中单独确认。
