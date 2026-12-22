# 指定文档比较的候选保留

2026-12-16 · 分支 `codex/supervisor-delivery-b` · `e7662586` 加当前工作区 · [上轮问法与反例](2026-12-15-retrieval-experiment.md)

**R04 原题的两处原文均进入离线前十。** 《项目信息》记载 500 米，《20251222宣传页》记载 552 米。资料存在差异，单凭两份记载无法确定实测值。未调用模型，未验证聊天引用、正式预览或实际重排效果。

## 已运行验证

复用同一份静止、启用范围已过滤的本地 SQLite 快照与 16 道开发题的 23 个预标目标。单库初召回 20 条，预览至多 8 条，跨库步骤按单库输入复用实际融合与空重排流程，上下文 10 条。X08 两库分别计位。未读留出集。前后使用同一组输入，对照组在隔离测试进程中复用原正分降序截断函数。原题修复前另有一次独立复现。

| 观察阶段 | 原逻辑 | 修复后 |
|---|---|---|
| R04 纯词法分数名次 | 48、52 | 48、52 |
| R04 初召回 | 均未进入 | 1、2 |
| R04 预览展示 | 均未进入 | 4、5 |
| R04 上下文 | 均未进入 | 1、2 |
| 全部预选片段入围数，依次为初召回、展示、上下文 | 21、20、21 | 23、22、23 |

其余 15 题在以上各阶段的预选片段名次未变。X07 指定汇总段仍未进入预览，进入上下文第 10 位。R04 改为“请比较”或调换书名顺序再问，初召回仍为 1、2。仅填补候选尾部的尝试让两段进入第 19、20 位，却在后续上下文选择时再次丢失。此前所有书名一律前置的反例仍保留在实验脚本。

## 代码范围与回退

[共享候选选择](../../../apps/api/app/domain/retrieval/lexical.py#L29)在 [内存](../../../apps/api/app/infrastructure/vector/memory_store.py#L330) 和 [SQLite](../../../apps/api/app/infrastructure/vector/sqlite_store.py#L432) 已过滤、已打分的同一批记录上执行。限定两份以书名号明确指明的比较问法，要求同一库、两个独立文件、去掉常见文件扩展名后各自唯一。零分记录也参与名称和修订歧义判断。两份正文须命中同一显式主题，带程度限定的问法还检查同一分句的限定词和数字。仅保留每份最匹配的一条原有正分记录，原分和其余记录之间的顺序不变。纯向量对照沿用原排序。无新读取或模型调用，未增加候选预算。编号和词典仍按原计划器的顺序处理，发布版本、来源过滤、实时停用复核和证据准入仍由既有路径承担。

边界为单次已过滤集合。跨库同名、没有书名号、三个以上文件、复杂排除语义和任意改述不在判定保证内。未触发时沿用原检索，不能据此保证排除文档完全不在普通召回中。候选保护只影响选取，后续重排仍可能舍弃候选。回退时整体还原本批两个存储适配器与共享选择函数，回到原正分降序截断。不需要修改配置、迁移数据库或重建索引。

## 复验

在仓库根目录用项目后端环境运行。仅在已获准且无 WAL 或 journal 的静止快照上执行第一条。脚本每个目标的 ranks 第 1、3、4、6 位分别是纯词法、实际初召回、实际预览和实际上下文。其余位置属于上轮书名优先实验，原候选已经偏离纯词法时试验分支保留实际候选。

```powershell
.\apps\api\.venv\Scripts\python.exe -B scripts/evaluation/compare_retrieval_candidates.py --snapshot data/app.db
Set-Location apps/api
$dest = Join-Path '../../.tmp/verification/r4' ([guid]::NewGuid().ToString('N').Substring(0,7))
New-Item -ItemType Directory -Path $dest | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 'tmp') --junitxml (Join-Path $dest 'results.xml') --tb=short app/tests/test_lexical_relevance.py app/tests/test_identifier_hybrid_retrieval.py app/tests/test_business_term_retrieval.py app/tests/test_retrieval_quality.py app/tests/test_retrieval_infra.py app/tests/test_retrieval_coverage.py app/tests/test_multi_kb_global_rerank.py app/tests/test_knowledge_base_retrieval_preview.py
```

[新增合成回归](../../../apps/api/app/tests/test_lexical_relevance.py#L100)首批 12 项中有 4 项失败，两个存储的词法和替身向量均被无关摘要挤占。反例覆盖单一文件授权、其他库、停用、排除、近似名称、同名不同修订、无关分句、纯向量对照、候选预算和非尺寸比较。本机首轮批号 `61cbde4`，最终批号 `754ee2f`，上述 8 个文件 116 项通过，63.85 秒。四个 Python 文件 Ruff 和 git diff --check 通过。
