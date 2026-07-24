# Knowledge Index Health Projection v1

## 目的

统一首页、知识库运行详情和查询前置检查的知识库索引状态口径。文件处理状态、索引版本状态、向量可用状态必须先汇总成一个后端投影，再交给前端展示；前端不得自行用单个字段推断“是否可检索”。

## 状态枚举

| status | 中文展示建议 | can_query | 含义 |
| --- | --- | --- | --- |
| `ready` | 可检索 | true | active collection 存在可用 chunk/vector。 |
| `partial_ready` | 部分可检索 | true | 已有 active chunk，但部分文件仍失败、处理中或仅在暂存集合。 |
| `indexing` | 处理中 | false | 文件仍在解析、切片或向量化流程中，且暂无 active chunk。 |
| `staging_only` | 待激活索引 | false | 向量已写入 staging/非活动集合，但 active collection 没有可查询 chunk。 |
| `no_vectors` | 无向量 | false | 文件记录存在，但未发现任何可用向量。 |
| `index_unavailable` | 索引不可用 | false | vector store 读取异常或索引集合不可访问。 |
| `stale` | 待更新 | true | active index 可查询，但早于最新文件变更，建议重建或激活新索引。 |
| `needs_attention` | 待处理 | false | 存在失败、需 OCR 或缺失切片的文件，且暂无 active chunk。 |
| `empty` | 空知识库 | false | 知识库没有文件。 |

## Overview 轻量字段

`OverviewKbHealth` 返回：

- `status`: 上述状态枚举。
- `can_query`: 是否允许知识库查询入口继续执行。
- `reason`: 给用户和运维看的状态原因。
- `action_hint`: 可选处理建议。
- `active_chunk_count`: active collection 中的 chunk 数。
- `stored_chunk_count`: 所有候选集合中发现的 chunk 总数。
- `unique_chunk_count`: 去重后的 chunk 数。
- `active_collection` / `registry_collection` / `staging_collection`: 当前状态涉及的集合名称。

## 设计约束

1. “已解析/已索引”只代表 ingestion job 状态，不等于可检索。
2. “可检索”只由 active collection 是否有可用 chunk 决定。
3. “过期”不得用于表示无向量或索引不可用；这两个状态必须显式区分。
4. 首页和知识库运行详情必须复用同一个后端投影逻辑。
5. Router 后续做知识库查询预检时，应消费 `can_query` 和 `status`，不得再用前端选择项或文件任务状态自行判断。
