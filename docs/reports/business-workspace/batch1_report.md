```
On branch main
Your branch is up to date with 'origin/main'.

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	docs/plans/

no changes added to commit (use "git add" and/or "git commit -a")
```

# Business Workspace Batch 1 — Workspace Foundation

## 范围与变更

本批只实现 Workspace Foundation，未开始 Batch 2 或后续批次；未执行
`git add`、`git commit` 或 `git push`。

新增文件：

- `apps/api/app/domain/workspace/__init__.py`、`models.py`：冻结的
  `WorkspaceMode` 与 Business capability 词汇。
- `apps/api/app/application/business_service.py`：Business dispatcher。通用聊天只调用
  Generator（无检索）；澄清请求返回固定话术；查询、描述性分析、报表返回
  `WarningEvent(code="capability_not_ready")` 与可见兜底话术。
- `apps/api/alembic/versions/20260713_0002_add_workspace_mode.py`：为现有
  `chat_sessions`、`chat_messages` 增加 `workspace_mode`，历史行以
  `knowledge` 回填；对不存在聊天表的旧最小数据库安全跳过。
- `apps/api/app/tests/test_workspace_foundation.py`：知识模式兼容、Business
  降级/通用聊天、迁移回填及新 business 行持久化回归。
- `apps/web/src/views/BusinessView.vue`、`BusinessView.test.ts`：`/business`
  输入、SSE 消费与 `ChatContainer` 复用页面，没有新造消息渲染组件。

因冻结契约或新字段而最小触碰的既有文件：

- `apps/api/app/schemas/chat.py`：`ChatRequest.workspace_mode` 默认
  `"knowledge"`。
- `apps/api/app/application/chat_service.py`：入口仅新增 business 分支；其他
  knowledge 代码仍走原有同一个 `run_chat_stream` 函数体，未复制管线。
- `apps/api/app/application/container.py`：仅在现有 `db_service` 装配之后增量
  声明 `BusinessService`。
- `apps/api/app/infrastructure/persistence/tables.py`：为 `SessionRow`、
  `MessageRow` 增加带 server default 的 `workspace_mode`。
- `packages/shared-types/src/chat.ts`：镜像可选请求字段。
- `apps/web/src/router/index.ts`：增加惰性加载的 `/business` 路由。
- `apps/api/app/tests/test_persistence_sqlite.py`：仅把两个 Alembic head
  断言更新为新 revision；其已有向量库测试改动未覆盖、未回退。

`apps/api/app/schemas/events.py` 未修改，`workspace_mode` 未进入 SSE 事件。

## 并发脏工作区处理

开始时的 `admin.py`、`documents.py`、`ingestion_service.py`、retrieval/vector、
`KnowledgeView.vue` 及其测试均为并发任务的未提交改动，本批没有修改、回退或 stage。
`container.py` 已是脏文件：采用定位 `self.db_service` 后仅插入 import 与
`self.business_service = BusinessService(generator=self.generator)` 两处增量合并，保留
其中既有的向量库开关改动原样。`test_persistence_sqlite.py` 同样已有脏改动；只追加
本迁移必要的 revision 断言，且还原了本批期间偶然产生的纯格式化变化。

## 自动化验证

| 检查 | 结果 |
| --- | --- |
| `apps/api/.venv/Scripts/python.exe -m pytest` | 通过：`437 passed, 8 skipped` |
| `ruff check .` | 通过：`All checks passed!` |
| `npx vue-tsc --noEmit` | 通过 |
| `npx eslint . --ext .ts,.vue` | 通过 |
| `npx vitest run` | 通过：`16 files, 51 tests` |
| `npm run build` | 通过（仅已有的 >500 kB chunk 提示） |
| `git diff --check` | 通过，无输出 |

`ruff format --check .` 未通过，但不是本批格式变更：仓库要求重排 32 个既有文件，
其中包含本工单禁止触碰的 `app/api/admin.py`、`app/api/documents.py`、context/
generation/query/retrieval 模块，以及开始时已脏的测试文件。为遵守允许/禁止文件
边界，没有批量格式化这些文件。

## 手工验证 trace

1. 通过 FastAPI `TestClient` 实测 `/api/chat`：不带 `workspace_mode` 的 QA 请求和
   显式 `workspace_mode="knowledge"` 的 dialogue 请求均返回 HTTP 200，事件顺序均为：

   ```text
   start → context → route → retrieval → answer_delta → citations → done
   knowledge_event_sequences_match=True
   ```

   两次 answer/citations 内容一致（空 citation 列表），差异仅为预期的 request id、
   timestamp 与 session id；验证没有字段的旧请求仍走原 knowledge 路径。

2. 实测 `/api/chat` 的 business 报表请求 `report for last month`：HTTP 200，trace 为：

   ```text
   start → warning → answer_delta → done
   warning.code=capability_not_ready
   business_contains_capability_not_ready=True
   ```

   未抛出 `NotImplementedError` 或 500。前端 `/business` 已由全量 Vitest 与生产 build
   验证其路由、SSE 消费和 `ChatContainer` 复用。

3. 临时 SQLite 数据库从 revision `20260706_0001` 迁移至 head，并读取实际行：

   ```text
   migration-head=20260713_0002
   session-workspaces=[('business-session', 'business'), ('legacy-session', 'knowledge')]
   message-workspaces=[('business-message', 'business'), ('legacy-message', 'knowledge')]
   ```

   证明历史行被默认回填为 `knowledge`，新 business 行可正确落库。

## Gate 与遗留项

- [x] 后端全量测试 0 failed / 0 error，Ruff 规则检查零告警。
- [ ] 全仓 `ruff format --check .`：32 个非本批既有文件的格式基线未绿，未越权修改。
- [x] 前端 vue-tsc / ESLint / Vitest / build 全绿。
- [x] 三项手工验证留有 trace。
- [x] Knowledge Workspace 缺省与显式 knowledge 的 API SSE 回归验证。
- [x] `git diff --check` 无空白错误；并发脏工作区改动未 stage。

因此代码和本批功能验证已完成，但按工单“全部 Gate 绿”的要求，Batch 1 仍需 Claude
确认是否接受现有 Ruff 格式基线例外或另行安排基线格式化。此处停止，等待 Claude 复核。
