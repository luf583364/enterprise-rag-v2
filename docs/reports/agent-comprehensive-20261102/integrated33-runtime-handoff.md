# Integrated33：一次原R1内容失败，依赖停止及清理完成

**本批次真实结论：未通过。** 用户随后明确批准仅原文件最多20分钟的一次从头三轮，保守固定截止北京时间13:46，业务守卫13:45。仍用原会话、原ref及原hash，重新发送原R1，不复用29首答。父任务逐轮独立审查；R1内容失败后立即停止R2/R3，没有重发、另开批次或人工修改历史。

## 唯一业务请求与具体失败

普通员工 API 的 `integrated33-1` 用时33.474秒，3次主调用加6次独立核验，共9次实际模型请求、51,136 tokens，reasoning tokens为0；全部实际模型为Pro、thinking disabled，原每请求3主/300秒上限不变。取消守卫在请求前启动，实际提前结束，没有触发取消、没有迟到结果接受。实际网络模型release为 `10ab14efa77d4bf0a37c4ac44c2ecc57`（activation34）。

最终概览原文为“主要包含五个主题”，紧接着实际只列四项，原文也只有四个主题标题。独立核验却给supported，是明确数量错误及漏检，不能以ready/completed当内容通过。其它四栏目和补充建议虽已交付，仍不抵消该错误。原“五个主题”保留在SSE、state、持久history和只读员工页面证据，未人工修正。没有R2/R3、没有本轮文件，也没有本轮表格修订真实验收。

发布前6个唯一正常必需合成探针全部通过，正常回退的合成重测也通过，本批次没有回退重试。探针属于正常配置门禁，成本与唯一R1业务量分列；其完整token/货币成本未取得，不计为零。不以本地87项检查或已加载代码代替本轮用户结果。

## 提前结束、许可撤销与最终状态

原件内容已通过本地字节和正式附件下载核对，SHA256 `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`，仍为 `att_9336fe5fda934037b92138d03fe8c1e2`。开始前只给该ref的answer与attachment_analysis续精确许可至05:46 UTC，并立即撤销临时管理角色。

R1失败后正常回退模型配置与原草稿，当前active `6b5f2255a75b473eb4c12879793a80de`、activation35，与原base `0831b378ab604b9f95932ded95cf0bb8` 配置语义一致。为必要清理短暂恢复既有管理角色，以正式expected_revision接口把本轮两条exact grant提前置为REVOKED，随后立即DELETE角色。只读数据库和角色API最终证明两grant均REVOKED、管理能力absent；没有续期或扩大资料范围。

10份旧产物抽查（含32部分表）下载均HTTP200/hash一致，历史HTTP200、旧19本地mtime未变。本实例没有accepted/running/recovering任务。代码33保持已加载，不自动回退代码；5198和共享服务未修改、没有新资料或额外业务请求。

本轮证据前缀 `evidence/dsh-comparison-integrated33-*`：window-renewal、发布/回退配置记录、R1完整API/SSE/state/history/model-wire/costs/watchdog、permission-cleanup、rollback-proof、handoff-proof，以及回退后只读页面。三文件来源/实载证明与准备阶段回退清单继续保留。五份聚合报告由父任务统一更新。

## 原加载准备记录（历史，后续业务状态以上文为准）

2026-11-03 12:55 完成独立 5128 加载检查。没有业务请求、模型探针、发布、角色恢复或许可变更；原件许可已过期，不能据加载成功执行资料测试。5198 及共享服务未重启、未修改。

仅同步三个批准文件，实际加载路径均在 `tests/dsh_comparison_runtime/ws`，API PID 13796、health 200：

| 文件 | 实际 SHA256 |
|---|---|
| application/bounded_chat_agent.py | `4b7335536ec71d6d5f8ffee48e62327a8418def02fd5f44ce72ac22610a9a536` |
| application/attachment_draft_review.py | `08d715bb36133f083bc0949a84f79c071da71c354dd95465711ba3c9d9be710b` |
| domain/agent_run/attachment_analysis_draft.py | `6b3bd6a90de74677f6b96fd9a31a02c36dc6babf191ec658842cdf7cb5fb3939` |

其它已控制的 32 文件 hash 无漂移。旧 review 未在启动时显式导入清单内，旧快照 hash 与 14/16 历史 manifest 一致；本次将批准模块加入测试启动显式导入清单，33 已直接核对实际 import 路径及 hash。

当前模型 active 仍为 `0831b378ab604b9f95932ded95cf0bb8`、activation33，draft revision56，草稿内容与 32 正常回退快照一致；`.env` 字节 hash 不变。临时管理能力已撤销，两条原件 answer/attachment_analysis 许可均在 04:29 UTC 到期。只读检查本实例全部 run journal，无 accepted/running/recovering 状态。

一次只读草稿对比错误使用 Windows 默认编码读取旧 JSON，造成显示名称假差异；改用显式 UTF-8 后严格结构相等，未修改配置。该诊断单独保留，不能误称实际配置漂移。

代码回退只涉及三个文件：备份位于 `tests/dsh_comparison_runtime/code-rollback/integrated33/` 对应仓库相对路径。按 `evidence/dsh-comparison-integrated33-source-manifest.json` 的 before_sha256 恢复这三个快照文件并仅重启自有 5128，即回到 32 代码；不改模型配置、草稿或权限。未实际执行代码回退。

父任务最终五文件本地回归 87 项通过，1 项已知根配置断言排除，原失败保留；该结果不等于真实用户验收。下一轮只有在新的明确原件授权后，才按计划一次从头 R1→R2→R3，不混用 29 首答；依赖失败停止，不另开重复批次，预算仍每请求 3 主调用/300 秒。

证据：[加载与配置证明](evidence/dsh-comparison-integrated33-loaded-proof.json)、[三个文件及回退清单](evidence/dsh-comparison-integrated33-source-manifest.json)。本轮状态是“代码已加载，真实复测尚未执行”。
