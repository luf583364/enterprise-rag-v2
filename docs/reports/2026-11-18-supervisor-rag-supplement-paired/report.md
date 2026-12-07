# Supervisor 补查同 Goal 离线配对收据

## 结论

当前工作树已经有一条同一 Goal 的受控离线配对收据：

`parent Evidence → typed missing aspect → bounded supplement → cumulative Evidence → Analysis → Delivery`

该收据证明补查接缝和证据绑定成立，不宣称真实复杂 RAG 收益或正式切换收益。

## 验证

命令：

```text
pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-mainline/rag-paired-receipt
```

结果：

```text
1 passed
```

原始收据：

`.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json`

收据中的关键绑定字段：

- Goal：`goal:5b96dda9229fabf325c93d9a`
- Requirement：`g1`
- 缺项：`例外条件`
- 新补查事实：`样本设备公司的例外条件是维护期间暂停服务。`
- Parent/Supplement/Cumulative Evidence、Analysis request、Delivery request 和 Delivery projection 的实际 hash 以该次运行生成的 JSON 收据为准；报告不复制会随测试夹具标识变化的 hash。

## 边界

- Parent Evidence 保持不可变，补查结果使用独立 batch、result 和 citation 绑定。
- Delivery 只引用累计 Evidence 中的 ID；未把替身模型文字当作真实质量收益。
- `formal_real_rag_benefit_proven` 保持 `false`。仍缺真实复杂问题的对照、真实来源范围、重复取证减少或原文支持事实补齐的正式证据。
- 该收据不替代完整异步 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 运行收据，也不改变当前“保留试验入口”的人工切换建议。
