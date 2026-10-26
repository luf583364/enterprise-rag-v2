# 模型目录能力预填：共享加载与交付记录

2026-10-25。负责人已明确批准“本次加载及必要的有限回退”。本次正常加载、正式目录与页面验收已完成，未使用回退、未发布或切换模型。下方原申请与准备证据保留用于追溯，不代表当前仍待批准。

## 当前交付结果

- 21:18:12（北京时间）确认旧 PID47308 正常 shutdown complete、启动器退出及端口释放；仅发送一次 CTRL_BREAK，未强杀。随后加载获批目标 `7ae554…`，新 API PID35892、启动器49816，前端 PID10820 保持不变。
- `capability-shared-loaded.json`：正式登录读取目录，版本 `model-catalog.2026-10-25.v1`；Flash/Pro 的类型、容量、输出上限、流式/结构化/工具能力、图片能力及依据均匹配。5 次 HTTP 请求包括登录/退出，无推理调用。
- `capability-shared-page.json`：正式5173页面连接共享5100，Pro、Flash两个编辑检查通过，Flash前刷新页面；各经过正式目录重新获取。点击建议后数值/能力/依据正确，名称保留，随后取消，无草稿保存或发布。两次目录刷新是模型列表请求，不是推理；截图 `capability-shared-pro.png`、`capability-shared-flash.png` 已实际检查。无页面异常或被拦请求，维护登录已退出。
- `capability-shared-post-page.json`：21:21:57再次确认工作区完整投影等于获批目标、新进程身份正确；模型发布仍 `b208a92474084ae497554a70959c4958`、activation revision=6。未使用有限回退，未重启前端。准备记录中的 `shared_restart_performed:false` 仅描述准备时刻，实际操作以停止、启动及本节证据为准。
- 指令技能及附件模型预授权继续由启动环境显式关闭。本次无数据库迁移；启动/关闭固有恢复和审计可能写状态，目录刷新更新目录缓存，不能称共享环境零写入。实际推理、模型配置保存/发布和真实业务验收未执行。
- 按负责人要求，在上述加载与页面核验之后补写[操作手册的交付闭环](../../architecture/system_operating_guide.md#交付闭环与运行版本验收)。该文档不由运行 API 导入；冻结目标/回退包保持不变。文档修改属于加载后工作区差异，见 `capability-manual-post-load.json`，不得用旧完整摘要证明后续工作区仍完全相同。后续维护需重核目标，不能跳过漂移守卫。

用户操作：刷新页面并重新打开模型编辑框，点击“应用目录建议值”；按需要保存为草稿，测试/发布仍由管理员明确执行。本次关闭“官方能力未显示”的正式页面缺陷，不扩展成所有模型推理或业务验收完成。

## 问题与正式证据

截图的新前端已经加载“能力与上限”，但共享 PID47308 仍为19:03启动的旧后端。
通过正式登录读取 `GET /api/model-access/v1/catalog?provider_key=deepseek`：
`catalog_version=model-catalog.2026-10-22.v1`、`entries=[]`。
所以页面没有参数建议，刷新浏览器不能补齐后端能力。证据：`capability-defaults-shared-diagnosis.json`。
本次只保存型号/字段存在性、目录版本和请求状态白名单；未读取或导出共享草稿、连接和密钥。

## 精确目标与回退

| 项目 | 身份 |
| --- | --- |
| 完整目标目录 | `artifacts/r2-release/model-capabilities-20261025/target-v2` |
| 目标源码 | `7ae554d43aca7514c1cfdc94056164baa2603346ed16eabe49033175fd1c4388` |
| 目标清单 | `85aaea658ecd9cd4295b467f2b473b6387e1c44317ab0fb75af8f8bab9693bed` |
| 目标配置 profile | `892b814dd9f17878bda9aa98fdc44461eb6e2a3987fb0c8f50d18791f7efd9cc` |
| 模型实现回退目录 | `artifacts/r2-release/model-capabilities-20261025/rollback-v3` |
| 回退源码 | `ab5093ac67e0c88b476dde8cf75d51c3c7a1b2f25eb745dfe7d0fccc474af59d` |
| 回退清单 | `dc65ab46a797a148edccc91dd279f66d10a1d52024a48d0b2d8e0d14e11297be` |
| 回退配置 profile | `314a70a8b0263f49f2e3f9f93c41ad84f7a65350f1e9bc254a62d111ea029a55` |
| Python/runtime | `4325f6202023ab0afc7475ad90d91571abc17693ea6cc1fc2e83051c183d0a8a` |
| 资源 | `aefe001c9321fa67fc1d35733c28a84756984eb94fe2cb65a9f4f2cb9664f807` |
| Office镜像（保持当前） | `sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38` |

目标包含2787个声明源码/资源文件、完整未提交补丁、依赖锁定和受控配置引用，不是四个文件的摘要。
源码保持当前完整工作区，除模型修复外也包含其他窗口已完成的指令技能及附件预授权代码。
完整差异在 `capability-defaults-load-package.json` 的 `target_changes_from_shared_snapshot`。
**本次不启用这两项新能力**：目标与回退启动时显式覆盖
`FF_V2_MANAGED_INSTRUCTION_SKILLS_V1=false`、`FF_V2_ATTACHMENT_MODEL_PREAUTH_V1=false`。
不改磁盘 `.env` 中其他开发线的意图；其余已运行开关必须与当前进程一致。独立启动器改为读取已封存
profile 的 overrides，避免演练遗漏这两个关闭值；没有新增功能开关或管理接口。

回退仅恢复以下三处模型实现为74ddd35启动快照中的旧内容，其他窗口源码保持：

- `apps/api/app/application/model_access_service.py`
- `apps/api/app/domain/model_access/catalog.py`
- `apps/api/app/infrastructure/llm/model_access_probe.py`

保留新增可选目录 DTO 字段。已验证，旧 DTO 的 extra-forbid 会拒绝新缓存中的
`model_kind`、`metadata_source_ref`，所以不能整套退回四文件版本。
最终回退候选通过新目录 SQLite 保存/读取及 DTO 验证，证据 `capability-load-rollback-cache.json`。
回退可撤销新目录发现/预设逻辑；不能撤销其他窗口代码、已经保存或发布的模型配置、上游模型自身变化，
也不会删除仍有效的已缓存能力。它是本次模型补丁回退，不是完整共享历史源码回滚。

## 实际验证

- 目标5271：真实API生命周期、合成管理员正式登录、目录GET、合成员工自有历史、正常退出及端口释放通过。
  DeepSeek Pro实际响应为 context1048576、output393216、vision=false，并有 model_kind 与资料依据。
- 回退5273：独立启动/历史/正常退出通过；内置DeepSeek目录恢复旧空结果。新缓存兼容另经实际SQLite往返检查。
- 两者启动均完整核验源码、固定runtime与资源；使用新的空pycache读取目录并禁止写字节码。
  独立库来自已有明确标记的合成快照，未连接共享库执行恢复，没有新增Agent任务或真实模型调用。
- 最终证据为 `capability-load-target-rehearsal.json`、`capability-load-rollback-rehearsal.json`。
  既有114项后端、87项前端及真实Vue弹窗测试按原范围复用，不累加成新总数。
- 旧合成库无模型目录权限导致首轮403，原结果保留。仅在新合成副本通过现有RoleStore增加
  `model_access.read`，未给测试账号授予模型配置/发布/外发权，也未改共享账号。
- 第二轮夹具预置角色时导入冻结模块产生pyc，被完整性检查拒绝，未启动。
  原失败包与字节码清单保留；新目录逐个复制原声明字节，禁止pyc写入后验证通过。没有修改历史final-20261025。
- 只读预检初次因Office状态实际存于payload而非status列失败；按现有持久化合同改为
  `json_extract(payload,'$.status')`，未修改任务状态。最后结果见 `capability-load-prepared.json`。

独立库是无Alembic版本标记的历史合成夹具，不能据此宣称共享数据库迁移兼容。
共享只读预检另核对当前revision为20261022_0059；本目标相对已加载快照无新增DDL或迁移文件。

## 请求批准的操作（建议约5分钟）

只操作共享API5100，前端5173保持当前进程。完成如下复核后执行一次正常停止/加载：

1. 维护期间客户端停止新增工作并关闭订阅；不新增强制阻断接口。运行
   `apps/api/.venv/Scripts/python.exe -B docs/reports/model-destination-20261025/prepare_capability_load.py prepare`。
   重核工作区与精确目标、配置白名单、API PID/创建时间、数据库revision、发布ID及当前前端身份。
   未知连接、HTTP/SSE未结束、聊天/办公/报告/解析任务未终态、活动定时计划或Office容器均停止维护，等待既有工作，
   不靠改状态或强制取消排空。最后一次检查观察为任务0、连接0、容器0，执行前仍必须重查。
2. 获准后才运行同一脚本的 `cutover`。复用原独占控制台机制，对已核对的API与启动器发送一次CTRL_BREAK。
   等待shutdown complete、旧PID/启动器退出、端口释放和清理结果；超时/未知console成员/清理错误即停止，不强杀。
   新源码/配置改动同样停止，不能覆写其他窗口来“恢复匹配”。
3. 原位 `E:/TraeWorkStation/enterprise-rag-v2/apps/api` 使用固定runtime、全新空缓存启动
   `python -B -X pycache_prefix=<本次独立空目录> -m app.main --no-reload`。
   继承当前受控进程环境，仅显式关闭前述两项待发布能力，不序列化密钥。
4. 核对新PID/创建时间、完整源码/配置身份、实际模块读取方式和正式目录响应。
   健康通过不等于修复加载：必须确认目录版本2026-10-25、Flash/Pro实际能力字段，然后在正式模型编辑页检查预填。
   已保存模型可沿已有权限刷新目录（仅模型列表），不做推理测试、保存草稿、发布或切换模型。
   最后核对活动release/activation revision与维护前一致，前端进程未重启，退出本次维护登录。

既有启动会恢复中断Office任务、处理过期附件、清理派生文件/过期上下文及启动报告工作器；
正常关闭会等待或按已有生命周期清理任务/容器。这些可能写任务、审计、清理状态；无DDL不代表全过程零写入。

## 失败时的有限回退

若新进程未能就绪或目录/模型配置检查异常，先停止进一步操作并保存本次日志。
需要回退时，按同一身份核对、排空和一次正常CTRL_BREAK机制停止本次新进程；未清理完成不得覆盖代码或再启动。
在工作区仍精确等于目标时，保全三处文件及目标完整补丁至新的本次备份目录；逐个验证目标hash后，
从已验证的 `rollback-v3/source` 复制上述三处文件。之后完整工作区投影必须等于回退manifest，
再使用当前相同数据根、受控配置、两个关闭覆盖和新的空cache目录正常启动。没有新改动时可从保全文件恢复目标。
发生新改动、文件hash不符或需要恢复其他窗口源码时停止，另行处理具体差异。

本申请不包括数据库迁移、模型绑定/密钥变更、技能登记发布、附件企业外发启用或恢复真实业务验收。
上次74ddd35维护许可已执行完毕，本次是不同的完整目标，依据负责人要求需单独批准。
