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
 * 两种部署形态：
 *
 * 1. 同源部署（页面由插件自己发，地址形如 https://bot.example.com/bcards/）
 *      → 留空字符串即可，接口按相对路径 /api/ext/bcards100/** 访问。
 *
 * 2. 跨域部署（页面托管在 GitHub Pages 等其它源，地址形如
 *    https://<用户名>.github.io/<仓库>/）
 *      → 填插件的 **https** 域名（只填协议 + 域名 + 端口，不带路径、结尾不要加 /）：
 *
 *          window.BCARDS_API_BASE = 'https://bot.example.com';
 *
 *    改这一行的同时，插件侧必须做两件事（详见 docs/DEPLOY.md 的
 *    「把网页部署到 GitHub Pages」一节）：
 *      a. 接口必须上 HTTPS —— https 页面请求 http 接口会被浏览器按混合内容直接拦掉；
 *      b. 在插件配置里把页面所在的源加进白名单，否则浏览器会因为缺
 *         Access-Control-Allow-Origin 而丢掉响应（带 cookie 的跨域请求还必须
 *         精确匹配 origin + Allow-Credentials: true）：
 *
 *          web:
 *            allowed_origins:
 *              - https://<用户名>.github.io
 */
window.BCARDS_API_BASE = '';
