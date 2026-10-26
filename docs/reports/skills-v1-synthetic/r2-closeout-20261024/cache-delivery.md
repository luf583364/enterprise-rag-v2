# copy.v1 缓存、交付与历史一致性收口

2026-10-24。本次只使用已成功的合成管理员任务 `5747c6e4-b992-49cc-9b12-c3257e8c0453`，零模型调用；不更新共享服务、数据库或生产技能。候选仍为 `sha256:3868f96edb2645ebc98d62c54e069654f3006114d1fa58f090bf6efa74d57241`。不将本检查替代员工 B 的真实执行或浏览器验收。

## 实际范围和合同解释

| 对象 | 实际行为及核验含义 |
| --- | --- |
| 输入原件 | 不修改；任务前后及下载检查当前所有权、版本和 hash。漂移后拒绝，恢复同版本后才能下载。 |
| 完整副本 `result-copy-unrecalculated.xlsx` | 仅冻结允许节点写入；本样本 `Data!B2` 从 0 变为 12，保留目标 `000`、粗体、列宽、未选 `C2 =B2*2`。真实字节差分证明支持范围内的未改区域及公式表达式保持。 |
| 公式缓存 | `cache_state=invalidated`、`cache_changes=[]`、`recalculated=false`。失效表示不能使用旧缓存证明更新后结果，不是清空缓存或执行成功重算。零修改路径保留缓存、原件同字节；同样不声称验证过计算结果。 |
| Analysis | `verification=verified_workbook_operations` 表示已确认选区操作及 copy 保留检查；不代表原工作簿中全部数值或公式业务含义通过核验。最终 Delivery 携带 `OFFICE_WORKBOOK_COPY_UNRECALCULATED`，不得转为公式计算成功。 |
| `verified_content_hash` | 既有实际内容抽取指纹，用于受控文件绑定；XLSX 读取可能含原缓存文本，指纹本身不是重算/业务计算证明。最终完整文件 SHA256 仍绑定所有部件。UI 明确收窄“验证”含义。 |
| 独立 `result-selection.xlsx` | 第一轮已核验选区值、来源及异常表，不能包含额外公式。与完整副本有独立 artifact ID/hash；该文件的核验通过不向完整副本缓存传递。 |
| 完整副本预览/PDF/PNG | 继续拒绝，防止原生转换器求值未选公式；不以预览为理由扩大求值权限。 |
| 独立选区 PNG | 本次真实隔离固定 worker 派生成功；只使用无公式的选区文件。PNG 为首页预览，不能替代异常工作表的完整阅读。 |

## 修复的缺陷

1. 预览拒绝此前只依赖服务器生成的文件名。`ManagedSkillRunService.download(..., derivative=True)` 现在在现有当前权限/版本检查后，读取持久化冻结计划，并按首产物 ID 或相同完整文件 hash 拒绝副本派生；文件名仍作兼容防线。`office_skill_delivery` 在派生前后均启用此检查。新参数只用于内部调用，不新增 HTTP/DTO 字段或权限。
2. 管理员最近运行列表原先对全部成功任务显示“已完成”，未显示部分问题及完整副本未重算。现在与聊天任务面板共用 `skillRunStatusLabel`、`skillRunHasFullCopy`、`fullCopyVerificationNotice`，展示“部分完成”和“获准写入及保留检查已通过；公式未重算、计算结果未验证”。详情面板仍分别标注完整副本与选区产物。
3. 历史 DTO 没有新增字段：已有服务器产物名/ID/hash 和 `workbook_summary.unresolved_count` 持久化并原样返回，UI 从这些已存在的字段恢复同一说明。员工消息恢复仍检查会话绑定；跨会话记录不会载入。

## 零模型实际证据

`cache-http/verification.json` 保留第一次检查的全部结果和明确失败，不覆盖。

- 完整副本、选区文件原格式下载均 200，hash 与成功任务一致。
- 完整副本 PDF/PNG 均 409 `skill_copy_preview_unavailable`。
- 原件版本漂移、跨会话和跨 actor 的 original/pdf/png 均 404；恢复原件后 200 且完整字节一致。
- 持久化任务 GET 200，两个产物身份及 `unresolved_count=1` 保留，见 `cache-http/history.json`。
- 探索独立选区 PDF 时返回 409 `skill_conversion_content_changed`，按现有实际文本核验拒绝。后续零模型实际转换已确认：除 `12→12.00` 显示差异外，异常页确实裁切“录”“补充数据”等文字；不能认定只是显示误拒，详见 `pdf-diagnosis/findings.md`。没有放宽校验或把 PDF 失败写成通过。员工 XLSX UI 当前不提供 PDF 按钮。

`cache-png-history/verification.json`、`history.json`、`selection.png`：复用相同任务只补独立选区 PNG 和历史，成功、模型调用 0。实际 PNG 只含选区 ID/Amount 两列及两行，001/002 保持，显示 12.00/7；无选区外 C 列、公式或原件内容。未重新生成 XLSX。

两个既有产物 hash：

- 完整副本：`fa19344c15fadcebcfe1a2f20293bcc7cf6b5a281f410c7f7e3651f78108ccb9`。
- 选区结果：`490787ffa120edbef5b8cc0026d012b8ae8643a1cb373e8d7448c9832ab60cee`。

## 定向测试

- `test_office_copy_delivery_boundary.py`：真实文件测试 full 改名、第二产物别名引用相同 full hash 都不能派生；选区产物及普通旧任务不被误禁。
- `test_office_workbook_copy_runtime.py -k selected_alias`：完整副本冒充第二选区候选时五层核验拒绝、无交付，1 passed。
- 新预览边界 + 原交付 + 任务服务：46 passed。
- `SkillRunPanel.test.ts` + `managedSkills.test.ts`：32 passed；涵盖历史恢复后限制说明与预览按钮。
- `dialogue.business.test.ts` 持久化会话恢复定向：2 passed，保留 full artifact/summary，跨会话拒绝。
- Vue/TypeScript `vue-tsc --noEmit` 通过；新增后端文件 Ruff F 通过。

测试数量存在交集，不用于完成度相加。上述 HTTP 使用独立合成库真实路由与固定 worker，未运行完整浏览器。

## 员工 B 最小正式验收条件

1. 先基于新的超时观测依据决定是否重新发起任务；不因本检查重试模型或扩大 16 轮/240 秒预算。管理员成功不能代替员工成功。
2. 独立 API/前端/合成库，固定 3868 候选、既有批准模型，员工授权与同一用途来源授权有效；不复用过期一次性授权，不切换共享服务。
3. 员工经正式上传 XLSX 基准和来源文件，冻结 Data 工作表 A:B 选区、ID 精确键、Amount 明确覆盖；B2 已物化。基准含选区外 C2 公式及格式，Agent 输入不得包含这些内容。
4. 员工显式选择“完整副本”→任务真正执行→显示部分完成（基准 2、来源 1、选区结果 2、改 1、未匹配 1），完整副本和独立异常文件分别交付；未重算提示必须在当前任务与刷新历史一致。
5. 下载实际文件分别与核验后 hash 一致，写入/未改区域/布局/公式缓存差分检查；完整副本预览拒绝，选区首页 PNG 可用，PDF 仍按当前明确限制处理。
6. 复用成功员工任务检查来源版本漂移、权限失效及跨用户/会话拒绝，再读取历史；失败/超时无成功文件，真实取消和隔离清理仍按既有控制执行。

当前合同足够覆盖本次修复，无新增计算权限、数据合同字段或负责人审批项。独立选区 PDF 显示内容核验兼容及员工 B 浏览器闭环仍是明确未完成项。
