"""按钮键盘（``type=1`` 回调，data 用短 ID 前缀 ``bc:``）。

数据串太长会被客户端截断，所以按钮只带"动作 + 短参数"，真正的状态（页码、当前卡包）
都在服务端存档/参数里算，例如：

    bc:draw              抽卡（当前卡包）
    bc:pack:cnRare       切换当前卡包
    bc:market            打开市场
    bc:claim:3           领取货架第 3 个报价
    bc:base / bc:gold    免费基础包 / 等级黄金包
    bc:binder            图鉴第一页
    bc:tier:SR:score     图鉴按稀有度筛选（后面带排序键，缺省=分数）
    bc:sort:index:SR     图鉴换排序（分数 / 收录 / 时间，保留稀有度筛选）
    bc:pg:2:SR:time      图鉴第 2 页（保留稀有度筛选与排序）
    bc:fav               打开收藏夹
    bc:pk:1              卡包列表第 1 页
    bc:level / bc:trophy / bc:my / bc:share / bc:help / bc:settings
    bc:set:render.show_collect_index     切换某个开关
    bc:reset             重置存档（带二次确认）
    bc:shop:1            商店第 1 页
    bc:buy:cnRare        买 1 个稀有中国包（``bc:buy:<kind>``）
    bc:auction:12        看拍卖 #12（``bc:auction:<id>``）

``bc:tier`` / ``bc:sort`` / ``bc:pg`` / ``bc:fav`` 由 :mod:`handlers.commands` 里
``on_binder_interaction`` 处理（``block=True``，不会与 :mod:`handlers.interactions`
的总入口抢同一份 data）。
"""

from __future__ import annotations

from . import texts

#: 卡包列表每页几个
PACK_PER_PAGE = 6   # 每页 6 个卡包（2 列 × 3 行），加上导航/操作仍是 5 行以内
#: 图鉴每页几张
BINDER_PER_PAGE = 8


def _callback(text: str, data: str, style: int = 1, **extra) -> dict:
    """构造一个回调按钮。"""
    button = {'text': text, 'type': 1, 'data': f'{texts.PREFIX}{data}', 'style': style}
    button.update(extra)
    return button


def _input(text: str, command: str) -> dict:
    """输入型按钮（``type=2``）：点一下把指令填进输入框。"""
    return {'text': text, 'type': 2, 'data': command, 'enter': False}


def main_menu() -> list[list[dict]]:
    """所有回复通用的主菜单键盘。"""
    return [
        [_callback('🎴 抽卡', 'draw', 4), _callback('📦 卡包', 'pack'), _callback('🏪 市场', 'market')],
        [_callback('📚 图鉴', 'binder'), _callback('🏆 奖杯', 'trophy'), _callback('⭐ 等级', 'level')],
        [_callback('🙋 我的', 'my'), _callback('📖 帮助', 'help', 0)],
    ]


def draw_menu() -> list[list[dict]]:
    """抽卡结果后的键盘。"""
    return [
        [_callback('🔁 再抽一次', 'draw', 4), _callback('📦 换卡包', 'pack')],
        [_callback('📚 图鉴', 'binder'), _callback('🏪 市场', 'market'),
         _callback('📖 帮助', 'help', 0)],
    ]


def pack_menu(items, page: int = 0, per_page: int = PACK_PER_PAGE) -> list[list[dict]]:
    """卡包列表键盘（每页 ``per_page`` 个，按货架稀有度上色）。"""
    items = list(items or [])
    pages = max(1, (len(items) + per_page - 1) // per_page)
    page = max(0, min(pages - 1, int(page or 0)))
    window = items[page * per_page:(page + 1) * per_page]
    rows: list[list[dict]] = []
    row: list[dict] = []
    for item in window:
        tier = int(item.get('tier') or 0)
        mark = '✅' if item.get('current') else ''
        label = f"{mark}{item.get('name') or item.get('key')}"
        if item.get('owned'):
            label = f"{label}×{item['owned']}"
        # 按钮文字最多 8 个汉字左右，超了就截断
        row.append(_callback(label[:10], f"pack:{item.get('key')}", min(4, tier + 1)))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    nav = []
    if pages > 1:
        if page > 0:
            nav.append(_callback('⬅️ 上一页', f'pk:{page - 1}', 0))
        nav.append(_callback(f'{page + 1}/{pages}', f'pk:{page}', 0))
        if page + 1 < pages:
            nav.append(_callback('下一页 ➡️', f'pk:{page + 1}', 0))
    if nav:
        rows.append(nav[:3])
    rows.append([_callback('🎴 抽卡', 'draw', 4), _callback('📖 帮助', 'help', 0)])
    return rows


def market_menu(result: dict) -> list[list[dict]]:
    """市场键盘：报价（花金币买）+ 免费基础包 / 黄金包。

    按钮 data（``bc:claim:<i>``）一个字都没变，只在文字里带上金币价，
    让"要花钱"这件事在键盘上就看得见；已买下的标 ✔️。
    """
    rows: list[list[dict]] = []
    row: list[dict] = []
    for offer in result.get('offers') or []:
        index = int(offer.get('index') or 0)
        mark = '✔️' if offer.get('claimed') else ''
        price = int(offer.get('price') or 0)
        tail = f'·{price}' if price > 0 and not offer.get('claimed') else ''
        row.append(_callback(f"{mark}{index + 1}.{str(offer.get('name') or '卡包')[:5]}{tail}",
                             f'claim:{index}', 4 if offer.get('tier') else 1))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    extra = []
    if result.get('base_available'):
        extra.append(_callback('🎁 免费基础包', 'base', 4))
    if result.get('gold_available'):
        extra.append(_callback('🏅 免费黄金包', 'gold', 4))
    if extra:
        rows.append(extra)
    rows.append([_callback('🔄 刷新', 'market'), _callback('🎴 抽卡', 'draw', 4),
                 _callback('📖 帮助', 'help', 0)])
    return rows


def binder_menu(result: dict) -> list[list[dict]]:
    """图鉴键盘：稀有度筛选 + 排序 + 翻页（正好 5 行 × 3 列，不会被裁）。"""
    page = int(result.get('page') or 0)
    pages = max(1, int(result.get('pages') or 1))
    tier = result.get('tier')
    tier_key = texts.RARITY_KEYS[tier] if isinstance(tier, int) and 0 <= tier < 5 else ''
    sort = texts.binder_sort_key(result.get('sort'))
    # 第 1~2 行：稀有度筛选（全部 + N/R/SR/SSR/UR，3 列断行）
    chips = [_callback('全部', f'tier:all:{sort}', 4 if tier is None else 1)]
    chips += [_callback(key, f'tier:{key}:{sort}', 4 if tier_key == key else 1)
              for key in texts.RARITY_KEYS]
    rows: list[list[dict]] = [chips[0:3], chips[3:6]]
    # 第 3 行：排序（分数高→低 / 收录顺序 / 时间倒序）
    rows.append([_callback(texts.BINDER_SORT_BUTTONS[key], f'sort:{key}:{tier_key or "all"}',
                           4 if sort == key else 1) for key in texts.BINDER_SORT_KEYS])
    # 第 4 行：翻页（保留稀有度与排序）
    nav = []
    if page > 0:
        nav.append(_callback('⬅️ 上一页', f'pg:{page - 1}:{tier_key or "all"}:{sort}', 0))
    if page + 1 < pages:
        nav.append(_callback('下一页 ➡️', f'pg:{page + 1}:{tier_key or "all"}:{sort}', 0))
    if nav:
        rows.append(nav)
    # 第 5 行：常用动作
    rows.append([_callback('🎴 抽卡', 'draw', 4), _callback('♥ 收藏夹', 'fav'),
                 _callback('📖 帮助', 'help', 0)])
    return rows


def level_menu() -> list[list[dict]]:
    """等级页键盘。"""
    return [
        [_callback('🎴 抽卡升级', 'draw', 4), _callback('🏆 奖杯', 'trophy'),
         _callback('🙋 我的', 'my')],
        [_callback('📖 帮助', 'help', 0)],
    ]


def trophy_menu() -> list[list[dict]]:
    """奖杯页键盘。"""
    return [
        [_callback('🎴 抽卡', 'draw', 4), _callback('⭐ 等级', 'level'),
         _callback('📚 图鉴', 'binder')],
        [_callback('📖 帮助', 'help', 0)],
    ]


def my_menu() -> list[list[dict]]:
    """我的页键盘。"""
    return [
        [_callback('🎴 抽卡', 'draw', 4), _callback('📚 图鉴', 'binder'),
         _callback('💌 分享', 'share')],
        [_callback('🏪 市场', 'market'), _callback('📖 帮助', 'help', 0)],
    ]


def card_menu(serial: str = '') -> list[list[dict]]:
    """单卡页（查卡 / 抽卡结果 / 礼物）键盘。"""
    rows = [[_callback('🎴 抽卡', 'draw', 4), _callback('📚 图鉴', 'binder'),
             _callback('💌 分享', f'share:{serial}' if serial else 'share')]]
    rows.append([_input('🔍 查卡', '/查卡 '), _input('♥ 收藏', '/收藏 '),
                 _callback('📖 帮助', 'help', 0)])
    return rows


def help_menu() -> list[list[dict]]:
    """帮助页键盘。"""
    return [
        [_callback('🎴 抽卡', 'draw', 4), _callback('📦 卡包', 'pack'),
         _callback('🏪 市场', 'market')],
        [_callback('📚 图鉴', 'binder'), _callback('🙋 我的', 'my'),
         _callback('⚙️ 设置', 'settings')],
    ]


def settings_menu(config: dict) -> list[list[dict]]:
    """设置页键盘：几个常用开关。"""
    render = config.get('render') or {}
    gameplay = config.get('gameplay') or {}

    def switch(label: str, path: str, value: bool) -> dict:
        return _callback(f"{label}：{'开' if value else '关'}", f'set:{path}', 4 if value else 1)

    return [
        [switch('收藏序号', 'render.show_collect_index', bool(render.get('show_collect_index'))),
         switch('显示等级', 'render.show_level', bool(render.get('show_level')))],
        [switch('市场提示', 'gameplay.market_refresh_hint',
                bool(gameplay.get('market_refresh_hint')))],
        [_callback('♻️ 重置存档', 'reset', 3,
                   modal={'content': '确认重置你的存档？所有卡都会消失。',
                          'confirm_text': '确认重置', 'cancel_text': '取消'})],
        [_callback('📖 帮助', 'help', 0)],
    ]


def gift_menu() -> list[list[dict]]:
    """礼物页键盘。"""
    return [
        [_input('🎁 输入礼物码', '/礼物 '), _callback('💌 我的分享卡', 'share')],
        [_callback('📖 帮助', 'help', 0)],
    ]


def favorites_menu(result: dict) -> list[list[dict]]:
    """收藏夹键盘：翻页 + 图鉴（``bc:fav:<page>``）。"""
    page = int(result.get('page') or 0)
    pages = max(1, int(result.get('pages') or 1))
    rows: list[list[dict]] = []
    nav = []
    if page > 0:
        nav.append(_callback('⬅️ 上一页', f'fav:{page - 1}', 0))
    if page + 1 < pages:
        nav.append(_callback('下一页 ➡️', f'fav:{page + 1}', 0))
    if nav:
        rows.append(nav)
    rows.append([_callback('📚 图鉴', 'binder'), _callback('🎴 抽卡', 'draw', 4),
                 _callback('📖 帮助', 'help', 0)])
    return rows


def recall_menu() -> list[list[dict]]:
    """前世回忆页键盘。"""
    return [
        [_input('🕯 记录前世', '/回忆 '), _callback('📚 图鉴', 'binder')],
        [_callback('🎴 抽卡', 'draw', 4), _callback('📖 帮助', 'help', 0)],
    ]


def namesake_menu() -> list[list[dict]]:
    """同名之缘页键盘。"""
    return [
        [_input('🪞 记录同名', '/同名 '), _callback('📚 图鉴', 'binder')],
        [_callback('🎴 抽卡', 'draw', 4), _callback('📖 帮助', 'help', 0)],
    ]


def shop_menu(result: dict) -> list[list[dict]]:
    """商店键盘：当前页的卡包（点一下就买 1 个）+ 翻页 + 常用动作。"""
    page = int(result.get('page') or 0)
    pages = max(1, int(result.get('pages') or 1))
    rows: list[list[dict]] = []
    row: list[dict] = []
    for item in result.get('window') or []:
        label = f"{str(item.get('name') or item.get('key'))[:6]}·{item.get('price') or 0}"
        row.append(_callback(label[:10], f"buy:{item.get('key')}", min(4, int(item.get('tier') or 0) + 1)))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    nav = []
    if page > 0:
        nav.append(_callback('⬅️ 上一页', f'shop:{page - 1}', 0))
    nav.append(_callback(f'{page + 1}/{pages}', f'shop:{page}', 0))
    if page + 1 < pages:
        nav.append(_callback('下一页 ➡️', f'shop:{page + 1}', 0))
    if nav:
        rows.append(nav[:3])
    rows.append([_callback('🏪 市场', 'market'), _callback('🎴 抽卡', 'draw', 4),
                 _input('🔨 拍卖', '/拍卖 ')])
    return rows


def auction_menu(result: dict) -> list[list[dict]]:
    """拍卖行键盘：列表里的每张卡一个按钮（看详情/出价）+ 上架/出价输入框。"""
    rows: list[list[dict]] = []
    row: list[dict] = []
    for item in result.get('items') or []:
        label = f"#{item.get('id')} {str(item.get('name') or '卡牌')[:5]}"
        row.append(_callback(label[:10], f"auction:{item.get('id')}", 1))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_input('🔨 上架', '/拍卖 '), _input('🙋 出价', '/出价 '),
                 _callback('📜 我的拍卖', 'auctions_mine', 0)])
    rows.append([_callback('🛒 商店', 'shop', 4), _callback('🎴 抽卡', 'draw', 4),
                 _callback('📖 帮助', 'help', 0)])
    return rows


def auction_mine_menu() -> list[list[dict]]:
    """我的拍卖页键盘。"""
    return [
        [_input('🔨 上架', '/拍卖 '), _callback('🔨 拍卖行', 'auctions', 4)],
        [_callback('🛒 商店', 'shop', 4), _callback('🎴 抽卡', 'draw', 4),
         _callback('📖 帮助', 'help', 0)],
    ]


# ---------------------------------------------------------------------------
# QQ 客户端键盘上限：最多 5 行 × 5 列（25 个按钮）。
# 所有 *_menu() 在这里统一收口：超宽的行按 5 个折行，总行数超过 5 行时
# 保留末尾那行（导航/返回），中间多余的行裁掉，保证永远不会被客户端截断或拒发。
# ---------------------------------------------------------------------------

MAX_ROWS = 5
MAX_COLS = 5


def fit_keyboard(rows: list[list[dict]]) -> list[list[dict]]:
    """把任意键盘收敛到 ≤5 行 × ≤5 列。"""
    packed: list[list[dict]] = []
    for row in rows or []:
        if not row:
            continue
        for i in range(0, len(row), MAX_COLS):
            packed.append(list(row[i:i + MAX_COLS]))
    if len(packed) > MAX_ROWS:
        # 末尾一行通常是导航（抽卡/帮助/返回），优先保留
        packed = packed[:MAX_ROWS - 1] + [packed[-1]]
    return packed


def _install_fit():
    """给所有 `*_menu` 工厂套上 `fit_keyboard`（幂等，模块只执行一次）。"""
    g = globals()
    for name, fn in list(g.items()):
        if not name.endswith('_menu') or not callable(fn) or getattr(fn, '__fitted__', False):
            continue

        def wrapper(*args, __fn=fn, **kwargs):
            return fit_keyboard(__fn(*args, **kwargs))

        wrapper.__name__ = name
        wrapper.__doc__ = fn.__doc__
        wrapper.__fitted__ = True
        g[name] = wrapper


_install_fit()
