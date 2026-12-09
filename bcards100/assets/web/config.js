/*!
 * 1000亿分之一 · 网页端接口地址（部署配置）
 *
 * 这个文件**故意不内联**到 index.html 里：它是唯一需要按部署环境改的东西，
 * 单独放一个小文件，你改它不用重新合成 7MB 的页面。
 *
 * 页面加载顺序（由 tools/build_site.py 保证）：
 *   <script src="config.js"></script>  ← 先跑，只干"声明接口地址"这一件事
 *   <script> …内联的 bridge.js… </script>  ← 再跑，读 window.BCARDS_API_BASE
 *
 * 登录方式：**在 QQ 私聊里给机器人发 /登录**，点它回复的那条链接进来，链接形如
 *
 *     https://<网页地址>/#token=<令牌>
 *
 * bridge.js 读到 #token= 就存进 localStorage，并立刻把 hash 从地址栏抹掉
 * （hash 不发 Referer、不进服务端访问日志）。之后读存档用 ?token=，写存档用
 * Authorization: Bearer —— **不依赖第三方 cookie**，iOS Safari 也能用。
 *
 * 两种部署形态：
 *
 * 1. 同源部署（页面由插件自己发，地址形如 https://bot.example.com/bcards/）
 *      → BCARDS_API_BASE 留空字符串即可，接口按相对路径访问；
 *        BCARDS_SITE_URL 也留空（提示文字里就不展示"去哪拿链接"）。
 *
 * 2. 跨域部署（页面托管在 GitHub Pages 等其它源，地址形如
 *    https://<用户名>.github.io/<仓库>/）
 *      → BCARDS_API_BASE 填插件的 **https** 域名（只填协议 + 域名 + 端口，
 *        不带路径、结尾不要加 /）：
 *
 *          window.BCARDS_API_BASE = 'https://bot.example.com';
 *
 *    改这一行的同时，插件侧必须做两件事（详见 docs/DEPLOY.md 的
 *    「把网页部署到 GitHub Pages」一节）：
 *      a. 接口必须上 HTTPS —— https 页面请求 http 接口会被浏览器按混合内容直接拦掉；
 *      b. 在插件配置里把页面所在的源加进白名单，否则浏览器会因为缺
 *         Access-Control-Allow-Origin 而丢掉响应（跨域请求还必须精确匹配 origin）：
 *
 *          web:
 *            allowed_origins:
 *              - https://<用户名>.github.io
 *
 * BCARDS_SITE_URL（可选）：网页自己的地址（= 插件配置 web.site_url）。
 * 只在"没登录/链接失效"的静态提示里用来提示"去哪里拿链接"，留空也能正常玩。
 *
 * BCARDS_QLOGO_APPID（可选）：网页左上角头像用的 QQ 官号 AppID。头像地址规则是
 *
 *     https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒时间戳>
 *
 * 留空就用 bridge.js 内置的默认值 102000590（= 本机器人）。同源部署时**不用手改这里**：
 * 服务端读配置 web.qlogo_appid，并在返回本文件时追加一行覆盖它。
 */
window.BCARDS_API_BASE = '';
window.BCARDS_SITE_URL = '';
window.BCARDS_QLOGO_APPID = '';
