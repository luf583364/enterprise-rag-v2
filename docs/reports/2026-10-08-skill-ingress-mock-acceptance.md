# 统一 Skill 接口与 AIHOT 模拟验收

日期：2026-10-08。依据所有者对
[ADR](../decisions/2026-10-08-unified-skill-ingress-and-aihot-v1.md)及
[接口合同](../api/enterprise_skill_ingress_v1.md)的批准实施。
所有者明确 AIHOT 尚未部署，本批仅实现接口和模拟验收。

## 已实施

- 标准 `SKILL.md` 的安全 YAML/UTF-8、相对路径、链接/重解析点、文件数与字节预算检查；
  封印实际文件字节与摘要，不执行 scripts、安装依赖或自动扫描目录。
- 内置 V1 与审核 V2 共用 `SkillCatalogProvider` 协议；外部清单精确关联
  package、Manifest、review、adapter、schema、plan template、完整供应链回执和激活/撤销状态。
  保留原内置 V1 pin 和接口。没有可激活的真实 AIHOT 审核清单；用例回执均为 synthetic。
- AIHOT 声明包装与固定 GET：最新资讯、公开关键词搜索、当前热点。单次执行不翻页、不重试、
  不读取原文，沿用既有 DNS/目标/IP/响应限制和网络审计控制。
- 宿主 DI 端口及原 Routing 单目的/指令精确绑定；原 PlanValidator 和 PlanExecutor 调度。
  Evidence 重核当前状态并逐 requirement 封印新闻；确定性 Analysis 核验服务返回字段，
  原 DeliveryPlanner/AnswerViewProjector 生成带原 Evidence 引用身份的视图。
- 明确限制：摘要/标题由提供方生成，热点数值由提供方报告，原文未读取。
  发布时间未知不由发现或抓取时间替代；业务 data_as_of 仍未知。
  真实空响应保留执行来源，但 Analysis 拒绝事实交付，不生成看似真实的空清单。
- 两个默认关闭开关、四处配置注释与镜像、显式包检查 CLI。

AIHOT 上游版本固定为 `6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48`；
只读核对了该版本 OpenAPI，包含 nullable score 规则。
本仓库的 `apps/api/config/skills/aihot-read/SKILL.md` 是受限适配器声明包装，
不表示上游应用本身已经符合标准 Skill 或已经部署。

## 验证

从 `apps/api` 使用仓库虚拟环境执行：

```text
python -m pytest app/tests/test_aihot_read_tool.py app/tests/test_skill_package_inspection.py app/tests/test_skill_catalog_provider.py app/tests/test_skill_runtime_contract_v1.py app/tests/test_fixed_e0_skill_plan_compiler.py app/tests/test_plan_executor_v2.py app/tests/test_governed_http.py app/tests/test_container_wiring.py app/tests/test_capability_authorization_v1.py app/tests/test_configuration_surface_fixtures.py -q --tb=short --override-ini addopts= --basetemp .test-tmp/skill-ingress-20261008-12
```

结果：**248 passed, 1 skipped**，耗时 28.82 秒。
跳过为当前 Windows 环境没有符号链接创建权限；另有无需该权限的重解析点拒绝用例通过。
一项警告为现有 FastAPI/Starlette TestClient 对 httpx 的弃用提示。
最后补充纯 Evidence 入口对原调用权威哈希的核对后，`test_aihot_read_tool.py`
再次验证 **36 passed**（2.84 秒，临时目录后缀 13）；未继续扩大测试范围。

覆盖三个操作到原交付视图的完整模拟、逐条引用、原指令身份、限流/503/304/超时映射、
原传输政策拒绝保真、取消前零调用、调用中撤销/源禁用、返回后的重新准入、
跨 actor/来源版本拒绝、不能替换编译输入或原封印 Routing 权威、不能忽略其它 Goal、真实空结果拒绝交付、
内置与外部 V1/V2 精确 pin 兼容、默认关闭与依赖/公共镜像一致性。
相邻网络/权限/来源/服务均为 fakes 或合成测试数据，没有真实资讯、模型或业务工具调用。

本批 Ruff check/format 与范围内 diff 检查通过。未执行 A/B、全量项目回归、前端或浏览器验收；
本批没有修改公开 SSE 或前端。工作区其它既有改动不属于此次测试结论。

实际配置单独只读核对：根 `.env`、`.env.example`、两份 application YAML 的
新开关均为 false，且紧邻中文用途/依赖/边界/回滚注释；没有输出凭证或连接配置。
实际 CLI 返回 `SKILL_PACKAGE_INGRESS_DISABLED`，没有读取或激活 AIHOT 包。

## 开关与后续条件

| 开关 | 当前 `.env` | 前提与回滚 |
| --- | --- | --- |
| `FF_V2_SKILL_PACKAGE_INGRESS_V1` | `false` | 仅显式包检查和审核工件读取；关闭外部 Provider 不可读，内置 Provider 不受影响 |
| `FF_V2_AIHOT_READ_V1` | `false` | 包接入、enforce Grant、新闻权限、明确源注册和原网络/模型/web_search 控制；关闭拒绝编译/执行/新 Evidence 准入 |

改变根 `.env` 后重启 API。开关不能授予权限、指定未经批准的 URL 或绕过审计。
取消禁止结果准入，标准库 HTTP 工作线程仍至传输期限结束；立即中断在途连接尚未真实验收。
现有 P6 和其它能力开关保持原值，本批没有自动切流、提交、推送或打 tag。

普通聊天尚未接入或切换到 AIHOT；只完成批准的接口与全链模拟，不能称真实运行验收通过。
真实阶段仍需：部署服务及其 URL、内容使用许可、精确审核清单及批准来源、
当前授权会话/模型网络控制绑定，然后完成宿主聊天接线与真实 GET、引用、撤销/回滚验收。
标准包格式可以继续复用；其它开源 Skill 的业务执行仍需审核并注册相应适配器。
