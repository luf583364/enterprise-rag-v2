# DSH Office 确定性实测（2026-10-22）

## 结论与边界

Windows x64 上，官方 DSH Office 本地引擎的 DOCX→PDF、XLSX 公式重算、PPTX→PDF，以及三类文件的 PNG 预览均已真实通过。PDF 文字提取、Excel 缓存数值/公式保留、PNG 解码/尺寸/字节数/源文件 SHA256 均有断言验证，并实际查看了中文与数字渲染。

**官方 primary runtime 未就绪。** 两次显式下载分别遇到 TimeoutError 和 ECONNRESET；已停止重试。authoring 使用隔离 `.venv-dsh` 中与官方 runtime 锁定版本相同的库，不能据此声称官方 primary 下载成功。最终脚本故意返回非零并记录 `ok=false`、`deterministic_office_ok=true`、`official_primary_ready=false`。

全程仅合成数据，模型调用次数为 0。没有调用 `DeepSeekHarness.run`、没有读取业务数据、没有使用任何模型密钥。Agent 模型生成和 Linux/Docker 隔离验收由主任务继续负责，本报告不证明这两项已经可用。

## 固定版本与可追溯资源

| 对象 | 实际值 |
| --- | --- |
| Python SDK / runtime distribution | `deepseek-harness-sdk==0.2.1rc2` / `deepseek-harness-runtime-bin==0.2.1rc2` |
| 下载清单版本 / 平台 | `0.2.1-rc.2` / `win-x64` |
| 资源身份 | `8fed311b73c74f66d6df6b47b5e7fc6cb9e9feac68e3b0cd289eb720251659d3` |
| downloads.json SHA256 | `9bceba2e15ec4cb97a4d8fb714123950087b18c3dd73d0e570bbfde5aae2886e` |
| runtime exe SHA256 | `f9ed01f241df37c50c702d81b6c226d576210b8f3947699735ca90285ea13365` |
| Office | `@deepseek-ai/libreoffice-kit==0.1.5`、`@deepseek-ai/libreoffice-kit-win32-x64==0.1.5` |
| Native FFI | `koffi==3.1.1`、`@koromix/koffi-win32-x64==3.1.1` |
| 下载的独立 Node / pnpm | `24.21.0` / `11.28.5` |
| 未下载完成的官方 Python | `3.12.14`，python-build-standalone release `20260901` |
| 合成样例 authoring | `python-docx==1.2.0`、`python-pptx==1.0.2`、`openpyxl==3.1.5` |
| authoring 依赖 | `Pillow==12.3.0`、`lxml==6.1.3`、`XlsxWriter==3.2.9`、`typing_extensions==4.16.0`、`et_xmlfile==2.0.0` |

缓存固定为 `apps/api/.dsh-resources`。显式调用了 `download_primary_runtime()` 与 `download_office()`；Office 下载成功耗时 99.437 秒，完成标记内容与资源身份一致。`downloads.manifest.json` 保留了全部 npm URL、版本、SHA512 integrity；`installation.json` 保存官方 7 个 SKILL.md 的原文 hash，官方技能内容未修改。最终脚本另存 `resource-state.json`，记录 Office Node 和 CLI 的实际 SHA256。

替代 authoring 的 pip 操作实际使用机器已有的清华 PyPI 镜像设置，版本与已安装 runtime 内嵌锁定表相同；并非官方 primary bundle。安装不触碰项目 `.venv`，也未修改应用依赖清单。

上游元数据存在一项差异：wheel 内 `deepseek-harness-runtime.json` 声明 `version=0.0.0-dev`，而 distribution/download manifest 声明上述 rc2 版本。本次记录差异，没有修改上游文件，也没有据此推断 Office 失败。

## 实测结果与产物

最终运行目录：`apps/api/.dsh-validation/office-probe-20261022-201723-78693ca8/`。前一次成功并完成目视检查的目录为 `office-probe-20261022-201443-c068c4c7/`。以下全为真实调用结果，没有 Mock。

| 实测 | 断言 / 结果 |
| --- | --- |
| 合成 DOCX | python-docx 重新打开，正文包含 `Total: 200` 和 `待确认` |
| DOCX→PDF | `backend=native`；1 页；提取到中文、SYNTHETIC、120、80、200、待确认 |
| 合成 XLSX | 重算前 B4 为 `=SUM(B2:B3)`，data-only 缓存为空 |
| XLSX 重算 | B4 缓存值 200，B6 缓存值 26；`=SUM(B2:B3)` 与 `=B4*B5` 均保留 |
| 合成 PPTX | python-pptx 创建并重开 2 页可编辑幻灯片，文本含 Total: 200 |
| PPTX→PDF | `backend=native`；2 页；中文、数字、待确认均可提取 |
| DOCX 预览 | 1 张 PNG，816×1056，文字可读 |
| XLSX 预览 | 1 张 PNG，295×120，范围 A1:B6，200/0.13/26 可见 |
| PPTX 预览 | 2 张 PNG，各 1280×721，中文与数字清晰，无裁切 |

预览均为 `raster_engine=libreoffice`。每张图通过 Pillow 实际解码，尺寸、字节数与 SDK manifest 一致，manifest 的源文件 hash 与输入文件重新计算值一致。DOCX 报告缺失字体 `Courier`；当前合成样例使用的中文和数字均正常显示。PPTX/XLSX 未报告缺失字体。该检查不代表所有客户字体与复杂版式都已经验收。

关键文件：`summary.json`、`verification.json`、`fixtures.json`、`*.result.json`、`*.process.json`、合成 DOCX/XLSX/PPTX、生成 PDF、`docx.extracted.txt`、`pptx.extracted.txt` 和 4 张 PNG。小型成功产物另存于 `docs/reports/skills-v1-synthetic/office-native-success/` 供审阅。

## 可复用检查命令

在仓库根目录执行；每次自动创建唯一产物目录，SDK 输出路径不会复用：

```powershell
# 显式下载资源；下载失败也保留每阶段原因，不会假装就绪。
apps/api/.venv-dsh/Scripts/python.exe scripts/skills_v1_dsh_probe.py --prepare

# primary 未就绪时，显式选择已准备的替代 authoring 解释器。
# 确定性 Office PASS 仍不会使部署总状态变绿。
apps/api/.venv-dsh/Scripts/python.exe scripts/skills_v1_dsh_probe.py --authoring-python apps/api/.venv-dsh/Scripts/python.exe

# primary 完整后，无网络验证默认使用官方 authoring Python。
apps/api/.venv-dsh/Scripts/python.exe scripts/skills_v1_dsh_probe.py
```

内部 OfficeOptions 设置 60 秒、输入 10 MB、输出 30 MB；外部阶段进程最多 90 秒；每种资源准备最多 600 秒、单归档请求 120 秒；超时尝试结束该阶段进程树。没有执行人为超时/强杀演练，不将其声明为已验收。禁止 `python -O`，防止断言被禁用。

本机 Codex 受限进程环境首次返回 `OfficeError: CreatePipe failed: 5`。相同样例经批准允许本地引擎启动后全部成功，确认此失败与宿主进程权限有关。不是通过移除应用权限、换模型或伪造文件规避验证。

## 安装版本的 profile / provider 证据

`docs/reports/skills-v1-synthetic/installed-sdk/sdk-default-profile.yaml` 是已安装 exe 实际 `--profile sdk --dump-default-config` 的完整输出。确认存在 `llm-pi-ai`、`skill-filesystem`、`skill-office` 等真实条目。

同目录 `disable-default-skill-roots.patch.yaml` 通过 `--patch ... --dump-config` 真实组合，exit code 0，结果保存在 `sdk-patched-profile.yaml`：

```yaml
- id: skill-filesystem
  config:
    includeDefaultRoots: false
    customSkillDirs: []
    watch: false
```

`dsh-skill-filesystem.installed.js.txt` 与 `dsh-llm-pi-ai.installed.js.txt` 从本次安装 exe 的嵌入文件表按原始字节提取，未修改，供版本准确的源码核对。filesystem 源码第 31–43、149–178 行证明 `includeDefaultRoots:false` 同时关闭项目与用户默认技能根；显式 `bundledSkillDir` 仍另有独立分支，应避免配置未授权目录。pi-ai 的 profile 字段支持 `apiKeyEnv`、`api`、`baseURL`、`models`，外层为 `providers` 字典。只验证配置读取/组合，没有以这些证据声称模型请求成功。

实际 `--dump-config-schema` 失败，错误为 `No usable native binding found for node-addon-require-builtin-win32-x64-msvc (auto)`，列出 `node-v137` / `napi-v9` 本地 binding 均不可用。仅该命令确认失败；未将其泛化成所有 SDK run 不可用。

## 收尾与剩余判断

本次解决的是“确定官方 Office 引擎是否能真实产出可读且数值正确的文件”，并提供可重跑的检查脚本。没有修改应用主链、共享合同、运行配置或官方技能。

负责人能否独立判断 authoring、确定性转换和 Agent 执行的边界，尚未通过本次交流确认。仍依赖 AI 的一点是 primary 下载与原生 binding 的部署诊断；下一步由主任务在目标 Linux 沙箱验证官方 primary 和真实 SDK Agent，再决定完整能力是否达到上线门禁。本报告不触发阶段推进或发布。
