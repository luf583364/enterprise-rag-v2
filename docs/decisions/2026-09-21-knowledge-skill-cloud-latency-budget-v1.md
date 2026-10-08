# 知识问答云端模型延迟预算对齐

状态：Owner 已授权实施（2026-09-21）。

## 问题

`knowledge.answer-policy@1.1.0` 的 Execution 共享预算为 10 秒，而当前已发布的
云端 Embedding 绑定允许 60 秒。检索在受治理模型调用仍有效时被调度器提前取消，
并因同步工作线程的取消屏蔽而在数十秒后统一返回 `TOOL_TIMEOUT`。多库请求会表现为
所有检索节点同时失败。

## 决策

发布 `knowledge.answer-policy@1.2.0`（manifest revision 3、Catalog revision 3），
保留最多 3 个授权知识库并行检索，将共享 Execution 预算提高到 60 秒，与当前云端
Embedding 绑定的最大超时对齐。授权、库范围、调用次数、失败关闭、证据和交付规则
均不变化。

这是 Execution 层既有 Skill 合同的新版本，不新增执行链、网络出口或功能开关。
旧 pin 仍是历史事实，不能作为新请求静默解析为 1.2.0。

## 回滚

回滚应用版本即可恢复 Catalog revision 2 和 `knowledge.answer-policy@1.1.0`。
回滚不会改变模型密钥、授权范围、知识库快照或向量数据。

## 验证

- Catalog 精确 pin、manifest 修订号和 60 秒预算合同测试。
- 编译器生成的单库与多库计划均继承 60 秒预算。
- Fixed E0 Primary 与授权选库回归。
