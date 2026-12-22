# 销售查询子 Agent 与业务接口 v1

本版接通按自然月统计的销售额 `sales_amount_total`，币种为人民币。聊天和销售 BI 复用同一查询规则与执行工具。其他平台可实现相同的 HTTPS 合同，或替换项目内的业务端取数实现。新增指标时需要单独确认统计口径、单位和可见范围。[OpenAPI 与请求响应样例](business_sales_provider_v1.openapi.yaml) · [架构决定](../decisions/2026-12-09-business-platform-query-adapter.md)

## Supervisor 如何调用

路由层把澄清答案合并进当前任务。用户先给年份，再确认指标，执行节点收到含指标和期间的结构化输入。新的知识主题由知识检索能力处理。

Supervisor 通过执行器调度 `descriptive_analytics.execute_goal(invocation, dependencies, cancellation)`。节点验证来源、指标授权、行与字段规则及执行预算，再由受控工具向固定地址发送一次请求。业务端负责鉴权和读取指定快照。工具核验回执后，Evidence、Analysis 和 Delivery 复用项目现有主链。金额回执和版本号随执行结果保留。[执行节点](../../apps/api/app/application/execution/goal_descriptive_analytics_tool.py) · [业务端入口](../../apps/api/app/cli/sales_provider.py)

## 业务端合同

`POST /v1/sales/metrics/query` 接受一个来源、一个规则和 1 至 120 个连续完整月份。比较两个期间时，各次调用使用同一绑定。2024 全年填写 `period_start=2024-01-01` 和 `period_end_exclusive=2025-01-01`。

- 请求体含 `source_id`、`binding_version`、`rule_id`、`rule_version`、`definition_hash`、`data_version`、起止日期及 `granularity=month`。请求头含 `X-Request-ID`、`X-Trace-ID`、`X-Deadline-At` 和签名委托。
- 双向 TLS 识别调用服务。Ed25519 委托绑定调用证书、账号、工作区、授权修订、请求、节点、范围和完整选择条件。有效期取节点预算、授权有效期及 60 秒三者中最早的时间。业务端读快照前及返回数值前均核对当前业务授权。
- 成功响应含 `receipt_id`、`request_id`、`scope_ref`、原选择条件、`data_as_of`、`unit=CNY` 和 `months[]`。每月恰好一项，金额使用十进制字符串。`value="0.00"` 是可核验的零。`state="empty"` 表示已经检查该月，没有符合口径的订单。未发布的月份不能计作零。部分期间缺月时拒绝给出整段合计。
- 业务侧记录请求、节点、回执和数据版本。DHE 复核版本、期间、币种、来源、授权范围和月份完整性。用户问题、模型输出和前端均无法指定数据库地址或 SQL。

| 失败条件 | 运维和页面可据此区分的结果 |
| --- | --- |
| 业务端拒绝账号授权，或接口只提供全公司合计而当前授权有限定 | 拒绝交付金额。分别说明未授权或无法落实该范围。 |
| 请求期间超出获准来源的档案覆盖 | 聊天和 BI 显示请求期间与已发布覆盖期间。业务端独立核查超界时返回 HTTP 422 及首末月份。 |
| 快照尚未发布、版本变化、快照内部缺月 | 业务端返回对应的 409 原因，缺月响应带月份清单。页面区分尚未发布、固定版本不可用与月份不完整。 |
| 建连超时、等待响应超时、业务端主动 504 | 分别说明连接阶段、等待阶段或业务端预算耗尽。 |
| 服务凭据无效、来源口径变化、回执缺月或版本不符 | 按安全原因提示检查连接、发布定义或回执。失败时保留请求编号。 |

BI 沿用 `POST /api/data/sales/query`。已识别的分析失败可返回 `detail={code,message,request_id}`；页面使用服务生成的中文说明。已有的规则停用、登录失效等错误仍支持原字符串格式。

## 在可访问 Oracle 后启用销售额

### 管理员更新销售数据

沿用已批准的销售额口径、来源档案和只读 `sales_db`。业务端负责生成按内容摘要命名的月度快照。DHE 负责核验版本、选择当前查询使用的快照，两端继续通过双向 TLS 和签名委托通信。准备新文件本身不会切换查询版本。

首次启用时，在业务端已有的 `service.json` 中将允许更新的 DHE 账号 ID 登记在 `publication_admins` 数组中，默认空数组关闭该管理操作。DHE 在原销售接口和受控查询开启的环境中设置 `FF_V2_SALES_PUBLICATION_REFRESH_V1=true`。加载代码及配置后，管理员到「销售数据库 → 原月报 → 销售额」点击「更新销售数据」。账号需要平台管理能力及当前销售额查询授权。后续正常更新无需再复制版本号或重启。来源档案、截止日期或指标口径调整仍须先发布相应治理配置。

业务端将完整文件写入原 `publication` 旁的同名 `.versions` 目录；DHE 只在校验回执、复核权限后，原子替换客户端配置旁的 `<配置名>.publication.json`。分别授予相应进程对这两个位置的写权限。共用一个查询版本的 DHE 实例需使用同一个支持文件锁和原子替换的配置目录。并发更新返回冲突。生成失败或核验失败时保留上次成功版本和更新时间；若从未成功过且没有原固定版本，查询继续提示尚无快照。超时或客户端断开时以重新读取的状态为准。

管理端 `GET /api/admin/sales/publication` 读取启用状态、版本与成功更新时间，`POST /api/admin/sales/publication/refresh` 不接收路径、SQL、日期或业务数据。业务端准备操作只返回版本元数据。历史报告仍按自身报告版本读取；普通查询继续校验每次请求固定的版本及授权。关闭更新开关并重启 DHE 后恢复原配置文件指定的固定版本，历史文件保留。以下手工步骤仍适用于首次部署及固定版本模式。

### 手工建立固定版本

1. 在**业务侧运行机**安装项目后端环境，准备已批准的 LF 来源档案和只读 `sales_db` 配置。Oracle 驱动与凭据只交给执行发布的业务侧进程。在 `apps/api` 下执行以下 PowerShell 命令，输出路径中的文件名就是不可变的版本。

   ```powershell
   .\.venv\Scripts\python.exe -m app.cli.sales_provider publish-oracle D:/dhe-sales/publications
   ```

   发布命令在同一个 Oracle 只读事务中核验表结构并执行已登记的 `sales_amount_total_by_month`，使用绑定参数和已批准的覆盖月份。只有成功读完并校验各月份后才发布文件。`data_as_of` 沿用来源档案的最新订单日期。每次更新业务金额都须重新发布；旧文件可用于对账和回退。

2. 在业务侧准备 `service.json`。把示例中的路径、监听地址和文件名换成本机批准的值。服务证书的主机名须与 DHE 配置的 HTTPS 主机名匹配。

   ```json
   {
     "address": "127.0.0.1",
     "port": 15443,
     "server_cert": "D:/dhe-sales/tls/server.crt",
     "server_key": "D:/dhe-sales/tls/server.key",
     "client_ca": "D:/dhe-sales/tls/client-ca.crt",
     "issuer_public_key": "D:/dhe-sales/tls/dhe-issuer.pub",
     "grants_file": "D:/dhe-sales/grants.json",
     "publication": "D:/dhe-sales/publications/<发布命令返回的文件名>"
   }
   ```

   `grants.json` 是业务方维护的数组，初始可用 `[]`。每条有效授权须包含 `actor`、`workspace`、`authorization_revision`、`source_id`、`scope_ref`、带时区的 `valid_until`。其中 `scope_ref` 用合同中的 `sales_scope_ref(source_id, row_policy_refs, field_policy_refs)` 从获准的实际节点范围生成。业务方应只对具有整源销售额读取权限的账号登记该范围。账号撤权或修订变更时同步更新此文件，服务逐次读取。超级管理员仍需匹配业务端有效授权。[范围摘要算法](../../apps/api/app/domain/analytics/sales_provider.py)

   ```powershell
   .\.venv\Scripts\python.exe -m app.cli.sales_provider serve D:/dhe-sales/service.json
   ```

3. 在 **DHE 运行机**配置 `SALES_PROVIDER_CONFIG` 指向客户端 JSON。下例为同机部署，分机部署时换成业务内网的受信 HTTPS 地址。签名私钥和客户端 TLS 私钥留在 DHE。用发布文件的文件名去掉 `.json` 填写 `data_version`，从同一文件复制 `schema_fingerprint`、`data_as_of`。

   ```json
   {
     "endpoint": "https://127.0.0.1:15443/v1/sales/metrics/query",
     "ca_file": "D:/dhe/tls/server-ca.crt",
     "client_cert": "D:/dhe/tls/client.crt",
     "client_key": "D:/dhe/tls/client.key",
     "signing_key": "D:/dhe/tls/issuer.key",
     "data_version": "<64位快照摘要>",
     "schema_fingerprint": "<64位表结构摘要>",
     "data_as_of": "<发布文件中的带时区时间>"
   }
   ```

4. 设置 `FF_V2_SALES_PROVIDER_V1=true`，保留既有销售分析、查询规则授权、企业资源授权和节点授权开关。在规则管理核对当前销售额定义和账号范围。加载新的业务端配置和 DHE API 配置后，以相同账号在聊天、销售 BI 和业务方基准中核对同一月份及年度合计。临时测试证书和合成金额仅用于隔离测试。

5. 更新或回退快照时，将业务端文件路径和 DHE 的版本、指纹及截止日期同步指向同一份已批准发布，并重启两端以加载绑定。切换期间版本不一致会明确失败。关闭 `FF_V2_SALES_PROVIDER_V1` 并重启 DHE 会恢复旧适配器的选择逻辑。业务环境禁止 DHE 直连 Oracle 时，回退应使用上一批准的业务接口快照，或暂停销售额查询并保留数据库网络隔离。
