# Batch 5：Shadow 评测与 Promotion Gate

> 依赖：Batch 1（LoRA 推理客户端）、Batch 2（指标纯函数）、Batch 3/4（真实标注与导出闭环，
> 提供"活体"证据）。
> 本批是本计划最后一批：**只产出评测报告与晋升判定，不改变任何默认路由行为**。LoRA override
> 主路由是本计划范围外的独立后续动作，需业主看完本批报告后单独授权立项。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §4.3、§6、§12（第 1/8 项）、§13、§14。
> **开工前置条件（硬性）**：主计划 §12 第 1 项已由业主书面确认——评测基准采用哪份冻结 eval
> （推荐 V1.1 冻结 129 行），以及 `predict_eval_v4` 200 行文件的版本归属。未确认不得开工。

## 1. 任务目标

建立离线评测装置：把业主确认的冻结 eval 以**逐字节副本 + checksum 锁定**的方式引入 V2 fixture，
对每条 eval 用例分别跑 V2 Main Router（规则）与 Shadow LoRA Router，用 Batch 2 的指标纯函数
产出 Main vs Shadow 的完整对比报告（accuracy/per-route P·R·F1/confusion matrix/三态胜负），
叠加线上 Shadow 累积的已标注样本指标，套用 Promotion Gate 阈值给出
`promote_candidate / hold / reject` 三态判定。A/B 语义对齐 V1 政策：**对照组 = V2 规则路由，
实验组 = LoRA**（`router_policy_v1.1.md` §2.2 第 2 条的 V2 对应物）。

## 2. 背景

- 主计划 §4.3 实测：`shuker_router_4` 在其自带 200 行 predict 集上精确匹配 69.5%；V1.1 规则
  基线在冻结 129 行 eval 上 87.60%（`router_policy_v1.1.md` §4）。两个数字**不可直接比较**
  （不同 eval、不同版本归属），这正是本批要用同一份冻结 eval、同一套指标函数重测双方的原因。
- V1 冻结纪律（§2.1/§2.2）：eval 一个字不许改；内容变更必须升版本号重算 checksum；旧结论
  不得跨版本比较。本批全盘继承。

## 3. 当前代码位置

- LoRA 客户端（Batch 1）：`apps/api/app/infrastructure/llm/lora_router.py`
- 指标纯函数（Batch 2）：`apps/api/app/domain/observability/router_comparison.py`
- Main 路由离线可调用面：`domain/db/slots.py extract_slots`、
  `domain/query/classifier.py classify_query`、`domain/routing/router.py decide_route`
- 冻结 eval 源（只读拷贝源）：`E:\TraeWorkStation\AICustomerService\demo\data\router\
  router_eval_v1.1.jsonl`（129 行）+ `.meta.json`；三个 checksum 的权威记录在
  `router_policy_v1.1.md` §2.1（`file_sha256=68f562ca…`）

## 4. 冻结契约

```python
# apps/api/app/domain/observability/router_promotion.py（新文件）
class PromotionThresholds(BaseModel):
    # 全部为业主可调配置（config: router_shadow.promotion.*），下面是推荐默认值
    min_frozen_eval_shadow_accuracy: float = 0.85     # 冻结 eval 上的绝对下限
    min_accuracy_delta_frozen: float = 0.0            # 冻结 eval 上至少不输规则
    max_per_route_recall_drop: float = 0.05           # 任一路由 recall 相比 Main 最多降 5pp
    db_recall_no_regression: bool = True              # db 路由 recall 不得低于 Main（订单铁律）
    min_live_labeled_count: int = 200                 # 线上已标注样本量下限
    min_live_accuracy_delta: float = 0.0              # 线上已标注集上 shadow ≥ main
    min_shadow_success_rate: float = 0.99
    max_shadow_timeout_rate: float = 0.01

class PromotionVerdict(BaseModel):
    verdict: Literal["promote_candidate", "hold", "reject"]
    passed: list[str]        # 通过的 gate 名
    failed: list[str]        # 未通过的 gate 名（verdict!=promote_candidate 时非空）
    caveats: list[str]       # 强制附注，至少含 hybrid 小样本告警（见 §7.5）
```

`verdict` 判定：全部 gate 通过 → `promote_candidate`；仅线上样本量/时长类 gate 未满足
（数据还没攒够）→ `hold`；任何准确率/回归类 gate 未通过 → `reject`。**任何 verdict 都不
触发行为变化，报告仅供业主决策。**

## 5. 允许修改文件

- `apps/api/tests/fixtures/router_eval/router_eval_v1_1.jsonl` + `router_eval_v1_1.meta.json`
  （从 V1 逐字节拷贝；meta 里记录三个 checksum 与来源路径；**拷贝后任何人不得编辑**——
  测试会重算 `file_sha256` 与 meta 比对，不一致即全套件失败）
- `apps/api/app/domain/observability/router_promotion.py`（新文件：阈值契约 + 纯函数判定）
- `apps/api/scripts/evaluate_router_shadow.py`（新文件：离线评测 CLI——逐条跑 Main + Shadow、
  调 Batch 2 指标函数、拉取线上已标注指标、套 Promotion Gate、产出
  `docs/reports/router-shadow-flywheel/eval_{date}_{adapter}.md` + `.json`）
- `apps/api/config/application.example.yaml`（新增 `router_shadow.promotion.*` 阈值块）
- 对应测试文件

## 6. 禁止修改文件

- 冻结 eval fixture 拷贝落地后的内容（见 §5 第 1 条自校验机制）
- `domain/routing/router.py`、Batch 1-4 全部已交付契约、`core/flags.py` 与任何 Flag 默认值
  （本批零行为变化）
- 任何 V1 仓库文件

## 7. 实现要求

1. **Main 离线复现口径**：对每条 eval 用例，`slots=extract_slots(query)` →
   `classify_query(query, slots=slots)` → `decide_route(query, kb_id="kb_eval",
   slots=slots, dialogue_act="new_question", must_retrieve=True)`。固定 `kb_id` 常量模拟
   Knowledge Workspace 绑库状态；**不经过 ConversationQueryAgent**（避免把 LLM 判官的
   非确定性和 GLM 依赖拖进评测），该简化必须写进报告限制说明。
2. **history_context 用例单列**：eval 里 `history_context` 非空的用例不计入主榜
   （headline accuracy），单独一个 `context_dependent` 桶给出双方结果并注明"离线口径未含
   上下文改写，该桶结论仅供参考"——不许悄悄丢弃，也不许混入主榜。
3. **Shadow 离线调用**：复用 Batch 1 `LoraRouterClient` 同一 prompt 构建/解析路径（不许在
   评测脚本里另写一份 prompt 拼接）；`invalid_output`/超时按"预测错误"计入（与 Batch 2
   线上口径一致）。
4. **报告结构**（markdown，机器可读 json 并行产出）：eval 元信息（文件、行数、三 checksum
   逐字复述）→ 双方总榜 + per-route P·R·F1 + 两张 confusion matrix → 三态胜负清单
   （`shadow_win` 样本逐条列出 query 预览与两方判定，供业主肉眼审阅——重点核对是否命中 V1
   已知的"6 条语义泛化残留"类别）→ 线上已标注指标段（`labeled_sample_count` 显式）→
   Promotion Gate 逐项判定表 → verdict + caveats。
5. **强制 caveats**：hybrid 样本量（冻结 eval 仅 2 条）不足以支撑统计结论（主计划 §12
   第 8 项）；离线 Main 口径未含会话改写；`clarify` 语义在 V1 标注与 V2 规则间的已知差异
   （主计划 §4.4）。
6. **可复现**：评测脚本输出含所用 adapter 目录名、基座路径、`torch/transformers/peft`
   版本、运行机器是否 GPU；同一输入两次运行结论一致（`do_sample=False` 贪心解码）。

## 8. 测试要求

- `test_frozen_eval_fixture.py`：fixture `file_sha256` 与 meta 记录一致（防篡改自校验）；
  行数=129；`manual_route` 全部合法。
- `test_router_promotion_gate.py`：构造指标组合逐格测三态 verdict（全过/仅样本量不足/
  准确率不达标）；db recall 回归单独一格；`failed` 列表内容正确。
- `test_evaluate_router_shadow.py`：用注入的假 LoRA 客户端（固定输出）跑通全流程，断言
  报告 json 的榜单数字与手算一致、`context_dependent` 桶正确分离。
- 全量 `pytest -q` 0 failed/error，ruff 全绿。**真实 LoRA 的完整评测跑一次属于手工验证
  （CPU 上 129 条 × ~3.4s ≈ 7-8 分钟），不进 pytest。**

## 9. 手工验证

1. 真实跑 `evaluate_router_shadow.py`（真基座+真 adapter），产出完整报告；抽 5 条逐一人工
   复核脚本记录的双方判定与手工单条推理一致。
2. 核对报告里冻结 eval 的三个 checksum 与 V1 `router_policy_v1.1.md` §2.1 记录逐字符一致。
3. 若线上已有 ≥1 条标注，核对线上指标段与 Batch 2 API 返回一致；若无标注，确认该段显示
   `labeled_sample_count=0` 且 accuracy 为空（不是 0%）。
4. 把报告全文交业主审阅——**这份报告本身就是本计划的最终交付物**。

## 10. Gate

- [ ] 冻结 eval 逐字节引入且自校验测试常绿
- [ ] Promotion Gate 三态判定测试全绿；db recall 铁律单测在位
- [ ] 真实评测报告产出，checksums/caveats/三态胜负清单齐全
- [ ] 全量测试 + lint 全绿；零行为变化（Flag 默认值与路由决策零 diff）

## 11. 阶段报告格式

`docs/reports/router-shadow-flywheel/batch5_report.md`：评测报告链接 + 摘要、与主计划 §4.3
两个"不可比"数字的正式替代结论、Promotion verdict 及业主下一步选项（授权 override 立项 /
先重训再评 / 停留 shadow 继续攒数据）。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。本批验收后，是否进入"LoRA override
主路由"由业主基于评测报告单独决策，不属于本计划。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1-4 已由 Claude 复核并提交，
> **且主计划 §12 第 1 项（评测基准版本）已获业主书面确认**。

```text
# Codex 任务书：Router Shadow Batch 5 — Shadow 评测与 Promotion Gate

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 5（本计划最后一批），做完即停，
等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/router-shadow-flywheel/00_master_plan.md（重点 §4.3、§6、§12 第 1/8 项）。
2. 通读 docs/plans/router-shadow-flywheel/05_evaluation_promotion.md——本批唯一实施依据。
3. 确认业主已书面确认评测基准（工单开头前置条件）；未确认立即停止并报告。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰；V1 仓库只读（fixture 是逐字节拷贝，
  拷贝完成后与源文件校验 sha256 一致并记录）。
- 禁止 git add / git commit / git push。
- 零行为变化：不改任何 Flag 默认值、不改 decide_route、不让评测代码进入任何请求路径。
- 冻结 eval fixture 拷贝后不得做任何"清洗/修复/格式化"；自校验测试必须重算 file_sha256 与
  meta 比对。
- history_context 非空用例单列 context_dependent 桶，不进主榜也不丢弃。
- Shadow 离线调用复用 Batch 1 的 prompt 构建/解析，不得另写一份。
- labeled_sample_count=0 时线上指标段 accuracy 必须为空值展示，绝不是 0%。
- 报告必须含：三 checksum 逐字复述、per-route P·R·F1、双 confusion matrix、三态胜负逐条
  清单、Promotion Gate 逐项判定、强制 caveats（hybrid 小样本/离线口径限制/clarify 语义差异）。
- 后端测试用 apps/api/.venv/Scripts/python.exe -m pytest；真实 LoRA 全量评测放手工验证，
  不进 pytest。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- 全量 pytest 全绿；ruff 全绿；git diff --check 无输出
- fixture 自校验、Promotion 三态判定、假客户端全流程测试全绿
- 真实评测报告产出并附于阶段报告；工单 §9 手工验证 4 项完成

## 交付物
1. 代码 + fixture + 测试（工单 §5/§8）。
2. 真实评测报告（eval_{date}_{adapter}.md/.json）。
3. docs/reports/router-shadow-flywheel/batch5_report.md（格式按工单 §11）。
4. 停止，等待 Claude 复核。
```
