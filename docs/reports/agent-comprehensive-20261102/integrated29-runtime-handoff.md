# Integrated29 实际复测与回退

仅原《视频总结.docx》，同 22 会话及原附件；既有精确许可至北京时间 2026-11-03 12:10，未续权、未恢复管理角色、未接触新资料。两次实际请求均为普通员工 API，后续浏览器仅只读历史，不冒称页面发送。

## 结果与首次偏离

R1 32.066 秒，2 主调用 + 7 核验，41,900 tokens。四栏目完整；最终 View 和持久 plain history 均出现 `补充建议 · 读者`，实际建议为留出独立思考时间、减少即时 AI/流行语依赖、第三视角复盘与定期书写、允许背着问题前进并关注当下小事。核验真实输入已改为无损 canonical typed 对象，7 次返回均使用 supplied_group；独立审查确认 10/10 原文覆盖。原“一一对应”措辞本轮未出现，但线上效果漏掉“往往”限定，仍保留准确性限制，不据全部 supported 宣称完美。

R2 20.870 秒，3 主调用、0 核验，31,750 tokens，最终 AGENT_MODEL_CALL_LIMIT，无文件。实际 read 成功后，模型把来源类型列索引 3 填入 `supplementary_columns:[3]`，遗漏 `source_type_column` / `statement_kind`，提交 6 条原文行和 1 条综合补充行；原校验要求所标列每格为明确建议前缀而拒绝。第三主调用只给最后一行的具体做法加前缀，仍保留错误列索引，再次拒绝。补充内容此次进入候选，与 28 的候选漏建议不同，但没有可交付基表；按依赖规则未执行 R3，不借旧表拼接通过。

R2 helper 首次准备因本地缺少 session 指针在登录/HTTP 前退出。补齐同一已准备 session 指针后，helper 正常重新读取当前 revision，只发送一次 R2 业务请求。该准备错误单独存档，不记模型重试。

本轮业务共 12 次模型调用、73,650 tokens、52.936 秒。实际模型全部 `deepseek-v4-pro`，thinking disabled，0 reasoning tokens；主预算仍各 3 次/300 秒。6 个唯一正常发布必需合成探针均通过；探针和正常回退重测成本单列，完整用量不可取得，不计作零。货币价格未返回，不估算。

## 配置与证据

仅同步 verifier `3196efb2e3812dbe80e5ae7409e5675cbc3eaa59b018edeeb8986fe6f5dedf14`、projector `282ba2a49aefb12d379e531e34ed4ee0f27fea9e08b35fcb99a9802e053aceb4`。独立 API PID 6660，5 个相关模块实际加载 hash 与根已批准版本一致；最初 health 在 socket ready 前拒绝，后续正常管理 API 和业务前 health 均正常，已记录启动窗口。

两次请求实际 model_access_release_id `5f4c1e2c46544f36869a29e33b9f5122`。业务结束后正常回退至 `bead626ffe0947208d5162d963965415`（activation 29），与原 base `0c1925cde94b4b90a9f449368a554b33` 配置语义一致，草稿恢复，临时管理能力仍撤销。8 份旧产物抽查下载均 200/hash 一致，历史 200、旧 19 文件本地 mtime 未变；29 无新文件。

回退后真实员工页面只读确认来源标签可见，刷新前后正文存在，浏览器 errors=[]；截图 `evidence/dsh-comparison-integrated29-1-after-rollback-recommendation-visible.png`。没有本轮 R3 三态、逐格或格式验收，原因是 R2 无基表。

完整证据前缀 `evidence/dsh-comparison-integrated29-*`，含 source-manifest、loaded-proof、每轮 API/SSE/state/history/wire/costs、handoff-proof、rollback-proof、发布探针及回退记录。全部失败保留，未追加下一版本或新样本请求，独立服务保持在线。
