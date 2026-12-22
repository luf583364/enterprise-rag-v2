# 第三阶段 · 知识问答委派与补查对照

2026-12-15　工作分支 `codex/supervisor-delivery-b`，基准提交 `e7662586`，使用有既存改动的工作区。[计划第 3 阶段](../../plans/2026-12-15-supervisor-specialist-roadmap.md) · [基线与原始请求](2026-12-15-business-quality-baseline.md#2-历史同题差异)

**结论**　保留当前路由与委派条件，先修复补查恢复时的记录一致性。受控试验中，明确事实由现有链路直接生成可以少用协调调用，RAG 专家对相同候选未增加事实。只有确认原有证据缺失且补查确实取回新资料，才观察到一项新增事实。不能据此承诺线上收益。

## 1. R01 历史实测与本次离线复核

12 月 9 日的两次“介绍一下东华能源的碳纤维产业”都走了 Supervisor。两次均由主模型提交陈述，未记录 RAG 子任务进入、RAG 模型调用或补查。即使目标标记为 `rag`，也不能计为专家已执行。

| 指标 | 09:23:07 · 请求 a2997ef8… | 10:48:50 · 请求 63c2d9bc… |
|---|---:|---:|
| 运行状态与交付进度 | completed / limited | failed / refused |
| 改写 + 理解的模型调用 | 1 + 1 | 1 + 1 |
| 主模型工具决策 / RAG 子模型 | 4 / 0 | 6 / 0 |
| 知识核验模型调用 | 2 | 4 |
| 各用途已记录调用数 | 8 | 12 |
| 记录的输入 + 输出 token | 43,028 + 1,266 | 73,020 + 3,227 |
| 主模型工具决策 / 知识核验累计毫秒 | 14,742 / 6,041 | 34,641 / 16,028 |
| 取证工具成功数 / 耗时毫秒 | 1 / 8,547 | 1 / 8,125 |
| 提交动作成功 / 参数未通过 | 1 / 1 | 2 / 2 |
| 末次候选陈述数 / 历史引用数 | 3 / 3 | 4 / 0 |
| 运行记录起止秒数 | 51.70 | 84.45 |

**复核口径。** 只读两条已授权本机运行记录 `data/bounded-chat-runs/<run_id>/state.json`。按基线请求 ID 匹配 `state.supervisor_goal_execution.results`，要求各有一个对应的成功 `knowledge_search`。按 `total_model_measurements` 的 purpose、operation 分组，取 elapsed_ms、prompt_tokens、completion_tokens，所有记录均标有用量。按用途比较的模型名称相同，不能证明底层发布版本相同。以 `model_measurements.agent_name`、`tool_calls` 的 task / entered 与进度操作交叉核对委派。不要把 `model_calls` 再加到全用途总数中。耗时可以重叠，不可直接相加当总延迟。价格、其他未计量调用及实际账单未知。

**对照片段顺序。** 从两次 `transcript` 里读取返回 `evidence_ready` 的工具消息，原记录均为下标 5。对同一记录的 `knowledge_material` 分别执行当前 [material_observation](../../../apps/api/app/application/orchestration/knowledge_agent_exchange.py#L541)。按 file_id、source_span、source_revision 和 text 配对，保留重复项，逐一检查投影证据 ID 仍属本次原材料。只在比较两个独立运行的次序时排除请求局部 ID。

| 比较 | 历史工具消息 | 当前代码重算同两份快照 |
|---|---|---|
| 位置不一致 | 8 / 10 | 0 / 10 |
| 材料正文与来源集合 | 相同 | 两次都保留各自原 10 条 |
| 下一步指令字符数 | 685 与 1,330 | 两次均为 1,895，文本相同 |
| 任务描述 | 相同 | 相同 |

[当前排序](../../../apps/api/app/domain/evidence/candidates.py#L93)使用检索分和来源定位等字段。**当前源码下这两条输入的顺序差异已经消失。** 没有运行新模型。拒答样本的修订反馈确实含 `KNOWLEDGE_SEMANTIC_NOT_ENTAILED`，但尚未证明次序或指令变化造成拒答，也没有依据把该例归因于子 Agent。两次均无已确认缺证记录，不能仅因拒答就扩大检索。

## 2. 隔离 A/B/C 实验

[对照入口](../../../apps/api/app/tests/test_supervisor_knowledge_chain.py#L30)走真实的知识执行、证据准入、核验控制、流式事件和主记忆写回，使用合成文件、固定语义候选、脚本化工具模型及核验响应。没有连接外部服务。每组独立签发 grant，除随机 grant_id 外对比授权输入，A/B、B/C 分别验证父证据正文、来源修订、执行预算一致。计划最多 2 次取证、120,000 毫秒，并非给补查另拨一份预算。按工具回执计 1 次检索可能触达两个授权库，库内读取次数另计。

- **A** 由 Supervisor 直接提取知识并提交候选，不进入 RAG 子任务。另以 native 检查简单题能否由原 `run_chat_stream` 从同一语义与资料直接生成和核验。native 仅是隔离对照，不属于已切换的生产入口。
- **B** 使用同一来源与候选，经 [RAG 专家入口](../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L1832)提交。A 与 B 均保留独立核验，刻意不赋予专家更好的答案。
- **C** 与配对 B 先在同一缺证材料上执行相同的 RAG 委派，审核确认布局缺失后，由原调度器进行一次同范围补查。B 只能说明该限制。C 从合并材料重新生成并独立核验，未额外重放首轮检索。

| 场景 | 路径 | 协调 / 子模型 / 重新生成 / 独立核验 | 取证 | 正确事实 / 引用 | 本次毫秒 |
|---|---|---|---:|---|---:|
| 明确上市年份 | native | 0 / 0 / 1 / 2 | 1 | 1 / 1 | 62 |
| 同上 | A | 3 / 0 / 0 / 2 | 1 | 1 / 1 | 1,303 |
| 同上 | B | 3 / 1 / 0 / 2 | 1 | 1 / 1 | 1,714 |
| 已有资料，候选漏写苏州基地 | A | 4 / 0 / 0 / 4 | 1 | 2 / 1 | 2,020 |
| 同上 | B | 4 / 2 / 0 / 4 | 1 | 2 / 1 | 2,871 |
| 原文不含基地，明确尚未核实 | A | 4 / 0 / 0 / 4 | 1 | 1 / 1 | 1,981 |
| 同上 | B | 4 / 2 / 0 / 4 | 1 | 1 / 1 | 2,849 |
| 缺证补查对照的原始条件 | B | 4 / 2 / 0 / 4 | 1 | 1 / 1 | 2,844 |
| 同父证据，新增苏州基地片段 | C | 4 / 1 / 1 / 4 | 2 | 2 / 2 | 2,415 |

每轮断言仅一个 done、没有错误终态，重建会话服务后按请求编号核对数据库中正文和完整引用。一条原文支持两项事实时只出现一个引用。预置错误陈述“海外运营工厂”均未进入最终正文，原有业务事实均保留。第一轮遗漏且原件已含布局时只修订，不再次检索。补查时原片段保持，新增片段的 chunk_id 不同，最终交付可从新快照恢复两项事实与两条引用。

计时从调用流至服务端历史写回结束，含本机图运行和临时文件开销，未包括前置建库、模型网络或外部服务。脚本化模型的调用数由测试输入决定，核验计数包含事实检查及覆盖检查，不能将其视为生产成本。表内单次时延不支持速度排行。native 使用原有知识生成入口，C 使用合并后重新生成的同一用途，均计入生成列。

## 3. 已修复的恢复风险

[补查工具](../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L945)先验证旧授权、缺口、节点、预算，再取证和绑定材料。[调度器](../../../apps/api/app/application/orchestration/supervisor_knowledge_supplement.py)已经保护实际补查次数和执行回执。原先上层工具先写补充材料，再用普通 update 写动作和批次。若两次之间发生取消或新尝试，第二次写没有复查尝试号。这不同于底层调度器重复取证。

- **修复前已复现。** 在隔离存储中逐次观察 change 提交，第一笔附带补查材料的状态同时缺上层对应动作和批次，之后五笔才匹配。没有观察到真实用户越权或重复扣费。
- **修复。** 将材料、委派状态、动作和批次统一交由已有的 [尝试检查](../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L236)在同一存储变更内写入。失败的批次只记录回执。工具记录显式绑定当前流的尝试号。另在 [最终交付快照](../../../apps/api/app/application/orchestration/knowledge_agent_exchange.py#L323)恢复知识范围的类型后再构建签名，消除 Pydantic 将字典按模型序列化的警告。
- **验证。** 同一隔离试验复查每一笔包含补查材料的持久化状态，动作和批次均与该材料匹配。补查后按原封装恢复并验证最终交付。未改变 DTO、配置、角色、预算和主链分派策略，不新增开关。回退仅撤销上述局部修改，保留既有历史、索引、调度器回执及其他工作区改动。回退后恢复原有两次写入的时间窗口。

### 取消与截止时间

[知识核验中取消](../../../apps/api/app/tests/test_bounded_knowledge_loop.py#L290)曾触发二次异常。正常的写入保护会拦截已停止的请求，外层记录失败原因时也被拦截，导致流无法发出取消错误和终止事件。[修复后的终止处理](../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L2325)仍检查尝试号和既有终态，在同一锁内确认是否已取消或过期。停止时仅保留失败诊断并阻止交付旧结果，再发出相应进度、错误和 done。用例核对未执行下一个查询、没有文件及答案、状态已记录取消原因。

另外两例因调用已移除的技能参数而在进入路由前失败。[更新后的夹具](../../../apps/api/app/tests/test_bounded_knowledge_loop.py#L123)通过实际聊天入口核对两种旧选择都按[当前合同](../../../apps/api/app/api/chat.py#L217)返回 HTTP 410 和 `chat_skill_retired`，并且没有执行能力。没有恢复已下线的功能。

## 4. 执行复核与决策

在根目录使用项目后端环境的既有依赖，显式加载 AnyIO 插件及受控测试配置。下面的命令只运行表格中的四个场景，输出以 delegation 开头的逐轮指标。试验不读取原企业资料或留出题。

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:PYTHONPATH = 'apps/api'
$env:LANGCHAIN_TRACING_V2 = 'false'
$env:LANGSMITH_TRACING = 'false'
$base = Join-Path '.tmp/verification/delegation' ([guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $base -Force | Out-Null
apps/api/.venv/Scripts/python.exe -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider --basetemp (Join-Path $base 'pytest') -o addopts= -q -s -W error::UserWarning apps/api/app/tests/test_supervisor_knowledge_chain.py -k planned_overview
```

- [有界补查与保护](../../../apps/api/app/tests/test_supervisor_knowledge_supplement.py#L107)覆盖撤权、预算、重复调度、取消、超时、迟到写入与未知执行窗口。[重新准入](../../../apps/api/app/tests/test_supervisor_supplement_ingress.py#L567)检查无新增证据及恢复后的权限。[恢复链路](../../../apps/api/app/tests/test_supervisor_knowledge_chain.py#L310)覆盖主模型直接提交与 RAG 子任务的中断恢复，要求不重取资料。
- 运行记录位于本机隔离目录 `.tmp/verification/delegation/`。初次断言失败的批号以 `b093f30e` 开头。对照夹具最初比较了独立签发的 grant 哈希，因每次都签发新 ID 而失败。逐字段确认仅 grant_id 不同后改为核对授权输入和证据来源，未放宽正式校验。最终四组、九轮含历史重读的批号为 `00c13589`，通过。更大范围定向回归另行汇总。
- 11 个文件的首次回归 `4b473feb` 通过 325/328，上述 1 条取消和 2 条退役接口用例失败。修正后按取消、截止时间和旧技能选择筛选，`1c5fe5f9` 通过 10/10。后续增加迟到、恢复检查，`60c903ee` 有 6 条在写入临时文件时因 Windows 路径过长失败。仅缩短隔离目录名后复测，`9243c6fb` 通过 38/38，含前述 10 条。没有整批重跑 328 条。
- Ruff 0.15.22 的 F、E9 检查及 git diff --check 通过。四个文件的全量格式检查未通过，原有 E701、E702、E731 共 71 处，未对无关段落整体重排。

复核 38 条时，在上面的环境中另建一次隔离目录并执行下面的命令。

```powershell
$base = Join-Path '.tmp/verification/delegation' ([guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $base -Force | Out-Null
apps/api/.venv/Scripts/python.exe -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider --basetemp (Join-Path $base 'pytest') -q --tb=short apps/api/app/tests/test_bounded_knowledge_loop.py apps/api/app/tests/test_bounded_chat_agent.py apps/api/app/tests/test_bounded_agent_online.py apps/api/app/tests/test_bounded_model_attempt.py apps/api/app/tests/test_bounded_model_late_result.py apps/api/app/tests/test_supervisor_knowledge_supplement.py -k 'cancel or deadline or enter_a_skill or attempt or late or export_failure_resume' -o addopts= -W error::UserWarning
```

| 类型 | 当前建议 | 进入下一步的证据 |
|---|---|---|
| 明确单事实 | 保持既有选择，保留直接链路作为低开销候选 | 相同权限、发布与预算下验证真实模型、刷新、恢复，关键事实无退化且实际协调调用下降 |
| 概述、矛盾或例外 | 先检查已入证内容，现有材料足够时只修订候选 | 专家能比主模型多保留必要事实，且错误陈述和重复检索不增加 |
| 已确认缺证 | 保留一次同范围补查，证据不新增、无法判断或授权失效时停止 | 逐次保留父证据与新增依据，追查实际耗时和成本 |
| 订单到发运、销售统计及报告 | 继续依赖现有受控工具和验证，标准报告不附加调查 | 按第四阶段逐来源核对明细、期间、交付文件与读者授权 |

[现行计划判断](../../../apps/api/app/application/orchestration/supervisor_task_plan.py#L119)仍允许单项知识目标进入监督。没有从支持列表删除知识目标，也未开启任何直达捷径。本轮未验证线上模型、真实 RAG 子任务输出质量、UI 或发布版本。后续先在同条件下复测 R01，独立标注可支持陈述，分别固定证据与候选核验，避免把不同输入下的成功次数当作委派净收益。
