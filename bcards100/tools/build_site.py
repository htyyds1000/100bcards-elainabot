"""把原版 index.html 与 bridge.js 合成一份「内联版」页面。

用法：
    python3 tools/build_site.py /path/to/original/index.html [--out assets/web/index.html]

做的事（五段，全部幂等，重复跑结果一致）：

1. **构建期真删三个原版入口元素**（``#aboutButton`` / ``#dataButton`` /
   ``#marketButton``）：用 :func:`_remove_element` 按 ``id="…"`` 定位起始标签、
   配对同名标签找到结束位置，把整段（含子节点）从源码里**切掉**。
   这不是 CSS ``display:none``：页面里根本没有这些节点，开发者工具也翻不出来。
2. **把原版 JS 里对这三个 id 的引用一并删掉**（见 ``PATCHES``）：元素没了以后
   ``byId('aboutButton')`` 就是 ``null``，原来的 ``.addEventListener(…)`` /
   ``.classList.toggle(…)`` 会抛 TypeError 把整页脚本打断（表现为白屏）。
   这些引用点逐条都是**可安全移除**的死代码（只服务那三个按钮的绘制/绑定），
   所以直接删语句，而不是塞 ``||{addEventListener(){}}`` 之类的空桩——
   桩里仍然要写 id 字面量，而验收要求成品页面里 **这三个 id 出现 0 次**。
3. **整个市场视图 ``<section id="marketView">`` 一并删掉**，市场相关的 UI / 领取函数
   （``claimGoldPack`` / ``tickMarket`` / ``renderBaseOffer`` / ``renderMarket`` /
   ``showMarket``）与 ``[data-claim] / [data-base] / [data-free]`` 的点击领取分支
   **安全化**（保留函数名、函数体换成空桩；点击回调整条删掉）。
   原因：这些领取是**纯客户端**改 localStorage 再整份上传，后端 ``game/clamp.py``
   的记账钳制会把"服务端账本里没有的发放"直接削掉——玩家在网页上领到的包会被静默
   删掉，等于白领。``save['market']`` 字段本身仍由 ``marketState()`` 正常读写（后端还用）。
4. **把网页端市场节奏改成「每天 00:00 刷新」**（与后端 ``game/market.py`` 一致：
   按**本地时区**零点换货、免费基础包每天一次），连带把说明文案里的
   「每 15 分钟」改成「每天 00:00」。同样走 ``PATCHES``。
5. **网页端「分享」改成服务端动作**（S3）：原版点分享只在浏览器里 `giftSeal.encode()`
   出码 + 画图，存档一点不动（同一张卡能被无限复制出去）。现在点分享先调
   ``window.__bcardsShare(uid)`` → ``POST /api/ext/bcards100/web/share``：服务端在
   同一把锁里把卡移出图鉴、落库、出码，**成功才画分享图**；失败（``not_owned`` /
   ``auctioning`` / 断网）只弹提示、不画图。客户端不再自己算码，所以"分享=失去"
   绕不过去。分享成功后本机镜像同步删卡并重画图鉴（``renderBinder()``）。
   哨兵：`// bcards-share-server`。
6. **抽卡必须带租约**（S3）：在 ``createPending()`` 开头插一行钩子
   ``window.__bcardsLeaseArm()`` —— bridge 向服务端领一个随机数 seed，把
   ``Math.random`` / ``crypto.getRandomValues`` 换成 ``mulberry32(seed)``，服务端用
   同一个 seed 回放这一包来结算；领不到 seed 就不让开这一包（开了服务端也不认）。
   哨兵：`// bcards-draw-lease`。
7. 在 ``</head>`` 之前插入 ``<script src="config.js"></script>``（**外链、不内联**：
   它是唯一需要按部署环境改的文件，改它不该逼你重新合成 7MB 页面）与
   bridge.js 的内容（``<script>…</script>``，内联，不产生额外请求）。

两段的顺序固定为 config.js 在前、bridge 在后（bridge 靠 ``window.BCARDS_API_BASE``
判断自己是同源部署还是 GitHub Pages 那种跨域部署）。

**幂等但不僵化**：已经合成过的话，会拿页面里那段内联脚本跟当前 ``bridge.js``
比对——内容一样、整页字节也一样就跳过写入，改动过就**就地替换**。

**构建期自检**（宁可构建失败，也不要发布一页白屏）：
* 成品页面里 ``aboutButton`` / ``dataButton`` / ``marketButton`` 必须出现 0 次，
  且不允许残留 ``byId('…').xxx`` 这种会立刻抛错的裸解引用；
* 市场残留必须为 0：``id="marketView"``、``byId('marketGrid'/'marketFree'/…)``、
  ``data-claim`` / ``data-base`` / ``data-free`` 一个都不许剩，``claimGoldPack`` 只许剩
  那个空桩；
* 分享必须走服务端：哨兵 `// bcards-share-server` 在、``window.__bcardsShare`` 被调用、
  页面里**不再**出现 ``giftSeal.encode(viewed.id,viewed.age``；抽卡必须带租约：哨兵
  `// bcards-draw-lease` 在、``__bcardsLeaseArm()`` 被调用；
* 每段内联 ``<script>`` 都用 ``node --check`` 过一遍语法（有 node 才检查）。

之后 ``/bcards/`` 直接返回这份文件即可，服务端不再做字符串注入。
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: 内联桥接脚本的标记（也是"已经合成过"的判断依据）
MARK = '<!-- bcards:inline-bridge -->'
#: 外链 config.js 的标记（单独判断，便于只补 config.js 而不重建 bridge）
CONFIG_MARK = '<!-- bcards:config-js -->'
CONFIG_TAG = '<script src="config.js"></script>'

#: 构建期**真删**的原版入口元素 id（说明 / 存档数据 / 市场）。
#: 删干净以后成品页面里这三个字符串必须一次都不出现（见 :func:`_audit_build`）。
DELETE_IDS = ('aboutButton', 'dataButton', 'marketButton')

#: 起始标签匹配（``<button …>`` / ``<div …>`` 都吃）
_OPEN_TAG = re.compile(r'<([a-zA-Z][\w:.-]*)([^>]*)>')


# ============================================================ 需求 1：按 id 删元素


def _find_element(html: str, elem_id: str):
    """按 ``id="elem_id"`` 定位一个元素，返回 ``(start, end, tag)``；找不到返回 ``None``。

    只认**属性**写法（``id="x"`` / ``id='x'``），所以 ``byId('x')`` 这种 JS 引用
    不会被误当成元素。找到起始标签后按同名标签做嵌套配对，所以
    ``<div id="x"><div>…</div></div>`` 也能整段圈出来。
    """
    attr = re.compile(r'id\s*=\s*["\']' + re.escape(elem_id) + r'["\']')
    for match in attr.finditer(html):
        left = html.rfind('<', 0, match.start())
        if left < 0:
            continue
        open_tag = _OPEN_TAG.match(html, left)
        if open_tag is None:          # id 不在起始标签里（比如写在文本/注释里）
            continue
        tag = open_tag.group(1).lower()
        if open_tag.group(2).rstrip().endswith('/'):        # <img … /> 这类自闭合
            return left, open_tag.end(), tag

        pair = re.compile(r'<(/?)' + re.escape(tag) + r'\b', re.IGNORECASE)
        depth, pos = 1, open_tag.end()
        while True:
            found = pair.search(html, pos)
            if found is None:
                return None            # 标签没闭合：交给调用方报错，绝不做半截删除
            close = html.find('>', found.end())
            if close < 0:
                return None
            if found.group(1) == '/':
                depth -= 1
                if depth == 0:
                    return left, close + 1, tag
                pos = found.end()
            else:
                if html[close - 1] != '/':                      # 不是自闭合才加深
                    depth += 1
                pos = close + 1


def _remove_element(html: str, elem_id: str):
    """删掉整个元素（含内部子节点）。返回 ``(新 html, tag)``；本来就没有返回 ``None``。

    幂等：元素已经删掉的话这里返回 ``None``，调用方跳过即可。
    """
    span = _find_element(html, elem_id)
    if span is None:
        return None
    start, end, tag = span
    return html[:start] + html[end:], tag


# ============================================================ 需求 1/2：构建期补丁
#
# 每条补丁 = (为什么打这条补丁, 原版里的原文, 替换成什么)。
# 原文必须**逐字节**等于原版 index.html 里的片段（7MB 文件不敢手改，所以只能精确匹配）。
# 幂等：原文找不到但替换后的文本已经在页面里 → 视为"已经打过"，跳过。

# ------------------------------------------------------------ 网页端「分享」= 转移
#
# 原版分享动作（`// ---- share ----` 那一段，只有 1 个入口）：
#   shareButton 的 click → giftSeal.encode() 出码 → giftPicture() 出图 → openDialog('分享', …)
#   → trophyBump('shares')。**全程不改 save**，所以分享完卡还在图鉴里。
# 这里在码/图都已经交给用户之后（openDialog 已经把码显示出来了），把这张卡从存档里移出：
# 语义与 QQ 端 `/分享`（game/api.py::share_card）一致 —— 分享就是送出。
#
# 拍卖校验**不在网页端做**：网页拿不到拍卖状态，服务端那侧已经有这条拒绝
# （game/api.py 的 reason='auctioning'）。原版对"领取来的卡"（save.gifted）本来
# 就禁止分享，那条逻辑原样保留。

#: 注入标记（哨兵）：成品页面里必须出现，构建自检会查它。
#: 发布验收：``curl … | grep -c 'bcards-share-server'`` 必须 > 0。
SHARE_TRANSFER_MARK = '// bcards-share-server'
#: 抽卡租约钩子的哨兵：``createPending()`` 开头必须先领 seed（见 bridge.js 的 __bcardsLeaseArm）。
DRAW_LEASE_MARK = '// bcards-draw-lease'

#: 分享对话框 / 分享按钮上必须出现的警告文案（自检查它）。
SHARE_WARNING = '会从你的图鉴移出'

#: 注入原版脚本作用域的"分享 = 服务端动作"辅助函数（整段插在 ``// ---- share ----`` 里面，
#: 与 ``const shareButton=byId('shareButton');`` 同一作用域，因此能拿到原版的 save / storeSave /
#: personKey / viewed / showBinder / renderBinder / giftPicture / openDialog / sharePicture）。
SHARE_SERVER_JS = """\
/* bcards-share-server：网页端「分享」改为**服务端执行**（与 QQ 端 /分享、game/api.py::share_card 同一条路径）。

   原版分享只在浏览器里 giftSeal.encode() 出一个礼物码、把卡画成图片，存档一个字节都不动 ——
   所以同一张卡能被无限复制出去，"分享=失去"只是一句文案（改 localStorage / 直接调接口就没有失去）。

   现在：点分享 → window.__bcardsShare(uid) → POST /api/ext/bcards100/web/share →
   服务端**在同一把锁里**把这张卡移出图鉴、落库、出码，成功才把码交回来。
   失败（not_owned 图鉴里没有 / auctioning 正在拍卖 / 断网 / 登录失效）只弹提示，**不画图、不出码**。
   分享成功后服务端已经删卡了，本机镜像同步删掉这张卡并重画图鉴（只是让界面一致，不是"授权"）。 */
function bcardsShareFailText(result){
  const reason=(result&&result.reason)||'';
  if(reason==='not_owned')return '你的图鉴里没有这张卡（可能已经分享出去或卖掉了）';
  if(reason==='auctioning')return '这张卡正在拍卖中，等拍卖结束（或流拍）后再分享';
  if(reason==='unauthorized'||reason==='no_token')return '登录已失效：回 QQ 私聊再发一次 /登录，用新链接打开';
  if(reason==='too-fast')return '操作太频繁了，稍后再试';
  if(reason==='disabled')return '插件已关闭，网页端暂不可用';
  if(result&&result.error)return String(result.error);
  return '分享失败，请稍后再试';
}
/* 本机镜像同步删卡：服务端**已经**删了，这里只是让界面立刻一致（不改也不会让卡"复活"）。 */
function bcardsDropCardLocally(key){
  try{
    if(!key||typeof save==='undefined'||!save||!Array.isArray(save.keys))return;
    const at=save.keys.indexOf(key);
    if(at>=0)save.keys.splice(at,1);
    for(const bag of [save.cardWishes,save.nameOverrides,save.pastLives]){
      if(bag&&Object.prototype.hasOwnProperty.call(bag,key))delete bag[key];
    }
    if(Array.isArray(save.favorites)){
      const starred=save.favorites.indexOf(key);
      if(starred>=0)save.favorites.splice(starred,1);
    }
    if(typeof storeSave==='function')storeSave();
    if(typeof viewed!=='undefined'&&viewed&&personKey(viewed)===key)viewed=null;
    if(typeof showBinder==='function')showBinder();
    else if(typeof renderBinder==='function')renderBinder();   // 服务端已删卡：图鉴必须立刻重画
  }catch(e){}
}
/* 服务端出码成功之后才画分享图 + 弹对话框（码一律用服务端返回的那个，不再在浏览器里算）。 */
function bcardsShowShareDialog(key,code,who){
  let picture=null;
  try{
    picture=giftPicture(who||viewed,code,(who&&who.name)||byId('personName').textContent);
    sharePicture=picture;
  }catch(e){ picture=null; }
  const image=picture?`<img class="share-picture" alt="" src="${picture.toDataURL('image/png')}">`:'';
  openDialog('分享',`<p class="share-sub">让其他人也拥有这张卡！</p>${image}<p class="share-code">${code}</p><div class="share-actions"><button type="button" class="claim" data-share="save">保存图片</button><button type="button" class="claim" data-share="copy" data-code="${code}">复制代码</button></div><p class="share-note">⚠️ 分享后这张卡会从你的图鉴移出，对方领取后归他所有（请先保存图片或复制上面的分享代码）</p>`);
  try{if(typeof trophyBump==='function')trophyBump('shares');}catch(e){}
  bcardsDropCardLocally(key);
}
"""

PATCHES = [
    # ---------------- 需求 1：删掉三个入口以后，页面 JS 里不能再碰它们 ----------------
    (
        '说明按钮的绘制函数：元素已删，byId() 返回 null，原来的 button.innerHTML 会抛 TypeError',
        "const paintAboutButton=()=>{\n"
        "  const button=byId('aboutButton');\n"
        "  button.innerHTML=icon('info');\n"
        "  button.setAttribute('aria-label',tr('关于'));\n"
        "};\n"
        "Object.assign(I18N.en.words,{'关于':'About','隐私政策':'Privacy policy','联系':'Contact'});\n"
        "document.addEventListener('langchange',paintLangButton);\n"
        "document.addEventListener('langchange',paintAboutButton);\n",
        "/* 说明入口已在本构建中删除：元素不在页面里，绘制函数与 langchange 监听一并删掉。 */\n"
        "Object.assign(I18N.en.words,{'关于':'About','隐私政策':'Privacy policy','联系':'Contact'});\n"
        "document.addEventListener('langchange',paintLangButton);\n",
    ),
    (
        '说明按钮的点击绑定：元素已删，byId().addEventListener 会抛 TypeError',
        "byId('aboutButton').addEventListener('click',()=>{\n"
        "  sfx('nav');\n"
        "  showAbout();\n"
        "});\n",
        "/* 说明入口的点击绑定随入口一起删除（showAbout 仍保留，需要时可复用）。 */\n",
    ),
    (
        '说明按钮的初始化绘制调用：函数已删，剩下这行裸调用会抛 ReferenceError（整页脚本中断 = 白屏）',
        "});\npaintAboutButton();\n"
        "// the title keeps clear of the language button in long-word languages\n",
        "});\n/* 说明入口的初始化绘制随入口一起删除。 */\n"
        "// the title keeps clear of the language button in long-word languages\n",
    ),
    (
        '存档数据按钮的绘制函数：元素已删，内部 button.innerHTML 会抛 TypeError',
        "const paintDataButton=()=>{const button=byId('dataButton');button.innerHTML=icon('file');"
        "button.setAttribute('aria-label',TXT('存档数据','Save data'));};\n"
        "document.addEventListener('langchange',paintDataButton);\n",
        "/* 存档数据入口已在本构建中删除：元素不在页面里，绘制函数与 langchange 监听一并删掉。 */\n",
    ),
    (
        '存档数据按钮的点击绑定 + 初始化调用：元素已删，byId().addEventListener 与 paintDataButton() 都会抛错',
        "byId('dataButton').addEventListener('click',()=>{sfx('nav');openData();});\n"
        "paintDataButton();\n",
        "/* 存档数据入口的点击绑定随入口一起删除（openData 仍保留，需要时可复用）。 */\n",
    ),
    (
        '底部导航的 tab 表：市场按钮已删，updateSharedDock 会对着 null 调 classList.toggle',
        "const tabIds={home:'homeButton',binder:'binderButton',trophy:'trophyButton',market:'marketButton'};",
        "const tabIds={home:'homeButton',binder:'binderButton',trophy:'trophyButton'};",
    ),
    (
        '兜底：万一 tab 表里还有本构建删掉的入口，不要让它把整页弄崩',
        "  for(const [key,id] of Object.entries(tabIds)){\n"
        "    const button=byId(id),active=key===target;\n"
        "    button.classList.toggle('selected',active);\n",
        "  for(const [key,id] of Object.entries(tabIds)){\n"
        "    const button=byId(id),active=key===target;\n"
        "    if(!button)continue; // 入口可能已从本构建中删除\n"
        "    button.classList.toggle('selected',active);\n",
    ),
    (
        '市场视图已删：views 里若还留着 market:byId(\'marketView\')=null，每次 show() 切屏都会'
        '对着 null 写 .hidden → TypeError → 白屏',
        "const views={home:byId('homeView'),result:byId('resultView'),binder:byId('binderView'),"
        "market:byId('marketView'),trophy:byId('trophyView')};",
        "const views={home:byId('homeView'),result:byId('resultView'),binder:byId('binderView'),"
        "trophy:byId('trophyView')};",
    ),
    (
        '市场角标：原来靠市场按钮上的 .entry-badge，按钮已删 → button.querySelector 会抛 TypeError；'
        '保留 marketState()（跨天时它负责换货并 storeSave）',
        "function updateMarketDot(){\n"
        "  const m=marketState(),free=(goldTaken(m)?0:1)+(baseLeft(m)?0:1)+m.offers.length-m.claimed.length,"
        "button=byId('marketButton');\n"
        "  let badge=button.querySelector('.entry-badge');\n"
        "  if(!badge){badge=document.createElement('i');badge.className='entry-badge';"
        "button.querySelector('.entry-icon').appendChild(badge);}\n"
        "  badge.textContent=free;badge.hidden=!free;button.classList.toggle('nudge',free>0);\n"
        "}\n",
        "function updateMarketDot(){\n"
        "  // 市场入口已在本构建中删除：这里只保留\"读一次市场状态\"（跨天会顺便换货并 storeSave）。\n"
        "  marketState();\n"
        "}\n",
    ),
    (
        '市场按钮的点击绑定：元素已删，byId().addEventListener 会抛 TypeError；'
        '商店入口改由 bridge 自绘导航指向 shop.html',
        "byId('marketButton').addEventListener('click',showMarket);\n",
        "/* 市场入口已在本构建中删除：showMarket 仍保留，但不再有按钮绑定（商店走 shop.html）。 */\n",
    ),
    (
        '导航显隐：市场按钮的"2 级解锁"格子已随元素删除，列数固定为 3（主页/图鉴/奖杯）',
        "  const shown=[['marketButton',2],['giftButton',3]].map(([id,need])=>{const el=byId(id),"
        "open=levelShown.lv>=need;if(el.hidden===open){changed=true;"
        "if(open&&renderDock.ready)el.classList.add('unlock');el.hidden=!open;}return open;});\n"
        "  if(changed){document.querySelector('.home-entries').style.gridTemplateColumns="
        "`repeat(${3+Number(shown[0])},1fr)`;renderDock.ready=true;\n",
        "  const shown=[['giftButton',3]].map(([id,need])=>{const el=byId(id),"
        "open=levelShown.lv>=need;if(!el)return open;if(el.hidden===open){changed=true;"
        "if(open&&renderDock.ready)el.classList.add('unlock');el.hidden=!open;}return open;});\n"
        "  if(changed){document.querySelector('.home-entries').style.gridTemplateColumns="
        "'repeat(3,1fr)';renderDock.ready=true;\n",
    ),
    (
        '静态 CSS 里的导航默认列数：原版是 4 列（含市场），删掉市场后剩 3 个入口',
        '.home-entries{grid-template-columns:repeat(4,1fr)}',
        '.home-entries{grid-template-columns:repeat(3,1fr)}',
    ),
    # ---------------- 需求 2：市场改成「每天 00:00 刷新」（与 game/market.py 一致） ----------------
    (
        '货架节奏：15 分钟一批 → 本地日历一天一批；slot 键与后端同为 daily#YYYY-MM-DD，'
        '否则网页和后端会各自换货、互相把对方的报价冲掉',
        "/* ---------- market: the shelf resets on each quarter hour ---------- */\n"
        "const dayKey=(d=new Date())=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-"
        "${String(d.getDate()).padStart(2,'0')}`;\n"
        "const SHELF_INTERVAL=15*60*1000;\n"
        "const shelfSlot=now=>Math.floor(now/SHELF_INTERVAL);\n"
        "const slotKey=now=>'15m#'+shelfSlot(now);\n",
        "/* ---------- market: the shelf resets at local 00:00 once a day ---------- */\n"
        "const dayKey=(d=new Date())=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-"
        "${String(d.getDate()).padStart(2,'0')}`;\n"
        "// 一天一批货：00:00（本地时区）换货，和后端 game/market.py 的规则一致。\n"
        "const SHELF_INTERVAL=24*60*60*1000;\n"
        "// 今天 00:00（本地）的毫秒时间戳。不能用 now-now%86400000：那是 UTC 零点。\n"
        "const localMidnight=now=>{const d=new Date(now);d.setHours(0,0,0,0);return d.getTime();};\n"
        "// 明天 00:00（本地）的毫秒时间戳。setDate(+1) 跨夏令时也算得准，和后端 next_midnight 同义。\n"
        "const nextMidnight=now=>{const d=new Date(now);d.setHours(0,0,0,0);"
        "d.setDate(d.getDate()+1);return d.getTime();};\n"
        "const shelfSlot=now=>Math.floor(localMidnight(now)/SHELF_INTERVAL);\n"
        "// slot 键 = 本地日期，与后端 slot_key() 的 'daily#YYYY-MM-DD' 完全一致。\n"
        "const slotKey=now=>'daily#'+dayKey(new Date(now));\n",
    ),
    (
        '免费基础包：5 分钟冷却 → 每天一次（今天领过就等明天 00:00），与后端 base_left() 一致',
        "// five basic packs, taken again five minutes after each claim\n"
        "const BASE_GIFT='base:1',BASE_GIFT_N=5,BASE_CD=5*60*1000;\n"
        "const baseLeft=m=>Math.max(0,(m.baseAt??0)+BASE_CD-Date.now());\n",
        "// 一天一次的五连基础包：本地 00:00 重置（同后端的 base_claimed_today/base_left）。\n"
        "const BASE_GIFT='base:1',BASE_GIFT_N=5,BASE_CD=24*60*60*1000;\n"
        "// 今天没领过 → 0（现在就能领）；今天领过 → 距离明天 00:00 的毫秒数。\n"
        "const baseLeft=m=>{const at=Number(m.baseAt??0);\n"
        "  if(!(at>0)||dayKey(new Date(at))!==dayKey(new Date()))return 0;\n"
        "  const now=Date.now();return Math.max(0,nextMidnight(now)-now);};\n",
    ),
    # 注：原版 tickMarket() 里那句 `shelfEnd=(shelfSlot(now)+1)*SHELF_INTERVAL`（货架倒计时的终点）
    # 这轮随 tickMarket() 整个函数被安全化成空桩了，不需要再改它——每日零点的规则仍然活在
    # slotKey()/nextMidnight() 里（marketState() 换货就靠它们，和后端 slot_key() 一致）。
    (
        '市场视图的秒级心跳变量：showMarket() 已安全化成空桩，唯一的读写点没了，变量一起删',
        "let marketTimer=0;\n",
        "/* 市场视图已删：秒级心跳变量不再需要。 */\n",
    ),
    (
        '说明文案（中文）：市场每 15 分钟换一批货 → 每天 00:00 换一批货',
        "      '市场每 15 分钟换一批货，礼物每天可以领 3 份。',\n",
        "      '市场每天 00:00 换一批货（每天一次），礼物每天可以领 3 份。',\n",
    ),
    (
        '说明文案（英文）：同上',
        "      'The market restocks every fifteen minutes, and gifts are limited to three a day.',\n",
        "      'The market restocks once a day at 00:00, and gifts are limited to three a day.',\n",
    ),
    # ---------------- 需求 3：网页端「分享」= 服务端动作（服务端删卡 + 出码） ----------------
    (
        '分享按钮上加一句警告（title 提示）：按钮里的 <span>分享</span> 由原版脚本'
        "用 innerHTML 重绘，title 写在元素属性上不受影响",
        '<div class="share-row" id="shareRow" hidden><button type="button" class="share-button" '
        'id="shareButton"></button></div>',
        '<div class="share-row" id="shareRow" hidden><button type="button" class="share-button" '
        'id="shareButton" title="⚠️ 分享后这张卡会从你的图鉴移出，对方领取后归他所有"></button></div>',
    ),
    (
        '在分享动作所在的作用域里注入辅助函数（原版全局量 save / storeSave / personKey / viewed / '
        'showBinder / giftPicture / openDialog 都在同一段脚本里）；哨兵 ' + SHARE_TRANSFER_MARK,
        "// ---- share ----\n"
        "const shareButton=byId('shareButton');\n",
        "// ---- share ----\n"
        + SHARE_SERVER_JS +
        "const shareButton=byId('shareButton');\n",
    ),
    (
        '分享动作改成**先调服务端**（window.__bcardsShare → POST /web/share）：服务端删卡 + 出码，'
        '成功才画分享图；失败（not_owned / auctioning / 断网）只弹提示、不画图。'
        '客户端不再自己 giftSeal.encode()，所以"分享=失去"绕不过去。哨兵 ' + SHARE_TRANSFER_MARK,
        "  const code=giftSeal.encode(viewed.id,viewed.age,save.cardWishes[key]??0);\n"
        "  sharePicture=giftPicture(viewed,code,byId('personName').textContent);\n"
        "  openDialog('分享',`<p class=\"share-sub\">让其他人也拥有这张卡！</p><img class=\"share-picture\" "
        "alt=\"\" src=\"${sharePicture.toDataURL('image/png')}\"><p class=\"share-code\">${code}</p>"
        "<div class=\"share-actions\"><button type=\"button\" class=\"claim\" data-share=\"save\">"
        "保存图片</button><button type=\"button\" class=\"claim\" data-share=\"copy\" data-code=\"${code}\">"
        "复制代码</button></div><p class=\"share-note\">分享不会使你失去这张卡，其他人可以通过首页的礼物入口领取</p>`);\n"
        "  trophyBump('shares');\n",
        "  const serverShare=window.__bcardsShare; " + SHARE_TRANSFER_MARK + "：分享交给服务端执行（删卡 + 出码）\n"
        "  if(typeof serverShare!=='function'){openDialog('分享','<p>分享需要联网：请用 QQ 里那条链接打开本页</p>');return;}\n"
        "  const who=viewed;\n"
        "  Promise.resolve(serverShare(key)).then(function(result){\n"
        "    if(!result||!result.ok||!result.code){openDialog('分享','<p>'+bcardsShareFailText(result)+'</p>');return;}\n"
        "    bcardsShowShareDialog(key,String(result.code),who);\n"
        "  }).catch(function(){openDialog('分享','<p>分享失败：网络不稳，请稍后再试</p>');});\n",
    ),
    # ---------------- 需求 2：抽卡必须带租约（开包前先领 seed） ----------------
    (
        '开包入口 createPending() 开头先向服务端领抽卡租约（bridge 的 __bcardsLeaseArm）：拿到 seed 才'
        '把 Math.random / crypto.getRandomValues 换成确定性流，服务端据此回放结算；领不到就不开这一包 '
        '（没有 seed 的那一次服务端不认，开了也白开）。哨兵 ' + DRAW_LEASE_MARK,
        "function createPending(){\n"
        "  if(pending&&(save.pending?.pack??'base:1')!==save.currentPack)parkPending();\n"
        "  if(pending)return;\n",
        "function createPending(){\n"
        "  if(pending&&(save.pending?.pack??'base:1')!==save.currentPack)parkPending();\n"
        "  if(pending)return;\n"
        "  if(window.__bcardsLeaseArm&&window.__bcardsLeaseArm()===false)return; " + DRAW_LEASE_MARK + "：开包前必须领到抽卡凭证\n",
    ),
]


def _apply_patches(html: str):
    """逐条打补丁。返回 ``(新 html, 已应用条数, 错误信息或 None)``。"""
    applied = 0
    for reason, old, new in PATCHES:
        count = html.count(old)
        if count == 0:
            if new in html:            # 已经打过（幂等重跑）
                continue
            return html, applied, f'找不到要替换的原文，补丁无法生效：{reason}'
        if count > 1:
            return html, applied, f'原文出现了 {count} 次，替换会有歧义：{reason}'
        html = html.replace(old, new, 1)
        applied += 1
    return html, applied, None


# ============================================================ 整段删掉的非入口元素
#
# 市场视图容器 ``<section id="marketView">…</section>``：和三个按钮一样用
# :func:`_remove_element` 按 id 配对闭合标签整段切掉（含 marketFree / marketBar /
# marketGrid 等子节点），页面里连"市场"这一屏都不存在了。

#: 额外要整段删掉的元素 id（市场视图）
DELETE_VIEW_IDS = ('marketView',)

# ============================================================ 市场 UI / 领取逻辑「安全化」
#
# 为什么不是"整段删函数体"的随便手术：这些函数被原版代码多处调用（`show()` 刷新、
# `langchange` 重绘、60 秒心跳、点击回调），把名字删掉就会变成 ReferenceError → 白屏。
# 所以**保留函数名、只把函数体换成最小桩**：任何残留调用都变成一次无害的 no-op。
#
# 圈定方式：从行首的 `function NAME(` 起，到其后**第一个行首的 `}`**（原版风格：函数闭合括号
# 独占一行、不缩进）。圈完立刻用三道校验证明没圈错——片段里只能有 1 个顶层 `function`、
# 必须以 `\n}` 结尾、必须含有原函数体独有的指纹片段；任何一项不符就让构建失败，
# 宁可不发版也不发一页白屏。最后整页每段 `<script>` 还要过 `node --check`。

#: (为什么, 函数名, 桩, 指纹片段们)
NEUTRALIZE_FUNCTIONS = [
    (
        '免费黄金包领取：纯客户端加包 → 上传后被后端 clamp 削掉（等于白领），而且视图已删',
        'claimGoldPack',
        "function claimGoldPack(){/* 已删除：市场视图没了，且纯客户端发放的包会被后端 clamp 削掉 */}",
        ('MARKET_FREE', 'goldClaimLevel'),
    ),
    (
        '货架/基础包倒计时：视图已删，原来的 byId(\'marketGrid\') 是 null',
        'tickMarket',
        "function tickMarket(){/* 已删除：没有市场视图需要倒计时 */}",
        ("byId('marketGrid')", 'shelfEnd'),
    ),
    (
        '基础包免费领取卡片渲染：视图已删，原来的 byId(\'marketFree\') 是 null',
        'renderBaseOffer',
        "function renderBaseOffer(){/* 已删除：没有市场视图可渲染 */}",
        ("byId('baseOffer')", "byId('marketFree')"),
    ),
    (
        '市场整屏渲染（含 data-claim / data-free 的领取按钮模板）：视图已删，byId() 全变 null',
        'renderMarket',
        "function renderMarket(){/* 已删除：市场视图与领取按钮都不在页面里了 */}",
        ("byId('marketFree')", 'data-claim', 'grid.innerHTML'),
    ),
    (
        '打开市场：视图已删（show(\'market\') 会找不到 marketView），入口也早已删除',
        'showMarket',
        "function showMarket(){/* 已删除：市场视图与入口都不在页面里了 */}",
        ("screen==='market'", 'renderMarket()'),
    ),
]

#: (为什么, 起点正则, 结束标记, 替换成什么, 指纹片段们)
DROP_STATEMENTS = [
    (
        '市场视图的整段点击领取逻辑（[data-claim] / [data-base] / [data-free] 三个领取入口）：'
        "视图已删，byId('marketView') 是 null，这条 addEventListener 在启动时就会抛 TypeError",
        r"^byId\('marketView'\)\.addEventListener\('click',",
        '\n});',
        '/* 市场视图的点击领取分支随视图一起删除。 */',
        ('data-claim', 'data-base', 'data-free'),
    ),
]


def _replace_region(html: str, start_pattern: str, end_marker: str, replacement: str,
                    fingerprints, reason: str, validator=None):
    """圈定「起点正则 → 其后第一个 end_marker」这段代码，整段换成 ``replacement``。

    返回 ``(新 html, 错误信息)``。幂等：``replacement`` 已经在页面里就跳过。
    三道保险：找不到起点/终点报错；指纹片段不全报错（说明圈错了位置）；
    可选 ``validator(segment)`` 再补一道（比如"只能有一个顶层 function"）。
    """
    if replacement in html:
        return html, None
    found = re.search(start_pattern, html, re.M)
    if found is None:
        return None, f'找不到要处理的代码位置（{reason}）'
    end = html.find(end_marker, found.end())
    if end < 0:
        return None, f'找不到 {end_marker!r} 结束标记，拒绝半截删除（{reason}）'
    segment = html[found.start():end + len(end_marker)]
    missing = [item for item in fingerprints if item not in segment]
    if missing:
        return None, f'圈出来的代码缺指纹 {missing}，不敢替换（{reason}）'
    if validator is not None:
        problem = validator(segment)
        if problem:
            return None, f'{problem}（{reason}）'
    return html[:found.start()] + replacement + html[end + len(end_marker):], None


def _stub_function(html: str, name: str, stub: str, fingerprints, reason: str):
    """把一个顶层 ``function NAME(...){…}`` 的函数体换成 ``stub``（函数名保留）。"""

    def only_one_function(segment: str):
        if not segment.endswith('\n}'):
            return '片段不是以行首 } 结尾，可能圈歪了'
        if len(re.findall(r'^function\s', segment, re.M)) != 1:
            return '片段里不止一个顶层 function，圈过界了'
        return None

    return _replace_region(html, r'^function\s+' + re.escape(name) + r'\s*\(',
                           '\n}', stub, fingerprints, reason, only_one_function)


def _neutralize_market(html: str):
    """删市场视图、把市场 UI/领取函数安全化。返回 ``(新 html, 已处理条数, 错误信息)``。"""
    done = 0
    for reason, name, stub, fingerprints in NEUTRALIZE_FUNCTIONS:
        new_html, error = _stub_function(html, name, stub, fingerprints, reason)
        if error:
            return html, done, error
        if new_html is not html:
            done += 1
            print(f'已安全化函数 {name}()：{reason}')
        html = new_html
    for reason, start_pattern, end_marker, replacement, fingerprints in DROP_STATEMENTS:
        new_html, error = _replace_region(html, start_pattern, end_marker, replacement,
                                          fingerprints, reason)
        if error:
            return html, done, error
        if new_html is not html:
            done += 1
            print('已删除市场视图的点击领取分支（[data-claim] / [data-base] / [data-free]）')
        html = new_html
    return html, done, None


#: 会立刻抛 TypeError 的裸解引用（``byId('x').foo`` / ``getElementById('x').foo``）
_DEREF = re.compile(
    r'(?:byId|getElementById)\s*\(\s*[\'"](?:' + '|'.join(DELETE_IDS) + r')[\'"]\s*\)\s*[.\[]')

#: 补丁里**整段删掉**的函数：删了定义就不能再有任何调用（否则 ReferenceError → 白屏）。
#: node --check 只查语法，查不出这种"调用一个已经不存在的函数"，所以单独列出来查。
REMOVED_SYMBOLS = ('paintAboutButton', 'paintDataButton')

#: 市场视图删干净以后，这些字符串一个都不该再出现（都是"市场 DOM / 领取动作"的痕迹）。
#: 只看"能不能碰到元素"这一类，不看 CSS：几条 ``#marketView …`` / ``#baseOffer{…}`` 的样式规则
#: 留在 ``<style>`` 里是无害的（选择器匹配不到任何节点），删它们反而容易误伤共用的
#: ``.offer`` / ``.claim`` 样式，所以刻意保留。
#: ``claimGoldPack`` 不在表里：它保留了一个"安全化"的空桩（函数名留着，残留调用不会炸），
#: 单独断言"只剩这一处"。
GONE_TOKENS = (
    'id="marketView"', "byId('marketView')", "getElementById('marketView')",
    "byId('marketGrid')", "byId('marketFree')", "byId('marketTimer')",
    "byId('baseOffer')", "byId('baseTimer')", "byId('freeTimer')",
    'data-claim', 'data-base', 'data-free',
)


def _audit_build(html: str):
    """构建期自检：三个 id 必须为 0、没有裸解引用、被删函数没有残留调用。返回错误信息或 ``None``。"""
    deref = _DEREF.search(html)      # 先查这个：它的报错比"id 残留"更好定位
    if deref:
        at = deref.start()
        return ('仍有会抛 TypeError 的裸解引用（元素已删，byId() 返回 null，需要补一条 PATCHES）：'
                + repr(html[max(0, at - 80):at + 80]))
    for elem_id in DELETE_IDS:
        hits = [m.start() for m in re.finditer(re.escape(elem_id), html)]
        if hits:
            spots = '; '.join(repr(html[max(0, at - 60):at + 60]) for at in hits[:3])
            return f'{elem_id} 仍然出现在成品页面里（{len(hits)} 处）：{spots}'
    for symbol in REMOVED_SYMBOLS:
        hits = [m.start() for m in re.finditer(r'\b' + re.escape(symbol) + r'\b', html)]
        if hits:
            spots = '; '.join(repr(html[max(0, at - 60):at + 60]) for at in hits[:3])
            return f'{symbol} 的定义已删除，但页面里仍有 {len(hits)} 处引用：{spots}'

    # 市场 UI / 领取动作的痕迹必须一个不剩（视图删了、领取逻辑安全化了）
    for token in GONE_TOKENS:
        hits = [m.start() for m in re.finditer(re.escape(token), html)]
        if hits:
            spots = '; '.join(repr(html[max(0, at - 60):at + 60]) for at in hits[:3])
            return f'市场残留：{token!r} 仍出现 {len(hits)} 处：{spots}'
    # claimGoldPack 只允许剩"安全化"的那一个空桩
    kept = html.count('claimGoldPack')
    if kept != 1 or 'function claimGoldPack(' not in html:
        return f'claimGoldPack 应只剩 1 处安全化空桩，实际 {kept} 处'

    # 网页端「分享 = 服务端动作」必须真的挂上了：哨兵 + 辅助函数 + 服务端调用 + 警告文案
    if SHARE_TRANSFER_MARK not in html:
        return f'分享=服务端的注入缺失：页面里找不到哨兵 {SHARE_TRANSFER_MARK}'
    if 'function bcardsShareFailText(result){' not in html:
        return '分享=服务端：找不到注入的 bcardsShareFailText() 定义'
    if 'function bcardsShowShareDialog(key,code,who){' not in html:
        return '分享=服务端：找不到注入的 bcardsShowShareDialog() 定义（成功后画不了图）'
    if 'const serverShare=window.__bcardsShare;' not in html:
        return '分享=服务端：分享动作没有调 window.__bcardsShare（卡不会被服务端移出）'
    if 'const code=giftSeal.encode(viewed.id,viewed.age' in html:
        return '分享=服务端：客户端仍在自己 encode 礼物码（分享可以绕过服务端）'
    if 'bcardsShowShareDialog(key,String(result.code),who);' not in html:
        return '分享=服务端：服务端出码之后没有调用 bcardsShowShareDialog()'
    if SHARE_WARNING not in html:
        return f'分享=服务端：提示文案缺失（应含 {SHARE_WARNING!r}）'

    # 抽卡租约钩子：开包入口必须先领 seed（否则服务端会忽略这一包抽到的卡）
    if DRAW_LEASE_MARK not in html:
        return f'抽卡租约的注入缺失：页面里找不到哨兵 {DRAW_LEASE_MARK}'
    if 'window.__bcardsLeaseArm()===false' not in html:
        return '抽卡租约：createPending() 没有调用 __bcardsLeaseArm()（开包前领不到 seed）'
    return None


# ============================================================ 语法自检（node --check）

_SCRIPT_BODY = re.compile(r'<script\b[^>]*>(.*?)</script\s*>', re.S | re.IGNORECASE)


def _check_inline_js(html: str) -> int:
    """把每段内联 ``<script>`` 交给 ``node --check``。返回 0 通过 / 1 失败。

    7MB 页面里 3.7MB 游戏脚本，替换错一个括号就是整页白屏，所以构建期直接查语法。
    机器上没有 node 就只警告（不能让构建强依赖它）。
    """
    node = shutil.which('node')
    if not node:
        print('提示：没找到 node，跳过内联脚本语法检查（建议装 node 后再构建一次）')
        return 0
    for index, body in enumerate(_SCRIPT_BODY.findall(html)):
        if not body.strip():
            continue
        with tempfile.NamedTemporaryFile('w', suffix='.js', encoding='utf-8', delete=False) as tmp:
            tmp.write(body)
            path = tmp.name
        try:
            result = subprocess.run([node, '--check', path], capture_output=True, text=True)
        finally:
            Path(path).unlink(missing_ok=True)
        if result.returncode != 0:
            print(f'内联脚本 #{index} 语法检查失败（构建中止，避免发布白屏页面）：', file=sys.stderr)
            print(result.stderr.strip()[:2000], file=sys.stderr)
            return 1
        print(f'内联脚本 #{index} 语法 OK（{len(body) / 1024:.0f} KB）')
    return 0


# ============================================================ 合成页面


def _insert_before_head(html: str, block: str) -> str:
    """把 block 插到 ``</head>`` 之前；没有 head 时退到 ``</body>``，再没有就放最前面。"""
    # 纯 HTML 的"正在连接"提示：内联脚本万一整段没跑起来，用户也能看到文字而不是一片黑。
    # 正常情况下 bridge.js 会在 body 解析出来后把它摘掉（见 dropBootHint）。
    hint = ('<div id="bcards-boot-hint" style="position:fixed;left:8px;right:8px;top:8px;'
            'z-index:2147482000;pointer-events:none;background:rgba(27,27,43,.92);color:#ecebf5;'
            'font:12px/1.5 -apple-system,system-ui,sans-serif;padding:8px 10px;border-radius:8px">'
            '正在读取存档…若一直停在这里：请回 QQ 私聊机器人发一条 /登录，'
            '点它回复的那条链接进来（直接打开网页是进不去的）。</div>')
    body_index = html.lower().find('<body')
    if body_index >= 0:
        close = html.find('>', body_index)
        if close >= 0:
            html = html[:close + 1] + hint + html[close + 1:]

    lower = html.lower()
    for anchor in ('</head>', '</body>'):
        index = lower.find(anchor)
        if index >= 0:
            return html[:index] + block + html[index:]
    return block + html


def _escaped_bridge() -> str:
    """当前 ``bridge.js`` 的内联形态（``</script`` 必须转义，否则会提前结束内联脚本）。"""
    bridge = (ROOT / 'assets' / 'web' / 'bridge.js').read_text(encoding='utf-8')
    return bridge.replace('</script', '<\\/script')


def _inline_span(html: str):
    """已合成的页面里，内联 bridge 段落的 ``(内容起点, 内容终点)``；找不到返回 ``None``。"""
    at = html.find(MARK)
    if at < 0:
        return None
    open_at = html.find('<script>', at)
    if open_at < 0:
        return None
    start = open_at + len('<script>')
    # bridge.js 里的 ``</script`` 都已被转义，所以这里遇到的第一个就是段落结尾
    end = html.find('</script>', start)
    if end < 0:
        return None
    return start, end


def _replace_inline_bridge(html: str, script: str):
    """把旧的内联 bridge 内容换成新的；结构异常返回 ``None``。"""
    span = _inline_span(html)
    if span is None:
        return None
    start, end = span
    return html[:start] + '\n' + script + '\n' + html[end:]


def _prepare(html: str):
    """删入口元素 / 市场视图 → 打补丁 → 安全化市场 JS → 自检。返回 ``(新 html, 错误信息)``。"""
    removed = []
    for elem_id in DELETE_IDS:
        result = _remove_element(html, elem_id)
        if result is None:
            continue                    # 已经删过（幂等）
        html, tag = result
        removed.append(f'<{tag} id="{elem_id}">')
    if removed:
        print(f'已从原版页面删除 {len(removed)} 个入口元素：' + '、'.join(removed))
    else:
        print('三个入口元素已经不在页面里（幂等跳过）')

    for view_id in DELETE_VIEW_IDS:
        result = _remove_element(html, view_id)
        if result is None:
            print(f'市场视图 #{view_id} 已经不在页面里（幂等跳过）')
            continue
        html, tag = result
        print(f'已从原版页面删除整个市场视图：<{tag} id="{view_id}">…</{tag}>')

    html, applied, error = _apply_patches(html)
    if error:
        print(error, file=sys.stderr)
        return None, error
    print(f'构建期补丁：本次应用 {applied} / {len(PATCHES)} 条'
          f'（其余此前已应用）')

    html, done, error = _neutralize_market(html)
    if error:
        print('市场安全化失败：' + error, file=sys.stderr)
        return None, error
    print(f'市场 UI / 领取逻辑安全化：本次处理 {done} 处（其余此前已处理）')

    error = _audit_build(html)
    if error:
        print('自检失败：' + error, file=sys.stderr)
        return None, error
    print('自检通过：三个入口 id 与市场视图 0 次出现、无裸解引用、无残留调用；'
          '分享走服务端（删卡 + 出码）、开包前领抽卡租约 已挂上')
    return html, None


def build(source: Path, out: Path) -> int:
    html = source.read_text(encoding='utf-8', errors='replace')
    html, error = _prepare(html)
    if error:
        return 1

    script = _escaped_bridge()
    has_base = CONFIG_MARK in html or CONFIG_TAG in html
    if MARK in html:
        # 已经合成过：**内容没变才跳过**。bridge.js 改过就必须就地替换，
        # 否则"改了没生效"（7MB 页面里躺着的还是旧脚本，怎么刷新都没用）。
        replaced = _replace_inline_bridge(html, script)
        if replaced is None:
            print(f'{out} 里的内联 bridge 段落结构异常（找不到 {MARK} 或它的 <script> 块），'
                  f'无法就地更新：请删掉它再从原版 index.html 重新合成', file=sys.stderr)
            return 1
        if not has_base:   # 极端情况：有内联 bridge 但少了 config.js，补在最前面
            replaced = replaced.replace(MARK, CONFIG_MARK + '\n' + CONFIG_TAG + '\n' + MARK, 1)
        html = replaced
        note = f'已更新内联 bridge.js（{len(script) / 1024:.0f} KB）'
    else:
        bridge_block = MARK + '\n<script>\n' + script + '\n</script>\n'
        if has_base:
            # 只差 bridge：直接插在 </head> 之前（config.js 早已在它前面）
            html = _insert_before_head(html, bridge_block)
            note = f'已补内联 bridge.js（{len(script) / 1024:.0f} KB）'
        else:
            block = CONFIG_MARK + '\n' + CONFIG_TAG + '\n' + bridge_block
            html = _insert_before_head(html, block)
            note = f'已合成（内联 {len(bridge_block) / 1024:.0f} KB 脚本 + 外链 config.js）'

    if _check_inline_js(html):
        return 1

    data = html.encode('utf-8')
    if out.is_file() and out.read_bytes() == data:
        print(f'内容与 {out} 完全一致，跳过写入（幂等）')
        print(f'{note}；输出文件大小：{len(data) / 1024 / 1024:.1f} MB')
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f'{note}：{out}')
    print(f'输出文件大小：{len(data) / 1024 / 1024:.1f} MB')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('source', help='原版 index.html 路径')
    parser.add_argument('--out', default=str(ROOT / 'assets' / 'web' / 'index.html'))
    args = parser.parse_args()
    source = Path(args.source)
    if not source.is_file():
        print(f'找不到 {source}', file=sys.stderr)
        return 1
    return build(source, Path(args.out))


if __name__ == '__main__':
    raise SystemExit(main())
