# 2026-09-10 本地重排模型启动预热修复

## 问题与变更边界

本地 CrossEncoder 模型原先在首个检索请求中懒加载，初始化和首次推理占用同一次受控工具执行预算。此次将模型加载与一次固定合成输入的推理移到 API lifespan，在服务启动完成前等待预热结束。

该修复沿用 `retrieval.reranker.enabled`、`shadow` 与本地模型配置，不增加开关，不改变 10 秒执行预算、模型排序、权限检查、证据验证或五层主链。预热不读取用户输入、知识库或业务数据。

## 实现与降级

- `domain/retrieval/rerank.py` 增加可选 `WarmableReranker` 协议；普通 Reranker/Noop 实现无需新增方法。
- `application/container.py` 公开原本已由 enabled/model_path/shadow 策略选出的 `live_reranker`，检索与启动预热使用同一个实例，不重复定义选择规则。
- `main.py` 在 lifespan 的 yield 前，通过协议调用并等待 `asyncio.to_thread(reranker.warmup)`；与报表后台 worker 是否开启无关，且尊重应用的容器 dependency override。
- `infrastructure/rerank/cross_encoder.py` 以既有推理锁保护幂等预热。模型仅加载一次，使用固定 `("warmup", "warmup")` 合成样本执行首次推理。
- 如加载或合成推理失败，记录含异常类型的明确警告，并在当前实例锁存不可用状态。后续请求沿用原有“保留输入候选顺序”的可选重排降级，不再次加载失败模型。恢复配置/依赖后需要重启服务以重新初始化。
- `enabled=false`、`shadow=true` 或未构建模型时，启动不调用重排模型加载；shadow 实例仍保留原实验用途的懒加载能力。

预热会增加服务启动耗时，而不再由首位提问用户承担模型初始化耗时。该修复没有移除其他真实检索、重排推理或证据处理所需的时间，也不单独证明完整问答已恢复。

## 验证

使用实际 API 虚拟环境 `apps/api/.venv/Scripts/python.exe`，仅运行相关局部测试：

1. 启动预热、容器装配、多知识库并发检索/重排：**92 passed**。
2. 启动预热、health、API 鉴权边界、query-log stream、report schedules API、业务标识 resolver/goal routing/operating analysis/routing preference：**186 passed**，一条已有 Starlette 弃用警告。

两组测试有重叠，不作为互斥用例总数相加。第二组包含此前使用系统 Python 验证的全部 115 条路由相关测试，现已在实际 `.venv` 重跑通过。

新增 `app/tests/test_reranker_startup.py` 验证了启动完成前加载及合成推理、首次请求不再次加载、重复预热幂等、关闭/shadow 不加载、加载与首次推理失败后隔离并保留原顺序、失败不重复重试，以及容器依赖覆写。

五个相关 Python 文件的 Ruff 检查与格式检查通过。本子任务未运行真实模型、真实 SQL 或全量测试；真实模型与用户原问句的恢复验证由整体诊断任务另行记录。
