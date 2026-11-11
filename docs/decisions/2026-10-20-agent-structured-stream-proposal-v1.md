# Agent 结构化增量交付合同建议 v1

状态：**负责人已批准，实现与本地技术验证完成；共享开发 API 及真实业务验收待交接**。2026-10-20 负责人通过确认回复
“批准该合同建议，继续实现（推荐）”。批准仅覆盖本文 Delivery 增量传输边界，不扩大分析、权限或外发。
关联执行方案：
[企业 Agent 综合执行方案](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)。

## 已核对的差距

负责人已确认界面资料包，并要求颜色继续沿用系统主题。外观、既有正文 SSE、依据、
停止/失败/阅读暂停/会话切换可以独立实施；下列差距为批准前基线，新增事件按本文批准范围实施。

现有实际路径：`POST /api/chat` → `DeliveryViewCollectorV1.wrap_stream` →
`AnswerViewEvent` → `SseParser` → dialogue store → AnswerViewRenderer。

- `apps/api/app/schemas/events.py` 的 answer_view 只携带完整 AnswerViewModelV1/V2。
- `apps/web/src/utils/sseParser.ts` 明确拒绝同一请求第二个 answer_view。
- table 的 rows 与 report_summary 的 view_model 都是完整对象，不是行/指标/时段增量。
- 完整 ViewModel 受 content_hash、证据/引用闭包、表格 preview_row_count/Artifact 与
  图表 series 长度约束；不能把裁剪对象伪装成已封印的完整 ViewModel。
- 现有 V2 只开放折线图。参考示例的成对柱形可用于 V1 视觉验收，不能据此改变 V2 业务交付白名单。

批准前先去掉 Agent 的前端逐字缓播及定时分行，网络正文立即更新；当时指标、表格、图表仍一次显示完整对象，
不满足资料包 9.4–9.6 的逐项要求。现已新增 typed 草稿传输及消费者，正式合同见
[Delivery Stream v1](../api/delivery_stream_v1.md)，验证范围及未完成项见同一执行方案。

## 最小范围

仅扩展 **Delivery 的已验证结果传输** 和消费端，不改 Query Routing、Execution、
Evidence 或 Analysis 的输入输出，不改变现有分析核验、授权、数据外发、模型用途和引用身份。
沿用同一 POST/fetch SSE、同一请求和取消链路，无第二个流、轮询、模型调用或检索。
兼容实施细节：客户端在同一 ChatRequest 中显式协商 `delivery_stream_version="delivery-stream.v1"`；
只有服务端开关开启且流式请求协商匹配时发送新增事件。未升级/未协商客户端保持原事件集，JSON 请求保持原最终结构。

该建议没有同时改动两个运行层合同；新增事件、草稿 DTO 与最终结果的区分已由负责人明确批准。
实现仅依该底稿补丁，不改变其他层职责。负责人后续要求恢复原智能对话外围字体排版；
AppShell/SessionRail/DialogueComposer/全局 tokens 已恢复，只保留回答内容报告排版和既有主题。

## 拟定一个增量事件

事件名 `delivery_chunk`，版本 `delivery-stream.v1`，每条公共字段：

```ts
type DeliveryChunkIdentity = {
  type: "delivery_chunk";
  schema_version: "delivery-stream.v1";
  request_id: string;
  trace_id: string;
  view_model_id: string;
  sequence: number; // 从 1 严格递增
};
```

载荷采用带 operation 判别字段的严格联合；不使用任意 JSON patch、HTML 或模型执行代码：

| operation | 有界载荷与语义 |
| --- | --- |
| begin | 精确原始 ViewModel/DeliveryPlan 版本引用、最终 hash、locale/timezone、Evidence 原 Citation 目录、块清单。清单只有原始 block_id、kind、order、label、visibility 和合法总项数；无指标最终值/rows/series values |
| block_start | 原块不可变头。正文有标题；指标有稳定 metric_id/列头；表有原始 columns；图有原 categories、series_id/label/unit。尚未接收值为缺失状态，不补 0 |
| text | 一个既有已核验 summary 正文前缀的追加文本；引用标记独立于未完成文本。块结束前只显示已接收内容 |
| metric | 原类型的一个完整 MetricItemV1/V2，值、单位、比较及绑定原样传输，保留 Decimal 字符串 |
| row | 原类型的一个完整 DataTableRowV1/V2，整行列集合必须相等，保留行 ID/引用 |
| chart_period | 一个合法 category index 与该时段所有 series_id/value 的完整集合；禁止只交付一个对比系列、长度错位或把缺失项变 0 |
| block | 其余无需拆项的已验证 Findings/Limitations/Refusal 等原块对象；不在增量流启用 Artifact/导出操作 |
| block_end | 原 block_id、接收数与清单一致；不代表请求完成或已持久化 |

begin 不等于可导出结果，草稿不命名为 AnswerViewModel，不冒用最终 hash 证明部分对象完整。
begin 引用中的最终 hash 仅是之后封印对象的期望身份。最终完整 `answer_view` 仍**恰好一次**，
其后 `done`；前端校验身份、块清单与收到的内容一致后才接受正式结果。
内存草稿继续承担同一内容 DOM 呈现，避免重建图表/详情；持久化仍仅保存正式结果。

服务端仅在原完整 ViewModel 通过既有构造/核验且 collector 无冲突后分项 yield；
不得 sleep 制造过程。浏览器/代理可能合并传输，不承诺每项都占一帧或固定持续时间。
已有正文 answer_delta 兼容路径保留；新增量正文只投影原有已验证块，不重复显示同一段。
无合适图表/指标时沿用原回答，不为了演示强制增加块。

## 身份、失败、历史和可访问性

- start 必须先到。request/trace/ViewModel/块身份、schema_version、类型、引用集合和序号严格校验。
  重复、回退、乱序、未知块、非法 row/metric/period 均按现有 SseContractError 失败关闭，
  不静默重复追加；不引入重连/断点续传承诺。
- 状态标记存在独立的 request-local DeliveryDraft；不写正式历史、不提交为封印 Artifact。
  原服务端完整 AnswerView 持久化路径和权限复核保持不变。刷新仅恢复原正式历史；中断草稿不会复活成运行任务。
- 停止、错误或 EOF 未完成时，保留本页已接收内容并明确标为未完成；停止计时/光标，禁止完整正式导出。
  服务端任务是否已停止沿用现有取消确认，不以客户端关闭连接冒充取消成功。
- 当前会话之外的事件仅写原请求所属会话；重新提问有独立身份。关闭依据面板不自动恢复滚动跟随。
- 渲染复用现有块组件与 ECharts 实例，只更新已接收集合，不重建输入框、已打开详情或图表。
  未收到的指标显示“— / 待接收”；对照表整行提交；图表提供已接收状态与等价表。
- 图轴不从未知值编造范围。优先使用合法原元数据；没有范围时先展示按时段接收表，
  完整后启用图形，并明确说明此降级。不扩大 V2 的图形或对比口径。

## 受影响文件与门禁

1. 同批更新五处合同：`apps/api/app/schemas/events.py`、
   `packages/shared-types/src/events.ts`（及专用 DTO 源）、`apps/web/src/types/events.ts`、
   `apps/web/src/utils/sseParser.ts`、前后端回归。
2. 在现有 `delivery_view_stream_v1.py` collector 后验证边界增加分项投影；只读完整 ViewModel，
   无数据库访问。API 仅传入功能开关，JSON 非流响应仍只认原最终结果。
3. 前端在 dialogue 请求生命周期保存有界草稿；组件读取 typed draft，不能把前缀拼成伪封印 ViewModel。
   若保留 QA 消费者也收到事件，必须实现明确的兼容忽略/消费策略并覆盖测试。
4. 新开关 `FF_V2_DELIVERY_INCREMENTAL_SSE_V1`：typed default false；依赖原
   `FF_V2_DELIVERY_VIEW_SSE_V1`，不允许绕过数据控制。实现时同步 `.env` 中文说明、本地意图，
   `.env.example=false` 与两个 YAML 镜像；关闭后完整恢复原一次 answer_view/answer_delta/table。
   实现已同步上述配置；本机意图 true，默认/example false。当前共享 API 未重载，不能视为运行已启用。
5. 单元/合同：合法 V1/V2、Decimal 原样、引用闭包、默认关闭、开启、关闭回退、非法/重复/乱序、
   错请求/块、未完整结束、错误后新增内容、最终结果不匹配、取消/预算上限、原 JSON 和历史回归。
6. 真实 HTTP 技术验收：服务端由测试闸门分次 write；逐项检查前端在收到前无最终值、整行/成对系列原子更新，
   并复验草稿、IME、焦点、滚动、依据、会话隔离、停止与 EOF。示例只在测试中，不算业务验收。
7. 当前共享 API 的真实业务/模型复验仍等待并行窗口交接；不得因新 UI 工作擅自重载或扩大外发。

## 回退

关闭新开关并按既有方式重载已交接的开发 API；前端可以保留 draft 消费分支但不收到新事件。
撤回本批合同/投影/消费补丁时按文件精确回退，保留另一窗口的解读、权限与模型改动。
无需改表、迁移索引、清理报告或删除已有历史。

## 实施证据与剩余范围

本批前端 149 文件/1173 项通过，类型与构建通过；受影响后端 149 项通过，格式整理后合同专项 21 项复验通过；冻结回归 20 通过/31 原有阶段跳过。
合成真实 HTTP SSE 的浏览器检查覆盖 V1/V2 分项接收、精度、停止/EOF、输入/IME、阅读和会话隔离，
完整视图封印不重建 DOM。四种主题与 1440/1680/1920/390 布局通过；真实当前页面正常登录只读检查通过。
这些不是模型或真实销售业务验收，当前共享 API 新合同未加载，待并行窗口交接。
证据路径、失败定位和局部回退详见同一执行方案本批记录；不扩大云外发、不改冻结评测、不发布上线。

## 2026-10-21：回答呈现修复与桌面端范围收敛

负责人反馈：思考动效缺失、到底后仍显示“回到最新输出”、快速返回的正文整段出现、
回答操作位于右侧，以及月度指标缺少阅读层次。后续明确要求删除所有手机端代码。
本批修改限于现有前端消费者和验收脚本，没有增加后端能力、事件字段或业务指标。

已定位的问题及处理：

- 报告模式使用了没有旋转样式的 spinner；恢复复用 ThinkingOrb 和已有进度状态。
- 阅读暂停状态曾直接决定到底按钮；现在按实际底部距离显示按钮，仅真实向下滚到末尾时
  恢复跟随，保留向上阅读、选中文字和输入焦点的暂停行为。
- 网络分块可能在 Vue 首次挂载前全部到达；当前活动回答复用既有文字渐进器展示已接收正文，
  历史恢复直接展示完整回答。接收、核验、封印和持久化不等待动画，不增加服务端 sleep。
- 月度指标曾被报告模式的四列 dl 规则覆盖，导致标签拥挤、总览留白；改为纵向统计表，
  默认呈现总额、月均、最高月、最低月、末月，变化指标与季度对照分别按需展开。
  草稿和完整回答共用组件；占位不补零，复制仍包含折叠内容和原始完整精度。
- 回答操作统一靠左；摘要复用段落排版与原引用目录，合并重复依据入口。

### 桌面端范围

按负责人最新要求，清理全站对话、BI、登录、知识库和管理台中的手机窄屏与触控专用样式，
删除手机尺寸的自动化验收分支。共处理 56 个样式文件中的 70 处条件分支；
抽屉的混合宽高条件只移除手机宽度条件，保留桌面短窗口高度适配。
桌面窗口缩放、容器自身宽度适配、键盘焦点、减少动效和普通溢出保护继续保留。
CDP 手工脚本的必填设备字段固定为 `mobile: false`，不再推断或模拟手机设备。
历史截图和验收记录保留为当时的事实，不据此承诺当前支持手机。

### 运行证据与边界

- 前端全量：149 文件、1178 测试通过；类型与生产构建通过。
  `logs/agent-output-20261021-desktop-tests.log`、`logs/agent-output-20261021-desktop-build.log`。
- ESLint：0 error，388 warning；未为样式删除批量重排既有文件。
  修改过的 mjs 脚本通过语法检查，6 个受影响的 Playwright 文件成功收集 63 个用例；
  收集成功不等于这 63 项已经执行。
- 合成真实 HTTP SSE 浏览器验收 9 组通过，覆盖进度动画、分项接收、突发完整正文渐进、
  阅读暂停、选中、到底恢复跟随、草稿/IME、停止/EOF、会话隔离及封印后 DOM 保留。
  `logs/agent-output-20261021-desktop-stream.log`。
- 当前 API 在本批前端修复后真实返回 90 个 SSE 事件、11 个网络块，包含 delivery_chunk、
  最终 answer_view 和 done；页面显示结果解读、5 项默认统计、季度折叠及左侧操作。
  手机代码清理后仅正常登录恢复该已有回答，1440、1680、1920、3840 宽度检查通过，
  没有新增业务或模型请求。历史恢复 0 个 SSE 事件是预期行为。
  `logs/agent-output-20261021-runtime-final.log`、`logs/agent-output-20261021-desktop-history.log`。
- 全站主题脚本并未全部通过：35 个桌面尺寸/路由组合通过，但“切主题保留草稿”仍受旧夹具影响。
  原定位使用 textbox；临时修正为真实 combobox 后发现合成环境输入框 disabled，操作超时。
  没有绕过就绪/权限守卫或扩大本批范围修复该夹具；临时定位修改已撤回。
  此结果不能冒充全站主题验收通过；日志为 `logs/agent-output-20261021-desktop-layout.log`。

本批不改开关值、不重启 API。已有 `FF_V2_DELIVERY_INCREMENTAL_SSE_V1` 及
`FF_V2_DELIVERY_VIEW_SSE_V1` 为 true，当前 API 已加载原增量合同；
`FF_V2_ANALYTICS_SUMMARY_EGRESS_V1=false` 保持生效，不将统计摘要改成未获授权的云端分析。
本批回退仅撤回上述前端呈现和手机适配清理的局部 diff，保留同工作区其他合同、权限及后端改动。
未运行后端全量或宣布发布门禁完成，未提交、合并或上线。

负责人已明确指出指标层次和对齐问题，并确认只支持桌面端；能否独立定位样式覆盖与
传输合并的区别尚未确认。仍依赖 AI 的验证点是“网络已完成”和“文字尚在呈现”可以同时成立；
可对照同一回答的实时接收日志、历史恢复、折叠后完整复制结果继续核对。
