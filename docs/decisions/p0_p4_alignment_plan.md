# P0–P4 前后端对齐实施计划（框架已搭，Codex 实施）

> 2026-07-02。分工不变：**Claude 定契约/骨架/验收门，Codex 实现，Claude 复核**。
> 本计划取代口头路线图，是唯一实施依据。P6-P11 平台愿景计划**暂停**，排在本计划之后。
> 依据：本仓 V1/V2 对齐审计报告（V1 = `E:\TraeWorkStation\AICustomerService\demo` 只读参考）。

## 全局铁律（每个阶段都适用，违反=阶段不通过）

1. SSE 事件契约冻结（`app/schemas/events.py`），一个字段都不改。
2. DTO/契约改动必须同步全部镜像位（pydantic + `apps/web/src` 对应 types + mock + 路由 + 门测试），提交说明里列出改了哪几处。
3. 参数化 SQL、Result Policy 脱敏、审计——DB 治理路径的行为不动。
4. D5：公司隔离纪律不动；离线飞轮（bad case/实验）永不触碰在线服务路径。
5. 冻结评测集只读；promote 隔离门（Jaccard≥0.8 BLOCK）不许绕过。
6. 不引入：多租户、真实用户体系、消息队列、微服务、向量库集群。单进程 FastAPI + BackgroundTasks + SQLite + 内嵌向量存储是全部执行基建。
7. V1 两个仓库只读。新依赖需在阶段报告中说明理由（缺省假设：不加）。

## 骨架清单（已就位，Codex 填 `NotImplementedError`）

| 文件 | 内容 |
|---|---|
| `apps/api/app/infrastructure/persistence/tables.py` | 新增 8 张 ORM 表（KB/Job/IngestLog/Vector/BadCase/Session/Message） |
| `.../persistence/sqlite_registry.py` | `SqliteKnowledgeRegistry` + **字典兼容**的 `SqliteIngestionJobStore`/`SqliteQualityStatsStore`（路由零改动的关键） |
| `.../vector/sqlite_store.py` | `SqliteVectorStore`（VectorStore 协议 drop-in，行为契约见模块 docstring） |
| `.../persistence/sqlite_badcase.py` | `SqliteBadCaseStore`（隔离门保留在 domain 层） |
| `application/container.py` | `persistence_backend=sqlite` 时整套状态存储切换（工厂已接好） |
| `application/chat_service.py` | `_generate_reply` 生成器分支 seam（P0-2 唯一改动点 + `api/chat.py` 注释标明的接线处） |
| `application/overview_service.py` | 总览聚合规则全文（照实现即可） |
| `schemas/console.py` | 控制台全部 payload 契约（camelCase 出线，镜像自前端 TS） |
| `api/console.py` | `/api/admin/{overview,model-experiments,retrieval-analysis,releases,datasets,query-catalog,datasources,exports}` 501 骨架 |
| `schemas/sessions.py` + `api/sessions.py` | 会话/消息契约 + 501 骨架 |
| `api/observability.py` | P2 骨架：`/queries/{request_id}`、`/bad-candidates`、`/router-report`、`/badcases/{id}/reject` |
| `api/documents.py` | `/api/documents/{job_id}/logs` 501 骨架；`IngestionJob` 增量字段 `stage/progress`（TS 镜像已同步） |
| `tests/test_gate_p0..p3.py` | **验收门本体**：skip 标记的测试=阶段规格，实现后去掉 skip |

## 阶段任务与收尾门（Gate）

进入下一阶段的唯一条件：当前阶段 Gate 全绿。Gate 不含人工审批——测试即审批。

### P0 让已建前端真正可用
- **P0-1 持久化**：实现 sqlite_registry/sqlite_store/sqlite_badcase 三个文件全部方法；`.env` 加 `PERSISTENCE_BACKEND=sqlite` 后全链路可用。
- **P0-2 智能对话点亮**：`_generate_reply` 生成器分支（docstring 即规格）；然后把 `api/chat.py` 里注释标明的 `generator=container.generator` 接上；前端删除 `stores/dialogue.ts` 的"未接入"拦截，改调 `/api/chat`（不传 kb_id）。
- **P0-3 总览**：实现 `OverviewService.build`（规则在 docstring），`api/console.py` overview 路由改为调用它。
- **P0-4**：BadCase 落库（含在 P0-1）。

**P0 Gate（全部满足才进 P1）**：
1. `pytest app/tests/test_gate_p0.py -v` 零 skip 零 fail（自己去掉 skip 标记）。
2. 全量后端门：`pytest` 全绿 + `ruff format --check .` + `ruff check .` 零告警。
3. 重启存活实测：`PERSISTENCE_BACKEND=sqlite` 启动 → 建 KB → 传一个 txt → `/api/chat` 能引用它 → **杀进程重启** → 不重新上传，同一问题仍有引用。把这段操作的 curl 记录贴进阶段报告。
4. 前端：`VITE_AI_CONSOLE_MOCK=false` 下 `/admin/overview` 渲染真数据无 console 报错；`/dialogue` 发消息收到真实流式回答。`vue-tsc`+`eslint`+`vitest`+`npm run build` 全绿。

### P1 知识库与问答链路稳定
- **P1-1 上传异步化**：`POST .../documents` 加 `async_mode: bool = Form(False)`（默认同步=现行为不变）；async 时 BackgroundTasks 执行，job 走 stage/progress（0→100），每阶段 `append_log`；实现 `/api/documents/{job_id}/logs`。前端 `/knowledge` 上传后轮询直至 ready，进度条用真 progress。
- **P1-2 会话持久化**：实现 `api/sessions.py` 全部路由（SqlAlchemy 直写，无需新 repo 抽象——量小）；前端 `stores/sessions.ts` 改为 API 优先 + 本地回退（后端 501/断网时静默降级，不阻塞聊天）。
- **P1-3 reprocess 一致性**：见 test_gate_p1 规格。

**P1 Gate**：test_gate_p1 零 skip；全量后端+前端门绿；手工脚本：上传大 PDF（async）→ 立即返回 → 轮询到 ready → 刷新浏览器会话仍在（贴报告）。

### P2 Trace / BadCase / 数据飞轮
- **P2-1** `/queries/{request_id}` 详情（query+audit join）。
- **P2-2** `/bad-candidates` 自动筛选（refused / doc·hybrid 零命中 / >5s）。
- **P2-3** `/router-report` 聚合。
- **P2-4** reject 流（含 BadCaseRecord.status 契约扩展，走铁律 2 清单）。
- 前端：traces 页行点击调详情接口；bad-cases 页加"候选"标签页与 reject 按钮。

**P2 Gate**：test_gate_p2 零 skip；全门绿；`VITE_AI_CONSOLE_MOCK=false` 下 traces/bad-cases 两页全流程可操作（贴截图或 DOM 摘要）。

### P3 实验 / 检索分析 / Release
- **P3-1 实验**：离线跑 frozen dataset（`tests/evaluation/regression_cases_v2.jsonl` 起步）× 配置组合 → 指标（Route Acc/Recall@5·10/MRR/nDCG/Citation/Unsupported/P95）。结果落 SQLite（新表自行加入 tables.py，属契约改动走清单）。**离线性是硬性验收**（见 gate 测试的 monkeypatch 断言）。
- **P3-2 检索分析**：聚合实验产出 + sink 数据填 `RetrievalAnalysisPayload`；`/generate` 只在显式调用时计算。
- **P3-3 Release 只读**：`scripts/release/snapshot.py`（新建）产出 manifest（配置+catalog+索引指纹的 hash）；GET /releases 读它。无写接口。
- 前端：两个页面把 `VITE_AI_CONSOLE_MOCK` 拿掉后能跑真数据（mock 文件保留供演示）。

**P3 Gate**：test_gate_p3 的 P3 部分零 skip；全门绿；报告贴一次真实实验 run 的输入配置与输出指标。

### P4 治理只读面
- **P4-1** query-catalog / datasources 只读投影（容器里现成对象，脱敏输出，无秘密）。
- **P4-2** exports（badcases/queries/audit → jsonl/csv 下载，沿用 sink 的脱敏规则）。
- 前端：Query Catalog、数据源两个占位页换成真实只读表格（简单列表即可，不做编辑）。

**P4 Gate**：test_gate_p3 的 P4 pin 测试改为真实断言并绿；全门绿；curl 三个导出各拉一份非空文件（贴报告）。

## 互相监督协议（用户不参与中间环节）

- 每阶段收尾产出 `docs/reports/p{N}_report.md`：做了什么/契约改动清单/Gate 执行记录（原样贴命令输出）/遗留问题。Claude 按报告+代码复核后提交该阶段（Codex 不提交、不 push）。
- 卡壳规则：同一问题尝试 3 次未过 → 写入 `docs/reports/BLOCKERS.md`（现象/已试方案/怀疑根因），跳到该阶段内其他任务；阶段内全部被卡才停下等 Claude。**禁止**为过 Gate 弱化断言、跳过测试、伪造数据。
- Gate 测试只许去 skip，不许改断言；认为断言本身错了 → 写进 BLOCKERS.md 由 Claude 裁决。
- **裁决 2026-07-02（P0 复核时）**：体内只有 `raise AssertionError("spec placeholder — Codex replaces with the real flow")` 的门测试（P1/P2/P3 各若干），属于框架把"规格"写在 docstring、把"可执行体"留白的情况——对这类测试，Codex **允许且必须**用实现 docstring 全部要求的真实测试流替换占位体；docstring 本身是契约，不得删除或弱化其中任何一条要求；有可执行断言体的测试（如 test_gate_p0 全部）仍然只许去 skip。
