"""把原版 index.html 与 bridge.js 合成一份「内联版」页面。

用法：
    python3 tools/build_site.py /path/to/original/index.html [--out assets/web/index.html]

做的事（四段，全部幂等，重复跑结果一致）：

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
3. **把网页端市场改成「每天 00:00 刷新」**（与后端 ``game/market.py`` 一致：
   按**本地时区**零点换货、免费基础包每天一次），连带把说明文案里的
   「每 15 分钟」改成「每天 00:00」。同样走 ``PATCHES``。
4. 在 ``</head>`` 之前插入 ``<script src="config.js"></script>``（**外链、不内联**：
   它是唯一需要按部署环境改的文件，改它不该逼你重新合成 7MB 页面）与
   bridge.js 的内容（``<script>…</script>``，内联，不产生额外请求）。

两段的顺序固定为 config.js 在前、bridge 在后（bridge 靠 ``window.BCARDS_API_BASE``
判断自己是同源部署还是 GitHub Pages 那种跨域部署）。

**幂等但不僵化**：已经合成过的话，会拿页面里那段内联脚本跟当前 ``bridge.js``
比对——内容一样、整页字节也一样就跳过写入，改动过就**就地替换**。

**构建期自检**（宁可构建失败，也不要发布一页白屏）：
* 成品页面里 ``aboutButton`` / ``dataButton`` / ``marketButton`` 必须出现 0 次，
  且不允许残留 ``byId('…').xxx`` 这种会立刻抛错的裸解引用；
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
    (
        '货架倒计时的终点：原来是"下一个 15 分钟整点"，改成"明天 00:00"',
        "  const shelfEnd=(shelfSlot(now)+1)*SHELF_INTERVAL;\n",
        "  const shelfEnd=nextMidnight(now);\n",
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


#: 会立刻抛 TypeError 的裸解引用（``byId('x').foo`` / ``getElementById('x').foo``）
_DEREF = re.compile(
    r'(?:byId|getElementById)\s*\(\s*[\'"](?:' + '|'.join(DELETE_IDS) + r')[\'"]\s*\)\s*[.\[]')

#: 补丁里**整段删掉**的函数：删了定义就不能再有任何调用（否则 ReferenceError → 白屏）。
#: node --check 只查语法，查不出这种"调用一个已经不存在的函数"，所以单独列出来查。
REMOVED_SYMBOLS = ('paintAboutButton', 'paintDataButton')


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
    """需求 1 + 需求 2：删元素 → 打补丁 → 自检。返回 ``(新 html, 错误信息)``。"""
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

    html, applied, error = _apply_patches(html)
    if error:
        print(error, file=sys.stderr)
        return None, error
    print(f'构建期补丁：本次应用 {applied} / {len(PATCHES)} 条'
          f'（其余此前已应用）')

    error = _audit_build(html)
    if error:
        print('自检失败：' + error, file=sys.stderr)
        return None, error
    print('自检通过：三个入口的 id 0 次出现、无裸解引用、被删函数无残留调用')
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
