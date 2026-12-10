# 原系统只读演示

公开演示使用 `apps/web/index.html`、`src/main.ts`、同一套路由、权限判断、Vue 页面和主题。演示构建从 `showcase/main.js` 安装本地接口，再启动正式前端。常规 Vite 构建仍直接启动正式入口。

登录页已填入公开访客身份。点击「进入工作台」，可在原侧栏进入各模块。知识空间中选择「贸易运营知识库（合成）」并点击「试检索」，例如输入「运输延误怎么处理？」。在销售和物流页点击「查询数据」，或切换「原月报」查看全年。外贸页可筛选候选名单并展开原始记录。

`trade-sample.json` 含 2025 年 120 笔订单、150 票发运、60 条贸易记录、4 篇知识文档和 12 段正文。报表中心及治理页面使用单独的合成界面样本。演示对话用浏览器内词项匹配返回原文和引用，浏览器标签页保留会话。写入业务数据、上传、权限变更、模型探测及外部连接均停用。

从仓库根目录重新生成样本、构建和核验：

```sh
python -B scripts/showcase/generate_trade_demo.py
cd apps/web
node node_modules/vite/bin/vite.js build --config showcase/vite.config.mjs
cd ../..
node scripts/showcase/verify-trade-demo.mjs
```

构建目录为 `apps/web/showcase/dist`。静态服务器应将 SPA 路径返回到入口页面。浏览器验收可通过 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定本机 Chromium，可通过 `SHOWCASE_URL` 改为验证已发布的网站。
