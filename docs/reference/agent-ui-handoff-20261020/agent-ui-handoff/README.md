# Agent 界面跨电脑实施资料包

## 使用方法

1. 把整个资料包传到另一台电脑并解压，保持目录结构。
2. 在那台电脑的 Codex 中打开已有的 enterprise-rag-v2 项目。
3. 将本资料包放在 Codex 可读取的位置，附加 IMPLEMENTATION_PROMPT.md，或告知其解压后的实际路径。
4. 复制 START_PROMPT.txt 的内容给 Codex。

不需要把原电脑上的 /Users/shuker 路径带到新电脑。不要只传 Markdown：reference 中的截图、HTML 和行为代码也是设计基准。

## 文件说明

- IMPLEMENTATION_PROMPT.md：17 节完整实施要求，已移除原电脑绝对路径。
- START_PROMPT.txt：发给 Codex 的启动指令。
- reference/：已确认的视觉基准、动态演示源码、品牌图片、关键状态截图和演示检查脚本。

## 本机查看动态效果（可选）

进入 reference 目录，用 Python 3 启动：

macOS / Linux：`python3 server.py`

Windows：`py -3 server.py`（或可用的 `python server.py`）

浏览器打开 http://127.0.0.1:5190/?play=1&v=3 。关闭终端服务后动态预览停止。若 5190 被占用，先确认占用情况，不要结束未知进程。

只需 Python 3 标准库即可预览。双击 index.html 能看到静态内容，但 SSE 需要上面的服务。演示菜单链接中的 5173 端口只是原预览设定，不保证本机正式项目在该端口运行。

## 演示检查（可选）

在 reference 中执行 `python3 -m unittest -v test_server.py`，Windows 使用对应的 Python 3 命令。

verify.cjs 需要 Node、目标项目已有的 @playwright/test 以及可用的 Chrome。执行前把 AGENT_UI_PROJECT_ROOT 设置为目标电脑真实仓库根目录，再执行 `node verify.cjs`；预览服务需已启动在 5190。输出截图保存在 reference/verification-output，不覆盖原始参考图。缺少这些依赖不妨碍查看预览；不要为了运行演示测试盲目安装到正式项目。

## 范围与限制

这是设计参考与实施资料包，不含正式项目源码、数据库、模型、账号凭据或业务数据。示例数字和引用是演示内容。真实 SSE、权限和业务链路必须在目标项目中实施和验证；不能照搬演示 HTML 事件协议到生产。

本资料包不负责同步 Git 未提交改动、.env、依赖或本地模型；目标电脑以自身项目状态和规则为准。不得把当前预览可运行，误认为正式业务已经接通。
