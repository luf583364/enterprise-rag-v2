# 模型服务地址检查（2026-11-02）

用户要求：检查模型配置供应商接入，选供应商并粘贴对应 API Key 后自动填写地址。

根因：本地 MODEL_ACCESS_DESTINATIONS 原仅含智谱、DeepSeek、Kimi 和两个搜索目的地；供应商目录不等于目的地授权。前端官方 origin 提示表缺少其余七家映射，因此即使登记地址也不会自动选中。新增回归修前 7 失败、42 通过；修后 49 通过，vue-tsc -b 通过。

本次沿用现有目的地清单和版本检查，补齐 OpenAI、百炼北京、火山方舟北京、MiniMax 中国站、硅基流动中国站、Gemini、OpenRouter、Jina 的地址。未添加新功能开关、协议、账号权限、发布、用途分配或业务外发授权。自定义服务、Ollama 没有可安全猜测的部署地址，仍需登记实际地址。API Key 不用于猜测接收方；切换供应商清空旧密钥。

## 本机直连结果

无 API Key、无业务数据、无代理；curl 整体超时 12 秒。HTTP 可达不等于账号鉴权或模型调用通过。

| 供应商 | 基础地址 | 检查结果 |
| --- | --- | --- |
| 智谱 | https://open.bigmodel.cn/api/paas/v4 | HTTP 401 |
| DeepSeek | https://api.deepseek.com | HTTP 401 |
| Kimi | https://api.moonshot.cn/v1 | HTTP 401 |
| OpenAI | https://api.openai.com/v1 | 超时 |
| 百炼 | https://dashscope.aliyuncs.com/compatible-mode/v1 | HTTP 401 |
| 豆包 | https://ark.cn-beijing.volces.com/api/v3 | HTTP 401 |
| MiniMax | https://api.minimax.cn/v1 | GET 404；正确 POST 空对象请求返回 401 |
| 硅基流动 | https://api.siliconflow.cn/v1 | HTTP 401 |
| Gemini | https://generativelanguage.googleapis.com/v1beta/openai | 超时 |
| OpenRouter | https://openrouter.ai/api/v1 | GET models 返回 200 |
| Jina | https://api.jina.ai/v1 | 超时 |

原始无凭据网络检查：[curl](model-endpoints-curl-20261102.json)、[urllib](model-endpoints-20261102.json)。MiniMax 后续 POST 为方法纠正，不据 GET 404 判定地址错误。

真实 Vue 浏览器独立验收：`node scripts/verify_model_addresses_20261102.mjs`，11 家供应商均自动填写部署清单中的地址，切换清空旧 Key，零保存请求、零页面异常。记录位于 `logs/model-addresses-20261102/browser/observations.json`，截图同目录 `addresses.png`。初次脚本因自动填写后输入框折叠而超时；改为展开现有“修改连接名称与地址”后通过。使用合成账号与密钥，此结果不冒充共享后台加载或真实账号调用验收。

## 官方依据

- [OpenAI models](https://developers.openai.com/api/reference/resources/models/methods/list)
- [百炼兼容接口](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)：旧公共域名仍有效；不同地域密钥不能混用。
- [方舟快速开始](https://docs.volcengine.com/docs/ark/quick-start?lang=zh&redirect=1)
- [MiniMax OpenAI SDK](https://platform.minimax.cn/docs/api-reference/text-openai-api)
- [硅基流动快速开始](https://docs.siliconflow.cn/docs/userguide/quickstart)
- [Gemini 兼容接口](https://ai.google.dev/gemini-api/docs/openai/)
- [OpenRouter 接入](https://openrouter.ai/blog/tutorials/any-coding-agent/)
- [Jina reranker](https://jina.ai/reranker/)

## 加载与回退

本地 .env 共 13 个目的地，DestinationPolicy 校验通过；示例配置继续保持空清单，不给其他部署自动授权。现有 5100 API 进程以 `-m app.main --no-reload` 运行，healthz 200，但未重启，不能宣称新地址已在共享服务生效。前端补丁可经 Vite 加载；后端清单需受控重启。仅撤销本次新增八个目的地及 origin 提示即可回退，保留原配置与工作区并发修改。

未执行真实 API Key 鉴权、计费生成、模型发布或业务验收。OpenAI/Gemini/Jina 需要本机网络路径恢复，不能靠更改官方地址或把密钥试发给其他主机解决。
