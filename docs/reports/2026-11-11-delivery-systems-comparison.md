# PI、DSH、RAGFlow 内容交付调研

日期：2026-11-11。范围：公开源码、官方文档、本仓库源码及既有验收记录；不修改运行代码，不重启服务。

问题：输出形态在什么时候决定；聊天、表格和文档总结如何约束内容与呈现；Markdown 正文与可下载文件如何区分。

初步证据：本项目已有独立 Delivery、结构化 AnswerView、历史恢复合同和 Office 文件链路，不能归结为没有交付层。既有 DSH 三轮实测有读文档、写工作簿、读回检查的闭环，也记录了来源标签和条件承接错误，不能将文件成功等同内容正确。

来源：docs/reports/agent-comprehensive-20261102/dsh-comparison.md；docs/api/message_structured_result_v2.md。

## 公开源码核对（2026-11-11）

- PI 暂按原 badlogic/pi-mono 项目理解，当前上游 earendil-works/pi，main 树 473515f9c297c75cf2c3ebb3ba027049ed836d27。CLI 在请求前组装项目规则、工具规则与技能，正文由 Markdown 组件渲染；不能由此声称内置企业文档总结质量保证。P2 应用另有 artifact 工具，明确 type、title、content、inline，并保存不可变版本；不可把 P2 能力算作所有 CLI 默认能力。
  - https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/core/system-prompt.ts
  - https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/modes/interactive/components/assistant-message.ts
  - https://github.com/earendil-works/pi/blob/main/apps/p2/plugins/artifacts/tool.ts
- RAGFlow 当前 main 树 b65b7ec3ece1a52ae71f1d967b9142fa90fa8383 已有 Go 实现，不能仅沿用旧 Python 版本印象。DocsGenerator 接收 content/output_format 等，分派 PDF/DOCX/TXT/Markdown/HTML writer，保存附件并返回下载描述。Message 的明确文件格式才触发附件导出，plain 不产生文件；导出与正文可分别失败。structured_output_test 展示 JSON 结构匹配与重试测试；结构通过不证明内容正确。
  - https://github.com/infiniflow/ragflow/blob/main/internal/agent/component/docs_generator.go
  - https://github.com/infiniflow/ragflow/blob/main/internal/agent/component/message_export.go
  - https://github.com/infiniflow/ragflow/blob/main/internal/agent/component/structured_output_test.go

## 本项目源码观察

- MessageBubble 存在 AnswerView、DeliveryDraft、VerifiedSections、SafeMarkdown、结构化 table 与 agentFiles 等呈现分支；是复用能力与兼容路径并存，不足以直接证明实际坏例的根因。
- AnswerViewRenderer 已按 block.kind 渲染，但还包含附件兼容排序、通过文本形状识别 compactTopic 等展示判断。SafeMarkdownContent 按列数选择表格样式，readingLayout 会识别特定列表形状。这些是需要与后端交付意图对齐的具体检查点。
- attachment_document_template 已有结论优先、摘要/对照表/建议区分、不要固定目录填空的规则与结构校验；不应继续把问题简单归因于缺少提示词。
- attachment_full_text_delivery 明确只消费已核验内容，不调用模型。改排版不应在 Delivery 再生成事实。

## DSH：前置指令与显式文件交付

当前 master 官方文档明确：deliverable-file-references 在模型调用前提供共用交付指导，优先正文直接展示主要结果，有独立访问价值时再 present 文件。Office 由模型根据任务选技能并按需加载；不是宿主只按扩展名硬注入完整指令。生成和编辑使用库与操作工具，并检查内容、结构、数据；明确外观修改要渲染检查，不能把所有新建文件都描述为强制截图验收。

present 只声明已存在且可访问的普通文件，记录 Session 事件，由前端显示文件卡片；它不审核内容，也不复制文件字节。打开的是当前源文件，后续修改会改变打开内容，删除或移动会导致不可用。这与 PI P2 的不可变版本不同。

- https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/deliverables/deliverable-file-references/README.zh.md
- https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/deliverables/tool-present/README.md
- https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-office/README.md
- https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-chat/README.md

## 表格的具体限制

RAGFlow Message 的 XLSX writer 会把 Markdown 表转成 sheet，无表时把全文放入 Data sheet。当前解析代码剔除空单元格，因此从源码可推断稀疏表存在列位置改变风险；本轮未运行该例。它是导出路径，不代表全部 ExcelProcessor 能力。不要照搬为企业数据主链；本项目应继续复用已核验的列、行、类型、单位、引用直接生成预览与工作簿。

- https://github.com/infiniflow/ragflow/blob/main/internal/agent/component/io/xlsx_writer.go
- https://github.com/infiniflow/ragflow/blob/main/web/src/components/markdown-content/index.tsx

## 建议（未实施）

1. 复用现有请求/交付合同，在 Query Routing 保留任务目的、来源范围、用户指定格式和详细程度；自动格式可在数据规模已知后由 Delivery 确定，明确要求的格式不可静默替换。
2. 将“回答什么”“如何组织”“交付到哪里”分开。普通聊天轻排版；数据比较用表；文档总结用结论、主题与必要限定；文件请求交付文件并给短说明。不能仅按附件扩展名分流。
3. 复用 Analysis 核验后的同一内容结果，Delivery 决定阅读顺序与呈现，聊天、预览和导出共享事实与引用。不要让导出再调用模型重写全文。
4. 先对原失败场景采集同次请求的最终内容、AnswerView、流式与历史显示、导出文件，再判断是内容生成、交付投影还是组件样式首次偏离。源码存在不足以证明实际启用。
5. 验收分别看内容正确、结构完整、视觉可读、文件可用与恢复一致。建议覆盖普通聊天、稀疏宽表、长文总结、同内容导出和历史恢复；具体用例依原问题取舍。

未运行三个系统的新模型请求、浏览器视觉比较或本项目真实坏例回放；未改代码、开关、服务和 Git 状态。仅新增本调研文件。当前结论为公开实现和本地源码对照，不构成缺陷根因或运行验收结论。上游动态分支可能继续变化；本报告记录查询日期及已取得的树版本，DSH 全树查询失败，采用逐文件官方文档读取。
