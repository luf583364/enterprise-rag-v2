# 100条验收结果 · 2026-10-26

**100条已逐项记录：PASS 25，BLOCKED 75，FAIL 0，NOT_RUN 0，NOT_APPLICABLE 0。** PASS仅在所列允许层级成立：4条当前只读检查、1条历史候选离线检查、19条隔离机制检查、1条隔离浏览器下载检查。**本轮新增真实模型调用0，新增真实业务端到端通过0。** BLOCKED包括已部分测试但完整场景未完成，NOT_RUN为0不表示100条完整业务流程均已运行。这里不估算产品完成百分比。

本任务只测试和诊断，没有自动修复、改变共享配置/角色、重启服务、发布、提交推送或发送通知。测试文件和报告均写在本目录。正常登录/只读访问会留下会话与审计，因此不把本次描述为所有存储零写入。

## 交付物

- [100条逐项表](CASE-MATRIX.md)；[完整结果JSONL](case-results.jsonl)：原始步骤/预期、分类、实际、层级、证据及缺证。
- [Bug及异常清单](bug-list.md)：3个历史业务问题、1个当前运行观测问题、4类测试缺陷/验证缺口及环境因素。
- [未收尾清单](unfinished-work.md)：合同、候选、许可、环境、加载版本和待真实验收分别列明。
- [开始基线](baseline.json)、[结束完整性核对](evidence/final-integrity.json)、[原100条设计](evidence/test-design.txt)。
- [后端逐节点证据](evidence/test-evidence-index.json)、[批次账本](evidence/execution-ledger.json)、[前端JSON结果](evidence/frontend-results.json)、[精确合成夹具结果](evidence/exact-results.json)。
- [报告自检](evidence/report-validation.json)、[证据文件hash清单](evidence/evidence-manifest.json)：保留原始ID/分类/输入，检查100条顺序与计数、文件链接和证据完整性。

## 基线与实际变化

开始盘点时间为北京时间19:22，结束服务采样20:34；原始证据各自保留精确时间。分支`codex/enterprise-office-skills-v1`，HEAD `c9bc4377146f417715803001cfd493688850e9cf`。进入时已有大量未提交工作；没有覆盖或回退。

API PID48952，父进程3308，监听5100；Vite PID31780监听5173，结束时相同。健康及就绪HTTP200、版本均为`0.0.0`，磁盘两包声明`0.5.1`，详见B-01。这些不是loaded源码/配置证明。独立只读SQLite revision为`20261022_0059`，也没有冒充服务端同实例的DB身份声明。

模型release `72d2582b168441fda9ad0193aa96741a`，activation revision8；正式聊天菜单首次、重开、刷新后三次一致，共6个chat模型：GLM-5.1/5.3/5.2、DeepSeek V4.1 Flash 1017、DeepSeek V4 Pro 0813、kimi-k2.6，未混入OCR/embedding。菜单一致只证明目录，不证明调用成功。[截图](evidence/model-menu.png)

磁盘`FF_V2_ANALYTICS_SUMMARY_EGRESS_V1=false`；managed instruction、office trial acceptance、office natural language plan、attachment model preauth均true；governed logistics reports为false。手册中的部分false前提已经过时。本轮`.env`哈希保持`a2510d0ff599aadb55cc0ff15a196c4afc2871752d65e9340a8c4831645dbd93`。

**3509个已跟踪文件前后hash核对发现7个文件发生并行变化**，涉及chat_model_sources、route_plan_service、context resolver/rewriter/working_memory、lf_metric_intent及chat_model_sources测试；另新增一份目录外决策文档。均非本次验收写入，HEAD未变。具体前后hash见完整性证据。已有未跟踪文件未全部做初始内容hash，所以不能承诺覆盖其所有漂移；本轮结果不能统一绑定到最终整个工作区或实际进程的loaded版本，RUNTIME-03保持BLOCKED。

## 优先项结论

- 附件超时：读取两个旧Trace，瓶颈在分析模型约60秒，工具仅125/62ms。当前历史已显示失败及原因；分析成功未复验。
- 固定KB：原候选误拒仍待原材料/Trace/标准答案补齐及一次许可；未用其他资料成功来替代。
- 三来源多页PPT：两个旧trial均超时，无可交付产物，本轮没有第三次调用或加预算。
- PDF 4a：rev2的trial/pin、XLSX/PDF/PNG hash匹配；两页分别27与137个非空单元格值均在PDF内，无越界文字，全页查看完成。正式selector仍无该候选。仅候选离线检查PASS。[第1页](evidence/pdf-page-1.png) / [第2页](evidence/pdf-page-2.png)
- 当前外贸看板：392540记录及分类数与本地冻结快照一致；只规范化等价UTC时间格式后比较，其余完整对象相等，文件sha256与发布指针一致。[证据](evidence/offline-inspection.json) / [看板截图](evidence/trade-view.png)
- 历史GET：重复响应相同，所选65条消息原始行前后hash一致；未补写旧记录。五层快照如实保留partial/限制，未伪造缺失步骤。
- 精确文件边界：CSV引号/换行、重复键冲突、伪扩展名、文件大小L−1/L/L+1、幂等K/K2、半包下载等在隔离边界检查。凡缺页面/完整历史链的项目仍BLOCKED，例如公式文本、HTML字面显示、选区合并和损坏DOCX。

## 回归执行与失败解释

| 批次 | 通过 | 失败 | 跳过 | 解释 |
|---|---:|---:|---:|---|
| 主批148模块 | 2349 | 73 | 3 | 2339秒；原始结果保留 |
| 补充16模块 | 312 | 0 | 0 | 137.5秒，动态循环/受控业务等 |
| 59节点定向复验 | 51 | 8 | 0 | 短目录、仅测试自身创建的回环端口；替换相同node原判定 |
| 仓库后端去重后 | 2712 | 22 | 3 | 共2737节点，不把复验重复累计 |
| 本目录聚焦诊断 | 1 | 3 | 0 | 幂等K/K2通过；3个OCR诊断是原失败重复，不计新缺陷 |
| 前端164文件 | 1547 | 0 | 0 | 36.26秒；单元/静态测试，不是164个浏览器验收 |

22个后端剩余失败：7个office聊天旧夹具缺配置字段、1个预授权配置断言过时、1个迁移角色快照断言过时、3个OCR传输替身未覆盖；另外10个需要子进程被隔离器阻断。3个跳过见原节点理由。**回归门禁未全绿**，没有把测试设施问题直接当成业务功能失败，也没有抹掉失败后宣布全部通过。

三个跳过分别为120个月nightly容量回归、已注明真实Agent验收另行执行的固定renderer流程、当前平台无法创建symlink的包逃逸检查；均未计通过。

额外9个精确合成检查、实际浏览器半包/完整重下、HTML安全组件和PowerShell启动函数检查保留单独证据；这些辅助结果可以支持多例，但不增加100条总数、不增加模型调用量。后端网络/写入/子进程隔离器日志与早期失败尝试均保留。没有运行整个后端全仓或全部evaluation，也没有真实供应商验收；不能作为合并、发布或流量切换门禁。

## 按用例组

| 分组 | PASS | BLOCKED | 合计 |
|---|---:|---:|---:|
| QA | 0 | 3 | 3 |
| READ | 0 | 3 | 3 |
| WRITE | 0 | 3 | 3 |
| COMPARE | 0 | 3 | 3 |
| EXTRACT | 0 | 3 | 3 |
| SHEET | 0 | 3 | 3 |
| REPORT | 0 | 3 | 3 |
| PPT | 0 | 3 | 3 |
| MEETING | 0 | 3 | 3 |
| FILE | 1 | 2 | 3 |
| ROUTE | 0 | 3 | 3 |
| MODEL | 2 | 1 | 3 |
| AUTHFILE | 2 | 1 | 3 |
| OCR | 0 | 3 | 3 |
| SKILL | 1 | 2 | 3 |
| RBAC | 1 | 2 | 3 |
| SALES | 0 | 3 | 3 |
| LOGISTICS | 0 | 3 | 3 |
| TRADE | 1 | 2 | 3 |
| LOOP | 3 | 0 | 3 |
| RECORD | 3 | 0 | 3 |
| EXPORT | 2 | 1 | 3 |
| SCHEDULE | 3 | 0 | 3 |
| RUNTIME | 0 | 3 | 3 |
| EDGE | 6 | 22 | 28 |

## 按实际证据层级

| 验证层级 | PASS | BLOCKED |
|---|---:|---:|
| live-required | 0 | 26 |
| isolated-partial | 0 | 35 |
| historical-read | 0 | 2 |
| contract-gap | 0 | 9 |
| offline-read | 1 | 0 |
| isolated | 19 | 0 |
| live-read | 4 | 0 |
| read-partial | 0 | 2 |
| baseline-drift | 0 | 1 |
| isolated-browser | 1 | 0 |

`live-read`是当前授权只读；`offline-read`是历史产物本轮重新检查；`isolated`/`isolated-browser`是隔离机制；`isolated-partial`等均有明确缺失步骤。判断时间不是原请求时间，null ID表示本层没有产生/没有采集，不能编造。源码定义hash是夹具定义参考，不冒充业务文件hash。证据索引内测试是补充覆盖，不表示每个相关节点都属于该用例的一次完整执行。

本轮完成的是可审查的测试记录与诊断。下一步最小决定见未收尾清单；未测完整链、阻塞和替身通过均未计作真实业务验收通过。

## 验收后清理

按负责人要求，已删除本轮20个临时脚本/测试配置及 f、r、scratch 三个临时目录（1153个文件）。报告、原始结果、截图、日志和证据夹具保留并核对hash未变。原证据清单与报告自检记录描述清理前状态，其中已删除脚本不再可运行；详见 [清理记录](cleanup-record.json)。产品代码和原有测试未改动。
