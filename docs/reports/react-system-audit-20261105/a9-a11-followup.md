# A9 / A11 修复交接

2026-11-05。本轮修改源码与本地验证，不重启共享服务、修改授权、调用真实模型、读取企业正文或激活知识库。

## A9：报表版本与支持声明

- 历史报表的非精确 QueryEnvelope V2 请求现在由同一 `report_request_version_error` 在 resolver 和真实 GoalRouting 入口拒绝，返回 `AD_HOC_REPORT_VERSION_UNSUPPORTED`；不先解析成功再到 sidecar 报通用异常。
- 标准报表的网络 V3 支持保留；V2 历史报表仍须原有精确授权。没有降版本、删除网络上下文或打开物流/动态分析开关。
- 自然对话对历史报表版本、未支持/未启用的类别和周期显示具体边界，保留原 reason code。
- 支持矩阵更新于 `docs/api/report_request_plan_v1.md`，运行开关是否已由共享进程加载仍需独立核实。

## A11：发布状态与历史重复内容

- 管理总览原先先看候选 ready 状态，导致已有活动版本的库也显示成纯“待发布”；现在区分“已发布”“已发布 · 待更新”“待发布”“未发布”和状态未知。
- 两个管理 API 的 active/candidate 身份或 KB 不一致时显示未知，避免并发读取的旧/新快照混合。
- 文件行明确区分候选启用/停用与已发布状态；发布状态不代表当前账号已获查询权限或索引健康。
- 现有同库新上传重复 hash 拒绝机制保留。目录增补 `duplicate_content_groups`，对同库已有相同内容提示核对；不跨 KB 合并，不自动删除、停用或激活。旧目录缺少该字段时仍可读取。
- 合同说明更新于 `docs/api/knowledge_base_release_snapshot_v1.md`。

## 受控验证

- 后端七个文件全部通过（216 项）：新报表版本准入、新目录重复检测、原 ReportRequestPlan、GoalRouting、报表开关、KB 发布工作流和 KB 变更服务。
- 前端知识状态纯函数及现有管理页检查 44 项通过；Vue/TypeScript 检查通过。
- 上述成功结果来自当轮工具输出，未另外保存原始 XML 或日志；本记录不是原始日志归档，也不为补文件重复运行未变检查。
- 首次前端检查有一项旧文案预期仍要求“已生效”，依据“发布不等于可检索”的修复目标更新为明确的发布状态后复验通过。未修改冻结业务评测。
- API/页面关键边界使用合成对象和临时存储，不是共享页面或真实知识库发布验收。

## 两个待发布库的证据边界

本轮分别读取三个 KB 目录和两个 KB 的 ChangeJob 清单，五个独立只读请求均返回 `MCP_API_UNAVAILABLE: check the local API service`。没有重复轮询或擅自启动服务；该错误不能单独证明服务停机原因。

能取得的待发布候选信息仅来自旧的 `knowledge-inventory.json`，观察时间为 **2026-11-05 16:31:51 北京时间**：

| KB | 文档 ID | 当时状态 | 当时活动版本 |
| --- | --- | --- | --- |
| xls和xlsx | 8d9437e568ae4854ae0862309a435025 | enabled=true、pending_activation | 空 |
| procurement-v2 | cac47018f91941b6b076d46012cb826d | enabled=true、pending_activation | 空 |

旧快照未包含当前 candidate content version/manifest hash、画像审批、expected row version、索引与发布校验结果。上述 MCP 路径没有取得新的 ChangeJob 或首次发布阻塞原因。旧 ID 不能用于授权激活或声称已恢复检索。

### 后续获准的本机只读控制面诊断

2026-11-05 **19:39:46 北京时间**，按本轮后续明确授权，只读项目配置指向的本机 SQLite 管理元数据，连接为 `mode=ro`，仅执行限定两个 KB 的 SELECT；不实例化共享 store、不执行迁移或写入，不读取企业业务行、文档正文或凭据表，路径与连接值均未输出。此证据不替代运行 API 在发布瞬间的授权和版本重验。

| 项目 | xls和xlsx | procurement-v2 |
| --- | --- | --- |
| 当前活动版本 / row_version | 空 / 0 | 空 / 0 |
| 候选状态 | v1 ready、failure_code 为空 | v1 ready、failure_code 为空 |
| candidate_content_version_id | baseline-content-0bb99b28f718fd0404518c19e36f56900cda9e56ba957fa2 | 346527da77f343bb9a50e453469b0d96 |
| candidate manifest hash | a94b5203c7dd48e8eeccabb5a1690c55c5433274f68ef687c29c4d01b7c2a1d6 | 355d8fe83d2543de9ecd0b3b4beb0298cfc2c5c2468d4daef994e5cdfee8d5b7 |
| 文档数 / 候选 enabled | 1 / true | 1 / true |
| 画像草稿 / 画像版本 | 均无 | 均无 |
| 文档/表事实索引 / Release | 均无 | 均无 |
| ChangeJob | 无记录；候选带 baseline 标识 | 唯一任务 succeeded，产出上述候选 |

依据现有 `get_publish_readiness`：两库有 ready 候选而无 active Release，首个阻塞是 `profile_required`。需要确认首次发布画像，之后才进入索引构建、Release 校验和激活；没有证据表明此处是 ChangeJob 失败或 enabled 开关失效。两个 KB 还记录 classification=PENDING，但本诊断不把该字段自行提升为本轮已证实的发布拒绝原因。

完整安全元数据见 [本机只读控制面取证](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/a11-control-metadata.json)。可审候选身份已取得；画像文本/确认、模型及网络准入、索引与 Release 校验均未完成，本轮没有激活。

下一次可审发布候选至少需要通过原管理授权读取当前 readiness、候选身份与 manifest hash、已确认画像、模型/网络准入、索引构建及校验状态和 expected pointer/row version，再按原流程确认。这里不创建发布候选，不扩大本轮权限。

回退只撤销本批局部差异，保留其他会话成果；目录新字段可由旧客户端忽略，停止显示提示不会自动改历史或发布指针。
