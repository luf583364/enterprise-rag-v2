# Bug 与异常清单

本轮没有修复。业务历史问题、当前观测问题、测试缺陷和环境阻塞分列；下面的数量不能相加当成业务缺陷数量。原始失败和复验日志均保留。100条用例没有判定FAIL，不表示产品没有Bug：已知问题缺本轮真实复验，测试夹具失败也不能直接判定对应业务失败。

## 历史业务问题：仍待受控真实验收

| 编号 / 影响 | 原问题及本次证据 | 当前判断 / 最小下一步 |
|---|---|---|
| H-01 / P0 / QA-01 | 固定KB、已发布PDF“5.3.2灰分上限”原候选被拒；见[原结项记录](../2026-10-25-recording-status.md)。本轮未获得可完整关联的原request、固定材料hash及标准答案。 | 已知问题未重新验收；先补齐原材料/版本/Trace，再单独确认原题、接收方及预算。不能拿附件阅读通过代替KB。 |
| H-02 / P0 / READ-02 | 原request `a6030158-72de-475a-b9c0-984892198ada`、`21b8f05c-e779-4aef-a51b-fa598615ca18`；路由13171/11390ms，工具125/62ms，失败模型完成阶段60032/60030ms。见[Trace摘要](evidence/trace-summary.json)、[当前只读响应](evidence/runtime-read.json)。 | 当前历史GET已正确投影failed及原因；这不证明分析成功。保留60秒预算，没有重试。需新诊断依据及一次明确许可后复验。 |
| H-03 / P0 / PPT-02 | trial `091e06e6-f7db-4917-8775-81246d0a3dfc`与`c494f594-99f0-4f53-9c03-d84ec91d3996`，分别6/5次历史模型请求，各一次60秒超时，无员工产物。原[记录](../skills-v1-synthetic/r3-20261025/ppt/README.md)、[本轮检查](evidence/offline-inspection.json)。 | 没有第三次试跑。两次pin不同，不能拼成一次成功；不可用简单PPT或坏样本拒绝代替三来源多页成品验收。 |

张三单问题、会议第2项在旧记录中已经关闭，本轮只标待回归，不重新宣称它们仍失败。上述11次PPT调用是历史事实，本轮新调用为0。

## 当前已复现的观测问题

**B-01 / P2 / 版本信息不足以标识运行构建。** 当前5100的`/healthz`与`/readyz`均返回`version=0.0.0`，两个包声明均为`0.5.1`；磁盘`apps/api/app/__init__.py`固定`__version__="0.0.0"`，health读取该字段。证据：[开始基线](baseline.json)、[结束采样](evidence/runtime-final.json)。影响：不能用健康版本准确区分部署构建，也不能证明当前进程加载了HEAD或磁盘修改。关联RUNTIME-03仍BLOCKED，未据此认定业务计算错误。后续应另行确定构建身份合同并修复版本来源；本轮未修改。

## 当前测试缺陷 / 验证链缺口

| 编号 / 影响 | 实际复现与定位 | 影响与后续验证 |
|---|---|---|
| T-01 / P1 | `test_office_skill_chat.py`的7个节点在publish前失败：`managed_skill_setup.py:117`读取`flags.office_trial_acceptance_v1`，夹具SimpleNamespace缺此字段。缩短目录复验仍同错。 | 受影响链含两种技能trial→publish→员工交付、旧pin、源hash改变、撤权、无工具模型及恢复失败。错误发生于夹具设置，不能宣称业务链通过或业务本身失败。修复测试夹具需另行授权，再复跑原7项。 |
| T-02 / P2 | `test_attachment_model_preauthorization.py::test_default_off_and_configuration_mirrors`断言local镜像也为false；当前local为true、example为false，符合负责人本机验证环境的配置要求。 | 测试把安全默认与本地启用混为一谈。应分开断言默认/example与本地意图，不能为了通过测试改共享开关。预授权具体允许/拒绝隔离测试另已通过。 |
| T-03 / P2 | `test_model_access_store.py::test_migration_preserves_roles_roundtrips_empty_and_refuses_history_loss`把0043角色集与head原样相等；后续`20261022_0057`按既有迁移给analyst/viewer加入`network.external_model.use`。 | 旧快照断言未涵盖合法的后续迁移；不能据此推断共享权限被本轮修改。本例只在隔离SQLite运行。需限定被测迁移范围或核对受批准增量后再回归。 |
| T-04 / P1 / 根因待进一步核实 | 原件OCR的allowed、cancel_at_send、logout_at_send三项均返回ATTACHMENT_PARSE_FAILED。诊断捕获实际链进入`PublishedGlmOcrEngine → send_glm_ocr_image → GovernedHttpClient`，未由预期FakeClient接管；本轮网络隔离拦截后产生MODEL_PROVIDER_REJECTED。 | 替身未覆盖实际传输链，不能证明实际OCR正确或错误，也不能扩大网络来让测试通过。应在隔离测试中把替身绑定到真实依赖注入点，再分别验证三个分支。三次诊断重复不额外算新缺陷。 |

完整nodeid、断言、调用栈见[测试索引](evidence/test-evidence-index.json)、[复验日志](evidence/recheck-console.txt)、[OCR原因](evidence/ocr-cause-allowed.txt)。仓库节点最终22个失败中，12个属于以上四类；另外10个属于下列环境隔离阻塞。

## 环境与验收器问题，不判业务Bug

- 9个`test_office_document_executor.py`节点及1个`test_office_dsh_agent_worker.py`节点需要启动子进程，被本轮审计隔离器拒绝；未运行成功的实际worker/进程树终止不能算通过。
- 初轮部分文件测试触发Windows深路径限制；59个有针对性的复验节点中51通过、8仍失败（T-01七项与子进程阻塞一项）。没有自动修改产品路径逻辑。
- 验收器先后修正了自身asyncio回环限制、临时目录边界、错误码断言、K2请求身份、下载测试拦截方式；原错误证据保留。这些不是产品修复，也不算新增独立用例。
- 开始至结束有7个跟踪文件hash漂移，另出现一份验收目录外的新决策文档；本任务写入仅在独立验收目录。见[完整差异](evidence/final-integrity.json)。没有覆盖或回退这些并行变更。
