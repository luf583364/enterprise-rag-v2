# 合同、状态、配置与版本

[阅读入口](00-reading-guide.md) · [逐链路](03-core-chains.md)

以下表按真实生产者/消费者整理；字段名和边界来自源码，不把“存在Pydantic”当完整验证。未取得同一请求的原始输入输出时，状态为源码确认。

## 1. 关键交接合同

|生产者 → schema → 消费者|实际转换、拒绝与空值含义|版本/证据|
|---|---|---|
|Preview组件 → RetrievalPreviewRequest → run_retrieval_preview|trim query；release必填；可选comparison_ref决定是否向量；query 1–500字符、ref64hex，extra forbid；过时release409|v1词法/v2混合明确区分；F-P2-02/03|
|身份/源registry → QueryEnvelope/AuthorizedScopeGrant → 工具|actor/session来自服务器；资源集合由scope绑定；模型提取的实体不能替换身份；部分/无权限不能被执行扩大|snapshot/source/data-profile/revision需同链保留；F-P2-04/08，F-CA-03|
|planner/store → EvidencePack → preview/正式问答|raw query原样送planner；lexical_query_text只用于评分；query_vector必须匹配query/fingerprint；pack.vector_hits仅计scored条数，不证明实际向量|试检索不调用finalize_multi_kb，正式问答调用；F-P2-06～10、P2b|
|混合召回 → PreviewComparedItem → CitationItem派生DTO|lineage identity合并，保留两路rank/score；rerank_status failed仍可有已验证混合hits；focus与preview来自同一原文|返空hits合法，不等于事实答案；F-P2-14～17|
|agent tool JSON → 注册handler → observation|严格参数验证、单tool call；错误参数回执不执行；语法修复不得改变标量内容；观察可压缩，但原checkpoint保留|工具submitted/delegated不是完成；F-CA-04/05/09/10|
|SQL → BusinessQueryResultDTO → classify_db_result/ToolResult|权限和技术错误可用空rows+warnings表达；分类器区分denied/failed/empty/ok，未知warning拒绝；不能只判rows空|query rule hash、scope、readonly、行列限制；F-RD-15～20|
|附件candidate → AnalysisCandidateSet → verifier/coverage → verified view|每row/source/chunk绑定evidence；事实核验与请求覆盖独立；坐标修订固定draft hash；失败项不能偷偷转事实|部分事实可交付但完整性limited；F-CA-10～15|
|verified view → Delivery/文件注册 → UI下载|由既有事实/行创建确定性展示和文件；路径/hash/owner/session/原来源重新校验；非法files不生成链接|bounded/Office/report三族schema和状态不同；F-CA-16～21|
|后端SSE → SseParser → runChatTurn/dialogue|必须event字段，验证事件结构顺序；done前EOF拒绝；done后不等HTTP EOF；**仅注释心跳当前错误地被拒绝**|events.py/shared-types/frontend types/parser同链；F-FE-10～15，FE-PROBE|
|服务器历史 → MessageDTO structured_result → toChatMessage|primary模式客户端不提交history；旧模式只投影最多20条闭合消息；历史结构按v1/v2解析，不从自由文本猜业务结构|对象/产物ID、revision与当前下载权限另核；F-FE-05～08/20/21|

## 2. 完成不是一个布尔值

|被完成的对象|判定函数/位置|消费者与后续仍需做的事|
|---|---|---|
|检索请求|run_retrieval_preview最终membership/access/audit与响应构造成功|UI得到片段；没有Analysis或“问题已回答”证明|
|单工具调用|handler返回typed result或observation|外层继续汇总/核验；empty/failed/denied分别处理|
|bounded运行|bounded_agent_online.execute消费stream；异常/失败事件决定failed，正常结束可completed|task_progress/view可limited；已注册文件可能在失败run内仍可下载|
|用户要求的内容|请求coverage、核验后的view、独立目标状态|事实正确不等于覆盖所有要求；UI仍应显示部分交付|
|SSE通道|SseParser接受done；客户端停止reader|不代表后台Office任务完成；注释心跳缺陷可在此之前截断|
|Office任务|_execute完成worker、delivery_ready、验证owner/run/input/publication/hash并再次授权后succeeded|SkillRunPanel轮询；成功后才提供受控文件|
|报告导出|artifact ready，report revision/render hash/file hash匹配|download仍需当前授权；历史版本不能套用最新snapshot|
|附件上传/解析|original保存；job ready是不同状态|读取必须核原件hash/session；取消/迟到CAS不得把失败覆盖ready|
|文档ChangeJob|commit_success形成新content version|只是候选内容；索引ready/发布ready/activate CAS另行发生|
|知识库发布|release validator通过，activate_release_cas更新active指针|后续查询捕获新snapshot；历史/已开始请求仍有其版本身份|

详尽转换与读写者：F-RD状态表（12类）、F-CA合同表、F-FE状态表。全仓95个ORM表已登记，不宣称每个表的所有清理分支都已深读。

## 3. 配置来源、覆盖与刷新

|源|实际优先级/读取点|刷新与当前值证据|
|---|---|---|
|AppConfig|example作基底，显式path或V2_CONFIG_FILE/local覆盖；环境替换中进程environment覆盖dotenv|load_app_config/get_app_config有缓存；本轮只做安全磁盘投影，未在生产进程导出配置|
|Settings/FeatureFlags|BaseSettings与root dotenv；get_settings缓存，Settings.flags构造FeatureFlags|flags与Container已构造对象的刷新时点不同；文件值不能证明对象切换|
|Container|持久化/模型/retrieval/工具等由设置+YAML+发布存储选择|lru_cache生命周期；新源码/新.env不自动证明已加载，--no-reload实例尤其需版本绑定|
|model_access发布|workspace active release → model revision/purpose policy/destination → adapter|安全SQL投影记录当前持久化13用途8模型；实际请求snapshot仍需trace，无密钥读取|
|知识库发布|active release指向不可变content/document/table/profile等版本|GET index与POST expected_release对照；索引embedding fingerprint固定，不能只换模型名|
|请求覆盖|query、允许的资源选择、delivery偏好、history revision等只在合同范围生效|不能覆盖授权/版本/只读SQL/模型外发决定；preview参数不自动同步聊天预算|

配置证据：[类型化273项/嵌套152项及读取点](evidence/runtime-data-inventory.json)、[磁盘安全投影](evidence/runtime-data-config-projection.json)、[已发布模型状态](evidence/model-binding-state.json)。未找到消费者的字段保留unknown；本轮未证明全部当前进程有效值，运行确认数不能用磁盘项数充当。

试检索源码固定的行为值：外层12秒、2个请求槽；grant30秒；显示最多8条、每文件2条；摘录窗口240字/120步长、完整preview最多4000字；重排1并发且预留2秒。候选数来自RetrievalProfile/QueryPolicy；本轮回放固定20与历史同条件，**不宣称这是生产当前请求实测值**。见F-P2卡片和[回放脚本](evidence/replay_retrieval.py)。

## 4. 版本与缓存关联

|版本域|已获得的证据|仍未证明|
|---|---|---|
|磁盘源码|HEAD+未提交清单+9560份hash；按扫描scope另有文件清单；结束drift比较|Git HEAD不等于未提交内容，也不等于加载代码|
|前端|Vite端口、当前组件内容hash、244源文件hash检查|用户浏览器已缓存的Pinia实例/页面状态|
|后端|PID/启动时间/entrypoint、公开schema/health|缓存对象及每个已加载模块字节身份；审计期间有其它写入|
|数据库|SQLite只读迁移0061和安全状态投影；MCP发布身份相同|业务库实时连通/每条查询结果及外部数据库schema|
|索引/原文|pdf release、artifact实际校验、2748条；目标两份revision原文hash匹配|其它KB所有chunk/全部原件质量未深检|
|模型/提示/技能|源码/registry/purpose/pin与快照机制已导航|本轮未调用模型；质量、所有动态prompt的实际内容与tokens仍未知|
|产物/历史|run artifact hash、report snapshot revision、Office input/publication绑定机制已追踪|没有新造文件/重开真实聊天的完整同请求证据|

缓存不仅是性能细节：get_container/get_settings/get_app_config、Pinia hydrated集合、run operations/checkpoint、报告产物revision都会改变读取时点。相关调用方与失效规则见函数卡片；本轮没有清缓存、重启或强行选择新版产物。

## 5. 异常、取消、重试和读取副作用

* preview的anyio等待取消、rerank future.cancel不保证正在运行的线程/原生推理立即停止；slots在真实完成后释放。已有2秒交付保留不能保证每种负载都按期结束。
* dialogue取消先请求agent cancel再abort；失败明确“后台取消未确认”。旧chat store仅abort，当前正式页面未发现其非测试消费者；不把它当BusinessView的行为。
* SSE注释心跳是本轮已证实协议不一致；不因它是心跳而弱化其它事件schema验证。
* DbService的错误DTO由正式分类器区分；其它兼容消费者是否同样正确需逐调用核对，不能断言所有错误已吞或全部安全。
* Office聊天done后仍在执行；GET派生预览会触发转换；附件get_job可recover_expired、run list可刷新summary。为了只读审计，没有盲目遍历这些GET。
* 本轮不对真实运行任务发取消，不触发上传/发布/生成，不提高模型预算或工具循环限额；复现计数与受阻原因见scenarios。
