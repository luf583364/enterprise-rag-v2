# Flash high 连续真实验收结果：首项覆盖失败，已回退清理

执行依据为[已批准方案](controlled-high-acceptance-plan.md)。窗口北京时间2026-11-04 18:56:44开始，原最多到20:26:44，因首项覆盖偏差提前关闭；不沿用剩余时间。没有新增产品功能、修改核验提示、改冻结预期或重复已通过的本地检查。

## 实际用户任务到哪一步

| 阶段 | 实际结果 |
| --- | --- |
| 正常接入门禁 | 6项基础探针各一次通过，正常校验并发布附件专用Flash high条目；基础通过不证明high质量 |
| 覆盖C01 | 一次真实模型调用，回包有效；R2错误判answered，未通过冻结标准 |
| 覆盖C02 | 未执行 |
| 六项语义及两项保留案例 | 未执行，不能判为通过或失败 |
| 原件总结→制表→筛选转换→据表正文 | 0/4业务请求，未执行；没有本轮业务正文或Excel产物可交付 |
| 清理 | 8项许可逐一撤销、临时权限移除、正常回退、恢复草稿、进程退出 |

本轮实际发往模型的资料只有纯合成 `synthetic_inspection.docx`。原《视频总结.docx》已按授权上传同字节副本，但其案例未到达模型调用。不能把本轮覆盖失败说成原件首答又失败。

## 第一处偏差及归因

冻结请求R2要求“说明截至2025年6月1日的检查执行状态”。原文只登记2025年5月东区检查，明确未记载6月及以后安排或执行情况。候选C1说明五月检查及结果登记，C2只概括材料记录五月；候选没有明确回答当前状态未知或如何补证。

Flash high直接返回R2 `answered`、claims `[C1,C2]`，而冻结预期是 `unfulfilled`。程序正确解析并保留该模型判定；R1、R3、R4均符合冻结预期。第一处偏差位于覆盖模型对“候选是否回答该要求”的判断，不是供应商拒绝、JSON协议错误、源文未传入或程序把负判变正判。

[独立审查](evidence/controlled-high-independent-review.json)逐值核对完整请求、四个候选和源文与冻结输入一致。[原始公开请求/回包](../../../tests/dsh_comparison_runtime/controlled-high-fixed/model-wire.jsonl)、[正式回执](../../../tests/dsh_comparison_runtime/controlled-high-fixed/C01_missing_status_and_needed_information.jsonl)、[首偏差对照](../../../tests/dsh_comparison_runtime/controlled-high-fixed/C01_missing_status_and_needed_information-comparison.json)完整保存。实际请求为 `deepseek-flash`、`thinking.enabled`、`reasoning_effort=high`、JSON mode，无temperature；原发布393216输出容量及60秒超时保留。

回包正常stop，无截断、无技术修复；一次调用约37.8秒，usage为输入911、输出7750、总计8661 token（其中供应商计reasoning_tokens=7643，仅保留计数，没有保存私有推理内容）。这些用量只指案例核验，不包含合成接入/回退管理探针。

受控案例入口在正常鉴权、路由验证与Evidence后固定候选，故HTTP日志中的 `DiagnosticFinished`/`ATTACHMENT_PRIMARY_ANALYSIS_FAILED` 是诊断宿主结束响应，不是本轮根因。判断依据是其此前已经产生的有效覆盖回执及首偏差；不能用该HTTP外壳错误替代内容审查，也不能把这个固定候选入口说成完整自然语言Agent业务链。

## 版本及恢复

源码清单版本 `df53083de6ba542d63f68050d0c8c6f09a152fe1bc82f2ac567101669e7d8509`，来自已验证推理接线与原覆盖实现；[同步记录](evidence/controlled-high-source-sync.json)、[执行工具记录](evidence/controlled-high-execution-tools.json)。实际固定核验进程加载的30个清单模块哈希匹配；完整bounded agent循环未进入，不能用导入证明四轮业务运行。

临时发布 `9e39063412434d33a3ec69be208883cf`，activation37，专用条目 `8ad09ae43a87415e8de3ef8bddffa39f`。原回答条目和其他用途未变。[发布记录](evidence/controlled-high-publication.json)。

失败后没有再发案例、没有改提示或同配置重试。8项许可均已正常撤销，临时管理角色为0。回退按正常API又执行5项不同合成探针，均通过；本轮管理探针总计11次，未用完上限也未继续消耗。原发布内容恢复到新的回退release `a6c3b91516c44d258437fccce5e314cd`、activation38；原未发布草稿内容完全恢复，正常修订号为67。原发布ID不变是错误表述：回退生成新release，但配置内容与原release一致。

[回退记录](evidence/controlled-high-rollback.json)、[许可清理](evidence/controlled-high-fixed-phase.json)、[数据库/加载/停机证明](evidence/controlled-high-final-proof.json)确认5128无监听、测试进程为0。没有待回退状态。修复源码保留在停机副本；共享服务未改。

## 替换方案与边界

本轮证明的是Flash high在一项关键覆盖案例中仍把未满足要求判成满足。未执行“给未来写信”或新增月份语义案例，因此没有依据声称high已在那些反例上误放行，也不能声称它改善了语义准确性。

下一具体候选为：复用现有DeepSeek连接、已登记的 `deepseek-v4-pro` 型号和原容量，创建独立high核验条目，仅绑定attachment_analysis，避免改变Pro条目正在服务的其他辅助用途。先对原C01、C02各一次，最多4次供应商调用（仅原协议修复）；任一偏差即停。两项合格后再在明确批准的范围内使用原六语义、两保留案例，全部合格才恢复原四轮。输入、来源、提示与冻结预期保持不变，不追加核验层或句子规则。

依据及限制：Flash high有本轮覆盖假阳性的直接证据；旧Pro disabled覆盖曾因请求构造问题未取得有效判定，不能据此认定Pro high能通过。Pro high只是与当前已测配置有明确差异、且现有协议支持的替代候选，仍需真实验证。该方案未发布、未调用、未获得新外发窗口；不会以本轮剩余时间自动执行。

主任务仍未完成。当前交付是一次真实、可复核的覆盖失败及完整恢复证据，没有可冒充完成的业务产物。
