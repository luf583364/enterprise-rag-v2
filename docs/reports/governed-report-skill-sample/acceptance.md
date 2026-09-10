# 六页报告 Skill 示例验收

日期：2026-09-08。全部为合成数据；无数据库查询或线上注册。

- `report.pdf` 实际 6 页，页序为封面、管理摘要、核心经营表现、产品组合、客户与区域、数据口径与附录。
- 六张分页预览已逐页目检，未发现裁切、重叠或空白尾页；每页演示标记保留。
- 产品/区域图使用显式收入列（万元），与同源表一致；产品和区域收入合计均为 1,200 万元。
- HTML/PDF/XLSX 使用同一快照与渲染模型。模板 `sales_analysis_v1@2.5.0`。
- 35 项相关测试通过（本包 10 项、HTML 14 项、渲染基础 3 项、V3 契约 8 项）。另通过 Ruff 和 Skill 打包校验。
- 最初趋势页溢出产生 7 页，被脚本拒绝。精简演示输入中的重复摘要和趋势解读后重新渲染，不删除关键限制，不修改正式模板字号。

测试命令（在 apps/api）：

```text
python -B -m pytest app/tests/test_governed_report_skill_recipe.py app/tests/test_report_html_preview.py app/tests/test_report_render_foundation.py app/tests/test_report_snapshot_contract_v3.py -q
```

已知边界：此包是项目内可复用配方，需要本仓库渲染依赖；不是独立渲染 SDK。没有注册在线 Skill，没有新增 FeatureFlag；无需重启。任意长表/长文和新业务页型未作完整排版验收。需求 YAML 为填写模板，不是执行参数或授权凭证。
