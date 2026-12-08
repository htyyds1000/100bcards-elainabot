/*!
 * 1000亿分之一 · 网页桥接脚本（bridge.js v2：链接带 token，无登录浮层，目标 iOS Safari 14+）
 *
 * 服务端把它注入到原版 index.html 的 </head> 之前——原版脚本在 body 里、解析即启动，所以
 * 只能在这里**同步**把存档读回来：① 读 hash 里的 `#token=` → 存 localStorage → replaceState
 * 抹掉 hash（不发 Referer、不进历史）；② **先**画纯静态提示（无按钮无轮询）再同步
 * GET `/state?token=…`（简单请求、无预检，跨域也能同步预取）；③ 成功 → 写镜像 → 撤提示 →
 * 原版继续，失败 → 提示层说清原因（没 token / 链接失效 / 连不上 / 需要 HTTPS），不黑屏；
 * ④ 拦截原版 storeSave 的 localStorage 写入，防抖 500ms 用 `POST /state` +
 * `Authorization: Bearer <token>` 回写。**不用 cookie 做跨域会话**（iOS Safari 默认阻止
 * 第三方 cookie）。纯原生 JS 无依赖。
 *
 * v3 追加两件事：
 *   * **插件关闭**（服务端所有接口回 503 + `reason:"disabled"`）→ 一页静态「插件已关闭」，
 *     不再显示"连不上服务器"这种含糊文案，也绝不写 localStorage（存档镜像留给重新开启后玩）；
 *   * **左上角头像**：`/login/whoami` 拿到 `user_id`（openid）后插一个 32×32 圆形头像，
 *     地址是 QQ 官方头像服务 `https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒>`，
 *     appid 来自配置 `web.qlogo_appid`（默认 102000590）。
 */
(function () {
  'use strict';

  var STORE_KEY = 'human-archive-pixel-2', TOKEN_KEY = 'bcards_token';   // 存档键 / 登录 token 键
  var API_BASE = String(window.BCARDS_API_BASE || '').replace(/\/+$/, '');
  var API = API_BASE + '/api/ext/bcards100', STATE_URL = API + '/state';
  var WHOAMI_URL = API + '/login/whoami';
  var SITE_URL = String(window.BCARDS_SITE_URL || '').replace(/\/+$/, '');
  // QQ 官号 AppID：`web.qlogo_appid` 通过 config.js 下发；拿不到就用内置默认值
  // （GitHub Pages 上那份 config.js 由 publish_pages.sh 生成，可能没有这一行）
  var QLOGO_APPID = String(window.BCARDS_QLOGO_APPID || '').replace(/[^0-9]/g, '') || '102000590';
  var QLOGO_BASE = 'https://q.qlogo.cn/qqapp/' + QLOGO_APPID + '/';
  var FLUSH_DELAY = 500;   // 回写防抖
  var FONT = '-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif';
  var HINT_ID = '__bcards_hint', HIDE_ID = '__bcards_hide_entries', PARK_ID = '__bcards_parked_entries';
  var AVATAR_ID = '__bcards_avatar';
  var HIDE_IDS = ['aboutButton', 'dataButton'];
  var HIDE_CSS = '#aboutButton, #dataButton, #sharedDock .entry[data-entry="data"] { display: none !important; }';
  var DOT_COLORS = { ok: '#39d98a', busy: '#f5c542', fail: '#ef5350' };
  var BAR_CSS = 'position:fixed;left:0;right:0;top:0;z-index:2147483647;background:#c62828;color:#fff;font:13px/1.5 -apple-system,system-ui,sans-serif;padding:10px 12px;white-space:pre-wrap;word-break:break-all';
  var DOT_CSS = 'position:fixed;right:12px;bottom:12px;width:10px;height:10px;border-radius:50%;z-index:2147483100;pointer-events:none;visibility:visible;box-shadow:0 0 0 2px rgba(0,0,0,.45)';
  var TOAST_CSS = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483200;max-width:78%;padding:10px 16px;border-radius:10px;background:#1d1d2b;color:#f0eef7;border:1px solid #33334d;visibility:visible;font:14px/1.5 ' + FONT + ';';
  var HINT_CSS = 'position:fixed;left:0;top:0;right:0;bottom:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:22px;box-sizing:border-box;background:#0b0b13;visibility:visible;-webkit-text-size-adjust:100%;font:15px/1.7 ' + FONT + ';color:#e8e6f0;';
  var CARD_CSS = 'width:100%;max-width:380px;background:#12121c;border:1px solid #2b2b40;border-radius:16px;padding:22px 20px;box-sizing:border-box;text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.55);';
  var TITLE_CSS = 'font:700 19px/1.45 ' + FONT + ';';
  var DETAIL_CSS = 'margin-top:10px;color:#a9a7bd;font-size:14px;word-break:break-word;', FOOT_CSS = 'margin-top:14px;color:#6f6d85;font-size:12px;word-break:break-all;';
  // 左上角头像（32×32 圆形 + 一行 11px「已登录」）：fixed + pointer-events:none，
  // 绝不挡原版按钮；z-index 卡在静态提示层（2147483000）之下，提示层一出就被它盖住。
  var AVATAR_WRAP_CSS = 'position:fixed;left:10px;top:10px;z-index:2147482400;display:flex;align-items:center;gap:6px;pointer-events:none;visibility:visible;';
  var AVATAR_IMG_CSS = 'width:32px;height:32px;border-radius:50%;display:block;background:#12121c;border:1px solid #2b2b40;visibility:visible;';
  var AVATAR_TEXT_CSS = 'font:11px/1.2 ' + FONT + ';color:#a9a7bd;white-space:nowrap;visibility:visible;';
  // 提示层必须"强制可见"：原版启动期会给祖先加 opacity:0 / filter / transform，子元素救不回来
  var HINT_FORCED = HINT_CSS + 'visibility:visible !important;opacity:1 !important;filter:none !important;display:flex !important;';
  var token = '', revision = 0;         // token；revision = 服务端存档版本（乐观锁）
  var authorized = false, suppress = false, pending = null;   // 已登录 / 自己在写镜像 / 待回写文本
  var flushTimer = null, inFlight = false, hookInstalled = false, booted = false, rawSetItem = null;
  var dot = null, dotState = '';
  try { rawSetItem = window.Storage && window.Storage.prototype && window.Storage.prototype.setItem; } catch (e) { rawSetItem = null; }
  function el(tag, css, text) { var n = document.createElement(tag); if (css) n.style.cssText = css; if (text != null) n.textContent = text; return n; }
  function parse(text) { try { return JSON.parse(text || 'null'); } catch (e) { return null; } }
  function mount(n) { try { (document.body || document.documentElement).appendChild(n); } catch (e) { try { document.documentElement.appendChild(n); } catch (e2) { /* 放弃 */ } } }
  function storeGet(key) { try { return window.localStorage.getItem(key) || ''; } catch (e) { return ''; } }
  function storeSet(key, value) { try { if (rawSetItem) rawSetItem.call(window.localStorage, key, value); else window.localStorage.setItem(key, value); } catch (e) { /* 隐私模式：只能玩到关页面 */ } }
  function writeLocalSave(save) { suppress = true; storeSet(STORE_KEY, typeof save === 'string' ? save : JSON.stringify(save)); suppress = false; }

  /** 顶部红色横幅：手机上没有控制台，脚本出错要让用户能截图定位。 */
  function showErrorBar(text) {
    try {
      var bar = document.getElementById('bcards-error-bar');
      if (!bar) { bar = el('div', BAR_CSS); bar.id = 'bcards-error-bar'; mount(bar); }
      bar.textContent = '脚本出错：' + text;
    } catch (e) { /* 忽略 */ }
  }
  window.addEventListener('error', function (event) { showErrorBar((event && (event.message || event.error)) || '未知错误'); });
  window.__bcardsShowError = showErrorBar;
  // ---- token：链接 hash → localStorage → 立刻抹掉 hash ----
  function readHashToken() {
    var raw = '';
    try { raw = String(window.location.hash || ''); } catch (e) { return ''; }
    if (raw.indexOf('#token=') !== 0) return '';
    try { return String(decodeURIComponent(raw.slice(7).split('&')[0]) || '').trim(); } catch (e) { return String(raw.slice(7).split('&')[0]).trim(); }
  }
  function clearHash() {   // hash 不留在地址栏：不发 Referer、不进历史、截图不带凭证
    try {
      var href = String(window.location.href || ''), cut = href.indexOf('#');
      if (cut < 0) return;
      if (window.history && window.history.replaceState) window.history.replaceState(null, document.title, href.slice(0, cut)); else window.location.replace(href.slice(0, cut));
    } catch (e) { /* 忽略 */ }
  }
  function loadToken() {
    var incoming = readHashToken();
    if (incoming) { storeSet(TOKEN_KEY, incoming); clearHash(); return incoming; }   // 新链接覆盖旧 token
    return String(storeGet(TOKEN_KEY)).trim();
  }
  function forgetToken() { token = ''; try { window.localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 忽略 */ } }
  function setDot(state) {
    if (state === dotState && dot) return;
    if (!dot) { dot = el('div', DOT_CSS); dot.title = '存档同步状态：绿=已同步 / 黄=同步中 / 红=未登录或离线'; mount(dot); }
    dotState = state; dot.style.background = DOT_COLORS[state] || DOT_COLORS.fail;
  }
  function toast(text) { var n = el('div', TOAST_CSS, text); mount(n); setTimeout(function () { if (n.parentNode) n.parentNode.removeChild(n); }, 2000); }
  // ---- 藏掉原版「说明」(ⓘ #aboutButton) 与「存档数据」(📄 #dataButton) ----
  // 只用 CSS + 把节点挪进隐藏容器（等价 remove()，但节点还留在文档里，原版启动时
  // paintAboutButton()/paintDataButton() 仍 getElementById 得到它，不会抛错带崩整页）。
  function dropBootHint() { var n = document.getElementById('bcards-boot-hint'); if (n && n.parentNode) n.parentNode.removeChild(n); }   // 合成页面的纯 HTML 提示条


  // ---- 左上角头像：QQ 官方头像服务 ---------------------------------------
  // 地址规则：https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒时间戳>
  //   * appid 默认 102000590，可用配置 web.qlogo_appid 改（config.js 下发 BCARDS_QLOGO_APPID）；
  //   * 用户 id 用 **openid**（= 存档 user key，由 /login/whoami 的 user_id 给出）；
  //   * time 用 Date.now() 做缓存击穿：玩家换了 QQ 头像后不会一直显示 CDN 里的旧图。
  function qlogoUrl(userId) {
    return QLOGO_BASE + encodeURIComponent(String(userId || '')) + '/100?time=' + Date.now();
  }
  var avatarBox = null, avatarImg = null;
  // 头像的 top 值：顶部提示条 #bcards-boot-hint 在 top:8px 通栏（深色底，z-index 2147482000），
  // 头像直接放 top:10px 会被它糊住。两种避让里选"提示条在时下移到 46px、摘掉后回 10px"：
  //   * "等提示条移除后再显示头像"更干净，但提示条是 build_site.py 预置的死 HTML，
  //     万一 bridge 没跑起来就永远没人摘它 —— 头像会一直不出现，排查时更费劲；
  //   * 46px 方案任何时刻都看得见头像，代价只是头 1~3 秒低一点
  //     （hideNativeEntries 在 0/300/1000/2500ms 四拍里调 dropBootHint 摘掉提示条）。
  function avatarTop() { return document.getElementById('bcards-boot-hint') ? '46px' : '10px'; }
  function syncAvatarTop() { if (avatarBox) avatarBox.style.top = avatarTop(); }
  function dropAvatar() {   // 头像服务挂了 / 没身份：整块收掉，绝不影响页面
    try { if (avatarBox && avatarBox.parentNode) avatarBox.parentNode.removeChild(avatarBox); } catch (e) { /* 忽略 */ }
    avatarBox = null; avatarImg = null;
  }
  function showAvatar(userId, label) {
    if (!userId) return;
    try {
      if (!avatarBox) {
        avatarBox = el('div', AVATAR_WRAP_CSS);
        avatarBox.id = AVATAR_ID;
        avatarBox.setAttribute('aria-hidden', 'true');   // 纯装饰，读屏不必念
        avatarImg = document.createElement('img');
        avatarImg.alt = ''; avatarImg.width = 32; avatarImg.height = 32;
        // 头像请求别把网页地址（可能带仓库名）当 Referer 送出去
        avatarImg.setAttribute('referrerpolicy', 'no-referrer');
        avatarImg.setAttribute('loading', 'lazy');
        avatarImg.style.cssText = AVATAR_IMG_CSS;
        avatarImg.onerror = dropAvatar;   // 头像服务 404 / 超时：整块藏掉
        avatarBox.appendChild(avatarImg);
        if (label) avatarBox.appendChild(el('span', AVATAR_TEXT_CSS, label));
        mount(avatarBox);
      }
      avatarImg.src = qlogoUrl(userId);
      syncAvatarTop();
      // 跟着 hideNativeEntries 的 4 拍复核 top：提示条一摘掉，头像就回到 10px
      [0, 400, 1200, 2600].forEach(function (ms) { setTimeout(syncAvatarTop, ms); });
    } catch (e) { /* 头像只是锦上添花，失败就什么都没有 */ }
  }


  // ---- 手机适配：底部 4 个入口（主页/图鉴/奖杯/市场）在窄屏上被挤掉 ----
  // 原版 .shared-dock > .home-entries 是等宽 flex；窄屏 + 我们的隐藏规则叠加后
  // 会溢出被裁掉。这里强制：不换行 + 允许横向滚动 + 收紧间距，保证 4 个入口都点得到。
  var FIT_CSS =
    '@media (max-width: 560px) {' +
    '  #sharedDock .home-entries{display:flex!important;flex-wrap:nowrap!important;' +
    '    gap:0!important;overflow-x:auto!important;overflow-y:hidden!important;' +
    '    -webkit-overflow-scrolling:touch;scrollbar-width:none}' +
    '  #sharedDock .home-entries::-webkit-scrollbar{display:none}' +
    '  #sharedDock .entry{flex:1 1 0!important;min-width:0!important;padding:6px 2px!important}' +
    '  #sharedDock .entry span:not(.entry-icon){font-size:11px!important;line-height:1.2!important}' +
    '  #sharedDock .entry-icon{width:20px!important;height:20px!important}' +
    '  #sharedDock{padding-left:4px!important;padding-right:4px!important}' +
    '}';
  function injectFitStyle() {
    if (document.getElementById('bcards-fit-style')) return;
    try {
      var n = document.createElement('style');
      n.id = 'bcards-fit-style';
      n.appendChild(document.createTextNode(FIT_CSS));
      (document.head || document.documentElement).appendChild(n);
    } catch (e) { /* 忽略 */ }
  }



  // ---- 手机端自绘底部导航（不再和原版布局较劲）-----------------------
  // 原版 .home-entries 在窄屏会被裁掉第 4 个（市场）。这里在 <=560px 时
  // 隐藏原版导航条，用我们自己的 4 个小按钮代替，点击时转发 .click() 给原版按钮，
  // 行为完全一致（切页面、播放动画都由原版处理）。
  var DOCK_ITEMS = [
    ['homeButton', '主页', '🏠'],
    ['binderButton', '图鉴', '📖'],
    ['trophyButton', '奖杯', '🏆'],
    ['marketButton', '市场', '🏪']
  ];
  function injectMobileDock() {
    if (document.getElementById('bcards-dock-style')) return;
    try {
      var css = document.createElement('style');
      css.id = 'bcards-dock-style';
      css.appendChild(document.createTextNode(
        '@media (max-width:560px){' +
        '  #sharedDock .home-entries{visibility:hidden!important;height:0!important;overflow:hidden!important}' +
        '  #bcards-dock{display:flex!important}' +
        '}' +
        '#bcards-dock{display:none;position:fixed;left:0;right:0;bottom:0;z-index:2147482000;' +
        '  background:#15121f;border-top:1px solid #2b2740;' +
        '  padding:4px 2px calc(4px + env(safe-area-inset-bottom));' +
        '  justify-content:space-around;align-items:center}' +
        '#bcards-dock button{flex:1 1 0;min-width:0;display:flex;flex-direction:column;' +
        '  align-items:center;gap:1px;background:none;border:0;color:#a9a3c2;' +
        '  font:10px/1.1 -apple-system,system-ui,sans-serif;padding:2px}' +
        '#bcards-dock button.on{color:#fff}' +
        '#bcards-dock i{font-style:normal;font-size:15px;line-height:1}'));
      (document.head || document.documentElement).appendChild(css);

      if (document.getElementById('bcards-dock')) return;
      var bar = document.createElement('div');
      bar.id = 'bcards-dock';
      DOCK_ITEMS.forEach(function (item, index) {
        var b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('data-target', item[0]);
        b.innerHTML = '<i>' + item[2] + '</i><span>' + item[1] + '</span>';
        if (index === 0) b.className = 'on';
        b.addEventListener('click', function () {
          var target = document.getElementById(item[0]);
          if (target && typeof target.click === 'function') target.click();
          Array.prototype.forEach.call(bar.children, function (c) { c.className = ''; });
          b.className = 'on';
        });
        bar.appendChild(b);
      });
      (document.body || document.documentElement).appendChild(bar);
    } catch (e) { /* 忽略 */ }
  }

  function injectHideStyle() {   // 首帧就用 CSS 把入口藏掉，别让它闪一下
    if (document.getElementById(HIDE_ID)) return;
    try { var n = document.createElement('style'); n.id = HIDE_ID; n.appendChild(document.createTextNode(HIDE_CSS)); (document.head || document.documentElement).appendChild(n); } catch (e) { /* 忽略 */ }
  }
  function parkEntries() {
    var park = document.getElementById(PARK_ID) || null;
    HIDE_IDS.forEach(function (id) {
      var node = document.getElementById(id);
      if (!node) return;
      try { node.style.setProperty('display', 'none', 'important'); node.setAttribute('aria-hidden', 'true'); } catch (e) { /* 忽略 */ }
      if (!park) { park = el('div', 'display:none !important;'); park.id = PARK_ID; park.setAttribute('aria-hidden', 'true'); mount(park); if (!park.parentNode) park = null; }
      if (park && node.parentNode !== park) { try { park.appendChild(node); } catch (e2) { /* 忽略 */ } } });
  }
  function hideNativeEntries() {
    injectFitStyle(); injectHideStyle(); injectMobileDock(); parkEntries();   // 原版启动期会重绘 dock：隔几拍再兜几次
    [0, 300, 1000, 2500].forEach(function (ms) { setTimeout(function () { injectFitStyle(); injectHideStyle(); injectMobileDock(); parkEntries(); dropBootHint(); }, ms); });
  }
  // ---- 纯静态提示层（无按钮无轮询）：整页 visibility:hidden 挡住原版交互，
  // 提示层自己 visibility:visible !important；opacity 会沿祖先链相乘，所以祖先一律复位成 1。----
  function freezeNode(node) {
    var style = node && node.style;
    if (!style) return;
    [['visibility', 'hidden'], ['opacity', '1'], ['filter', 'none'], ['transform', 'none']].forEach(function (r) { style.setProperty(r[0], r[1], 'important'); });
  }
  function freezePage() {
    try { freezeNode(document.documentElement); freezeNode(document.body); document.documentElement.style.setProperty('background', '#0b0b13', 'important'); } catch (e) { /* 忽略 */ }
  }
  function revealPage() {
    try { document.documentElement.style.setProperty('visibility', 'visible', 'important'); if (document.body) document.body.style.setProperty('visibility', 'visible', 'important'); } catch (e) { /* 忽略 */ }
  }
  function showHint(title, detail, foot) {
    freezePage();
    var node = document.getElementById(HINT_ID);
    if (!node) { node = el('div'); node.id = HINT_ID; mount(node); }
    node.style.cssText = HINT_FORCED;    // 每次重设：原版可能把祖先/自身样式改掉
    node.textContent = '';
    var card = el('div', CARD_CSS), rows = [[TITLE_CSS, title || '']];
    if (detail) rows.push([DETAIL_CSS, detail]);
    if (foot) rows.push([FOOT_CSS, foot]);
    rows.forEach(function (row) { card.appendChild(el('div', row[0], row[1])); });
    node.appendChild(card);
  }
  function hideHint() { var n = document.getElementById(HINT_ID); if (n && n.parentNode) n.parentNode.removeChild(n); }
  // ---- 插件总开关关闭（服务端 503 + reason=disabled）----
  // 这时候**不能**说"连不上服务器"：那是网络问题，会误导玩家反复重试。
  // 静态一页说明 + 不写 localStorage（存档镜像要留给重新开启插件后接着玩）。
  function isDisabledResult(result) {
    return !!result && result.status === 503 && !!(result.data && result.data.reason === 'disabled');
  }
  function showDisabledHint() {
    showHint('插件已关闭',
      '管理员已关闭本插件，网页端暂不可用。请在 QQ 里联系管理员。',
      '存档没有丢：重新开启插件后刷新本页就能接着玩。');
  }
  // ---- 网络：同步预取（首屏）/ 异步回写（带 Authorization）----
  function syncRequest(url) {   // 不加任何自定义头：保持"简单请求"，跨域也无预检
    var xhr = new XMLHttpRequest();
    try { xhr.open('GET', url, false); xhr.send(null); } catch (e) { return { status: 0, data: null }; }
    return { status: xhr.status, data: parse(xhr.responseText) };
  }
  function request(method, url, body) {
    return new Promise(function (resolve) {
      var xhr = new XMLHttpRequest(), done = false;
      function finish(status, text) { if (done) return; done = true; resolve({ status: status, data: parse(text) }); }
      try {
        xhr.open(method, url, true);
        if (token) xhr.setRequestHeader('Authorization', 'Bearer ' + token);
        if (body) xhr.setRequestHeader('Content-Type', 'application/json');
        xhr.onload = function () { finish(xhr.status, xhr.responseText); };
        xhr.onerror = xhr.ontimeout = function () { finish(0, ''); };
        xhr.send(body || null);
      } catch (e) { finish(0, ''); }
    });
  }
  function stateUrl() { return STATE_URL + '?token=' + encodeURIComponent(token); }
  /** 异步、**不带任何自定义头**的 GET（简单请求，跨域也无预检）：取 whoami 用。 */
  function simpleGet(url) {
    return new Promise(function (resolve) {
      var xhr = new XMLHttpRequest(), done = false;
      function finish(status, text) { if (done) return; done = true; resolve({ status: status, data: parse(text) }); }
      try {
        xhr.open('GET', url, true);
        xhr.onload = function () { finish(xhr.status, xhr.responseText); };
        xhr.onerror = xhr.ontimeout = function () { finish(0, ''); };
        xhr.send(null);
      } catch (e) { finish(0, ''); }
    });
  }
  /** 取登录身份 → 画左上角头像（异步，不阻塞首屏；失败就当没有头像）。 */
  function loadIdentity() {
    if (!token) return;
    simpleGet(WHOAMI_URL + '?token=' + encodeURIComponent(token)).then(function (result) {
      if (isDisabledResult(result)) return showDisabledHint();   // 玩着玩着被管理员关了
      if (result.status === 200 && result.data && result.data.user_id) {
        showAvatar(result.data.user_id, '已登录');
      }
    });
  }
  /** 链接失效的统一文案（链接一次只有最新一条有效）。 */
  function expiredHint() {
    showHint('这条登录链接已失效', '一次只有最新一条链接有效（重新发 /登录 会让旧链接作废）。回 QQ 私聊再发一次 /登录，用新链接打开网页。', configHint());
  }
  function configHint() { return SITE_URL ? '网页：' + SITE_URL : (API ? '接口：' + API : 'config.js 里的 BCARDS_API_BASE 是空的'); }
  function httpsProblem() {   // 手机上没法看控制台：把最常见的部署坑直接说出来
    var protocol = '';
    try { protocol = String(window.location.protocol || ''); } catch (e) { protocol = ''; }
    if (protocol === 'file:') return '当前是用本地文件打开的，请点 QQ 里那条 https 链接。';
    if (protocol === 'https:' && /^http:\/\//i.test(API_BASE)) return '页面是 https、接口是 http（' + API_BASE + '），被浏览器按混合内容拦掉了。';
    return '';
  }
  // ---- 同步：拦截原版 storeSave() ----
  function hookStorage() {
    if (hookInstalled) return;
    var proto = window.Storage && window.Storage.prototype;
    if (!proto || !proto.setItem) return;
    hookInstalled = true;
    var original = proto.setItem;
    proto.setItem = function (key, value) {   // 只盯"原版写存档"这一种情况
      var result = original.apply(this, arguments);
      try { if (key === STORE_KEY && !suppress && authorized && this === window.localStorage) queueSync(String(value)); } catch (e) { /* 忽略 */ }
      return result;
    };
  }
  function cancelTimer() { if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; } }
  function queueSync(text) {   // 防抖 500ms：原版存档写得比这频繁得多
    pending = text; setDot('busy'); cancelTimer();
    flushTimer = setTimeout(function () { flushTimer = null; flush(); }, FLUSH_DELAY);
  }
  function adoptServerSave(data) {   // 409：别处（机器人/另一台设备）改过存档，采用较新的那份
    if (data && data.save) { if (typeof data.revision === 'number') revision = data.revision; writeLocalSave(data.save); }
    pending = null; cancelTimer(); setDot('busy'); toast('网页和机器人同时改了存档，已采用较新的一份，正在刷新…');
    setTimeout(function () { window.location.reload(); }, 1400);   // 让原版脚本重新读一遍镜像
  }
  function flush() {
    if (!authorized || pending === null || inFlight) return;
    var text = pending, save = parse(text); pending = null;
    if (!save) { setDot('fail'); return; }
    cancelTimer(); inFlight = true;
    request('POST', STATE_URL, JSON.stringify({ save: save, revision: revision })).then(function (result) {
      inFlight = false;
      if (result.status === 200) {
        if (result.data && typeof result.data.revision === 'number') revision = result.data.revision;
        setDot(pending === null ? 'ok' : 'busy');
        if (pending !== null) flush();                                 // 回写期间又存过一次，接着发
      } else if (result.status === 409) { adoptServerSave(result.data || {}); }
      else if (isDisabledResult(result)) {                              // 插件被管理员关掉：停写并明说
        authorized = false; setDot('fail'); showDisabledHint();
      } else if (result.status === 401 || result.status === 403) {       // 链接失效：停写并说清原因
        authorized = false; forgetToken(); setDot('fail'); expiredHint();
      } else {                                                         // 429（限频）/ 网络失败：放回队列
        setDot('fail'); if (pending === null) pending = text;
      }
    });
  }
  function flushNow() {   // 页面隐藏 / 关闭时强制刷一次：优先 fetch keepalive，退化为同步 XHR
    if (!authorized || pending === null) return;
    var save = parse(pending); if (!save) return;
    var body = JSON.stringify({ save: save, revision: revision }), headers = { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token };
    pending = null; cancelTimer();
    try { if (window.fetch) { window.fetch(STATE_URL, { method: 'POST', keepalive: true, body: body, headers: headers }); return; } } catch (e) { /* 退化到同步 XHR */ }
    try { var xhr = new XMLHttpRequest(); xhr.open('POST', STATE_URL, false); xhr.setRequestHeader('Content-Type', 'application/json'); xhr.setRequestHeader('Authorization', 'Bearer ' + token); xhr.send(body); } catch (e2) { /* 放弃 */ }
  }
  function bindFlushEvents() {
    document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'hidden') flushNow(); });
    window.addEventListener('pagehide', flushNow); window.addEventListener('beforeunload', flushNow);
  }
  // ---- 启动 ----
  function startGame(payload) {
    revision = payload && typeof payload.revision === 'number' ? payload.revision : 0;
    authorized = true; if (payload && payload.save) writeLocalSave(payload.save);   // 先落镜像：原版脚本马上要读它
    hideHint(); revealPage(); hookStorage(); bindFlushEvents(); setDot('ok');
    loadIdentity();   // 存档已经能玩了：再去补左上角头像（异步，失败无所谓）
  }
  function boot() {
    if (booted) return;
    booted = true; hideNativeEntries();   // 「说明」「存档数据」两个入口先藏掉，首帧别闪出来
    token = loadToken();
    setDot(token ? 'busy' : 'fail');
    if (!token) {                 // 直接打开网页：不给玩，只告诉用户去哪拿链接
      return showHint('还没有登录', '直接打开网页是进不去的：回 QQ 私聊机器人发一条 /登录，点它回复的那条链接进来。', configHint());
    }
    // 关键：**先**画静态提示（纯同步 DOM），再发网络请求 —— 否则同步 XHR 一卡，解析器被
    // 阻塞在 <head> 里，用户看到的就是一片黑。
    showHint('正在同步存档…', '存档只存在服务端一份，读完就开始。');
    var result = syncRequest(stateUrl());
    if (isDisabledResult(result)) { setDot('fail'); dropBootHint(); return showDisabledHint(); }   // 别再说"连不上服务器"
    if (result.status === 200 && result.data && result.data.save) return startGame(result.data);
    setDot('fail');
    if (result.status === 401 || result.status === 403) { forgetToken(); return expiredHint(); }
    if (result.status === 200) return showHint('存档读取失败', '接口返回了空存档，稍后再点一次 QQ 里那条链接。', configHint());
    if (!result.status) return showHint('连不上服务器', '网络不通，或者接口域名没开 HTTPS。检查网络后再点一次 QQ 里那条链接。', httpsProblem() || configHint());
    return showHint('服务器开小差了', '接口返回 HTTP ' + result.status + '，稍后再点一次链接试试。', configHint());
  }
  // 诊断信息（不含 token）
  window.__bcardsBridge = { version: '3.0.0-avatar-disabled', api: API, site: SITE_URL, flush: flush, hideEntries: hideNativeEntries,
    qlogo: function (userId) { return qlogoUrl(userId || 'test-openid'); },   // 手动看头像地址拼得对不对
    state: function () { return { authorized: authorized, revision: revision, hasToken: !!token, pending: pending !== null, qlogoAppId: QLOGO_APPID }; } };
  try { boot(); } catch (error) {   // 桥接脚本自己出问题也不能把原版网页变砖
    try { showHint('网页启动失败', '请把这张截图发给管理员，也可以回 QQ 再发一次 /登录 换条新链接。', configHint()); } catch (e2) { /* 忽略 */ }
    try { if (window.console) window.console.error('[bcards] bridge 启动失败', error); } catch (e) { /* 忽略 */ }
  }
})();
