# 第二阶段验收与 Claude Code 复核报告

日期：2026-07-15
范围：产品实体与 RAG 证据联动技术收口
实施依据：`docs/plans/2026-07-15-stage-2-product-rag-evidence.zh-CN.md`

## 1. 工作区基线与边界

本阶段继承第一阶段的大量未提交工作区改动。开始与结束均执行了 `git status --short`；没有执行 `git add`、`git commit`、`git push`、reset 或 checkout，没有恢复已删除的无关文件，也没有批量格式化无关历史代码。

本阶段没有连接 LF_CESHI、Oracle 或 MySQL，没有修改 `data/app.db`。自动验收只创建临时 `sales_smoke.db`、临时报告状态库和内存向量集合。LF_CESHI 当前产品字段为空，因此本报告只声明“技术链路收口”，不声明“真实客户产品验证完成”。

## 2. 已完成内容

### S2.1 产品身份桥梁

- 新增版本化 `ProductIdentity` 与 YAML `ProductKnowledgeRegistry`。
- 仅允许精确标准名、精确别名和精确源产品 ID；跨产品别名/源 ID 冲突直接拒绝。
- 只有 `status=enabled` 的绑定可执行；draft、owner_confirmed、未绑定和歧义均不检索。
- 受治理计划增加可选产品主 ID 与内部源 ID，SQL 仍由既有 Query Builder 构造和校验。

### S2.2 产品文档元数据

- 新增产品主 ID、文档类型、事件/生效日期、版本、来源部门、有效状态和保密等级契约。
- 上传、替换、重处理、ingestion job 持久化和 chunk 派生记录完整透传。
- 元数据 schema 从 2 升到 3；不完整产品元数据在进入索引前拒绝。
- Alembic `20260715_0006` 增加 `knowledge_metadata_json`，历史默认 `{}`；极简旧聊天库没有 ingestion 表时安全跳过。

### S2.3 产品范围检索与优雅降级

- Retrieval Planner 在向量评分前执行 allowlist 元数据过滤。
- 每次产品分析最多检索一次，固定约束 `kb_id + product_master_id + active`。
- 关闭 flag 时不增加知识字段或轨迹，阶段一 KPI、图表、表格和叙事事实保持一致。
- 无绑定、无证据或检索异常只降级到 T0；不会令描述性分析失败，也不会改为全库模糊检索。

### S2.4 证据、轨迹与前端

- 继续复用冻结 `CitationItem`，没有新增平行引用 DTO 或 SSE 事件。
- 固定免责声明：“以下为与产品/时期相关的知识背景，用于形成待验证假设，不构成因果证明。”
- 新增 T0/T1 公开分析轨迹，仅展示可审计步骤、证据数和限制，不暴露模型思维链。
- 前端在现有分析卡片中组合展示轨迹和知识背景；KPI、图表、主表及 Decimal 展示逻辑不变。

### S2.5 不可变报告与导出

- `freeze_analysis()` 将知识证据和公开轨迹写入既有 `source_snapshot` 并纳入 content hash。
- Markdown、CSV、XLSX 从同一不可变快照生成知识与轨迹章节，不重新执行查询或检索。
- 自动验收在清空向量集合后再次读取报告并导出，旧引用和 hash 保持不变。

## 3. 自动验收结果

`apps/api/.venv/Scripts/python.exe scripts/stage2_acceptance.py`：

| 检查 | 结果 | 证据 |
|---|---|---|
| enrichment 关闭态 | 通过 | T0 KPI/图表/表格/narrative facts 一致，知识字段为空 |
| 产品范围检索 | 通过 | 恰好 1 次；过滤 `product-resin-a + active` |
| 交叉产品隔离 | 通过 | 仅返回 `Resin A产品资料.md`，同关键词的 Resin B 被过滤 |
| 未绑定产品 | 通过 | 不产生额外检索调用，安全降级 |
| 公开轨迹 | 通过 | 有证据时 trust_level=T1 |
| 不可变快照 | 通过 | 清空向量后 hash 不变且 Markdown/XLSX 仍含冻结证据 |

最后一次 Stage 2 smoke：`status=PASS`；Markdown 3,492 bytes，XLSX 10,936 bytes。content hash 为临时验收运行产物，每次运行因快照时间不同可变化，不作为固定 fixture。

原 `business_workspace_smoke.py` 同步适配精确产品绑定后再次通过：黄金问题、报告、Markdown/HTML/CSV/XLSX 及 enrichment 五步全部 PASS。

## 4. 最终 Gate

| Gate | 结果 | 证据 |
|---|---|---|
| 后端 pytest | 通过 | 634 passed, 8 skipped, 1 dependency deprecation warning |
| `ruff check .` | 通过 | All checks passed |
| 阶段二触及文件 format check | 通过 | 新增/修改的阶段二 Python 文件均已格式化 |
| 全仓 `ruff format --check .` | 未全绿（历史债） | 仍有 29 个本阶段未触及的历史文件；未为过 Gate 批量覆盖无关改动 |
| `vue-tsc --noEmit` | 通过 | 零错误 |
| ESLint | 通过 | 零告警 |
| Vitest | 通过 | 26 files / 94 tests |
| Web build | 通过 | Vite build 完成；保留既有主 chunk >500 kB 警告 |
| `git diff --check` | 通过 | 无空白错误 |
| 旧库迁移 | 通过 | 从只含聊天表的 0001 升级到 0006 成功 |

## 5. 未完成且不得伪装完成

1. **真实产品主数据未绑定。** 需要业主或客户确认 10–20 个产品的主 ID、源 ID、标准名、别名、知识库和版本。
2. **LF_CESHI 不能做产品联动验收。** 当前快照产品字段为空；不得用 P300 fixture 冒充 LF 真实产品。
3. **真实产品资料题库未验收。** 需要 10–20 个真实问题及正确引用真值。
4. **保密等级到角色权限的客户规则未签字。** 元数据契约已就绪，正式启用前必须确认角色矩阵。
5. **原因分析、因果结论、预测和互联网市场信息未实现。** 当前知识背景只形成待验证假设，禁止进入核心事实段。
6. **完整仓库 formatter Gate 仍有历史债。** 应在隔离清理批次中处理，不应混入本阶段。

## 6. Claude Code 复核重点

1. `ProductKnowledgeRegistry` 是否只允许 owner-enabled 精确绑定，是否存在模糊兜底。
2. `AnalyticsQueryPlan.source_product_ids` 是否只能来自服务端注册表，是否仍经过统一 SQL 校验。
3. 产品元数据是否从上传/替换/重处理一直透传到 vector record。
4. Retrieval Planner 是否在评分前执行 allowlist filter，未传 filter 时旧调用签名是否兼容。
5. enrichment 是否最多调用一次、失败只降级 T0、flag 关闭响应是否保持基线。
6. `CitationItem` 是否仍是唯一引用结构，知识文字是否与确定性 narrative 分区。
7. 报告 hash 是否覆盖知识证据与轨迹，导出是否只读快照。
8. Alembic 0006 对完整库和极简旧库是否均安全。

## 7. 收口结论

阶段二技术实现已完成，可供 Claude Code 复核并供业主逐项回测。外部客户业务 Gate 尚未完成，因此保持 enrichment 默认关闭；完成真实产品映射、资料元数据和题库确认后，才能在客户隔离环境开启。
