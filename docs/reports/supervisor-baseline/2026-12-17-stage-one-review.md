# 第一阶段收尾复查

2026-12-17，本地工作区 `codex/supervisor-delivery-b`，基线 `e7662586`，含未提交和未跟踪的文件。两项代码优化已交付，保留独立审查与业务验收。未进入下一阶段。

## 审查入口

| 文件 | 复查重点 |
| --- | --- |
| [knowledge_answer_blocks.py](../../../apps/api/app/application/delivery/knowledge_answer_blocks.py) | `statement_key`、`reading_groups` 与 `claim_with_references` 控制普通陈述的归并、结论顺序及原始引用。该文件尚未跟踪，仅看 git diff 会遗漏 |
| [goal_delivery_projection.py](../../../apps/api/app/application/delivery/goal_delivery_projection.py) | `_shared_statement` 与 `_render_fact_sections` 处理逐主体结果。核对缺项、时效限制和不同主体、不同维度的边界。普通入口见 `render_goal_delivery_entry` |
| [goal_composite_delivery_projection.py](../../../apps/api/app/application/delivery/goal_composite_delivery_projection.py) | `_compose` 区分签名原文与展示副本。流式正文和 AnswerView 均用展示顺序 |
| [goal_document_analysis.py](../../../apps/api/app/application/analysis/goal_document_analysis.py) | `_analyze_point_difference` 先给差值及方向，再列前后两个原值。核对零值、负值、精度、单位、证据 ID 及计算引用 |
| [呈现测试](../../../apps/api/app/tests/test_knowledge_answer_blocks.py)和[计算测试](../../../apps/api/app/tests/test_document_point_difference.py) | 两个文件尚未跟踪。检查同一信息重复出现、跨分节、原顺序要求、同名不同条件、重复业务记录、结论与表格顺序 |

具体行为见[交付合同](../../api/answer_view_model_v1.md#2026-12-17-知识问答去重与结论顺序)。不同措辞的近义关系、有歧义的简称和不同适用条件保留原文。尤其不能据此认定 K01 中分别从母子公司角度作出的不同陈述已全部合并。未增加模型调用、修改检索范围或更换 Supervisor。

## 运行与验证

本机 5100 初查无监听，`app.prepare_database --check` 返回 0064 与 head 一致。使用项目虚拟环境在 `apps/api` 下启动 `-B -m app.main --no-reload`，只启动后端。两次就绪检查成功，API 0.5.2，监听 PID 39092，启动记录中的 861 个模块与工作区一致，包括以上四个生产模块。构建标识为 `sha256:d278fe619e550851c8ea224d82a2df1451a29837e813474613c7b08be749dd22`。后续重启或修改代码后应重新核对。

本机 JUnit 结果位于 `.tmp/verification/stage-one/<批次>/results.xml`。修前 `6c7f3858` 有 6 项失败，涉及重复陈述、共享主体关系、表格顺序和三种差值。修后 `7e435066`、`564b84ae`、`c2e0bc18` 分别通过 138、61、46 项。补充同段非相邻重复场景后，`01c2dc17` 重跑相关 73 项全部通过。四批按测试类与用例名去重共 246 项。主体篡改夹具保留一条 Pydantic 序列化警告。前端 AnswerViewRenderer、DeliveryBlocks、blockRegistry 共 61 项通过。六个 Python 文件通过 Ruff 检查。

在仓库根目录的 PowerShell 中可以复核当前后端与最后一组定向测试。

```powershell
curl.exe --noproxy '*' -fsS http://127.0.0.1:5100/readyz
.\apps\api\.venv\Scripts\python.exe -B scripts/verification/runtime_identity.py --check-local-source 5100
$base = Join-Path (Get-Location) ('.tmp/verification/stage-one/' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $base | Out-Null
Push-Location apps/api
try {
    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp "$base/pt" app/tests/test_knowledge_answer_blocks.py app/tests/test_document_point_difference.py app/tests/test_document_narrative_delivery.py app/tests/test_goal_composite_answer_view.py app/tests/test_subject_clarification.py::test_fact_partial_multiple_goals_share_admission_and_fail_closed app/tests/test_record_range_runtime.py
} finally { Pop-Location }
```

## 验收状态

本轮没有调用真实云端模型重新跑 30 题，也没有执行全量 CI。请独立复核具备条件的原题、核心题新会话及连续会话重复结果。分别核对正确率至少 90%、核心事实一致率至少 95%、关键数值与引用对应 100%、明显重复和错位及不必要拆表 0 次、新增模型调用 0 次、权限和数据隔离回归 0 次。缺少前置条件的用例单列。由负责人确认达标后结束第一阶段。
