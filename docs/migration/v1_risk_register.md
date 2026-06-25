# V1 风险登记 / 实战问题统计（V2 不可退化清单）

> 来源：V1 `问题收集与解决记录.md`（2026-06-25 会话 11 条已验证问题）+ git `fix/feat` 提交历史 + router 评测闭环记忆 + 本会话调用链核验。
> 与"静态审计"不同：本表每条都是 **V1 真实发生过、多数已在 V1 打过局部补丁** 的问题。用途：① V2 回归集的事实依据（每条对应 `tests/evaluation/regression_cases_v2.jsonl` 一条用例）；② **不可退化清单**——V1 已修好的行为，V2 切换前必须用回归门禁守住。
> 状态：✅ 已修(V1 补丁稳定) / 🟡 部分缓解 / 🔴 结构性隐患(V1 只能症状性压制)。完整叙述见 Obsidian `V2版本_2.md`《实战问题统计》。

## 统计总览

| 子系统 | 问题数 | 🔴 结构性 | V1 已沉淀资产 |
|---|---:|---:|---|
| A 路由 / Router | 10 | 3 | I/O 强契约、冻结 eval v1.1、两阶段保护、`router_time_guard` 单一真源 |
| B 上下文消解 / 会话记忆 | 4 | 2 | `context_resolver` 受限分支、字段漂移守卫 |
| C 文档检索 / Retrieval | 5 | 1 | bge-reranker-v2-m3、牌号召回补强、低质 chunk 闸 |
| D 表格事实污染（核心痛点） | 5 | 3 | 表头优先、`ASPECT_TOKENS`/`_PP_TERM_RE` 单一真源、纵深防御 |
| E DB 查询 | 5 | 3 | slot 守卫、CJK 牌号正则、结构化前缀防剪裁 |
| F SSE / 答案合成 | 6 | 2 | meta/delta/done/error 内部事件、引用回填、空输出守卫 |
| G 文档摄入 / Ingest | 2 | 0 | xlsx 接通向量化、CID 乱码查表解码 |
| H 观测 / 飞轮 | 3 | 2 | query_event 落盘、pending→人工→转正闭环 |
| I 前端 | 3 | 1 | —（admin 静态页已恢复） |
| **合计** | **43** | **17** | — |

## A. 路由层

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| A1 | router 输出 schema 三套漂移、每换一版返工 | ✅ | 锁 `router_model_io_contract_v1.md` + codex 10 铁律 | 三 |
| A2 | router_4 prompt 拼法错 → 78%（应 93.5%） | ✅ | alpaca 拼法（单条 user、无 system）才对 | 三 |
| A3 | router_4 推理 3–9s 且 shadow 同步阻塞主请求 1.5s | ✅ | `max_new_tokens` 512→64；shadow 改后台异步 | 三 |
| A4 | doc/chat 抢 db 路由（带业务槽却被 doc-focus 抢） | ✅ | `_has_business_db_slot` 两处保护；82.95%→87.60% | 三 |
| A5 | db 信号/槽词汇缺失 → 回落 chat（运单/提货/配送/"销售量最高"） | 🟡 | 需扩 `detect_db_slots` 且配 doc/chat 正样本回归 | 三 |
| A6 | db→clarify 时间硬规则位置与降级不一致 | ✅ | 单一真源 `router_time_guard`；有其它可执行槽则保持 db | 三 |
| A7 | 应用市场二级分类 / doc 参数 query_type 错（0.47→0.84） | ✅ | commit `e2e4b58` | 四 |
| A8 | 知识事实问题没路由到 doc | ✅ | commit `94e015f` | 三 |
| A9 | eval/train 句式撞车 → 评测虚高 | ✅ | 独立 eval + `check_eval_train_isolation` | 八 |
| A10 | LoRA 仍 shadow；clarify 正样本=0、hybrid 仅 2 条 | 🔴 | 评测的是规则层；正样本需新流量采集 | 三/八 |

## B. 上下文消解 / 会话记忆

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| B1 | 跨轮订单"型号 pp 产品"被当全新 doc 问题 → 未找到 | ✅ | 牌号+订单指代+唯一活跃订单 → 继承订单走纯 db lookup | 二 |
| B2 | "继续查啊"伪执行（编"我会继续查找🔍"空头支票） | ✅ | 延续意图处理器：倒序找上条实质查询重执行 | 二 |
| B3 | query 改写改坏字段/实体（"提货"→"发货"、丢"pp"） | 🟡 | 字段/类目漂移守卫，锚点词必须保留否则回退 | 二 |
| B4 | 隐式改写致意图漂移（"宝武碳业呢"→"是什么"） | 🔴 | V2 须输出结构化语义、完整问题禁改写 | 二 |

## C. 文档检索 / Retrieval

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| C1 | rerank 一直 shadow，生产用最弱词面重排；冷启动 6.3s | ✅ | 切 live；冷启动一次性，预热后 ~150ms | 四 |
| C2 | 牌号召回不足 | ✅ | commit `cc8db89` | 四 |
| C3 | 碳纤维型号清单未优先表头 | ✅ | commit `8c79185` | 四 |
| C4 | 低质量 chunk 进索引 | ✅ | commit `171c30b` | 四 |
| C5 | CID 乱码 PDF 无法解析 | ✅ | commit `1dfe980` | 四 |

## D. 表格事实污染（核心痛点）

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| D1 | PP 问题答出碳纤维（主题串味） | ✅ | `聚丙烯` 误命中"聚丙烯**腈**"；修为 `聚丙烯(?!腈)` 收敛进 `_PP_TERM_RE` | 四 |
| D2 | 问"用途/优点/特点"→ 塌缩成牌号清单（通病） | ✅ | 加 `ASPECT_TOKENS` + 纵深防御 | 四 |
| D3 | bound-KB 型号查询缺结构化产品清单 | ✅ | commit `ca4e16c` | 四 |
| D4 | 关系问题/泛化清单主语被丢 | ✅ | commit `3053465`/`53db1bd` | 四 |
| D5 | **跨企业表格行混入（"新创碳谷型号"串其他企业）** | 🔴 | V1 后处理"补行补列"治标；V2 须解析期做对 + Table Fact Index 行级隔离 | **四（重点）** |

## E. DB 查询

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| E1 | 订单价格列混入文本、重复行（`RD0792504250068`） | 🔴 | SQL 生成与字段解释未解耦；V2 须 `db_result_dto` + 重复行治理 | 五 |
| E2 | 缺字段（"生产基地"）硬猜、未明确降级 | 🔴 | 展示层替数据层兜底；V2 须 `missing_fields` 显式降级 | 五 |
| E3 | `_parse_flexible_query` 规则+正则+模型混用丢字段 | 🔴 | V2 拆 `intent_to_slots` 独立层 | 五 |
| E4 | CJK 牌号正则 / LLM JSON 类型矫正 | ✅ | commit `5d1e1b1` | 五 |
| E5 | 结构化表格数值被 ResponseBuilder 剪裁 | ✅ | commit `032b5dc` | 五 |

## F. SSE / 答案合成

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| F1 | `answer_composer` JSON 解析偶发失败 + 引用回填异常 | 🔴 | "先生成再猜修"；V2 须 grounded DTO | 六 |
| F2 | 流式引用只能流式**结束后**回填 | 🟡 | `[n]` 角标需完整文本；V2 协议化为 `citations` 末事件 | 六 |
| F3 | doc 结构化快路径不走 LLM（未文档化隐藏分支） | 🟡 | V2 须显式建模为一种 route | 六 |
| F4 | 空输出守卫 <10 字符判为空 | ✅ | `STREAM_MIN_OUTPUT_CHARS` → `llm_empty` + fallback | 六 |
| F5 | 双入口流式契约（`payload.stream` + `Accept`） | 🔴 | V2 冻结单一 SSE 契约 | 六 |
| F6 | intro/列表 fallback 间隙（主语缺失答非所问） | ✅ | commit `094dfa1`/`28caa1d` | 四/六 |

## G. 文档摄入 / Ingest

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| G1 | xlsx 上传只进 MySQL 不向量化（用户实测报障） | ✅ | commit `763bdbf` | 四 |
| G2 | 混合 RAG 输入解析不稳 | ✅ | commit `dab8829` | 四 |

## H. 观测 / 飞轮

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| H1 | query_event 请求结束统一落盘，中断/流中错误丢 span | 🔴 | V2 须 span 级、partial 也留 | 八 |
| H2 | 飞轮 pending case schema 未版本化，旧噪声反向拉偏 | 🔴 | 旧 train 18/28 撞 eval 被隔离；V2 须 `schema_version` | 八 |
| H3 | shadow route 与实际 route trace 不一致 | 🟡 | V2 须 trace 区分 shadow/live | 三/八 |

## I. 前端

| # | 问题 | 状态 | 根因 / V1 处置 | V2 修复包 |
|---|---|:--:|---|---|
| I1 | admin 静态页误删致 `/admin` 500 | ✅ | 本会话从 git 恢复（路由仍 serve + README 仍记录 → 判误删） | — |
| I2 | `MessageBubble.vue` 单组件渲三形态易炸 | 🔴 | V2 须稳定 MessageDTO | 七 |
| I3 | 引用胶囊/抽屉两套逻辑、source-id 不稳会错链 | 🟡 | V2 须统一 `CitationItem` 单一事实源 | 七 |

## 方法论（V2 工作纪律，已写入 AGENTS.md 铁律 1–2）

1. **修模式不修实例**：怪输入先进飞轮当 bad-case，累积成通病才动核心代码，禁特例 `if`。
2. **纵深防御 + 单一真源**：守卫多层，判定 token/正则收敛成一个常量。
3. **换模型先实测 prompt 拼法**能复现离线分再接线。
