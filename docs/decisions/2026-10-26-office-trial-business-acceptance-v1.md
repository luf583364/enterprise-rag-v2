# Office 试运行的管理员效果验收 v1

## 状态与负责人审阅

2026-10-26 负责人确认“综合前面沟通的管理优化操作计划，以这次结果作为目标验收修改”，承接同日 office-trial-acceptance-design.md 第7节控制面增量。本 ADR 记录该已确认的管理员验收范围；自然语言跨层计划准备不由此扩大批准，另列具体合同差异。

## 变更

原控制面以同 pin 的 succeeded trial 作为发布条件。本增量保留该条件，并在新开关启用时要求管理员对实际文件效果有绑定记录。自动执行成功、人工接受、发布保持独立。

强类型 `office-trial-review.v1` 记录精确 skill pin、run_id/payload hash、冻结 plan hash、操作与交付方式、完整 artifact metadata hash、case_id、期望结果说明、accepted/rejected、内容/目标/异常/可读性检查项、服务端 reviewer/time。不会把人工接受写回 Analysis 或改变执行终态。

POST `/api/admin/managed-skills/review-trial` 使用现有 platform.manage 与会话鉴权，请求仅含 pin/run/session、expectedStateRevision、caseId、expectedResult、decision、checks。用户不能提交 reviewer、hash、操作分类或“自动核验通过”。服务端复用现有 owned_run、原件重授权、真实产物读取与完整性检查后生成绑定。拒绝记录可以针对失败试跑，但不得将失败试跑接受为合格。

记录追加到既有版本状态 JSON 的 `trial_reviews`，现有CAS更新与UserActivity同事务；无新表，无DDL。旧状态缺字段默认空。详情投影增加 acceptanceRequired/requiredAcceptanceCases，前端只消费，不决定授权。Office发布在既有原子 activate_version 中检查记录与持久任务一致；发布前再次检查实际原件/产物权限。直接请求发布不能绕过。

表格整体技能的必验案例为 concat:new_values、enrich:new_values、reconcile:new_values、enrich:baseline_copy；其他Office为document。一次试跑只能支持其冻结计划对应分支。相同分支最近一条记录决定该分支结果，后续拒绝不能被旧接受覆盖。每条记录均保留；历史/新试跑不改旧pin。尚未覆盖的分支不宣称通过。instruction_check不受本Office政策影响。

## 配置、兼容与回退

`FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1` 类型默认false，依赖managed_skills_v1及现有运行/文件授权。独立验证开启；共享服务不在本轮重启或启用。关闭开关保留记录，恢复既有发布策略仅按明确维护授权执行；不自动切换、不修改当前已发布版本、grant或任务。
根.env记录本地验证意图，.env.example与两个YAML镜像同步。开关不赋予他人会话、文件或云端模型权限。

## 验证

未验收/拒绝/非本人任务/非trial/错误版本/hash漂移不能发布或接受。accepted必须明确完成四项人工检查；部分完成若与明确期望一致可接受，但保留异常说明。CAS冲突失败，审计保留所有记录。关闭开关保持原路径，旧状态加载、instruction发布不退化。前端关闭重开/历史下载走原授权接口。

## 五层职责

这是技能控制面增量，无两层运行时合同变更。Execution/Evidence/Analysis产物与核验保持原合同；Delivery读取现有文件，管理员仅评价效果。任何自然语言准备、运行时自动选技能或新工具调用合同需另行具体审阅。
