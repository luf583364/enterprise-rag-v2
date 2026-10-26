# 对话状态与产物追溯：强制记录 V1

负责人于 2026-10-23 明确批准：先补齐状态与产物追溯；诊断无法落盘时停止请求并明确报错。正文不进入新增诊断字段。

## 已发现的问题与修改边界

共享 QueryLogStream 只在结束时尽力写入；observe_stage、旧调用方会吞掉写入异常；附件结果复用绕过 QueryLogStream。历史操作 Span 不等于整层终态。OperationStageV1 已有 artifact_refs，但新 Goal 投影未填充且汇总会丢失引用。

复用现有 JSONL、QueryLogStream、SpanRecord 与 OperationStageV1。日志为跨层控制面，不新增编排链、不查询业务正文、不改变授权或证据判断。受影响调用方包括流式/非流式 chat、附件结果复用、五层运行时和 Goal 结果投影、诊断读取与前端阶段详情。

## 运行与故障规则

- 已通过 HTTP 入口校验并进入对话流的请求，执行前写入带 request_id、session_id、身份的待完成 QueryLog 锚点。未认证/非法 HTTP 请求继续使用既有访问审计，不伪造一次对话。
- 开启强制记录时，JSONL 写入 flush + fsync；空 Sink 不接受请求。入口登记失败不调用模型/工具。
- 检测到 JSONL 未完成尾行时只读取此前完整行，拒绝继续追加，不自动删改损坏行；完整行内部损坏仍显式读取失败。存储修复前保持拒绝，不能为恢复回答而跳过记录。
- 观测阶段先写开始标记，退出写同 span_id 终态；读取按追加顺序选择最新版本。最终 QueryLog 同 request_id 覆盖读取投影，文件保持追加，不重复计数。
- 下层吞掉的写入异常由请求局部失败标记保留；返回下一条事件前检查，失败停止继续输出，返回既有 ErrorEvent，code 为 diagnostic_persistence_unavailable。不发布成功 Done。
- 取消/断流尽力保留终态；进程硬退出无法运行 finally，保留“已登记，尚未收到终态”。不把它猜成成功、失败或仍在运行。永久存储故障无法承诺保存该故障自身，客户端错误与已有锚点是剩余线索。
- 已经流式发送的内容无法撤回；服务器传输结束也不代表浏览器确认接收。记录失败不回滚已完成的外部操作。
- 产物引用只用既有 ID 或合同 content_hash，hash 表示比对身份，不承诺正文永久存储或开放下载。保存期沿用现有 observability_retention_days（默认 30 天），不新增正文保存规则。
- 历史缺失不能补造；旧指标保持兼容读取。阶段未实际发生须有明确跳过证据，不能从“回答成功”反推五层成功。

## 开关与验证

FF_V2_OPERATION_RECORDING_REQUIRED_V1 默认 false，本地 true，依赖 FF_V2_OBSERVABILITY=true。配置镜像同步，重启 API 后生效；关闭恢复原有尽力记录行为，不删除已有日志。

必须验证：入口落盘失败无执行、中间写入失败即使被吞仍中止、最终写入失败不发 Done、取消/未闭合记录、重复读取去重、关闭回退、引用白名单与聚合、流式/缓冲 API、前端展示。不得把隔离测试通过描述为共享服务已经生效。

## 2026-10-24 定向收口补充

实际复现：直接 PublishedModelGenerator 未通过 PurposeModelProxy，可能在请求的记录失败标记已置位后继续调用模型；Office 聊天回执与拒绝说明的输出完成也可能被展示为交付成功。

沿用同一请求观测作用域，在模型授权前及传输授权回调、Office 启动/模型调用/后续 Worker 指令与既有授权复查点检查失败标记。已开始的动作不重跑；退出仍执行原有容器清理。没有新增开关或另一套故障策略。

Office 聊天 Done 只确认任务受理回执落盘，`OFFICE_TASK_ACCEPTED` 保留 run ID 关联；文件结果仍以 ManagedSkillRun 持久化终态与授权产物为准。工具 attempt 成功、文件生成、宏节点 delivery_ready 与任务最终 succeeded 分别核对。
拒绝/失败的上游结果不能由 transport 完成提升为交付成功。只有宏运行时的显式终止 lifecycle 或 QueryLog 的显式 terminal_stage 能证明后续未执行阶段不适用；缺少终止事实仍显示未记录。取消已接受但清理未确认时保持终态待确认。

验收矩阵见 [定向收口报告](../reports/2026-10-24-recording-closeout.md)。本轮未重启共享服务；知识库真实检索到 Evidence 拒绝已验证，成功问答仍有缺口；不得概括为全部业务与 Office 验收通过。

## 2026-10-25 trial 关联收口

管理员 `/api/admin/managed-skills/trial` 复用真实已拥有会话、QueryEnvelope 和模型授权准备；不创建虚拟聊天上下文。强制记录开启时，复用 QueryLogStream 的幂等 `begin()`，在创建任务前持久化请求锚点；后台任务继承同一个 observation scope。受理回执只关联 run ID，后台五层及 ManagedSkillRun 终态分别读取。记录失败使用既有请求局部故障标记停止后续调度，不重试已执行动作。

未受理的会话/身份错误沿用原有访问拒绝；已登记后模型准备拒绝会保留已知失败。历史 trial 没有锚点或事件时继续缺失，不回填。诊断权限、白名单、正文采集、保存期及开关集合不变。QueryLog 的 `routing` / `authorization` 终止名称映射到既有 Query Routing 层，明确未执行的后续层不被回执输出提升为成功。

本次真实 trial HTTP 路由、后台任务及快照 GET 由确定性相邻替身验证，0 模型调用；不等于真实 Agent 业务成功。独立进程版本、真实业务证据和共享服务状态分别见 [一页状态表](../reports/2026-10-25-recording-status.md)。未重启共享服务。
