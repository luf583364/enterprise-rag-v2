# 验收架构取证包 v1

编制日期：2026-11-13。对象：enterprise-rag-v2 当前工作区及 2026-11-12 已保存的运行证据。用途：支持另一名评审者判断架构验收条件，不授权发布、切流或业务修复。

[交互关系页面](2026-11-13-architecture-explorer.html) · [原始审计入口](00-reading-guide.md) · [证据目录](evidence/index.json) · [覆盖清单](coverage.json)

## 0. 口径与结论摘要

[本轮验收口径一页版](2026-11-13-acceptance-scope.md)按已实测的单机 Electron 场景起草。并发、规模、数据敏感级别、性能和恢复阈值待负责人确认。本次新增两条已登录桌面样例及一条匿名拒绝记录，详见 §6.0 和 §6.4。

**验收判断：当前材料足以验收“核心架构和调用关系已完成取证”，不足以签署“当前运行实例的业务功能、权限隔离和可靠性全部通过”。** 已发现一个有源码和隔离运行支持的 SSE 合同缺陷；其它高风险项多数是验收证据缺口，不能全部称为系统缺陷。没有以三张截图代替源码、日志和测试。本包使用前轮已经产出的审计材料，并补读当前契约、权限和持久化代码。

### 0.1 证据分级与版本边界

|标记|含义|不能据此推导的结论|
|---|---|---|
|S：源码|已定位生产者、消费者或校验点|不证明正在服务的进程加载这些字节，也不证明分支已运行|
|R：运行记录|已保存的进程、HTTP、只读数据库、日志或隔离运行结果|不跨请求、账号、版本拼接成功；隔离测试不等于端到端|
|U：待确认|当前材料没有足够证据|不写成“没有实现”，也不算验收通过|
|H：假设|解释现象的候选原因|不是已定位根因|

基线 `audit-20261112-b01`：分支 `codex/enterprise-rag-v2-snapshot-20261026`，HEAD `266cb23bdbdde639aa4ca3643e7a3854909d46f2`；工作区有大量既有未提交修改，HEAD 不代表受审字节。[基线](baseline.json)、[源码漂移](evidence/source-drift.json)、[后续保存快照](evidence/source-checkpoint.json)分别记录不同时间点，不能互换。前轮结束发现 15 个既有文件内容变化；本包补读的源码另登记 hash。未重置、覆盖业务工作区，未重启服务或改运行开关。

### 0.2 运行形态

|口径|结论及证据|
|---|---|
|当前可观测形态|本机 Vite `127.0.0.1:5173` + FastAPI `127.0.0.1:5100`；发现 Electron 相关进程。R：[进程](evidence/processes.json)、[监听](evidence/listeners.json)、[HTTP](evidence/http-readonly-probes.json)|
|Electron 与网页是否共用后端|源码中 Electron 加载同一个 `http://127.0.0.1:5173/login`，Vite `/api` 代理默认到 5100。因此是共用 Web/API 的桌面入口，不是另一个业务引擎。S：[navigation.mjs:1](../../../apps/desktop/src/desktop/navigation.mjs#L1)、[main.mjs:283](../../../apps/desktop/src/main.mjs#L283)、[vite.config.ts:5](../../../apps/web/vite.config.ts#L5)|
|假设 H1：单机桌面 / 本机浏览器|符合当前回环端口和桌面加载源码；用户的实际启动入口、同时在线会话数待确认|
|假设 H2：多用户 Web / 混合部署|有身份、会话、角色、资源授权代码；但没有远程入口、反向代理、TLS、跨机器并发或生产部署证据。不能据代码存在确认已部署多用户服务|
|SQLite 在哪里|审计读取的是 API 所在机器的 `data/app.db`，不是浏览器 SQLite。若未来/另处部署远程 Web，则该路径属于服务端；本包不认定该远程部署已存在|

### 0.3 已实现 / 规划中 / 未验证

|分类|范围|依据|
|---|---|---|
|已实现（源码）|Vue 页面与 API；缓存 Container；正式主链及兼容分支；试检索 JSON；ChangeJob、候选索引与发布 CAS；Office 后台任务；SSE 与历史恢复；资源/版本/下载复查|[实际架构](02-actual-architecture.md)、[核心链路](03-core-chains.md)、四份 functions 附录|
|已实现且部分运行确认|本机端口、公开接口、MCP 目录查询、应用 SQLite 表/迁移、指定 PDF 发布制品读取、三问本地词法回放|HTTP/MCP/数据库证据及 [回放](evidence/retrieval-readonly-replay.json)|
|规划中 / 预留未接线|outbox的trace_export分支明确抛出“adapter is not wired until P11”；这是代码声明的预留，不证明该阶段已获上线批准。本包未确认新增部署设施的批准计划。五层ADR是责任边界，不整体归为未来方案|[outbox_worker.py:58](../../../apps/api/app/application/observability/outbox_worker.py#L58)、[五层 ADR](../../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)|
|未验证|当前进程完整加载身份；当前账号四条链路端到端；远程多用户部署；Oracle 实时权限；实际模型质量；Office 真实产物；并发容量与恢复|[场景](scenarios.json)、[覆盖](coverage.json)|

### 0.4 最严重的五项验收风险

严重级别是本包的评审优先级，不是已观测事故等级。

|编号 / 级别|风险|事实或缺口|证据|
|---|---|---|---|
|R1 / 高|聊天心跳可能中断前端事件接收|**已证缺陷**：纯注释心跳被 parser 当作缺失 event；尚未归因到用户某次真实故障|[parser 探针](evidence/frontend-parser-probe.json)，[SseParser](../../../apps/web/src/utils/sseParser.ts)，F-FE-10～14|
|R2 / 高|验收源码与运行实例无法严格绑定|**缺口**：后端 `--no-reload`，health `version=0.0.0`；存在源码漂移；旧通过报告不能代表当前实例|[进程](evidence/processes.json)、[HTTP](evidence/http-readonly-probes.json)、[历史 hash 对照](evidence/historical-provider-crosscheck.json)|
|R3 / 高|权限隔离缺少反向运行验收|**缺口**：已有多层检查，但当前账号越权、权限撤销、旧索引/旧文件拒绝均未做同版本实测|F-P2-04/08/17，F-CA-16/18/21，F-RD-14～20，scenarios.json|
|R4 / 高|把流结束或候选成功当完整业务成功|**状态差异已实现，误判故障待证**：Office done 可仅代表建任务；上传成功不激活发布；内容 partial 与 run completed 不同|[状态合同](04-contracts-state-config.md)，[office_skill_chat.py:435](../../../apps/api/app/application/conversation/office_skill_chat.py#L435)|
|R5 / 高|四条链路尚未完整验收|本次新增桌面词法和普通对话闭环。心跳、完整层级耗时、Office 文件及发布回滚仍缺运行证据|§6.0、§6.4、[前轮场景](scenarios.json)|

## 1. 部署拓扑

实线表示源码中已实现的连接；灰色表示该部署位置或实际调用尚未运行确认。虚线仅用于“规划”图例：本包未证实一个可画入现状的规划连接。图中 Python 依赖装配不是网络服务，Office 异步任务不等于独立容器或可靠消息队列。

```mermaid
flowchart TB
  WEB["本机浏览器"] -->|"E1 HTTP；T未确认；R未确认；静态页匿名/API会话"| UI["Vue / Vite · 127.0.0.1:5173"]
  EL["Electron 壳"] -->|"E2 HTTP；T未确认；R未确认；沿用Web登录"| UI
  UI -->|"E3 HTTP代理/JSON/SSE；T见表；R条件一次；会话鉴权"| API["FastAPI · 127.0.0.1:5100"]
  API -->|"E4 Python调用；T无独立上限；R未设；继承已验身份"| C["缓存 Container"]
  C -->|"E5 SQLite驱动；锁等5秒；R按用例；服务端授权"| DB[("API机器 data/app.db")]
  API -->|"E6 asyncio任务；预算至240秒；无自动重跑证明；技能/来源授权"| O["Office 后台执行"]
  O -->|"E7 文件IO；T执行预算；R未确认；归属/版本/hash"| FS[("Office文件存储\n默认 data/office_artifacts")]
  API -->|"E8 文件/索引读取；T按调用；R按用例；scope和发布复查"| IDX[("原件 / 固定发布索引 / run文件")]
  AG["Agent / MCP 客户端"] -->|"E9 STDIO；T由宿主定；R不自动；宿主工具授权"| MCP["只读 MCP 进程"]
  MCP -->|"E10 HTTP回环；30秒；不自动重试；X-API-Key"| API
  API -->|"E11 受管HTTP；T用途策略；R适配器策略待核；受管凭据/外发授权"| MODEL["外部模型目的地"]
  API -->|"E12 Oracle驱动；T query.timeout_ms；R未确认；DB账号+只读事务"| SQL[("Oracle 业务库")]
  classDef unverified fill:#eee,color:#666,stroke:#999
  class MODEL,SQL,FS,AG unverified
  linkStyle 6,8,10,11 stroke:#999,color:#666
  subgraph LEGEND[图例，不是部署节点]
    L1[已实现] --> L2[源码连接]
    L3[规划] -.-> L4[仅图例，本图无确认规划边]
    L5[未验证]:::unverified
  end
```

|连接 / 进程|端口、协议、同步/异步|超时、重试|存储 / 外部依赖|鉴权与信任边界|证据|
|---|---|---|---|---|---|
|E1/E2 浏览器、Electron → Vite|5173 HTTP；资源加载/页面导航|导航超时、用户刷新策略未取证|本机 Web 资源|静态资源不是业务授权；业务请求使用会话|desktop navigation:1、main:283；Vite:56|
|E3 Vite → FastAPI|5100 HTTP；JSON 同步、SSE 长连接|聊天客户端 **90 秒无数据**超时，不是整任务90秒；仅特定 v2 字段422拒绝可降级 v1 重试一次。试检索 API 总等待12秒、槽2|API 用例与实例|客户端偏好不产生授权；真实 principal、能力和资源范围由服务端判断|[chat.ts:5](../../../apps/web/src/api/chat.ts#L5)、[chat.ts:78](../../../apps/web/src/api/chat.ts#L78)、F-P2-03|
|E4 API → Container|同进程 Python / Depends；同步构造后缓存|无独立网络超时；构造失败不返回伪空实例|Settings、YAML、注册表、存储|Container 不赋予请求额外权限|[container.py:597](../../../apps/api/app/application/bootstrap/container.py#L597)、F-RD-01|
|E5 应用状态数据库|SQLite 驱动，同机文件；事务写入|busy_timeout=5000ms；无全局自动重试证明|data/app.db；96张实际表（含alembic_version）|应用进程文件权限 + 服务端资源授权；浏览器不直接访问DB|[db.py:27](../../../apps/api/app/infrastructure/persistence/db.py#L27)、database-schema.json|
|E6/E7 Office|API内 asyncio 后台任务；worker/转换器可有子进程；文件IO|Office上限常量240000ms；超时先cancelling，等待worker停止才给终态；没有自动重新执行证明|默认 office_artifact_root=data/office_artifacts；实际启动覆盖值待确认|技能授权、输入归属、版本与产物hash；下载重新鉴权|[office.py:25](../../../apps/api/app/domain/skill_runtime/office.py#L25)、[managed_skill_run_service.py:158](../../../apps/api/app/application/skills/managed_skill_run_service.py#L158)、[config.py:878](../../../apps/api/app/core/config.py#L878)|
|E8 原件、索引、run|文件IO、SQLite索引/状态；同步读与后台写因链路不同|没有一个适用于所有资源的固定超时/重试|不可变原件、发布描述、checkpoint/journal|固定manifest及current access；不能依据文件存在放行|F-P2-08/09，F-CA-02/16|
|E9/E10 MCP|Agent客户端经STDIO调用MCP；MCP经HTTP访问固定API，不是Vue直接调MCP|GET30秒；可选写工具120秒且独立flag；无自动重试|本地API目录与ChangeJob|X-API-Key；不跟重定向、不读代理环境；部署兼容身份不等于普通登录会话|[readonly_server.py:1](../../../scripts/mcp/readonly_server.py#L1)、[mcp_readonly.py:34](../../../apps/api/app/mcp_readonly.py#L34)、[mcp_readonly.py:90](../../../apps/api/app/mcp_readonly.py#L90)|
|E11 模型|受管HTTP；具体地址/协议由发布目的地决定|按purpose预算；不能以embedding默认60秒代表所有模型|模型发布与加密凭据存储|scope、destination、外发策略与审计；本包不展示凭据|F-CA-05、F-P2-13、model-binding-state.json|
|E12 Oracle|驱动连接和参数化SQL；同步受控执行|query.timeout_ms传driver.call_timeout；连接预算来自配置|业务数据库（当前未新连接）|注册查询、行字段策略、DB凭据、SET TRANSACTION READ ONLY；账号实际数据库权限未核验|[oracle_executor.py:129](../../../apps/api/app/infrastructure/db/oracle_executor.py#L129)、[oracle_executor.py:199](../../../apps/api/app/infrastructure/db/oracle_executor.py#L199)|

Docker 探测未连接到当时的 Docker Desktop Linux engine；不把这写成“没有任何容器”。没有生产反向代理、TLS终止、备份、远程SQLite共享或多副本部署证据，均 U。

## 2. 四条关键链路时序图

以下是**源码还原的时序，不是本次实测时序**。失败分支表示代码中的处理或已保存隔离证据，不表示每个分支已运行通过。`runtime release_id` 与某个知识库的 `release_id` 属于不同版本域。

### A. 普通对话

```mermaid
sequenceDiagram
  participant U as 用户/Vue
  participant API as POST /api/chat
  participant AUTH as 身份/记忆/快照
  participant RUN as bounded run
  participant MAIN as 路由与普通ChatService
  participant M as 受管模型
  participant P as SseParser
  U->>API: 原问、session、correlation、expected revision
  API->>AUTH: 检查身份/能力，读一次服务端记忆
  AUTH-->>API: QueryEnvelope + runtime release_id固定
  Note over AUTH,MAIN: 普通写作不取知识库release；不伪造检索或证据步骤
  alt 未认证或授权失败
    API-->>U: 401/403，拒绝进入执行
  else bounded条件成立
    API->>RUN: bind(actor,session,correlation,payload hash)
    alt 同键不同载荷/并发回合冲突
      RUN-->>U: 409，不重复执行
    else 已有相同任务
      RUN-->>U: 观察已有run事件
    else 新任务
      RUN->>MAIN: 依据路由调用原运行；普通chat分支
      MAIN->>M: 受管提示与允许外发历史
      alt 模型/执行超时或技术失败
        M-->>MAIN: 明确错误
        MAIN-->>RUN: error/failed outcome
      else 权限或绑定在执行中失效
        MAIN-->>RUN: guard拒绝，不扩大scope
      else 正常生成
        M-->>MAIN: 回复内容
        MAIN-->>RUN: answer_delta等 + done
      end
      RUN-->>P: journal观察流，静默时注释心跳
      alt 纯注释心跳触发现有解析缺陷
        P-->>U: sse_contract_invalid；后台可能仍运行
      else 正常完成事件
        P-->>U: done停止本次读取，按view/error封口
      end
    end
  end
  opt 用户取消
    U->>RUN: owned run取消请求
    U->>U: abort本地读取；取消未确认则提示
  end
```

证据：F-CA-01～06/19，F-FE-06～17；[chat.py:132](../../../apps/api/app/api/chat.py#L132)、[bounded_agent_online.py:151](../../../apps/api/app/application/orchestration/bounded_agent_online.py#L151)、[bounded_agent_online.py:246](../../../apps/api/app/application/orchestration/bounded_agent_online.py#L246)。客户端特定兼容重试不等于重新执行任意失败任务。服务器run正常EOF可记completed；前端则要求done。两者闭合性仍待真实同run验证。新bounded run可无总deadline，仍有取消、无进展和具体模型预算；不能宣称整个对话具有统一硬超时。

### B. 知识库试检索

```mermaid
sequenceDiagram
  participant U as KnowledgeRetrievalPreview
  participant API as preview API
  participant AUTH as 权限/发布快照
  participant R as RetrievalService/planner
  participant I as 固定发布索引
  participant M as 可选embedding/本地rerank
  U->>API: GET索引信息；POST(query,expected_release_id,comparison_ref?)
  API->>AUTH: 登录、管理及查询能力、单KB full scope
  AUTH-->>API: grant(30秒) + 固定KB release_id
  alt 权限不足或会话不一致
    API-->>U: 403，不召回
  else expected release变化
    API-->>U: 409，页面清索引后重读
  else scope有效
    API->>R: 原问 + snapshot；默认无query_vector
    R->>I: 校验manifest/lineage并词法读取
    alt 索引损坏/制品失配/资源partial
      I-->>API: 拒绝或服务错误，不伪装空成功
    else 候选可用
      R-->>API: 原始候选与来源
      opt 请求混合模式
        API->>M: 外发授权后仅embed原问；融合和可选重排
        alt 向量超时/外发拒绝
          M-->>API: 504/403或明确provider错误
        else 本地重排未完成
          M-->>API: rerank_status=failed，保留融合结果
        end
      end
      API->>AUTH: 最终membership + 当前权限/active release复查
      alt 权限撤销或发布变化
        AUTH-->>U: 403/409，不交付旧授权结果
      else 校验与审计成功
        API-->>U: JSON候选片段，最多8条
      end
    end
  end
  Note over API,R: 2槽；总等待12秒；取消等待不证明线程停止
  Note over U,API: 无SSE done；无业务幂等键；重试是新诊断请求并可能写审计
```

证据：F-P2-01～18；[preview API:98](../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L98)、[preview API:229](../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L229)、[retrieval_service.py:352](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L352)。取消：组件abort并忽略迟到响应；后台anyio线程可能继续。真实桌面词法样例的 API 和 DOM 闭环见 §6.0，混合模式待执行。

### C. Office 后台任务

```mermaid
sequenceDiagram
  participant U as 用户/SkillRunPanel
  participant CHAT as OfficeSkillChat
  participant S as ManagedSkillRunService
  participant W as Office执行器
  participant F as 产物存储
  U->>CHAT: 显式技能、材料、session/correlation
  CHAT->>S: start(幂等键,固定skill pin,input snapshot)
  Note over CHAT,S: runtime release在上游Envelope固定；另固定publication_revision和输入hash
  S->>S: 技能/来源/actor/session授权；create_run
  alt 未授权或同键载荷冲突
    S-->>CHAT: 403/409或领域错误
    CHAT-->>U: error + done，任务未正常创建
  else 创建/复用任务
    S-->>CHAT: queued或已有run
    CHAT-->>U: office_skill_run + 已创建文本 + done
    Note over U,W: 这里done仅结束聊天流，后台仍可能执行
    S->>W: 异步执行；执行前再次授权
    alt 超过剩余max_elapsed_ms
      S->>W: 发取消，先记cancelling
      W-->>S: 真正停止/清理确认
      S->>S: timed_out；未确认则保持cancelling
    else 执行/转换/核验失败
      W-->>S: failed/refused结果
      S->>S: failed或明确timed_out
    else delivery_ready
      W->>F: 写入受管产物
      S->>F: 校验字节/hash/类型/输入与发布绑定
      S->>S: 复查当前技能和输入权限
      alt 权限/版本改变或产物不匹配
        S->>S: failed，不发布成功文件
      else 一致
        S->>S: verifying → succeeded
      end
    end
    loop 每2秒（前端源码）
      U->>S: 查询本人run
      S-->>U: 当前状态/允许展示的文件
    end
    U->>S: 下载artifact
    S->>S: succeeded + owner/session + 当前权限 + hash复查
    S-->>U: 文件或拒绝
  end
```

证据：[office_skill_chat.py:423](../../../apps/api/app/application/conversation/office_skill_chat.py#L423)、[managed_skill_run_service.py:71](../../../apps/api/app/application/skills/managed_skill_run_service.py#L71)、[managed.py:20](../../../apps/api/app/domain/skill_runtime/managed.py#L20)、F-CA-17/18、F-FE-24。幂等键优先显式key，再client_correlation_id，再request_id；payload hash排除随机request/trace/grant身份。未发现本卡链路自动重跑失败任务的保证。取消终态须等待真实worker停止；不能用客户端停止等待证明子进程已退出。

### D. 上传 → 解析 → 分块 → 索引 → 激活

```mermaid
sequenceDiagram
  participant U as 知识库管理页面
  participant API as 上传/发布API
  participant C as ChangeService
  participant DB as SQLite与原件存储
  participant B as CandidateIndexBuilder
  participant R as ReleaseService
  U->>API: 文件、KB、操作幂等键
  API->>API: 管理能力及资源权限
  API->>C: add_document
  C->>DB: 按KB+idempotency_key查重，绑定载荷与attempt
  alt 同键异载荷或内容head冲突
    C-->>U: conflict；不重复提交成功内容
  else 保存原件成功
    C->>DB: 事务提交revision/content manifest和job succeeded
    C-->>U: 候选内容版本；active release未变
    U->>API: 发布待处理内容
    API->>B: parse → chunk → document/table indexes
    alt 解析/分块/索引构建失败
      B-->>U: 明确失败；不切active指针
    else 执行等待/lease失效或尝试失败
      B-->>U: 失败/可重试状态按具体用例；统一硬超时待确认
    else 候选制品ready
      B-->>R: 候选release及物理制品
      R->>R: 校验manifest、权限、文档与lineage
      alt 权限变化
        R-->>U: 拒绝激活
      else expected pointer/version改变
        R-->>U: CAS冲突，不覆盖并发发布
      else 校验一致
        R->>DB: 事务CAS active release + activation event + outbox
        DB-->>U: 新release已激活
      end
    end
  end
  Note over U,R: 无SSE done；ChangeJob succeeded≠索引ready≠release active
  Note over R,DB: release固定点是后续查询snapshot.capture；上传不预先冒用新active release
```

证据：F-RD-03～10；[change_service.py:110](../../../apps/api/app/application/knowledge_base/knowledge_base_change_service.py#L110)、[change_jobs.py:71](../../../apps/api/app/domain/knowledge_base/change_jobs.py#L71)。ChangeJob默认max_attempts=3，合同允许1～20；有安全重试和attempt/head比较，但不能把它描述成“后台必定自动重试三次”。取消字段存在；从用户取消到解析器/索引子任务完全停止的统一证据不足，列U。HTTP客户端超时之后的任务状态须读取同job，禁止新key盲目重提。

## 3. 契约包

### 3.1 SSE事件表

以下17种业务事件来自[共享events.ts:14](../../../packages/shared-types/src/events.ts#L14)，对应[后端events.py:67](../../../apps/api/app/schemas/events.py#L67)。方向均为服务端→客户端；HTTP请求、轮询、cancel和resume不是反向SSE事件。

|event name|payload schema / 主要字段|触发时机|是否终态|
|---|---|---|---|
|start|StartEvent：request_id,session_id,timestamp|流开始|否|
|context|ContextEvent：dialogue_act,standalone_query,inherits_previous_turn|上下文解析后|否|
|route|RouteEvent：route,reason,flags,clarification?,terminal_stage?|路由或澄清决定|事件本身否；可携带拒绝/澄清上下文|
|retrieval|RetrievalEvent：planner,table_fact_hits,vector_hits,rerank_hits,resource_selection?|检索结果阶段|否；vector_hits不是使用embedding的证明|
|answer_delta|AnswerDeltaEvent：content|文本增量|否|
|table|TableEvent：columns,rows,table_name?,presentation?,source?|结构化表格可交付|否|
|citations|CitationsEvent：items: WireCitation[]|统一引用交付|否|
|answer_view|AnswerViewEvent：view_model|交付结构可用|view含自身状态；不等于传输结束|
|delivery_chunk|delivery-stream.v1/v2：request_id,trace_id等及typed payload|交付块流|块种类的结束与整个SSE结束分开|
|verified_section|verified-section-stream.v1：request_id,trace_id,sequence,section|已核验小节可展示|否|
|report_summary|report-delivery-progress.v1 + answer-view-model.v2|报告摘要/进度|否|
|task_progress|TaskProgressEvent：progress: execution-task-progress.v2|任务阶段和操作状态变化|progress.status可终态；事件流仍可继续|
|office_skill_run|OfficeSkillRunEventV1：run_id,session_id,status,skill_pin,artifacts等|显式Office任务关联|状态是任务投影；初次常为queued|
|agent_files|AgentFilesEvent：run及已注册文件清单|文件注册/交付|文件可用不代表整任务完成|
|warning|WarningEvent：code,message|显式限制或告警|否|
|error|ErrorEvent：code,message|流内错误|失败标记；不是可忽略的done替代|
|done|DoneEvent：request_id,latency_ms,message_id?|本次事件交付结束|**传输读取终态，不保证后台任务成功**|
|非业务事件：`: keep-alive`|SSE注释，无JSON payload|bounded observer静默约15秒发送|无终态含义；当前parser对纯注释块的隔离测试失败|

心跳根因：parseBlock跳过注释行后仍要求非空event字段，feed没有排除纯注释块。处理事实见F-FE-11；正常start/done、空行保活对照通过，纯注释及跨块注释失败。不能通过吞掉所有parse错误修复。

本包补读时，磁盘`sseParser.ts`的SHA-256仍为`e0fc637f029170ec8ad42025e9eb8dc9fd098c201af063e2ec273e7ec05196c2`，与前轮失败探针一致。参与探针的其它文件逐项对照记入验证记录；没有覆盖旧探针结果，也没有把该hash当用户浏览器已加载版本证明。

### 3.2 TypeScript合同节录

以下定义保留现有字段。`TaskEvent`是**本文阅读别名**，实际共享源码名是`TaskProgressEvent`和`OfficeSkillRunEventV1`；没有新增线上事件。

```typescript
import type {
  StartEvent, ContextEvent, RouteEvent, RetrievalEvent, AnswerDeltaEvent,
  TableEvent, CitationsEvent, AnswerViewEvent, DeliveryChunkEvent,
  VerifiedSectionEvent, ReportSummaryEvent, TaskProgressEvent,
  OfficeSkillRunEventV1, AgentFilesEvent, WarningEvent, DoneEvent,
} from "./packages/shared-types/src/events";

export interface CitationItem {
  shipment_number?: string | null;
  citation_id: string;
  source_type: "table_fact" | "chunk" | "db_row" | "public_web";
  file_id?: string | null;
  file_name?: string | null;
  page?: number | null;
  table_id?: string | null;
  score?: number | null;
  source_span?: string | null;
  preview_text?: string | null;
}
export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
}
export type ChatEvent =
  | StartEvent | ContextEvent | RouteEvent | RetrievalEvent | AnswerDeltaEvent
  | TableEvent | CitationsEvent | AnswerViewEvent | DeliveryChunkEvent
  | VerifiedSectionEvent | ReportSummaryEvent | TaskProgressEvent
  | OfficeSkillRunEventV1 | AgentFilesEvent | WarningEvent | ErrorEvent | DoneEvent;

// 阅读别名，不是 wire event name，也不是现有源码中的新类型声明。
export type TaskEvent = TaskProgressEvent | OfficeSkillRunEventV1;
```

上述导入路径按仓库根目录说明；不是让应用导入本报告。完整`ExecutionTaskProgressV2`定义见[events.ts:172](../../../packages/shared-types/src/events.ts#L172)：request_id、agent_run_id、sequence、plan_revision、phase、status、started_at?/elapsed_ms?、operations?、omitted_operation_count?、nodes。status取running/completed/limited/refused/failed/cancelled。引用实际还允许CitationItemV2与EvidenceSafeCitationV2；不能把旧CitationItem字段集合当成全部新引用合同，也不能在UI生成第二份citation_id。

**`message.completed` 与 `task.succeeded`：未在这份现有SSE枚举中出现。** 如果评审用这两个词：前者只能作为“消息展示完成”的概念，后者对应Office持久状态`succeeded`；不能把概念名称写进现有协议。聊天done、消息封口、run completed、Office succeeded、report artifact ready各有不同生产者。

### 3.3 五层字段与版本（现有多版本并存，不是单一通用DTO）

|边界|现有版本 / 核心字段|校验和证据|
|---|---|---|
|QueryEnvelope|query-envelope.v1：request_context、actor_context、conversation_context、query_input、workspace_preference、requested_resources、delivery_preference、runtime_snapshot、replay_policy。v2加requested_analysis_output_ref；v3加network_context并允许历史分析选择|[query_envelope.py:150](../../../apps/api/app/domain/query_routing/query_envelope.py#L150)、:165、:178。extra=forbid、frozen；requested资源只是偏好，不是授权|
|请求身份与版本|request_context含request_id/trace_id/root_span_id/received_at/client_correlation_id?；actor含actor_id/auth_session_id/authorization_revision/formal_role_keys；runtime含release_id/configuration_version/capability_registry_version/standard_business_model_version/data_profile_version/source_binding_version|[query_envelope.py:76](../../../apps/api/app/domain/query_routing/query_envelope.py#L76)。兼容期request_id必须等于trace_id；v3网络绑定逐字段一致性校验|
|RoutePlan|route-plan.v1/v2/v3：route_plan_id、revision、disposition、request_ref、query_resolution、goals、scope、delivery_intent、policy_summary、clarification?/rejection?、lineage；v2/v3是具体扩展，不是任意版本互通|[route_plan.py:249](../../../apps/api/app/domain/query_routing/route_plan.py#L249)、:337、:412。request_ref含envelope hash、context packet身份与revision；scope指向有hash和过期时间的grant|
|ToolResult|tool-result.v1 / tool-result.v2：tool_call_id、idempotency_key、request_ref、plan_ref、scope_grant_ref、runtime_lineage_ref（v2）、node_ref、capability_ref、status、policy_proof、provenance、payload_descriptor/payload、execution_metrics、error等|[execution_result.py:773](../../../apps/api/app/domain/agent_run/execution_result.py#L773)、[execution_result_v2.py:489](../../../apps/api/app/domain/agent_run/execution_result_v2.py#L489)。失败/超时/取消/拒绝不得携业务payload；empty与ok严格区分|
|Evidence|GovernedEvidenceBundle v1/v2/v3与对应sufficiency合同。v2含bundle_id/revision/parent_bundle_ref、execution_batch及ref/hashes、request/plan/scope/runtime refs、directive_ref、query_specs、items、requirement_coverage、built_at；v3增加source_manifest、execution_batches、original_items、fact_selections等|[evidence_v2.py:498](../../../apps/api/app/domain/agent_run/evidence_v2.py#L498)、[evidence_v3.py:308](../../../apps/api/app/domain/agent_run/evidence_v3.py#L308)。不同知识/业务分支还存在goal evidence view；不能画成所有链路只用一个bundle|
|Analysis|知识goal-analysis-batch.v1/v2/v3：request_id/trace_id/actor_id/release_id、route_hash/grant_hash/analysis_request_hash、handoff_at、budget_ceiling、outcome、entries、elapsed_ms、content_hash。另有AnalysisInput/Output与业务verified snapshot合同|[goal_analysis_result.py:93](../../../apps/api/app/domain/agent_run/goal_analysis_result.py#L93)、:208、:281。outcome=verified/refused/partial/failed；不等于文件完成|
|Delivery|知识goal-delivery-request/projection.v1/v2/v3：request_id/trace_id/actor_id/release_id、delivery_request_hash、outcome、entries、citation_catalog、projected_at、reason_codes、content_hash。传输另为delivery-stream.v1/v2|[goal_delivery.py:138](../../../apps/api/app/domain/agent_run/goal_delivery.py#L138)、:238、:320。ready/partial/refused/failed，与SSE done分开|

准确版本常量、字段类型与额外校验以对应源码为准；本表是验收定位摘要，未宣称对全部版本做过兼容测试。试检索使用EvidencePack/预览DTO，不能假装它走过上表全部边界。

### 3.4 request_id / trace_id / release_id的传递

```mermaid
flowchart LR
  Q["QueryEnvelope\nrequest_context + runtime_snapshot"] -->|"request_ref / envelope hash"| R["RoutePlan\ncontext packet + scope grant"]
  R -->|"request / plan / scope refs"| T["ToolResult\nruntime_lineage + source provenance"]
  T -->|"结果hash及来源版本"| E["Evidence\nbundle / coverage / citation身份"]
  E -->|"冻结请求与证据引用"| A["Analysis\nrequest / trace / actor / release"]
  A -->|"已核验facts及hash"| D["Delivery\nrequest / trace / actor / release"]
  D -->|"事件合同选择性携带"| S["SSE\nstart/done有request_id\n部分事件有trace_id"]
```

不能要求每个SSE增量都已有release_id：旧answer_delta只有content，start/done也没有release_id字段。完整溯源依赖服务端关联和版本化交付合同。runtime release `rel-...` 与KB release `release-...`、index版本、Office publication_revision、report revision分别保存；只比较名字相似的字段会误判版本一致。MCP客户端另外生成不同的X-Request-ID和X-Trace-ID，不等于QueryEnvelope兼容约束已经失败：它不是已证明进入同一个聊天Envelope的请求。[mcp_readonly.py:93](../../../apps/api/app/mcp_readonly.py#L93)

### 3.5 兼容与回滚

|边界|已实现机制|验收约束 / 未验证|
|---|---|---|
|SSE交付版本|客户端请求delivery-stream.v2；仅明确字段兼容422可重协商v1一次|不能对授权错误/模型错误无差别重试；本包未运行全兼容矩阵|
|引用/历史|旧CitationItem与规范引用并存；历史structured_result按版本投影|引用ID及版本不能由UI重建；历史文件仍需当前授权|
|模块开关|FeatureFlags + Container工厂/边界；缓存影响生效时机|关闭新能力不自动等于恢复所有旧合同；必须核对具体消费者与缓存，不能全局关鉴权|
|知识发布|active指针与不可变版本；CAS和激活记录；保留旧制品|发布回退需要指定版本和同样授权/制品检查，不能删除用户数据或复用未校验旧索引|
|本轮操作|没有执行回滚、发布、开关变更或服务重启|所有“可回滚”均是机制源码结论，不是本轮回滚演练通过|

## 4. 权限矩阵

### 4.1 角色不是资源授权的替代品

现有正式授权来自持久`RoleAssignment / RoleCapability`和有效期、用户/角色状态；`ActorContext.role`是兼容投影，源码明确不是正式权限来源。[roles.py:24](../../../apps/api/app/domain/authorization/roles.py#L24)、[roles.py:73](../../../apps/api/app/domain/authorization/roles.py#L73)、[query_envelope.py:99](../../../apps/api/app/domain/query_routing/query_envelope.py#L99)

|角色快照|源码内默认功能能力|资源限制|
|---|---|---|
|viewer|knowledge.query.execute、knowledge.kb.read、network.external_model.use、report.read/export|仍需资源授权；不是全部KB可查|
|analyst|viewer集合 + 业务分析能力 + report.generate|仍需数据库来源/规则/行字段scope|
|admin|冻结的ADMIN_CAPABILITY_KEYS_V1；包含KB管理、发布、激活、业务分析和报告能力|不是“未来新增能力全有”，也不自动继承全部资源|
|super_admin|admin集合加明确列出的ALL_RESOURCE_QUERY、报告计划/模板管理能力|不能据名称推断可绕过来源、只读、证据核验或文件hash检查|
|CUSTOM / 正式角色组合|按已持久化有效角色能力解析|实际账号绑定和当前权限矩阵未导出；不能拿默认表代替当前账号验收|

来源：[capabilities.py:387](../../../apps/api/app/domain/authorization/capabilities.py#L387)、:403、:444、:456。上表是源码快照，不是本轮登录账号实际授予结果。

### 4.2 角色 × 资源 × 操作 × 检查点

符号：`C∧G`=功能能力且资源授权；`O`=actor/session/任务归属；`V`=当前版本/hash校验；`U`=该操作尚未逐路由证明；`—`=不属于该已核对接口的操作。**U不是允许，也不是缺失检查的定论。**

|角色/身份条件|资源|读|查|建/改|下载|删|检查点及证据|
|---|---|---|---|---|---|---|---|
|viewer / analyst / admin有对应有效能力|知识库|C∧G，目录策略按入口|C∧G + snapshot|管理能力另验，viewer默认无此能力|具体文档下载另验|管理能力另验，完整路由U|路由→授权scope→backend_read→delivery；F-P2-04/08/17|
|admin或CUSTOM具knowledge.kb.manage|知识库管理/文档变更|管理入口授权|试检索另需query能力|C + KB状态/幂等/版本|U，不能从管理能力推导所有原件下载|ChangeSpec含删除/tombstone；全部删除入口U|上传API→ChangeService→事务当前状态；F-RD-03～05|
|上述可查KB的身份|文档/分块|限定document_ids及当前文档状态|C∧G + manifest允许文档集合|不由query权授予|受控引用/原文入口各自授权，全面矩阵U|不由query权授予|检索前、结果membership、交付；access_guard:351/529/630|
|analyst / admin / CUSTOM具业务分析能力|业务库/查询规则|不是任意库浏览权|C∧来源/规则G∧行字段策略|已核对执行器只读，无写SQL入口授权|派生文件按O/V和来源复查|只读执行器无删除SQL授权|路由→规则/节点编译→SQL前后复查→结果策略→Evidence/Delivery；F-RD-13～20|
|employee技能模式，任何角色须获技能授权|Office产物|O + 输入权限 + skill pin|—|技能授权∧输入授权|O∧V且run=succeeded；读前后复查|U；不能把下载权等同删除权|start、执行、核验、owned_run、download；managed_skill_run_service:71/158/366|
|trial模式，具system.platform.manage|Office试运行|仍需O及输入权限|—|管理能力 + 版本ready/兼容性|仍需succeeded、O/V|U|_authorize的trial分支不跳过输入归属；managed_skill_run_service:137|
|任意已认证用户|bounded任务 / 聊天历史|O及会话身份/revision|观察本人run事件|有效会话及correlation幂等|已注册文件另做O/V及来源复查|用户取消不是物理删除；删除入口U|submit/bind、owned run读取、resume/cancel、artifact_file；F-CA-02/16，F-FE-17|
|具report.read/export的viewer/analyst/admin等|报告产物|C∧O∧scope|—|report.generate另验|C∧O∧V：ready+revision+hash|U|报告read/export/download；F-CA-20/21|
|部署兼容API Key身份（不是普通网页role）|MCP目录与ChangeJob|固定API + MCP启用 + 后端管理检查|已核对为目录查询，不含试检索POST|可选文档工具需独立flag；本轮未用|未核对MCP文件下载能力|可选写工具不能由只读授权推导|MCP→X-API-Key→既有API；mcp_readonly:44/90。只读工具的调用者是Agent宿主|
|super_admin或CUSTOM正式角色|以上资源|按其实际能力与资源规则|按规则，不以角色字符串放行|按具体能力|O/V及资源边界仍需核对|按具体接口，U项保持U|必须导出实际有效角色/资源授权并做反向测试，才能验收当前账号|

### 4.3 文档ACL、旧索引与权限变化

已确认的正式资源枚举为`KNOWLEDGE_BASE / DATABASE_SOURCE / DATA_QUERY_RULE`，动作枚举当前为`QUERY`；**该枚举没有独立DOCUMENT资源**。[access_grants.py:18](../../../apps/api/app/domain/knowledge_base/access_grants.py#L18)。但检索链确实携带`document_ids`限制：source binding与scope grant约束文档集合，manifest限定发布成员，访问guard检查当前KB/文档状态。因此“没有画文档ACL节点”不等于没有文档范围控制；反过来也不能把document_ids过滤宣称为已经完整实现任意逐文档用户ACL。

索引不是权限最终权威。读取固定索引前校验manifest和授权文档集合；交付前重读会话/身份、来源绑定、当前允许KB/文档以及行字段策略。权限撤销不依赖先重建整个索引才能拒绝请求。[retrieval_service.py:821](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L821)、[access_guard.py:529](../../../apps/api/app/application/access/knowledge_base_access_guard.py#L529)。**待验证**：当前实例撤权后，旧snapshot、正在执行请求、历史引用和下载均在规定窗口拒绝；独立文档ACL的业务要求及实际实现范围。

### 4.4 业务只读与下载防越权

Oracle执行器只接受受治理的参数化SELECT，显式执行`SET TRANSACTION READ ONLY`，根据query.timeout_ms设调用超时；结果再做行字段策略。**数据库账号本身是否只读角色、是否拥有额外表权限，本轮没有DBA授权输出证据**，不能用只读事务代替这项验证。[oracle_executor.py:199](../../../apps/api/app/infrastructure/db/oracle_executor.py#L199)、:371；F-RD-16/17/20。

已核对文件走服务端受控下载函数，未以“知道URL即可访问”作为授权。Office `owned_run(actor,run_id,session_id)`、状态succeeded、artifact成员、输入授权、hash/size/type及再次owned_run检查组成防IDOR链；bounded文件和报告文件有各自检查。**没有证据将这三族统一称为签名URL机制**，签名URL不是本包确认事实。[managed_skill_run_service.py:366](../../../apps/api/app/application/skills/managed_skill_run_service.py#L366)、F-CA-16/21。

### 4.5 重复检查与缺失检查的判别

|位置|判断|可验收检查点|
|---|---|---|
|检索前 + 交付前实时授权|已实现的跨时间检查，不是仅凭重复调用判冗余|召回后撤权，交付必须拒绝且不得扩大范围|
|Office创建、执行、核验、下载前后|已实现的状态/版本边界复查|分别在执行中、成功后下载前撤权，检查无文件泄露|
|业务SQL前后require_current|已实现的结果放行保护|执行期间修改规则/来源授权，旧结果不得放行|
|纯SSE注释分类|**已证存在处理缺陷**，不是授权缺失|注释不触发错误；非法业务事件仍拒绝|
|全量文档ACL、其它CRUD、外部只读账号|**证据缺失，尚不能认定缺少检查**|补足对应路由、授权数据及反向用例，不以全局结论代替|

## 5. 状态机与存储

### 5.1 Office任务状态机

以下转换逐项来自[managed.py:20](../../../apps/api/app/domain/skill_runtime/managed.py#L20)，不是设计建议。终态没有自动回到running的转换。

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  queued --> cancelling
  queued --> failed
  queued --> timed_out
  running --> verifying
  running --> cancelling
  running --> failed
  running --> timed_out
  verifying --> succeeded
  verifying --> cancelling
  verifying --> failed
  verifying --> timed_out
  cancelling --> cancelled
  cancelling --> failed
  cancelling --> timed_out
  succeeded --> [*]
  failed --> [*]
  cancelled --> [*]
  timed_out --> [*]
```

`cancelling`是等待真实执行器清理的非终态。外层bounded run另有accepted/running/recovering/completed/failed/cancelled；不能把Office状态枚举贴到所有任务上。task_progress还有limited/refused；它是用户目标进度，不是上述持久运行记录的同义词。F-CA-02/04/18/19。

### 5.2 入库与发布状态机

下图是**跨对象阶段投影**，中文节点不是伪造的数据库enum。ChangeJob状态、content状态、索引与release状态的完整字段分别见F-RD-04～10及数据库清单。

```mermaid
stateDiagram-v2
  state "ChangeJob queued" as JQ
  state "ChangeJob running / attempt" as JR
  state "ChangeJob failed" as JF
  state "ChangeJob cancelled" as JC
  state "ChangeJob succeeded；候选content ready" as CR
  state "解析、分块与索引构建阶段" as IB
  state "构建失败；旧active不变" as IF
  state "候选release可校验" as RR
  state "权限/版本/制品校验拒绝；旧active不变" as RF
  state "CAS激活成功" as ACTIVE
  [*] --> JQ
  JQ --> JR: begin_attempt
  JR --> JF: prepare/commit失败
  JQ --> JC: 取消处理
  JR --> CR: 同事务提交content和job
  CR --> IB: 发起publish_pending_content
  IB --> IF: 解析/索引失败
  IB --> RR: 候选制品构建完成
  RR --> RF: 权限/expected pointer/manifest失配
  RR --> ACTIVE: 校验通过并CAS
  ACTIVE --> [*]
```

图未画自动重试和运行中取消边，因为不能仅由状态名推定所有调用方都自动触发它们。实际`retryable/max_attempts`、lease recovery与取消入口需要按具体job核验；原件blob先写、DB后commit，不是文件系统和SQLite的分布式原子事务。失败可能留下待保留机制处理的孤立blob，不能据此擅自清理。

### 5.3 SQLite表、写入频率、并发和迁移

实际只读schema有96张表：95个ORM声明对应表 + `alembic_version`。[实际schema](evidence/database-schema.json)、[ORM登记](evidence/runtime-data-inventory.json)。完整逐表清单见本包附录A；未深读的writer/reader和频率明确留U。

|表/资源组|已追踪用途及写入/读取方|读写频率|并发/锁与证据|
|---|---|---|---|
|chat_sessions / chat_messages|服务端会话和消息持久化；memory/history包装写、页面hydrate读取|按回合与恢复访问；实际QPS U|revision/turn lease与身份迟到保护；F-FE-02～08，F-CA-03|
|knowledge_base_change_jobs / document_revisions / content_versions / manifest_items|ChangeStore提交候选内容；builder/目录/全文读消费|每次文档变更；实际QPS U|BEGIN IMMEDIATE，attempt/head CAS及唯一约束；F-RD-05|
|knowledge_bases / releases / activation_events / observability_outbox|ReleaseStore切active并同事务记激活和outbox|发布/回退时；非每次查询都写发布|expected row_version/CAS；F-RD-09/10|
|vector_records / index_versions / table_facts|索引构建写，检索/planner读固定版本|按构建与查询；实际吞吐 U|版本绑定/manifest/访问复查；F-P2-08/09、F-RD-07|
|managed_skill_runs|受管Office服务创建和转换状态；轮询/下载读取|前端轮询源码2秒；真实并发与TPS U|store校验revision及允许转换；[store:442](../../../apps/api/app/infrastructure/persistence/sqlite_managed_skill_store.py#L442)|
|report_* / goal_report_artifact_records|报告快照、revision、render artifact、计划与交付记录|按报告/导出/计划任务；QPS U|版本/hash/当前授权；F-CA-20/21、F-RD-21|
|roles / role_capabilities / user_role_assignments / knowledge_base_access_grants|有效角色与资源授权|按管理变更和授权读取；频率U|状态/有效期/revision；4节源码|
|model_access_* / network_policy_*|模型发布、受管凭据、外发授权审计|按发布与受管调用；频率U|凭据不在本包展示；purpose/destination/版本校验；F-CA-05、F-P2-13|
|run目录/checkpoint.sqlite|bounded运行journal、checkpoint；不是都存app.db|按任务事件；频率U|进程锁、文件store RLock；多实例租约未证明；F-CA-02/04|

公共SQLite配置：[db.py:27](../../../apps/api/app/infrastructure/persistence/db.py#L27)使用`check_same_thread=False`、`PRAGMA foreign_keys=ON`、`PRAGMA busy_timeout=5000`；仅`:memory:`用StaticPool。该代码未设置WAL，**实际journal_mode尚未读取，不能宣称已经WAL或没有WAL**。SQLite写事务串行与5秒锁等待不是多用户容量证明。

迁移：正式路径Alembic；当前已存证revision `20261107_0061`。`init_db`对真正空库可create_all并seed；已有库有revision/开关兼容检查，不是任意create_all替代迁移。[db.py:20](../../../apps/api/app/infrastructure/persistence/db.py#L20)、:52。未做迁移升级/降级、备份恢复或锁竞争演练。

### 5.4 幂等、outbox、重试、死信、取消与超时

|机制|实际实现|未确认 / 验收边界|
|---|---|---|
|聊天幂等|actor/session/client correlation绑定payload hash；相同键复用，异载荷409；单会话活动run冲突|进程内SUBMIT_LOCK/JOBS不是分布式租约；真实重复提交并发未测试|
|Office幂等|独立key与语义payload hash；store.create_run返回已有任务；随机trace等不参与语义hash|不能把每次生成新request_id当客户端幂等保障；跨进程争抢未测试|
|文档变更幂等|KB+idempotency_key、请求指纹、attempt/head与commit检查|成功终态是content提交，不是自动发布；不同内容不得复用同key|
|outbox|发布pointer、activation event、outbox同事务提交；drain每批默认100条，逐条失败记attempts/last_error并保持pending，成功标delivered|Container初始化及入队后的best-effort drain；trace_export分支尚未接线，明确报错并保留，不可宣称所有kind可派送|
|重试|各用例不同：ChangeJob retryable/attempt；特定客户端兼容422；受控工具预算|没有全系统统一“重试N次”事实；不得对业务失败无差别重跑|
|死信|已读outbox实现明确没有max-attempts死信转移；失败留pending待下次drain，未投递记录不按已投递保留策略清理|这是当前单进程机制，不能写成已有DLQ。其它任务人工处置闭环仍U；先验失败记录可追踪且不会静默丢失|
|取消|前端请求owned run取消后abort；Office先cancelling并等待worker清理|线程/future取消不证明底层推理停止；取消失败不得假装成功|
|超时|preview12秒；SSE90秒无数据；Office剩余预算≤240秒；Oraclequery预算；具体模型purpose预算|不是统一端到端deadline；bounded新run可deadline=None；总体耗时与资源上限需实测|

outbox补读依据：[SqliteOutboxStore.pending/mark_failed](../../../apps/api/app/infrastructure/observability/outbox.py#L47)、[drain/_deliver](../../../apps/api/app/application/observability/outbox_worker.py#L21)。没有运行失败注入或调用trace_export；不能仅凭预留代码认定线上正在丢失trace。

### 5.5 配置优先级与开关

不存在一个“.env > YAML > SQLite > 注册表”的通用总排序；这些是不同权威域。

|配置域|实际选择与覆盖|生效限制|
|---|---|---|
|Settings / FeatureFlags|BaseSettings读取进程环境和根.env；FeatureFlags前缀FF_V2_。类型默认与文件显式值有区别|get_settings和Container缓存；磁盘修改不证明进程刷新|
|AppConfig YAML|example基底；显式path优先，否则V2_CONFIG_FILE，否则local；deep_merge字典；环境占位替换时进程env覆盖dotenv|YAML审核镜像不能单独作为能力已启用证明；loader有缓存|
|SQLite已发布模型|workspace active release → revision/purpose/destination/policy|不是将所有YAML字段简单覆盖；须绑定请求快照和受管调用|
|能力/来源注册表|稳定ID、接口版本、source binding与允许能力决定可装配/可执行项|有catalog条目不等于当前用户被授权或当前进程已加载|
|KB/runtime发布|分别固定内容、索引、来源和运行配置版本|不得以一个release_id代替所有版本域|

来源：[app_config.py:123](../../../apps/api/app/core/app_config.py#L123)、[config.py:32](../../../apps/api/app/core/config.py#L32)、F-RD-02。附录B逐项列出FeatureFlags字段、环境键、源码默认值、审计时.env安全投影；**所有当前进程有效值仍标未验证**。不读取或输出密钥。

## 6. 运行证据

### 6.0 桌面端真实试检索补证（2026-11-13）

|检查项|观察|
|---|---|
|前置检查|北京时间 10:11:57 无桌面窗口和监听。用户打开并登录后复查，Electron PID 3020，前端 PID 30872，API PID 13516。两个服务均监听 127.0.0.1|
|页面操作|知识空间 → 测试库（`pdf`）→ 试检索 → 输入“介绍一下东华能源？” → 点击词法检索一次|
|HTTP|北京时间 10:20:01.452，`POST /api/knowledge-bases/pdf/retrieval-preview`。HTTP 200，`knowledge-retrieval-preview-result.v1`，`local_lexical`，桌面端收到完整响应正文耗时 1,579 ms|
|请求与发布|响应 `request_id=20c9de41a24b4e5480bd8d8fdd90b76e`。请求 `expected_release_id` 与响应 `index.release_id` 均为 `release-17784424f9d447e4b5a584732ce29954`，索引版本 4|
|服务端|审计日志第 1047 行，同一请求 ID，时间 10:20:03.012898，`source_version=document-index-4ec17929c7c344b2a7a2264e92e1b95f`，`outcome=ok`，8 条，1,484 ms|
|最终展示|10:20:07.752 读取结果区 DOM。页面显示「v4 · 已发布」「本地词法检索」「8 条片段」。按顺序对比全部 8 条，文件名、页码（含无页码）与展示正文均匹配。首条引用 `c1` 来自可研报告 PDF 第 10 页，展示正文开头指向东华能源股份有限公司|

本条样例通过页面→HTTP→审计→DOM 的一致性核对。可从同一桌面入口复现，比较请求发布版本与返回版本，并逐条核对来源和正文。[原始响应正文、请求体、服务端记录及 DOM 实录](evidence/2026-11-13-desktop-lexical-preview.json)

取证时控制台首次执行把两个采集命令连在一起，报错后确认按钮尚未提交。随后物理点击按钮一次。响应和 DOM 采集已核实仅有一次匹配 POST。保留的响应头为白名单字段，会话凭据未采集。1,579 ms 仅为本样例观测值。

### 6.1 一条真实请求的已有日志样例（不完整，不伪造成功trace）

本样例来自已保存日志，不是本轮新发请求。只关联同一个ID，不拼接另一请求的模型/文件结果。

|字段|记录值 / 证据|
|---|---|
|request_id|`18d03c2f-477c-41f3-9d78-a7912600e1d4`|
|trace_id|spans中同值`18d03c2f-477c-41f3-9d78-a7912600e1d4`|
|runtime release_id|`rel-20260721-073257`；不是知识库release_id|
|KB release_id|该摘录没有；kb_id=null，不能代填当前PDF发布|
|查询日志位置|`logs/query_log/queries.jsonl`原始行1340、1341；安全投影见[runtime-logs-selected.json](evidence/runtime-logs-selected.json)|
|第一条时间 UTC|2026-11-12T15:27:37.623850+00:00；REQUEST_OUTCOME_PENDING，latency_ms=0|
|随后结果记录 UTC|2026-11-12T15:27:39.440591+00:00；refused=true，disposition=reject，terminal_stage=routing，reason_codes=[AGENT_NO_PROGRESS]，latency_ms=18390|
|真实span例1|原spans行18020，model.provider_call，15:27:39.968673→15:27:41.484049 UTC，duration_ms=1516，status=ok|
|真实span例2|原spans行18022，model.provider_call，15:27:42.263836→15:27:46.446380 UTC，duration_ms=4188，status=error|
|真实span例3|原spans行18024，model.provider_call，15:27:46.883298→15:27:50.005535 UTC，duration_ms=3125，status=error|
|最终用户结果|**待确认**：日志标记拒绝不证明浏览器收到何种终态、是否有后续恢复或部分产物；本包没有同run完整journal与DOM|

**不能闭合的地方**：结果记录ts早于所选同ID的后续span；latency_ms不等于两条query ts的差。`ts`可能表示某个包装阶段的起点，或存在后续执行，但在核对日志生产者前只能标H，不能称“时钟错乱”“请求泄漏”或算出五层总耗时。部分span parent_span_id=null；不能用重复嵌套耗时求和代表墙钟耗时。完整原值的本包提取见附录C。

|层级|本样例是否有可用耗时|可作出的结论|
|---|---|---|
|Query Routing|结果terminal_stage=routing；无可独立闭合routing span|未证明路由层耗时18390ms|
|Execution|query投影execution_invoked=false；另有模型span|不能用模型span反推业务工具已执行|
|Evidence|无完整可关联层级span|U|
|Analysis|模型调用不能自动归为Analysis层|U|
|Delivery|有同ID transport记录需联合journal解释|transport记录不证明用户成功收到done|

因此本包交付的是**真实但不完整的trace取证样例**，不是用户要求的完整成功追踪已经满足。缺失：入口载荷摘要、actor授权版本、完整span树、每层进出版本、同run终态、API原始响应、DOM/文件结果。该缺口是验收风险，不用合成数据填满。

### 6.2 已执行与未执行

|已执行项目|执行方式与结果|证据边界|
|---|---|---|
|进程/端口/公开HTTP/schema|前轮只读观察；API公开schema309操作匹配源码handler|不证明309操作业务验收通过；processes/listeners/http证据|
|MCP目录/ChangeJob读取|前轮成功读KB、PDF目录和job|不具备当前登录页面试检索POST或聊天的替代证明|
|SQLite和指定发布读取|只读/query_only；migration/schema及指定制品核对|未写业务状态、未重建索引|
|三条词法回放|同一PDF发布，2748chunks；20候选→8展示；目标主体原句可见|隔离调用检索/展示逻辑，非登录HTTP+DOM；retrieval-readonly-replay.json|
|SSE纯parser探针|正常start/done、空行控制通过；纯注释、跨chunk注释失败|不发模型或HTTP；frontend-parser-probe.json|
|交互关系页面检查|36模块、44视图节点点击、109源码目标、上下游跳转、源码展开、浏览器回退通过|只证明文档页面工作；不是系统验收。后续按用户要求仅关注桌面端|

前轮统计为 12 个冻结场景，4 个有本地受控运行覆盖，前轮认证端到端为 0/12。本次补充 S01 的桌面词法样例，以及一条普通写作和一条匿名拒绝请求。S10 探针早于场景 manifest 冻结的偏差保留在原记录中。

|验收矩阵|普通对话|试检索|Office|上传/索引/发布|必须保存的检查点|
|---|---|---|---|---|---|
|正常|普通写作一条完成，见 §6.4|桌面词法原问一条完成，见 §6.0|未执行|仅读既有目录/状态，未新执行|同账号/版本/request→结果|
|越权/撤权|未执行|源码有guard，运行未执行|源码有owned/input校验，运行未执行|运行未执行|在入口与执行中撤权，确认无内容/文件泄露|
|超时|仅心跳parser隔离失败；真实静默未执行|历史超时线索；当前未执行|未执行|各阶段超时未执行|原始错误码、实际worker状态、取消确认|
|重复提交|未执行|无业务幂等；新审计请求|未执行|未执行|同key同载荷复用；异载荷冲突；不得重复副作用|
|刷新恢复|未执行|组件重新读索引，运行未执行|未执行|未执行|不重提原问；绑定相同run/revision，文件仍鉴权|
|版本切换|未执行|源码409检查，未运行切换|pin/publication校验未运行|CAS竞争未运行|变更前后版本明确，不能混用旧候选/新来源|
|任务失败|已有日志线索，非受控复验|provider/rerank失败未当前HTTP复验|未执行|未执行|failed/limited/cancelling等状态和UI一致|
|索引失败|不适用于纯写作|坏制品拒绝源码，未故障注入|不适用于纯Office|未执行|旧active指针保留，失败job与制品可追溯|

### 6.3 已知问题：根因、影响、修复与回归

|问题|根因/定位状态|影响面|是否修复|可验收回归|
|---|---|---|---|---|
|SSE注释心跳误判|feed将comment-only块交parseBlock；跳注释后eventName为空抛错。源码+隔离证据|共享streamChat及owned run恢复观察；**不影响试检索JSON**|前轮确认缺陷；本轮未修复。当前正在服务实例是否另有修复仍需hash/加载核对|普通事件、空行、纯注释、跨块、CRLF、多注释；非法业务事件和done前EOF仍拒绝；再真实静默≥15秒链路|
|试检索原故障|历史排序/摘录问题有证。本次当前桌面词法原问已闭环，首条展示指向东华能源股份有限公司|已验证单个词法样例。混合模式与其它问题待实测|本次未修代码|固定账号/KB/release/hash，混合模式独立验收|
|长任务“完成”含义混淆|代码存在不同终态；没有同run证据确认是哪一处用户可见误判|附件、Office、报告、history、SSE|待验证，不把所有状态差异当bug|同run输入→工具→coverage→view→文件hash→下载→刷新恢复|

### 6.4 本次补证的 Gate 0、普通对话和权限反测

**Gate 0 未通过。** 实际监听 API PID 13516，启动命令为 `"E:\python3.12.8\python.exe" -m app.main --no-reload`，从进程当前目录字段读到 `E:\TraeWorkStation\enterprise-rag-v2\apps\api\`。JSON 含精确启动时间、Git HEAD 与分支、dirty diff 哈希、受审磁盘文件和配置哈希、同可执行文件新进程枚举的包版本、Vite 当前响应字节哈希、原始 `/health` 响应。候选本机 SQLite 的迁移版本是 `20261107_0061`，`journal_mode=delete`。库中模型激活 revision 9，网络策略 revision 224。当前生效开关、进程加载模块哈希、渲染器执行的资源字节及请求绑定的完整版本尚未证明。[运行身份清单](evidence/2026-11-13-runtime-identity.json)

**普通对话成功，心跳待验。** 在 Electron 新建空白对话，发送“请写一段约六百字的原创短文，题目是《雨后散步》。只写日常想象，不查询资料，不调用工具。”。北京时间 10:23:59.046 提交 `POST /api/chat`，HTTP 200。以下数据来自同一条流及同 ID 服务端记录。

|检查|实测|
|---|---|
|身份|request_id 与 trace_id 均为 `5e2bca32-101c-4711-bd66-7d0b3d29bfb3`，runtime release 为 `rel-20260721-073257`|
|SSE 与页面|111 个 Fetch 分块，412 个 `answer_delta`，0 个 `error`，最后一个业务事件为 `done`，记录耗时 46,595 ms。DOM 中有完整短文，响应正文的分块字节和页面 HTML 一起保留|
|引用|收到 citations 事件，条目为空。该请求为原创写作，服务端日志标记 `DIRECT_ANSWER_NO_TOOLS`、未执行检索。试检索样例的引用与来源映射另见 §6.0|
|耗时|服务端 `chat.query_routing` 2,297 ms，`operation.analysis` 8,828 ms，`chat.answer` 9,140 ms。执行和证据无独立可用耗时，交付有零耗时标记点，不能以其表示交付总耗时。嵌套 span 不相加|
|心跳|最长浏览器分块间隔 12.759 秒，未收到 `: keep-alive`。端到端 46 秒并不构成 15 秒无数据证据。≥15 秒静默后继续至 done 的验收仍待执行|

[带时间戳的原始 SSE 分块、HTTP 请求体和可见头、服务端同 ID 日志、最终 DOM](evidence/2026-11-13-desktop-chat.json) · [拼接后的原始 SSE 正文](evidence/2026-11-13-desktop-chat.sse)

复现时在同一桌面登录会话新建空白对话，在提交前对 `POST /api/chat` 启动 Network 采集或克隆 Fetch 响应流，保留每次读取的原字节及时间。待页面结束后保存消息区 DOM，按响应 `start.request_id` 查找 `logs/query_log/queries.jsonl` 和 `spans.jsonl`。本次用 Fetch 读取，分块时间是渲染器读取时间。头部仅保留可见字段且省略会话凭据。未执行断流刷新变体。

|权限请求|预期|实际与证据|
|---|---|---|
|无会话 `GET /api/knowledge-bases/pdf/retrieval-preview`|401|HTTP 401，`{"detail":"authentication required"}`。响应无请求 ID，未能关联审计。[复现命令和原始响应](evidence/2026-11-13-anonymous-preview.json)|
|A 访问 B 的 KB、文档、run、artifact|403/404|待 A/B 测试会话及隔离对象|
|执行中或下载前撤权|不交付结果或拒绝下载|待授权可撤销的测试资源|
|访问旧 release、旧索引和历史引用|以当前权限判断|待隔离的历史版本和授权变更样例|
|过期会话、错误角色|记录实际 HTTP 状态及审计|待测试会话或受控过期条件|
|MCP Key 请求目录、ChangeJob 和范围外接口|允许范围内读取，越界拒绝|待受控测试 Key 与目标接口清单|

Office kill/restart、取消和超时、发布/回滚、数据库写锁与恢复、Oracle 写入拒绝、outbox 故障注入均留第二轮。执行前需确定可中断的测试环境、测试对象和实际验收阈值。

## 7. 差距清单

状态“已实现”只说明对应机制有证据；“待修”需已证缺陷；“待验证”包括信息不足。以下建议均为验收检查点，不引入新的理想架构。

|编号|问题|证据|影响|严重级别|可验收检查点|状态|
|---|---|---|---|---|---|---|
|G01|纯注释心跳被拒绝|parser探针、F-FE-11|聊天可中断，后台不必停止|高|共享parser注释回归通过且非法业务事件仍拒绝；真实静默流收到done|待修（当前实例版本另核）|
|G02|运行加载字节无法绑定审计源码|processes/HTTP/source-drift|旧成功不能代表现在|高|记录当前PID/启动命令、加载版本/源码hash、配置版本及同请求关联|待验证|
|G03|当前试检索API→DOM证据缺口|回放与scenarios|不能确定原故障现状|高|同账号词法/混合两次，发布不变，返回片段与DOM逐项一致|待验证|
|G04|权限撤销/下载IDOR无受控运行证据|guard/owned_run源码|隔离有效性尚不能签收|高|两账号交换KB/doc/run/artifact ID均拒绝；执行中撤权不交付|待验证|
|G05|Office done不等于后台成功|office_skill_chat:435与managed状态机|错误理解“已完成”|高|done后queued/running仍显示执行中；仅succeeded且下载复查通过才可取文件|已实现语义；UI运行待验证|
|G06|上传成功不激活索引|ChangeStore、Release CAS|可能把目录成功当查询可用|高|构建失败时active不变；CAS成功后新查询绑定新release|已实现机制；运行待验证|
|G07|真实trace缺层耗时/终端结果，时间语义未闭合|6.1同ID原记录|无法归因或可靠估算延迟|高|解释ts语义并保存同request完整span/journal/API/UI；不混加嵌套耗时|待验证|
|G08|多用户Web部署形态未证|回环端口与Electron加载|部署验收范围不明确|高（若目标含远程多用户）|提供实际入口/进程/代理/TLS及并发会话证据；若仅本机则明确签收范围|待验证|
|G09|业务DB只读账号权限未证|Oracle只读事务源码|应用限制不等于DB最小权限|高|只读导出实际角色/对象权限；受控写语句被DB与执行器拒绝，参数和行字段结果符合规则|待验证|
|G10|独立逐文档ACL语义未确认|ResourceType无DOCUMENT，但存在document_ids guard|易把范围过滤夸大为完整ACL|中/高，取决验收合同|明确是否要求逐文档独立授权；按批准语义验证旧索引与引用权限，不增设假ACL|待验证|
|G11|单机锁、SQLite容量和恢复未压测|RLock/进程锁、busy_timeout=5000|并发/进程失败行为未知|高（多实例）|按批准并发量验证幂等、锁等待、唯一副作用和恢复；保留冲突/超时记录|待验证|
|G12|outbox派送、死信/失败处置未闭环|事务enqueue与drain源码|持久成功可能尚未送达|中|记录一次派送失败→重试/处置→最终状态；DB提交与外部收到分别判定|待验证|
|G13|长期任务总体预算与取消清理未实测|bounded deadline=None；Office cancelling|运行成本/实际停止时点未知|中/高|同run记录总耗时、模型次数、取消确认与子进程停止，不把abort当停机|待验证|
|G14|全部表writer/QPS与配置有效值未确认|95 ORM/96表、配置安全投影|存储容量与生效开关无法完全验收|中|按实际关键写入链补writer与锁；导出脱敏有效配置和进程版本，不重新设计存储|待验证|

本轮最多保留三个后续工作包：**① G01共享SSE合同修复及回归；② G02/G03/G07当前实例与试检索trace闭环；③ G04～G06及相关长任务的权限、内容、文件、发布与恢复同run验收。** 多用户部署、DB权限、容量和完整配置属于对应工作包的验收前提/缺失材料，不自动授权重构、安装基础设施、上线或改数据库。

## 附录A. SQLite逐表清单

下表由已保存的实际schema与ORM登记交叉生成。已确认声明位置不等于已读完所有CRUD。未定位写入方或未测频率的格子直接标待确认；不能因为表名像某功能就编造其访问频率。

|表名|用途 / 已知字段|写入方与读取方|读写频率|并发/锁|迁移与声明定位|
|---|---|---|---|---|---|
|`alembic_version`|数据库迁移revision|Alembic写；启动版本检查读|迁移时写；启动/诊断读|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[迁移版本检查](../../../apps/api/app/infrastructure/persistence/db.py#L20)|
|`analysis_shadow_comparisons`|用途待逐表确认；字段：comparison_id, request_id, trace_id, agent_run_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[AnalysisShadowComparisonHistoryRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2321)|
|`analysis_shadow_reviews`|用途待逐表确认；字段：review_id, comparison_id, revision, judgement|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[AnalysisShadowReviewHistoryRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2337)|
|`approved_mappings`|用途待逐表确认；字段：parser_family, signature_hash, mapping_id, candidate_json|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ApprovedMappingRow](../../../apps/api/app/infrastructure/persistence/tables.py#L37)|
|`auth_sessions`|用途待逐表确认；字段：session_id, token_hash, user_id, created_at|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[AuthSessionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L948)|
|`authorization_state`|用途待逐表确认；字段：state_id, revision, updated_at, updated_by|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[AuthorizationStateRow](../../../apps/api/app/infrastructure/persistence/tables.py#L548)|
|`bad_cases`|用途待逐表确认；字段：case_id, status, query, label|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[BadCaseRow](../../../apps/api/app/infrastructure/persistence/tables.py#L193)|
|`chat_attachment_catalog`|用途待逐表确认；字段：attachment_ref, actor_id, source_session_id, file_name|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ChatAttachmentCatalogRow](../../../apps/api/app/infrastructure/persistence/tables.py#L248)|
|`chat_attachment_job_events`|用途待逐表确认；字段：event_id, job_id, from_status, to_status|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ChatAttachmentJobEventRow](../../../apps/api/app/infrastructure/persistence/tables.py#L354)|
|`chat_attachment_jobs`|附件解析任务状态|ChatAttachmentJobService；F-CA-08|上传/解析写、get_job读可恢复过期；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ChatAttachmentJobRow](../../../apps/api/app/infrastructure/persistence/tables.py#L289)|
|`chat_messages`|服务器消息历史|会话消息存储/历史包装；F-FE-05/20|按回合持久化/恢复读取；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[MessageRow](../../../apps/api/app/infrastructure/persistence/tables.py#L369)|
|`chat_sessions`|会话身份与revision|会话/记忆服务；F-FE-02～07|按会话/回合；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[SessionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L226)|
|`data_query_rule_audit`|用途待逐表确认；字段：audit_id, rule_id, actor_id, reason|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DataQueryRuleAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2931)|
|`data_query_rule_states`|用途待逐表确认；字段：rule_id, definition_hash, enabled, revision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DataQueryRuleStateRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2919)|
|`dataset_versions`|用途待逐表确认；字段：version_id, dataset_id, content_sha256, path|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DatasetVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2277)|
|`department_membership_audit`|用途待逐表确认；字段：audit_id, entity_type, entity_id, action|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DepartmentMembershipAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L694)|
|`departments`|用途待逐表确认；字段：department_id, department_code, display_name, status|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DepartmentRow](../../../apps/api/app/infrastructure/persistence/tables.py#L568)|
|`document_revisions`|不可变原件revision|ChangeStore；F-RD-05|按变更写；构建/原文读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[DocumentRevisionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1702)|
|`egress_grants`|用途待逐表确认；字段：grant_id, workspace_id, data_profile_version, source_kind|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EgressGrantRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2816)|
|`entity_registry_association_drafts`|用途待逐表确认；字段：association_id, revision, definition_json, updated_at|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EntityRegistryAssociationDraftRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1617)|
|`entity_registry_audit`|用途待逐表确认；字段：audit_id, action, actor_id, entity_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EntityRegistryAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1667)|
|`entity_registry_drafts`|用途待逐表确认；字段：entity_id, revision, enabled, draft_json|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EntityRegistryDraftRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1604)|
|`entity_registry_releases`|用途待逐表确认；字段：release_id, release_version, content_sha256, entity_content_version|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EntityRegistryReleaseRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1628)|
|`entity_registry_runtime_pointer`|用途待逐表确认；字段：pointer_id, active_release_id, active_release_version, entity_content_version|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EntityRegistryRuntimePointerRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1648)|
|`evidence_packs`|用途待逐表确认；字段：request_id, release_id, kb_id, standalone_query|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[EvidenceRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1408)|
|`execution_evidence_comparisons`|用途待逐表确认；字段：comparison_id, request_id, trace_id, agent_run_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ExecutionEvidenceComparisonHistoryRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2300)|
|`experiment_runs`|用途待逐表确认；字段：run_id, created_at, payload_json|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ExperimentRunHistoryRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2292)|
|`goal_continuation_audit`|用途待逐表确认；字段：audit_id, checkpoint_id, actor_id, outcome|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[GoalContinuationAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1572)|
|`goal_continuation_checkpoints`|用途待逐表确认；字段：checkpoint_id, original_request_id, route_plan_id, actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[GoalContinuationCheckpointRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1554)|
|`goal_report_artifact_records`|goal报告产物|GoalReportArtifactService；F-CA-20|生成写/读取检查；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[GoalReportArtifactRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1018)|
|`historical_analysis_artifacts`|用途待逐表确认；字段：analysis_output_id, revision, organization_id, owner_actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[HistoricalAnalysisArtifactRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1120)|
|`index_versions`|索引版本登记|候选索引构建/固定制品读取；F-RD-07|构建写/检索读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[IndexVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1819)|
|`ingest_logs`|用途待逐表确认；字段：id, job_id, ts, stage|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[IngestLogRow](../../../apps/api/app/infrastructure/persistence/tables.py#L156)|
|`ingestion_jobs`|用途待逐表确认；字段：job_id, kb_id, file_id, file_name|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[IngestionJobRow](../../../apps/api/app/infrastructure/persistence/tables.py#L136)|
|`knowledge_base_access_grants`|用途待逐表确认；字段：grant_id, subject_type, subject_id, knowledge_base_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseAccessGrantRow](../../../apps/api/app/infrastructure/persistence/tables.py#L726)|
|`knowledge_base_activation_events`|发布激活事件|activate_release_cas；F-RD-10|激活事务写；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseActivationEventRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2214)|
|`knowledge_base_change_jobs`|文档变更job、attempt与结果|ChangeService/ChangeStore；F-RD-04/05|按变更与目录查询；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseChangeJobRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2137)|
|`knowledge_base_content_manifest_items`|候选内容文档清单|ChangeStore；F-RD-05|按变更写；构建读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseContentManifestItemRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1772)|
|`knowledge_base_content_versions`|候选内容版本|ChangeStore；F-RD-05|按变更写；发布读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseContentVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1740)|
|`knowledge_base_documents`|知识库文档及状态|ChangeStore；F-RD-05|按变更/读取复核；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseDocumentRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1681)|
|`knowledge_base_profile_drafts`|用途待逐表确认；字段：kb_id, profile_draft_id, schema_version, name|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseProfileDraftRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1912)|
|`knowledge_base_profile_index_members`|用途待逐表确认；字段：profile_index_version_id, kb_id, profile_version_id, ordinal|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseProfileIndexMemberRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1992)|
|`knowledge_base_profile_index_versions`|用途待逐表确认；字段：profile_index_version_id, schema_version, version, status|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseProfileIndexVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1962)|
|`knowledge_base_profile_versions`|用途待逐表确认；字段：kb_id, profile_version_id, schema_version, version|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseProfileVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1935)|
|`knowledge_base_releases`|知识库release身份与绑定|ReleaseService/Store；F-RD-09/10|发布写/查询读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseReleaseRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2024)|
|`knowledge_base_schema_repairs`|用途待逐表确认；字段：repair_key|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseSchemaRepairRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2267)|
|`knowledge_base_table_fact_index_versions`|用途待逐表确认；字段：kb_id, table_fact_index_version_id, schema_version, content_version_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseTableFactIndexVersionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1870)|
|`knowledge_bases`|KB状态与active release指针|Registry/ReleaseStore；F-RD-09/10|管理写、查询snapshot读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[KnowledgeBaseRow](../../../apps/api/app/infrastructure/persistence/tables.py#L84)|
|`managed_skill_grants`|用途待逐表确认；字段：skill_id, grant_id, payload|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ManagedSkillGrantRow](../../../apps/api/app/infrastructure/persistence/managed_skill_tables.py#L51)|
|`managed_skill_package_files`|用途待逐表确认；字段：skill_id, version_revision, path, content|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ManagedSkillPackageFileRow](../../../apps/api/app/infrastructure/persistence/managed_skill_tables.py#L37)|
|`managed_skill_runs`|受管Office运行记录|ManagedSkillRunService / SqliteManagedSkillStore|状态变更写、页面2秒轮询；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ManagedSkillRunRow](../../../apps/api/app/infrastructure/persistence/managed_skill_tables.py#L58)|
|`managed_skill_versions`|用途待逐表确认；字段：skill_id, version_revision, content_hash, state_revision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ManagedSkillVersionRow](../../../apps/api/app/infrastructure/persistence/managed_skill_tables.py#L27)|
|`managed_skills`|用途待逐表确认；字段：skill_id, revision, payload|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ManagedSkillRow](../../../apps/api/app/infrastructure/persistence/managed_skill_tables.py#L20)|
|`message_feedback`|用途待逐表确认；字段：feedback_id, actor_id, message_id, case_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[MessageFeedbackRow](../../../apps/api/app/infrastructure/persistence/tables.py#L205)|
|`model_access_audit`|用途待逐表确认；字段：audit_id, workspace_id, data_profile_id, actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ModelAccessAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2744)|
|`model_access_credentials`|用途待逐表确认；字段：credential_ref, workspace_id, data_profile_id, connection_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ModelAccessCredentialRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2728)|
|`model_access_observations`|用途待逐表确认；字段：workspace_id, data_profile_id, kind, observation_key|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ModelAccessObservationRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2761)|
|`model_access_releases`|用途待逐表确认；字段：release_id, workspace_id, data_profile_id, payload|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ModelAccessReleaseRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2718)|
|`model_access_workspaces`|用途待逐表确认；字段：workspace_id, data_profile_id, draft_revision, draft_payload|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ModelAccessWorkspaceRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2707)|
|`network_policy_audit`|用途待逐表确认；字段：event_id, workspace_id, data_profile_version, actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[NetworkPolicyAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2856)|
|`network_policy_state`|用途待逐表确认；字段：workspace_id, data_profile_version, revision, network_cutover_at|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[NetworkPolicyStateRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2784)|
|`network_turn_admissions`|用途待逐表确认；字段：workspace_id, data_profile_version, request_id, source_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[NetworkTurnAdmissionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2842)|
|`notification_receipts`|用途待逐表确认；字段：actor_id, notification_id, read_at|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[NotificationReceiptRow](../../../apps/api/app/infrastructure/persistence/notification_store.py#L27)|
|`observability_outbox`|持久化待派送事件|发布事务/观测sink；drain读取|按事件写/派送；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[OutboxRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1390)|
|`pending_original_goal_context_audit`|用途待逐表确认；字段：audit_id, pending_state_id, actor_id, outcome|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[PendingOriginalGoalContextAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1584)|
|`pending_original_goal_contexts`|用途待逐表确认；字段：context_id, initial_pending_state_id, original_request_id, route_plan_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[PendingOriginalGoalContextRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1523)|
|`pending_reviews`|用途待逐表确认；字段：signature_hash, parser_family, table_id, decision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[PendingReviewRow](../../../apps/api/app/infrastructure/persistence/tables.py#L51)|
|`pending_route_states`|用途待逐表确认；字段：pending_state_id, actor_id, conversation_session_id, route_plan_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[PendingRouteStateRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1502)|
|`private_server_citation_catalogs`|用途待逐表确认；字段：catalog_id, schema_version, evidence_bundle_id, evidence_bundle_revision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[PrivateServerCitationCatalogRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1427)|
|`release_business_date_reviews`|用途待逐表确认；字段：kb_id, release_id, schema_version, release_manifest_hash|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReleaseBusinessDateReviewRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2116)|
|`report_control_audit_events`|用途待逐表确认；字段：audit_event_id, organization_id, actor_id, action|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportControlAuditEventRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1314)|
|`report_definition_revisions`|用途待逐表确认；字段：definition_id, revision, organization_id, status|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportDefinitionRevisionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1175)|
|`report_delivery_records`|用途待逐表确认；字段：delivery_record_id, revision, run_id, recipient_actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportDeliveryRecordRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1282)|
|`report_export_artifacts`|报告导出产物身份|报告导出服务；F-CA-21|导出写/下载读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ExportArtifactRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1344)|
|`report_jobs`|用途待逐表确认；字段：job_id, report_request_json, status, report_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportJobRow](../../../apps/api/app/infrastructure/persistence/tables.py#L967)|
|`report_recipient_revisions`|用途待逐表确认；字段：recipient_revision_id, revision, organization_id, payload_json|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportRecipientRevisionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1196)|
|`report_runs`|用途待逐表确认；字段：run_id, row_version, schedule_id, schedule_revision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportRunRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1245)|
|`report_schedule_revisions`|用途待逐表确认；字段：schedule_id, revision, organization_id, owner_actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportScheduleRevisionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1210)|
|`report_snapshot_v4_records`|用途待逐表确认；字段：report_snapshot_id, revision, series_key, idempotency_key|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportSnapshotV4Row](../../../apps/api/app/infrastructure/persistence/tables.py#L1066)|
|`report_snapshot_v4_request_links`|用途待逐表确认；字段：request_id, actor_id, report_snapshot_id, report_snapshot_revision|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportSnapshotV4RequestLinkRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1146)|
|`report_snapshots`|用途待逐表确认；字段：report_id, report_type, period_type, period_start|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ReportSnapshotRow](../../../apps/api/app/infrastructure/persistence/tables.py#L981)|
|`resource_grant_audit`|用途待逐表确认；字段：audit_id, grant_id, actor_user_id, subject_type|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[ResourceGrantAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L829)|
|`restricted_replay_access_audit`|用途待逐表确认；字段：audit_id, snapshot_ref, actor_id, purpose|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[RestrictedReplayAccessAuditRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1488)|
|`restricted_replay_snapshots`|用途待逐表确认；字段：snapshot_ref, request_id, trace_id, actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[RestrictedReplaySnapshotRow](../../../apps/api/app/infrastructure/persistence/tables.py#L1467)|
|`role_capabilities`|用途待逐表确认；字段：role_id, capability_key, assigned_at, assigned_by|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[RoleCapabilityRow](../../../apps/api/app/infrastructure/persistence/tables.py#L487)|
|`roles`|用途待逐表确认；字段：role_id, role_key, name, description|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[RoleRow](../../../apps/api/app/infrastructure/persistence/tables.py#L447)|
|`session_network_binding_revisions`|用途待逐表确认；字段：session_id, revision, workspace_id, data_profile_version|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[SessionNetworkBindingRevisionRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2805)|
|`session_network_bindings`|用途待逐表确认；字段：session_id, workspace_id, data_profile_version, actor_id|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[SessionNetworkBindingRow](../../../apps/api/app/infrastructure/persistence/tables.py#L2793)|
|`system_announcements`|用途待逐表确认；字段：id, publication_key, kind, title|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[AnnouncementRow](../../../apps/api/app/infrastructure/persistence/notification_store.py#L15)|
|`table_facts`|表事实索引|摄入构建/检索；F-RD-07/08|构建写/检索读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[TableFactRow](../../../apps/api/app/infrastructure/persistence/tables.py#L66)|
|`user_activity_log`|用途待逐表确认；字段：activity_id, user_id, username, action|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[UserActivityRow](../../../apps/api/app/infrastructure/persistence/tables.py#L910)|
|`user_department_memberships`|用途待逐表确认；字段：membership_id, user_id, department_id, is_primary|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[UserDepartmentMembershipRow](../../../apps/api/app/infrastructure/persistence/tables.py#L614)|
|`user_preferences`|用途待逐表确认；字段：user_id, default_kb_id, page_size, streaming_output|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[UserPreferenceRow](../../../apps/api/app/infrastructure/persistence/tables.py#L934)|
|`user_role_assignments`|用途待逐表确认；字段：assignment_id, user_id, role_id, valid_from|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[UserRoleAssignmentRow](../../../apps/api/app/infrastructure/persistence/tables.py#L509)|
|`users`|用途待逐表确认；字段：user_id, username, display_name, email|待逐表确认，不从类名推断全部CRUD|待测|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[UserRow](../../../apps/api/app/infrastructure/persistence/tables.py#L406)|
|`vector_records`|检索索引记录|索引构建；SqliteVectorStore读取|构建写/检索读；实测速率U|公共设置见5.3；具体事务锁/争用U|Alembic；单表revision映射U；[VectorRecordRow](../../../apps/api/app/infrastructure/persistence/tables.py#L172)|

## 附录B. 功能开关清单

从当前`FeatureFlags`源码做AST静态提取，不实例化Settings、不读取密钥。`.env`列来自2026-11-12已保存的安全投影，**不是2026-11-13实际进程值**；YAML为审计镜像。没有投影记录记为“未登记”，不能等同false。每项源码链接定位实际字段。

共 152 个FeatureFlags字段（不是全部Settings字段）。

|环境键 / 字段源码|类型|源码默认表达式|2026-11-12 .env投影|当前进程值|
|---|---|---|---|---|
|[FF_V2_CHAT_API](../../../apps/api/app/core/config.py#L38)|bool|`False`|true|未验证|
|[FF_V2_BOUNDED_CHAT_AGENT_V1](../../../apps/api/app/core/config.py#L39)|bool|`False`|true|未验证|
|[FF_V2_BOUNDED_GOAL_SELECTION_V1](../../../apps/api/app/core/config.py#L40)|bool|`False`|false|未验证|
|[FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1](../../../apps/api/app/core/config.py#L42)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_CONTENT_TOPIC_MATCH_V1](../../../apps/api/app/core/config.py#L43)|bool|`False`|true|未验证|
|[FF_V2_SUBJECT_CLARIFICATION_V1](../../../apps/api/app/core/config.py#L44)|bool|`False`|true|未验证|
|[FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1](../../../apps/api/app/core/config.py#L45)|bool|`False`|true|未验证|
|[FF_V2_GOAL_ANALYSIS_QUALITY_V1](../../../apps/api/app/core/config.py#L46)|bool|`False`|true|未验证|
|[FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1](../../../apps/api/app/core/config.py#L47)|bool|`False`|true|未验证|
|[FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1](../../../apps/api/app/core/config.py#L48)|bool|`False`|true|未验证|
|[FF_V2_MCP_READONLY_V1](../../../apps/api/app/core/config.py#L51)|bool|`False`|true|未验证|
|[FF_V2_MCP_DOCUMENT_OPERATIONS_V1](../../../apps/api/app/core/config.py#L53)|bool|`False`|true|未验证|
|[FF_V2_MODEL_ACCESS_V1](../../../apps/api/app/core/config.py#L55)|bool|`False`|true|未验证|
|[FF_V2_MODEL_ENVIRONMENT_SYNC_V1](../../../apps/api/app/core/config.py#L57)|bool|`False`|false|未验证|
|[FF_V2_NETWORK_MODES_V1](../../../apps/api/app/core/config.py#L58)|bool|`False`|true|未验证|
|[FF_V2_ATTACHMENT_MODEL_PREAUTH_V1](../../../apps/api/app/core/config.py#L60)|bool|`False`|true|未验证|
|[FF_V2_CONVERSATION_MODEL_SELECTION](../../../apps/api/app/core/config.py#L63)|bool|`False`|true|未验证|
|[FF_V2_WEB_SEARCH_V1](../../../apps/api/app/core/config.py#L64)|bool|`False`|true|未验证|
|[FF_V2_CONVERSATION_TITLE_GENERATION_V1](../../../apps/api/app/core/config.py#L68)|bool|`False`|true|未验证|
|[FF_V2_CHAT_ATTACHMENTS_V1](../../../apps/api/app/core/config.py#L72)|bool|`False`|true|未验证|
|[FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS](../../../apps/api/app/core/config.py#L76)|bool|`False`|true|未验证|
|[FF_V2_CHAT_ATTACHMENT_CATALOG](../../../apps/api/app/core/config.py#L78)|bool|`False`|true|未验证|
|[FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1](../../../apps/api/app/core/config.py#L83)|bool|`False`|true|未验证|
|[FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1](../../../apps/api/app/core/config.py#L85)|bool|`False`|true|未验证|
|[FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1](../../../apps/api/app/core/config.py#L86)|bool|`False`|true|未验证|
|[FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1](../../../apps/api/app/core/config.py#L90)|bool|`False`|true|未验证|
|[FF_V2_CONTEXT](../../../apps/api/app/core/config.py#L91)|bool|`False`|true|未验证|
|[FF_V2_SHARED_CONTEXT_TOOL](../../../apps/api/app/core/config.py#L94)|bool|`False`|true|未验证|
|[FF_V2_CONVERSATION_MEMORY_ACTIONS](../../../apps/api/app/core/config.py#L98)|bool|`False`|true|未验证|
|[FF_V2_SERVER_SESSION_MEMORY](../../../apps/api/app/core/config.py#L101)|bool|`False`|true|未验证|
|[FF_V2_CONTEXT_BUDGET_ASSEMBLY](../../../apps/api/app/core/config.py#L105)|bool|`False`|true|未验证|
|[FF_V2_AGENT_RUN_PLANNER](../../../apps/api/app/core/config.py#L108)|bool|`False`|true|未验证|
|[FF_V2_EXECUTOR](../../../apps/api/app/core/config.py#L111)|bool|`False`|true|未验证|
|[FF_V2_EVIDENCE_BUNDLE](../../../apps/api/app/core/config.py#L114)|bool|`False`|true|未验证|
|[FF_V2_EVIDENCE_JUDGE](../../../apps/api/app/core/config.py#L116)|bool|`False`|true|未验证|
|[FF_V2_VERIFIED_SNAPSHOT](../../../apps/api/app/core/config.py#L118)|bool|`False`|true|未验证|
|[FF_V2_AGENT_RUN_DELIVERY](../../../apps/api/app/core/config.py#L120)|bool|`False`|true|未验证|
|[FF_V2_TABLE_FACTS](../../../apps/api/app/core/config.py#L121)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE](../../../apps/api/app/core/config.py#L125)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_BASE_PROFILE_AUTODRAFT](../../../apps/api/app/core/config.py#L129)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING](../../../apps/api/app/core/config.py#L133)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_BASE_READ_VIEW](../../../apps/api/app/core/config.py#L137)|bool|`False`|true|未验证|
|[FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ](../../../apps/api/app/core/config.py#L141)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1](../../../apps/api/app/core/config.py#L144)|bool|`False`|true|未验证|
|[FF_V2_IDENTIFIER_HYBRID_RETRIEVAL](../../../apps/api/app/core/config.py#L147)|bool|`False`|true|未验证|
|[FF_V2_MARKDOWN_STRUCTURAL_INGESTION](../../../apps/api/app/core/config.py#L151)|bool|`False`|true|未验证|
|[FF_V2_ENHANCED_XLSX_NORMALIZATION](../../../apps/api/app/core/config.py#L155)|bool|`False`|true|未验证|
|[FF_V2_PDF_LAYOUT_NOISE_FILTER](../../../apps/api/app/core/config.py#L159)|bool|`False`|true|未验证|
|[FF_V2_GLM_OCR_INGESTION](../../../apps/api/app/core/config.py#L163)|bool|`False`|true|未验证|
|[FF_V2_DB](../../../apps/api/app/core/config.py#L164)|bool|`False`|true|未验证|
|[FF_V2_SALES_LOGISTICS_ANALYTICS_V1](../../../apps/api/app/core/config.py#L169)|bool|`False`|true|未验证|
|[FF_V2_CONTROLLED_DATA_API_V1](../../../apps/api/app/core/config.py#L171)|bool|`False`|true|未验证|
|[FF_V2_CONTROLLED_LOGISTICS_DATA_V1](../../../apps/api/app/core/config.py#L173)|bool|`False`|true|未验证|
|[FF_V2_LF_ORDER_SHIPMENT_DETAIL_V1](../../../apps/api/app/core/config.py#L174)|bool|`False`|true|未验证|
|[FF_V2_LF_ORDER_GRADE_DETAIL_V1](../../../apps/api/app/core/config.py#L175)|bool|`False`|true|未验证|
|[FF_V2_PRODUCT_LINKAGE_V1](../../../apps/api/app/core/config.py#L176)|bool|`False`|true|未验证|
|[FF_V2_ATTACHMENT_SHIPMENT_CONTINUATION_V1](../../../apps/api/app/core/config.py#L177)|bool|`False`|true|未验证|
|[FF_V2_FOREIGN_TRADE_DASHBOARD_V1](../../../apps/api/app/core/config.py#L178)|bool|`False`|true|未验证|
|[FF_V2_SALES_BI_SUMMARY_V1](../../../apps/api/app/core/config.py#L180)|bool|`False`|true|未验证|
|[FF_V2_ANALYSIS_DELIVERY_COMPOSITION_V1](../../../apps/api/app/core/config.py#L182)|bool|`False`|true|未验证|
|[FF_V2_ANALYTICS_EXPLANATION_V1](../../../apps/api/app/core/config.py#L183)|bool|`False`|true|未验证|
|[FF_V2_ANALYTICS_SUMMARY_EGRESS_V1](../../../apps/api/app/core/config.py#L184)|bool|`False`|false|未验证|
|[FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1](../../../apps/api/app/core/config.py#L186)|bool|`False`|false|未验证|
|[FF_V2_BUSINESS_PLANNING_INPUTS_V1](../../../apps/api/app/core/config.py#L188)|bool|`False`|false|未验证|
|[FF_V2_DATA_QUERY_RULE_ACCESS_V1](../../../apps/api/app/core/config.py#L190)|bool|`False`|true|未验证|
|[FF_V2_ROLE_ARCHIVE_V1](../../../apps/api/app/core/config.py#L192)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_STANDARD_REPORTS_V1](../../../apps/api/app/core/config.py#L196)|bool|`False`|true|未验证|
|[FF_V2_SALES_REPORT_INTERACTION_V1](../../../apps/api/app/core/config.py#L198)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_LOGISTICS_REPORTS_V1](../../../apps/api/app/core/config.py#L202)|bool|`False`|false|未验证|
|[FF_V2_GOVERNED_REPORT_SCHEDULES_V1](../../../apps/api/app/core/config.py#L205)|bool|`False`|true|未验证|
|[FF_V2_TABLE_PRESENTATION_V1](../../../apps/api/app/core/config.py#L208)|bool|`False`|true|未验证|
|[FF_V2_DRIVER_WAYBILL_LOOKUP_V1](../../../apps/api/app/core/config.py#L211)|bool|`False`|true|未验证|
|[FF_V2_COMPACT_DATE_RANGE_V1](../../../apps/api/app/core/config.py#L214)|bool|`False`|true|未验证|
|[FF_V2_RELATIVE_TIME_V1](../../../apps/api/app/core/config.py#L218)|bool|`False`|true|未验证|
|[FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1](../../../apps/api/app/core/config.py#L222)|bool|`False`|true|未验证|
|[FF_V2_OBSERVABILITY](../../../apps/api/app/core/config.py#L223)|bool|`False`|true|未验证|
|[FF_V2_OPERATION_RECORDING_REQUIRED_V1](../../../apps/api/app/core/config.py#L224)|bool|`False`|true|未验证|
|[FF_V2_MESSAGE_FEEDBACK_V1](../../../apps/api/app/core/config.py#L225)|bool|`False`|true|未验证|
|[FF_V2_NOTIFICATION_CENTER_V1](../../../apps/api/app/core/config.py#L226)|bool|`False`|true|未验证|
|[FF_V2_OPERATION_SNAPSHOT_EXPORT_V1](../../../apps/api/app/core/config.py#L227)|bool|`False`|true|未验证|
|[FF_V2_TRACE_LINEAGE](../../../apps/api/app/core/config.py#L232)|bool|`False`|true|未验证|
|[FF_V2_RESTRICTED_REPLAY](../../../apps/api/app/core/config.py#L235)|bool|`False`|true|未验证|
|[FF_V2_QUERY_ENVELOPE_V1](../../../apps/api/app/core/config.py#L239)|bool|`False`|true|未验证|
|[FF_V2_GOAL_ROUTING_V1](../../../apps/api/app/core/config.py#L242)|bool|`False`|true|未验证|
|[FF_V2_QUERY_UNDERSTANDING_BRAIN_V1](../../../apps/api/app/core/config.py#L246)|bool|`False`|true|未验证|
|[FF_V2_ENTITY_REGISTRY_V1](../../../apps/api/app/core/config.py#L250)|bool|`False`|true|未验证|
|[FF_V2_ENTITY_ASSOCIATIONS_V1](../../../apps/api/app/core/config.py#L251)|bool|`False`|false|未验证|
|[FF_V2_ENTITY_REGISTRY_SALES_CUSTOMER_BINDING_V1](../../../apps/api/app/core/config.py#L256)|bool|`False`|true|未验证|
|[FF_V2_UNIFIED_CHAT_INGRESS_V1](../../../apps/api/app/core/config.py#L260)|bool|`False`|true|未验证|
|[FF_V2_AUTHORIZED_SCOPE_GRANT](../../../apps/api/app/core/config.py#L263)|bool|`False`|true|未验证|
|[FF_V2_RESOURCE_AUTHORIZATION_V2](../../../apps/api/app/core/config.py#L267)|bool|`False`|true|未验证|
|[FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1](../../../apps/api/app/core/config.py#L270)|bool|`False`|true|未验证|
|[FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE](../../../apps/api/app/core/config.py#L275)|Literal['legacy', 'shadow', 'enforce']|`'legacy'`|enforce|未验证|
|[FF_V2_DYNAMIC_KB_SCOPE_CATALOG](../../../apps/api/app/core/config.py#L279)|bool|`False`|true|未验证|
|[FF_V2_AUTHORIZED_RESOURCE_ROUTING](../../../apps/api/app/core/config.py#L283)|bool|`False`|true|未验证|
|[FF_V2_GLOBAL_KB_RERANK_V1](../../../apps/api/app/core/config.py#L287)|bool|`False`|true|未验证|
|[FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1](../../../apps/api/app/core/config.py#L290)|bool|`False`|true|未验证|
|[FF_V2_RECORD_RANGE_LOOKUP_V1](../../../apps/api/app/core/config.py#L292)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1](../../../apps/api/app/core/config.py#L294)|bool|`False`|true|未验证|
|[FF_V2_SEMANTIC_TASK_CONTEXT_V1](../../../apps/api/app/core/config.py#L296)|bool|`False`|true|未验证|
|[FF_V2_PENDING_TASK_RECOVERY_V1](../../../apps/api/app/core/config.py#L298)|bool|`False`|true|未验证|
|[FF_V2_PENDING_ROUTE_STATE](../../../apps/api/app/core/config.py#L301)|bool|`False`|true|未验证|
|[FF_V2_ROUTE_PLAN_V1](../../../apps/api/app/core/config.py#L304)|bool|`False`|true|未验证|
|[FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1](../../../apps/api/app/core/config.py#L307)|bool|`False`|true|未验证|
|[FF_V2_GOAL_EXECUTION_RESOLUTION_V1](../../../apps/api/app/core/config.py#L309)|bool|`False`|true|未验证|
|[FF_V2_MULTI_GOAL_EXECUTION_V1](../../../apps/api/app/core/config.py#L312)|bool|`False`|true|未验证|
|[FF_V2_GOAL_EXECUTION_FEEDBACK_V1](../../../apps/api/app/core/config.py#L314)|bool|`False`|true|未验证|
|[FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1](../../../apps/api/app/core/config.py#L316)|bool|`False`|true|未验证|
|[FF_V2_GOAL_RESULT_BINDING_V1](../../../apps/api/app/core/config.py#L318)|bool|`False`|true|未验证|
|[FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1](../../../apps/api/app/core/config.py#L320)|bool|`False`|true|未验证|
|[FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1](../../../apps/api/app/core/config.py#L322)|bool|`False`|true|未验证|
|[FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1](../../../apps/api/app/core/config.py#L324)|bool|`False`|true|未验证|
|[FF_V2_KB_BUSINESS_DATE_REVIEW_V1](../../../apps/api/app/core/config.py#L327)|bool|`False`|true|未验证|
|[FF_V2_KB_DOCUMENT_TOPICS_V1](../../../apps/api/app/core/config.py#L330)|bool|`False`|true|未验证|
|[FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1](../../../apps/api/app/core/config.py#L333)|bool|`False`|true|未验证|
|[FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1](../../../apps/api/app/core/config.py#L337)|bool|`False`|true|未验证|
|[FF_V2_ANALYSIS_DIRECTIVE_V1](../../../apps/api/app/core/config.py#L341)|bool|`False`|true|未验证|
|[FF_V2_DELIVERY_VIEW_MODEL_V1](../../../apps/api/app/core/config.py#L345)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_REPORT_NARRATIVES_V1](../../../apps/api/app/core/config.py#L349)|bool|`False`|true|未验证|
|[FF_V2_DELIVERY_VIEW_SSE_V1](../../../apps/api/app/core/config.py#L353)|bool|`False`|true|未验证|
|[FF_V2_DELIVERY_INCREMENTAL_SSE_V1](../../../apps/api/app/core/config.py#L355)|bool|`False`|true|未验证|
|[FF_V2_VERIFIED_SECTION_SSE_V1](../../../apps/api/app/core/config.py#L356)|bool|`False`|true|未验证|
|[FF_V2_DOCUMENT_RAG_PRIMARY_V1](../../../apps/api/app/core/config.py#L363)|bool|`False`|true|未验证|
|[FF_V2_KNOWLEDGE_SEMANTIC_ANALYSIS_V1](../../../apps/api/app/core/config.py#L366)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_RECORD_LOOKUP_V1](../../../apps/api/app/core/config.py#L369)|bool|`False`|true|未验证|
|[FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1](../../../apps/api/app/core/config.py#L372)|bool|`False`|true|未验证|
|[FF_V2_UI](../../../apps/api/app/core/config.py#L373)|bool|`False`|true|未验证|
|[FF_V2_KB_RUNTIME_CONSOLE](../../../apps/api/app/core/config.py#L377)|bool|`False`|true|未验证|
|[FF_V2_KB_RETRIEVAL_PREVIEW_V1](../../../apps/api/app/core/config.py#L378)|bool|`False`|true|未验证|
|[FF_V2_KB_RETRIEVAL_PREVIEW_HYBRID_V1](../../../apps/api/app/core/config.py#L379)|bool|`False`|true|未验证|
|[FF_V2_SKILL_CATALOG_V1](../../../apps/api/app/core/config.py#L383)|bool|`False`|true|未验证|
|[FF_V2_MANAGED_SKILLS_V1](../../../apps/api/app/core/config.py#L385)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1](../../../apps/api/app/core/config.py#L386)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1](../../../apps/api/app/core/config.py#L387)|bool|`False`|true|未验证|
|[FF_V2_MANAGED_INSTRUCTION_SKILLS_V1](../../../apps/api/app/core/config.py#L388)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_SKILL_EXECUTION_V1](../../../apps/api/app/core/config.py#L390)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_TABLE_PROCESSING_V1](../../../apps/api/app/core/config.py#L392)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_WORKBOOK_COPY_V1](../../../apps/api/app/core/config.py#L393)|bool|`False`|true|未验证|
|[FF_V2_OFFICE_STRUCTURED_MEETING_V1](../../../apps/api/app/core/config.py#L394)|bool|`False`|true|未验证|
|[FF_V2_CHAT_SKILL_SHORTCUTS_V1](../../../apps/api/app/core/config.py#L397)|bool|`False`|true|未验证|
|[FF_V2_SKILL_PACKAGE_INGRESS_V1](../../../apps/api/app/core/config.py#L399)|bool|`False`|false|未验证|
|[FF_V2_AIHOT_READ_V1](../../../apps/api/app/core/config.py#L401)|bool|`False`|false|未验证|
|[FF_V2_SKILL_FIXED_E0_COMPILATION_V1](../../../apps/api/app/core/config.py#L405)|bool|`False`|true|未验证|
|[FF_V2_SKILL_RESOLVER_SHADOW_V1](../../../apps/api/app/core/config.py#L409)|bool|`False`|false|未验证|
|[FF_V2_SKILL_FIXED_E0_PRIMARY_V1](../../../apps/api/app/core/config.py#L413)|bool|`False`|true|未验证|
|[FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1](../../../apps/api/app/core/config.py#L417)|bool|`False`|true|未验证|
|[FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1](../../../apps/api/app/core/config.py#L420)|bool|`False`|true|未验证|
|[FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1](../../../apps/api/app/core/config.py#L423)|bool|`False`|true|未验证|
|[FF_V2_TASK_PROGRESS_VIEW_V1](../../../apps/api/app/core/config.py#L426)|bool|`False`|true|未验证|
|[FF_V2_EXECUTION_LANGGRAPH_V1](../../../apps/api/app/core/config.py#L429)|bool|`False`|true|未验证|
|[FF_V2_EXECUTION_PROGRESS_SSE_V1](../../../apps/api/app/core/config.py#L431)|bool|`False`|true|未验证|
|[FF_V2_REPORT_PDF](../../../apps/api/app/core/config.py#L432)|bool|`False`|true|未验证|

## 附录C. 同ID日志原值与补读证据

[完整安全投影JSON](2026-11-13-acceptance-trace-sample.json)。下表原样使用记录duration_ms，不把零耗时事件当全链路无耗时。

|原始行|span name|start UTC|end UTC|duration_ms|status|
|---|---|---|---|---|---|
|18019|operation.started|2026-11-12T15:27:39.968673+00:00|2026-11-12T15:27:39.968673+00:00|0|ok|
|18020|model.provider_call|2026-11-12T15:27:39.968673+00:00|2026-11-12T15:27:41.484049+00:00|1516|ok|
|18021|operation.started|2026-11-12T15:27:42.263836+00:00|2026-11-12T15:27:42.263836+00:00|0|ok|
|18022|model.provider_call|2026-11-12T15:27:42.263836+00:00|2026-11-12T15:27:46.446380+00:00|4188|error|
|18023|operation.started|2026-11-12T15:27:46.883298+00:00|2026-11-12T15:27:46.883298+00:00|0|ok|
|18024|model.provider_call|2026-11-12T15:27:46.883298+00:00|2026-11-12T15:27:50.005535+00:00|3125|error|
|18025|operation.started|2026-11-12T15:27:50.390521+00:00|2026-11-12T15:27:50.390521+00:00|0|ok|
|18026|model.provider_call|2026-11-12T15:27:50.390521+00:00|2026-11-12T15:27:53.971293+00:00|3594|error|
|18027|operation.started|2026-11-12T15:27:54.335736+00:00|2026-11-12T15:27:54.335736+00:00|0|ok|
|18028|model.provider_call|2026-11-12T15:27:54.335736+00:00|2026-11-12T15:27:57.515377+00:00|3171|error|
|18029|chat.delivery_transport|2026-11-12T15:27:57.756155+00:00|2026-11-12T15:27:57.756155+00:00|0|error|

补读源码的路径、读取时hash、原始证据hash及文档链接检查结果保存在[本包验证记录](2026-11-13-acceptance-evidence-check.json)。这些hash证明本包引用的磁盘版本，不证明服务进程已加载。原审计源码快照和当前补读分开保存，不覆盖原证据。

**执行边界：前轮生成审计材料。本次补证执行了桌面词法试检索、普通对话模型调用和匿名 GET。未修改业务代码、重启服务、激活知识库、上传文件或撤销权限。**

