# ADR：在现有 Python 身份边界内加固认证

负责人已授权按交付计划先验证对话，再加固认证。保留原身份库、Cookie 会话、Capability、
ScopeGrant 与五层职责，不增加 Java、认证服务、依赖、数据库 schema、SSO 或 MFA 提供商。

## 已确认的问题与最小修改

1. 原 scrypt 为 N=16384/r=8/p=1；采用 [OWASP 密码存储建议](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
   中的 N=16384/r=8/p=5 组合，不增加原单次约 16 MiB 的核心内存。当前机器 8 次串行中位数
   144.9ms，4 并发单次 145–148ms，校准记录在本批日志。旧参数仍可验证，仅正确登录后升级，
   不批量改密码，不把更高内存的已有哈希降级成当前参数。
2. 原登录成功记录与 session 插入分开提交，验密与创建间的密码重置可签发旧凭据会话。
   现在用已验证的密码哈希作条件，把状态/锁定检查、成功记录、可选升级与 session 插入放在
   原 IdentityStore 同一事务中。若并发升级改变哈希，只重新读取并验证一次；重置后旧密码
   不通过验证，不覆盖新密码。没有宽松回退或无限重试。
3. 原 Cookie 写操作没有统一的来源核验。现复用原 principal 解析入口，在 Cookie 的非安全
   方法上先检查 Origin，再认证/执行；登录和退出单独覆盖。拒绝跨站 Fetch、null/畸形/未授权
   Origin，支持当前请求来源和显式 CORS 来源。无浏览器来源头的 JSON SDK 保留兼容，
   Cookie 的无正文/上传客户端须显式传可信 Origin；API-key 的无 Cookie MCP 不受此限制。
   依据为 [OWASP CSRF 防护建议](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
4. staging/prod 启动时强制 Secure Cookie、明确 HTTPS CORS 来源，禁止来源通配符。
   登录、退出与受来源检查的 Cookie 写操作要求 ASGI 请求协议为 HTTPS，HTTP 返回 403
   `https_required`。本地 dev/test 的 HTTP 仍可使用 Secure=false。TLS 终止代理覆盖
   `X-Forwarded-Proto`，Uvicorn 只信任配置的实际代理地址。部署入口应在接收凭据前保证 HTTPS。
5. 部署 API-key 的有效能力取当前角色能力与固定六项集合的交集：KB 读/管理、平台维护、
   运行态读取、审计读取、bad-case 读取。保留现有 MCP 文档操作与运维入口的原授权检查，
   不继承后续新管理员能力，不授予人员/角色/资源授权修改、发布激活或业务执行能力。
   它仍是共享的部署内容/运维凭据，不是用户身份或完整的服务账号系统。

## 交付与回退

公开登录/会话 DTO 和 Cookie 名称不变，无需数据迁移。认证属于强制控制面，不增加可关闭的
安全绕过开关。代码回退须按本批增量恢复并重启 API；旧验证器已读取 p 参数，能验证本批
升级后的哈希，不重置已升级密码。保留身份库与会话记录，不复制凭据到日志。

测试覆盖旧哈希与错误密码、密码重置窗口、并发登录、来源拒绝无副作用、合法 Cookie 写、
生产配置拒绝、交互账号原权限与受控 key 兼容；真实 HTTPS/企业身份平台需在实际部署环境验收。
