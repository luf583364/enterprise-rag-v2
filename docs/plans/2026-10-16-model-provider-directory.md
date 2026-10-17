# PC 模型服务目录

负责人认为上一轮全宽大卡片过于膨胀，明确只考虑 PC，并给出豆包式图标列表作为参考。本批重排模型服务模块，继续保留已确认的 DSH 字体和企业应用配色。

方向：默认模型是紧凑配置行，已配置服务先展示，再展示可搜索的厂商目录。目录使用 2–3 列平铺条目，图标、名称、一句接入说明与配置按钮各司其职；不使用重复大卡片、安装人数或未经证明的可用徽标。准入详情和高级分配折叠，发布区只占一条操作栏。点击厂商打开原连接编辑器并预选该厂商，不创建草稿；原编辑器在只有一个已获准接收方时的预选行为保留，不新建或猜测接收方。

选择这一方向，因为任务是“找到厂商并配置”，不是比较营销特性。相较单列长表，多列目录能在 PC 一屏容纳常见厂商；相较卡片网格，每行保持约 76px 高度，不让留白支配页面。仅调整当前模块，不替换侧栏、主题或全站字体。

现有 ProviderDescriptor、OpenAI-compatible 适配器、获准接收方、凭据存储、连接测试和发布检查均可复用。本批新增的是维护目录中的兼容厂商身份，不是新协议适配器或自动外发权限；不推断型号、容量、工具调用、多模态或可用性。未配置项显示“配置”，已有连接显示实际草稿/发布/停用状态；多个同厂商连接继续可管理。

兼容来源采用官方资料：DeepSeek API、阿里云百炼、火山方舟、Kimi、MiniMax、硅基流动、Gemini OpenAI compatibility、OpenRouter API Reference。只登记通用兼容接口候选，不预填或变更部署接收方；Gemini 等兼容接口的参数限制仍由实际型号和原测试/核验承担。原生 Anthropic 等未实现协议不伪装成已接通。

修改范围：维护的 provider 目录、模型配置页、原连接编辑器的预选参数、共享图标映射与本地图标资产、对应既有测试。REST/SSE 字段、数据库、权限、地址允许列表和五层链路不变；沿用已有模型接入开关，不新增运行能力或依赖。

验收：前后截图对照；PC 1280/1600/1920 与宽屏 2560 的目录密度、搜索、预选、键盘焦点、多个同厂商连接；既有保存/测试/发布/冲突顺序保持，浏览和搜索不产生写入。用户明确不验收手机。本地合成 API 验证不代替真实供应商连通性。代码回退仅使用本批增量，开工快照保存在 `logs/model-provider-directory-20261016/before/`，不重置共享脏工作区。

## 实施与验收

- 目录包含 13 个模型服务入口（含本地 Ollama、自定义兼容服务及 Jina 重排），其中新增 8 个兼容服务商；搜索只过滤服务端返回项，配置按钮仅向原编辑器传入 provider key。已有连接身份优先于新建预选，多个同厂商连接不合并、不删除。未调整原生协议、运行生成器、密钥存储或网络许可。
- 最终默认模型行约 74px，厂商行 72px，目录 1280px 两列、1600/1920/2560px 三列、最大内容宽 1440px。单个已配置项和搜索结果保留列宽。准入与高级设置并排收起，1600px 的服务卡约 705px 高。真实 Vue + 合成 API 四种 PC 截图检查没有溢出、破图、页面异常或配置写入，覆盖搜索、厂商预选、取消焦点恢复和只读禁用；多个连接由组件测试验证。
- 前端全量 136 文件 / 946 项通过；vue-tsc/Vite 构建通过；6 个目标文件 ESLint 0 错误 0 警告。PC Playwright 2 项通过，覆盖保存 → 测试 → 默认模型分配 → 校验 → 发布及冲突保留、凭据清理、焦点恢复。后端合同、API、生成器和探针 4 文件共 148 项通过；新增逐厂商用例证明未知目的地和不匹配协议拒绝、合成允许目的地可继续原探测。Ruff 与目标 diff 空白检查通过。
- `design-taste-frontend` 用于模块密度、构图和真实截图复核，未重新抽取营销视觉方向或添加营销图像/动画。源码检测 0 FAIL，3 个 WARN 是按钮、输入和错误提示边框。整页 inspector 原始结果保留：原有侧栏/背景渐变和分隔线，以及图片、视频、主视觉等营销规则仍会报项，不宣称整页设计检测全绿，也不扩大本批范围。默认选择器继承的小阴影已在本页移除。
- 验证脚本：`scripts/verify_model_provider_directory_20261016.mjs`；截图、运行观测、原始 inspector、ESLint 和构建日志在 `logs/model-provider-directory-20261016/`。图标固定到 LobeHub Icons commit `8a1b2821bb768c484fe8da20c5e1838b6bf551a9`，本地打包并保留 MIT 授权；没有运行时外部图标请求。
- 沿用 `FF_V2_MODEL_ACCESS_V1`、`FF_V2_NETWORK_MODES_V1`、`FF_V2_CONVERSATION_MODEL_SELECTION`，根 `.env` 当前均为 `true`，本批未修改。依赖现有登录权限、获准目的地和发布核验；2026-10-16 16:45 已用仓库启动器重启本地 API，跳过数据库迁移并通过 readyz，原 Web 进程复用。回退只撤销本批 UI/目录/资产增量并重启 API；不重置整个工作区，不通过关闭现有总开关仅回退 UI。
- 未验收手机、真实供应商连通性、客户资料或全量后端；没有提交、推送或对外部署。前端合成验收与本地进程就绪不等于负责人已登录页面的产品签收。

## 官方兼容依据

核实的是 OpenAI 兼容接入，不等于原生 API 全功能支持：

- [DeepSeek API](https://api-docs.deepseek.com/)
- [阿里云百炼](https://www.alibabacloud.com/help/zh/model-studio/what-is-model-studio)
- [火山方舟 SDK](https://docs.volcengine.com/docs/ark/sdk-v1-v2?lang=en)
- [Kimi 迁移说明](https://platform.kimi.ai/docs/guide/migrating-from-openai-to-kimi)
- [MiniMax OpenAI API](https://platform.minimax.io/docs/api-reference/text-openai-api)
- [硅基流动文本生成](https://docs.siliconflow.cn/docs/userguide/capabilities/text-generation)
- [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
- [OpenRouter API](https://openrouter.ai/docs/api_reference/overview)

## 理解交接

解决的问题是模型配置首页膨胀、厂商入口难找，不改用户业务语义。负责人尚未确认能独立判断的内容，不将测试通过视为理解验收。仍依赖 AI 的一个判断是“目录中可选择”与“账号获准调用”的区别：下一步可由负责人解释为何一个显示在列表中的厂商仍会因未配置获准目的地而被拒绝，再用本批目的地拒绝用例核对。
