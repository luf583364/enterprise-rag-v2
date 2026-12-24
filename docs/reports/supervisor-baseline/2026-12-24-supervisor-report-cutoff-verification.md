# Supervisor 第四阶段销售月报期间识别与验证

2026-12-24 · 基线 `ee991f27` 加本地已有改动 · [业务决策单](2026-12-24-supervisor-business-decisions.md) · [上阶段未通过项](2026-12-24-supervisor-capability-and-content-verification.md)

**已修复明确要求“截至目前”却被拒绝的缺陷。** 具备标准报表能力时，月报从请求所在时区的月初开始，截止到收到请求的时刻，右端不含。只有完整月份汇总能力时仍拒绝。未调整冻结评测、提示词、模型、接口或功能开关。原 60 组仍为 38 通过、12 不合格、10 证据不足。

## 原因与处理

修改前 `before1/result.xml` 复现[原用例](../../../apps/api/app/tests/test_goal_routing_service.py#L1528)返回 `REPORT_GRANULARITY_NOT_SUPPORTED`，与第三阶段记录一致。月报意图检查把请求时点当作任意日范围，在期间解析前拒绝。另有两处风险，日期精度的固定月报分支会覆盖已解析的精确期间，执行前规则检查也依赖能否走该分支。

| 环节 | 修改及保留的限制 |
| --- | --- |
| [时间规则](../../../apps/api/app/domain/analytics/time_model.py#L755)与[报表意图](../../../apps/api/app/domain/query_routing/lf_metric_intent.py#L512) | 统一识别当前时点，区分标准报表与固定整月汇总。继续拦截局部日期、冲突截止、具体钟点、受限指标和暂停执行。区分“生成”后接“本月”和真实成本需求。普通整月分析仍用原有日期限制。 |
| [V1 请求解析](../../../apps/api/app/application/reporting/report_request_resolver.py#L233)与[V2 期间选择](../../../apps/api/app/domain/reporting/request_plan_v2.py#L152) | 使用原请求时间与时区。单说“本月”沿用各版本合同，[V1](../../decisions/2026-09-08-unified-governed-reporting-v1.md#L37)截至当前时点，[V2](../../api/sales_report_interaction_v1.md#L9)默认排除今天。明确截至目前才统一精确到请求时刻。 |
| [多目标入口](../../../apps/api/app/application/query_routing/goal_routing_service.py#L3286)与[执行入口](../../../apps/api/app/application/orchestration/governed_analytics_chat_primary.py#L302) | 不用仅支持日期的固定模板覆盖精确期间。标准销售月报仍须校验销售订单数、销售额、实际应付金额三项规则。[拒绝测试](../../../apps/api/app/tests/test_governed_reporting_config.py#L210)确认无权时停止。 |

判定沿用项目[已有 DSH 与 RAGFlow 对照](2026-12-21-supervisor-nlu-original-recheck.md#L47)中输入条件、范围和执行分开核对的做法。未运行上游项目。回退时一并还原上述六处本次增量，保留先前已有改动。回退会重新出现原失败，无库表或配置迁移。

## 运行证据

- **原测试未改。** 2026 年 7 月 20 日的请求解析为 `current_to_date`，日期为 7 月 1 日至 20 日。[变体与反例](../../../apps/api/app/tests/test_sales_report_interaction_v1.py#L181)覆盖两版入口、跨时区月界、微秒、月初零时、比较期较短和冲突条件。上海时间 7 月 1 日 00:08:11.123456 的对照保留相同进度。零时未经过正时长时追问。3 月 31 日无法映射到 2 月时，V1 返回比较不可用，V2 保留主期并标明比较缺失。
- **独立核实执行结果。** [协调器测试](../../../apps/api/app/tests/test_governed_standard_report_coordinator.py#L319)使用合成授权、数据和隔离 SQLite。三个指标的主期均为上海时间 2025 年 12 月 1 日 00:00 至 15 日 12:30。15 段日趋势连续，末段仅到 12:30。经编译、证据、分析、交付及持久化后，读回快照一致。另查快照，上月窗口为 11 月 1 日 00:00 至 15 日 12:30。日期标签只显示到日，精确时间以窗口为准。数据源更新时间未覆盖期间。

本地证据目录为 `.tmp/verification/supervisor-phase4/`。使用 Python 3.12.8、pytest 9.1.1，在隔离配置下分套执行 `python -B -m pytest`。各目录保留 `result.xml`。

| 记录 | 结果及边界 |
| --- | --- |
| `rules2`、`auth2` | 路由、期间、报表、执行及历史权限 609 + 25 项，其中重复 16 项。初跑两项因旧测试直接调用已增加参数的用例失败。[改为复用生成夹具](../../../apps/api/app/tests/test_ad_hoc_query_rule_access.py#L133)，三种历史状态分别在保存及交付前撤权，保留拒绝和保存次数断言。 |
| `chain2`、`calendar2`、`frozen` | 报表链和日历对照 98 + 4 项，冻结理解测试 71 项。与上行按测试类和参数化用例名去重后共 **791 通过，0 失败，0 跳过**。 |
| `decisions/before1`、`decisions/after2` | B12、24、25、26、28、30、32、49、58 首轮离线回放 9/9。逐份比对前后记录，摘要完全一致。已调用模型的路径核对原提示和响应顺序，B58 仍在模型前停止。 |
| `reuse2` | B45、46、50、57 共 8 项离线对照通过，含重复覆盖。仅计兼容原提示的响应。B50 四种记录中仍有一份进入澄清。 |

回放通过表示原行为得到复核，不能据此改判整组业务验收。路由回放和合成交付分别取证。未新增模型请求，未访问真实业务库，未重启服务、发布或跑全量 CI。
