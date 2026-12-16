# Supervisor 与五类专业能力 · 隔离验收记录

> [2026-12-16 复验结果](2026-12-16-isolated-follow-up.md)更新了 F02、R04 和 D06。下文保留首次失败和当时的判断。

2026-12-15 · [执行计划](../../plans/2026-12-15-supervisor-specialist-roadmap.md) · [业务题与原判据](2026-12-15-business-quality-baseline.md) · [检索](2026-12-15-retrieval-experiment.md) · [委派](2026-12-15-delegation-experiment.md) · [跨专业协作](2026-12-15-specialist-acceptance.md)

**建议保留 Supervisor 的统一入口、现行路由和授权边界，暂缓扩大使用范围。** 当前优先解决 F02 的计算覆盖和 R04 的资料定位。固定证据后，简单题增加专家调用未增加事实。核实缺证后，一次同范围补查才观察到新增事实。没有依据把所有知识问题一律交给子 Agent。

## 1. 本轮交付与门槛

基准为 `codex/supervisor-delivery-b` 的 `e7662586` 加本地工作区。开始时已有大量修改及未跟踪文件。测试读取的是工作区源码，单独检出该提交无法复现当前组合。北京时间，未确认运行中服务的实际加载版本、真实模型发布、单价、试点身份或正式业务快照。仅用本机只读资料、历史快照、合成文件、隔离数据库、模型替身及进程内 HTTP。系统代理保持原状，未发起真实业务测试、重建发布索引、修改开关、重启或部署。

| 计划项 | 隔离结果 | 尚缺的证据 |
|---|---|---|
| 1.1–1.4 基线 | 已列 30 场景、8 道加测、首批 6 题判据和两次历史差异。4 道留出候选未用于本轮调试。保留冻结评测及首次原判据 | 独立实例人工复审和近重复筛查，正式账号、来源与模型版本 |
| 2.1–2.6 知识 | 对照四份原件、成员与切片，修复列表尾项污染和编号误匹配。用相同预算比较检索策略，保留退化反例 | 新解析结果的独立索引和映射审核、OCR 页、真实向量和重排、同权限预览与聊天最终入证 |
| 3.1–3.5 委派 | 历史 R01 分解、4 组 9 轮对照、补查与恢复、取消和迟到写入保护。保留现有调度 | 真实同条件重复运行，人工核实陈述、引用和调用成本 |
| 4.1–4.5 专业协作 | C1 双来源有隔离正反例。C2 合成数值与重开 XLSX 可回查。C3 部分问法通过，F02 原句漏答。C4/C5 已列合同差距、估算与失败语义 | 正式业务期间及字段、受限角色对账、C3 原句交付、C4/C5 联合使用审批与实现 |
| 5.1–5.5 试点 | 已演练任务、续读、历史、撤权、恢复和开关回退的隔离路径，补齐自动脚本的任务回执 | 按负责人决定保留真实试点待办。未签发阶段通过、合并或开放结论 |

### 30 题逐项对应

**真实验收登记仍为 25 题未执行、3 题环境受阻、2 题待接入。** 无本轮真实通过或失败记录，不计算通过率。下表仅列本轮能支持判断的局部证据。离线漏答、历史拒答和替身测试单独记账。

| 组别 | 已经检查的内容 | 待补 |
|---|---|---|
| K | K01、K02 的主体材料进入上下文。K03 完整型号和规格只剩 1 行，K04 精确命中 2 行。K05 十条中仅一条来自题设文件，未找到支持完整总数的证据 | 实际主体澄清、单位与完整行引用、K05 拒绝猜数 |
| R | R01 原始检索一致，回答材料次序与指令存在历史差异。R03 主条款及例外相关的两页可取。R04 指定原文掉出初召回。R05 规划材料命中 | R02 缺旧版及生效依据。R01、R03 重复实测，R04 两份原件冲突并列，R05 不从规划推投产 |
| B | B01 订单集合、B02 依赖与去重、B03 授权空集、B04 双类引用、B05 撤权和断点恢复均有隔离断言 | 正式订单逐笔对账、第二笔的多轮指代、有效制度与字段可见范围 |
| A | A01 环比 −30 万元、A02 同比 +40 万元、A03 纠正下滑前提、A04 客户贡献可独立分解、A05 缺月保护 | 实际销售归属及币种、逐句引用、A05 三个月原句，缺月不可当零 |
| F | F01 两列金额、F03 同名换版、F04 跨会话及跨主体读保护已隔离验证。**F02 原句隔离漏答** | F01/F03/F04 的真实最终聊天与历史。F02 完整计算与归因。F05 待接入双源对账 |
| P | P01 月报重开、P02 区域贡献、P03 地区过滤、P04 失败与恢复分项检查 | P01 缺正式期间快照，P03 缺只见华东的身份。P02 需验读者范围。P04 同一次失败至下载。P05 待接入综合简报 |

## 2. 原件、切片与可见范围

用只读 SQLite 活动发布清单筛选启用且未撤下的资料，逐份核对原始文件 SHA-256、文档与修订身份、索引记录的原文哈希。只在本地重新解析，以下记录数来自原发布，不代表候选已上线。资料编号沿用基线。

| 资料与原发布记录数 | 本轮运行观察 | 边界与处理 |
|---|---|---|
| D01 宣传页 DOCX，13 | 当前解析 27 块、2 表，默认切片上限 600，4 段正文与原发布逐段一致，含第 10 段的 552 米 | 保留原文。R04 先查两份指定文件的候选位置 |
| D06 产品手册 DOCX，154 | 423 块、29 表。首表把清单末项“纤维料 Y381H”用作所有行标题。修复后 Y381H 从 4/4 行回到实际 1/4 行。表序号 0、5、15 的 23 行及表头保持不变 | [解析器](../../../apps/api/app/domain/ingestion/parsers/docx_parser.py#L81)仅抑制相邻同标记的普通清单尾项。[合成回归](../../../apps/api/app/tests/test_docx_parser.py#L97)覆盖其他牌号被污染及正常标题 |
| D03 性能对标 XLSX，563 | 23 张工作表。上海石化 r2–r4 与发布一致，检查 A3:A4 合并、空格位、SCF35 120K、7000 g/km、220 GPa | 抽样行无独立零值。零值另用合成样本检查，不能把空格填零 |
| D07 PDF，36 | 严格解析在第 3、5、17 页提示需 OCR。提取 15 个可用文字块，默认重切 25 段，与已发布切片有差异。第 1 页日期、76.97%、48.37% 和“核心数据汇总”，第 2 页“PP日度成交量”可核对 | 未调用 OCR。跨页续文、图题归属有合成保护用例，图像页的实际识别质量未知 |

**重建前有一项兼容风险。** [table_signature](../../../apps/api/app/domain/table_facts/signatures.py#L17)把标题是否存在写入签名。D06 三张表去掉伪标题后，同表头下签名会改变。先在独立候选版本复核已学习映射、行数、单位和引用，再决定是否发布。保留旧发布。不得将旧签名的映射直接套到新表。

### 同预算比较与用时

[可重复实验](../../../scripts/evaluation/compare_retrieval_candidates.py)中 16 题共 23 个预选锚点，现行本地上下文收进 21 个。书名优先候选收进 23 个，却会把明确要求排除的旧版放到第一名。R04 指定的 500 米及 552 米原文原排第 48、52 位，初召回已截断。暂缓该策略及通用向量融合。R03 相关段已在上下文，不据此扩大取证预算。锚点合计只用于排错，不代替完整标注后的逐题召回率。

额外对同一静止快照做串行计时，复用实验的 snapshot、内存存储、编号保护、retrieve_raw 和 finalize_multi_kb，每题先查 1 次、再查 3 次，四次返回 ID 及顺序一致。读取和装载 pdf 库 2,748 条约 41.9 ms，policy-v2 库 127 条约 2.7 ms。首次查询前未清系统缓存。下表不含启动、授权、网络、查询向量、模型重排、生成和核验，未触发真实重排，降级率未知。

| 题目 | 首次 ms | 后三次中位 ms | 上下文位置 |
|---|---:|---:|---|
| K01 | 103.7 | 99.7 | 5 |
| K04 | 21.0 | 20.8 | 1、2 |
| K05 | 100.0 | 101.1 | 缺证题，不计正例名次 |
| R01 | 96.4 | 96.4 | 6、1 |
| R04 | 100.8 | 101.3 | 均未进入 |
| R03 | 6.1 | 5.9 | 1、7 |

## 3. 交付、恢复及本轮修复

- **R01 两次记录。** 各有 1 次成功取证、相同的 10 条原始回执，两次都由协调模型提交候选，RAG 专家调用 0。历史给模型的片段有 8/10 个位置不同，指令也不同。当前代码对原材料重算次序差为 0，未重新生成回答。无法据此认定拒答已消失。各用途计量为 8 次和 12 次，见[分项记录](2026-12-15-delegation-experiment.md)。
- **运行状态。** 修复补查时材料先于动作和批次落盘的问题，恢复时保留知识范围类型。取消或超时后写诊断曾二次抛错，已加入同次尝试与终态校验，停止后不交付保留内容。没有新增编排链或取消后重置预算的入口。
- **聊天生命周期。** [转发入口](../../../apps/api/app/application/conversation/chat_service.py#L1134)关闭时显式关闭内部异步流。修复前两个[中断测试](../../../apps/api/app/tests/test_execution_task_progress_sse.py#L183)中，外层已关闭，工作协程尚未停止。修复后两例都等待工作协程退出。可断线重连的持久任务仍按原策略执行。
- **相同运行。** [HTTP 与 SSE 测试](../../../apps/api/app/tests/test_supervisor_http_sse_bridge.py#L48)用进程内 FastAPI、替身上游和隔离会话，关联响应头、任务详情、从第 2 条后续读的事件、重新加载的消息。逐项核对会话、请求、正文、视图哈希及引用。不能证明真实浏览器、真实外部认证或真实文件下载。另修正测试中提前序列化事件、完成后再取工作任务的竞态及遗漏两个可空状态字段的问题。
- **同名附件。** [真实存储实现的隔离用例](../../../apps/api/app/tests/test_attachment_analysis_reuse.py#L100)先后上传 S1、S2 到临时目录，重新打开后按各自引用取回原件和清单。7 月销售 210→220 万元，应付两次均 205 万元。复用键不同，跨账号、跨会话读取原件和清单均拒绝。测试初版误把清单正文哈希当原件哈希，已改为逐字节比对原件，并按清单独立计算金额。
- **销售与文件。** 修复混入合计行导致重复求和及 XLSX 销售总额为文本。合成快照重新打开为 3 笔、2,100,000 元及 2,050,000 元，均为数值。已有文件未重写。
- **F02 仍未通过。** 语义选路替身下通用全文读取已取回 10 行，交付仅列 8 段，缺 S07。需要回答销售额 240→210 万元、降幅 12.5%、E1 减少 35 万元及 S04/S07 依据。定向调查支持先选区域再看客户，不能保证得到全体客户最大贡献者。禁止据此把证据完整率算作回答正确率。下一步先确认全体客户贡献按方向还是绝对额排序、缺行与并列处理。用“最大变化客户位于另一地区”的反例复验，保持附件独立授权和计算复核。

### 回退

[运行器隔离演练](../../../apps/api/app/tests/test_bounded_supervisor_run.py#L64)中正常关闭后原请求仍按已绑定的运行器重放，新请求走兼容路径。紧急停止阻止新执行与恢复，历史仍可读。测试仅改内存配置。本批均沿用现有能力和控制面，未新增或切换环境开关。实际回退须按改动范围还原对应代码与调用方，保留复现样本、用户数据和旧索引。仅切换 Supervisor 不能撤销共享解析、匹配或 XLSX 修复。若回退金额校验，应停用含合计与明细混排的输入。

## 4. 复验记录

各批次有交集，不能相加。后端在 `apps/api` 使用本地虚拟环境，按批次指定新的短目录。主批取自 45 个文件，保留本机 JUnit，避免在共享材料中附上原始记录。

| 范围 | 实际结果 |
|---|---|
| 后端主批 `6bf6204` | 587/591 通过，零跳过。两例调用退役的 office_skill_chat 参数，两例取消后写诊断再次触发 AGENT_CANCELLED。该进程已在修复前加载代码 |
| 修复后重新启动的测试进程 | `15b27d9` 知识循环 25/25，`c996f86` 迟到结果、尝试、HTTP、服务端记忆、进度及附件销售 57/57。四个失败的原测试名均在这两份 JUnit 内通过，未整批重跑 591 项 |
| 其他定向批次 | `2845aed` 附件复用和访问 49/49。`d23c98f` 事件和关闭 31/31。`018f835` 正文、跨页、OCR 替身、附件与 HTTP 73 通过，名称过滤排除 1 项。`bd47463` 重排、附件、预算、解析、XLSX 57 通过，含重新纳入的附件模块 |
| 三个专项 | 检索回归 157 通过，2 个警告。委派首轮 325/328，修复后的 38 项定向复验通过。专业协作的合成报表及相关回归 65 通过，追加 F02 证据测试后附件专项 17 通过。详见页首分报告 |
| 评测脚本 | `python -B -m pytest -p no:cacheprovider -s tests/evaluation/test_business_quality_runner.py` 11 通过，使用模拟传输。根目录 `python -B scripts/evaluation/run_business_quality.py --suite all --plan` 仅预览 26 题、34 轮、预计 38 次提问，12 题列出跳过原因。不能自动覆盖全部试点 |
| 前端 | 在 apps/web 运行以下 9 个文件，237 通过。首次 Vitest 工作线程上下限冲突，显式指定范围后通过 |
| 静态与环境 | 本轮涉及的 Python 文件 Ruff E9、F 检查通过。跟踪文件差异检查无空白错误，有换行符提示。委派组报告记录既有 71 处风格问题。早期 Windows 临时路径过长造成的文件错误已用短路径复验。未跑整仓 CI |

### 复测命令

以下后端命令从 apps/api 运行，使用独立短目录，避免覆盖之前的原始 JUnit。

```powershell
$dest = Join-Path '../../.tmp/verification/sv' ([guid]::NewGuid().ToString('N').Substring(0,7))
New-Item -ItemType Directory -Path $dest | Out-Null
$modules = @(
    'ingestion_pipeline_modules', 'retrieval_infra', 'retrieval_quality'
    'identifier_hybrid_retrieval', 'business_term_retrieval', 'multi_kb_global_rerank'
    'knowledge_base_retrieval_preview', 'retrieval_coverage', 'supervisor_task_plan'
    'supervisor_specialists', 'supervisor_goal_execution', 'supervisor_knowledge_chain'
    'supervisor_knowledge_supplement', 'supervisor_knowledge_resume', 'supervisor_lf_chain'
    'governed_knowledge_record_composite_primary', 'governed_analytics_execution_v2', 'attachment_full_text_primary_runtime'
    'attachment_targeted_primary_runtime', 'attachment_sales_report', 'report_work_intent'
    'governed_standard_report_coordinator', 'supervisor_report_specialist', 'supervisor_http_sse_bridge'
    'supervisor_http_sse_server_memory', 'citation_single_source_v1', 'bounded_agent_online'
    'bounded_agent_terminal', 'bounded_agent_run_listing', 'bounded_agent_store_journal'
    'bounded_supervisor_run', 'bounded_supervisor_config', 'route_plan_rollback'
    'execution_progress_history', 'attachment_terminal_history', 'chat_delivery_view_sse_v1'
    'answer_view_sse_v2', 'execution_task_progress_sse', 'supervisor_mainline_acceptance'
    'docx_parser', 'execution_task_progress_v2', 'bounded_model_late_result'
    'bounded_model_attempt', 'bounded_progress_window', 'bounded_knowledge_loop'
)
$files = $modules | ForEach-Object { "app/tests/test_$_.py" }
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 'tmp') --junitxml (Join-Path $dest 'results.xml') --tb=short @files
```

以下前端命令从 apps/web 运行。

```powershell
.\node_modules\.bin\vitest.cmd run src/utils/sseParser.test.ts src/utils/sseParser.supervisor.test.ts src/utils/sseParser.progress.test.ts src/utils/deliveryStream.test.ts src/utils/citationSources.test.ts src/stores/chat.test.ts src/stores/chat.lifecycle.test.ts src/api/chat.agentTerminal.test.ts src/api/chat.test.ts --minWorkers=1 --maxWorkers=2
```

## 5. 真实试点待办与工期

1. 负责人先确定试点身份、规则版本、指定知识库、两类业务角色、正式销售快照、模型用途与版本、预算、禁止外发范围、结果读者及回退责任人。仍需 R02 旧版、P01 正式月报独立对账值、P03 华东受限角色。冻结标准并完成留出实例复核。系统代理不做变更。
2. [自动脚本](../../../scripts/evaluation/run_business_quality.py#L171)默认只预览。取得任务头时核验运行、会话和请求 ID，记录任务状态、模型计数及可用的视图摘要。没有任务头需人工核实路径。脚本只控制本机客户端直连，无法保证后端或系统级流量也直连。真实试点另行核实网络、额度与身份后再运行。不得仅凭关键词初筛放行。
3. 先对 K01、K05、R01、R03、R04 和 F02 检查必须事实、限制、逐句来源和历史。按原计划 30 题登记，6 道稳定性题各 3 轮，共 42 轮，X 组另加 8 轮。无法执行的保留原状态，不能换题补分。复验断线、重试、撤权、版本变更、迟到结果及 P04 同次恢复下载。
4. 获准后另做并发 1、5、10 的独立样本，可用资源允许再试 20。先定资源和错误停止阈值，区分预热、降级、首个有效内容、完整交付与各阶段 P50/P95。按计划建议至少 27/30、每组至少 4/5、严重错误为零且 C1–C3 分别通过，才提交限定范围评审。完整验收须 C1–C5 全部通过。

**剩余工程量为初估。** 以一人、可复用当前五层主链、授权和对账样本齐备为前提，以下不包含等待审批、外部系统改造或全量重建。不能用多代理并行时长扣减原计划人日。

| 顺序 | 预计人日 | 完成依据 |
|---|---:|---|
| 试点前收敛 | 4–8 | F02 口径和反例 2–4，R04 限定与排除、D06 独立映射复核 1–2，准备实际对账与独立实例 1–2 |
| 真实试点 | 5–8 | 沿用原估算。逐轮登记，C1–C3 及回退、负载验证。新暴露问题另估 |
| C4 双源对账 | 6–10 | 联合授权与绑定合同 1–2，逐笔取数、匹配及双端证据 3–5，失效与重复键回归 2–3。若正式明细缺金额字段，另排来源改造 |
| C5 综合简报 | 5–9 | C4 独立通过后，复用分析与规则并评审读者合同 1–2，证据核验与报告版本 2–4，改区域、换读者、撤权及恢复 2–3 |

C4、C5 是[评审方案](2026-12-15-specialist-acceptance.md)，本轮未扩大数据权限，未开放新组合。审批前只能继续隔离验证。
