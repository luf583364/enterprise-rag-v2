# Analysis Shadow Index Provenance Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将检索实际使用的活动索引版本安全传播到 Governed Evidence，使 Analysis Shadow 能验证文档 Claim，同时让 Legacy KB 继续失败关闭。

**Architecture:** `Container` 在检索前从 `IndexVersionRegistry` 一次性解析 collection 与 active index ID；`RetrievalPlanner` 查询该 collection 并把 ID 放入请求内 `EvidencePack`；EE-13 被动适配器只消费同一个结果对象并写入 `SourceProvenance.index_version`。不新增数据源调用、不放宽治理策略。

**Tech Stack:** Python 3.12、Pydantic v2、SQLAlchemy/SQLite、Pytest。

---

### Task 1: 锁定索引绑定与失败关闭

**Files:**
- Modify: `apps/api/app/tests/test_gate_p8.py`
- Modify: `apps/api/app/tests/test_execution_evidence_passive_shadow_v1.py`
- Modify: `apps/api/app/tests/test_analysis_shadow_runtime_v1.py`

**Step 1: Write the failing tests**

- 活动版本的 Retrieval 结果必须携带精确 `index_id`；
- Legacy KB 的结果必须保持 `index_version=None`；
- 有版本的文档 Evidence 必须被 Admission 接收；
- 无版本的文档 Evidence 必须被拒收；
- 有版本的 Analysis Shadow 必须生成 verified Claim 与 Snapshot。

**Step 2: Run tests to verify they fail**

Run:

```powershell
cd apps/api
pytest -q --basetemp ../../.tmp/pytest-analysis-index-red `
  app/tests/test_gate_p8.py `
  app/tests/test_execution_evidence_passive_shadow_v1.py `
  app/tests/test_analysis_shadow_runtime_v1.py
```

Expected: FAIL because `EvidencePack` and canonical projection do not carry an index version.

### Task 2: Propagate the real retrieval index binding

**Files:**
- Modify: `apps/api/app/domain/retrieval/evidence.py`
- Modify: `apps/api/app/domain/retrieval/planner.py`
- Modify: `apps/api/app/domain/knowledge_base/index_registry.py`
- Modify: `apps/api/app/application/container.py`

**Step 1: Add the request-local contract**

- Add optional `EvidencePack.index_version`;
- add immutable `RetrievalIndexBinding(collection, index_version)`;
- let `RetrievalPlanner` resolve one binding and query its collection.

**Step 2: Resolve one active version in the composition root**

- Add a registry read that returns the active row after embedding compatibility validation;
- map active row to `collection + index_id`;
- map no active row to `kb_default + None`.

**Step 3: Run the retrieval/P8 tests**

Expected: active version and legacy fallback assertions pass.

### Task 3: Bind the version into Evidence Provenance

**Files:**
- Modify: `apps/api/app/application/legacy_capability_projector.py`
- Modify: `apps/api/app/application/execution_evidence_shadow.py`

**Step 1: Carry the version in the canonical projection**

- For `knowledge_search`, copy `EvidencePack.index_version`;
- emit `INDEX_VERSION_NOT_EXPOSED` only when it is absent;
- keep other capabilities at `None`.

**Step 2: Populate `SourceProvenance.index_version`**

- Use only the canonical result value;
- never derive a value from `kb_default`, release ID or current time.

**Step 3: Run the Shadow tests**

Expected: versioned Evidence is admitted; unversioned Evidence is rejected; Analysis produces a verified Snapshot.

### Task 4: Update operating documentation

**Files:**
- Modify: `docs/migration/execution_evidence_ee13_review_handoff.md`
- Modify: `docs/architecture/system_operating_guide.md`

Document the request-local version binding, Legacy fail-closed behavior, rollback boundary and the requirement to rebuild/activate a real index before pilot sampling.

### Task 5: Regression verification

Run:

```powershell
cd apps/api
pytest -q --basetemp ../../.tmp/pytest-analysis-index-targeted `
  app/tests/test_gate_p8.py `
  app/tests/test_execution_evidence_passive_shadow_v1.py `
  app/tests/test_analysis_shadow_runtime_v1.py `
  app/tests/test_evidence_provenance_v1.py `
  app/tests/test_chat_api.py
pytest -q --basetemp ../../.tmp/pytest-analysis-index-full
```

Run frontend contract regression:

```powershell
cd apps/web
npm test -- src/modules/console/pages/AnalysisShadowComparisonPage.test.ts `
  src/modules/console/pages/ExecutionEvidenceComparisonPage.test.ts
```

Expected: all tests pass. Do not commit or activate an index unless the owner explicitly requests those separate actions.
