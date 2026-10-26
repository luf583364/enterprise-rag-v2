# 员工页面全流程：本轮边界核对

日期：2026-10-23。状态：**尚未完成完整浏览器业务验收**。

## 已补齐与复测

- `SkillRunPanel.vue` 将合计明确为基准及各来源选区输入总数，匹配明确为关系数量，变更明确为单元格数量，避免将 5 个输入数据行和 3 个结果行解释为丢行。
- 部分完成仍显示“部分完成”，引导员工在结果“异常”工作表查看原因、影响及处理建议；没有把总异常数伪装成异常行数。
- `pnpm exec vitest run src/components/dialogue/SkillRunPanel.test.ts`：2 个用例通过，分别覆盖无未解决问题及有未解决问题。
- `app/tests/test_office_employee_upload_boundary.py`：CSV/XLSX 两个参数用例通过。独立 SQLite、正式密码校验和 HttpOnly 登录 cookie、正式 `/api/chat/attachments` multipart 路由、实际 ParserRouter、CatalogChatAttachmentStore；校验前导零、原件字节保持、匿名/跨会话/跨用户/退出后的拒绝。
- 后端复测命令：`python -m pytest app/tests/test_office_employee_upload_boundary.py -q -x --tb=short --basetemp ../../.p/employee-upload-1023b`，TEMP/TMP 指向仓库独立 pytest 临时目录。

以上是界面组件及 HTTP 集成证据，**没有模型调用，也不是浏览器端到端成功证据**。没有生成新的业务产物。

## 未完成的真实浏览器路径

现有 `verify_office_composer_v1.mjs` 真实挂载组件但使用合成父状态；现有 real-agent probe 复用测试 rig 的身份会话并直接构造 `start_context`，后续用 TestClient 调用下载。这两类证据均有效，但不能合并声称“真实登录 → 上传 → 正式 chat 路由 → Agent → 下载 → 历史”通过。

下一最小任务是建立独立完整应用 Container，使用独立状态库、附件目录、端口，实际密码登录；仅接入现有批准模型的受控入口与当前合成源授权。必须通过生产 `/api/chat` 路由创建任务，不能替换为 bridge 的直接调用。浏览器正式上传的 CSV 再进入源授权、表格执行和内容核验；完成后刷新历史并下载同一核验版本。

本轮没有将这项准备工作未完成描述成 Docker、模型或系统权限阻塞；没有更换共享服务配置，也未重启共享 API。

## 共享服务实际状态（只读观察）

- `http://127.0.0.1:5100/health` 返回 HTTP 200，内容 `{"status":"ok","version":"0.0.0"}`。
- 5100 监听者 PID 22344（python），启动时间 `2026-10-23T05:14:46.9697780Z`；可读取命令行，未带 `--reload`。
- 前端 5173 HTTP 200，PID 28124（node），启动时间 `2026-10-23T00:44:03.3854858Z`。
- 观察时 `office_workbook_execution.py` 最后写入 `2026-10-23T05:37:52.9666244Z`，晚于 API 启动；这些信息不能证明本轮后端变更已经加载。健康接口不提供源码指纹，不能仅凭 health 的版本号确认具体加载代码。

没有自动切换生产技能、共享数据库或模型；真实业务验收仍暂停。
