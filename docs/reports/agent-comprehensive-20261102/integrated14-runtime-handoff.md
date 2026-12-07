# Integrated 14 真实运行交接

本轮不是三轮通过。只运行原 R1、原 R2 各一次；两轮均失败且未生成文件，按约定不执行 R3、不借其他会话的表。长文补读、缺失停止按父任务后续指令暂缓，冻结 holdout 12 未重复运行。

独立 API PID 39940，端口 5128；前端 5198 保持原实例。7 个批准文件的源码、隔离副本、实际导入模块 hash 一致，见 `evidence/dsh-comparison-integrated14-{source-manifest,loaded-proof}.json`。现有测试许可接口返回 200，测试角色有效期至 2026-11-02 16:12 UTC；本次没有扩大身份或文档权限。原文通过实际员工页面上传、处理就绪、精确授权，见 `dsh-comparison-integrated14-1-exact-grants.json`。

| 请求 | 实际结果 | 请求耗时 | 主循环 / 全部模型请求 | 总 tokens |
| --- | --- | ---: | ---: | ---: |
| R1：原分析请求，真实员工页面 | 失败，无最终正文 | 68.345 秒 | 3 / 13 | 77085 |
| R2：同会话原 Excel 请求 | 失败，无文件 | 39.689 秒 | 2 / 2 | 19697 |

两次公开错误均为 `MODEL_PROVIDER_REJECTED`，但安全 wire 和本地同 DTO 重放说明是**返回工具参数的 JSON 语法错误**，不是已证明的供应商 HTTP 拒绝。R1 第三次返回 `revise_attachment_analysis`，第 963 列多余闭括号；R2 第二次返回 `submit_attachment_analysis`，第 474 列缺正确对象闭合。精确字节邻域和本地失败位置保存于各轮 `-argument-failure-proof.json`，未擅自修 JSON、未追加重试。

R1 的同次独立核验确实产生 3 个 `unsupported_summary`，按原 request/run 和 draft hash 进入 typed review，再进入第三次主模型输入。模型返回修订参数，但语法拒绝使修订未执行，也没有修订后复核或最终答案。完整链见 `-1-review-summary-proof.json`。不能把“反馈已送达”写成“修订已通过”。

真实分段正文首次事件在 47.530 秒，DOM 在 47.557 秒观察到，实际页面截图 `-1-verified-section-live.png` 保留导航、品牌、输入框。该段仍包含“爱人与事业分别对应价值感、归属感”的实质语义疑点，不因 supported 标签判正确。最终失败清除临时正文；刷新不恢复未完成正文。过程手动展开保持、终态时间冻结、单列无卡片边框、历史过程一致；当时初始滚动范围不足，`smallUpApplicable=false`，不把本轮记作有效上滚验收。R2 只读页面核对下载链接前后均为 0，浏览器错误 0。

每轮 `.json`、`-state.json`、`-model-wire.json`、`-costs.json`、`-history.json` 保留完整证据。token 统计含预检/核验等全部捕获调用；未提供货币成本，因为供应商响应没有费用值。原始失败记录全部保留，未用重试覆盖。
