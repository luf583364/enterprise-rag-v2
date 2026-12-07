# 测试 Skill 与工具选型

核对日期：2026-11-10。已检查下列官方仓库及对应说明/技能内容，仅调研，未安装或执行。仓库后续可能变化，正式引入前固定并复核版本。受欢迎程度不是安全证明。

## 推荐组合

| 选择 | 适合本项目的工作 | 局限与接入方式 |
| --- | --- | --- |
| [Microsoft playwright-cli](https://github.com/microsoft/playwright-cli) / [官方 Skill](https://github.com/microsoft/playwright/blob/main/packages/playwright-core/src/tools/skills/playwright-cli/SKILL.md) | 让代理操作浏览器，复现上传、聊天、引用、下载、历史和页面切换；辅助把探索结果固化为 E2E。 | 项目已经有 Playwright Test 和浏览器工具，先复用，没必要再装一套才能开始。浏览器过程成功不证明后端权限和数字正确；关键发现落到现有 TS 回归。 |
| [Trail of Bits static-analysis](https://github.com/trailofbits/skills/tree/main/plugins/static-analysis) / [Semgrep Skill](https://github.com/trailofbits/skills/blob/main/plugins/static-analysis/skills/semgrep/SKILL.md) | Python/TS 等代码的危险模式、注入和不安全 API；归并扫描结果，再人工验证。 | 扫描器有误报和漏报，开源与 Pro 的跨文件能力不同。当前脚本依赖 Bash 等工具，Windows 需核对执行环境；不要声称装上 Skill 就已有扫描引擎或许可。 |
| [Promptfoo](https://github.com/promptfoo/promptfoo) / [redteam-run Skill](https://github.com/promptfoo/promptfoo/blob/main/plugins/promptfoo/skills/promptfoo-redteam-run/SKILL.md) | 受控模型/目标接好后，批量测提示注入、越权诱导、敏感信息泄漏和工具误用。 | 需要目标适配、数据范围、生成/评分方式及预算。该 Skill 面向已有红队配置；新项目仍要先配置。`--no-share` 不等于离线，也不会自动关闭攻击生成、评分和目标模型调用。当前不运行。 |
| [Anthropic webapp-testing](https://github.com/anthropics/skills/blob/main/skills/webapp-testing/SKILL.md) | 学习浏览器测试的观察、定位和验证步骤，适合补充参考。 | 其示例偏 Python Playwright；本项目现有 TS E2E 更适合复用。无需与微软方案重复安装。 |

对当前项目的建议是先用已有 Playwright 流程和本材料包做业务验收，再用静态检查找代码缺陷；真实模型红队放在目标、资料出站和预算明确之后。

## 两个具体适配点

1. Anthropic 技能示例使用 `networkidle`。聊天存在 SSE 长连接，等待网络空闲可能不适合作为完成条件。应等待匹配的消息/运行终态、错误或下载事件，并核对实际合同。Playwright 官方也不建议用 `networkidle` 作为通用测试就绪判据：[Page API](https://playwright.dev/docs/api/class-page#page-wait-for-load-state)。这是对本项目交互的适配判断，不是已复现的应用缺陷。
2. Trail of Bits 当前交互式 Semgrep 技能有扫描计划确认步骤，另有直接显式调用的 workflow。仓库中这些入口不能混为一谈；需按实际选用入口执行。关闭 metrics 也不表示配置获取、规则下载或其他网络请求自动消失。这里仅评估内容，没有调用技能或触发其执行流程。

## Skill 之外还要覆盖什么

- 依赖已知漏洞：可评估 [PyPA pip-audit](https://github.com/pypa/pip-audit) 及现有 JS 包管理器的审计能力；数据库查询通常需要联网，依赖告警仍须判断可利用性。
- 凭据误提交：可评估 [Gitleaks](https://github.com/gitleaks/gitleaks)；报告只保留脱敏位置，不把命中凭据贴进聊天。
- 业务安全：跨账号 session/run/附件/下载、撤权后恢复、来源和字段范围、错误信息泄漏，都必须用本项目的权限模型与请求链检查。通用规则无法替代。
- AI 语义：错误的 query 改写、摘要丢失限制、事实与建议混淆、只完成半个任务、文件未生成却报成功，需要本包的明确断言；不能只由另一个模型打分。

## 结果应如何交付

每个发现给出：严重性、实际受影响入口、复现前提、最小合成输入、期待/实际行为、代码位置或请求证据、根因和修复建议。确认漏洞、待验证线索、未执行检查分别列出。扫描器告警不直接升级为“已确认漏洞”；同样，零告警不等于系统安全。

不使用未知的“一键全量审计”脚本处理真实资料。不需要为了本次测试增加新的常驻服务、总控框架或重复记忆机制。
