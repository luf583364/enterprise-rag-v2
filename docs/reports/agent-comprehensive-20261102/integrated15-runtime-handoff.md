# Integrated 15 同配置真实复测

仅同步批准的工具语法恢复四文件；独立 API PID 33648，端口 5128。`generator.py` 有意保持原 hash `137e27101718d69286ac127a8bb8791f9845a1c5ece406d35089f18707ed378d`，没有加载为 16 准备的 thinking 修改。实际主调用请求均未指定 thinking，3 次主调用与 300 秒上限保持。实载及源码清单在 evidence 的 `dsh-comparison-integrated15-{source-manifest,loaded-proof}.json`。

| 请求 | 实际交付 | 秒 | 主 / 全部调用 | 总 tokens |
| --- | --- | ---: | ---: | ---: |
| R1 真 UI | 原稿 overview 经短核验反馈修订，最终 view/历史数据有四栏目；刷新 UI 丢概览正文 | 64.818 | 3 / 23 | 105688 |
| R2 同会话 API | 14/15 行部分 Excel，有删行警告与交付说明 | 52.166 | 3 / 18 | 91026 |
| R3 真 UI | 选中 4 行，独立核验后保留 3 行，部分 Excel | 27.196 | 2 / 6 | 36128 |

没有再次出现非法 JSON，因此不能声称本轮在线触发了新增语法恢复。R2 实际触发的是既有 schema 纠错：首次将 sheet_name 填在 draft 内被拒绝；同 3 次预算内修正后提交。R1 实际触发同次核验短摘要→review→第三次主调用修订→独立重新核验；完整链见 `-1-review-summary-proof.json`。

R1 概览缺失的精确界面接缝已单独交父任务：最终 SSE view、历史 API 的 content 和 structured_result 都保留概览，首次 DOM 有正文，刷新 DOM 可见文本只剩标题。只读 DOM 进一步确认它在默认关闭的 details 中：open=false、textContent 258 字、innerText 4 字，正文未丢数据（`-1-overview-disclosures.json`）。`-1-overview-render-proof.json` 区分这五处，不把刷新显示差异误写成模型未生成概览。结论把四段归为一条主线仍需保留语义审查意见，不以状态 completed 证明内容完美。

R3 的选择行是原表数据行 3、4、5、11；最终交付前三条，练习节奏补充行未通过核验被移除。因此筛选集合不完整。已交付三行的原四列值、样式、列宽、行高、冻结窗格、工作表名均保留；新完成标准在末列，逐格标注为补充建议。来源类型列仍说明旧内容，交付说明明确新列来源及删行限制。证据 `-cell-preservation.json`。

R3 页面实际下载 sha 与 API 文件一致：`dbbc517280d3013edfe7d836196a4af9b264fb112858a2103bae82f6ce2b1404`。刷新前后各 1 个链接，无浏览器错误。真实运行中上滚后 scrollTop 3752 保持，内容高度由 4556 增到 5387；手动展开、时间冻结、历史记录及单列无边框过程检查随原请求保存。全部原请求只运行一次。长文、缺失、holdout 与 DSH 均未追加运行。
