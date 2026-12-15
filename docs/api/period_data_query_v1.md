# 销售与物流期间查询 v1

## 页面到 DHE

登录后调用 `POST /api/data/period/query`。请求示例中的定义摘要须从当前账号的 `/api/data/query-rules` 获取。

```json
{"schema_version":"period-data-query.v1","rule_id":"period_sales_volume","rule_version":"1","definition_hash":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","granularity":"day","period_start":"2025-03-03","period_end_exclusive":"2025-03-04"}
```

日查询覆盖一个业务自然日，周查询覆盖周一至次周一，月查询覆盖完整自然月，最多两年。默认时区为 Asia/Shanghai。销售按订单日期归期，物流按实际出库日期归期。五条规则分别查询牌号销量、订单数、销售额、实际应付金额、发货票数与配送吨数。每条期间规则单独授权。已有金额、订单数、物流指标另外保留原指标的授权和启停限制。牌号销量属于独立的新授权范围。

返回 `period-data-result.v1`。其中 `summary`、`columns` 和 `rows` 来自已核验分析，`receipt_id` 关联本次业务端读取，`content_hash` 标识完整规范化数据，`verified_at` 与 `expires_at` 分别用于标识核验和过期时刻。各月、各日缺失覆盖报错，有覆盖但无匹配记录显示“无记录”，实测零值显示 0。

## DHE 到业务平台

`POST /v1/metrics/period/query` 使用固定 HTTPS 地址、双向 TLS 和绑定本次请求体哈希、证书、受众及截止时间的 Ed25519 委托。请求、回执及数据有可执行的 Pydantic 合同，分别为 `PeriodProviderRequest`、`PeriodReceipt` 和 `PeriodDataset`。服务端校验精确的签名、当前授权以及发布范围，执行后再次复核。

`selection` 包含来源、规则、期间、账号、组织、实体、行字段策略、授权与发布版本。完整选择摘要作为快照键。`known_hash` 和 `known_version` 同时匹配才允许返回 `unchanged`。每次收到完整数据按桶日期和牌号排序，十进制值用字符串规范化后，对整份含单位和空桶的结果计算 UTF-8 规范 JSON 的 SHA-256。规则定义摘要和数据内容摘要独立。每次业务回执都有新编号。没有条件读取能力的业务端可以每次返回 `full`。

## 部署与回退

1. 在测试或目标环境按既有流程迁移状态库到 Alembic `20261209_0062`。部署业务端与 DHE 时分别配置证书。在 DHE 配置 `PERIOD_PROVIDER_URL`（路径为 `/v1/metrics/period/query`）、`PERIOD_PROVIDER_BINDING`、`PERIOD_PROVIDER_CA`、`PERIOD_PROVIDER_CERT`、`PERIOD_PROVIDER_KEY`、`PERIOD_PROVIDER_SIGNING_KEY`。后两项指向受保护的私钥文件。
2. 业务端复用 `python -m app.cli.sales_provider serve <config.json>` 的监听器和签发方公钥。在服务配置中增加 `period_grants_file`，指向业务侧审核的授权清单。每条清单记录须有 `actor_id`、`source_id`、`valid_until` 和 `scope_hash`。用 `app.domain.analytics.period_dataset.publication_scope` 对业务方独立审核的完整 selection 计算 scope_hash，同一规则的不同日期共用授权。权限、字段策略、绑定或发布修订发生变化后重新审核。不得根据收到的请求自动生成授权记录。
3. **日级发布来源**使用 `publication` 指向原子发布的 UTF-8 JSON 文件。文件含 `schema_version=period-publication.v1`、同一 `scope_hash`、带时区的 `data_as_of`、`unit` 和 `days`。每个日桶用 `{"start":"2025-03-03","rows":[{"grade":"示例牌号","value":"12.5"}]}` 表示；物流的行用 `{"value":"12.5","shipments":2}`。业务端每次读取当前版本，回执新鲜度以正式发布的截止时间为准。
4. **实时 Oracle 来源**在授权记录中设置 `whole_source_oracle=true`、`coverage_start` 和 `coverage_end_exclusive`，并移除 `publication`。只在原有 LF 数据确实允许查看整源汇总时批准此设置。业务端需要自己的只读 Oracle 槽位、精确版本的 LF profile、binding、quality gate 和 schema 预检。实时读取同时限制在批准窗口和来源覆盖内。当前牌号销量只接受原 LF 已确认的聚丙烯吨数口径；冲突订单、缺牌号、未知品类或无效数量都会阻止发布排名。受限实体范围使用精确授权的日级发布来源。
5. DHE 的 `FF_V2_PERIOD_DATA_SNAPSHOTS_V1` 默认关闭。启用依赖原受控查询及 enforce 授权；物流还须启用物流开关。配置生效需重启对应服务。关闭新开关并重启 DHE 即回退到原月报，保留原有授权和审计。此变更不需要回退数据库迁移。

验收时对同一期间依次检查首次读取、无变化、总量不变但牌号调换、同内容过期后重取、没有记录、覆盖不全、来源超时和查询中撤权。真实联调应以业务方原表或正式日级发布记录对账。

单次区间审批可在业务侧授权记录中增加 `exact_selection_hash`。它是独立审核后的完整 `selection` 的规范摘要，绑定起止日和粒度，并与原有 `scope_hash`、账号、来源、有效期和覆盖窗口一起校验。同一范围内互不重叠的授权可并存，同时命中多条的请求拒绝执行。

排查周期查询失败时，先核对 DHE 所配置地址的业务监听进程，再从业务服务所在机器验证 Oracle 只读会话。桌面启动器与业务端分别管理。DHE 日志按请求编号记录连接不可用、等待超时或回执校验失败，业务端在 Oracle 读取失败时记录对应的请求编号。在 TUN 代理环境中，TCP 端口探测成功后仍须检查到数据库地址的实际路由及 Oracle 会话握手结果。
