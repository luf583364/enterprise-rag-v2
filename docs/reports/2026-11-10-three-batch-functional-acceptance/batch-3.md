# 第 3 批 知识库、业务查询与平台闭环

**本地受控验收不通过，完整业务验收未完成**。共 15 项。PASS 4，FAIL 1，BLOCKED 10，NOT_RUN 0。

使用当前工作区与隔离进程，未取得共享服务加载、真实模型或生产数据验收证据。 PASS 表示场景的全部适用关键断言已在表中层级验证。部分机制通过时保留该场景的 BLOCKED。

| 场景 | 受控结论 | 实际结果、替身及前提 | 测试选择 |
| --- | --- | --- | --- |
| K01 | BLOCKED · 原件 KB 上传、索引、检索、引用投影 | 原 V2 Word 在隔离知识库 ready；原问题检索出第 3.1 条和 8/12 小时，引用文件一致。正式发布的原件端到端回答及打开引用待验。 | `batch-3-exact / retrieval[K01`；`batch-3-kb / publishes_one_primary` |
| K02 | BLOCKED · 隔离知识库检索及索引记录 | 真实原件入索引，3 个月、同厂同类、有效记录、4 小时和高风险不适用完整。无嵌入的本地词法配置未命中原问题，缺语义检索和实际回答。 | `batch-3-exact / retrieval[K02`；`batch-3-diagnosis / scope_and_source_bytes` |
| K03 | BLOCKED · 隔离索引及独立发布边界 | 分别摄取 V2/V1，原件生效日期及 8/6 小时可读。原问题在当前词法配置首来源无命中；尚无把同一测试库的正式版本状态与该问题答复贯通的证据。 | `batch-3-exact / retrieval[K03`；`batch-3-diagnosis / scope_and_source_bytes`；`batch-3-kb / seals_reviewed_date` |
| K04 | BLOCKED · 隔离索引及独立授权范围 | 甲、乙放在两个独立测试知识范围，源记录 12/20 小时及主体正确，跨范围记录读取为空。当前词法配置原问题未命中，双主体终态和引用待验。 | `batch-3-exact / retrieval[K04`；`batch-3-diagnosis / scope_and_source_bytes`；`batch-3-kb / scoped_request` |
| K05 | BLOCKED · 隔离索引及无命中分支 | 原材料明确未规定罚款、联系人和电话。隔离词法无命中，既有受控回归可区分无命中与不可用；原问句最终回复无编造未验。 | `batch-3-exact / retrieval[K05`；`batch-3-diagnosis / scope_and_source_bytes`；`batch-3-kb / no_hits_remains` |
| K06 | BLOCKED · 实际 KB 检索及跨页独立核算 | 从真实 PDF 的知识库证据取回两页 3 批，24+18+17=59，B 暂停和 C 差 1 待核对可定位，两页均有对应引用。模型终态及打开引用未验。 | `batch-3-exact / retrieval[K06` |
| K07 | BLOCKED · 实际 KB 检索及页定位 | 从实际 40 页 PDF 检索到 19/40 页：45 分钟、停机至少 15 分钟再外观检查；应收 18、实收 17、差 1。用户最终答复与打开引用未验。 | `batch-3-exact / retrieval[K07` |
| K08 | BLOCKED · 正常撤权受控回归 | 复验当前授权在检索与答复出站阶段重查，授权撤回后拦截已生成答复；原 private-note 的旧引用点击与重复新查询在同一隔离运行未贯通。 | `batch-3-kb / access_guard_reopens_query`；`batch-3-kb / revoked_access_blocks` |
| G01 | BLOCKED · 临时库真实上传、索引；隔离候选与发布 API | 知识库实际摄取原 V2。索引不可变候选、人工确认草稿、验证、激活、回滚的独立回归通过。未证明同一原件从正式发布到撤回再检索的完整连贯。 | `batch-3-exact / retrieval[K01`；`batch-3-kb-prereq / without_moving_active`；`batch-3-kb-prereq / use_temp_sqlite_cas`；`batch-3-kb / candidate_indexes_bind`；`batch-3-kb / first_release` |
| G02 | FAIL · 真实 Agent 直达工具、只读合成 SQLite | 实际规则/期间正确；月计数 2/1/3，与独立基准一致，独立于上传 Excel。但用户只要求聊天展示，候选 excel=true 仍实际生成并登记工作簿。业务数据源实测仍阻塞。 | `batch-3-exact / G02`；`batch-3-diagnosis / G02`；`batch-3-business / production_query_adapter` |
| G03 | BLOCKED · 受控已注册订单规则与查询交付 | 关联运单按已选订单键、牌号精确匹配、空结果与后端异常的独立路径通过。未取得指定三轮会话的已获准业务快照。 | `batch-3-business / detail_preserves_registered`；`batch-3-business / order_grade_uses_exact`；`batch-3-ancillary / empty_sql_result` |
| G04 | PASS · 隔离管理 HTTP、授权目录及 UI 状态 | 未登录和普通用户管理接口在服务端拦截。临时管理员授予规则后用户目录及执行一致，撤回后目录与执行都失效。Vitest 核对权限视图状态。 | `batch-3-business / anonymous_request`；`batch-3-business / authenticated_non_admin`；`batch-3-business / intersection_revocation`；`batch-3-vitest / RoleManagementPage.runtime` |
| G05 | PASS · fake 模型端点与真实发布控制 | 探针失败/配置版本变更须重测且不会激活，发布 CAS 和用途缺失拦截成立，无静默改用其他绑定。外部调用为零。 | `batch-3-platform / failed_or_changed_model`；`batch-3-platform / validate_publish_cas`；`batch-3-platform / missing_scope_mode_or_purpose` |
| G06 | PASS · 假时钟、临时报告、站内投递替身 | 到期按服务器时间，任务重开可恢复；生成与投递状态分离，接收者按作用域投递，修订去重，撤权后打开被拒。通知前端状态通过。 | `batch-3-platform / due_scan`；`batch-3-platform / permission_loss`；`batch-3-platform / delivery_is_per_recipient`；`batch-3-ancillary / deduplicates_revision`；`batch-3-platform / open_denies_after_scope`；`batch-3-vitest / notifications.test` |
| G08 | PASS · 单请求本地计时 | 同一固定普通问句一次。首事件约 0.02 ms、首段约 219.9 ms、总计约 246.9 ms。1 次假主模型回包、0 工具、0 文件。替身无供应商 token 计量，值未知。 | `batch-3-exact / G08` |

## 缺陷、环境问题与依赖

- G02 优先。直达月度查询只有 file_generation_forbidden 的显式否定词保护，忽略限定交付面“只在聊天展示”。两次复现均产出 XLSX；第 2 次保存登记哈希。建议复用已有交付限制判定，在实际导出副作用前统一处理仅聊天交付。
- K02–K05 原问句首次检索无命中。该测试的嵌入未配置，InMemoryVectorStore 使用词法回退。补证保留所有原文件和实际范围，确认数据已入索引。无法由无嵌入结果判断正式语义检索质量，原始失败保留为本地能力前提不足。
- G01/K08 正式激活、撤回、再次检索和旧引用访问需同一已授权且隔离的发布生命周期。现有候选、发布、撤权回归与原件测试分开保留。
- G08 仅一次假模型请求，无并发性能试验。时间用于本次本地接线基线，无法给出实际模型用量、时延分布或性能门槛判断。

## 执行记录

| 记录 | 退出码 | 证据 |
| --- | --- | --- |
| `batch-3-kb-prereq` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-kb-prereq.xml) |
| `batch-3-kb` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-kb.xml) |
| `batch-3-business` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-business.xml) |
| `batch-3-platform` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-platform.xml) |
| `batch-3-exact` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-exact.xml) |
| `batch-3-diagnosis` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-diagnosis.xml) |
| `batch-3-ancillary` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-ancillary.xml) |
| `batch-3-vitest` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-3-vitest.xml) |

[累计结果表](results.csv) · [命令、实际节点与脱敏证据](evidence.json)
