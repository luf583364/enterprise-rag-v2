# 编辑式首页：三套配色比较

2026-09-11。仅设计预览，未修改任何应用代码、实际配色变量或业务行为。

## 原图

1. [鲸灰＋流光白](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-home-palettes/01-slate-white.png)：#475061 / #F2EFE7。
2. [梅染＋乌蓝](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-home-palettes/02-apricot-slate.png)：#E4A268 / #626A73，添加浅中性色承载正文。
3. [木紫＋米白](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-home-palettes/03-ink-violet-ivory.png)：#4B4E72 / #E9E5D9。

三个版本以同一圆角编辑式首页为基础，仅探索配色角色；保持导航、字体方向、空间布局、输入框圆角及示例内容。生成图可能存在细小渲染差异，不是逐像素受控的CSS比较。

## 审美判断

针对用户希望减少模板感、保留资料工作台气质的目标，主观推荐 C > A > B：木紫与米白形成克制的冷暖层次；鲸灰安静稳重，但辨识度仍主要依赖排版；橙灰更活泼，适合小面积操作强调。该排序是设计取向，不是客观质量定论。

agency-ui-designer 影响了颜色角色分配与可读性检查：深色用于文字与操作，浅色承载阅读，保留原铜色品牌标志。色卡里的“主色”不等于界面上面积最大的颜色。B 用深墨文字搭配橙色按钮，不采用橙底白字。

## 目标色值的纯色对比度

按 sRGB 相对亮度公式计算，非截图像素采样，也不是完整可访问性验收：

- A 鲸灰 / 流光白：7.06:1。
- C 木紫 / 米白：6.34:1。
- B 橙色 / 白色：2.17:1，不用于按钮白字。
- B 橙色 / 深墨 #252C31：6.52:1，用于按钮文字。

若后续实施，需在既有 tokens.css 内按语义逐项映射，并核查 hover/focus/disabled/loading、错误/警告/成功状态、部分数据和无权限状态；不能因换主题混淆状态含义。需真实验收 1440/1680/1920、文字缩放、键盘/读屏及实际颜色对比。原有API、SSE、权限、上传与引用行为不变。

## 图像生成

通过 imagegen 技能的内置工具进行三次配色编辑，未使用 CLI/API 密钥模式。布局基准为前一轮已确认的圆角首页，用户提供的三张色卡只提供颜色参考，不将其视频平台UI或文案搬入项目。

所有数字、文件、问题、时间和状态均为示例；图像不是运行截图。精确HEX需在真实CSS中实现及验收。原生成文件保留在 Codex 默认输出目录；本目录保存副本。

完整提示词见 [PROMPTS.md](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-home-palettes/PROMPTS.md)。
