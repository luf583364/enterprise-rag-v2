# System Security Remediation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 修复 2026-09-05 系统审计确认的 F01–F09，并以失败场景和既有回归证明安全边界未弱化。

**Architecture:** 保持 Query Routing → Execution → Evidence → Analysis → Delivery。沿既有入口修复身份/请求隔离、阻塞调用和错误状态传播，不增加替代主线、权限旁路或新的运行能力开关。

**Tech Stack:** FastAPI / anyio / Pydantic / pytest；Vue / Pinia / TypeScript / Vitest。

**Execution status (2026-09-05):** Tasks 1–5 完成；F01–F09 已修复并交叉复核。
后端全量 3877 passed / 8 skipped，最后改动组合复测 101 passed；评测 120 passed / 31 skipped；
前端 493 tests 和生产构建通过。未部署、未重启现有服务、未提交代码。
验收明细与剩余真实环境验证边界见 `docs/reports/2026-09-05-system-security-remediation.md`。

---

## 执行约束

- 用户已授权依据审计实施安全修复；原始证据见 `docs/reports/2026-09-05-system-audit.md`。
- 使用 `codex/security-remediation-20260905`，保留开始时 20 个已有受跟踪修改及全部用户未跟踪材料。不自动提交用户改动，不重启现有服务，不写生产数据库。
- 技能要求的 superpowers 专用执行子技能当前不可用；采用当前会话分工、逐项红绿测试、主代理复核实现同等检查点。不另建缺少当前未提交修复的干净工作树。
- 同类缺陷修在共享边界，优先复用已有类型、取消/预算和身份机制。不改变权限、数据范围、业务含义或 SSE 字段；若确需改变合同，同步正式合同与前后端测试。

## Task 1：前端身份与对话生命周期（F01、F05、F06、F07）

**Files:** `apps/web/src/stores/{auth,sessions,dialogue,chat}.ts`、`apps/web/src/api/{business,chat}.ts`、`apps/web/src/utils/sseParser.ts`、必要的 AppShell 回调与对应测试。

1. 将审计中的旧账号晚到响应、发送准备切换会话、缺 done、澄清丢 token 转成正确行为断言，先观察失败。
2. 使用已有 store / 请求状态定义身份代次与固定会话绑定，注销/身份切换清理旧缓存并使异步回调失效。
3. 严格执行现有终止事件合同，并沿普通 dialogue 传递已有 clarification_resume 字段。
4. 执行新增测试、相邻 store/API 测试，再运行全部前端测试与生产构建。
5. 主代理复核状态清理覆盖准备、加载、流式、取消与旧响应晚到，不提交其他人的修改。

## Task 2：附件核验与可见降级（F02、F03 附件）

**Files:** `apps/api/app/application/{claim_verifier_v2,attachment_semantic_analysis_strategy,attachment_semantic_entailment_verifier,delivery_planner_v1}.py`、附件相关测试及现有合同文档。

1. 编写“真前提+假数字结论”“一项核验成功+一项超时”的反例回归并确认失败。
2. 恢复对解释中新事实的核验，复用现有 verifier；前提已验证不能直接使新文本 verified。
3. 区分不支持与服务不可用/预算耗尽，保证后者保留可见限制和 partial 状态。
4. 运行核验、附件全文/定向、Delivery 与 Chat 组合测试，保留既有空标题修复。
5. 主代理检查最终流与前端并未再丢失限制；修复后的诊断材料不能继续把 bug 存在当通过。

## Task 3：知识源故障与逻辑 ID（F03 知识库、F09）

**Files:** `apps/api/app/application/{legacy_capability_projector,knowledge_base_profile_semantic_index}.py`、相关 Evidence/Primary 文件与测试；主代理修改 `chat_service.py` 的合并部分。

1. 编写正常无命中不同于检索故障、多个 pack 合并保留 partial、Unicode 逻辑 ID 合法但路径 traversal 仍被拒绝的回归。
2. 复用既有 result_status / warning / limitation 字段传递失败，不能把所有检索投影为 completed。
3. 分离 KnowledgeBaseId 正式合同与物理 artifact 文件名校验。
4. 运行选库、projector、Evidence 与 Document Primary 测试；确认没有扩大候选或资源授权范围。

## Task 4：异步边界与错误语义（F04、F08）

**Files:** `apps/api/app/application/chat_service.py`、相关现有异步工具、聊天集成测试。

1. 加入慢选库、检索、DB/hybrid 与独立心跳的测试，以及有授权但 embedding/reranker 故障的错误映射测试。
2. 复用 anyio 和现有并发/预算边界隔离阻塞调用，核对取消和生成器线程语义，不无限制后台重试。
3. 按现有错误码区分无候选、权限/版本问题和模型服务故障，失败仍关闭数据路径。
4. 合并 Task 2/3 状态传播改动，验证 Chat SSE 保留现有 start/route/warning/error/done 合同。

## Task 5：总体验收与交付

1. 运行全部前端测试、生产构建、后端完整测试（遇环境限制记录具体阻断）、`tests/evaluation` 和新增组合测试。
2. 独立复核高风险修改：账号切换、verified claim、partial 传播、授权与取消。
3. 更新 operating guide 与修复报告，逐条记录 F01–F09 结果、测试、未覆盖范围。
4. `.env` 与权限保持不变；说明后端重启、前端刷新/发布要求。未执行的线上验证不声称通过。
