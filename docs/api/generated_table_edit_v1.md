# 已生成表格的有界投影输入

本合同复用已有附件 draft→Analysis 核验→Delivery，不增加编排链、模型阶段或开关。它只表示对已授权、已核对 hash 的上次生成小表进行选行和追加列，不提供任意 Excel 编辑能力。

`GeneratedTableBaseV1` 由宿主构建，包含 `base_ref`、原 `sheet_name`、原 `columns` 和原顺序 `rows`。每行保存原 `values`、record title、source_refs、可选 source_chunk_ids、statement_kind 和 source_type_column。类型本身不授予文件访问；API 必须先核对同会话/actor、当前权限、来源版本、文件 hash 与实际单元格，再用 `build_generated_table_base` 与原分析 draft 精确绑定。只接受旧候选的实际已交付有序子集，不接受重写、重排、凭空重复行或同值但来源绑定歧义。

模型修改输入 `GeneratedTableEditV1` 只有：

- `base_ref`：必须等于宿主选定的受控基表引用。
- `row_numbers`：从 1 开始的数据行号（不含表头），非空、唯一、至多 32。
- `new_columns`：追加列名，唯一且不能与旧列重名。只筛行时可省略或传空数组。
- `new_values`：追加列时，外层数组与 row_numbers 一一对应，每个内层数组只含追加文本。两行追加一列应为 `[["第一行新值"],["第二行新值"]]`。只筛行时可省略或传空数组，也接受每个所选行一个空数组。形状错误给出预期与实际维度，不自动转置、补值或截断。
- `new_column_kinds`：可省略或为空，沿用原规则；否则必须为数组，每个新增列对应一项 `source_bound | supplementary`。只有 supplementary 对应的追加格由服务器加“补充建议：”前缀，已有前缀不重复加；前缀后必须有非空正文。它不允许指定旧列索引。

不接受旧单元格、替换列或新工作表名。`apply_generated_table_edit(base, edit)` 按原行序逐格复制旧值，在末尾追加新列，将对应新增值放在指定原行；调用者继续使用 `base.sheet_name`。输入行号可以无序，但新增值先绑定行号，再确定性排序，不会错配。

结果仍是未验证 `AttachmentAnalysisDraftV1`：源引用与原单元格（包括来源类型标签）不变。有 supplementary 新列时，`AttachmentRecordSetV1.supplementary_columns` 指明其零基列索引，整行候选采用 recommendation 以走前提约束核验；原来源标签只分类非 supplementary 的旧内容，不能据此免除旧事实的原文支持。纯 source_bound 追加保持原分类。后续编辑保留已有 supplementary 元数据和前缀，再追加新索引。

新增完成标准不能因程序拼接变成受信事实；整行继续经现有 ClaimVerifier。建议格可明确提出练习标准，但其中虚构的源事实、负责人、现行强制义务仍应拒绝，不能自动把原标签改为补充建议。列总数 8、数据行 32、候选组 22、record 文本 16000 字符及 Analysis 预算均不扩大。

纯函数不读文件、不访问数据库、不调用模型、不写产物，也不验证筛选是否符合自然语言语义。主入口负责让模型选择行号、守住授权范围及实际导出，并在部分核验失败时明确披露遗漏；内容和下载的真实验收仍单独进行。
