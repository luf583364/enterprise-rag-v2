# Readable Knowledge Runtime Authorization Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 让“可访问知识库”页面与普通查询当前生效的授权运行模式保持一致，使 admin 创建的有效组织级查询授权在 `legacy`/`shadow` 模式下可见，同时不改变 V2 `enforce` 语义。

**Architecture:** `ReadableKnowledgeBaseService` 继续作为唯一页面目录投影服务。它根据显式传入的授权模式选择有效资源集合：`legacy`/`shadow` 使用 V1 comparison 集合，`enforce` 使用 V2 resolver；发布与快照检查保持不变。API 装配从 typed settings 传入运行模式，不新增授权来源或回退链。

**Tech Stack:** Python 3.11、FastAPI、SQLAlchemy、pytest、Vue 3（现有 DTO 不变）

---

### Task 1: 冻结 mode-aware 目录行为

**Files:**
- Modify: `apps/api/app/tests/test_readable_knowledge_base_service.py`
- Test: `apps/api/app/tests/test_readable_knowledge_base_service.py`

**Step 1: Write the failing test**

- 增加 `legacy`/`shadow` 用 V1 IDs、`enforce` 用 V2 IDs 的测试。
- 验证 legacy-only 资源可进入发布检查且 `grant_sources=()`，避免伪造来源标签。

**Step 2: Run test to verify it fails**

Run: `pytest -q app/tests/test_readable_knowledge_base_service.py`

Expected: FAIL，因为服务尚不接受授权模式且总是读取 V2。

### Task 2: 实现 mode-aware readable projection

**Files:**
- Modify: `apps/api/app/application/readable_knowledge_base_service.py`
- Modify: `apps/api/app/api/knowledge_bases.py`

**Step 1: Write minimal implementation**

- 构造服务时强制传入 `legacy|shadow|enforce`。
- `legacy`/`shadow` 调用 `compare_v1_and_v2()` 并使用 `v1_knowledge_base_ids`。
- `enforce` 调用 `resolve()` 并使用 V2 IDs。
- 两种路径都校验 actor/revision；legacy-only 来源标签保持空集合。
- API factory 将 `settings.flags.resource_authorization_runtime_mode` 纳入缓存键和构造参数。

**Step 2: Run focused tests**

Run: `pytest -q app/tests/test_readable_knowledge_base_service.py app/tests/test_readable_knowledge_base_api.py`

Expected: PASS。

### Task 3: 记录运行语义并验证真实账号

**Files:**
- Modify: `docs/architecture/authorization_model_v1.md`
- Test: `apps/api/app/tests/test_readable_knowledge_base_service.py`

**Step 1: Update architecture documentation**

- 明确 readable catalog 跟随普通查询 runtime mode；`shadow` 仍以 V1 为页面真值，V2 仅比较。

**Step 2: Run regression tests**

Run: `pytest -q app/tests/test_readable_knowledge_base_service.py app/tests/test_readable_knowledge_base_api.py app/tests/test_resource_authorization_runtime_mode_config.py`

Expected: PASS。

**Step 3: Recompute the real account result**

- 使用当前数据库和张三 actor/revision 调用真实服务。
- Expected: `knowledge_bases=["policy-v2"]`、`unavailable_count=0`。

> 本轮不自动创建 commit：当前工作树含用户未完成改动，且用户没有要求提交。
