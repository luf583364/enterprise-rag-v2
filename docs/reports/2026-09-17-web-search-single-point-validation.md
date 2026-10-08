# 免费联网搜索单点验证

日期：2026-09-17

## 当前状态

- 本机模型配置已发布 `glm-5.1` 与 `bing_browser` 搜索连接；Bing 连接不保存 API Key。
- 现有 `admin` 的 `model_access_admin` 角色已增加 `network.web_search.use`，保留原模型管理权限；权限变更已写入既有审计与授权版本。
- `FF_V2_MODEL_ACCESS_V1=true`、`FF_V2_NETWORK_MODES_V1=true`、`FF_V2_WEB_SEARCH_V1=true`；示例环境保持安全默认关闭。
- 联网搜索复用现有五层主链：Query Routing → Execution → Evidence → Analysis → Delivery。
- 对外 SSE 路由仍为 `chat`，`flags.execution_target=web_search` 表示实际执行目标；缺少运行时或执行失败时明确终止，不回退普通模型直答。
- 首版只交付 Bing 搜索摘要和公开 HTTPS 引用，统一标记 `PUBLIC_WEB_SNIPPET_ONLY`；用户点击“打开网页”后才访问原网页。

## 单点结果

- GLM 普通回答、结构化理解和 Bing 公开搜索连接测试均通过，活动模型配置校验为 `ready`。
- 真实 Bing 固定公开问题经五层主链返回 `ready`，生成 5 条 `public_web` 引用。
- 后端搜索主链相关 98 项通过；前端引用与模型配置相关 71 项通过；TypeScript、Ruff 与差异格式检查通过。
- 按用户要求未运行全量测试，也未读取或外发知识库、附件及业务数据。

## 回退

将 `.env` 中 `FF_V2_WEB_SEARCH_V1` 与 `FF_V2_NETWORK_MODES_V1` 设为 `false`，同步本地 YAML 镜像并重启 API。已发布模型配置可以保留，关闭开关后不会执行联网搜索。
