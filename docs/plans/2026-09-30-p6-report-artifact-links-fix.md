# P6 HTML 报告链接渲染补齐

2026-09-30，本批属于已批准的 HTML 制品交付能力，不新增公共 DTO 或 SSE。

## 已完成

- 核对真实链：`MessageBubble -> SafeMarkdownContent -> SafeInlineText -> parseInlineMarkdown`。原仅有 text/strong/code，报告正文中的 Markdown 预览/下载地址无法生成链接。
- `safeMarkdown.ts` 增加内部 link token，单一严格路径白名单仅接受 `/api/reports/goal-artifacts/goal-report-<32位小写hex>/preview` 和同 ID 的 `/export?format=html`。
- `SafeInlineText.vue` 用 Vue 转义插值和原生 `<a href>` 渲染批准链接。没有 `v-html`，不增加外部链接、脚本/data URL、任意查询参数、fragment 或替代格式支持；不改客户端鉴权、Citation 映射或 SSE。
- 保留原 text/strong/code、普通引用文本及图片语法的安全渲染。

## 定向验证

- utility、SafeInlineText 和完整 SafeMarkdownContent 链 **3 文件 7 项通过**。
- 覆盖原报告两条实际格式地址变为原生链接、scheme/路径/格式/额外参数/编码/ID 拒绝、恶意标签转义和强调/code/引用保留。
- `npx --no-install vue-tsc --noEmit` 通过；范围 diff 检查通过。

没有运行全量回归或真实浏览器/API 验收；只是渲染合同与类型验证。P6 仍未完成，运行时制品及多目的开关仍为 false；没有提交、推送、打 tag、启用或切流。
