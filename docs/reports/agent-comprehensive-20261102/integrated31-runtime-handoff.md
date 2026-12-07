# Integrated31 受影响文件链复验

用户新批准仅原文件最多 15 分钟，固定截止北京时间 2026-11-03 12:29。本轮复用 29 R1 的已交付分析，只执行原 R2 一次；不是同版本从头重跑三轮。29 R1 document-only 草稿在本次 domain 归一化下离线等值证据由实现方保存。

## 结果

R2 普通员工 API 于 12:18 开始，20.512 秒结束：3 次主模型、0 次核验，31,469 tokens，AGENT_MODEL_CALL_LIMIT，无文件。实际顺序为 read_attachment → submit 非法 JSON → submit 修正 JSON 但缺必填字段。第二主调用字符串内部引号未转义，JSONDecodeError line 1 / column 275 / pos 274；原诊断进入第三主请求，第三次 JSON 合法，但 `claims[0]` 拒绝 `records require statement kind and source type column`：模型声明 fact，遗漏 source_type_column，亦无 supplementary_columns。本次不符合上一轮无歧义错位字段兼容条件，保持拒绝；不能称新兼容逻辑已在真实请求触发。

本轮候选包含 9 行，3 条补充内容已进入，但未通过 DTO，无 NLI、无可交付基表。停止 R3，不借旧文件、不增加预算、不自动重试。原 29 R1 的限定词准确性问题仍保留，不把复用视为重新通过。

全部实际业务模型为 Pro、thinking disabled、reasoning tokens 0；主预算仍 3 次/300 秒。实际 request release 为本轮临时发布 `76dfecb1559c4cdd8c1d768bb234c969`。6 个唯一正常发布合成探针通过，回退正常重测另列；探针完整用量不可取得，不记零；业务货币价格未返回，不估算。

## 权限、加载与回退

正式附件下载字节和本地原件 SHA256 均为 `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`。actor、原会话和 `att_9336fe5fda934037b92138d03fe8c1e2` 未变。仅临时赋予既有 egress 管理角色，为此原 ref 的 answer/attachment_analysis 两用途创建到 04:29 UTC 的精确许可，随后立即 DELETE 撤角色。前置一次 helper 在读取角色列表缺 capability_keys 时退出，发生在任何权限 mutation 之前；改为正式 capabilities GET 后实施，未扩大权限。

仅同步 `attachment_analysis_draft.py` hash `dd48c051396a21cdb61bc4e261e5fcb12f31e48f669098a616fa8e32eeda119c`。其它 5 个相关模块 root/快照保持 29 原 hash；自有 API PID 24276 的 6 模块实载核对一致，health 200。共享服务、数据、代码未动。

业务结束正常回退至 `58f496bc164645f2a0083fe5b92b1ec1`（activation 31），与原 base `bead626ffe0947208d5162d963965415` 配置语义一致；草稿恢复、管理能力仍撤销。8 个旧下载抽查均 HTTP 200/hash 一致，历史 HTTP 200，旧 19 文件本地 mtime 不变。31 无新文件，因此没有 R3 的逐格、格式、完整筛选或运行三态验收。

完整证据为 `evidence/dsh-comparison-integrated31-*`，包括 window-renewal、source-manifest、loaded-proof、发布/回退记录、R2 API/SSE/state/history/model-wire/costs、offline-errors，以及独立审查 independent-review。失败保持，不执行新材料/DSH/其它变体，服务保持在线。
