# 系统清单、源码与运行基线

[阅读入口](00-reading-guide.md) · [完整清单JSON](inventory.json) · [清单CSV](inventory.csv) · [关系JSON](relations.json) · [覆盖统计](coverage.json)

## 保留的工作区

基线ID `audit-20261112-b01`。工作区 `E:/TraeWorkStation/enterprise-rag-v2`；分支 `codex/enterprise-rag-v2-snapshot-20261026`；HEAD `266cb23bdbdde639aa4ca3643e7a3854909d46f2`。

开工时 `git status --porcelain -z --untracked-files=all` 记录31,523项：1,024修改、330删除、30,169未跟踪。这个数字含大量历史验证/副本/报告资产，**不是31,523处业务补丁**。完整路径/状态在 [baseline.json](baseline.json)，变动统计在 [git-diff-stat](evidence/git-diff-stat.txt)。源码、脚本、前后端、skill、提示资源、配置模板、锁文件按路径登记；9,560份纳入hash集合，初始扫描scope另形成2,896文件清单。

本轮没有reset、checkout、stash、移动、清理、提交或修改既有业务文件，没有重启服务、改开关、生成用户业务产物、发布/回退知识库。新增仅本报告目录和 `.tmp/verification/architecture-audit-20261112/replay-01/` 的私有片段证据。基线是状态/hash记录，**不是完整备份副本**；V1与legacy_backup均未修改。

审计期发现其它写入：详见 [source-drift](evidence/source-drift.json)。聊天编排与模型适配器发生非纯行尾变化；分析卡片绑定各自读取时hash，未恢复/覆盖它们。不推定修改者身份，不终止其它会话/进程。后端进程已经启动，不能把磁盘最新代码视为必然加载。

## 范围、登记与分母

扫描根见inventory.metadata：API生产源码/测试、Alembic/config/scripts，Web src/e2e，Desktop src，packages，scripts，deploy，tests/evaluation与agent_acceptance，仓库skills，以及主要依赖配置。使用rg发现入口，再用Python AST和现有TypeScript/Vue解析器定位；没有导入app.main或构造生产Container来导出路由。

排除深入：node_modules、venv、__pycache__、dist/build、tests中的ws源码副本、.tmp验证副本、legacy_backup及旧生成文件内部。它们保留在基线排除记录或边界说明，不称死代码；旧报告/日志仅按当前链路取证。初始不限定文件深度，显式目录排除；Python AST解析错误0，前端244文件解析错误0。

|类别|实际分母/登记|已经做到|未做到|
|---|---|---|---|
|文件|2,896个扫描文件|路径、字节hash、类别与未知状态|不等于2,896文件逐函数理解|
|HTTP入口|314个源码装饰器；309个主API公开操作；另2个CLI embedding入口、3个测试假路由|309/309 live OpenAPI操作与源码handler一一匹配；参数/返回/直接调用/装配索引可导航|不是309条端到端运行；只有核心端点逐支深读，其余保留具体handler未知项|
|非OpenAPI入口|app factory/CORS/CLI/后台调度登记；框架docs/openapi/redoc等另列|通过源码与启动入口核对；本轮health/openapi/preview401可观测|未导出进程内完整app.routes；未证明不存在动态mount/WebSocket|
|前端页面|30叶子路由、29页面、26导航项、951模板事件绑定|30/30到组件/依赖/API导航；/dialogue深入，/knowledge由P2深入，/business入口差异已核对|其它页面未逐按钮业务验收；17个route语法对象不等于30叶子路由|
|前端状态/API|9 stores、156 store函数、177 API函数、166URL表达式、34事件分支|25组关键函数/协议卡；恢复/取消/文件三族行为可追|不把所有模板绑定或函数声明算已理解|
|后端装配与数据|935独立登记项，其中163 Container绑定+12扩展、178 registry/task/store、23后台点、7 CLI、14 registry声明|59选定符号中54主体深读、2部分、3导航；22组卡片|真实运行对象/全部任务启用状态未知|
|工具|该分工18工具声明；chat附件子集12个内嵌tool（另有能力registry）|参数/注册条件/handler及关键副作用见两份清单，chat子集7/12直接详解，余项沿共享handler或明确未知|声明数不等于当前actor可用工具数；未导出当前请求最终allowlist|
|配置|273类型字段、152嵌套YAML叶项；安全磁盘投影1297声明行|273默认/来源/刷新/运行未知均登记；210/273找到词法读取位置，63未知|152叶项未逐一核消费者；生产进程有效值运行确认0，不以858白名单磁盘值冒充|
|数据对象|95 ORM表；只读实际schema96表（含迁移元数据）|全部登记，12类关键生命周期表；当前release/manifest/模型状态有读证|全部表的所有创建/读写/过期者未深读；不以12/95虚算不同单位覆盖率|
|核心函数|90组详解；chat/知识/附件579登记符号中80详解；runtime59选定中54深读|输入/前提/分支/输出/状态/错误/结束逐组说明；共享仅一处维护|不同子集有交叉，不加总成全仓百分比；深层provider、全部格式等明确未知|
|运行场景|12个冻结场景|4/12有受控本地运行；S07当前状态核对；其余历史/受阻分类|当前登录实例完整端到端轨迹0/12；未运行/受阻不计通过|

不同类别本来有交叉：handler同时是函数、table同时是file中的声明，不能将表各行相加称“系统总入口”。主inventory嵌入/链接分工目录，保留每个目录的独立版本史：runtime `753→905→923→935`；chat `312→498→579`；前端按原语法分母与展开后的30路由另列。未知项未被删除以提高覆盖率。

## 环境与实例身份

* Python 3.12.8；实际项目venv的元数据：FastAPI0.138.1、Pydantic2.13.4、SQLAlchemy2.0.51、Alembic1.18.5、uvicorn0.49.0、LangGraph1.0.4、LangChain1.0.0。Node v24.13.0。安装版本与锁文件是两类证据；见 [Python元数据](evidence/python-runtime-packages.json) 和baseline锁文件hash。
* 5100 API/PID35368，5173 Vite/PID23348；app.main --no-reload。当前目录可从项目程序路径/启动入口推到仓库，但未读取进程cwd、也未导出所有已加载模块；这些留未知。启动时间的原始Windows epoch在processes中，用户时间用Asia/Shanghai。
* SQLite迁移20261107_0061；pdf内容版本97696b308caf4005bfe81bd90bf8f105；active release-17784424f9d447e4b5a584732ce29954。目录9文档/2748chunk，与只读DB/制品核对。完整版本列表在database-readonly-state。
* 已发布模型状态安全投影13用途/8模型；不读取凭据表值、不输出cookie/token，不尝试以本机数据库伪造生产会话。
* 初次受限进程探测失败，随后用只读宿主查询取得进程/监听证据；没有据第一次无结果判断“服务未运行”。Docker daemon未连通单列，不安装/启动Docker。

## 方法与工具记录

|工具/方法|实际使用与版本|局限|
|---|---|---|
|Git、rg、Python AST、stdlib SQLite|状态/hash/入口定位；mode=ro＋query_only；源码脚本保留于evidence|没有导入路径执行证明；只读数据库不是当前请求trace|
|现有TypeScript/Vue/esbuild|前端扫描、纯SseParser探针；esbuild0.21.5|只证明隔离解析行为，未把纯解析当真实浏览器业务验收|
|MCP管理目录|现有已认证只读连接；KB、文档、ChangeJob|无preview POST/聊天能力，本轮不使用其写工具|
|公开HTTP|health、OpenAPI、未登录preview401、当前Vite组件|schema可见不等于业务可执行；GET readyz会构造Container，因此未拿它做无副作用假设|
|Trail of Bits audit-context-building|只参考分析结构；固定官方提交 `e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff`，3份文档hash见[来源](evidence/method-source.json)|未安装或运行其第三方Workflow/命令；用宿主只读分工实现分析，不宣称工具验证了项目|
|Serena|可用工具列表未发现其接口，未安装|用AST/rg替代导航；查询不到引用不能判死代码|
|pydeps/dependency-cruiser/RAGFlow|本轮未运行/未部署|未把安装当前置工程；旧RAGFlow比较只作历史材料，不宣称效果优于本项目|

附带执行指令被用作本次调查方法和交付要求，没有把其中“当前故障”当已被运行证实的事实，也没有据它否认现有架构治理合同。方法来源是[官方固定版本](https://github.com/trailofbits/skills/tree/e4dd0bb5b15535f7c5a0834187dffba6ac37e4ff/plugins/audit-context-building)。

## 四种状态分别收口

**清单登记：已交付所发现条目及未知状态。静态映射：核心链路已形成可导航记录，外围/深层未读明确保留。运行核对：局部完成，完整认证端到端未完成。根因诊断：SSE合同缺陷已隔离证实；当前试检索原故障尚不能绑定到一次新的真实失败。**


结束检查补充：15个已有文件相对b01变化（8生产、6测试、1合同）。两时点hash保留；相关卡片已补核，不能据此认定修改作者或全部运行影响。API逐支核心卡片覆盖12/309，其余handler与直接调用可导航但未逐支深读。
