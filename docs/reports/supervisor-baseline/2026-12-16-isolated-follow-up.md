# Supervisor 隔离复验 · F02、R04 与产品手册

> [后续隔离验证与交付清单](2026-12-16-isolated-integration.md)已更新 D06 差异、PDF 表行、重排核验及 C4、C5 合成演示。下文保留本批次观察。

2026-12-16 · [计划书](../../plans/2026-12-15-supervisor-specialist-roadmap.md) · [上一轮记录](2026-12-15-isolated-acceptance.md) · 分支 `codex/supervisor-delivery-b`，基准 `e7662586` 加本地工作区

**F02 原句已在隔离聊天链路交付正确金额和两行引用。R04 的两段指定资料已进入本地上下文。PP 库当前发布存在错误的公司归属，暂缓重新发布。** 没有进行真实试点，30 个场景的正式登记仍为 25 未执行、3 环境受阻、2 待接入。未变更系统代理、开关、真实索引、业务数据或服务，未使用留出题。

## F02 · 单份销售附件

| 复核点 | 证据及结论 |
|---|---|
| 首次偏离 | 修前批次 `sf/85dd64` 原题漏答，改述将“只看附件”判为地区专题。原来[单附件路由](../../../apps/api/app/domain/query_routing/report_work_intent.py#L90)未把明确比较客户影响的请求送入既有销售调查。通用全文夹具虽读到全部 10 行，仅展示了 8 段 |
| 修复范围 | 同一附件 Goal 增加[可选字段](../../api/report_request_plan_v1.md#单附件的客户变化比较)，旧计划缺省省略。沿用报告专家开关、授权、一次取证、核验与交付。只处理能够判定单一同比或环比的明确客户影响问法。未修改全局正式月报的意图判断。附件复用键绑定报表专家开关，原键首次会失效，历史仍保留 |
| 原句验证 | [隔离用例](../../../apps/api/app/tests/test_attachment_sales_report.py#L309)经 Supervisor 的报告子图进入单附件分析，语义模型与身份保护使用替身，正式业务工具禁止调用。实际解析合成 CSV、读取一次、核验、交付。6 月 240 万元，7 月 210 万元，下降 30 万元，降幅 12.5%。E1 减少 35 万元。逐项核对 S04、S07 所在第 5、8 行与证据 ID、附件引用相符。独立分解还得到 E2 减少 5 万、S1 增加 10 万 |
| 反例 | [跨地区算例](../../../apps/api/app/tests/test_attachment_sales_report.py#L364)中华东降 40 万，华南净降 10 万，华南客户 B 降 60 万。按原区域顺序下钻会漏掉 B。[现有核验器](../../../apps/api/app/application/analysis/attachment_sales_report.py#L135)按两期客户汇总后比较，能找到 B。另验并列、净额持平、重复订单、缺行、指定区域、授权拒绝与关闭开关 |
| 口径 | 隔离演示中，绝对变化最大与同方向贡献最大若不同则分开陈述，未替负责人选定唯一业务排名。缺行不补零，缺明细不推断客户；不能据附件认定流失。真实口径及实测仍待确认 |

本批保留旧问题的失败证据，未放宽必答项。中间批次 `sf/c88b1f` 对来源定位的断言过于简单，真实定位还包含行区间与字符区间。最终同时校验附件 ID、证据 ID 及精确行区间。

## R04 与 D06

- [R04 同库双文档比较](2026-12-16-named-document-recall.md)在原有预算内保留两份明确指定且正文与主题相符的文件。纯词法分仍为第 48、52 名，初召回 1、2，预览 4、5，上下文 1、2。16 题共 23 个预选片段，上下文从 21 个增至 23 个，其余 15 题相同。该数字不能用作问答准确率。未验证真实重排或回答能否同时说明 500 米、552 米及实测口径未知。
- [D06 映射复核](2026-12-16-table-mapping-check.md)确认 PP 发布 3 的表事实版本 7 有 4 条误将清单末项当作公司。不可据此作企业归属判断。三张表只有模拟确认后才恢复 23 行，企业归属未知。新旧解析规则之外仍有其他表 59 行、正文 13 段的历史差异。应先核对历史构建参数、审核字段及缺失单位，再比较独立候选的完整结果。

## 评测脚本与回归

[自动脚本](../../../scripts/evaluation/run_business_quality.py#L173)原先仅查看旧版引用列表。根据[聊天交付约定](../../../apps/api/app/application/conversation/chat_service.py#L3241)，临时附件引用随回答视图交付。现在对照流式与历史视图，复查换版前的回答，检查 F02 降幅和行号，提示 R04 是否只有一个文件 ID。F04 异常或未通过时不在运行结果中保留正文和引用。脚本仍需人工核对引用支持的具体结论。

| 批次 | 结果与范围 |
|---|---|
| `sf/a130ac` | 75 通过，附件销售、复用及访问控制 |
| `sf/92d151` | 113 通过，报告工作方式、Supervisor、附件执行和恢复 |
| `sf/3f4d1d` | 87 通过，补入关闭与拒绝场景、复用、路由合同、工作方式 |
| `sf/b64eb5` | 84 通过，附件与检索在同一进程回归，包括 HTTP、SSE 和会话记忆模块 |
| 专项 | 检索 116 通过，表格解析 44 通过，评测脚本 13 通过。以上批次存在交集，不累加 |

在根目录运行以下命令。评测预览不发送请求。后端测试读取仓库隔离配置，使用临时存储。

```powershell
python -B scripts/evaluation/run_business_quality.py --cases F02,R04
python -B -m pytest -q -p no:cacheprovider -s tests/evaluation/test_business_quality_runner.py
Set-Location apps/api
$dest = Join-Path '../../.tmp/verification/sf' ([guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 't') --junitxml (Join-Path $dest 'r.xml') --tb=short app/tests/test_attachment_sales_report.py app/tests/test_lexical_relevance.py app/tests/test_identifier_hybrid_retrieval.py app/tests/test_supervisor_http_sse_bridge.py app/tests/test_supervisor_http_sse_server_memory.py app/tests/test_supervisor_report_specialist.py app/tests/test_retrieval_quality.py
```

本轮仅验证工作区。真实角色、业务源、模型、端到端响应及负载、干净环境 CI、合入和发布均未验证。回退检索需一起还原两个存储适配器和共享选择函数。回退销售分析前须处理含可选新字段的在途计划，保留原始证据、历史和既有发布。
