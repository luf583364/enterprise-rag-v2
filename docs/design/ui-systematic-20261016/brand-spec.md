# DHE 原型品牌资产与既有设计约束

- 来源：当前 AppShell、tokens.css、themes.css 以及负责人多轮提供并确认的截图。
- 主标志：`E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/assets/dhe-brand-seal-transparent.png`，实际文件由原型制作者读取并内嵌。备用：dhe-brand-seal-sidebar.png。不得自行设计新的 DHE 标志。
- 产品名称：DHE 企业智能助手。当前代码可验证的是内部系统，不增加外部产品宣传事实。
- 主色：#2f6d55；品牌浅色：#e8f2ee；暖白：#f7f5ef；正文：#242621；辅助正文：#6f6f66；边界：#e8e3d8。
- 当前渐变：radial-gradient(circle at 8% 18%, rgba(164,203,183,.3), transparent 30%), radial-gradient(circle at 91% 12%, rgba(220,197,155,.22), transparent 31%), linear-gradient(116deg,#e5f0e9 0%,#f7f4eb 48%,#eee5d8 100%)。
- 字体：遵循已有中文系统字体栈，品牌规范优先于通用的“拒绝系统字体”偏好。大标题可使用现有 display 字体，但不影响表格与中文正文可读性。原型不得依赖网络字体。
- 图像需求：此任务为文档/工具/管理工作区，Logo 是内容资产；不需要摄影、人物或装饰插画。
- 图标：控制类少量线性图标，描边、尺寸、基线一致，不给每个标题添加装饰图标。
- 禁区：营销式 Hero、替换产品导航、强制暗色、全页卡片化、伪造指标、缩小到看不清、用颜色单独表达状态、原型假装已连接后端。
- 主工作台与知识库：保留已有布局。共享组件后续修改时需要专门检查它们未受影响。
- 界面截图：真实 Vue＋合成接口的审查证据写入 `logs/ui-systematic-20261016/baseline/`；不是线上业务截图。用户历史截图为偏好与问题线索，不能宣称其中旧缺陷仍未修复。
- 现状限制：仓库没有 `docs/design/enterprise-ui-final-reference.png`，不假装已加载该基准图。以当前代码、已确认截图和布局治理文档共同约束，后续可固化经用户选定的基准。
