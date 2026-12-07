# 实际架构：从正在服务的入口到数据与交付

[阅读入口](00-reading-guide.md) · [基线](01-inventory-baseline.md) · [逐链路](03-core-chains.md) · [合同与状态](04-contracts-state-config.md)

本图按当前源码、进程、公开接口和已存运行记录还原。`运行`只用于本轮实际观察；`装配`表示构造代码选择，不证明进程内对象已加载当前字节。五层仍是仓库的治理边界；这里不为满足设计图虚构串行调用，也不因出现管理/诊断入口就判定违背五层。

## 1. 部署与资源

```mermaid
flowchart LR
  U[浏览器 / Electron工作台] -->|HTTP：运行端口已确认| W[Vite 127.0.0.1:5173]
  W -->|代理配置：源码| A[FastAPI 127.0.0.1:5100]
  MCP[现有只读MCP] -->|HTTP：目录查询运行确认| A
  A -->|动态装配：源码| C[缓存的Container]
  C -->|读写：源码；发布身份已交叉核对| DB[(SQLite app.db)]
  C -->|读写：源码；制品读取运行确认| FS[原件 / 固定索引描述 / 产物与run目录]
  C -->|外部HTTP：源码；本轮未调用| M[受管模型与网络策略]
  C -->|受控只读SQL：源码；本轮未执行| SQL[业务数据库 / Oracle执行器]
  C -->|后台调度：源码| JOB[任务 / 定时报告 / 清理与恢复]
```

|节点|实际证据|本轮边界|
|---|---|---|
|Vite|PID 23348，5173监听；首页及试检索组件HTTP200；组件包含focus与重排状态逻辑|只证明当前服务提供的内容；没有读取用户登录cookie，没有验证该用户DOM|
|FastAPI|PID 35368，父PID30120；入口app.main、--no-reload；5100监听；healthz200，公开schema277路径/309操作|health返回version=0.0.0，不能当Git版本；无进程内模块哈希证明|
|Electron|本机相关主进程/子进程路径已记录|桌面壳不是独立业务后端；本轮未操控用户窗口|
|MCP|源码readonly_server→app.mcp_readonly→127.0.0.1配置端口；成功读取11个KB、pdf目录和ChangeJob|该连接能读管理目录，不具有试检索POST或聊天调用工具；不能凭它冒充登录页面复验|
|SQLite|本机data/app.db，mode=ro/query_only事务；迁移20261107_0061；当前pdf release与MCP一致|路径/发布身份吻合不证明每个运行请求使用的所有配置相同；不读凭据表值|
|索引|pdf当前release-17784424f9d447e4b5a584732ce29954；document-index-4ec17929c7c344b2a7a2264e92e1b95f；2748条；实际制品hash重验通过|未重建、未切换；候选索引与active指针分开|
|模型|持久状态有1个workspace、13个purpose binding、8个model entry；安全投影已保存|无本轮外部模型调用；用途绑定/探针状态不能证明任务质量|
|业务DB|构造代码提供Oracle受治理执行；MySQL模块存在但当前资格检查不接受为受治理执行器|未连接业务DB；不能从类存在断言数据库已接通|
|后台|API lifespan清理/恢复、报告schedule worker；agent任务由API创建；另有独立CLI|进程列表发现其它Python诊断/worker，未终止、不推定属于本任务|
|Docker|工具可执行，当前调用未连到Docker Desktop Linux engine|只记这次探测失败；不推定系统完全没用容器或不存在其它daemon|

运行证据：[processes](evidence/processes.json)、[listeners](evidence/listeners.json)、[HTTP](evidence/http-readonly-probes.json)、[MCP目录](evidence/mcp-pdf-catalog.json)、[只读DB](evidence/database-readonly-state.json)、[模型绑定](evidence/model-binding-state.json)。图上只有端口/HTTP/读DB和制品校验是本轮运行观察，其余为源码关系。

## 2. 模块与装配

```mermaid
flowchart TD
  MAIN[main.create_app / lifespan] -->|include_router：静态注册| API[HTTP handlers]
  API -->|Depends：动态装配| GET[get_container / lru_cache]
  GET -->|构造：动态装配| C[Container]
  C -->|工厂/flags/registry：动态装配| R[路由及scope provider]
  C -->|工厂/协议：动态装配| E[查询 / 检索 / 附件 / Office工具]
  C -->|装配：源码| V[Evidence / Analysis / Delivery]
  C -->|构造或共享：源码| S[SQLite stores / raw文件 / run journal]
  API -->|符号调用| B[bounded_agent_online.submit]
  B -->|事件写入 / 后台执行| BA[BoundedChatAgent]
  BA -->|注册工具调用| E
  BA -->|委派已批准主运行| OLD[run_chat_stream]
  OLD -->|依据route/goal派发| V
```

|装配点|真实责任与消费者|定位|
|---|---|---|
|create_app/lifespan|注册HTTP/CORS；恢复Office任务、清理派生物、预热reranker、启动schedule和保留期清理。导入与lifespan不是同一副作用阶段|[main.py](../../../apps/api/app/main.py#L72)、F-RD-01|
|get_container|缓存单例；Container构造可初始化DB并drain outbox，因此未为导出路由表导入/构造它|[container.py](../../../apps/api/app/application/bootstrap/container.py#L3270)、F-RD-02|
|retrieval装配|SqliteVectorStore/内存分支；固定发布artifact resolver；planner；live reranker与仅本地preview reranker；共享RetrievalService|F-P2-18、F-RD-02|
|注册表|agent_run_registry/goal_registry、受管技能pin、数据规则和模型purpose属于不同身份与版本域|[runtime-data清单](evidence/runtime-data-inventory.json)、[工具声明](evidence/chat-artifact-tools.json)|
|model runtime|从已发布model_access状态产生用途、destination、policy版本绑定，经受管HTTP调用；不是读一个.env模型名称即可决定|F-CA-05、F-RD配置表、[模型安全投影](evidence/model-binding-state.json)|
|bounded outer run|持久run、journal/checkpoint、工具循环、修订；委派原runtime获取核验及交付结果；自由文本并非直接全部交付|F-CA-02～06|
|数据控制|身份/session、scope与资源授权、KB发布固定、规则hash/权限复查、网络外发审计贯穿入口和工具/交付|F-P2-04/08/13/17、F-RD-14～20|

导入边有 [relations.csv](relations.csv)，函数引用有 [python-symbols](evidence/python-symbols.json)。它们是导航索引，不是函数执行轨迹；动态注册、条件工厂由卡片补足。当前运行对象的具体类选择仍有未确认项，尤其缓存Container与新磁盘配置之间。

## 3. 业务运行：三种结束方式

```mermaid
flowchart LR
  K[知识库试检索] -->|普通HTTP| PR[固定发布召回 / 展示排序 / 权限复查]
  PR -->|JSON候选片段| KU[最多8条来源片段]
  Q[对话发送] -->|POST /api/chat| RUN[持久run + bounded执行]
  RUN -->|工具结果与委派| VERIFY[证据 / 分析核验 / 交付]
  VERIFY -->|SSE与journal| UI[前端消息和进度]
  UI -->|GET恢复| HIST[服务端历史 / run事件]
  O[显式Office技能] -->|创建后台任务| OFFICE[Office执行与产物核验]
  O -->|office_skill_run + done| UI
  OFFICE -->|轮询状态 / 受控下载| FILE[版本化产物]
```

试检索无最终答案判定；聊天done结束一次事件交付；Office聊天done可能仅表示任务已创建。文件存在、工具返回、run completed、task progress completed、view ready/partial与下载可用分别由不同函数决定。混同这些状态会制造“成功了却没文件/部分完成”的误判；本轮未把不同语义直接当缺陷。

## 4. 设计与实现在何处一致、不同或待证

|分类|事实|判断边界|
|---|---|---|
|实际一致|正式知识/业务/附件链仍存在授权执行、证据lineage、候选核验和受控delivery；前端不执行SQL|见P2b/P4/P5卡片；不证明所有请求都走到终点|
|合理差异|管理上传、试检索、目录API不用生成最终Analysis；只返回候选或管理状态|与其接口目标一致，不强塞入聊天五层|
|待解释差异|外层BoundedChatAgent包原runtime，存在独立图循环、delegate与重新核验；memory/报告/Office各有生命周期|需要按已批准合同判断，不能仅看目录或“双调度”名称称架构错误|
|条件差异|旧/business JSON入口在企业授权分支明确拒绝compatibility source；sales/logistics BI和聊天工具走其它受治理入口|目前是源码事实；具体用户是否遇到拒绝、预期是什么仍待同请求证据|
|已证实合同缺陷|后端注释心跳与前端解析器不兼容|[隔离结果](evidence/frontend-parser-probe.json)；影响正式SSE，**不影响普通HTTP的试检索**|
|环境/版本待证|历史试检索通过报告的5项关键hash仅1项仍与当前字节一致；结束快照发现15个既有文件内容变化，相关核心卡片另做补核|[历史交叉核对](evidence/historical-provider-crosscheck.json)、最终drift清单；不能据此前评分声称当前全部验证|

本轮没有引入新的架构、替换框架或调整运行开关。第三方依赖内部、每种Office转换器、所有解析格式、全部管理CRUD、各物理业务库的实时连通性列在未知清单，不据其未深读而删除代码。
