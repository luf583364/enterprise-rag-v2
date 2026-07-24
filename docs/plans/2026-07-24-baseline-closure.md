# 2026-07-24 基线收口执行计划

## 目标

把 2026-07-22 至 2026-07-24 的 Query Routing、Execution/Evidence、
知识库摄入、服务端消息持久化和控制台前端改动收口为可复现、可回滚、
可继续设计 Evidence -> Analysis 边界的稳定基线。

本计划不执行人工浏览器冒烟、不批准 Owner Gate、不切换权威
Execution/Evidence 链，也不开始 Evidence -> Analysis 新合同。

## Owner 已确认

- 当前被删除的历史测试文件是人工、有意删除，不恢复。
- 手工冒烟测试和最终 Owner 现场验收留到自动收口完成后协作执行。

## 自动收口批次

1. 修复当前后端全量回归的 5 个失败。
2. 检查已删除测试是否仍被配置、文档或测试清单引用。
3. 验证 Alembic 0017/0018 的版本链、upgrade/downgrade 和数据兼容性。
4. 验证四处 feature flag 镜像和关闭回滚路径。
5. 运行后端全量、evaluation、前端测试、前端构建和 `git diff --check`。
6. 重新运行 Query Routing 与 Execution/Evidence 自动门禁并更新报告。
7. 按运行时合同、摄入/持久化、前端/文档三个可审计批次提交。

## 完成条件

- 后端全量测试 0 failed。
- evaluation 0 failed；skip 只允许已声明的外部环境条件。
- 前端测试和生产构建通过。
- Alembic 验证通过。
- 自动门禁的机器检查全部通过；因 Owner 样本/人工签署而保持
  `INCOMPLETE` 的项目必须在报告中明确列出，不能伪造为 PASS。
- 工作区不再包含未归类代码改动；手工冒烟清单单独保留给 Owner。
