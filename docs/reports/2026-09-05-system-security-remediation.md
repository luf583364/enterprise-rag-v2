# 2026-09-05 系统安全修复验收

## 范围与结论边界

依据用户“根据已经发现的系统问题，进行一次彻底的安全修复”的授权，修复
`2026-09-05-system-audit.md` 中的 F01–F09。修复落在既有共享边界，覆盖同类输入、失败和
生命周期组合，不为“年休假”或某个附件增加特例判断。

工作分支：`codex/security-remediation-20260905`；基线 HEAD：`3d6a2ec7`。
开始时已有 20 个受跟踪文件修改和其他未跟踪资料，全部保留；本报告不将这些已有改动
归算成本次安全修复。未提交/合并代码，未重启当前服务，未改 `.env`、权限、知识库版本、
数据库结构或业务数据。没有新增依赖或能力开关。

当前状态：F01–F09 代码修复、故障复测、交叉复核与仓库回归完成；尚未部署到当前运行进程。
这不构成“系统不存在其他漏洞”或“生产环境已经验收”的保证。

## 逐项处理

| 审计项 | 共性修复 | 验证重点 |
| --- | --- | --- |
| F01 账号缓存隔离 | 身份代次同步失效，旧请求写入前校验；清理会话、正文、追踪和澄清凭证 | B 已加载后 A 的列表/正文/标题/登录/权限响应才返回，不能覆盖 B |
| F02 附件核验缺口 | 解释和建议也走独立 verifier；仅使用已验证前提的证据；移除仅凭前提通过的快捷分支 | 前提真实但结论有假数字、金额或无数字的虚构义务，均不能进入正式结果 |
| F03 部分失败丢失 | 检索投影、分库观察、合并、Analysis limitation、Delivery 状态和 SSE 警告贯通 | 单源失败/多源部分成功/核验超时/空响应/错误格式/预算不足；denied、cancelled 不被成功结果稀释 |
| F04 同步 I/O 阻塞 | 复用 AnyIO 有界线程池及 Starlette 同步迭代适配；保留取消检查和显式生成器关闭 | 选库、检索、DB、混合查询、Primary、普通对话流不在事件循环中执行阻塞调用；取消后不继续交付 |
| F05 会话串写 | 准备期锁定请求，捕获身份/会话并复核，删除目标会话中止请求；失败恢复草稿同样绑定原上下文 | 准备时切换会话、删除会话、取消旧流后发新流；原会话草稿/附件不能进入新会话 |
| F06 缺完成事件仍成功 | 解析器要求既有 done；EOF/网络断开保留已收正文并显示失败；结构化视图也显示中断提醒 | 空流、半截正文、错误事件后无 done、CRLF、末尾未分帧内容、已收到 AnswerView 后断流 |
| F07 澄清凭证丢失 | 普通 dialogue → business API 回传既有 clarification_resume，并按会话与身份隔离 | 第二轮带服务端原始凭证；结束、删除、换身份后不错误复用 |
| F08 错报无授权范围 | 按已有错误码分别映射选库服务不可用、无候选、授权拒绝/过期、版本问题 | 故障提示不再归咎于用户问题或权限；检索保持未执行，无未授权回退 |
| F09 中文逻辑 ID | 复用正式 KnowledgeBaseId 校验，物理索引制品仍做独立安全校验 | 两种语义选库读取路径支持合法中文 ID；路径穿越/非法制品 ID 继续拒绝 |

### 交叉复核追加的封口

- 状态合并先处理 `denied` / `cancelled`，再决定是否允许部分交付。
- 关闭外层聊天生成器时，使用显式关闭链，不能依赖垃圾回收清理底层 provider。
- 在同步 Primary 返回后的取消检查之后才调用 Delivery consumer，取消期间不触发后续回调。
- 发送失败后的 View 草稿恢复也属于请求生命周期，不能只修 store。
- 保留真实缺失/失败说明，但不将“未暴露来源新鲜度”这类元数据限制一律当成内容失败。

## 已取得的验证结果

- 后端 `app/tests` 全量：3877 passed，8 skipped，117 warnings，耗时约 18 分 34 秒。
  警告来自 Python 3.12 SQLite datetime 适配弃用，以及已有迁移测试的外键反射提示；没有测试失败。
- `tests/evaluation`：120 passed，31 skipped。跳过项不计入验收通过。
- 前端最终全量：97 个测试文件、493 tests 全部通过；`vue-tsc -b && vite build` 通过。
  前端本次修改的 17 个文件 scoped ESLint 检查通过。
- 全量运行期间补齐的最后改动另行复测：聊天/Primary/路由/Delivery SSE 组合 101 passed，覆盖同步线程边界、取消、关闭、错误语义，
  以及知识问答与附件全文/定向的 ready/partial 流输出。
- 附件 Analysis/核验/Delivery 相关：240 passed；相邻报告与导出：31 passed。
- 知识库相关：139 passed；加入拒绝/取消优先级后的针对性复测：22 passed。
- 独立后端复核组合：58 passed。上述针对性组合有重叠，不合并计算用例总数。
- 合成附件核验探针：原来只核验 finding 一次，现在总计核验三次；伪造的 999 天假期、
  999999 金额均不出现在正式视图；provider 超时产生 partial 与可见限制，不伪装成完整结果。
- 合成并发探针：300 ms 同步检索场景，20 ms 心跳从审计时约 300.3 ms 延迟降至本次约 35.9 ms。
  此数值是本机单次诊断，不是生产吞吐或延迟承诺。

正式新增故障回归位于：

- `apps/api/app/tests/test_chat_runtime_safety.py`
- `apps/api/app/tests/test_attachment_verification_failure_regressions.py`
- `apps/api/app/tests/test_knowledge_source_failure_projection.py`
- `apps/api/app/tests/test_profile_semantic_logical_ids.py`
- `apps/web/src/stores/chat.lifecycle.test.ts`，以及现有 auth/API/parser/MessageBubble 测试。
- `apps/web/src/views/DialogueView.lifecycle.test.ts`，验证 View 层草稿和附件异步回调。

所有修改的 Python 文件及新增后端回归的 Ruff 检查通过；`git diff --check` 通过。
前端新增测试 fixture 的类型缺项曾使构建失败，补齐正式 IdentityUser 字段后重跑构建与 auth 测试通过；
未通过关闭类型检查或放宽合同规避失败。

复测命令（仓库已有依赖；`--basetemp` 指向工作区独立测试目录）：

```text
# 在 apps/api 下
pytest -o addopts= -q --tb=short app/tests --basetemp <独立测试目录>
pytest -o addopts= -q --tb=short app/tests/test_chat_runtime_safety.py app/tests/test_chat_service.py app/tests/test_document_rag_primary_chat.py app/tests/test_route_plan_cutover.py app/tests/test_chat_delivery_view_sse_v1.py --basetemp <另一独立测试目录>
# 在仓库根目录
pytest -o addopts= -q --tb=short tests/evaluation --basetemp <独立评测目录>
# 在 apps/web 下
npm test
npm run build
```

## 生效、回退与未覆盖范围

1. 本次没有新开关；现有功能开关和授权边界均未改变。需要正常部署/重启 API、更新前端构建并刷新页面。
   不能仅凭本地源码已修改就认为当前运行进程已经加载修复。
2. 不改写历史消息、历史 AnswerView、知识库索引或权限；正式复测需要新请求。
3. 本地测试使用合成数据与受控依赖；未向真实数据库做故障注入，未批量调用真实付费模型，
   未替用户完成生产账号/网络/模型端到端验收。
4. 独立语义核验补上了已确认的旁路，但模型核验本身不是数学证明，不能承诺任意模型输出永不出错。
5. 同步驱动不能被安全地强行终止；取消后保留当前有界工作线程，等待原有超时/调用结束，
   再阻止后续步骤与输出。没有通过 abandon 创建无限制后台重试或遗留线程。
6. 安全控制不能通过关 flag 绕过。若某个实现需要回退，必须保留身份隔离、核验和显式失败这三类不变式，
   重新运行对应回归；不可恢复原来的“成功假象”。

本次按安全审查技能进行失败矩阵与边界复核，并按精简实现原则复用已有身份、事件、核验和线程池机制；
没有增加新的全局状态框架、第二套事实核验器或替代执行链。
