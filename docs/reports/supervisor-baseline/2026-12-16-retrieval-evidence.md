# 检索、重排与引用的隔离复验

2026-12-16 · `codex/supervisor-delivery-b` · `e7662586` 加工作区改动 · [阶段 2](../../plans/2026-12-15-supervisor-specialist-roadmap.md#阶段-2--让正确证据进入最终上下文)

**在合成数据上，R04 的两种长度、R03 的两页条款、K04 的两条规格均可沿现有执行链进入证据并追溯到原片段。** K05 在空库、生成端报告资料不足、核验端拒绝三个条件下均无答案交付。语义判断由受控回复提供。真实模型能否主动识别矛盾、例外和资料不足，仍需试点验证。

## 验证范围

[测试装配](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L141)从现有 Fixed E0 已编译的知识问答计划开始。选中两个合成库，每库初召回 2 条，全局上下文默认 2 条。查询及文档向量固定为相同的二维向量，逼出同分时的次序问题。使用内存库、合成版本清单和可撤销授权替身。未读取业务数据库、留出题或真实模型权重，未启动服务或改动系统代理。

实际执行 [检索计划器](../../../apps/api/app/domain/retrieval/planner.py#L185)、[跨库融合和选择](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L429)、[重排器](../../../apps/api/app/infrastructure/rerank/cross_encoder.py#L92)、[授权复核](../../../apps/api/app/application/execution/agent_tools.py#L978)、[发布成员验证](../../../apps/api/app/application/evidence/knowledge_base_evidence_membership.py#L153)、Evidence 准入、Analysis 和 Delivery。注入重排分数和模型 JSON 回复。引用核对覆盖正文块所绑定的 Evidence ID 与引用 ID、文件、页码、来源位置及预览原文。运行边界截至答案视图，未接入 Supervisor 的自然语言选路、HTTP、SSE 或客户端。

## 已运行验证

下表的名次限于合成用例。每个正例中的重排器都将两条输入顺序倒置，实际调用一次查询向量和一次重排。引文集合独立校验，不依据正文段落顺序猜测出处。

| 用例 | 重排前 → 上下文 | 最终检验 |
|---|---|---|
| [R04](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L253) | 同库先放两条干扰记录。《项目资料》500 米、《项目简报》552 米进入前 2，重排后分别第 2、1 | 第 2、3 页的两条证据均入证。语义路径收到两份文件名与对应长度，受控的“不能确认最终实测值”候选通过支持回复后保留两条引用 |
| [R03](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L353) | 第 3 页半天或 4 小时、第 4 页常规 5 天及满 2 个月的例外，分别来自两个库。由 1、2 变为 2、1 | 两页均可定位。另用语义策略核对受控答案及两条引用。未测试图片解析和真实制度时效 |
| [K04](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L405) | 关闭编号混合时，同分截断只剩 SCF35S、SCF35J。开启后 SCF35 的 60K 和 120K 由 1、2 变为 2、1 | 第 3、4 页的 3600 和 7000 g/km 均保留。把两个近似型号移入另一库，四条共同重排，故意给近似型号 0.9、目标 0.1，最终只留下两条准确型号 |
| [K05](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L390) | 空库没有候选。部分资料只有“项目计划建设基地3个。” | 空库未调用生成。部分资料分别注入生成端证据不足、将计划数当成运营数后核验端拒绝，返回三个不同的拒绝原因，均未交付。未验证用户界面如何展示拒绝 |

**保护性反例**

- [重排降级](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L275)注入队列预算耗尽、计分超时、异常和分数数量错误。四次均有降级日志，`reranked=False`，保留原次序及两份引用。队列耗尽没有进入推理，其余三次各调用一次。相邻[子进程测试](../../../apps/api/app/tests/test_multi_kb_global_rerank.py#L167)另用本地模型替身覆盖子进程异常退出和挂起。
- [撤权](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L296)分别发生在读取前、两库读取后且重排前、重排后且入证前。第一种没有查询向量，前两种没有全局重排结果，第三种已有重排结果，三种均停止交付。[发布成员漂移](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L445)在重排时从清单移除一个已召回片段，核验失败，生成端调用为零。
- [相关性负例](../../../apps/api/app/tests/test_retrieval_evidence_delivery.py#L427)把上下文放宽到 4 条，两库重排同分时，无关的“流程说明。”与两个长度一起进入候选。前置探查中，默认结构化摘录将三条一起展示。切换到现有知识语义策略，把无关片段的真实引用 ID 绑定到候选，注入核验端的 `off_topic` 后，系统以 `KNOWLEDGE_SEMANTIC_NOT_ENTAILED` 拒绝。静态核对见[策略选择](../../../apps/api/app/application/orchestration/fixed_e0_primary_runtime.py#L196)、[摘录策略](../../../apps/api/app/application/analysis/structural_analysis_strategy.py#L383)及[语义装配](../../../apps/api/app/application/bootstrap/container.py#L2257)。摘录的来源可核实，相关性仍需单独验证。未据此增加统一分数阈值。

## 复验与边界

Python 3.12.8、Ruff 0.15.22。新增文件单独运行 19 项通过。以下 9 模块合跑 **201 项通过，0 失败，0 跳过**，35.92 秒，包含这 19 项。既有主题匹配测试产生 1 个 Pydantic 序列化警告，涉及 `SubjectMentionV1`。新增文件 Ruff 检查和格式校验通过。合跑记录位于本机忽略目录 `.tmp/verification/re/020405/r.xml`。从仓库根目录运行以下命令可另存一份。

```powershell
Set-Location apps/api
$dest = Join-Path '../../.tmp/verification/re' ([guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
$cases = @(
    'app/tests/test_retrieval_evidence_delivery.py'
    'app/tests/test_fixed_e0_multi_kb_execution.py'
    'app/tests/test_knowledge_base_evidence_lineage.py'
    'app/tests/test_multi_kb_global_rerank.py'
    'app/tests/test_identifier_hybrid_retrieval.py'
    'app/tests/test_knowledge_content_topic_match.py'
    'app/tests/test_knowledge_semantic_analysis.py'
    'app/tests/test_retrieval_coverage.py'
    'app/tests/test_lexical_relevance.py'
)
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 't') --junitxml (Join-Path $dest 'r.xml') --tb=short @cases
```

本批只新增测试和报告。已有[原题离线召回](2026-12-16-named-document-recall.md)与[同预算混合对照](2026-12-15-retrieval-experiment.md)独立计数。计划 2.4 和 2.6 仍须在负责人指定的同一授权、版本和模型下复核正式预览与聊天，记录查询向量、数据库读取和评分、重排排队及推理、生成、核验耗时和降级比例。本轮故障注入次数和单测耗时均不用于估计线上质量或容量。
