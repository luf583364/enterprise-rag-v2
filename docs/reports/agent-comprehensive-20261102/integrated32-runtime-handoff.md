# Integrated32 受影响文件路径复验与最终清理

仅原文件，复用 29 R1 的已交付分析；本轮只发送原 R2 一次，不是同版本完整三轮。原许可截至北京时间 12:29，不续权、不恢复管理角色。唯一同步 domain `attachment_analysis_draft.py` hash `d3fe52e17fcdfed6d962d3ad1991a1a1fc26925fd05519161f4556354f5725f4`，其余相关 hash 保持 29/31 版本，实载 PID 14068、health 200。

R2 用普通员工 API，调用前已启动独立精确 run 取消守卫，硬停止点 12:28:30。请求在 12:26:04.155 完成，早于硬停止；守卫未触发，没有迟到结果接受，也不冒称实际取消已发生。仍为 3 主调用/300 秒上限，实际 2 主 + 5 核验，共 35,571 tokens，19.645 秒，Pro/thinking disabled。正常发布缓存探针有效，validation ready，本轮发布前新增 probe 为 0。

R2 得到四列 4/5 行部分表，文件和正文明确披露一行已移除。保留独立思考的补充建议、坚持书写、背负问题前进、关注当下小事。被移除的是“通过第三视角讲述自己的经历，提高复述能力 / 用第三人称（如做梦般）复述自己的经历 / 原文明确”，核验称该关联未明确支持。29 R1 的日常复盘/定期训练频次也没有保留。因此必要建议覆盖不完整，按依赖规则未执行 R3；不能把文件存在或 completed 状态当整体验收通过。源码归一化本轮实际送入分析并生成文件，模型候选未用上一轮错放 supplementary_columns 的形式，保留真实差异。

本轮文件 SHA256 `362d1008e9b77adce4b9be37a94783584ffba1ecd6436506ba6ce1e11364b0e2`。原 29 R1 的限定词准确性限制仍保留；未重跑 R1、新资料、DSH、长文或冻结样本。

## 回退失败及正常恢复

第一次正式回退返回 HTTP 422。只读记录证实失败来自纯合成 Flash/query_understanding 探针 `2d38f8625c5648339abf3c5a0a170292`，响应为非法 JSON `{"ok":###"}`，错误 MODEL_PROVIDER_REJECTED。原失败批次和 raw 安全 wire 已独立保存，没有改解析、TTL、能力或通过状态。

父任务明确授权一次同参数正常回退重试。原正常回退流程全部门禁通过，失败探针的新 test `fcdc916ed21a4eb3852eca2bcf9a55bb` 为 passed；未单独绕过 gate。最终于 04:29:21 UTC 恢复配置，属于授权结束清理的合成门禁维护，没有超窗业务资料请求。active release 为 `0831b378ab604b9f95932ded95cf0bb8`（activation 33），与 base `58f496bc164645f2a0083fe5b92b1ec1` 配置语义一致，草稿恢复、管理能力仍撤销。

9 份旧/新产物抽查下载 HTTP 200/hash 一致，历史 200，旧 19 文件本地 mtime 不变。只读 DB 于 04:30:01 UTC 确认原件 answer 和 attachment_analysis 两条精确许可 expires_at 均为 04:29:00Z，现已过期；存储状态 ACTIVE 不覆盖有效期。没有续期。

完整证据 `evidence/dsh-comparison-integrated32-*`：source-manifest/loaded-proof、R2 API/SSE/state/history/model-wire/costs/downloads/xlsx/watchdog、rollback-failed-probes/wire、rollback-retry-probes、rollback-proof、final-expiry-proof。回退探针的完整 token/currency 成本不可取得，单列于业务量之外，不视为零。未做未发生 R3 的三态、逐格和格式成功证明。
