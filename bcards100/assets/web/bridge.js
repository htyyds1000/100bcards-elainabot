/*!
 * 1000亿分之一 · 网页桥接脚本（bridge.js）
 *
 * 由服务端 GET /bcards/ 注入到原版 index.html 的 </head> 之前 —— 原版游戏脚本在 body 里、
 * 解析即启动，所以只有"抢在 head 末尾同步执行"才能保证顺序。
 *
 * 它只做四件事，原版玩法 / 渲染一行都不改：
 *   1. 打开页面先**同步**向服务端要存档：
 *        401 → 整页隐藏 + 登录浮层（未登录不能玩，原版脚本即便跑了也碰不到交互）
 *        200 → 把服务端存档写进 localStorage['human-archive-pixel-2']，原版照常启动
 *   2. 拦截原版 storeSave() 对 localStorage 的写入，防抖 500ms 回写服务端；
 *      页面隐藏 / 关闭时用 keepalive 强制 flush。
 *   3. 右下角一个小圆点表示同步状态；收到 409 就用服务端最新存档覆盖本地并刷新。
 *   4. 藏掉原版自带的「说明」(ⓘ #aboutButton) 与「存档数据」(📄 #dataButton) 两个入口
 *      （只注入 CSS + 把节点挪进隐藏容器，7MB 的 index.html 一个字都不用改）。
 *
 * 部署形态有两种，靠 config.js 里的 window.BCARDS_API_BASE 区分：
 *   * **同源**：页面由插件自己发（/bcards/），BCARDS_API_BASE 留空 → 接口走相对路径；
 *   * **跨域**：页面托管在 GitHub Pages 之类的地方，BCARDS_API_BASE 填插件 https 域名
 *     → 所有请求都带 credentials（cookie 由服务端下发 SameSite=None; Secure），
 *       接口侧要配 web.allowed_origins 白名单（见 docs/DEPLOY.md）。
 *     跨域首屏无法保证"同步"拿到存档（浏览器可能拦掉同步跨域 XHR），所以退化成
 *     "先异步取存档写镜像 → reload 一次" 的两段式启动（见 primeRemote）。
 *
 * 数据只有一份：服务端 sqlite 是唯一权威来源，localStorage 只是运行时镜像。
 * 纯原生 JS，无依赖；目标 iOS Safari 14+（只用 Promise / XMLHttpRequest / fetch）。
 */
(function () {
  'use strict';

  // ---- 与原版 / 服务端约定好的常量 -------------------------------------------
  var STORE_KEY = 'human-archive-pixel-2';       // 原版的 localStorage 键，一字不差
  // 接口前缀：同源部署时 config.js 留空 → 相对路径；托管在 GitHub Pages 等其它源时
  // config.js 里填插件域名（如 https://bot.521ht.top）→ 绝对地址（跨域 + cookie）。
  var API_BASE = String(window.BCARDS_API_BASE || '').replace(/\/+$/, '');
  var API = API_BASE + '/api/ext/bcards100';
  var STATE_URL = API + '/state';
  var LOGIN_NEW_URL = API + '/login/new';
  var LOGIN_POLL_URL = API + '/login/poll';
  var POLL_INTERVAL = 2000;                      // 登录轮询间隔
  var LOGIN_TTL_MS = 5 * 60 * 1000;              // 登录码有效期（与服务端一致）
  var FLUSH_DELAY = 500;                         // 回写防抖
  // 跨域首屏"预热"标记：写在 URL 片段里（#bcards-prime=<revision>），reload 后立刻清掉。
  // 用它而不是 sessionStorage：隐私模式下 sessionStorage 可能直接被禁，那会变成无限 reload。
  var PRIME_HASH = 'bcards-prime';

  var FONT = '-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif';

  // ---- 运行时状态 -----------------------------------------------------------
  var revision = 0;        // 服务端存档版本（乐观锁）
  var loggedIn = false;    // 是否已拿到服务端存档（没拿到就绝不回写）
  var suppress = false;    // bridge 自己写 localStorage 时不要触发回写
  var pending = null;      // 待回写的存档文本
  var flushTimer = null;
  var inFlight = false;
  var hookInstalled = false;
  var booted = false;
  var loginWatchdog = null;
  var LAYER_ID = '__bcards_login_layer';
  var dot = null;
  var dotState = '';
  var rawSetItem = null;
  var layer = null;

  try {
    rawSetItem = window.Storage && window.Storage.prototype && window.Storage.prototype.setItem;
  } catch (e) {
    rawSetItem = null;
  }

  // ---- 小工具 ---------------------------------------------------------------

  function el(tag, css, text) {
    var node = document.createElement(tag);
    if (css) node.style.cssText = css;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function parse(text) {
    try {
      return JSON.parse(text || 'null');
    } catch (e) {
      return null;
    }
  }

  /** 同步请求（页面首屏必须"先拿到存档再让原版脚本启动"）。 */
  function syncRequest(method, url, body) {
    var xhr = new XMLHttpRequest();
    try {
      xhr.open(method, url, false);
      xhr.withCredentials = true;
      // 只有带请求体时才加 Content-Type：GET 保持"简单请求"，跨域时不会触发预检
      // （同步 XHR 没法完成预检，加上头反而必挂）。
      if (body !== undefined && body !== null) {
        xhr.setRequestHeader('Content-Type', 'application/json');
      }
      xhr.send(body === undefined ? null : body);
    } catch (e) {
      return { status: 0, data: null };
    }
    return { status: xhr.status, data: parse(xhr.responseText) };
  }

  /** 异步请求，统一返回 Promise<{status, data}>（网络失败 status = 0）。 */
  function request(method, url, body) {
    return new Promise(function (resolve) {
      var xhr = new XMLHttpRequest();
      var done = false;
      function finish(status, text) {
        if (done) return;
        done = true;
        resolve({ status: status, data: parse(text) });
      }
      try {
        xhr.open(method, url, true);
        xhr.withCredentials = true;   // 跨域也要带上 httpOnly cookie（服务端回 Allow-Credentials）
        if (body !== undefined && body !== null) {
          xhr.setRequestHeader('Content-Type', 'application/json');
        }
        xhr.onload = function () { finish(xhr.status, xhr.responseText); };
        xhr.onerror = function () { finish(0, ''); };
        xhr.ontimeout = function () { finish(0, ''); };
        xhr.send(body === undefined ? null : body);
      } catch (e) {
        finish(0, '');
      }
    });
  }

  /** 接口地址是否与当前页面不同源（Pages 部署：页面在 github.io，接口在插件域名）。 */
  function crossOrigin() {
    if (!API_BASE) return false;
    if (API_BASE.charAt(0) === '/' || API_BASE.indexOf('http') !== 0) return false;
    try {
      return API_BASE.indexOf(String(window.location.origin || '')) !== 0;
    } catch (e) {
      return true;   // 判断不出来就按跨域走更保守的路径
    }
  }

  /** 往页面里塞节点：body 还没解析出来时退到 documentElement（window.stop 场景）。 */
  function mount(node) {
    var target = document.body || document.documentElement;
    try {
      target.appendChild(node);
    } catch (e) {
      try { document.documentElement.appendChild(node); } catch (e2) { /* 放弃 */ }
    }
  }

  // ---- 去掉原版「说明」「存档数据」两个入口 -----------------------------------
  // 这两个按钮是原版 index.html 里写死的内联节点：
  //   #aboutButton（右上角 ⓘ，点开"关于/隐私政策"）、#dataButton（📄 存档数据：导出/导入/清除）。
  // 存档只有服务端一份，这两个入口对玩家没意义（导出/导入还可能造出第二份数据），
  // 所以这里只用 bridge 处理，7MB 的原版页面一个字都不改：
  //   1. 注入一条 CSS（display:none !important）先把 ⓘ / 📄 藏掉，首帧就不会闪出来；
  //   2. DOM 就绪后再把节点挪进一个隐藏容器：等价于 remove()，但节点还留在文档里，
  //      原版启动时调用的 paintAboutButton() / paintDataButton() 仍然 getElementById 得到它，
  //      不会因为 null 而抛错把整页脚本带崩。
  var HIDE_ID = '__bcards_hide_entries';
  var PARK_ID = '__bcards_parked_entries';
  var HIDE_CSS = '#aboutButton, #dataButton, #sharedDock .entry[data-entry="data"] { display: none !important; }';
  var HIDE_IDS = ['aboutButton', 'dataButton'];

  function injectHideStyle() {
    if (document.getElementById(HIDE_ID)) return;
    try {
      var node = document.createElement('style');
      node.id = HIDE_ID;
      node.appendChild(document.createTextNode(HIDE_CSS));
      (document.head || document.documentElement).appendChild(node);
    } catch (e) { /* 忽略：还有下面的节点挪移兜底 */ }
  }

  function parkEntries() {
    var park = document.getElementById(PARK_ID);
    for (var index = 0; index < HIDE_IDS.length; index++) {
      var node = document.getElementById(HIDE_IDS[index]);
      if (!node) continue;
      try {
        node.style.setProperty('display', 'none', 'important');
        node.setAttribute('aria-hidden', 'true');
      } catch (e) { /* 忽略 */ }
      if (!park) {
        park = el('div', 'display:none !important;');
        park.id = PARK_ID;
        park.setAttribute('aria-hidden', 'true');
        mount(park);
        if (!park.parentNode) park = null;   // 挂不上就只靠 CSS 隐藏
      }
      if (park && node.parentNode !== park) {
        try { park.appendChild(node); } catch (e2) { /* 忽略 */ }
      }
    }
  }

  function hideNativeEntries() {
    injectHideStyle();
    parkEntries();
    // 原版启动期会重绘这两个按钮、也可能重排 dock；隔几拍各兜一次（有限次数，不做常驻轮询）
    var delays = [0, 300, 1000, 2500];
    for (var index = 0; index < delays.length; index++) {
      setTimeout(function () {
        injectHideStyle();
        parkEntries();
      }, delays[index]);
    }
  }

  // ---- 跨域「预热」标记（URL 片段） -----------------------------------------

  function readPrime() {
    var raw = '';
    try {
      raw = String(window.location.hash || '');
    } catch (e) {
      return null;
    }
    var prefix = '#' + PRIME_HASH + '=';
    if (raw.indexOf(prefix) !== 0) return null;
    var revision = parseInt(decodeURIComponent(raw.slice(prefix.length)), 10);
    if (isNaN(revision) || revision < 0) return null;
    var text = null;
    try {
      text = window.localStorage.getItem(STORE_KEY);
    } catch (e2) {
      text = null;
    }
    if (!text) return null;        // 镜像没写成功就别装已登录
    return { revision: revision };
  }

  function writePrime(revisionValue) {
    try {
      window.location.hash = PRIME_HASH + '=' + encodeURIComponent(String(revisionValue || 0));
    } catch (e) { /* 忽略：worst case 多一次预热 */ }
  }

  function clearPrime() {
    try {
      var href = String(window.location.href || '');
      if (href.indexOf('#' + PRIME_HASH + '=') < 0) return;
      var clean = href.split('#')[0];
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, '', clean);
      } else {
        window.location.replace(clean);
      }
    } catch (e) { /* 忽略 */ }
  }

  // ---- 状态点 & 提示条 ------------------------------------------------------

  var DOT_COLORS = { ok: '#39d98a', busy: '#f5c542', fail: '#ef5350' };

  function setDot(state) {
    if (state === dotState && dot) return;
    dotState = state;
    if (!dot) {
      dot = el('div',
        'position:fixed;right:12px;bottom:12px;width:10px;height:10px;border-radius:50%;'
        + 'z-index:2147483100;pointer-events:none;visibility:visible;'
        + 'box-shadow:0 0 0 2px rgba(0,0,0,.45);transition:background .2s ease;');
      dot.title = '存档同步状态：绿=已同步 / 黄=同步中 / 红=离线或未登录';
      mount(dot);
    }
    dot.style.background = DOT_COLORS[state] || DOT_COLORS.fail;
  }

  function toast(text) {
    var node = el('div',
      'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483200;'
      + 'max-width:78%;padding:10px 16px;border-radius:10px;background:#1d1d2b;color:#f0eef7;'
      + 'border:1px solid #33334d;box-shadow:0 8px 30px rgba(0,0,0,.5);visibility:visible;'
      + 'font:14px/1.5 ' + FONT + ';', text);
    mount(node);
    setTimeout(function () {
      if (node.parentNode) node.parentNode.removeChild(node);
    }, 2000);
  }

  // ---- localStorage 镜像读写 -------------------------------------------------

  function writeLocalSave(save) {
    var text = typeof save === 'string' ? save : JSON.stringify(save);
    suppress = true;
    try {
      if (rawSetItem) rawSetItem.call(window.localStorage, STORE_KEY, text);
      else window.localStorage.setItem(STORE_KEY, text);
    } catch (e) {
      // 隐私模式禁用 localStorage：原版自己有"存储不可用"的兜底，这里静默
    }
    suppress = false;
  }

  // ---- 未登录：整页隐藏 + 登录浮层 -------------------------------------------

  function forceLayerVisible() {
    // 关键：opacity 会沿祖先链相乘，子元素的 opacity:1 救不了祖先的 opacity:0。
    // 原版页面启动时可能给 html/body 加 opacity:0（淡入加载态），
    // 表现就是"内容在、能长按选中复制，但看不见"。这里逐个复位。
    try {
      var html = document.documentElement;
      html.style.setProperty('visibility', 'hidden', 'important');
      html.style.setProperty('opacity', '1', 'important');
      html.style.setProperty('filter', 'none', 'important');
      html.style.setProperty('transform', 'none', 'important');
      html.style.setProperty('background', '#0f0f17', 'important');
      var body = document.body;
      if (body) {
        body.style.setProperty('visibility', 'hidden', 'important');
        body.style.setProperty('opacity', '1', 'important');
        body.style.setProperty('filter', 'none', 'important');
        body.style.setProperty('transform', 'none', 'important');
      }
    } catch (e) { /* 忽略 */ }
  }

  function freezePage() {
    // 原版脚本在 body 里、解析即运行，没法真正"拦"它，所以双保险：
    // 1) 整页 visibility:hidden（浮层自己再 visibility:visible）；
    // 2) window.stop() —— 多数浏览器会就此停止解析，body 里的游戏脚本根本不会执行。
    forceLayerVisible();
    try { if (window.stop) window.stop(); } catch (e2) { /* 忽略 */ }
  }

  function revealPage() {
    try { document.documentElement.style.visibility = ''; } catch (e) { /* 忽略 */ }
  }

  var LAYER_CSS = 'position:fixed;left:0;top:0;right:0;bottom:0;z-index:2147483000;'
    + 'display:flex;align-items:center;justify-content:center;padding:20px;box-sizing:border-box;'
    + 'background:rgba(7,7,13,.97);visibility:visible;-webkit-text-size-adjust:100%;'
    + 'font:15px/1.65 ' + FONT + ';color:#e8e6f0;';

  var CARD_CSS = 'width:100%;max-width:370px;background:#12121c;border:1px solid #2b2b40;'
    + 'border-radius:16px;padding:22px 20px;box-sizing:border-box;text-align:center;'
    + 'box-shadow:0 20px 60px rgba(0,0,0,.55);';

  var BTN_CSS = 'display:block;width:100%;margin-top:16px;padding:13px 16px;border:0;border-radius:10px;'
    + 'background:#5b8cff;color:#fff;font:600 16px/1 ' + FONT + ';cursor:pointer;'
    + '-webkit-appearance:none;appearance:none;';

  var CODE_CSS = 'margin:16px 0 6px;padding:12px 8px;border-radius:12px;background:#0b0b14;'
    + 'border:1px dashed #3a3a55;color:#9fe6c4;font:700 30px/1.2 ui-monospace,Menlo,Consolas,monospace;'
    + 'letter-spacing:6px;';

  var HINT_CSS = 'margin-top:6px;color:#a9a7bd;font-size:13px;word-break:break-all;';
  var MSG_CSS = 'margin-top:12px;color:#f5c542;font-size:13px;min-height:18px;';

  function showLoginLayer() {
    if (layer) {
      layer.style.display = 'flex';
      if (!layer.isConnected) {
        try { document.documentElement.appendChild(layer); } catch (e) { /* 忽略 */ }
      }
      return;
    }
    var card = el('div', CARD_CSS);
    card.appendChild(el('div', 'font:700 19px/1.4 ' + FONT + ';', '用 QQ 登录'));
    card.appendChild(el('div', 'margin-top:8px;color:#a9a7bd;font-size:13px;',
      '存档只存在服务端一份：登录后你在网页上玩的就是机器人这边的存档，换设备也不会丢。'));

    var codeNode = el('div', CODE_CSS, '••••••');
    codeNode.style.display = 'none';
    card.appendChild(codeNode);

    var hintNode = el('div', HINT_CSS, '');
    hintNode.style.display = 'none';
    card.appendChild(hintNode);

    var button = el('button', BTN_CSS, '获取登录码');
    button.type = 'button';
    card.appendChild(button);

    var msg = el('div', MSG_CSS, '');
    card.appendChild(msg);

    function setMsg(text, color) {
      msg.textContent = text || '';
      msg.style.color = color || '#f5c542';
    }

    function reset() {
      codeNode.style.display = 'none';
      hintNode.style.display = 'none';
      button.style.display = 'block';
      button.disabled = false;
      button.textContent = '获取登录码';
      setMsg('');
    }

    var pollTimer = null;

    function stopPolling() {
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
      }
    }

    function expired(text) {
      stopPolling();
      codeNode.style.display = 'none';
      hintNode.style.display = 'none';
      button.style.display = 'block';
      button.disabled = false;
      button.textContent = '重新获取';
      setMsg(text || '登录码已过期，请重新获取', '#ef5350');
    }

    function startPolling(code, expiresIn) {
      var seconds = Math.min(LOGIN_TTL_MS, (expiresIn || 300) * 1000);
      var deadline = Date.now() + seconds;
      codeNode.textContent = code;
      codeNode.style.display = 'block';
      hintNode.textContent = '在 QQ 里给机器人发：/登录 ' + code;
      hintNode.style.display = 'block';
      button.style.display = 'none';
      setMsg('等待 QQ 里确认…（' + Math.round(seconds / 1000) + ' 秒内有效）');

      function tick() {
        if (Date.now() > deadline) {
          expired('登录码已过期，请点「重新获取」');
          return;
        }
        request('POST', LOGIN_POLL_URL, JSON.stringify({ code: code })).then(function (result) {
          if (result.status === 200) {
            setMsg('登录成功，正在进入游戏…', '#39d98a');
            stopPolling();
            setTimeout(reloadAfterLogin, 200);
            return;
          }
          if (result.status === 410) {
            expired((result.data && result.data.error) || '登录码已失效，请重新获取');
            return;
          }
          // 202 = 还没在 QQ 里确认；其它状态（网络抖动）都继续等
          var left = Math.max(0, Math.round((deadline - Date.now()) / 1000));
          setMsg('等待 QQ 里确认…（还剩 ' + left + ' 秒）');
          pollTimer = setTimeout(tick, POLL_INTERVAL);
        });
      }

      pollTimer = setTimeout(tick, POLL_INTERVAL);
    }

    button.addEventListener('click', function () {
      button.disabled = true;
      button.textContent = '正在获取…';
      setMsg('');
      request('POST', LOGIN_NEW_URL).then(function (result) {
        if (result.status === 200 && result.data && result.data.code) {
          startPolling(result.data.code, result.data.expires_in);
        } else {
          button.disabled = false;
          button.textContent = '获取登录码';
          setMsg('获取登录码失败，请稍后重试', '#ef5350');
        }
      });
    });

    layer = el('div', LAYER_CSS);
    try {
      layer.id = LAYER_ID;
      // 原版页面在启动期可能给 html/body 设置 opacity:0、filter 或 transform（加载态），
      // 那样连浮层一起被"透明"掉，表现为纯白屏。这里逐项强制覆盖。
      layer.style.setProperty('visibility', 'visible', 'important');
      layer.style.setProperty('opacity', '1', 'important');
      layer.style.setProperty('filter', 'none', 'important');
      layer.style.setProperty('transform', 'none', 'important');
      layer.style.setProperty('display', 'flex', 'important');
    } catch (e) { /* 忽略 */ }
    layer.appendChild(card);
    mount(layer);
  }

  /** 离线 / 服务端异常：只给一句人话 + 重试，绝不带着"不确定的本地存档"开玩。 */
  function showNoticeLayer(title, text, buttonText) {
    if (layer) {
      layer.style.display = 'flex';
      return;
    }
    var card = el('div', CARD_CSS);
    card.appendChild(el('div', 'font:700 19px/1.4 ' + FONT + ';', title || '连不上服务器'));
    card.appendChild(el('div', 'margin-top:10px;color:#a9a7bd;font-size:13px;', text || ''));
    var retry = el('button', BTN_CSS, buttonText || '重试');
    retry.type = 'button';
    retry.addEventListener('click', function () { window.location.reload(); });
    card.appendChild(retry);
    layer = el('div', LAYER_CSS);
    layer.appendChild(card);
    mount(layer);
  }

  function requireLogin() {
    loggedIn = false;
    freezePage();
    showLoginLayer();
    setDot('fail');
    startLoginWatchdog();   // 原版脚本/DOM 重排可能把浮层顶掉，这里持续兜住
  }

  // ---- 跨域首屏：异步"预热" + reload -----------------------------------------
  // 同源的页面可以直接用同步 XHR 在 head 里把存档读回来（原版脚本还没开始跑）。
  // 跨域（GitHub Pages）时浏览器可能直接拦掉同步 XHR，退化成两段式：
  //   第一段：window.stop() 掐掉 body 解析（原版脚本不会启动读空档）→ 异步取存档
  //          → 写进 localStorage 镜像 → 带上 #bcards-prime=<revision> reload 一次；
  //   第二段：reload 后 localStorage 里已经是权威存档，原版脚本正常启动（见 boot）。
  // 代价是跨域首屏会多一次页面加载（第二次基本走浏览器缓存），换来的是数据不会写错。

  var BUSY_ID = '__bcards_busy_layer';

  function showBusyLayer(text) {
    var existing = document.getElementById(BUSY_ID);
    if (existing) {
      var label = existing.querySelector('[data-bcards-busy]');
      if (label) label.textContent = text || '正在同步存档…';
      existing.style.display = 'flex';
      return;
    }
    var card = el('div', CARD_CSS);
    var title = el('div', 'font:700 19px/1.4 ' + FONT + ';', text || '正在同步存档…');
    title.setAttribute('data-bcards-busy', '1');
    card.appendChild(title);
    card.appendChild(el('div', 'margin-top:10px;color:#a9a7bd;font-size:13px;',
      '存档只存在服务端一份，读完就开始（页面会自动刷新一次）。'));
    var node = el('div', LAYER_CSS);
    try {
      node.id = BUSY_ID;
      node.style.setProperty('visibility', 'visible', 'important');
      node.style.setProperty('opacity', '1', 'important');
      node.style.setProperty('display', 'flex', 'important');
    } catch (e) { /* 忽略 */ }
    node.appendChild(card);
    mount(node);
  }

  function dropBusyLayer() {
    var node = document.getElementById(BUSY_ID);
    if (node && node.parentNode) node.parentNode.removeChild(node);
  }

  /** 数据目录/服务器连不上时的那句话（顺带提示 Pages 部署最常见的两个坑）。 */
  function noticeHint() {
    var text = '存档只存在服务端一份，暂时拿不到就没法开始。请检查网络后点「重试」。';
    try {
      var host = String(window.location.hostname || '');
      if (!API_BASE && /(^|\.)github\.io$/.test(host)) {
        text += '（当前页面在 GitHub Pages 上：需要在 config.js 里把 BCARDS_API_BASE '
          + '填成插件的 https 域名，例如 https://bot.example.com）';
      } else if (crossOrigin()) {
        text += '（跨域部署：确认接口是 https、并且在插件配置 web.allowed_origins 里'
          + '写上了页面所在的源，例如 ' + String(window.location.origin || '') + '）';
      }
    } catch (e) { /* 忽略 */ }
    return text;
  }

  /** 跨域首屏第一段：冻住页面 → 异步取存档 → 写镜像 → reload。 */
  function primeRemote() {
    freezePage();
    setDot('fail');
    showBusyLayer('正在同步存档…');
    request('GET', STATE_URL).then(function (result) {
      if (result.status === 200 && result.data && result.data.save) {
        writeLocalSave(result.data.save);
        writePrime(typeof result.data.revision === 'number' ? result.data.revision : 0);
        window.location.reload();
        return;
      }
      if (result.status === 401) {
        dropBusyLayer();
        requireLogin();
        return;
      }
      dropBusyLayer();
      setDot('fail');
      showNoticeLayer('连不上服务器', noticeHint());
    });
  }

  /** 跨域首屏第二段：镜像已就位，直接进入已登录状态（原版脚本继续启动）。 */
  function startPrimed(marker) {
    revision = marker && typeof marker.revision === 'number' ? marker.revision : 0;
    loggedIn = true;
    clearPrime();          // 标记只用一次，后续 reload 重新走完整流程
    hookStorage();
    bindFlushEvents();
    setDot('ok');
  }

  /** 登录成功后的收尾：跨域先把存档写进镜像再 reload，避免第三次加载。 */
  function reloadAfterLogin() {
    if (!crossOrigin()) {
      window.location.reload();
      return;
    }
    request('GET', STATE_URL).then(function (result) {
      if (result.status === 200 && result.data && result.data.save) {
        writeLocalSave(result.data.save);
        writePrime(typeof result.data.revision === 'number' ? result.data.revision : 0);
      }
      window.location.reload();
    });
  }

  // ---- 登录浮层看门狗 ------------------------------------------------------
  // 只要还没登录成功，就保证「页面被隐藏 + 浮层在 DOM 里」。
  // 原版 index.html 的脚本在我们之后执行，可能改 body 内容或样式，导致浮层被移除；
  // 每 400ms 检查一次，成本可以忽略。
  function startLoginWatchdog() {
    if (loginWatchdog) return;
    loginWatchdog = setInterval(function () {
      if (loggedIn) {
        clearInterval(loginWatchdog);
        loginWatchdog = null;
        return;
      }
      forceLayerVisible();
      var layer = document.getElementById(LAYER_ID);
      if (!layer) {
        showLoginLayer();
        setDot('fail');
      }
    }, 400);
  }

  // ---- 同步：拦截原版 storeSave() -------------------------------------------

  function hookStorage() {
    if (hookInstalled) return;
    var proto = window.Storage && window.Storage.prototype;
    if (!proto || !proto.setItem) return;
    hookInstalled = true;
    var original = proto.setItem;
    // 只包装"原版写存档"这一种情况；other 键（语言偏好等）完全不碰
    proto.setItem = function (key, value) {
      var result = original.apply(this, arguments);
      try {
        if (key === STORE_KEY && !suppress && loggedIn && this === window.localStorage) {
          queueSync(String(value));
        }
      } catch (e) { /* 同步失败不能影响原版存档写入 */ }
      return result;
    };
  }

  function cancelTimer() {
    if (flushTimer) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
  }

  function scheduleFlush() {
    cancelTimer();
    flushTimer = setTimeout(function () {
      flushTimer = null;
      flush();
    }, FLUSH_DELAY);
  }

  function queueSync(text) {
    pending = text;
    setDot('busy');
    scheduleFlush();
  }

  function adoptServerSave(data) {
    if (data && data.save) {
      if (typeof data.revision === 'number') revision = data.revision;
      writeLocalSave(data.save);
    }
    pending = null;
    cancelTimer();
    setDot('busy');
    toast('网页和机器人同时改了存档，已采用较新的一份，正在刷新…');
    setTimeout(function () { window.location.reload(); }, 1400);
  }

  function flush() {
    if (!loggedIn || pending === null || inFlight) return;
    var text = pending;
    pending = null;
    var save = parse(text);
    if (!save) {
      setDot('fail');
      return;
    }
    cancelTimer();
    inFlight = true;
    request('POST', STATE_URL, JSON.stringify({ save: save, revision: revision }))
      .then(function (result) {
        inFlight = false;
        if (result.status === 200) {
          if (result.data && typeof result.data.revision === 'number') {
            revision = result.data.revision;
          }
          setDot(pending === null ? 'ok' : 'busy');
          if (pending !== null) scheduleFlush();   // 回写期间又存过一次，接着发
          return;
        }
        if (result.status === 409) {
          adoptServerSave(result.data || {});
          return;
        }
        if (result.status === 401) {
          requireLogin();
          return;
        }
        // 429（限频）/ 网络失败：内容放回待发队列，等下一次写入或页面隐藏时再补
        setDot('fail');
        if (pending === null) pending = text;
      });
  }

  /** 页面隐藏 / 关闭时强制 flush：优先 fetch keepalive，退化为同步 XHR。 */
  function flushNow() {
    if (!loggedIn || pending === null) return;
    var save = parse(pending);
    if (!save) return;
    var body = JSON.stringify({ save: save, revision: revision });
    pending = null;
    cancelTimer();
    try {
      if (window.fetch) {
        window.fetch(STATE_URL, {
          method: 'POST',
          credentials: 'include',
          keepalive: true,
          headers: { 'Content-Type': 'application/json' },
          body: body
        });
        return;
      }
    } catch (e) { /* 退化到同步 XHR */ }
    try { syncRequest('POST', STATE_URL, body); } catch (e2) { /* 放弃 */ }
  }

  function bindFlushEvents() {
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') flushNow();
    });
    window.addEventListener('pagehide', flushNow);
    window.addEventListener('beforeunload', flushNow);
  }

  // ---- 启动 ----------------------------------------------------------------

  function boot() {
    if (booted) return;
    booted = true;

    // 「说明」「存档数据」两个入口先藏掉（首帧就别让它闪出来）
    hideNativeEntries();

    // 跨域首屏第二段：上一轮已经把服务端存档写进 localStorage 镜像，直接开玩
    var primed = readPrime();
    if (primed) {
      startPrimed(primed);
      return;
    }

    var result = syncRequest('GET', STATE_URL);

    if (result.status === 200 && result.data && result.data.save) {
      // 已登录：先落镜像，再让原版脚本照常启动（顺序由注入点保证）
      revision = typeof result.data.revision === 'number' ? result.data.revision : 0;
      writeLocalSave(result.data.save);
      loggedIn = true;
      if (loginWatchdog) { clearInterval(loginWatchdog); loginWatchdog = null; }
      hookStorage();
      bindFlushEvents();
      setDot('ok');
      return;
    }

    if (result.status === 401) {
      requireLogin();
      return;
    }

    // 跨域页面上同步 XHR 可能被浏览器直接拦掉（status 0）：改用异步预热 + reload
    if (result.status === 0 && crossOrigin()) {
      primeRemote();
      return;
    }

    // 连不上服务器 / 服务端异常：没有权威存档就不允许开始玩（避免本地变成第二个数据源）
    freezePage();
    setDot('fail');
    showNoticeLayer('连不上服务器', noticeHint());
  }

  // 暴露一点诊断信息（不包含 token）
  window.__bcardsBridge = {
    version: '1.4.0-pages-cors',
    api: API,
    crossOrigin: crossOrigin(),
    state: function () { return { loggedIn: loggedIn, revision: revision, pending: pending !== null }; },
    flush: flush,
    hideEntries: hideNativeEntries
  };

  try {
    boot();
  } catch (error) {
    // 桥接脚本自己出问题也不能把原版网页变砖：先给用户一个可点的浮层，再记录到控制台
    try { requireLogin(); } catch (e2) { revealPage(); }
    try {
      if (window.console && window.console.error) {
        window.console.error('[bcards] bridge 启动失败', error);
      }
    } catch (e) { /* 忽略 */ }
  }
})();
