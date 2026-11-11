# 企业技能安装与应用：本地实施交付

日期：2026-10-25。任务依据：[DSH 生命周期研究](2026-10-25-dsh-skill-lifecycle-study.md)；边界见 [instruction profile ADR](../decisions/2026-10-25-managed-instruction-skills-v1.md)。

## 结论与操作

本地代码已完成安装管理、运行材料授权、员工聊天三部分接线；三个子 agent 分工实现，主 agent 复核调用方并完成联合验收。共享 API 未重启，正在使用的系统是否加载本轮补丁未确认。

管理员在「平台配置 → 企业技能 → 导入或登记」提供 ZIP 或 GitHub 来源，系统检查封存包，管理员确认开放人员及模型使用范围后启用。受支持的纯文本指令技能不再要求填写表格选区或生成 Office 文件。员工在智能对话 `/` 菜单选择技能并输入本轮文字；允许模型调用的技能也可由现有普通聊天分支自动选择。

安装检查通过只代表结构、引用及运行依赖符合要求，不代表实际业务效果已经验收。既有 Office 技能仍保留对应版本试运行与产物核验要求。

## 验收矩阵

| 范围 | 结果与证据性质 | 证据 |
|---|---|---|
| ZIP 导入、检查、授权、启用、目录读取、更新、停用 | 隔离 FastAPI HTTP + SQLite 通过；更新发布前保留旧活动版本，发布后旧 pin 拒绝 | `artifacts/skill-lifecycle-backend/evidence.json`、`results.xml` |
| 自动选择到正文应用 | 实际 `/api/chat`、`run_chat_stream`、模型代理和持久化链路，确定性假模型传输通过；先名称/用途摘要，后精确版本正文与引用 | 同上 HTTP 记录；`test_managed_instruction_chat_http.py` |
| 显式选择、路由与停用 | 原有 RoutePlan 普通聊天可用；业务请求不被技能改写成普通聊天；显式停用 pin 拒绝；两个不同外部文本包共用加载器 | `artifacts/skill-lifecycle-root-tests.xml`，20 项通过（含上述 HTTP 测试） |
| 引用与模型来源控制 | 缺失、循环、越界、编码及依赖拒绝；摘要和正文均受模型范围控制；每次发送重验版本、状态、授权；不混入文档来源或历史技能输出 | runtime 最终新增测试 25 项通过；`artifacts/skill-lifecycle-baseline/runtime/instruction-runtime-results.xml` |
| 安装就绪状态 | 检查聊天、模型访问、请求合同、网络模式、共享上下文、有效主模式记忆与 RoutePlan 依赖，不误要求 Office 开关 | `artifacts/skill-lifecycle-backend/setup-tests.log`，12 项通过 |
| 管理页面 | 实际 Vue 浏览器验证 14 个交互场景；接口拦截，未接共享服务 | `artifacts/skill-lifecycle-ui/checks.json`；`06-instruction-scope.png` |
| 员工选择与发送 | 实际 Vue Composer 到 API 客户端的请求体核对；指令 pin 正确，无 Office 参数；接口拦截 | `artifacts/skill-menu-ui-1792927292138/result.json`；`instruction-selected.png` |
| 前端联合回归 | store/API/Composer/管理 API 共 154 项通过；最后提示语补丁管理 API 42 项通过，类型检查通过；生产构建通过 | 对应四个测试文件；终端运行记录。提示语补丁在构建后，已单独类型检查 |
| 路由回归与既有路径 | 受影响路由及 evaluation 目录合同 44 项通过；普通聊天、来源及 Office ingress 定向回归通过 | `artifacts/skill-lifecycle-route-regression.xml`；主 agent 定向 pytest 终端记录 |

后端初轮管理/导入相关回归为 88 通过、1 跳过（Windows 无符号链接创建能力），另有 Starlette/httpx 弃用警告。模型运行/网络策略组 79 项、来源/聊天溯源组 101 项通过。这些组存在重叠，不相加作为独立测试总数。最后各局部补丁按受影响范围补验，未用旧测试数量代替最终版本判断。

保存的 HTTP 请求证据：`request_id=0c6c96e5-0199-4f95-bf03-b88c2d7985e1`，`imported.tidy-text` revision 1，包 hash `d5c6de41fd2d66be4aff61a07c5224eb8f3d0c823023c81aaafd6572c33d88f4`。它与更新生命周期的另两个 pin 是不同运行，不拼接为同一次运行。停用后普通跟进请求允许 200，但旧技能方法和回答不再进入模型上下文；显式旧 pin 拒绝由独立测试证明。

该 HTTP fixture 未配置诊断 sink，不能用它声称已验证五层快照存储。生产实现复用原有 Span 与会话来源元数据，记录精确 pin 和实际加载文件 hash，不新增正文采集，也不重开已收口诊断任务。

## 配置与部署

新增 `FF_V2_MANAGED_INSTRUCTION_SKILLS_V1`：类型默认 false；本地 `.env` 与 local YAML 为 true；`.env.example` 与 example YAML 为 false，均有中文说明。还需已有 managed skills、实名会话、资源授权、chat API、model access、QueryEnvelope、network modes、shared context、有效 primary server memory 与 RoutePlan 服务。管理页会给出缺失依赖的中文原因。

默认仅内网模型；允许账号已获准的配置模型需明确选择，并要求现有外发授权管理权限，实际发送仍经过模型及目的地控制。配置意图不等于进程已加载。共享服务加载属于部署待办，本轮没有重启、共享发布或真实模型调用。回退为将新增旗标设为 false 并受控重载；保留已有 Office 路径与封存版本。

## 文件与限制

任务文件、修改前基线及完成时 SHA256 见 `artifacts/skill-lifecycle-final-files.json`。基线保存于 `artifacts/skill-lifecycle-baseline/`，用于区别已有未提交内容；最终指纹是文件版本标识，不代表文件全部内容均由本轮创作。`.env` 仅记录本轮旗标变动，不导出密钥。保留其他窗口修改，未 reset、stash、合并或提交。

本轮支持 SKILL.md 和包内 UTF-8 Markdown/文本参考资料，仅用于当前用户文字。只沿 Markdown 引用链加载，不读取未引用文件或外部 URL。脚本、插件、工具安装、任意二进制资源、附件/知识库/数据库处理及自定义 Office 执行不属于此 profile；不支持的包明确拒绝。自动候选上限 32，超过时要求显式选择，不静默丢弃候选。

未进行真实模型选择质量和真实业务结果验收，未新增在线 GitHub 抓取验收，未运行无关全仓测试。现有隔离与浏览器证据证明接线和边界，不代表任意 DSH Skill 安装后都能执行。

负责人理解待确认：安装就绪与业务效果通过是两种状态。仍需依赖技术检查的点是共享进程加载版本；获准部署后核对加载版本并只对受影响入口做生效冒烟。
