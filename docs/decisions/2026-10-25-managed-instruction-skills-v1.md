# 受管指令技能：安装与普通文本应用

负责人已要求按 DSH 生命周期研究方案实施；本 ADR 固定本轮最小承载范围，不扩大 Office、工具或数据权限。
研究依据：`docs/reports/2026-10-25-dsh-skill-lifecycle-study.md`。

## 问题与决定

现有管理台将外部 SKILL.md 一律视为待适配 Office 包，管理员必须构造任务试跑。
保留 ZIP/GitHub 封存、精确版本、授权、CAS、停用和审计，增加文本 `instruction` profile。
它只将方法应用于本轮用户文字；不创建 Office 任务，不授予脚本、工具、附件、知识库或数据库能力。
包只允许 SKILL.md 与 references 下 UTF-8 Markdown/文本；不支持项明确显示原因，不假装可执行。

## 接入同一运行主链

1. Query Routing 保留原有意图、确定性槽位、权限与路由优先级。显式指令选择只有原路由
   `conversation.social_reply` 才放行；不能借 Skill 将业务请求改成绕过 Evidence 的回答。
2. Execution 在现有普通聊天分支选择并加载方法。显式选择直接复核精确 pin；自动选择只给模型
   当前授权且模型范围允许的名称/用途摘要。模型只能返回候选 ID 或 null，服务端再核验。
   自动目录最多 32 个（与现有新增 package permit 上限一致），超过时明确要求手动选择，不截断猜选。
3. 命中后从封存包读取 SKILL.md 及 Markdown 链接的 references 闭包，校验文件 hash、缺失、
   越界、循环。不读取宿主路径、不抓取 URL、不执行资源。安装检查使用同一闭包验证函数。
4. 方法材料不是业务 Evidence；普通聊天 Evidence 路径保持不适用，不能生成“事实已核验”状态。
   现有普通聊天生成与 Delivery/SSE/会话保存继续使用原实现，没有第二条 Agent Loop。
5. 显式与自动选中后只使用当前用户文字；不把历史消歧正文带入提示词。包含 skill_package
   的旧回答不自动回送下一轮模型，防止旧许可恢复已停用方法。历史显示不被删除。

## 合同与控制面

- 不可变 `ManagedSkillVersionV1` 只对 instruction 采用 schema `managed-skill-version.v2`；
  v1 Office 字段/hash 算法保持，不给旧版本补字段改变身份。
- `ManagedSkillVersionStateV1.model_use_scope` 为 null / `intranet_only` / `configured_models`。
  指令发布必须显式提交 scope，按 pin + skill revision + state revision CAS 并审计。
- 管理 `/publish` 新增 `modelUseScope`。`configured_models` 除平台管理权还要求既有
  `network.egress_grant.manage`，它不创建模型许可或放宽实际目的地控制。
- 版本读投影 `publicationPolicy`: `instruction_check` / `office_trial`。前者检查通过即可开放；
  后者仍需同 pin 的 succeeded trial 与验证产物。指令不得伪造 Office trial 记录。
- 员工目录给出 `userInvocable/modelInvocable`，来自封存 frontmatter；
  `user-invocable: false` 禁止菜单显式选用，`disable-model-invocation: true` 禁止自动选中。
- ChatRequest 新增 `instruction_skill_selection: {schema_version: "instruction-skill-selection.v1", pin}`，
  与 Office `skill_selection` 互斥；附件、指定资料、报告/分析、业务 workspace、联网搜索和澄清续接均拒绝。
- 新来源 `skill_package` 与调用级 `SkillPackagePermitV1` 绑定请求主体、会话、精确包版本、
  当前 state revision、模型目的和目的地。摘要和正文均受控，不冒充 public_web 或用户输入。
  每次模型实际发送前重新检查已启用、当前版本、人员授权和模型范围，变化时停止。
- 根文件与实际引用文件 hash 记录在现有运行 Span；会话私有模型来源元数据保留 skill pin hash。
  不新增正文日志，不以执行加载成功推导回答/交付成功，不创建虚假的文件产物。

## 配置、失败与回退

`FF_V2_MANAGED_INSTRUCTION_SKILLS_V1` 默认 false，依赖 `managed_skills_v1`、受治理实名会话、
QueryEnvelope 与现有模型/网络控制。`.env` 与 local YAML 为本地验证意图 true，安全模板 false。
需受控重启对应进程才确认加载；本轮不自动重启共享 API。

关闭新旗标即停止指令安装检查/发布与新调用，旧 Office 路径保留。权限、包完整性、引用、模型范围、
选择格式、目录容量或依赖失败均明确拒绝，不默默换版本或调用宿主。取消/超时/记录失败复用
原模型和聊天控制，不新增重试或自动重跑。流式已发送文字不能声称撤回。

## 验证与边界

验收见 `docs/reports/2026-10-25-skill-lifecycle-implementation.md`。
用隔离存储、真实 HTTP/会话/模型代理链路与确定性假模型证明接线；用实际 Vue 浏览器验证管理及发送。
这不等于真实模型选择质量或任意第三方 Skill 的业务结果已验收。
依赖脚本、插件、工具安装、任意二进制资源和通用 Office 自定义执行仍不在文本 profile 范围内。
