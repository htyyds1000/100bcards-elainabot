/*! * 1000亿分之一 · 网页桥接脚本（bridge.js v4：链接带 token + 抽卡租约 + 服务端权威存档 + 服务端分享）
 * 注入到原版 index.html 的 </head> 之前：① 读 hash 里的 #token= → localStorage → replaceState 抹掉 hash；
 * ② 先画纯静态提示再同步 GET /state?token=…；③ 成功写镜像撤提示，失败说清原因；④ 拦截原版 storeSave 的
 * localStorage 写入，防抖 500ms 用 POST /state + Bearer 回写；⑤ 插件关闭（503 + reason:disabled）显示静态页
 * 且不写镜像；⑥ 左上角 QQ 头像；⑦ 左上角头像。
 *
 * S3（服务端权威）追加的三件事：
 *   ⑧ **抽卡租约**：开包那一刻（build_site 在 createPending() 头部注入的 __bcardsLeaseArm）先向服务端
 *      领一个随机数 seed，并把 Math.random / crypto.getRandomValues 换成 mulberry32(seed) 的确定性流。
 *      服务端用同一个 seed 在**自己的存档**上回放这一包 —— 客户端上传的"抽到了什么"根本不参与结算。
 *      POST /state 时把 lease_id 一起带上；租约取一次就失效（同一租约用两次 = 第二次不算数）。
 *   ⑨ **服务端存档回灌**：POST /state 的 200 响应体里带服务端最终存档，这里直接覆盖 localStorage
 *      镜像；回放结果与本机不一致时按服务端刷新页面（自愈，玩家不会看到一个"不存在的卡"）。
 *   ⑩ **服务端分享**：window.__bcardsShare(uid) 调 POST /web/share —— 服务端删卡 + 出码，
 *      "分享=失去"再也无法靠改本地数据绕过。
 * 不用 cookie 做跨域会话（iOS Safari 默认阻止第三方 cookie）。无第三方依赖。
 */
(function () { 'use strict'; var STORE_KEY = 'human-archive-pixel-2', TOKEN_KEY = 'bcards_token'; var API_BASE = String(window.BCARDS_API_BASE || '').replace(/\/+$/, '');
  var API = API_BASE + '/api/ext/bcards100', STATE_URL = API + '/state', LEASE_URL = API + '/draw/lease', SHARE_URL = API + '/web/share'; var WHOAMI_URL = API + '/login/whoami'; var SITE_URL = String(window.BCARDS_SITE_URL || '').replace(/\/+$/, '');
  var QLOGO_APPID = String(window.BCARDS_QLOGO_APPID || '').replace(/[^0-9]/g, '') || '102000590'; var QLOGO_BASE = 'https://q.qlogo.cn/qqapp/' + QLOGO_APPID + '/';
  var FLUSH_DELAY = 500; var FONT = '-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif';
  // 原版的三个入口（说明 / 存档数据 / 市场）已经在构建期（tools/build_site.py）从页面源码里**真删**了，
  // 所以这里不再需要 CSS 隐藏或把节点搬进隐藏容器：DOM 里没有它们，开发者工具也翻不出来。
  var HINT_ID = '__bcards_hint'; var AVATAR_ID = '__bcards_avatar';
  var DOT_COLORS = { ok: '#39d98a', busy: '#f5c542', fail: '#ef5350' };
  var BAR_CSS = 'position:fixed;left:0;right:0;top:0;z-index:2147483647;background:#c62828;color:#fff;font:13px/1.5 -apple-system,system-ui,sans-serif;padding:10px 12px;white-space:pre-wrap;word-break:break-all';
  var DOT_CSS = 'position:fixed;right:12px;bottom:12px;width:10px;height:10px;border-radius:50%;z-index:2147483100;pointer-events:none;visibility:visible;box-shadow:0 0 0 2px rgba(0,0,0,.45)';
  var TOAST_CSS = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483200;max-width:78%;padding:10px 16px;border-radius:10px;background:#1d1d2b;color:#f0eef7;border:1px solid #33334d;visibility:visible;font:14px/1.5 ' + FONT + ';';
  var HINT_CSS = 'position:fixed;left:0;top:0;right:0;bottom:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:22px;box-sizing:border-box;background:#0b0b13;visibility:visible;-webkit-text-size-adjust:100%;font:15px/1.7 ' + FONT + ';color:#e8e6f0;';
  var CARD_CSS = 'width:100%;max-width:380px;background:#12121c;border:1px solid #2b2b40;border-radius:16px;padding:22px 20px;box-sizing:border-box;text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.55);';
  var TITLE_CSS = 'font:700 19px/1.45 ' + FONT + ';';
  var DETAIL_CSS = 'margin-top:10px;color:#a9a7bd;font-size:14px;word-break:break-word;', FOOT_CSS = 'margin-top:14px;color:#6f6d85;font-size:12px;word-break:break-all;';
  var AVATAR_WRAP_CSS = 'position:fixed;left:10px;top:10px;z-index:2147482400;display:flex;align-items:center;gap:6px;pointer-events:none;visibility:visible;';
  var AVATAR_IMG_CSS = 'width:32px;height:32px;border-radius:50%;display:block;margin-right:6px;background:#12121c;border:1px solid #2b2b40;visibility:visible;';
  var AVATAR_TEXT_CSS = 'font:11px/1.2 ' + FONT + ';color:#a9a7bd;white-space:nowrap;visibility:visible;';
  var HINT_FORCED = HINT_CSS + 'visibility:visible !important;opacity:1 !important;filter:none !important;display:flex !important;';
  var FIT_CSS = '@media (max-width: 560px) { #sharedDock .home-entries{display:flex!important;flex-wrap:nowrap!important;gap:0!important;overflow-x:auto!important;overflow-y:hidden!important;-webkit-overflow-scrolling:touch;scrollbar-width:none} #sharedDock .home-entries::-webkit-scrollbar{display:none} #sharedDock .entry{flex:1 1 0!important;min-width:0!important;padding:6px 2px!important} #sharedDock .entry span:not(.entry-icon){font-size:11px!important;line-height:1.2!important} #sharedDock .entry-icon{width:20px!important;height:20px!important} #sharedDock{padding-left:4px!important;padding-right:4px!important} }';
  var SHOP_PAGE = './shop.html';
  var DOCK_ITEMS = [['homeButton', '主页', '🏠'], ['binderButton', '图鉴', '📖'], ['trophyButton', '奖杯', '🏆'], ['@page', '商店', '🛒']];
  var DOCK_CSS = '@media (max-width:560px){#sharedDock .home-entries{visibility:hidden!important;height:0!important;overflow:hidden!important}#bcards-dock{display:flex!important}}#bcards-dock{display:none;position:fixed;left:0;right:0;bottom:0;z-index:2147482000;background:#15121f;border-top:1px solid #2b2740;padding:4px 2px calc(4px + env(safe-area-inset-bottom));justify-content:space-around;align-items:center}#bcards-dock button{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:center;gap:1px;background:none;border:0;color:#a9a3c2;font:10px/1.1 -apple-system,system-ui,sans-serif;padding:2px}#bcards-dock button.on{color:#fff}#bcards-dock i{font-style:normal;font-size:15px;line-height:1}';
  var token = '', revision = 0; var authorized = false, suppress = false, pending = null;
  var flushTimer = null, inFlight = false, hookInstalled = false, booted = false, rawSetItem = null; var dot = null, dotState = '', avatarBox = null, avatarImg = null;
  // S3：抽卡租约 / 服务端存档回灌 / 确定性随机源
  var leaseId = '', knownPacks = {}, rngStream = null, rngInstalled = false, rawMathRandom = Math.random, rawGetValues = null;
  // leaseArmedAt：这个租约是什么时候领的；streamUsed：这一包的随机数流是否已经被消耗过（= 结果已算好）
  var leaseArmedAt = 0, streamUsed = false; var LEASE_REUSE_MS = 240000;
  try { rawGetValues = window.crypto && window.crypto.getRandomValues; } catch (e) { rawGetValues = null; }
  try { rawSetItem = window.Storage && window.Storage.prototype && window.Storage.prototype.setItem; } catch (e) { rawSetItem = null; }
  function el(tag, css, text) { var n = document.createElement(tag); if (css) n.style.cssText = css; if (text != null) n.textContent = text; return n; }
  function parse(text) { try { return JSON.parse(text || 'null'); } catch (e) { return null; } }
  function mount(n) { try { (document.body || document.documentElement).appendChild(n); } catch (e) { try { document.documentElement.appendChild(n); } catch (e2) { /* 放弃 */ } } }
  function storeGet(key) { try { return window.localStorage.getItem(key) || ''; } catch (e) { return ''; } }
  function storeSet(key, value) { try { if (rawSetItem) rawSetItem.call(window.localStorage, key, value); else window.localStorage.setItem(key, value); } catch (e) { /* 隐私模式 */ } }
  function writeLocalSave(save) { suppress = true; storeSet(STORE_KEY, typeof save === 'string' ? save : JSON.stringify(save)); suppress = false; }

  // ===================== S3：服务端权威（抽卡租约 / 存档回灌 / 分享）=====================
  // ① 抽卡租约：开包那一刻（build_site 注入到原版 createPending() 开头）先向服务端领一个 seed，
  //    把 Math.random / crypto.getRandomValues 换成 mulberry32(seed) 的确定性流；服务端用同一个
  //    seed 在**自己的存档**上回放这一包 —— 回放结果才是真相，上传的"抽到了什么"只是显示。
  // ② 存档回灌：POST /state 的 200 响应体里带服务端最终存档，覆盖本地镜像；回放结果与本机不一致
  //    时按服务端刷新（自愈，玩家不会看到一个服务端并不承认的卡）。
  // ③ 服务端分享：window.__bcardsShare(uid) → POST /web/share（服务端删卡 + 出码）。
  var LEASE_REUSE_MS = 240000;
  function mulberry32(seed) { var state = seed >>> 0; return function () { state = (state + 0x6D2B79F5) | 0;
      var t = Math.imul(state ^ (state >>> 15), 1 | state); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) | 0;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  /** seed（32 位十六进制文本）→ mulberry32 的 32 位初值：与 Python 侧 lease.seed_value 完全一致（只看低 32 位）。 */
  function seedOf(text) { var hex = String(text || '').replace(/[^0-9a-fA-F]/g, ''), tail = hex.slice(-8);
    if (!tail) return 0; var value = parseInt(tail, 16); return isFinite(value) ? (value >>> 0) : 0; }
  /** 装上随机源钩子（只装一次）：没有 seed 时原样转给浏览器原生实现（视觉动效照旧真随机）。 */
  function installRng() { if (rngInstalled) return; rngInstalled = true;
    try { Math.random = function () { if (!rngStream) return rawMathRandom(); streamUsed = true; return rngStream(); }; } catch (e) { /* 忽略 */ }
    try { if (rawGetValues) { window.crypto.getRandomValues = function (array) { if (!rngStream) return rawGetValues.call(window.crypto, array);
          streamUsed = true; for (var i = 0; i < array.length; i++) { array[i] = (rngStream() * 4294967296) >>> 0; } return array; }; } } catch (e) { /* 忽略 */ } }
  function packsOf(save) { return (save && save.packs && typeof save.packs === 'object') ? save.packs : {}; }
  function rememberServerSave(save) { knownPacks = packsOf(save); }
  function countOf(table, key) { var value = table ? table[key] : 0; return (typeof value === 'number' && isFinite(value)) ? value : 0; }
  /** 这次写回的存档里"有包被消耗"（= 真的开过包）→ 才把租约带上；顺手清掉租约（一次性）。 */
  function takeLeaseId(save) { if (!leaseId) return ''; var now = packsOf(save), key;
    for (key in knownPacks) { if (countOf(now, key) < countOf(knownPacks, key)) { var id = leaseId; leaseId = ''; return id; } } return ''; }
  /** 当前卡包（读本地镜像；读不到就传空，让服务端按"包数差量"反推）。 */
  function currentPackOf() { var save = parse(storeGet(STORE_KEY)), pack = save && save.currentPack;
    return (typeof pack === 'string' && /^[A-Za-z]+:/.test(pack)) ? pack : ''; }
  /** 同步领一个租约：开包前必须拿到 seed。**刻意不带自定义请求头**（token 走 ?token=），
   *  这样它是 CORS"简单请求"、不触发预检，同步 XHR 才可靠。 */
  function syncLease() { if (!token) return null; var xhr = new XMLHttpRequest();
    try { xhr.open('POST', LEASE_URL + '?token=' + encodeURIComponent(token), false);
      xhr.setRequestHeader('Content-Type', 'text/plain;charset=UTF-8');
      xhr.send(JSON.stringify({ pack: currentPackOf(), revision: revision })); } catch (e) { return null; }
    if (xhr.status !== 200) return null; var data = parse(xhr.responseText); return (data && data.ok && data.seed) ? data : null; }
  function keysChanged(sent, serverSave) { var a = (sent && sent.keys) || [], b = (serverSave && serverSave.keys) || [];
    if (a.length !== b.length) return true; return a.slice().sort().join(',') !== b.slice().sort().join(','); }
  /** 接住服务端的最终存档：revision / 包数基线 / 必要时整份覆盖镜像并按服务端刷新。 */
  function applyServerState(data, sent) { if (!data) return;
    if (typeof data.revision === 'number') revision = data.revision;
    if (data.save) rememberServerSave(data.save);
    if (data.ignored && data.ignored.length) {   // 服务端没认这批卡：本页版本旧了 / 本地数据被改过
      toast('服务端没有采纳本机多出来的 ' + data.ignored.length + ' 张卡，正在按服务端刷新…');
      setTimeout(function () { location.replace(String(location.href).split('#')[0].split('?')[0] + '?v=' + Date.now()); }, 1500); return; }
    if (data.save && sent && keysChanged(sent, data.save)) { writeLocalSave(data.save); setDot('busy');
      toast('服务端结算结果与本机不同，正在按服务端刷新…'); setTimeout(function () { window.location.reload(); }, 1200); } }
  /** 同步结算一次待写存档（开包前调用），返回是否成功。 */
  function flushSync() { if (!authorized || pending === null) return false;
    var text = pending, save = parse(text); pending = null; cancelTimer(); if (!save) return false;
    var body = { save: save, revision: revision }, id = takeLeaseId(save); if (id) body.lease_id = id;
    var xhr = new XMLHttpRequest(), data = null;
    try { xhr.open('POST', STATE_URL, false); xhr.setRequestHeader('Content-Type', 'application/json');
      xhr.setRequestHeader('Authorization', 'Bearer ' + token); xhr.send(JSON.stringify(body));
      data = parse(xhr.responseText); } catch (e) { pending = text; return false; }
    if ((xhr.status === 200 || xhr.status === 409) && data) { applyServerState(data, save); return xhr.status === 200; }
    pending = text; return false; }
  /** 开包那一刻的钩子（build_site.py 注入到原版 createPending() 开头）：false = 本次开包不进行。
   *  领不到租约时宁可不让开 —— 没有 seed 的那一包服务端不认，开了也白开。 */
  function armForDraw() { if (!authorized || !token) return true;
    installRng(); if (!inFlight) flushSync();       // 有异步写在飞就先不插队（插队会撞 revision）
    // 还没结算的那一包：它的结果是用手里这个 seed 算出来的，必须沿用它（重新领会让旧租约作废）。
    if (leaseId && streamUsed && (Date.now() - leaseArmedAt) < LEASE_REUSE_MS) return true;
    var issued = syncLease();
    if (!issued) { toast('网络不稳：这次没能领到抽卡凭证，请稍后重试'); return false; }
    leaseId = String(issued.lease_id || ''); leaseArmedAt = Date.now(); streamUsed = false;
    rngStream = mulberry32(seedOf(issued.seed));    // revision 只认写回响应里的（不从租约里改）
    return true; }
  window.__bcardsLeaseArm = armForDraw;
  /** 服务端分享：「分享 = 失去」由服务端执行（删卡 + 出码），客户端绕不过去。 */
  window.__bcardsShare = function (uid) { var card = String(uid || '');
    if (!token) return Promise.resolve({ ok: false, reason: 'no_token', error: '还没有登录：请用 QQ 里那条链接打开本页' });
    if (!card) return Promise.resolve({ ok: false, reason: 'invalid', error: '请先选中一张卡' });
    return request('POST', SHARE_URL, JSON.stringify({ uid: card })).then(function (result) {
      var data = result.data || {};
      if (result.status === 200 && typeof data.ok === 'boolean') return data;
      if (result.status === 401 || result.status === 403) return { ok: false, reason: 'unauthorized', error: '登录已失效，回 QQ 再发一次 /登录' };
      if (result.status === 429) return { ok: false, reason: 'too-fast', error: '操作太频繁了，稍后再试' };
      if (isDisabledResult(result)) return { ok: false, reason: 'disabled', error: '插件已关闭，网页端暂不可用' };
      return { ok: false, reason: 'network', error: '连不上服务器，请检查网络后再试' }; }); };
 /** 顶部红色横幅：手机上没有控制台，脚本出错要让用户能截图定位。 */
  function showErrorBar(text) { try { var bar = document.getElementById('bcards-error-bar'); if (!bar) { bar = el('div', BAR_CSS); bar.id = 'bcards-error-bar'; mount(bar); }
      bar.textContent = '脚本出错：' + text; } catch (e) { /* 忽略 */ } }
  window.addEventListener('error', function (event) { showErrorBar((event && (event.message || event.error)) || '未知错误'); }); window.__bcardsShowError = showErrorBar;
  // ---- token：链接 hash → localStorage → 立刻抹掉 hash（不发 Referer、不进历史、截图不带凭证）----
  function readHashToken() { var raw = ''; try { raw = String(window.location.hash || ''); } catch (e) { return ''; } if (raw.indexOf('#token=') !== 0) return '';
    try { return String(decodeURIComponent(raw.slice(7).split('&')[0]) || '').trim(); } catch (e) { return String(raw.slice(7).split('&')[0]).trim(); }
  } function clearHash() { try { var href = String(window.location.href || ''), cut = href.indexOf('#'); if (cut < 0) return;
      if (window.history && window.history.replaceState) window.history.replaceState(null, document.title, href.slice(0, cut)); else window.location.replace(href.slice(0, cut));
    } catch (e) { /* 忽略 */ } } function loadToken() { var incoming = readHashToken(); if (incoming) { storeSet(TOKEN_KEY, incoming); clearHash(); return incoming; }
    return String(storeGet(TOKEN_KEY)).trim(); }
  function forgetToken() { token = ''; try { window.localStorage.removeItem(TOKEN_KEY); } catch (e) { /* 忽略 */ } } function setDot(state) { if (state === dotState && dot) return;
    if (!dot) { dot = el('div', DOT_CSS); dot.title = '存档同步状态：绿=已同步 / 黄=同步中 / 红=未登录或离线'; mount(dot); } dotState = state; dot.style.background = DOT_COLORS[state] || DOT_COLORS.fail;
  }
  function toast(text) { var n = el('div', TOAST_CSS, text); mount(n); setTimeout(function () { if (n.parentNode) n.parentNode.removeChild(n); }, 2000); }
  function dropBootHint() { var n = document.getElementById('bcards-boot-hint'); if (n && n.parentNode) n.parentNode.removeChild(n); }
  // ---- 左上角头像：QQ 官方头像服务 https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒> ----
  function qlogoUrl(userId) { return QLOGO_BASE + encodeURIComponent(String(userId || '')) + '/100?time=' + Date.now(); }
  function avatarTop() { return document.getElementById('bcards-boot-hint') ? '46px' : '10px'; } function syncAvatarTop() { if (avatarBox) avatarBox.style.top = avatarTop(); }
  function dropAvatar() {
    try { if (avatarBox && avatarBox.parentNode) avatarBox.parentNode.removeChild(avatarBox); } catch (e) { /* 忽略 */ } avatarBox = null; avatarImg = null;
  } function showAvatar(userId, label) { if (!userId) return; try { if (!avatarBox) {
        avatarBox = el('div', AVATAR_WRAP_CSS); avatarBox.id = AVATAR_ID; avatarBox.setAttribute('aria-hidden', 'true');
        avatarImg = document.createElement('img'); avatarImg.alt = ''; avatarImg.width = 32; avatarImg.height = 32;
        avatarImg.style.cssText = AVATAR_IMG_CSS; avatarImg.setAttribute('loading', 'lazy'); avatarImg.onerror = dropAvatar; avatarImg.setAttribute('referrerpolicy', 'no-referrer');
        avatarBox.appendChild(avatarImg); if (label) avatarBox.appendChild(el('span', AVATAR_TEXT_CSS, label)); mount(avatarBox); } avatarImg.src = qlogoUrl(userId); syncAvatarTop();
      [0, 400, 1200, 2600].forEach(function (ms) { setTimeout(syncAvatarTop, ms); }); } catch (e) { /* 头像只是锦上添花，失败就什么都没有 */ } } function injectFitStyle() {
    if (document.getElementById('bcards-fit-style')) return;
    try { var n = document.createElement('style'); n.id = 'bcards-fit-style'; n.appendChild(document.createTextNode(FIT_CSS)); (document.head || document.documentElement).appendChild(n); } catch (e) { /* 忽略 */ }
  } function injectMobileDock() { if (document.getElementById('bcards-dock-style')) return; try {
      var css = document.createElement('style'); css.id = 'bcards-dock-style'; css.appendChild(document.createTextNode(DOCK_CSS)); (document.head || document.documentElement).appendChild(css);
      if (document.getElementById('bcards-dock')) return; var bar = document.createElement('div'); bar.id = 'bcards-dock'; DOCK_ITEMS.forEach(function (item, index) {
        var b = document.createElement('button');
        b.type = 'button'; b.setAttribute('data-target', item[0]); b.innerHTML = '<i>' + item[2] + '</i><span>' + item[1] + '</span>'; if (index === 0) b.className = 'on';
        b.addEventListener('click', function () { if (item[0].charAt(0) === '@') { try { window.location.href = SHOP_PAGE; } catch (e) { /* 忽略 */ } return;
          } var target = document.getElementById(item[0]); if (target && typeof target.click === 'function') target.click(); Array.prototype.forEach.call(bar.children, function (c) { c.className = ''; });
          b.className = 'on'; }); bar.appendChild(b); }); (document.body || document.documentElement).appendChild(bar); } catch (e) { /* 忽略 */ } }
  function repaintNative() { injectFitStyle(); injectMobileDock(); dropBootHint(); }
  // 兼容旧调用点：入口已经在构建期删掉，这里只剩"重画一次自己的浮层"，幂等、纯 no-op。
  function hideNativeEntries() { repaintNative(); [0, 300, 1000, 2500].forEach(function (ms) { setTimeout(repaintNative, ms); }); }
  // ---- 纯静态提示层（无按钮无轮询）：整页 visibility:hidden 挡住原版交互，提示层自己 visible !important；
  function freezeNode(node) { var style = node && node.style; if (!style) return;
    [['visibility', 'hidden'], ['opacity', '1'], ['filter', 'none'], ['transform', 'none']].forEach(function (r) { style.setProperty(r[0], r[1], 'important'); });
  }
  function freezePage() { try { freezeNode(document.documentElement); freezeNode(document.body); document.documentElement.style.setProperty('background', '#0b0b13', 'important'); } catch (e) { /* 忽略 */ } }
  function revealPage() { try { document.documentElement.style.setProperty('visibility', 'visible', 'important'); if (document.body) document.body.style.setProperty('visibility', 'visible', 'important'); } catch (e) { /* 忽略 */ } }
  function showHint(title, detail, foot) { freezePage(); var node = document.getElementById(HINT_ID); if (!node) { node = el('div'); node.id = HINT_ID; mount(node); }
    node.style.cssText = HINT_FORCED; node.textContent = ''; var card = el('div', CARD_CSS), rows = [[TITLE_CSS, title || '']]; if (detail) rows.push([DETAIL_CSS, detail]);
    if (foot) rows.push([FOOT_CSS, foot]); rows.forEach(function (row) { card.appendChild(el('div', row[0], row[1])); }); node.appendChild(card); }
  function hideHint() { var n = document.getElementById(HINT_ID); if (n && n.parentNode) n.parentNode.removeChild(n); }
  // ---- 插件总开关关闭（503 + reason=disabled）：不能说"连不上服务器"（会误导玩家反复重试），
  function isDisabledResult(result) { return !!result && result.status === 503 && !!(result.data && result.data.reason === 'disabled'); }
  function showDisabledHint() { showHint('插件已关闭', '管理员已关闭本插件，网页端暂不可用。请在 QQ 里联系管理员。', '存档没有丢：重新开启插件后刷新本页就能接着玩。'); }
  // ---- 网络：同步预取（首屏）/ 异步回写（带 Authorization）----
  function syncRequest(url) { var xhr = new XMLHttpRequest();
    try { xhr.open('GET', url, false); xhr.send(null); } catch (e) { return { status: 0, data: null }; } return { status: xhr.status, data: parse(xhr.responseText) };
  } function xhrSend(method, url, body, withAuth) { return new Promise(function (resolve) { var xhr = new XMLHttpRequest(), done = false;
      function finish(status, text) { if (done) return; done = true; resolve({ status: status, data: parse(text) }); } try { xhr.open(method, url, true);
        if (withAuth && token) xhr.setRequestHeader('Authorization', 'Bearer ' + token); if (body) xhr.setRequestHeader('Content-Type', 'application/json');
        xhr.onload = function () { finish(xhr.status, xhr.responseText); }; xhr.onerror = xhr.ontimeout = function () { finish(0, ''); }; xhr.send(body || null);
      } catch (e) { finish(0, ''); } }); } function request(method, url, body) { return xhrSend(method, url, body, true); } function simpleGet(url) { return xhrSend('GET', url, null, false); }
  function stateUrl() { return STATE_URL + '?token=' + encodeURIComponent(token); } /** 取登录身份 → 画左上角头像（异步，不阻塞首屏；失败就当没有头像）。 */
  function loadIdentity() { if (!token) return; simpleGet(WHOAMI_URL + '?token=' + encodeURIComponent(token)).then(function (result) { if (isDisabledResult(result)) return showDisabledHint();
      if (result.status === 200 && result.data && result.data.user_id) showAvatar(result.data.user_id, '已登录'); }); } /** 链接失效的统一文案（链接一次只有最新一条有效）。 */
  function expiredHint() { showHint('这条登录链接已失效', '一次只有最新一条链接有效（重新发 /登录 会让旧链接作废）。回 QQ 私聊再发一次 /登录，用新链接打开网页。', configHint()); }
  function configHint() { return SITE_URL ? '网页：' + SITE_URL : (API ? '接口：' + API : 'config.js 里的 BCARDS_API_BASE 是空的'); } function httpsProblem() { var protocol = '';
    try { protocol = String(window.location.protocol || ''); } catch (e) { protocol = ''; } if (protocol === 'file:') return '当前是用本地文件打开的，请点 QQ 里那条 https 链接。';
    if (protocol === 'https:' && /^http:\/\//i.test(API_BASE)) return '页面是 https、接口是 http（' + API_BASE + '），被浏览器按混合内容拦掉了。'; return ''; }
  // ---- 同步：拦截原版 storeSave()（只盯"原版写存档"这一种情况）----
  function hookStorage() { if (hookInstalled) return; var proto = window.Storage && window.Storage.prototype; if (!proto || !proto.setItem) return; hookInstalled = true;
    var original = proto.setItem; proto.setItem = function (key, value) { var result = original.apply(this, arguments);
      try { if (key === STORE_KEY && !suppress && authorized && this === window.localStorage) queueSync(String(value)); } catch (e) { /* 忽略 */ } return result;
    }; }
  function cancelTimer() { if (flushTimer) { clearTimeout(flushTimer); flushTimer = null; } } function queueSync(text) { pending = text; setDot('busy'); cancelTimer();
    flushTimer = setTimeout(function () { flushTimer = null; flush(); }, FLUSH_DELAY); } function adoptServerSave(data) {
    if (data && data.save) { if (typeof data.revision === 'number') revision = data.revision; writeLocalSave(data.save); } pending = null; cancelTimer(); setDot('busy'); toast('网页和机器人同时改了存档，已采用较新的一份，正在刷新…');
    setTimeout(function () { window.location.reload(); }, 1400); } function flush() { if (!authorized || pending === null || inFlight) return; var text = pending, save = parse(text); pending = null;
    if (!save) { setDot('fail'); return; } cancelTimer(); inFlight = true;
    request('POST', STATE_URL, JSON.stringify({ save: save, revision: revision })).then(function (result) { inFlight = false; if (result.status === 200) {
        if (result.data && typeof result.data.revision === 'number') revision = result.data.revision; setDot(pending === null ? 'ok' : 'busy'); if (pending !== null) flush();
      } else if (result.status === 409) { adoptServerSave(result.data || {}); }
      else if (isDisabledResult(result)) { authorized = false; setDot('fail'); showDisabledHint(); }
      else if (result.status === 401 || result.status === 403) { authorized = false; forgetToken(); setDot('fail'); expiredHint(); } else { setDot('fail'); if (pending === null) pending = text; }
    }); } function flushNow() { if (!authorized || pending === null) return; var save = parse(pending); if (!save) return;
    var lease = takeLeaseId(save), bag = { save: save, revision: revision }; if (lease) bag.lease_id = lease;
    var body = JSON.stringify(bag), headers = { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token };
    pending = null; cancelTimer();
    try { if (window.fetch) { window.fetch(STATE_URL, { method: 'POST', keepalive: true, body: body, headers: headers }); return; } } catch (e) { /* 退化到同步 XHR */ }
    try { var xhr = new XMLHttpRequest(); xhr.open('POST', STATE_URL, false); xhr.setRequestHeader('Content-Type', 'application/json'); xhr.setRequestHeader('Authorization', 'Bearer ' + token); xhr.send(body); } catch (e2) { /* 放弃 */ }
  } function bindFlushEvents() {
    document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'hidden') flushNow(); });
    window.addEventListener('pagehide', flushNow); window.addEventListener('beforeunload', flushNow); }
  // ---- 启动 ----
  function startGame(payload) { revision = payload && typeof payload.revision === 'number' ? payload.revision : 0; authorized = true; if (payload && payload.save) { writeLocalSave(payload.save); rememberServerSave(payload.save); }
    hideHint(); revealPage(); hookStorage(); bindFlushEvents(); setDot('ok'); loadIdentity(); } function boot() { if (booted) return; booted = true; hideNativeEntries();
    token = loadToken(); setDot(token ? 'busy' : 'fail');
    if (!token) return showHint('还没有登录', '直接打开网页是进不去的：回 QQ 私聊机器人发一条 /登录，点它回复的那条链接进来。', configHint()); showHint('正在同步存档…', '存档只存在服务端一份，读完就开始。'); var result = syncRequest(stateUrl());
    if (isDisabledResult(result)) { setDot('fail'); dropBootHint(); return showDisabledHint(); }
    if (result.status === 200 && result.data && result.data.save) return startGame(result.data); setDot('fail');
    if (result.status === 401 || result.status === 403) { forgetToken(); return expiredHint(); }
    if (result.status === 200) return showHint('存档读取失败', '接口返回了空存档，稍后再点一次 QQ 里那条链接。', configHint());
    if (!result.status) return showHint('连不上服务器', '网络不通，或者接口域名没开 HTTPS。检查网络后再点一次 QQ 里那条链接。', httpsProblem() || configHint()); return showHint('服务器开小差了', '接口返回 HTTP ' + result.status + '，稍后再点一次链接试试。', configHint());
  }
  window.__bcardsBridge = { version: '3.0.0-avatar-disabled', api: API, site: SITE_URL, flush: flush, hideEntries: hideNativeEntries, qlogo: function (userId) { return qlogoUrl(userId || 'test-openid'); },
    state: function () { return { authorized: authorized, revision: revision, hasToken: !!token, pending: pending !== null, qlogoAppId: QLOGO_APPID, leaseId: leaseId, leaseArmed: !!rngStream }; },
    lease: function () { return { leaseId: leaseId, armed: !!rngStream }; }, share: function (uid) { return window.__bcardsShare(uid); } };
  try { boot(); } catch (error) {
    try { showHint('网页启动失败', '请把这张截图发给管理员，也可以回 QQ 再发一次 /登录 换条新链接。', configHint()); } catch (e2) { /* 忽略 */ }
    try { if (window.console) window.console.error('[bcards] bridge 启动失败', error); } catch (e) { /* 忽略 */ } } })();
