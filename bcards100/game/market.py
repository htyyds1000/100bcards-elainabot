"""市场（货架）系统：原版 100bcards 的"原版"变体（非广告版）1:1 移植。

对应原版 `analysis/game_original.js` 的 11534~11600 段与 11600~11690 的领取逻辑：

* 货架每 15 分钟（`SHELF_INTERVAL`）刷新一次，一次 6 个报价（`rollShelf`）；
* 每个 slot 内已领取的下标记在 `claimed` 里，同一 slot 不能重复领；
* 等级里程碑（`goldNeed`）每到一个档位可免费领一次"黄金名人包"（`MARKET_FREE`）；
* 基础包每 5 分钟（`BASE_CD`）可以领一次，一次给 5 张（`BASE_GIFT_N`）。

时间一律以**毫秒时间戳**入参，方便测试固定 slot（原版用 `Date.now()`）。

公开 API：

```python
market_state(save, now_ms) -> dict      # 与原版同结构（slot/offers/claimed/goldClaimLevel/baseAt）
roll_shelf(rng) -> list[str]
claim_offer(save, index, now_ms) -> dict
claim_base(save, now_ms) -> dict
claim_gold(save, now_ms) -> dict
```
"""

from __future__ import annotations

import random
import time

from . import data, packs, rng as rngmod

# ---------------------------------------------------------------- 货架常量（原版同名）

SHELF_INTERVAL = 15 * 60 * 1000                 # 货架刷新间隔：15 分钟
SHELF_WEIGHTS = [(30, 'normal'), (12, 'blue'), (6, 'purple'), (2, 'gold')]
SHELF_TIER = {'normal': 0, 'blue': 1, 'purple': 2, 'gold': 3}

BASE_GIFT = 'base:1'                            # 基础包
BASE_GIFT_N = 5                                 # 一次领 5 个
BASE_CD = 5 * 60 * 1000                         # 5 分钟冷却
MARKET_FREE = 'goldFamous:1'                    # 里程碑免费包

DEFAULT_RNG = packs._DEFAULT_RNG      # 与 packs 共用同一个默认随机源


def _rng(rng):
    """统一取随机源：直接用 `packs.rng_sample`（与抽卡模块同一套入参约定）。

    接受 `None` / `random.Random` 实例 / 任意无参取样函数。
    """
    return packs.rng_sample(rng)


def _now(now_ms: int | None) -> int:
    """时间入参：显式毫秒时间戳优先；`None` 用当前时间（等价原版 `Date.now()`）。"""
    return int(time.time() * 1000) if now_ms is None else int(now_ms)


def shelf_slot(now: int) -> int:
    """原版 `shelfSlot(now)`：当前是第几个 15 分钟货架。"""
    return now // SHELF_INTERVAL


def slot_key(now: int) -> str:
    """原版 `slotKey(now)`：货架槽位的存档键（'15m#123'）。"""
    return '15m#' + str(shelf_slot(now))


_SHELF_KINDS: dict = {}


def shelf_kinds(shelf: str) -> list:
    """原版 `shelfKinds(shelf)`：这一档货架上有哪些卡包（按 PACK_KINDS 的顺序）。

    PACK_KINDS 是静态数据，这里按档位缓存一次（结果与每次现算完全一致）。
    """
    keys = _SHELF_KINDS.get(shelf)
    if keys is None:
        keys = [key for key, kind in data.PACK_KINDS.items() if kind.get('shelf') == shelf]
        _SHELF_KINDS[shelf] = keys
    return keys


def shelf_of(key) -> str:
    """原版 `shelfOf(key)`：这个卡包属于哪一档货架。"""
    return packs.shelf_of(key)


def roll_shelf(rng=None) -> list[str]:
    """原版 `rollShelf()`：摇一批 6 个报价（`kind:cards`）。

    注意随机调用顺序：每个报价先抽档位（1 次），再抽卡包（1 次），
    最后抽张数（normal 档 1 次；其它档**只有 mega 会再抽**——原版写法是
    `cat==='normal'?(rng()<.5?3:5):cat==='blue'?3:kind==='mega'?10:1`，
    这里逐字照抄，保证随机次数一致）。
    """
    rng = _rng(rng)
    offers, used = [], set()
    for _ in range(6):
        cat = rngmod.weighted(SHELF_WEIGHTS, rng)
        pool = shelf_kinds(cat)
        unused = [key for key in pool if key not in used]
        # 某一档的卡包用完时会重复使用
        kind = rngmod.pick(unused if unused else pool, rng)
        used.add(kind)
        if cat == 'normal':
            cards = 3 if rng() < .5 else 5
        elif cat == 'blue':
            cards = 3
        elif kind == 'mega':
            cards = 10
        else:
            cards = 1
        offers.append(kind + ':' + str(cards))
    return offers


def restock(market: dict, rng=None) -> None:
    """原版 `restock(market)`：刷新货架并清空领取记录。"""
    market['offers'] = roll_shelf(rng)
    market['claimed'] = []


def _market_of(save: dict) -> dict:
    """取出（必要时新建）存档里的 market 段。"""
    market = save.get('market')
    if market is None:
        market = {'slot': '', 'offers': [], 'claimed': [], 'goldClaimLevel': 0, 'baseAt': 0}
        save['market'] = market
    return market


def market_state(save: dict, now_ms: int | None = None, rng=None) -> dict:
    """原版 `marketState(now)`：当前货架状态（必要时现场刷新一次）。

    与原版一致：跨 slot 或报价数量不对时会 `restock`，并**原地写回** `save`。
    """
    now_ms = _now(now_ms)
    market = _market_of(save)
    slot = slot_key(now_ms)
    if market.get('slot') != slot or len(market.get('offers') or []) != 6:
        market['slot'] = slot
        restock(market, rng)
    return market


# ---------------------------------------------------------------- 黄金包里程碑


def read_gold_claim_level(market: dict) -> int:
    """原版 `readGoldClaimLevel(m)`：老存档按"每 10 级一次"换算已领档位。"""
    level = market.get('goldClaimLevel')
    if isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 2 ** 53 - 1:
        return level
    legacy = market.get('goldClaims')
    if isinstance(legacy, int) and not isinstance(legacy, bool) and legacy >= 0:
        return legacy * 10
    return 0


def gold_need(market: dict) -> int:
    """原版 `goldNeed(m)`：下一次免费黄金包的等级门槛。

    档位锚在每个区间的开头：<10 → 10；<100 → 每 20 一级；<250 → 每 30 一级；
    <500 → 每 50 一级；之后每 100 一级。已领的档位一直有效。
    """
    last = market.get('goldClaimLevel')
    if last is None:
        last = 0
    if last < 10:
        return 10
    if last < 100:
        return min(100, 20 * (last // 20 + 1))
    if last < 250:
        return min(250, 100 + 30 * ((last - 100) // 30 + 1))
    if last < 500:
        return min(500, 250 + 50 * ((last - 250) // 50 + 1))
    return 500 + 100 * ((last - 500) // 100 + 1)


def _level_of(save: dict) -> int:
    level = save.get('level') or {}
    lv = level.get('lv')
    return lv if isinstance(lv, int) and lv >= 1 else 1


def gold_taken(save: dict, market: dict | None = None) -> bool:
    """原版 `goldTaken(m)`：等级还不够，免费黄金包还锁着。"""
    market = _market_of(save) if market is None else market
    return _level_of(save) < gold_need(market)


def base_left(save: dict, now_ms: int | None = None, market: dict | None = None) -> int:
    """原版 `baseLeft(m)`：基础包还有多久能领（毫秒，0 = 现在就能领）。"""
    market = _market_of(save) if market is None else market
    return max(0, (market.get('baseAt') or 0) + BASE_CD - _now(now_ms))


def free_count(save: dict, now_ms: int | None = None) -> int:
    """原版 `updateMarketDot()` 里的角标数：现在能免费领几个。"""
    market = market_state(save, now_ms)
    free = (0 if gold_taken(save, market) else 1) + (0 if base_left(save, now_ms, market) else 1)
    return free + len(market['offers']) - len(market['claimed'])


# ---------------------------------------------------------------- 领取

def _add_pack(save: dict, key: str, count: int = 1) -> None:
    pack_count = save.setdefault('packs', {})
    pack_count[key] = (pack_count.get(key) or 0) + count


def claim_offer(save: dict, index: int, now_ms: int | None = None, rng=None) -> dict:
    """领取货架上的第 `index` 个报价。

    返回 `{'ok', 'reason', 'key', 'state'}`；成功时 `key` 是领到的卡包
    （如 `'base:5'`），卡包已经加进 `save['packs']`。
    """
    now_ms = _now(now_ms)
    market = market_state(save, now_ms, rng)
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(market['offers']):
        return {'ok': False, 'reason': 'bad-index', 'key': None, 'state': market}
    key = market['offers'][index]
    if index in market['claimed']:
        return {'ok': False, 'reason': 'claimed', 'key': key, 'state': market}
    market['claimed'].append(index)
    kind = key.split(':')[0]
    # 前世回忆包 / 同名之缘包领过之后要记下来（回退到广告版存档时要用）
    if kind in ('past', 'namesake'):
        used = save.setdefault('freeUsed', [])
        if kind not in used:
            used.append(kind)
    _add_pack(save, key)
    return {'ok': True, 'reason': None, 'key': key, 'state': market}


def claim_base(save: dict, now_ms: int | None = None, rng=None) -> dict:
    """领取基础包（5 分钟冷却，一次 5 张）。"""
    now_ms = _now(now_ms)
    market = market_state(save, now_ms, rng)
    if base_left(save, now_ms, market):
        return {'ok': False, 'reason': 'cooldown', 'key': BASE_GIFT, 'state': market}
    market['baseAt'] = now_ms
    _add_pack(save, BASE_GIFT, BASE_GIFT_N)
    return {'ok': True, 'reason': None, 'key': BASE_GIFT, 'state': market}


def claim_gold(save: dict, now_ms: int | None = None, rng=None) -> dict:
    """领取等级里程碑的免费黄金名人包。"""
    now_ms = _now(now_ms)
    market = market_state(save, now_ms, rng)
    if gold_taken(save, market):
        return {'ok': False, 'reason': 'level', 'key': MARKET_FREE, 'state': market}
    market['goldClaimLevel'] = gold_need(market)
    _add_pack(save, MARKET_FREE)
    return {'ok': True, 'reason': None, 'key': MARKET_FREE, 'state': market}
