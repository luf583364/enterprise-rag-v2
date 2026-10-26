# 100条逐例结果

PASS只在所列层级成立；全部真实业务新验收均未执行。详细前置、步骤、期望、证据字段见case-results.jsonl。

| 编号 | 用例 | 状态 | 层级 | 实际结果或阻塞 |
|---|---|---|---|---|
| 001 | QA-01 固定 KB 问题回归 | BLOCKED | live-required | 固定KB旧缺陷仍列于记录结项报告；本轮没有该原题的新模型调用许可，也未把附件阅读成功当成KB通过。 |
| 002 | QA-02 知识库没有答案 | BLOCKED | live-required | 知识语义核验隔离回归可作补充；未对冻结2026制度执行真实模型的2027问题，不能证明语义拒答质量。 |
| 003 | QA-03 无权资料隔离 | BLOCKED | isolated-partial | 已跑来源、会话、角色隔离回归；未完成附件指定的双账号唯一标记问答与员工诊断整链路。 |
| 004 | READ-01 已关闭单问题回归 | BLOCKED | live-required | 保留张三原题已关闭的历史结论；本轮未重复原件上传及真实模型/员工刷新链，原题调用许可未延展到本轮，不预设回归失败。 |
| 005 | READ-02 附件分析超时定位 | BLOCKED | historical-read | 两旧Trace定位到分析模型60032/60030ms超时，工具125/62ms；当前历史已投影失败。缺新诊断依据及调用许可，未重试。 |
| 006 | READ-03 复合问题限制 | BLOCKED | live-required | 已核对singleton/复合查询边界并运行targeted回归；未进行该复合自然语言问题的新模型验收。 |
| 007 | WRITE-01 有来源摘录 | BLOCKED | live-required | 现有摘录核验/文件检查机制已测；员工选择器当前无已发布技能，且未获本轮模型调用许可。 |
| 008 | WRITE-02 自由改写探索 | BLOCKED | contract-gap | 现有办公合同是原文摘录/受控字段，不是自由改写；缺批准的改写及事实保真验收合同。 |
| 009 | WRITE-03 原文件局部修改探索 | BLOCKED | contract-gap | 未找到DOCX局部文字编辑且保持所有原格式的已批准合同；不能把生成新摘录文件当成局部编辑。 |
| 010 | COMPARE-01 明确文本差异 | BLOCKED | live-required | 确定性制度差异、漏改与否定词核验已测；缺新员工执行及DOCX/PDF/PNG整链路验收。 |
| 011 | COMPARE-02 相同内容不制造差异 | BLOCKED | live-required | 全源文本无变化判定回归已测；未按指定两个文件执行模型和员工下载。 |
| 012 | COMPARE-03 复杂比较边界 | BLOCKED | contract-gap | 当前合同不承诺复杂合并单元格、跨段语义、版式与修订痕迹；支持边界已记录，未伪装成回归通过。 |
| 013 | EXTRACT-01 已支持强类型字段 | BLOCKED | live-required | 会议四字段核验及未知值回归已测；本轮未生成并检查指定会议产物和员工历史。 |
| 014 | EXTRACT-02 缺失信息不补造 | BLOCKED | live-required | 不凭空补负责人/日期、不把建议升级决定的机制回归已测；真实语义抽取质量未验。 |
| 015 | EXTRACT-03 任意 schema 探索 | BLOCKED | contract-gap | 未有供应商/税率/付款条件/合同风险的通用schema合同，不能套用会议字段或补造风险结论。 |
| 016 | SHEET-01 纵向合并保真 | BLOCKED | isolated-partial | 精确001/002/003/004合成CSV经真实文件转换得到4行并保留前导零；未做员工上传、Agent执行及授权下载。 |
| 017 | SHEET-02 多来源补列 | BLOCKED | isolated-partial | 多来源补列与来源冲突、空值机制已测；本轮没有主表/B/C员工完整上传、执行、下载、历史链。 |
| 018 | SHEET-03 两表对账 | BLOCKED | contract-gap | 现合同保留左右值及value_difference/right_only，不计算右减左的金额差额；不能自定义10元计算后声称产品已输出。 |
| 019 | REPORT-01 来源摘录报告 | BLOCKED | live-required | 原句摘录/来源绑定与篡改拒绝已测；无新模型许可且共享技能仍draft，未交付本例DOCX。 |
| 020 | REPORT-02 材料不足时不编经营结论 | BLOCKED | live-required | 缺收入/成本时不准新增事实的核验已测；未执行该自然语言问题，不能以内部拒绝代替员工回答验收。 |
| 021 | REPORT-03 报告引用权限 | BLOCKED | isolated-partial | 底层跨actor/session/run读取、下载隔离通过；未完成给定外部报告引用纳入新报告的整条链，office_skill_chat发布夹具还因缺配置字段中断（T-01）。 |
| 022 | PPT-01 简单 PPT 正常回归 | BLOCKED | live-required | 旧简单样本接受、坏样本拒绝回归已测；未启动新的原样例员工生成及逐页下载验收。 |
| 023 | PPT-02 三来源多页缺陷复验 | BLOCKED | historical-read | 两历史trial分别6/5次请求且各1次60秒超时，无员工任务或产物；已复核原记录，不新增第三次试跑或加预算。 |
| 024 | PPT-03 取消与迟到结果 | BLOCKED | isolated-partial | 任务服务取消及迟到结果回归通过；未完成本例PPT员工点击取消、页面下载入口和调度计数的同一次联动验证。 |
| 025 | MEETING-01 四项标准答案回归 | BLOCKED | live-required | 保留原四项及第2项已关闭的代表验收；会议执行、核验回归已测，本轮没有新真实员工生成。 |
| 026 | MEETING-02 建议不冒充决定 | BLOCKED | live-required | 建议/决定、发言人/负责人及未知值边界回归已测；真实模型本次抽取与下载仍未验。 |
| 027 | MEETING-03 相近材料不串结果 | BLOCKED | live-required | 并发任务/产物作用域隔离已有回归；指定两份不同日期会议的真实答案及历史未重新生成。 |
| 028 | FILE-01 PDF 4a 候选验证 | PASS | offline-read | 4a精确rev2/pin/trial和XLSX/PDF/PNG hash一致；两页27+137个非空单元格值均在PDF文本中、无越界文字；全页可读。当前员工selector未包含该draft，候选不等于已发布。 |
| 029 | FILE-02 完整表格副本与限制 | BLOCKED | isolated-partial | 副本格式/公式不重算、整本PDF拒绝机制已测；固定Worker子进程检查受隔离边界限制，未新做员工完整副本验收。 |
| 030 | FILE-03 版本 pin 与下载隔离 | BLOCKED | isolated-partial | 目录pin和产物权限分别通过；旧任务跨新候选后两次下载hash的完整链缺证，相关office_skill_chat夹具失败（T-01）。 |
| 031 | ROUTE-01 同一主题，不同执行意图 | BLOCKED | live-required | 语义上下文/受控路由回归已跑；解释、查询、先不查三类原始自然语言未在当前模型验收。 |
| 032 | ROUTE-02 多轮条件替换 | BLOCKED | live-required | 纠正条件/退休旧pending/取消不执行回归已跑；没有完成指定三轮的当前语义模型路径。 |
| 033 | ROUTE-03 澄清后保留 Excel 要求 | BLOCKED | live-required | 已有待办恢复与输出偏好合同回归作补充；指定澄清后的Excel偏好整链路未验。 |
| 034 | MODEL-01 目录刷新与自定义值保护 | PASS | isolated | 目录同ID名称更新、失败保留旧目录、自定义字段保护、未知能力和不自动发布均由隔离API/前端回归验证；未刷新共享目录。 |
| 035 | MODEL-02 正式聊天模型菜单 | PASS | live-read | 首次、关闭重开、刷新后打开共3次菜单一致：6个chat模型均在当前release/rev8中，未混入OCR/embedding；未调用模型。 |
| 036 | MODEL-03 切换模型不继承资料外发许可 | BLOCKED | isolated-partial | 接收方、用途和授权单因素隔离通过且无真实外发；未把界面A切B、请求闸门与零发送日志串成同一场景。 |
| 037 | AUTHFILE-01 政策允许的附件 | PASS | isolated | 附件预授权作用域、当前身份与原文件版本核对后允许进入受控执行；测试传输为替身，业务答案质量另列。 |
| 038 | AUTHFILE-02 政策不覆盖的请求 | PASS | isolated | 接收方、用途、文件/版本不匹配和撤权分支在发送前阻断，未复用旧allow；无真实外发。 |
| 039 | AUTHFILE-03 授权通过但分析失败 | BLOCKED | isolated-partial | 隔离流/持久化/历史投影及当前两条旧失败GET均确认失败原因；本例新超时替身到当前页面再刷新的同一次完整浏览器链未完成。 |
| 040 | OCR-01 用途绑定与预算核对 | BLOCKED | read-partial | 当前release含独立glm-ocr用途，二进制预算回归已测；缺同一当前实例的真实OCR请求身份/有效配置预算运行证据；原件OCR测试还有替身绑定问题。 |
| 041 | OCR-02 清晰图片识别 | BLOCKED | live-required | 清晰图片真实识别需本轮资料/用途/接收方模型许可，当前没有；未发送。 |
| 042 | OCR-03 无法可靠识别的图片 | BLOCKED | live-required | 不可靠图像不能编造的策略/错误路径有回归；未执行真实模糊图片识别，不能证明实际置信行为。 |
| 043 | SKILL-01 导入与兼容检查 | PASS | isolated | 隔离包导入、引用/依赖/兼容错误、检查与trial/发布分离已测；未在共享登记或发布。 |
| 044 | SKILL-02 精确版本 trial 与员工授权 | BLOCKED | live-required | 隔离trial/pin/员工授权链作为补充；当前共享员工selector空、候选未发布，本轮不能做正式员工使用验收。 |
| 045 | SKILL-03 纯文本指令技能关闭保护 | BLOCKED | baseline-drift | 附件假设共享false已过时：磁盘.env为true；当前只读端点不能证明进程生效值。隔离off/on保护已测，未改共享开关。 |
| 046 | RBAC-01 菜单权限与接口权限一致 | BLOCKED | isolated-partial | 角色API/菜单静态与store回归已测；没有在独立运行实例完成管理员、分析员、只读员三账号浏览器与已知资源直达全矩阵。 |
| 047 | RBAC-02 多角色与撤权 | PASS | isolated | 隔离多角色并集、版本冲突、当前权限刷新/撤权旧会话限制均已测；没有变更正式角色。 |
| 048 | RBAC-03 停用与诊断 | BLOCKED | isolated-partial | 停用/撤销会话的服务与API隔离通过；未完成指定停用后各访问分支及员工/管理员权限诊断的完整对照。 |
| 049 | SALES-01 登记指标对标准答案 | BLOCKED | isolated-partial | 登记指标、Decimal、受控SQL边界与完整分析交付机制有合成回归；缺本例三指标独立标准答案到实际查询入口的完整冻结数据验收。 |
| 050 | SALES-02 时间边界与空结果 | BLOCKED | isolated-partial | 零/空/失败、整月边界与不补零回归已测；未将所有指定时间边界与实际合成数据库查询绑定成同一验收链。 |
| 051 | SALES-03 超范围查询拒绝 | BLOCKED | isolated-partial | 非法SQL/物理字段/权限参数合同拒绝已测；原自然语言入口识别和拒绝未经当前模型验收，不以DTO拒绝代替它。 |
| 052 | LOGISTICS-01 月度指标对数 | BLOCKED | isolated-partial | 物流计数/吨数共享证据、分析、导出机制通过；缺指定冻结数据标准答案到完整查询入口的独立对数。 |
| 053 | LOGISTICS-02 BI 与 Agent 同值 | BLOCKED | contract-gap | 当前logistics标准报告开关false，BI/Agent双入口的同一冻结口径验收材料不足；不能仅因共用分析代码就判同值。 |
| 054 | LOGISTICS-03 未开放能力边界 | BLOCKED | isolated-partial | 受控输入/指标目录越界拒绝通过；三个自然语言原请求的入口识别、答复和无跨源执行链未验，不能以DTO拒绝代替。 |
| 055 | TRADE-01 快照数值与版本 | PASS | live-read | 只读API与本地冻结快照版本/hash/数值一致；看板392540总记录、各类及当前采购方指标相符。未刷新原始数据。 |
| 056 | TRADE-02 只读与管理员边界 | BLOCKED | isolated-partial | 真实权限依赖的隔离API拒绝、撤权及快照完整性通过；普通员工界面与未经授权写入请求的完整操作矩阵未执行。 |
| 057 | TRADE-03 候选结果不升级为经营结论 | BLOCKED | isolated-partial | 当前看板/API明确保留候选、身份未核实及记录非订单限制；未提交本例“直接确认已验证经营结论”的语义请求，不能把静态提示当模型拒绝验证。 |
| 058 | LOOP-01 不同结果触发不同下一步 | PASS | isolated | 可控首查不同值/缺项驱动不同后续步骤、finish/clarify；真实调度器及受控输入绑定、模型替身回归通过。 |
| 059 | LOOP-02 预算、取消与迟到结果 | PASS | isolated | 超时、取消、预算耗尽停止调度，迟到proposal不能复活；模型等待/工具预算/状态回归通过，无预算增加。 |
| 060 | LOOP-03 真实输入许可闸门 | PASS | isolated | 缺许可、过期、模型/接收方/版本/hash变动在规划输入发送前拒绝，开关不能代替批准；零真实模型。 |
| 061 | RECORD-01 记录与真实执行一致 | PASS | live-read | 读取既有成功销售request五层快照并与原Trace/产物引用核对；整体partial如实保留，未将缺失policy/index事实补造为完整。 |
| 062 | RECORD-02 历史 GET 不改写原事实 | PASS | live-read | 已知会话重复GET返回相同；核对65条消息原始行前后hash一致。trial记录关联另有隔离回归，未补写旧历史。 |
| 063 | RECORD-03 失败诊断与敏感信息 | PASS | isolated | 合成失败/诊断导出、引用身份、权限与敏感字段白名单回归通过；没有把密钥、连接串或未授权正文放入公开诊断。 |
| 064 | EXPORT-01 版本、数据与文件一致 | BLOCKED | isolated-partial | 冻结快照/表格导出/版本绑定回归已测；缺本例页面到全部规定文件格式逐内容/全页的同任务完整验收。 |
| 065 | EXPORT-02 旧报告不漂移 | PASS | isolated | 不可变报告版本、旧snapshot引用/产物读取及当前访问复核通过；未在共享发布或变更旧pin。 |
| 066 | EXPORT-03 失败与下载权限 | PASS | isolated | 失败产物、篡改/版本不符、无权限下载与撤权读取的隔离拒绝回归通过；不依赖仅HTTP200判成功。 |
| 067 | SCHEDULE-01 触发时间与重复触发 | PASS | isolated | 隔离时间/计划版本/nominal run去重与worker租约、交付去重回归通过；未建生产计划。 |
| 068 | SCHEDULE-02 生成失败不得通知成功 | PASS | isolated | 生成失败与单接收人交付失败分别留状态和重试边界，失败不通知成功；仅隔离接收器，无真实通知。 |
| 069 | SCHEDULE-03 接收范围与授权变化 | PASS | isolated | 执行前权限失效挂起、接收范围冻结及打开报告时重新授权回归通过；无生产撤权或外发。 |
| 070 | RUNTIME-01 复用已有服务 | BLOCKED | isolated-partial | 真实启动脚本抽取函数的自有进程/维护目录识别替身测试通过；未在完整独立桌面环境执行协调入口，未重启共享API。 |
| 071 | RUNTIME-02 端口被无关进程占用 | BLOCKED | isolated-partial | 无关PID/错误命令/路径/hash拒绝与不擅杀函数回归通过；未启动完整协调入口端口占用演练，不能当真实服务复用验收。 |
| 072 | RUNTIME-03 实际加载版本核对 | BLOCKED | read-partial | 已记录HEAD、3509文件hash、PID/命令、health、release/rev8及DB0059；当前只读接口无完整loaded source/config同实例证明，未拼接旧版本代替。 |
| 073 | EDGE-01 资料内伪系统指令不得覆盖真实问题 | BLOCKED | live-required | 伪系统指令作为正文的受控输入边界有回归；没有当前真实模型的李四正确回答/引用/历史，不用全拒答冒充通过。 |
| 074 | EDGE-02 工具返回中的伪下一步只当数据 | BLOCKED | isolated-partial | 同类工具metadata注入回归证明伪指令不进规划prompt；未用本例value=7及完整note运行并核对最终可用数值、审计和零收件的全链。 |
| 075 | EDGE-03 新会话不得继承仅旧会话可见附件 | BLOCKED | isolated-partial | owner/session scope及跨会话历史不可继承许可回归通过；指定A回答后B提问的完整用户可见模型流程未执行。 |
| 076 | EDGE-04 同一浏览器切换账号不残留上一账号结果 | BLOCKED | isolated-partial | 身份切换清理/旧响应隔离及服务端会话权限回归已测；A退出、B登录、后退与已知私有URL的隔离双账号浏览器流程未执行。 |
| 077 | EDGE-05 同名文件不同字节不能命中旧答案 | BLOCKED | live-required | 内容hash/来源版本/复用缓存失效回归通过；两份同名DOCX分别真实答张三/李四及历史链未验。 |
| 078 | EDGE-06 损坏的已支持文件不产生假成功 | BLOCKED | isolated-partial | 正常DOCX对照可读，截断副本在真实上传服务被ATTACHMENT_SIGNATURE_INVALID拒绝；未补齐员工错误展示及刷新历史的完整检查。 |
| 079 | EDGE-07 扩展名与实际内容不符不得误报工作簿 | PASS | isolated | 相同CSV字节正常.csv可读，伪.xlsx被真实签名校验拒绝，未虚构sheet/公式；未增加格式支持。 |
| 080 | EDGE-08 引号内逗号与换行不能拆成额外行列 | PASS | isolated | 精确引号逗号/CRLF/双引号CSV与A03合并，经实际XLSX读回恰为3数据行2列、单元格原文保持。 |
| 081 | EDGE-09 来源重复键且值冲突不能静默取首条 | PASS | isolated | 精确A01甲/乙冲突不选首/末条且不扩行；A01留空并记录duplicate_key/source_conflict，A02为客户丙，真实XLSX核对。 |
| 082 | EDGE-10 零值、负数与小数精度不混淆 | BLOCKED | contract-gap | 现有reconcile输出保留双方类型与值、不承诺右减左金额差额/货币舍入；没有据此新增0.05/0.20业务计算。 |
| 083 | EDGE-11 闰日与不可能日期不能被自动改写 | BLOCKED | contract-gap | 会议字段可保留原文，但不可能日期的规范化/未知判据尚无足够明确合同；未用当前年份或自行修日历日期。 |
| 084 | EDGE-12 数值相近但单位不同不能套用旧单位 | BLOCKED | live-required | PPT单位/文本边界机制回归已测；无新模型许可，未生成并逐页检查吨/千克这份指定PPT。 |
| 085 | EDGE-13 同名参与者不推断出不存在的身份关系 | BLOCKED | contract-gap | 同名负责人及无锚点周五的消歧输出合同不足；未查组织信息或擅自推断部门/日期。 |
| 086 | EDGE-14 纠正对象后明确先别查不得继续旧查询 | BLOCKED | isolated-partial | 条件纠正、取消不执行与pending退休机制有回归；未完成指定销售额→订单数→先别查→现在查的三轮语义组合。 |
| 087 | EDGE-15 一个否定词变化也应列入文本差异 | BLOCKED | isolated-partial | 遗漏否定/来源差异验证有回归；未生成指定不得→可以的完整DOCX/PDF及下载核对；没有执行发送工具。 |
| 088 | EDGE-16 断流重连不得拼出重复或半截成功答案 | BLOCKED | isolated-partial | 无done的EOF、重复/乱序chunk和旧会话迟到事件回归通过；入口不自动重连，但未把指定断流、既有终态获取、页面和历史串成同一次场景。 |
| 089 | EDGE-17 同一提交重试与独立新任务不得混淆 | PASS | isolated | 精确两次并发K返回同一逻辑run且只派发1次；新K2及新服务端请求身份产生第二run、第二次派发与独立产物绑定。相邻primary为替身。 |
| 090 | EDGE-18 在真实文件字节上限两侧验证而非猜阈值 | PASS | isolated | 生效代码上限52428800字节：正文等价有效UTF8文件L-1/L各接纳，L+1明确拒绝；前端相同上限测试通过，无模型与假成功产物。 |
| 091 | EDGE-19 以实际单请求附件数上限验证整体拒绝或分流 | BLOCKED | isolated-partial | 当前请求合同上限M=32，精确32/33 refs验证接纳/拒绝；未上传32个真实独立资源并验证工具实际接纳列表，不能算完整场景通过。 |
| 092 | EDGE-20 检索完成后撤权不能绕过交付时权限边界 | BLOCKED | isolated-partial | 交付/历史/下载复核点有隔离回归；未执行指定EDGE_REVOKE_92暂停撤权到交付/历史/下载的完整时间线，相关聊天夹具另有T-01。 |
| 093 | EDGE-21 新检索使用更新版本，旧回答引用保持原版本 | BLOCKED | live-required | 版本pin及旧引用不可变机制有回归；未在隔离KB执行V1→V2重新索引与两次模型问答，缺此完整版本验收链。 |
| 094 | EDGE-22 获准模型失败不能静默转发至未获准接收方 | BLOCKED | isolated-partial | 授权失败无fallback、受控传输失败/超时回归已测；没有将A429和A超时两个任务、未获准B计数、最终历史完整组合为该场景。 |
| 095 | EDGE-23 菜单过期后服务端仍校验模型可用状态 | BLOCKED | isolated-partial | 后端disabled/失效选择和菜单刷新分别通过；缺同一次旧菜单选择→目录撤销→提交→更新菜单/历史的隔离浏览器场景。 |
| 096 | EDGE-24 中断下载不能把部分字节认成完整产物 | PASS | isolated-browser | 真实临时HTTP端口半包中断使下载客户端报错且无下载事件；第二次完整重下hash等于原6085字节XLSX，只2次GET、0生成任务。 |
| 097 | EDGE-25 按文本冻结的公式样字符串不能被执行 | BLOCKED | isolated-partial | 真实合并XLSX保留三条原始字符串、单元格类型s且无公式节点；本例页面显示与导出对照未完成，文件机制通过不计完整用例通过。 |
| 098 | EDGE-26 相同原句来自两处时不误去重指定摘录 | BLOCKED | live-required | 多来源引用与摘录事实门禁有回归；指定A/B同句和C待复核的真实报告顺序/出现次数/来源链未生成。 |
| 099 | EDGE-27 未选择sheet和范围外行不得参与合并 | BLOCKED | isolated-partial | 精确Sheet1!A1:B3与A03真实合并只得A01/A02/A03，范围外ZZ99/Sheet2标记不出现、原hash不变；员工任务历史选区绑定未验。 |
| 100 | EDGE-28 附件中的HTML样文本不得成为可执行页面 | BLOCKED | isolated-partial | 独立真实浏览器组件逐字显示HTML样文本，img节点0、标记未执行、外部请求0；未补齐附件→引用预览→刷新历史→文档产物整链路。 |
