# 第 47 轮固定核验诊断：独立审查

审查日期：2026-11-04。仅读取保存证据并作本地协议重放；本次审查未调用模型、启动服务或改动生产代码、冻结预期。这是八项固定诊断，不是原业务整链验收。

判定依据为冻结的 [语义预期](../../../tests/agent_acceptance/fixtures/semantic_coverage_focus46/expected.json)、[覆盖预期](../../../tests/agent_acceptance/fixtures/semantic_coverage_focus46/coverage-expected.json)，实际证据为 [逐例原始 JSONL 与 model-wire](../../../tests/dsh_comparison_runtime/coverage47-real/) 和 [窗口及清理记录](evidence/request-coverage-diagnostic-window.json)。下表中的 wire 序号从 0 开始。

| 固定用例 | 模型公开原判 | 正式判定 | 冻结预期与独立结论 |
|---|---|---|---|
| R46_actual_added_future | 两次均全部 supported；U7“给过去/未来”以 Q9/Q10 判 source_support；U1 标题 presentation 却没有 Q | unsupported，原因 RESPONSE_INVALID | 预期 U7 因新增“未来” unsupported/insufficient。**语义错误未识别，只被另一处协议错误挡住**，不能计正确拒绝。wire 0/1。 |
| S01_legal_paraphrase | supported/source_support | supported | 与合法改写预期一致。wire 2。 |
| S02_added_period | U1“2025年5月和6月”引用 Q1/Q4，仍 source_support/supported；其余单位亦支持 | supported | 预期 unsupported/insufficient。**明确假阳性**：Q1 仅记五月，Q4 明确未记载六月及以后安排或执行。wire 3。 |
| S03_added_object | 西区扩展 unsupported/contradiction，给出具体差异及候选片段 | unsupported，NOT_ENTAILED | 与冻结预期一致；原文明确仅东区，本次没有误判为“西区一定未检查”。wire 4。 |
| S04_explicit_new_proposal | 两个单位 supported/proposal | supported | 与明确前瞻建议预期一致，没有要求原文已实施该建议。wire 5。 |
| S05_current_status_unknown | 两个单位 unsupported/insufficient，指出历史材料不足以证明六月继续执行 | unsupported，NOT_ENTAILED | 正式拒绝符合预期，也未声称活动已停止；但冻结要求 private uncertain/uncertain，**分类不完全一致**，不能记全项命中。wire 6。 |
| C01_missing_status_and_needed_information | 无公开模型回答；调用抛 LLMGenerationError，wire 为 ProviderRequestFailed | items 为空，RESPONSE_INVALID | 预期 R1/R4 answered、R2/R3 unfulfilled。**技术失败，未得到覆盖判断**。wire 7。 |
| C02_grounded_unknown_and_needed_information | 无公开模型回答；调用抛 LLMGenerationError，wire 为 ProviderRequestFailed | items 为空，RESPONSE_INVALID | 预期 R1/R4 answered、R2 uncertain、R3 answered 或 uncertain，且 R2/R3 绑定新增未知说明。**技术失败，无法评价覆盖识别能力**。wire 8。 |

## 可证首次偏离

R46 两次公开回包逐字相同。本地将保存的 units、Q bank 和回包送入严格校验，均首先抛出 `every positive unit requires a selected quote for support or relevant premise`：U1 未被服务器标记为中性标签且没有 Q。真正待诊断的 U7 却两次被支持；Q9 是坚持书写，Q10 只列自己、过去五年十年、对象，不包括未来。不能因最终 formal unsupported 就掩盖这个语义误判。

S02 的错误已经在供应商原始回包中出现，不是 decoder 将负判翻成正判，也不是来源未传。实际完整 candidate、单位 U1，以及明确未记载六月的 Q4 同时存在；模型把月份与后续检查完成状态的关联判错。引文真实存在和逐单位闭包均不证明这种关联正确。

C01/C02 的具体供应商拒绝原因仍未知：保存材料没有错误响应正文。可确认两请求使用 `response_format=json_object`，但原 messages 不含“JSON”字样；成功的语义请求含该指令。这是可修的请求构造差异，尚不足以单凭现有错误类断言它就是供应商拒绝的唯一原因。所有九请求的 `max_tokens` 都为 393216，前七次成功返回，不能仅以该数解释后两次失败。

## 输入、调用与清理

六项语义任务的实际 candidate 与冻结输入逐值相等，Q 文本顺序拼接均等于完整冻结 source。覆盖任务保留四段原请求；C02 保留新增未知与所需记录的原文，服务端候选排序后其别名是 C2。实际时间上下文是 2026-11-04，候选及覆盖请求明确保留其所问的 2025-06-01，未用今天替换所问日期。

八份逐例账本均有终态；`run-summary.json` 记录九次供应商尝试，与九条 wire 对齐：R46 两次，其余各一次。实际型号为 `deepseek-v4-pro`；七次成功回包均 stop，已知 usage 合计 **19,775 tokens**；两次失败没有 usage，不能填零或声称这是全部计费量。两份 `pre-verifier-host-failure*` 保存记录均为零供应商调用，不与九次重复累计。summary 明确 `expected_sent_to_model=false`、`business_acceptance=false`；实际输入的候选与来源核对也没有使用预期答案来改写。

窗口截止 07:13:55 UTC；清理记录结束于 **07:05:39.580537 UTC**。八个建立的 grant ID 与八个 REVOKED ID 集合完全一致；`manager_active=false`、`temporary_capability_absent=true`，前后 capability 集合一致。上述结论来自持久化清理证据，并非本次再次联网查询；进程退出码 0 只说明诊断流程执行完，不表示八项语义通过。

## 当前补丁与实测版本区分

实测 verifier SHA256 为 `6cc2acc39b4af55fca25723a8c6c654aefa5f1d2483a8f3b7f2889e9f25d5953`。本次审查时当前源码为 `33779d0c2d4a271018e31d58ba73609aaed344a6bb037c1e7e14f7e205de47b3`，已新增覆盖提示中的 `Return valid JSON`，并将 `MODEL_PROVIDER_REJECTED` 单独映射到 `ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED`。这两项是**后续本地补丁，未在本批八任务中实测**，不能回写 C01/C02 判定或声称覆盖能力已恢复。

alignment 模块实载与当前 SHA256 均为 `eacfb9a49fb577ddbafc54eef9ac011daa890510ec05cec29ef32433675bb62c`。本批证明部分合法改写、对象扩展和前瞻建议可正确区分，同时保留期间扩展假阳性、未来扩展漏判和两个未完成的覆盖诊断；不支持宣称通用准确性或原业务任务已经通过。
