# Recording Follow-up Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 分开收口诊断补丁、独立进程生效、管理员 trial 接线与业务成功验收。

**Architecture:** 复用 QueryLogStream、request observation scope、ManagedSkillRun 与现有快照查询入口。只补 trial 的缺失接线；业务问题先固定授权来源和原问题，依据真实核验材料修复。保留其他窗口工作，不提交混合工作树、不重启共享服务。

**Tech Stack:** Python/FastAPI、现有 SQLite 隔离库、JSONL、pytest；无新增依赖。

用户已要求直接推进，本清单在当前工作区执行，不增加选择工作方式或重复审批门槛。

### 1. 固定范围和证据

- 读取上轮 final-baseline 与当前相关文件指纹，将本轮起始源码副本及证据索引写到 `logs/recording-followup-20261024/`。
- 分别记录上轮补丁文件、当前并发漂移及本轮实际改动；不将整个 git diff 归为本轮。
- 核对 K2 实际请求和启动材料，更正误写的标准问题映射；K2 未覆盖最后 Office Worker 变更，复用已通过的 Worker 故障测试，补受影响诊断 HTTP 读取。
- 独立 API 对旧 K request 零模型读取，核对原日志未改变、主体/会话/拒绝和后续阶段正确。
- 拆开 copy 真实 trial、固定 Worker 的 run/版本/hash。

### 2. trial 诊断接线

- 修改 `apps/api/app/api/office_trial_runtime.py`，复用 QueryLogStream 记录受理并在实际任务创建前进入 observation scope。
- 新增 `apps/api/app/tests/test_office_trial_recording.py`，通过真实 `/api/admin/skills/trial` 及快照 GET，采用既有授权/会话与确定性候选，验证后台五层、run/trace/actor/session 与终态关联。
- 覆盖记录关闭回退、受理持久化失败不执行；只运行该入口与共用记录器受影响回归。

### 3. 业务验收

- 先查已有受控资料与 Evidence 拒绝的具体代码、来源绑定和覆盖，不盲目换问题。固定来源版本/hash、明确可回答的标准问题后再调用真实知识问答。
- 查结构化会议最新已有成果与超时原因；复用已有失败/清理证据，只对实际生成缺陷补测试或修复，不更换模型、扩大预算或来源许可。
- 无法在既有条件内完成的成功路径保留明确缺口及下一验证条件。

### 4. 交付

- 更新 ADR/操作说明中实际 trial 关联行为；固定本轮 diff、最终相关源码指纹、定向 pytest XML 和接口证据。
- 一页状态表分别列诊断补丁、独立版本、共享生效、trial 覆盖和业务缺口。
- 共享重启/生产发布不执行。全仓测试与已通过无关验收不重复。
