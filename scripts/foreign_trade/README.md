# 外贸预处理

代码由 `DateResearch/data/cleaning-pilot-20261015` 的试洗实现迁入。
`clean_records.cjs`、`base-classifier.cjs` 和 `policy.json` 是本项目后续优化入口；
旧目录保留作对照，不删除、不修改旧采集任务或旧看板。
本次用原有 10,000 条试洗样本逐字段对照，除了代码版本哈希，迁移前后结果一致。

## 运行

在仓库根目录，使用已安装项目依赖的 Python 3.12 和 Node：

```powershell
node scripts/foreign_trade/verify_batch.cjs --self-check
python scripts/foreign_trade/preprocess.py --data-root E:/TraeWorkStation/DateResearch
```

不需要原网页服务，不访问外网。读取完整 `soho_pp_all_records.json`，流式处理；
禁止混入其他来源、重复 `(data_source, id)` 或在处理过程中变化的原始文件。
`--data-root` 只指定数据目录，不从该目录动态加载可执行代码。

所有运行结果都在该数据目录的 `data/foreign_trade/`：

- `<snapshot_id>/records.jsonl`：规范化观察记录，保留来源 ID、原始数组索引和规则哈希。
  完整原文仍在原始 JSON 中；派生文件不是原始数据的替代品。
- `<snapshot_id>/dashboard.json`：已经聚合的看板快照，最多每类 100 个候选采购方，
  各自最近 3 条证据。最近日期优先，同日按记录数排序；不是评分或完整客户名录。
- `current`：完整快照的版本与内容摘要，最后原子切换。失败不覆盖上一版。
  历史版本保留；需要回退时用对应历史 `dashboard.json` 的 SHA256 和目录名恢复指针。

分类器、桥接器或聚合实现变化都会形成新快照版本。原始文件内容哈希在处理前后核对；
版本未改变时，在分类前校验并复用同一已生成版本；版本目录中的 `integrity.json`
保存 `dashboard.json` 和 `records.jsonl` 的 SHA256，复用与发布均核对。
已有版本损坏时拒绝发布，不通过重算受损文件摘要将其当成正确结果。
重新采集后需再次运行预处理。
页面“刷新快照”只读最新已完成版本，不会触发采集或重新清洗。

2026-11-02：源端刷新及销售/物流快照方案见
`docs/plans/2026-11-02-data-refresh-snapshots.md`；该方案的在线接线尚未完成，
上述按钮行为仍是当前实现。

## 规则维护和验证

1. 在现有分类函数中修改已确认的系统性规则，不在看板重写分类。
2. 将真实问题脱敏后加入校验用例，运行 `verify_batch.cjs --self-check`。
3. 在独立数据工作目录保留 `raw/batch100.json` 和 `raw/batch10000.json`，
   设置 `FOREIGN_TRADE_WORK_DIR`，依次运行清洗与校验：

```powershell
$env:FOREIGN_TRADE_WORK_DIR = 'E:/TraeWorkStation/DateResearch/data/foreign-trade-review'
node scripts/foreign_trade/clean_records.cjs batch100
node scripts/foreign_trade/verify_batch.cjs batch100
node scripts/foreign_trade/clean_records.cjs batch10000
node scripts/foreign_trade/verify_batch.cjs batch10000
```

4. 人工核查原料、制品、混装/冲突以及物流主体。自动校验不等于分类准确率或业务验收。
5. 全量重建后对比各分区和证据。不要用定向试洗样本推算整体市场。

迁移的历史 policy 保留其来源说明，不能据此新增已确认事实。
当前看板只观察来源记录、候选身份和时间，不汇总重量、金额、消费量或市场份额。
