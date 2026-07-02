# Codex 任务书：P0–P4 前后端对齐全程实施

你是本仓库的实施工程师。Claude 已把 P0-P4 的全部契约、代码骨架和验收门搭好，你的工作是**按阶段填实现、自证通过、写报告、进下一阶段**，全程无人工审批——测试就是审批。

## 第一步（必做）
通读 `docs/decisions/p0_p4_alignment_plan.md`——它是唯一实施依据，含：骨架文件清单、每阶段任务、每阶段收尾 Gate、全局铁律、互相监督协议。再通读 `AGENTS.md` 的铁律。

## 工作方式
1. 严格按 P0→P1→P2→P3→P4 顺序，**当前阶段 Gate 全绿才允许进入下一阶段**。
2. 每个骨架方法的 docstring 就是规格，照它实现；签名不许改。
3. 验收门 = `apps/api/app/tests/test_gate_p0..p3.py`：实现完成后**去掉对应 skip 标记**让测试真跑。只许去 skip，**不许改断言/删测试/加新 skip**；认为断言错了，写 `docs/reports/BLOCKERS.md` 等 Claude 裁决，先做别的任务。
4. 每阶段收尾写 `docs/reports/p{N}_report.md`：完成项清单、契约改动（改了哪几个镜像位）、Gate 命令原样输出、遗留问题。**不提交 git、不 push**——Claude 复核后提交。
5. 卡壳规则：同一问题 3 次尝试未过 → 记 BLOCKERS.md（现象/已试/怀疑根因）→ 跳做阶段内其他任务。禁止为过门弱化任何东西、禁止伪造数据、禁止把 mock 当真数据回退。
6. 前端改动限计划点名的文件（dialogue store 接线、sessions store API 化、knowledge 进度轮询、两个分析页去 mock 开关、两个治理占位页换真表）。**不要**动 AppShell/路由结构/SSE 解析器/视觉样式——那些是另一条线的工作。
7. V1 仓库（`E:\TraeWorkStation\AICustomerService\demo`、`E:\VsCodeWorkStation\ai-chat-vue`）只读，可参考实现思路（尤其 admin/service.py 的分阶段处理与 observability 聚合口径），不复制代码。

## 每阶段统一 Gate 基线（在阶段专属条件之外必须同时满足）
- `cd apps/api && .venv/Scripts/python -m pytest` 全绿（含未 skip 的门测试）
- `ruff format --check . && ruff check .` 零告警
- `cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue && npx vitest run && npm run build` 全绿
- 涉及前端页面的阶段：`VITE_AI_CONSOLE_MOCK=false` + 后端真跑（`FF_V2_CHAT_API/TABLE_FACTS/UI/OBSERVABILITY=true`，`PERSISTENCE_BACKEND=sqlite`）下手工验证并把过程记录进阶段报告

## 阶段速览（细节全在计划文档，此处只是地图）
- **P0**：三个 sqlite 存储实现 + chat 生成器分支接线（点亮 /dialogue）+ overview 聚合。Gate 含"杀进程重启后知识库仍可问答"实测。
- **P1**：上传异步化（202+轮询+进度+日志）+ 会话/消息服务端持久化 + reprocess 一致性。
- **P2**：trace 详情 / bad-candidates 自动筛选 / router-report / reject 流。
- **P3**：离线实验 run + 检索分析聚合 + Release 只读快照。离线性有 monkeypatch 硬断言。
- **P4**：query-catalog/datasources 只读投影 + 导出。

从 P0-1 开始。
