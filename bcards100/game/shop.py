"""卡包商店：用金币买卡包。

与原版市场（:mod:`game.market`）的分工
------------------------------------
* **市场保留原版行为**：市场里的免费基础包（5 分钟冷却）、15 分钟货架报价、等级里程碑黄金包，
  一个金币都不花 —— 本模块不碰它，也不改 ``save['market']``。
* **商店是"另外买"的渠道**：配置里给价钱的卡包（默认按档位定价）都能用金币买，
  买到的是货真价实的卡包（写进 ``save['packs']``，丢给 ``/抽卡`` 开）。

依赖
----
付钱只能走框架经济模块（:mod:`game.economy`）。**没有 ``modules/economy`` 时商店
不可用**：:func:`buy` 直接返回 ``reason='no_economy'``（不动存档、不加包），
:func:`catalog` 用 ``available=False`` 让前端把按钮置灰。

价格
----
``config.shop.prices`` 里可以按 **卡包 key**（``cnRare: 150``）或 **档位**
（``normal: 50``，影响该档所有卡包）改价，先查 key 再查档位；都没配就用
:data:`DEFAULT_PRICES` 的默认价（基础包 10 / 国家·时代·主题 40 / 稀有 120 /
高级 400 / 超大稀有 800 / 超稀有 400 / 黄金·名人 1200 / 前世·同名 60）。

对外 API（同步，handler 用 ``asyncio.to_thread`` 调用）::

    price_of(pack_key) -> int
    await buy(save, user, pack_key, count=1, appid='') -> dict
    catalog(save) -> list[dict]
    pack_size(pack_key) -> int        # 一包几张（买的包按货架常规张数给）
    shelf_of(pack_key) -> str
"""

from __future__ import annotations

from .. import runtime
from . import data as game_data
from . import economy

#: 默认价：先按卡包 key 精确匹配（mega / superRare / 前世 / 同名 / 基础包这些
#: "名字和档位不是一一对应"的要单独写），再退回档位价
DEFAULT_PRICES = {
    'base': 10,          # 基础包（市场每天也能免费领，商店只是补货渠道）
    'mega': 800,         # 超大稀有包
    'superRare': 400,    # 超稀有包
    'goldFamous': 1200,  # 黄金名人包
    'gold': 1200,        # 黄金包
    'past': 60,          # 前世回忆包
    'namesake': 60,      # 同名之缘包
}

#: 档位默认价（``packdata/packs.json`` 的 ``shelf``）
SHELF_PRICES = {
    'normal': 40,    # 国家 / 时代 / 主题包
    'blue': 120,     # 稀有包、稀有国家包
    'purple': 400,   # 高级（名人包、超稀有包）
    'gold': 1200,    # 黄金包
}

#: 档位 → 卡面配色档（与 ``game/api._SHELF_TIERS`` 一致）
SHELF_TIERS = {'normal': 0, 'blue': 1, 'purple': 2, 'gold': 3}

#: 一次最多买几包（防止手滑打错数量把金币清空）
MAX_BUY = 99

#: 卡包 key 里合法的"一包几张"（原版 ``validPackKey``）
PACK_SIZES = (1, 3, 5, 10)


def _kind_of(pack_key) -> str:
    """``'cnRare:3'`` → ``'cnRare'``。"""
    return str(pack_key or '').split(':')[0].strip()


def find_kind(query) -> str | None:
    """用户输入 → 卡包 key：``'cn'`` / ``'cn:3'`` / ``'中国包'`` / ``'稀有中国包'`` 都认。

    认不出来返回 ``None``（调用方给"没有这个卡包"的友好提示）。
    """
    text = str(query or '').strip()
    if not text:
        return None
    if text in game_data.PACK_KINDS:
        return text
    kind = _kind_of(text)
    if kind in game_data.PACK_KINDS:
        return kind
    compact = text.replace(' ', '')
    for key, info in game_data.PACK_KINDS.items():
        name = str(info.get('name') or '').replace(' ', '')
        if not name:
            continue
        if compact == name or compact.rstrip('包') == name.rstrip('包'):
            return key
        if compact.lower() == key.lower():
            return key
    return None


def _info_of(kind: str) -> dict:
    return game_data.PACK_KINDS.get(kind) or {}


def shelf_of(pack_key) -> str:
    """卡包所属档位（基础包在 ``packs.json`` 里没有 shelf，按 ``normal`` 算）。"""
    return str(_info_of(_kind_of(pack_key)).get('shelf') or 'normal')


def _to_price(value):
    """配置/入参 → 非负整数价格；非法返回 ``None``。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        price = int(float(value))
    except (TypeError, ValueError):
        return None
    return price if price >= 0 else None


def _price_keys(kind: str) -> list[str]:
    """配置里能命中这个卡包的键（先精确 key，再档位）。"""
    keys = [kind]
    shelf = shelf_of(kind)
    if shelf and shelf != kind:
        keys.append(shelf)
    return keys


def price_of(pack_key) -> int:
    """这个卡包卖多少金币（配置优先、档位兜底；未知卡包返回 0 = 不卖）。

    只发 ``kind`` 或 ``kind:N`` 都行，价格是"一包"的价钱。
    """
    kind = find_kind(pack_key) or _kind_of(pack_key)
    info = _info_of(kind)
    if not kind or not info:
        return 0
    prices = runtime.config_get('shop.prices', {}) or {}
    if isinstance(prices, dict):
        for key in _price_keys(kind):
            price = _to_price(prices.get(key))
            if price is not None:
                return price
    if kind in DEFAULT_PRICES:
        return int(DEFAULT_PRICES[kind])
    return int(SHELF_PRICES.get(shelf_of(kind), SHELF_PRICES['normal']))


def pack_size(pack_key) -> int:
    """买一包给几张：名人包固定 1 张，超大稀有 10 张，其余按货架常规张数。"""
    kind = _kind_of(pack_key)
    info = _info_of(kind)
    if not info:
        return 1
    if info.get('famous'):
        return 1
    if kind == 'base':
        return 5           # 与市场免费基础包一致（一次 5 张）
    if kind == 'mega':
        return 10
    shelf = shelf_of(kind)
    if shelf == 'blue':
        return 3
    if shelf == 'normal':
        return 3
    return 1


def _pack_key(pack_key, kind: str) -> str | None:
    """入参 → 存档里的卡包键（``'cn'`` → ``'cn:3'``；``'cn:5'`` 原样）。

    张数必须落在原版允许的 1/3/5/10 里，名人包只能是 ``:1``。
    """
    text = str(pack_key or '').strip()
    if ':' not in text:
        return f'{kind}:{pack_size(kind)}'
    parts = text.split(':')
    if parts[0] != kind:  # 名字里带冒号的怪输入，按 kind 重算
        return f'{kind}:{pack_size(kind)}'

    if len(parts) != 2:
        return None
    raw = parts[1].strip()
    if not raw.isdigit():
        return None
    size = int(raw)
    if size not in PACK_SIZES:
        return None
    if _info_of(kind).get('famous') and size != 1:
        return None
    return f'{kind}:{size}'


def _count_of(count) -> int | None:
    """购买数量：整数 1~:data:`MAX_BUY`；非法返回 ``None``。"""
    if isinstance(count, bool) or count is None:
        return None
    try:
        value = int(count)
    except (TypeError, ValueError):
        return None
    if not 1 <= value <= MAX_BUY:
        return None
    return value


def _owned_counts(save: dict) -> dict:
    """存档里的卡包数量按 kind 汇总（``'cn:3'`` + ``'cn:5'`` → ``{'cn': 8}``）。"""
    counts: dict[str, int] = {}
    packs = save.get('packs') if isinstance(save, dict) else None
    if not isinstance(packs, dict):
        return counts
    for key, value in packs.items():
        kind = _kind_of(key)
        try:
            number = int(value or 0)
        except (TypeError, ValueError):
            continue
        if number:
            counts[kind] = counts.get(kind, 0) + number
    return counts


def available() -> bool:
    """商店能不能用（取决于框架有没有 ``modules/economy``）。"""
    return economy.available()


def catalog(save: dict | None = None) -> list[dict]:
    """可买的卡包清单（**不管经济模块是否可用都照常列价格**）。

    返回 ``[{'key','name','shelf','tier','price','owned','cards','free_daily',
    'available'}]``；``available=False`` 表示"价格能看，但现在买不了"（前端据此
    把按钮置灰）。``price`` ≤ 0 的卡包（不卖）不会出现；``free_daily=True`` 的基础包
    市场本来就能免费领，这里只是"想多囤几包"的付费渠道。
    """
    owned = _owned_counts(save or {})
    can_buy = available()
    items: list[dict] = []
    for kind, info in game_data.PACK_KINDS.items():
        price = price_of(kind)
        if price <= 0:
            continue
        shelf = shelf_of(kind)
        items.append({
            'key': kind,
            'name': info.get('name') or kind,
            'shelf': shelf,
            'tier': int(SHELF_TIERS.get(shelf, 0)),
            'price': price,
            'owned': int(owned.get(kind) or 0),
            'cards': pack_size(kind),
            'free_daily': kind == 'base',
            'available': can_buy,
        })
    items.sort(key=lambda item: (item['tier'], item['price'], item['name']))
    return items


def catalog_page(save: dict | None = None, page: int = 0, per_page: int = 6) -> dict:
    """商店分页（按钮一页 6 个，和 ``/卡包`` 一致）。"""
    items = catalog(save)
    per_page = max(1, int(per_page or 6))
    pages = max(1, (len(items) + per_page - 1) // per_page)
    page = max(0, min(pages - 1, int(page or 0)))
    return {
        'items': items,
        'window': items[page * per_page:(page + 1) * per_page],
        'page': page,
        'pages': pages,
        'per_page': per_page,
        'total': len(items),
    }


async def buy(save: dict, user, pack_key, count=1, *, appid: str = '') -> dict:
    """金币买卡包：校验价格 → 扣币 → 卡包进存档。

    返回 ``{'ok', 'reason', 'cost', 'price', 'balance', 'pack', 'kind', 'count'}``；
    ``reason`` 可能是：

    * ``'no_economy'``   没有框架经济模块 —— 商店整体不可用（**不动存档、不加包**）
    * ``'invalid'``      卡包键/张数/数量不合法
    * ``'unknown-pack'`` 没有这个卡包
    * ``'not-for-sale'`` 这个卡包不定价（价格 0）
    * ``'insufficient'`` 金币不够（``balance`` / ``need`` / ``cost`` 都会带回来）

    余额校验用 ``get_balance``（买之前），真正的扣款用 ``deduct_coins``；
    返回里的 ``balance`` 是操作后的余额，属于操作反馈。

    金币一律走 :mod:`game.economy`；本函数只改传进来的 ``save``，
    调用方负责把它落盘。
    """
    quantity = _count_of(count)
    kind = find_kind(pack_key) or _kind_of(pack_key)
    info = _info_of(kind)
    result = {'ok': False, 'reason': None, 'cost': 0, 'price': 0, 'balance': None,
              'pack': None, 'kind': kind, 'count': quantity or 0}
    # 先确认经济模块在（不在就整体不可用：不校验价格、不动存档、不加包）
    try:
        economy.require()
    except economy.EconomyUnavailable:
        result['reason'] = 'no_economy'
        return result
    if quantity is None or not kind:
        result['reason'] = 'invalid'
        return result
    if not info:
        result['reason'] = 'unknown-pack'
        return result
    key = _pack_key(pack_key, kind)
    if key is None:
        result['reason'] = 'invalid'
        return result
    price = price_of(key)
    result['price'] = price
    result['pack'] = key
    if price <= 0:
        result['reason'] = 'not-for-sale'
        return result
    cost = price * quantity
    result['cost'] = cost
    uid = str(user or '').strip() or 'unknown'
    # 买之前先看一眼余额（get_balance）——不够就当场说清楚，不用去扣一次钱
    try:
        balance = await economy.get_balance(appid, uid)
    except economy.EconomyUnavailable:
        result['reason'] = 'no_economy'
        return result
    except Exception:  # 余额查不到不影响下单：下面 deduct 才是权威判定
        balance = None
    if balance is not None and balance < cost:
        result.update({'reason': 'insufficient', 'balance': balance, 'need': cost})
        return result
    try:
        paid = await economy.deduct(appid, uid, cost, 'shop_buy', detail=f'{key}×{quantity}')
    except economy.EconomyUnavailable:
        result['reason'] = 'no_economy'
        return result
    except economy.InsufficientCoins as error:
        result.update({'reason': 'insufficient', 'balance': error.balance,
                       'need': error.need})
        return result
    packs = save.get('packs')
    if not isinstance(packs, dict):
        packs = save['packs'] = {}
    packs[key] = int(packs.get(key) or 0) + quantity
    result.update({'ok': True, 'reason': None, 'balance': paid.get('balance'), 'cost': cost})
    return result
