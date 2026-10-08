# 2026-09-10 业务标识被误判为缺失实体的路由诊断

## 已确认问题与证据

Bad case：`routing-business-identifier-as-entity-20260910`。

用户提供的牌号订单查询已包含 `T03`，却收到“请明确需要分析的对象”。本次只调查和修复确定槽位解析，不调用真实 SQL，不修改业务注册表、权限、数据或冻结评测集。

- 请求：`0dff2751-f479-4db3-bd2d-b9514cb30ee1`。
- 发生时间：2026-09-10 16:50:42（Asia/Shanghai）。
- 路由计划：`route-plan:5c7e718d6c54b9cda2ca3eb6`。
- `logs/query_log/queries.jsonl` 记录 `ROUTE_PLAN_CLARIFY / GOAL_REQUIREMENT_UNRESOLVED`，`execution_invoked=false`、`retrieval_invoked=false`。
- 同请求的 trace 先完成 understanding candidate、slots，再生成无可执行 Goal 的 RoutePlan；失败发生在 Query Routing，尚未执行数据库或知识检索。
- 通过只读 SQLite 查询取得对应 `pending_route_states` 的必要安全投影：

```json
{
  "unresolved_goal_types": ["business.order.lookup"],
  "resolved_slot_refs": ["slot:business_identifier:27588521a1120565a950ef7a"],
  "missing_requirements": ["entity"]
}
```

该请求没有 restricted replay 快照记录。本诊断没有读取或解密受限 replay，也没有据此声称已获得原始模型候选。上述实际状态与下面的 fake 候选复现共同支持根因结论。

## 根因与既有合同

`apps/api/app/domain/db/slots.py` 已正确提取 `brand_number=T03`、`query_type=order_by_brand`。问题不是牌号正则或用户没有提供查询条件。

`apps/api/app/domain/agent_run/resolver.py` 原先把所有未匹配已发布实体的候选 `entity_mentions` 标记为缺少 `entity`；即便同一个值已被确定规则识别为 `business_identifier`，也不消解该缺失状态。`apps/api/app/application/goal_routing_service.py` 随后以此提前澄清。

`apps/api/config/goal_registry.example.yaml` 对 `business.order.lookup` 的既有合同只要求 `business_identifier`，并明确订单、运单、牌号共用该语义槽。模型把一个标识同时列为 entity mention，不应增加额外公司/主体输入要求。

## 复现与修复后的结果

下表均通过确定解析器、fake 模型和隔离 smoke 注册表运行，不调用真实模型、数据库或检索服务。`proceed` 仅表示路由通过，不等于线上完整回答已成功。

| 查询/候选条件 | 修复前 | 修复后 |
| --- | --- | --- |
| T03 订单查询，entity mentions 为空 | proceed | proceed |
| 同一 T03 查询，entity mentions 为 T03 | clarify/entity | proceed |
| RD3601803140042 订单查询，entity mentions 为该订单号 | clarify/entity | proceed |
| EP 运单、含全角连字符的牌号、明确司机标识，mentions 为同一确定标识 | 缺少 entity | 不再缺少 entity |
| T03 查询，但模型 mention 为 T030 | 缺少 entity | 仍缺少 entity |
| 用户没有提供标识，模型自行提出 T03 | 缺少 entity | 仍缺少 entity |
| T03 与未知企业同时出现在候选 mentions | 缺少 entity | 仍缺少 entity |
| 分析 Goal 或查询加分析的复合 Goal | 缺少 entity | 保留原实体门禁 |
| 未声明 Goal 的兼容候选 | 缺少 entity | 保留原实体门禁 |

修复仅在以下条件同时满足时消解歧义：已有确定业务标识；候选 Goal 类型集合仅为 `business.order.lookup`；所有候选 entity mentions 与该标识完整相等。比较仅规范化首尾空白、大小写及全角连字符，不使用包含匹配，不接受模型自行指定的标识。已发布实体的正常解析和绑定保持原逻辑。

消解发生时记录 `BUSINESS_IDENTIFIER_ENTITY_DISAMBIGUATED`。不新增能力或开关，不变更 DTO、SSE、Goal 合同、授权范围或执行绑定。生产调用方 `GoalRoutingService` 与 `OperatingAnalysisService` 均已检查。

## 局部验证

先添加回归再修复，故障复现为 **7 failed / 9 passed**。修复后执行：

```powershell
E:\python3.12.8\python.exe -X utf8 -m pytest app/tests/test_understanding_resolver.py app/tests/test_goal_routing_service.py app/tests/test_operating_analysis_service.py app/tests/test_routing_preference_policy.py -p no:cacheprovider --tb=short
```

工作目录为 `apps/api`，结果 **115 passed**。另外以用户原始 T03 查询和 RD3601803140042 查询运行 fake 路由，均为 `business.order.lookup / proceed`；加入未知企业仍为 `clarify/entity`。相关 Python 文件通过 Ruff 检查与格式检查。本次未运行全量测试。

后续已用实际 `apps/api/.venv/Scripts/python.exe` 重跑上述四个路由测试文件，并与启动/健康/鉴权等相关测试合并执行，结果 **186 passed**；其中包括全部 115 条路由测试，消除了系统 Python 与实际运行环境的差异。

## 仍需与整体故障区分

当前真实请求未显式指定知识库或文档；消除路由阻塞后，仍需分别验证实际 Execution 目标、获授权的数据来源、检索、证据和交付。此修复不证明数据库中存在 T03 记录，也不证明知识库问答主链已恢复。

截图中的问候失败对应 2026-09-03 的历史请求 `a6738904-35e9-432c-95ae-c591c0e4667d`，同日也有问候成功。`SEMANTIC_CANDIDATE_UNAVAILABLE` 只能证明当次候选不可用，不能从现有日志区分模型异常、解析失败或低置信度，更不能直接归因为今天仍然发生的故障。
