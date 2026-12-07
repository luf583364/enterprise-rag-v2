# OCR 上传与字段保留交接

更新：2026-10-27。范围：B09 / OCR-01-V2、OCR-02、OCR-03；不改中央路由或运行配置，不重启共享服务。

## 已核对证据及边界

- `docs/reports/agent-full-acceptance-20261026-run02/evidence/OCR-02.json`、`OCR-03.json` 和 `diagnostic-state-readonly.json`：原件上传成功，解析 job 失败，问题尚未发送。OCR-02 约 61 秒，OCR-03 约 2 秒；均仅存 `ATTACHMENT_PARSE_FAILED`。不能据此断言是同一超时或 Windows 问题。
- 修改前 `chat_attachment_service.py`、`ocr/model_access_engine.py`、`ocr/glm_ocr_engine.py`、`parsers/advanced.py` 与该轮冻结 manifest 一致。
- 当前源码链：异步 job → 原件处理 → AdvancedPdfParser → ScopedOcrEngine → PublishedGlmOcrEngine → send_glm_ocr_image → GovernedHttpClient。OCR 使用独立发布用途，不等同聊天界面所选模型。
- 上传服务把普通解析异常统一转为 `ATTACHMENT_PARSE_FAILED`，job 保存该码。旧运行目录和完整服务日志已按前次清理授权删除，保留 evidence 不含 OCR 原始响应，尚不能恢复失败根因。
- run01 的 `ocr-cause-allowed.txt` 属于替身注入未接管传输、被测试隔离拦截的诊断（同轮 bug-list T-04 有解释），**不能当作 run02 真实 OCR 的原因**。
- OCR-01 原问句泄漏答案，V2 复用旧会话；真实验收需主执行者用干净素材、新会话和无答案提示问句复测。

## 已修复的可证实适配缺口

`glm_ocr_engine._normalize_response` 只接收少数文本标签。混合版面只要已有普通 `text`，就不再回退 `md_results`；官方的 `doc_title`、`paragraph_title`、`seal`、`vertical_text`、文本摘要、公式等识别内容被静默丢弃。这是可独立重现的字段遗漏机制，**尚未证明它就是旧 OCR-01 的首次偏离**。

按 [GLM-OCR 官方配置](https://raw.githubusercontent.com/zai-org/GLM-OCR/main/glmocr/config.yaml) 的 text/formula 标签扩充现有单一 `_TEXT_LABELS` 常量。保留现有表格结构、页码、来源、图片/图表非文本处理；不调用第二个模型、不增加重试、不延长预算、不扩大外发。官方 API 输入边界另核对 [智谱 GLM-OCR 文档](https://docs.bigmodel.cn/cn/guide/models/vlm/glm-ocr)。

修改文件：

- `apps/api/app/infrastructure/ocr/glm_ocr_engine.py`
- `apps/api/app/tests/test_glm_ocr_engine.py`

## 本地验证

14 个新增混合版面回归修改前全部失败；修改后连同已发布 OCR、用途隔离、实际本地 HTTP 传输、授权撤销、源文件版本、总预算与任务截止时间检查共 **80 项通过**。这属于本地替身/本地传输验证，不计真实云端验收通过。

命令（cwd `apps/api`）：

```powershell
../../.venv/Scripts/python.exe -m pytest app/tests/test_glm_ocr_engine.py app/tests/test_model_access_ocr.py app/tests/test_model_ocr_runtime.py app/tests/test_network_policy_ocr_media.py -q --basetemp E:/TraeWorkStation/enterprise-rag-v2/tests/ca27/ocr-unit-temp-01 --tb=short
```

初次受限运行的 conftest 临时目录写入被 Windows ACL 阻止，随后普通默认 pytest 临时目录也遇到旧目录访问限制；经自动审批允许的相同本地测试使用独立 basetemp 后全部通过。未修改服务超时或权限。

## 待主执行者整合的真实复测

- [ ] 独立实例加载本次源码；清晰图、表格图、模糊图逐个新会话上传，记录 job/request_id、运行发布 OCR 用途、耗时与安全的 governed_http failure stage/code/status。
- [ ] 上传成功后核对提取文本和表格，再问不含答案的字段提取/求和问题，定位 provider → normalized OCR → manifest → 最终答案首次字段丢失的位置。
- [ ] 若旧解析失败再次出现，依据新的失败阶段修具体原因；尚无依据扩大超时、重试次数或猜测网络根因。
- [ ] 当前未把 B09/OCR-02/OCR-03 标记为真实修复验收通过。

回退：撤销上述 `_TEXT_LABELS` 补充和新增回归即可恢复旧适配；无新配置、依赖、迁移或数据库写入。
