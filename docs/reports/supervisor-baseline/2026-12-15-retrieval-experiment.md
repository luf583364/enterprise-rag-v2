# 检索实验与编号修复

2026-12-15 · 工作分支 codex/supervisor-delivery-b · 基线提交 e7662586 加当前工作区 · 对照[计划 2.2–2.6](../../plans/2026-12-15-supervisor-specialist-roadmap.md)与[开发题](2026-12-15-business-quality-cases.jsonl)。

**结论**　保留共享编号匹配修复。书名号优先和通用词法加向量融合暂不接入线上。前者在 R04 救回两段原文，但会把用户明确排除的文件提到第一名。后者在同预算下可能挤掉只靠语义命中的片段。未改变开关、发布、权限和原始资料。

## 1. 可复现缺陷与修复范围

**已运行验证**　在相同原件、启用记录及词表下，原编号匹配会把整段去掉非字母数字后做子串搜索，导致型号前缀、后缀和跨单元格数字误命中。下面统计了每库完整候选集合，旧值按原判定复算，新值用修复后的存储查询。

| 题号 | 任一编号命中，修复前后 | 全部编号同时命中，修复前后 | 核对依据 |
|---|---:|---:|---|
| K04 | 10 → 2 | 10 → 2 | D03 上海石化工作表 SCF35 只有 60K、120K 两条，8 条带 S 或 J 后缀的行不应匹配 |
| K03 | 16 → 8 | 2 → 1 | SCF35 和 120K 同时匹配的正例只留工作表第 4 行。其他型号的 120K 行仍算部分命中，不能直接当答案 |
| X02 | 6 → 6 | 2 → 2 | 保留斜线并列的两个牌号和分别记载每个牌号的表行 |

**静态代码确认**　[matched_identifiers](../../../apps/api/app/domain/retrieval/identifiers.py#L60) 只用整段归一化做快速排除。命中须复用已有编号提取规则并匹配完整编号，另识别斜线分隔的牌号。未改路由提取、生成、权限及引用。共用调用方包括 [SQLite](../../../apps/api/app/infrastructure/vector/sqlite_store.py#L235)、[内存库](../../../apps/api/app/infrastructure/vector/memory_store.py#L182)、[完整表行保护](../../../apps/api/app/domain/retrieval/selection.py#L112)、[跨库保护](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L482)及[回答回退](../../../apps/api/app/application/orchestration/answer_service.py#L1183)。错误合并的 OCR 字段和被空白拆开的非标准编号需要另外核对，不能保证被识别。回退仅还原本次匹配函数差异，保留失败样例，不动索引及环境。回退会重现前缀误命中。

## 2. 同预算片段追踪

在仓库根目录使用后端 Python 环境执行。只对已获准、静止的本地 SQLite 快照使用，脚本拒绝存在 WAL 或 journal 的数据库。脚本不发送资料，不写入数据库。若当前快照与原标注的行数或标称排名不同，应单独重建基准，不覆盖原题。

```powershell
python -B scripts/evaluation/compare_retrieval_candidates.py --snapshot data/app.db
```

[实验入口](../../../scripts/evaluation/compare_retrieval_candidates.py#L84)按工作区活动发布取未撤下、未停用且启用的记录，读入内存后复用 [retrieve_raw](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L352)、[预览排序和展示](../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L197)、[finalize_multi_kb](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L429)。测试选用无查询向量的本地上下文、编号及词典规则，每库常规初召回 20 条，预览至多 8 条且每文件至多 2 条，上下文目标 10 条，空重排。编号完整行等已有保护优先。逐库评估，X08 两行单独计位。没有模拟员工授权或正式 Evidence 准入。

A 为修复编号后的现行本地策略，B 为仅对 BM25 正分片段按书名号和文件名去后缀完全一致优先的离线试验。若实际原候选与纯词法前列不同，B 保留原候选，避免覆盖编号和词典优先序。A、B 使用相同的过滤后语料、原问和预算。下表按脚本 ranks 的七个位置展示名次，同题多个锚点顺序沿用 JSONL。横线表示截断或去重后目标不在列表内。

| 题 | 库 | 词法 A | 词法 B | 初召回 A | 展示 A | 展示 B | 上下文 A | 上下文 B |
|---|---|---|---|---|---|---|---|---|
| X01 | PP | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| X02 | PP | 1、2 | 1、2 | 5、6 | 1、2 | 1、2 | 5、6 | 5、6 |
| X03 | PP | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| X04 | PP | 2、1 | 2、1 | 2、1 | 2、1 | 2、1 | 2、1 | 2、1 |
| X08 | PP | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| K01 | pdf | 5 | 5 | 5 | 5 | 5 | 5 | 5 |
| K02 | pdf | 6 | 6 | 6 | 5 | 5 | 6 | 6 |
| K03 | pdf | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| K04 | pdf | 1、2 | 1、2 | 1、2 | 1、2 | 1、2 | 1、2 | 1、2 |
| R01 | pdf | 6、1 | 6、1 | 6、1 | 2、8 | 2、8 | 6、1 | 6、1 |
| R04 | pdf | 48、52 | 4、5 | —、— | —、— | 2、3 | —、— | 5、2 |
| R05 | pdf | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| X07 | pdf | 11 | 11 | 11 | — | — | 10 | 10 |
| X08 | pdf | 5 | 1 | 5 | 5 | 1 | 5 | 1 |
| R03 | policy-v2 | 1、7 | 1、7 | 1、7 | 1、2 | 1、2 | 1、7 | 1、7 |
| X05 | policy-v2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| X06 | policy-v2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |

两次复测除耗时外名次一致。共 16 道正向题、23 个预选锚点，纯词法前十 20 → 22，预览展示 20 → 22，离线上下文 21 → 23。R04 在初召回前就落在第 48 和 52 位，复用展示函数后 B 排第 2 与 3，空重排上下文排第 5 与 2。X07 汇总段展示缺失，但可能使用同文件其他段，不能直接算错答。R03 的两页材料已进入本地上下文。X03、X04、R03、X06 命中业务词典，每题 2 个词项。未读取留出题。上述数字只能用于定位，不能推断正式聊天通过率。

## 3. 反例、混合对照与性能

- **书名反例**　对“排除《旧版》，请给出设备维修费用上限”，两份合成资料的 BM25 分别约 0.720 和 0.445，试验 B 错把《旧版》排在首位。后续需要经过确定的文档绑定及意图核验，不能把书名号直接转成访问范围。
- **合成向量对照**　[合成试验](../../../scripts/evaluation/compare_retrieval_candidates.py#L138)固定二维向量，每库取 4 条向量候选作 A，B 从同一结果取前 2，加前 2 个词法候选，在库内以 RRF 合并，同位优先词法。两组再经过相同的跨库 RRF、空重排和上下文选择，全局上限 4。单库 A 给出 a-0、a-1、a-2、a-3，B 选入含明确验收期限的 a-4、保留 a-0 和 a-1，丢失办理期限相关的 a-2，词法候选不足还空出一个位置。加入空库两组不变。加入有 8 条相似摘要的干扰库后，A 给出 a-0、b-0、a-1、b-1，B 给出 a-4、b-0、a-0、b-1。B 并未消除干扰，尚无依据替换当前策略。
- **预览与聊天**　[本地预览](../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L130)用无向量上下文，[显式混合对照](../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L366)需要单独授权。正式检索按 [planner](../../../apps/api/app/domain/retrieval/planner.py#L180) 在精确编号命中后优先返回，否则按已准备的查询向量或本地词法查询，并在适用时加入词典候选。是否重排受[模型装配和影子配置](../../../apps/api/app/application/bootstrap/container.py#L1074)影响。管理台命中不直接证明聊天取回了同一段材料。
- **本地性能样本**　PP、pdf、policy-v2 分别 673、2748、127 条，SQLite 读取与解码各一次约 11.0、40.1、3.7 毫秒。内存 BM25 评分与排序分别为 27.0–27.7、89.7–126.2、3.2–3.9 毫秒。各库题数 5、9、3，未测冷启动或负载。没有取得同一查询向量或可复用的模型调用轨迹。实际查询向量耗时、模型重排排队和推理、降级率、生成与核验分账未知。空重排不能计作模型成功。
- **扩展决定**　R04 两个片段单独就有完整数值，R03 两页已覆盖，K04 的合并型号行有完整标签。现有证据不支持扩大上下文、重切索引或替换存储。

## 4. 验证记录

[新增回归](../../../apps/api/app/tests/test_identifier_hybrid_retrieval.py#L89)修复前 3 项失败，内存库和 SQLite 均错误保留 7 行。修复后最终在仓库测试隔离配置及独立临时目录下，以下 13 个模块 157 项通过，2 个警告，127.03 秒。Ruff 与 git diff --check 通过。

```powershell
$env:PYTHONPATH = 'apps/api'
python -B -m pytest -p no:cacheprovider -s --disable-warnings --tb=short apps/api/app/tests/test_identifier_hybrid_retrieval.py apps/api/app/tests/test_lexical_relevance.py apps/api/app/tests/test_retrieval_infra.py apps/api/app/tests/test_retrieval_quality.py apps/api/app/tests/test_retrieval_coverage.py apps/api/app/tests/test_business_term_retrieval.py apps/api/app/tests/test_cross_kb_rank_fusion.py apps/api/app/tests/test_multi_kb_parallel_retrieval.py apps/api/app/tests/test_knowledge_base_retrieval_preview.py apps/api/app/tests/test_retrieval_preview_repair.py apps/api/app/tests/test_retrieval_operational_failures.py apps/api/app/tests/test_knowledge_retrieval_failure_logging.py apps/api/app/tests/test_retrieval_answer.py
```

未执行线上模型、正式知识库受权预览、数据改写、服务重启和发布。正式复验须在相同主体权限与发布版本下确认聊天实际选库、真实向量和重排、Evidence 准入、引用及最终用户结果。
