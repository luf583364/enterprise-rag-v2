# Integrated28 实际复测与回退

2026-11-03，北京时间 11:32–11:41。仅原《视频总结.docx》，沿用 22 会话、同附件及精确许可；不是干净会话。原件 SHA256 `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`。权限截止仍为 12:10，无延期、无新资料许可、无管理角色恢复。

## 实际结果

| 请求 | 入口 | 结果 | 主/核验调用 | tokens | 秒 |
|---|---|---|---:|---:|---:|
| R1 原分析请求 | 普通员工 API | 四栏目及补充建议均可见，但关系映射和限定词仍有语义缺口 | 2 / 8 | 45,413 | 37.593 |
| R2 原 Excel 请求 | 同会话普通员工 API | 候选 6 行全部原文类型，仅交付 2 行；本轮补充建议全部未进入候选 | 3 / 6 | 45,514 | 27.613 |
| R3 原筛选请求 | 未执行 | R2 缺少可用表达训练基表，按依赖失败停止 | 0 | 0 | — |

两次业务请求共 19 次模型调用、90,927 tokens，65.207 秒；实际全部为 `deepseek-v4-pro`，thinking disabled，reasoning tokens 为 0。主循环仍各最多 3 次、总期限 300 秒。货币价格响应未提供，未推算。正常发布用 1 次合成 Pro 核验探针并通过；回退的服务器重测另列，完整 probe token 用量不可取得，不记零。

R1 的补充建议确实包括记录眼前具体小事、每日一次第三视角复述并写信、轻松且非利益导向的线下接触。新的私有 `evidence_scope=supplied_group` 已真实使用，推荐响应为 acceptable。它修复了旧版返回非 canonical ID 的协议负担，不证明内容准确：本轮仍把并列对象写成“分别”对应，且线上联系方式效果漏掉原文“往往”限定。

R2 的第一请求真实 history 只有本轮 R1 问答和当前请求，完整包含补充建议与 Transformation context，无旧 R3。模型第一 submit 就只生成 6 条 fact；read_required 反馈后正常读取 10 块完整原文，再提交仍为 6 条 fact。实际 read 输出无 generated_tables。故补充建议丢失最先发生于模型候选生成，不是历史遗漏或核验后删除。核验又拒绝其中 4 行；部分理由要求表标题和用户指定列结构出现在原文，另有实际内容误拒嫌疑，交独立审查。交付仅“放下执念”“重过程、轻结局”，文件附明确 2/6 部分交付说明，不能称整个任务完成。

## 加载、回退及页面证据

唯一本轮同步 verifier SHA256 `f8ae0d9c38add62c2c89ff0fe8b0233f2083ee2aa8e8b001cd04ca9b214272e5`。独立 API PID 33588，5128/5198；其余本轮相关 3 个模块 hash 保持批准版本。详见 source-manifest / loaded-proof。两次请求实际 model_access_release_id 均为 `ca086b985f31440a95a3be8d8133064c`。

业务结束已正常回退至与 base `5834109dcf1149dd8bb7e230d91212ef` 等价的新 release `0c1925cde94b4b90a9f449368a554b33`（activation 27），恢复原草稿；临时管理能力仍撤销。9 份被核对的旧/新文件下载均 HTTP 200 且 hash 一致，历史 HTTP 200，旧 19 文件本地 mtime 未变。28 R2 文件 SHA256 `a5622dc87221df623f5d29f4dbc46c818d17b68f374107219441960544dfa67f`。

回退后真实员工页面仅做只读刷新、下载和终态折叠/展开截图，浏览器 errors=[]，前后各 1 个文件链接且 hash 正确。没有将此只读页面描述为 R1/R2 页面发送，也没有伪造未执行 R3 的运行三态或旧格保持验收。

证据均在 `evidence/dsh-comparison-integrated28-*`：每轮完整 API/SSE、state/history、model-wire、costs、R2 xlsx/downloads，`handoff-proof.json`，`rollback-proof.json`，以及 `-2-after-rollback-ui-history.json` / `-final-style-{collapsed,expanded}.png`。旧失败保持原样。未执行 DSH、长文、缺失或新变体，不追加下一版本请求。
