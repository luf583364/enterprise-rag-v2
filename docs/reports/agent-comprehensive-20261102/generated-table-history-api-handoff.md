# 已生成表格基线：历史与 API 接线

复用已批准的生成表格投影合同 `docs/api/generated_table_edit_v1.md`。本子任务没有修改 Agent 工具、模型编排或 Analysis 规则；只提供从受控历史文件到 typed base 的宿主回调。

## 来源与接口

`ChatModelSources.latest_generated_files: AgentFilesEvent | None` 从已经一次读取、经过消息来源/actor/session 检查的 safe history 中倒序恢复最近完整助手消息的 `structured_result.agent_files`。旧历史缺字段为 None；事件结构/路径非法或 session 不匹配明确拒绝。`select_history` 判定 standalone 或只保留用户条件时，同步清空该文件清单，不保留已被排除助手消息的文件入口。没有增加第二次记忆读取。

`api/bounded_agent.py::build_agent` 提供同步 `read_generated_tables(ref) -> tuple[GeneratedTableBaseV1, ...]`，传给主任务负责的 `BoundedChatAgent` 构造器。调用时：

1. 复核当前 guard 与当前请求附件 ref 范围，只查看上述历史清单登记的 artifact，不枚举 run store。
2. 调既有 guard 重验旧 run 当前 actor、会话、原来源权限/版本；要求同当前会话且 completed。
3. 没有旧 `analysis_draft` 的查询/摘录产物不作为 base，返回空。旧记录明显属于其他 source ref 时也返回空；这是可选编辑能力“不适用”，不阻断当前附件的合法读取。
4. 复用主执行者新增的 `artifact_file` 校验文件归属、实际 SHA256 和历史 AgentFilesEvent SHA256；同时要求登记 filename 一致。原下载端点也改为复用该 helper，避免两套 hash 判定。
5. 用 openpyxl 只读首业务 sheet，表头与全部行必须逐格等于 run state 的 columns/rows；再调用 `build_generated_table_base` 与旧 Analysis draft 精确绑定。`base_ref` 为旧 run/artifact/hash 的确定性摘要。
6. 只有 base 所有行 `source_refs == (ref,)` 才返回。混合来源返回空，不泄露其它表内容、不 pin；未知本次 ref、旧 run 撤权、跨会话、SHA 或单元格变化仍明确拒绝。
7. 成功后在当前 run 的 `base_files` 去重登记 `{run_id, artifact_id, sha256}`。后续重新校验由主执行者扩展的 guard 负责。

旧格仍来自实际文件，不是模型复制；后续筛行/追加列仍是未验证 draft，不能免除 Analysis 对新增值及整行的核验。

## 验证

- `generated-table-api-tests.xml` 保留首次 collection 环境失败：根 `.venv` 没有 langchain。随后将相邻 Agent 构造器替换为明确测试替身，测试真实 API 闭包、实际 run store、xlsx、guard 和哈希校验，不导入模型运行库。
- `generated-table-api-tests-02.xml`：API 13 项 + ChatModelSources 81 项，共 94 项通过。
- 主执行者复核后补“旧表 B 不阻断当前读取 A”及混合来源不适用语义，`generated-table-api-final.xml` API 最新 14 项通过，替代前次 13 项；当前合计 95 个不同测试通过，不累计重复运行。
- 覆盖同一历史选择同步清空、旧无字段兼容、非法/跨会话 manifest、同文件重复读取 pin 去重、禁止枚举 store、无 Analysis 产物、撤权、跨 actor/session、非 completed、文件 bytes/hash/registry cells/draft cells 变化、其它工具源 scope 与混合来源。

生产文件仅 `apps/api/app/application/chat_model_sources.py`、`apps/api/app/api/bounded_agent.py`。运行时必须与主任务的 callback 构造参数/guard 和 analysis_repair 的 base 类型/纯函数一并同步；已交 runtime manifest，未改其正在执行的独立实例。以上不代替真实第三轮筛选加列的工作簿验收。
