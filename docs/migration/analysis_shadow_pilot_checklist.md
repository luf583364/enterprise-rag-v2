# Analysis Shadow AN-06 Pilot Checklist

第六批只完成“可观测、可人工复核、可离线准入”，不批准现网 Analysis 切流。

## 运行前

- [ ] API 已执行 Alembic 到当前 head（至少包含 `20260725_0020`）。
- [ ] `.env` 中 `PERSISTENCE_BACKEND=sqlite`。
- [ ] `FF_V2_ANALYSIS_SHADOW_V1=true`。
- [ ] `FF_V2_ANALYSIS_DIRECTIVE_V1=true`。
- [ ] `FF_V2_ANALYSIS_SHADOW_REVIEW_V1=true`。
- [ ] `FF_V2_OBSERVABILITY=true`。
- [ ] 重启 API，并确认管理端不是旧进程。

## 采样

- [ ] 样本覆盖 Owner 指定的分析类型，而不是只覆盖一个坏案例。
- [ ] comparison 问法包含双主体、多主体、缺字段、字段冲突和完整字段。
- [ ] grounded/document/report/descriptive 等类型按实际切流范围采样。
- [ ] 人工复核明确标注 better/equivalent/worse。
- [ ] worse 必须标注问题层，并在备注中写判断依据。
- [ ] 复核备注不粘贴 SQL、原始数据库行、凭据或受限文档正文。

## 离线 Gate

Owner 必须显式给出阈值。示例仅演示命令，不代表批准阈值：

```powershell
python scripts/smoke/analysis_shadow_pilot_gate.py `
  --minimum-comparison-records 100 `
  --minimum-reviewed-records 80 `
  --maximum-blocked-rate 0.05 `
  --maximum-worse-rate 0.02 `
  --required-analysis-kind comparison `
  --required-analysis-kind grounded_answer
```

报告写入：

- `.tmp/analysis-shadow-pilot/analysis_shadow_pilot_gate.json`
- `.tmp/analysis-shadow-pilot/analysis_shadow_pilot_gate.md`

判定规则：

- `PASS`：所有安全项通过，且 Owner 阈值明确并满足；
- `INCOMPLETE`：阈值未给、样本不足或分析类型未覆盖；
- `FAIL`：合同/哈希/绑定/lineage 错误，或比率超过显式阈值。

## Owner Gate

- [ ] 抽查 Routing/Evidence/Analysis/Delivery 层归因。
- [ ] 确认自动评估没有冒充语义质量判断。
- [ ] 确认现网答案仍由旧路径交付。
- [ ] 确认 Review 未自动进入 train/golden。
- [ ] 确认 Gate 的 minimum/maximum 阈值由 Owner 签字。
- [ ] 未获得单独的后续批次批准前，不增加主链路切流开关。

## 回滚

设置 `FF_V2_ANALYSIS_SHADOW_REVIEW_V1=false`，重启 API。评估与复核管理接口关闭，
原 Analysis Shadow 对照和现网用户答案不受影响。不要删除迁移或历史控制记录。
