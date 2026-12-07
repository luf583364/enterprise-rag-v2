# WEB-01/02/03 / B11：子任务交接

日期：2026-10-27。状态：源码修复与局部替身回归完成；真实员工、已发布模型、独立实例及页面验收由主执行者继续，尚不记真实通过。

## 原失败与首次偏离

旧证据保持不变：`../agent-full-acceptance-20261026-run02/evidence/WEB-01.json`、`WEB-02.json`、`WEB-03.json`。原题要求 Anthropic 官方文章标题/发布日期/链接、LangSmith 官方轨迹评估两点、OWASP 虚构认证不存在可靠官方证据时明确无法确认；实际分别交付第三方片段。旧 trace 的 evidence 查询为 404，不能声称取到了当时全部候选内容。

当前 `web_search_primary.py`、`web_search_tool.py`、`structural_analysis_strategy.py`、`so_browser.py` 与旧 frozen-source-manifest 中哈希一致。实际启用 factory 建立 WebSearchPrimary；首次明确偏离在其 Analysis 直接调用 StructuralAnalysisStrategy：固定最高排名的可用片段截前 180 字，完全不消费问题要求。Execution 只抓搜索页，全部结果标记 snippet_only；不存在读取公开原文正文的已接线实现。仅修改提示词或把 snippet 限制去掉不能修复。

## 修改范围与责任边界

- `apps/api/app/application/web_search_answer_analysis.py`：Web 专属 `AnalysisStrategyPort` 实现；一次有界模型调用，从全部当前证据中选择相关、连续原文要点。结果没有自由改写字段。程序验证 ID、原文、预算、官方候选域名与 URL 主机边界；显式“官方/official”要求不能被模型取消。
- `apps/api/app/infrastructure/web_search/answer_completion.py`：复用当前已发布 `answer` 模型与目的地。仅允许 public-web AnalysisInput；请求/actor/profile/release/授权版本闭合校验，完整 bundle+question 哈希绑定。模型取密钥前及实际 HTTP 边界均调用现有网络策略；撤权不退回普通模型。
- `web_search_primary.py`：在既有 Evidence→Analysis 交接后注入策略，复用 ClaimVerifier exact_excerpt、VerifiedSnapshot、唯一 Evidence 引用与 Delivery。未配置模型、无选择、无支持证据都明确终止，不退回第一条。选取在线程中运行，避免阻塞请求事件循环。
- `container.py`：仅约 2080 行 web_search_primary 构造区域；注入专用 completion/strategy，并使用当前已发布 answer 的单次超时和输出上限。没有编辑其它 factory。
- 文档：`docs/api/network_policy_v1.md`、`answer_view_model_v1.md`、`docs/architecture/system_operating_guide.md`；DTO/SSE/前端解析未改。

调用数：历史 Web Analysis 0 次（所以没有真正理解题意）；现在最多 1 次 answer 选取，程序原文核验 0 次模型；无第二次语义核验、修复重试或隐藏检索。未增加独立能力，复用 `FF_V2_WEB_SEARCH_V1`、`FF_V2_MODEL_ACCESS_V1`、`FF_V2_NETWORK_MODES_V1`；当前根 .env 三项均 true，本子任务未改变配置。需 API 重启加载；由根代理独立实例完成。回退本次 Web 专属代码与 factory 接线即可恢复历史路径；关闭 WEB_SEARCH_V1 停止联网入口。

## 验证与证据

2026-10-27，本地 13 文件 **82 项通过**：

`test_web_search_answer_analysis.py`、`test_web_search_answer_completion.py`、`test_web_search_primary_runtime.py`、`test_public_web_analysis_delivery.py`、`test_web_search_execution_tool.py`、`test_bing_web_search_primary.py`、`test_so_web_search_primary.py`、`test_web_search_tool.py`、`test_web_search_primary.py`、`test_web_search_goal_routing.py`、`test_web_search_execution_plan_compiler.py`、`test_public_web_execution_evidence_contract_v1.py`、`test_public_web_citation_sse_contract.py`。

使用 `apps/api/.venv/Scripts/python.exe -m pytest <以上 app/tests 路径> -q`，运行退出码 0；输出 `72 + 10` 个通过点。单测覆盖非首条相关选择、两个支持要点、拒绝模型编造/改写、官方域不匹配、显式官方要求不可降级、无证据拒绝、错误 JSON、撤权、跨请求隔离、搜索/引用/SSE 兼容。每个测试用合成数据或替身，不能冒充真实模型验收。

前后证据：旧真实 WEB-01/02/03 是失败基线；新测试初次因实现模块尚不存在而收集失败，不能把该收集错误称作“旧产品真实运行复现”。补充网络适配测试曾因测试夹具未提供 model revision 失败，补齐正确合同后通过。普通受限环境 asyncio 初始化卡于 Windows socket._fallback_socketpair accept，faulthandler 确认尚未进入产品逻辑；停止该进程后，以获准本机运行模式、工作区 TEMP/TMP 执行最终回归，没有改测试逻辑绕过产品守卫。

## 真实复测预期与未完成边界

1. WEB-03：应命中 `WEB_SEARCH_ANSWER_UNCONFIRMED`，用户收到“当前检索结果不足以确认，未找到可核对的可靠官方证据”，不能断言不存在。根代理负责安全终止文案映射。
2. WEB-01：只有相关官方证据明确给出发布日期才可交付；搜索摘要的时间前缀不能装作发布日期。无足够资料必须明确无法确认，仍记该任务未完成。
3. WEB-02：需选择两个不同且相关的支持段落；若只有片段不足两点，不得记完整通过。当前是原文要点，不会冒充已完成中文意译/阅读全文。
4. 官方域名归属和相关性仍由这一次模型判断，程序能确认的是其候选域名与真实结果 URL 的边界以及原文支持；没有独立官方归属目录或原文读取验证。因此真实模型是否正确识别官方来源须单独核对，不能用局部测试替代。
5. 没有改变搜索关键词生成、搜索引擎或搜索结果范围。完整自然语言原题若检索不到官方候选，这个修复会诚实拒绝而非补齐缺失内容；主执行者据原题结果决定下一步。

最小公开原文读取方案（未实施）：`network_policy_v1.md §6` 和既有 ADR 将有界公开页面读取归在 web.search 内部，当前适配器未实现。现行 DestinationPolicy 严格绑定搜索引擎 origin，不能把搜索服务授权复用成任意官网 GET。若真实原题证据仍不足，需要在现有 Execution 工具内部增加明确公开页面 GET 目的地政策，限制到本次结果 HTTPS URL，DNS/实际 IP/重定向逐跳检查、禁止内网和凭据/cookie/脚本/登录、单页与总字节/时间预算、保留 fetch_status/hash/失败语义；Evidence/Analysis 合同已能表达正文。该源访问适配应由主执行者统一决定实施与验证，不能靠取消 snippet_only 实现。
