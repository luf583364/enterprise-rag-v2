# 原系统只读演示

公开演示使用 `apps/web/index.html`、`src/main.ts`、同一套路由、权限判断、Vue 页面和主题。演示构建从 `showcase/main.js` 安装本地接口，再启动正式前端。常规 Vite 构建仍直接启动正式入口。

登录页已填入公开访客身份。点击「进入工作台」，可在原侧栏进入各模块。知识空间中选择「贸易运营知识库（合成）」并点击「试检索」，例如输入「运输延误怎么处理？」。在销售和物流页点击「查询数据」，或切换「原月报」查看全年。外贸页可筛选候选名单并展开原始记录。

`trade-sample.json` 含 2025 年 336 笔订单、420 票发运、168 条贸易记录，以及两座知识库中的 6 篇文档和 18 段正文。销售、物流和外贸记录由同一组模拟订单派生。

新对话下方可选跨库问答、多 Agent 经营报告、季度销售对比及补充期间四个场景。发送后，展开回答上方的「已完成」记录，再打开单步详情，可看选库依据、任务依赖、主 Agent 委派和引用。报告样本里的数字由随站发布的订单和运单计算。普通问题也可以在浏览器内检索词项，未命中时会提示补充范围。

输入框可以切换示例 Flash 和示例 Planner 及其推理等级。模型配置页可查看发布版本、用途绑定和调用预算，也可在当前标签页保存临时草稿。执行记录回放任务操作和依据。业务写入、上传、权限变更、模型探测、模型发布及外部连接均停用。

从仓库根目录重新生成样本、构建和核验：

```sh
python -B scripts/showcase/generate_trade_demo.py
cd apps/web
node node_modules/vite/bin/vite.js build --config showcase/vite.config.mjs
cd ../..
node scripts/showcase/verify-trade-demo.mjs
```

构建目录为 `apps/web/showcase/dist`。静态服务器应将 SPA 路径返回到入口页面。浏览器验收可通过 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定本机 Chromium，可通过 `SHOWCASE_URL` 改为验证已发布的网站。
