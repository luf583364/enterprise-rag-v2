# 首次共享 API 维护执行结果

2026-10-25，负责人对上一版具体申请回复“批准 A，必要时允许 B 回退”。**A 已完成，B 未触发。** 本记录仅覆盖该次共享维护，不恢复真实业务验收，不登记或发布生产技能，不迁移数据库，不切换模型。

最终机器记录见[result.json](result.json)：13:07本地又核对实际PID18740环境中的137项开关白名单、精确4a镜像和配置路径均匹配批准profile，完整源码投影仍为847f。该记录绑定本次各原始JSON证据摘要，未输出进程环境中的密钥。

## 实际操作与加载证明

| 项目 | 结果与证据 |
| --- | --- |
| 目标 | source `847f27ce3a6bbe6b533b0604f41633d643037f3f7ccdf6c1f4912afeb6e442ca`；包 `aa2f2c2c80d9bf0f81d95f554a0969374ff71e86401e93aff70c799804dccb0f`；profile `7d93d61f43e2ad56b30ef0c85986203036faad7ead034bc2a9bc52d384383583` |
| 停止前 | 全部2,766个受管理源码、配置白名单、完整目标/回退包及原位置22个本地资源匹配。无活动连接、活动聊天关联、办公/报告任务、当前定时报表或Office容器；详见 `preflight-*.json` 与 `stop-attempt.json` |
| 正常停止 | 12:52:10本地（04:52:10.519440Z），对已核对的旧API PID12068控制台发送**一次**CTRL_BREAK。旧API/stub/父shell退出、端口释放；无任务需要单独取消，无强杀、第二次信号或状态伪造 |
| 停止证据缺口及复核 | 原控制台没有生命周期文本，`stop-result.json`保留STOP_NO_FURTHER_SIGNAL。随后在实际启动器重定向日志中找到同PID的Shutting down、Application shutdown complete与Finished server process，并复核无清理错误/任务/容器；`stop-reverified.json`通过后才启动，未覆写原缺证记录 |
| 正式启动 | 12:55:19本地，冻结Python运行时、原`apps/api`目录、正式`-m app.main --no-reload`入口。启动器PID4688、实际API PID18740。保留原数据库/文件根，未覆盖源码；`launch-result.json`、`launch-prepared.json` |
| 就绪 | 首次观察health/ready均200为12:56:05本地。停止信号至该观察约3分55秒，**不是精确测得的不可用时长**；`poststart-readiness.json`、`poststart-lifecycle.json` |
| 完整性 | 13:02:25本地，启动后全部源码、冻结runtime/resources及封存文件集合再次通过，当前工作区无增删改漂移；实际进程命令/cwd/exe与新空pycache prefix对应。配合-B避免读取原相邻旧缓存，空prefix仍空；`poststart-integrity-state.json` |
| 前端与回退 | 5173/PID10820及创建时间未变，没有重启前端。未执行B或同源码功能降级；冻结包、dirty工作区、其他窗口修改均保留 |

原启动器的生命周期日志是 `logs/desktop-runtime/20261025T030502Z-33924/api.stderr.log`。新日志保存在私有运行目录 `artifacts/r2-release/maintenance-20261025T044236Z/`；报告仅摘取生命周期标记与摘要，不复制业务正文、凭据或提供方密钥。

## 正式读取与状态检查

- `poststart-http.json`：7个HTTP检查通过，包括health、ready、OpenAPI、直连及5173代理的授权会话列表。未登录会话/管理技能请求均401。三个历史DTO继续包含`office_skill_run`，与维护前一致，**不以字段存在单独证明新修复加载**。
- `poststart-owned-history.json`：另2个HTTP读取现有部署凭据自身的会话列表与一条历史，实际200、2条消息。该记录没有结构化Office结果；不冒充员工登录或Office历史业务验收。正文只在请求内存中处理，不保存到维护报告。
- `poststart-integrity-state.json`：只读库revision仍`20261022_0059`，模型release仍`b208a92474084ae497554a70959c4958`/activation6；采样任务状态和数量与维护前一致。Office运行0、活动聊天关联0、当前schedule0、Office容器0。没有执行迁移、模型切换、技能发布或人工改库；正常启动可有既有恢复/审计/清理写入，**不声称整个数据库零变化**。
- 当前生产代码只有聊天SSE，没有可独立订阅的只读状态SSE。为本次检查创建聊天会触发新工作，因此**没有执行共享SSE或模型请求**；原独立有限SSE/长期订阅/后台生命周期演练证据按原范围保留。手册中“状态SSE冒烟”不标通过，也不临时增加接口。

HTTP统计：维护前公共读取3次，启动后首次health/ready2次，正式冒烟7次，历史读取2次，共14次实际HTTP；其中两次健康路径检查与冒烟有交集，不算独立业务案例。0外部模型请求、0新Agent任务、0浏览器流程。没有重跑无关pytest/vitest；此前定向批次仍按原版本和范围引用。

## 配置、后续与限制

`FF_V2_MANAGED_SKILLS_V1`、`FF_V2_OFFICE_SKILL_EXECUTION_V1`、`FF_V2_OFFICE_WORKBOOK_COPY_V1`、`FF_V2_OFFICE_STRUCTURED_MEETING_V1`现有值均true，本次未新增或改写开关；启动进程采用已批准137项白名单、原受控配置及精确4a镜像。旧技能/任务pin没有被升级。配置或源码后续变化仍需新的受控加载，不能沿用本次摘要证明新内容。

共享代码加载及最小读取已完成；阅读/会议的真实业务成功仍引用独立合成证据，未在共享重复生成。PDF1.0.1/rev2继续draft；多页PPT真实可读员工交付、独立固定KB候选缺陷和后续通用提取合同仍按原清单处理。

回退B未使用。保留的a479候选可撤销相应源码变更，但会带回已列缺陷并可能影响Vite，不能撤销数据库/文件副作用或还原未知旧共享源码；真需回退时仍执行已批准的完整保全、无新漂移和停止守卫。

本次解决的是“已验证本地补丁尚未受控加载到共享API”。负责人独立判断能力未确认，仅留下交接点：源码/进程加载证明、授权读取可用与业务结果正确是不同证据；后续用具体真实业务门禁验证最后一项，不能把本次维护代替业务恢复批准。
