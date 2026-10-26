# 本轮定向回归记录

这些是工具实际返回的结果，不是通过数汇总或业务完成比例。测试在独立临时目录执行，模型调用为0。真实模型/浏览器证据另列。

最终后端范围（工作目录`apps/api`）：

```powershell
.\.venv\Scripts\python.exe -m pytest app/tests/test_office_meeting_execution.py app/tests/test_office_meeting_verification.py app/tests/test_office_meeting_semantic_boundaries.py app/tests/test_office_meeting_budget.py app/tests/test_office_dsh_executor.py app/tests/test_skills_v1_meeting_cases.py app/tests/test_skills_table_acceptance_fixtures.py app/tests/test_office_probe_transport.py -o addopts= -q -x --tb=short --basetemp ../../.p/r2-closeout-final
```

实际返回：`127 passed in 13.49s`。包括单一JSON包装正例，残缺/额外文字/多个JSON/数组/重复键/NaN拒绝，原DSH执行器隔离/预算/取消，以及新增对账匹配与值差异合成样本。期间先前32项、22项已被这组相关范围覆盖，不相加。

根目录Ruff：

```powershell
.\apps\api\.venv\Scripts\ruff.exe check --select F apps/api/app/infrastructure/office_meeting_execution.py apps/api/app/tests/test_office_meeting_execution.py apps/api/app/tests/test_office_probe_transport.py scripts/skills_v1_real_agent_probe.py scripts/skills_v1_table_fixtures.py scripts/skills_v1_meeting_cases.py
```

实际返回`All checks passed!`。已修改tracked文件的`git diff --check`通过（仅既有CRLF→LF提示）。新文件的强类型行为由上面的执行测试覆盖。

副本交付/任务服务46项、别名五层1项、前端32项、历史2项、Vue类型检查见`cache-delivery.md`；B参数组件/任务面板11项及浏览器脚本检查见`copy-browser/README.md`。不同测试集有交集。旧普通聊天/路由/附件回归证据保留，本轮没有改其逻辑，也未重跑无关全仓审计。

本记录不是merge gate全部完成声明：没有全仓pytest/vitest/全冻结业务回归，没有真实业务验收或共享流量切换。
