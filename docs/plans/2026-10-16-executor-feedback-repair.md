# Executor Feedback Repair Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按负责人批准的顺序，复用当前执行器修复能力接线、有限失败恢复与结果依赖边界，先验收普通企业知识问答。

**Architecture:** 保留 Query Routing → Execution → Evidence → Analysis → Delivery。固定计划优先，唯一工具调度器仍为 PlanExecutor；不嵌入 OpenClaw/DSH 运行时。沿用原 Grant、发布快照、结果、准入与引用协议。

**Tech Stack:** Python 3.12、FastAPI、Pydantic v2、AnyIO、现有 pytest/Vitest。

---

## 证据与本批范围

- 现有多目标开关会提前拒绝已有的纯联网路径；普通联网工具和五层 Primary 已存在。
- 编译器从执行器发布清单取能力，但目前不会在执行前排除不接受依赖结果的生产工具。
- Goal 路径没有重试；已类型化的 RetrievalOperationalError 在调度器被压成通用错误。
- 负责人提供的真实目标为“介绍一下东华能源”“介绍一下东华能源的碳纤维的优势”。它们是单一知识问答，本批不把它们伪造为多工具依赖样例。
- 既有分析 V2 不能直接冒充 Goal V1 适配器；未批准的数据库模板、字段映射与跨目标参数绑定保持不可执行。不得删除 V1 Delta 的范围守卫来宣称动态规划已完成。

## Task 1: 能力与入口对齐

**Files:** `apps/api/app/application/goal_routing_service.py`、`multi_goal_execution_plan_compiler.py`、`current_orchestration_runtime.py`、`container.py`；对应 Goal/Web 路由和计划测试。

1. 加入当前已复现缺口的回归：纯联网与多目标开关同时开启；不支持结果依赖的工具不得执行。
2. 在功能开关内复用原联网路径；内部资源与历史材料仍受原范围校验。
3. 编译阶段核对工具明确声明的依赖支持，保留不可执行目标与独立可执行项，不更改原意图。
4. 验证关闭回退、权限失败、工具未发布和依赖阻塞。

## Task 2: 原执行器内有限恢复

**Files:** `plan_executor.py`、`chat_service.py`、`goal_evidence_status.py`、`goal_delivery_projection.py`、`domain/retrieval/errors.py`；对应调度、运行时、Chat 测试。

1. 用真实 Goal 调度器与合成相邻工具重现只读检索的暂时不可用、恢复成功及持续失败。
2. 只对已确认的只读知识检索和明确的暂时错误开放一次请求级恢复；空结果、未知错误、权限、快照、版本和证据错误不重试。
3. 使用同一预算、原参数与原 Scope；每次调用重新校验授权。原调用者决定额外一次调用额度，不在执行器内扩大预算。
4. 记录安全错误码和恢复次数；最终结果仍经原 Evidence/Analysis/Delivery，不把工具成功当作回答完成。
5. 验证预算耗尽、独立目标不饿死、取消/撤权、源版本变化、错误不泄漏正文和关闭回退。

## Task 3: 按真实任务决定依赖绑定

**Files:** 复用 `multi_goal_execution_context.py` 的 BoundGoalDependency；如有真实字段绑定需求，另行补版本化合同与对应工具测试。

本轮负责人提供的是知识介绍和优势问答，不需要结果驱动的第二个工具。先用同类不同企业/主题验收既有固定知识链；保留不支持的依赖目标，不能通过忽略 dependencies 伪造串联成功。

## Task 4: 配置、验证与交接

**Files:** `apps/api/app/core/config.py`、根 `.env`、`.env.example`、两份 application YAML、`docs/api/goal_execution_feedback_v1.md`、对应 ADR、`system_operating_guide.md`。

- 新旗 `FF_V2_GOAL_EXECUTION_FEEDBACK_V1`：类型及示例 false，本地验证 true；依赖既有多目标执行，关闭恢复原入口/单次执行。
- 使用项目 `.venv`，测试使用短工作区临时路径；Windows 沙箱不允许 asyncio socketpair 时，以已确认原因运行相同隔离测试。
- 先运行受影响回归，再跑必要前端、评测和类型检查；分别记录合成链路验证与真实登录业务验收。
- 保留所有开工前改动，不提交混合工作区、不发布切流。逐文件增量记录回退，配置变更需要重启 API。

## 进度

- [x] 核对当前注册、调用方、合同与开关；确认负责人真实例子。
- [x] Task 1：纯联网完成 RoutePlan/Execution 交接测试，依赖能力准入与关闭兼容通过。
- [x] Task 2：同一执行器一次恢复；预算、取消、过期授权、撤权和快照变化均有测试。
- [x] Task 3：不同企业/主题的固定知识组件链通过；不新增无需求的依赖工具。
- [x] Task 4：配置、Ruff、受影响后端、前端与冻结评测完成；11:43 重启本地 API，healthz/readyz 通过；未发布，登录态真实模型验收仍待完成。

本批结果及验证边界见 [修复记录](../reports/2026-10-16-executor-feedback-repair.md)。勾选表示本批代码和检查完成，不代表真实业务验收或后续通用依赖工具已经完成。
