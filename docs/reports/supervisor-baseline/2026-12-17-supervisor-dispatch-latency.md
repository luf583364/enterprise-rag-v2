# 第二阶段 · Supervisor 调度与响应耗时

2026-12-17，本地分支 `codex/supervisor-delivery-b`，基线 `e7662586`，包含未提交和未跟踪文件。当前证据覆盖源码与隔离运行。未重启本机服务，未发起真实模型请求，未改变代理、OCR、知识库发布、授权或冻结题。第一阶段的业务质量仍沿用[原验收条件](2026-12-17-stage-one-review.md#验收状态)。

## 先区分等待时间和本地开销

历史文件 `.tmp/verification/business-quality/20261216-141113-stability-8416a7/results.jsonl` 中有 40 次提问。按任务状态筛选，39 次完成，1 次未完成。已完成请求从聊天 POST 到流结束的中位数为 22.56 秒，P95 为 49.92 秒（最近秩），最长 224.45 秒。其中最长一条的服务端 done 记录为 221.649 秒。两种计时起点不同，差值不能直接算作网络耗时。这批数据缺少首答时间，且版本和问题有差异，不能据此确认长尾原因或算出本次提速比例。

## 本轮改动与隔离对照

| 场景 | 原行为 | 当前行为 | 必须保留的行为 |
| --- | --- | --- | --- |
| 已有历史、没有活动任务的会话提交新请求 | 目录扫描 2 次 | 1 次 | 同锁完成检查和创建。发现活动任务时先释放锁，恢复后重新核对，竞争创建仍拒绝 |
| 20 次 Supervisor 运行检查，已绑定 1 条查询规则 | 全量枚举 20 次，任务读取 60 次 | 枚举 0 次，读取 40 次 | 逐次核对绑定规则 20 次，保留存活、版本和紧急停止检查。旧执行器在生成月度提示和查询前仍读取最新清单 |
| 模拟静默 20 秒后交付正文与 done | 完整检查 136 次，读日志 135 次 | 完整检查 22 次，读日志 21 次，额外文件大小探测 200 次 | 每帧重新鉴权，心跳 1 次，正文与 done 各 1 次。断线观察、拒绝审计和最终尾帧保留 |

入口为 `POST /api/chat` 和任务事件续读接口。见 [submit 和 observe](../../../apps/api/app/application/orchestration/bounded_agent_online.py)、[任务存储](../../../apps/api/app/infrastructure/storage/bounded_agent_runs.py)、[构造执行器](../../../apps/api/app/api/bounded_agent.py)及 [BoundedChatAgent](../../../apps/api/app/application/orchestration/bounded_chat_agent.py)。未增加第二条编排路径或新的模型调用点。

观察流的同步读取移至工作线程。日志长度只用于唤醒读取，不能授权或判定提交。新事件到达后重新读已提交快照，继续验证校验和、序号和当前权限。静默期间按 100 毫秒探测变化，每轮等待最多 1 秒就重新完整检查，旧存储或探测不可用时回到 150 毫秒完整检查。静默撤权提示可能比以前稍晚，任何受保护帧仍需通过当前检查。检查本身和线程调度耗时另计。

本机 `.tmp/verification/s2/` 中，`46529baa` 记录旧实现的三项失败。微测使用合成 256 KiB 历史、虚拟时钟、真实文件日志，交替运行五组新旧观察逻辑。只对本地处理计时，排除模拟等待和真实权限服务。试验版 50 毫秒探测产生 419 次探测，本地中位耗时由 152.04 增至 169.27 毫秒（`ef0fd7de/counts.json`）。最终 100 毫秒组中位耗时由 152.32 降至 138.72 毫秒（`d5f8eb93/counts.json`）。这些小样本耗时有机器负载噪声，回归以操作数和交付行为为准。

## 取消信号与回归证据

回归批次 `70765dd0` 的 359 项中有 1 项失败，`162236de` 单独复现。固定依赖 LangGraph 1.2.20 会把节点主动抛出的 `asyncio.CancelledError` 包成 `NodeCancelledError`。原处理路径把它当作普通错误，在有历史成功操作时还可能尝试交付。现在只在图调用返回该包装且直接原因为取消时恢复原取消信号。普通查询超时和不可用结果保留原处理。未放宽断言或修改依赖。

Python 3.12.8 隔离回归按测试类及用例名去重，取每项最后一次结果，共 571 项通过，0 项跳过。记录位于 `.tmp/verification/s2/<批次>/results.xml`。前期批次为 `49549f05`、`70765dd0`、`6cdc109f`、`11c4e005`，评测脚本及 Excel 复查为 `0a83bb81`。取消适配后的 `5ecb5291`、`a61b1dd0` 和 `13aea209` 分别通过 5、15 和 107 项，含原失败用例和先成功后取消的保护。各批次有重复，最终版本未整批重跑全部 571 项，未执行全量 CI。三个新增后端测试文件、评测脚本与其测试通过 Ruff。四个生产文件整文件检查仍有 131 项 E701、E702、E731 样式问题，未扩大为格式重写。

两套脚本均已做不带 `--run` 的预览。常规全套为 26 轮、预计 30 次提问，另有 12 个条件不满足的用例。稳定性测试按 5 次重复预计 40 次提问。以上预览没有发题。

可在仓库根目录用下面的 PowerShell 命令复核关键路径。测试依赖项目虚拟环境与合成数据。

```powershell
$base = Join-Path (Get-Location) ('.tmp/verification/s2/' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $base | Out-Null
Push-Location apps/api
try {
    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp "$base/pt" app/tests/test_bounded_agent_observation.py app/tests/test_bounded_agent_rule_access.py app/tests/test_bounded_agent_submit_scan.py app/tests/test_bounded_query_delivery.py::test_query_async_cancellation_is_not_a_recoverable_receipt app/tests/test_bounded_query_delivery.py::test_query_cancellation_does_not_deliver_retained_results app/tests/test_supervisor_knowledge_chain.py::test_client_sees_planning_while_supervisor_is_waiting_for_route
} finally { Pop-Location }
.\apps\api\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp "$base/eval" tests/evaluation/test_business_quality_runner.py tests/evaluation/test_knowledge_stability.py
```

若需回退，仅撤销本轮提交预检、规则清单、流式等待和取消适配及其对应测试。客户端计时可以单独回退。无迁移，未改变任务格式、SSE 协议或前端消费方式。工作区原有改动较多，避免整文件回退。

## 下一次原题复测如何读数

[业务评测](../../../scripts/evaluation/run_business_quality.py)和[新会话与连续会话评测](../../../scripts/evaluation/run_knowledge_stability.py)共用接收逻辑。新结果的 `review.xlsx` 末尾追加首帧、首次内容、收到终帧三列。对应 `results.jsonl` 的 `client_timing_ms.first_event`、`first_answer`、`done`，均为从发起聊天 POST 起算的单调时钟毫秒值。已有的 `seconds` 保留。缺失事件留空，不能按零耗时计。

首帧可以是进度，首次内容识别非空正文或支持的结构化数据，不代表浏览器已经渲染或答案已验收。JSON 还记录首次路由、检索、各进度阶段和最终视图的到达时刻。多个阶段可能批量到达，不可直接把相邻到达时间之差归因给某个模型或工具。

真实验收需在获准的本机版本上核对启动身份，保持模型、发布、授权、题目及会话顺序一致，对照 X01–X04 新会话与连续会话。分别统计完成、失败和未发题，比较完成轮次的首答和总耗时分布、模型用量、答案及引用。旧记录只适合参考总时长，首答需用相同新版评测脚本采集对照。没有这组数据前，实际提速、长尾改善与业务验收均待确认。
