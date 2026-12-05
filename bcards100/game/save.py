"""存档结构（原版 `load()` / `storeSave()` 的纯函数移植）。

原版源码：`/home/dsh/100cards/analysis/game_original.js` 8108~8190 行。

原版把存档放在 `localStorage['human-archive-pixel-2']` 里：`storeSave()` 就是
`JSON.stringify(save)`，`load()` 则是"解析 + 一整套纠错"——凡是类型不对、越界、
互相矛盾（比如收藏了一个不存在的卡）的字段，一律丢掉或换成默认值，永远不抛错。
本模块只做**数据结构与规则**，不碰 localStorage / sqlite / 文件：持久化交给插件层。

对外四个函数：

    fresh_save()           原版新档默认值
    normalize(raw)         = 原版 load() 的全部校验/纠错规则
    export_save(save)      导出成 JSON 文本（键名与原版一致，可直接被原版读回）
    import_save(text)      = normalize(json.loads(text))

依赖说明：`load()` 里有三处要"把 key 还原成一张卡"才能判断——
  1. `wishHistory` 缺失时用近 99 张卡的愿望补齐；
  2. `urPity` 坏值时按"是否已拥有 UR"重算；
  3. `pending` 的戏剧值校验（`dramaScore(person) < requiredDrama(drama)` 就把待开卡包退回队列）。
这三处由 `load_person` / `drama_score` 两个**可注入的钩子**提供，默认懒加载
（`game.identity.load_person` / `game.packs.drama_score`；愿望改写直接用 `game.wishes`）。
钩子缺失时按"没有人物信息"降级处理，具体见各函数注释——这样在 `abilities.py` 之类
还没就绪的中间态下，本模块也不会因为 import 失败而整体不可用。
"""

from __future__ import annotations

import json
import math
import random as _random
import re

from . import data
# "id 是否受支持"这条规则礼物码解码也要用，只在 gift.py 里定义一份，这里直接复用
from .gift import supported_person_id
from .rng import to_i32

MASK32 = 0xFFFFFFFF

STORE_KEY = 'human-archive-pixel-2'    # 原版 `STORE`
BASE_START = 10                        # 原版 `BASE_START`：新档送 10 个基础包
RECENT_WISH_LIMIT = data.RECENT_WISH_LIMIT
BUFFETT_ID = data.BUFFETT_ID
PACK_KIND_KEYS = frozenset(data.PACK_KINDS)
HISTORICAL_IDS = frozenset(data.PEOPLE_BY_ID)          # 原版 `historicalById` 的键
WISH_COUNT = len(data.WISH_CATALOG) + 1                # 原版 `WISH_BY_ID.length`
_KEY_RE = re.compile(r'^[0-9]{1,12}:[0-9]{1,4}$')      # 原版 `/^\d{1,12}:\d{1,4}$/`

# 原版 `DRAMA_WINDOWS`：6~7 分每 3~6 包一次、9 分每 9~12 包一次
DRAMA_WINDOWS = (
    {'low': 6, 'high': 7, 'minimum': 3, 'maximum': 6},
    {'low': 9, 'high': 9, 'minimum': 9, 'maximum': 12},
)

# 原版 `RETIRED_HISTORICAL_IDS`（已从名人表里删掉的 id，永不再发）
RETIRED_HISTORICAL_IDS = frozenset({
    90189788103, 90386979787, 90474482106, 90486356005, 90489177262, 90509009366,
    90636987202, 90652735819, 90668086529, 90689199896, 90723367191, 90734854352,
    90783822461, 90825902599, 90887867582, 90895411161, 90895841949, 90902660305,
    90914445465, 90938970328, 90939393298, 90942356286, 90988442527, 91018407291,
    91022414894, 91037332948, 91067439901, 91087380743, 91094894187, 91130240695,
    91132184038, 91132881447, 91135038514, 91157260368, 91161790024, 91167939134,
    91204190907, 91224707894, 91247642109, 91254250415, 91254726037, 91260258971,
    91278222377, 91303540340, 91318421491, 91321495270, 91324722467, 91326966404,
    91358391797, 91386863284, 91411164287, 91426136360, 91426361622, 91438376003,
    91445326176, 91450171981, 91453755479, 91454154797, 91488366150, 91493002575,
    91497130807, 91497194616, 91524378795, 91526606431, 91527575275, 91547997435,
    91562461688, 91569727361, 91571620914, 91585992243, 91587013205, 91595213765,
    91638315230, 91642984613, 91650754425, 91659626291, 91662742839, 91663773801,
    91666670212, 91693908260, 91699650910, 91699979181, 91786827968, 91794755394,
    91832195574, 91885095490, 91912160815, 91921293430, 91948049593, 91950274191,
    91966782961, 92006071670, 92013854228, 92021160946, 92039938491, 92066881124,
    92076055109, 92081425096, 92085704354, 92103517767, 92119344972, 92127602460,
    92140684422, 92170136448, 92177273960, 92245392961, 92314544596, 92327023042,
    92337570834, 92369897477, 92439784667, 92549534862, 92570461026, 92603724326,
    92669856165, 92740359715, 92741515793, 92795136677, 92839091841, 92880778733,
    93160345075, 93384046867, 93447636071, 93475648361, 93534163587, 93601615821,
    93887925435, 93920562071, 94016335598, 94119600607, 94305380816, 94419192484,
    94802367688, 94986165579, 96441005963,})


# ---------------------------------------------------------------------------
# 基础校验（原版 8108~8160 行那批小函数）
# ---------------------------------------------------------------------------


def valid_key(key) -> bool:
    """原版 `validKey`：卡键必须是 `id:age`，id 合法、月龄 < 1464，且不是已退役的名人。"""
    # 用 fullmatch：Python 的 `$` 允许匹配结尾换行，JS 的 `$` 不允许，别用 match()
    if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
        return False
    person_id, age = (int(part) for part in key.split(':'))
    return supported_person_id(person_id) and age < 122 * 12 and person_id not in RETIRED_HISTORICAL_IDS


def _js_number(text) -> float:
    """JS `Number(str)`：这里只处理十进制/十六进制字面量，其余按 NaN。"""
    if text is None:
        return float('nan')
    stripped = text.strip()
    if not stripped:
        return 0.0
    try:
        return float(stripped)
    except ValueError:
        try:
            return float(int(stripped, 0))          # '0x10' → 16
        except ValueError:
            return float('nan')


def valid_pack_key(key) -> bool:
    """原版 `validPackKey`：`kind:卡片数[:额外]`，品类必须在 `PACK_KINDS` 里。

    名贵包只能 `kind:1`（且不能有第三段）；普通包只认 1/3/5/10 张。
    """
    if not isinstance(key, str):
        return False
    parts = key.split(':')
    kind = parts[0]
    cards = parts[1] if len(parts) > 1 else None
    extra = parts[2] if len(parts) > 2 else None
    if kind not in PACK_KIND_KEYS:
        return False
    if data.PACK_KINDS[kind].get('famous'):
        return cards == '1' and extra is None
    if cards is None:
        return False
    return _js_number(cards) in (1.0, 3.0, 5.0, 10.0)


def valid_pack(keys) -> bool:
    """原版 `validPack`：1 张或 5 张、每张都是合法卡键。"""
    return (isinstance(keys, (list, tuple)) and len(keys) in (1, 5)
            and all(valid_key(key) for key in keys))


def valid_drama_queue(keys) -> list:
    """原版 `validDramaQueue`：只保留"合法卡键且是名人"的 id。"""
    if not isinstance(keys, (list, tuple)):
        return []
    out = []
    for key in keys:
        if valid_key(key) and int(key.split(':')[0]) in HISTORICAL_IDS:
            out.append(key)
    return out


def pack_cards(key) -> int:
    """原版 `packCards`：`Number('kind:N'.split(':')[1]) || 1`。"""
    parts = str(key).split(':')
    value = _js_number(parts[1]) if len(parts) > 1 else float('nan')
    return int(value) if value and not math.isnan(value) else 1


def pack_kind(key) -> dict:
    """原版 `packKind`：取不到就用基础包。"""
    return data.PACK_KINDS.get(str(key).split(':')[0], data.PACK_KINDS['base'])


# ---------------------------------------------------------------------------
# 数值/类型判定的 JS 语义
# ---------------------------------------------------------------------------


def _is_integer(value) -> bool:
    """JS `Number.isInteger`。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _is_safe_integer(value) -> bool:
    """JS `Number.isSafeInteger`。"""
    return _is_integer(value) and abs(int(value)) <= 9007199254740991


def _js_to_int32(value) -> int:
    """JS 的 `value | 0`：字符串/布尔/null 也按 ToInt32 规则算。"""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        return to_i32(value)
    if isinstance(value, float):
        return 0 if not math.isfinite(value) else to_i32(int(value))
    if isinstance(value, str):
        number = _js_number(value)
        return 0 if not math.isfinite(number) else to_i32(int(number))
    return 0


def _js_truthy(value) -> bool:
    """JS 的真值判断（空对象/空数组都是真，这点和 Python 不同）。"""
    if value is None or value is False or value is _MISSING:
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        return value != ''
    return True


_MISSING = object()      # 对应 JS 的 undefined（JSON.stringify 会把这种键丢掉）


def _get(obj, key, default=_MISSING):
    """`obj?.key` / `obj?.[i]`：`obj` 不是对象/数组时按 undefined 处理。"""
    if isinstance(obj, dict):
        return obj.get(key, default)
    if isinstance(obj, (list, tuple)) and isinstance(key, int) and not isinstance(key, bool):
        return obj[key] if 0 <= key < len(obj) else default
    return default


def _entries(obj) -> list:
    """`Object.entries(x ?? {})`：数组按下标当键。"""
    if isinstance(obj, dict):
        return list(obj.items())
    if isinstance(obj, (list, tuple)):
        return [(str(i), value) for i, value in enumerate(obj)]
    return []


def _unique(values) -> list:
    """`[...new Set(values)]`：保留首次出现的顺序。"""
    seen = set()
    out = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _drop_missing(value):
    """递归去掉值为 undefined 的键（模拟 `JSON.stringify`）。"""
    if isinstance(value, dict):
        return {k: _drop_missing(v) for k, v in value.items() if v is not _MISSING}
    if isinstance(value, list):
        return [_drop_missing(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# 随机：原版 dramaState 缺值时会现摇（Math.random）
# ---------------------------------------------------------------------------


def ref_rng(seed: int = 12345):
    """可复现的随机源（LCG），与 `dev/tools/misc_ref.mjs` 的 seededRandom 逐位一致。"""
    state = [seed & MASK32]

    def rng() -> float:
        state[0] = (1664525 * state[0] + 1013904223) & MASK32
        return state[0] / 4294967296

    return rng


def drama_roll(low: int, high: int, rng) -> int:
    """原版 `dramaRoll`：`low + floor(rng()*(high-low+1))`。"""
    return low + int(math.floor(rng() * (high - low + 1)))


def drama_state(raw, rng=None) -> dict:
    """原版 `dramaState(raw)`：校验 `left`/`targets`，坏值就现摇一组（会消耗随机数）。"""
    rng = rng or _random.random
    left = []
    for i, window in enumerate(DRAMA_WINDOWS):
        value = _get(_get(raw, 'left'), i)
        if _is_integer(value) and 0 < value <= window['maximum']:
            left.append(int(value))
        else:
            left.append(drama_roll(window['minimum'], window['maximum'], rng))
    targets = []
    for i, window in enumerate(DRAMA_WINDOWS):
        value = _get(_get(raw, 'targets'), i)
        if _is_integer(value) and window['low'] <= value <= window['high']:
            targets.append(int(value))
        else:
            targets.append(drama_roll(window['low'], window['high'], rng))
    return {'left': left, 'targets': targets, 'queue': valid_drama_queue(_get(raw, 'queue'))}


def required_drama(state: dict) -> int:
    """原版 `requiredDrama`：还剩 1 包的那条窗口要多少戏剧值。"""
    values = [state['targets'][i] if state['left'][i] == 1 else 0 for i in range(len(state['left']))]
    return max([0, *values])


def read_pity(pity, cap, keys) -> dict:
    """原版 `readPity(p,cap,keys)`：保底加成 `boost` 夹在 `[0,cap]`。

    没有 `pity` 字段但有卡的老档 = 保底功能上线前的老玩家 → 直接关掉（`off:true`）。
    """
    if _js_truthy(pity) and isinstance(pity, dict) and not _js_truthy(pity.get('off')):
        boost = _js_number_value(pity.get('boost'))
        return {'off': False, 'boost': max(0.0, min(cap, boost))}
    return {'off': True if _js_truthy(pity) else len(keys) > 0, 'boost': 0}


def _js_number_value(value) -> float:
    """JS `Number(value) || 0`。"""
    if isinstance(value, bool):
        number = 1.0 if value else 0.0
    elif isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        number = _js_number(value)
    else:
        return 0.0
    return 0.0 if (math.isnan(number) or number == 0) else number


def read_ur_pity(value, keys, gifted, person_of=None):
    """原版 `readUrPity`：合法值原样返回，否则按"是否已拥有 UR"重算（-1 = 已拿过）。

    `person_of` 缺失（拿不到人物 tier）时按 0 处理，即"当作还没拿过"。
    """
    if not isinstance(value, bool):
        if isinstance(value, (int, float)) and value == -1:
            return -1
        if _is_integer(value) and 0 <= value <= 500:
            return int(value)
    if person_of is None:
        return 0
    gifts = set(gifted)
    for key in keys:
        if key in gifts:
            continue
        person = person_of(key)
        if person is not None and person.get('tier') == 4:
            return -1
    return 0


def read_gold_claim_level(market) -> int:
    """原版 `readGoldClaimLevel`：老档只有 `goldClaims`（每 10 级一次）时换算成等级。"""
    level = _get(market, 'goldClaimLevel')
    if _is_safe_integer(level) and level >= 0:
        return int(level)
    claims = _get(market, 'goldClaims')
    if _is_safe_integer(claims) and claims >= 0:
        return int(claims) * 10
    return 0


# ---------------------------------------------------------------------------
# 新档默认值 / 归一化
# ---------------------------------------------------------------------------


def fresh_save(rng=None) -> dict:
    """原版 `load()` 的 `fresh` 字面量（键顺序也照抄，方便和原版 JSON 对照）。"""
    return {
        'keys': [],
        'favorites': [],
        'pending': None,
        'draws': 0,
        'sound': True,
        'guideSeen': False,
        'wishHistory': [],
        'cardWishes': {},
        'drama': drama_state(None, rng),
        'packs': {'base:1': BASE_START},
        'baseLimited': True,
        'chests': 0,
        'pity': {'off': False, 'boost': 0},
        'pitySR': {'off': False, 'boost': 0},
        'urPity': 0,
        'currentPack': 'base:1',
        'market': None,
        'gifted': [],
        'pastLives': {},
        'nameOverrides': {},
        'freeUsed': [],
        'giftDay': None,
        'trophy': None,
        'level': {'lv': 1, 'charge': 0},
        'parked': {},
    }


def _cmap(obj, maximum) -> dict:
    """原版 `cmap`：奖杯计数表——键短于 12、值是 0…maximum-1 的安全整数，最多留 80 条。"""
    source = obj if (_js_truthy(obj) and isinstance(obj, (dict, list, tuple))) else {}
    out = {}
    for key, value in _entries(source):
        if len(str(key)) < 12 and _is_safe_integer(value) and value >= 0 and value < maximum:
            out[key] = int(value)
    return dict(list(out.items())[:80])


def _count(value) -> int:
    """原版 `cnt`：不是"非负安全整数"就按 0。"""
    return int(value) if (_is_safe_integer(value) and value >= 0) else 0


def _js_slice(text, limit: int) -> str:
    """`String.prototype.slice(0,n)`（按 UTF-16 码元算，这里直接用 Python 切片）。"""
    return text[:limit]


def _read_pending(p) -> dict | None:
    """原版 `readPending`：校验"预先抽好但还没揭示"的那一包。"""
    cards = _get(p, 'cards')
    if not valid_pack(cards):
        return None
    out = {
        'cards': list(cards)[:1],                      # 原版 `p.cards.slice(0,1)`
        'queue': valid_drama_queue(_get(p, 'queue')),
    }
    name = _get(p, 'name')
    out['name'] = _js_slice(name, 20) if isinstance(name, str) else _MISSING
    out['wishId'] = _get(p, 'wishId')                  # 原版不校验，可能是 null/undefined
    pack = _get(p, 'pack')
    out['pack'] = pack if valid_pack_key(pack) else 'base:1'
    rest = _get(p, 'rest')
    if (isinstance(rest, (list, tuple)) and len(rest) < 10
            and all(_valid_rest_item(item) for item in rest)):
        out['rest'] = [
            {
                'key': _get(item, 'key'),
                'wishId': _get(item, 'wishId'),
                'queue': valid_drama_queue(_get(item, 'queue')),
                'tier': int(_get(item, 'tier')),
            }
            for item in rest
        ]
    else:
        out['rest'] = _MISSING                          # 原版是 undefined
    return out


def _valid_rest_item(item) -> bool:
    """原版 `c=>c&&validPack([c.key])&&Number.isInteger(c.tier)`。"""
    if not _js_truthy(item):
        return False
    return valid_pack([_get(item, 'key')]) and _is_integer(_get(item, 'tier'))


# ---------------------------------------------------------------------------
# 人物钩子的默认实现（能懒加载就懒加载，加载不到就降级）
# ---------------------------------------------------------------------------


def _default_load_person():
    try:
        from .identity import load_person
    except Exception:          # abilities/attributes 还没移植完时不要炸
        return None
    return load_person


def _default_apply_wish():
    try:
        from .wishes import apply_wish
    except Exception:
        return None
    return apply_wish


def _default_available_wish():
    try:
        from .wishes import available_wish
    except Exception:
        return None
    return available_wish


def _default_drama_score():
    """`dramaScore` 在 `game/packs.py`（抽卡那摊）里，懒加载，拿不到就当没有。"""
    try:
        from .packs import drama_score
    except Exception:          # 抽卡模块还没合进来时不要炸
        return None
    return drama_score


def normalize(raw, rng=None, *, load_person=None, apply_wish=None,
              available_wish=None, drama_score=None) -> dict:
    """= 原版 `load()`：把任意（可能很脏的）存档字典纠错成合法存档。

    参数：
      `raw`            `json.loads` 出来的存档字典（`None` / 假值 → 新档）。
      `rng`            0 参随机源（`-> float in [0,1)`），只在 `drama` 缺/坏时用；
                       要跟原版逐位对比时传 `ref_rng(seed)`。
      `load_person`    `key -> person`；`drama_score` `person -> int`；
      `apply_wish` / `available_wish`  愿望改写（默认直接用 `game.wishes`）。

    钩子缺失时的降级：`wishHistory` 缺失时补 0、`urPity` 坏值按 0、`pending` 的戏剧值
    校验跳过（不会把待开卡包退回队列）。这三处都需要"把 key 还原成一张卡"。
    """
    if not _js_truthy(raw):
        return fresh_save(rng)
    # 原版的 `fresh` 字面量在 try 之前就被求值了（里面的 dramaState() 会消耗 4 个随机数），
    # 所以走"有存档"这条路时也要先空转一次，随机序列才对得上。
    drama_state(None, rng)
    if load_person is None:
        load_person = _default_load_person()
    if apply_wish is None:
        apply_wish = _default_apply_wish()
    if available_wish is None:
        available_wish = _default_available_wish()
    if drama_score is None:
        drama_score = _default_drama_score()

    # ---- 收藏的卡 ----
    keys_in = _get(raw, 'keys')
    keys = _unique([key for key in keys_in if valid_key(key)]) if isinstance(keys_in, (list, tuple)) else []
    present = set(keys)

    favorites_in = _get(raw, 'favorites')
    favorites = (_unique([key for key in favorites_in if isinstance(key, str) and key in present])
                 if isinstance(favorites_in, (list, tuple)) else [])

    def valid_wish(wish_id) -> bool:
        return _is_integer(wish_id) and 0 <= wish_id < WISH_COUNT

    card_wishes = {}
    for key, wish_id in _entries(_get(raw, 'cardWishes')):
        if key in present and valid_wish(wish_id) and wish_id > 0:
            card_wishes[key] = int(wish_id)

    history_in = _get(raw, 'wishHistory')
    if isinstance(history_in, (list, tuple)):
        wish_history = [int(wish_id) if valid_wish(wish_id) else 0
                        for wish_id in list(history_in)[-RECENT_WISH_LIMIT:]]
    else:
        # 老档没有 wishHistory：用最近 99 张卡的愿望现推（需要 loadPerson）
        wish_history = []
        for key in keys[-RECENT_WISH_LIMIT:]:
            person = load_person(key) if load_person else None
            if person is None:
                wish_history.append(0)
                continue
            if apply_wish is not None:
                person = apply_wish(person, card_wishes.get(key))
            wish_history.append(int(person.get('wishId') or 0))

    drama = drama_state(_get(raw, 'drama'), rng)

    # ---- 卡包 ----
    packs = {}
    for key, count in _entries(_get(raw, 'packs')):
        if valid_pack_key(key) and _is_integer(count) and count > 0:
            packs[key] = int(count)
    if _get(raw, 'baseLimited') is not True:
        # 基础包以前是无限的：每个老玩家都改成"限量 10 个"的那一版
        packs['base:1'] = BASE_START
    current_pack_in = _get(raw, 'currentPack')
    if valid_pack_key(current_pack_in) and packs.get(current_pack_in):
        current_pack = current_pack_in
    else:
        current_pack = next(iter(packs), None) or 'base:1'

    # ---- 市场 ----
    market = None
    rm = _get(raw, 'market')
    if _js_truthy(rm):
        offers = _get(rm, 'offers')
        if (isinstance(offers, (list, tuple)) and len(offers) == 6
                and all(valid_pack_key(offer) for offer in offers)):
            slot = _get(rm, 'slot')
            claimed_in = _get(rm, 'claimed')
            base_at = _get(rm, 'baseAt')
            if not (isinstance(base_at, (int, float)) and not isinstance(base_at, bool)
                    and math.isfinite(base_at)):
                base_at = 0
            market = {
                'slot': _js_slice(slot, 24) if isinstance(slot, str) else '',
                'offers': list(offers),
                'claimed': ([int(i) for i in claimed_in
                             if _is_integer(i) and 0 <= i < 6]
                            if isinstance(claimed_in, (list, tuple)) else []),
                'goldClaimLevel': read_gold_claim_level(rm),
                'baseAt': base_at,
            }

    # ---- 奖杯 ----
    trophy = None
    rt = _get(raw, 'trophy')
    if _js_truthy(rt) and isinstance(rt, (dict, list, tuple)):
        n_in = _get(rt, 'n')
        n_ok = _js_truthy(n_in) and isinstance(n_in, (dict, list, tuple))
        trophy = {'seen': _cmap(_get(rt, 'seen'), 20), 'n': _cmap(n_in, 1e9) if n_ok else None}
        if not _js_truthy(n_in):
            # 老档只有四个计数器
            trophy['legacy'] = {
                'market': _count(_get(rt, 'market')),
                'gifts': _count(_get(rt, 'gifts')),
                'ads': _count(_get(rt, 'ads')),
                'streak': _count(_get(rt, 'streak')),
            }
        kinds_in = _get(rt, 'kinds')
        trophy['kinds'] = ([kind for kind in kinds_in if isinstance(kind, str) and kind in PACK_KIND_KEYS][:200]
                           if isinstance(kinds_in, (list, tuple)) else [])
        day = _get(rt, 'day')
        trophy['day'] = _js_slice(day, 12) if isinstance(day, str) else ''

    # ---- 等级 ----
    rl = _get(raw, 'level')
    lv_in = _get(rl, 'lv')
    charge_in = _get(rl, 'charge')
    if (_is_safe_integer(lv_in) and lv_in >= 1
            and _is_integer(charge_in) and charge_in >= 0 and charge_in < 10):
        charge = int(charge_in)
        tints_in = _get(rl, 'tints')
        tints = ([max(0, min(4, _js_to_int32(tint))) for tint in list(tints_in)[:charge]]
                 if isinstance(tints_in, (list, tuple)) else [])
        level = {'lv': int(lv_in), 'charge': charge, 'tints': tints}
    else:
        level = {'lv': 1, 'charge': 0, 'tints': []}

    # ---- 杂项 ----
    free_in = _get(raw, 'freeUsed')
    free_used = ([key for key in free_in if isinstance(key, str) and len(key) < 20][:20]
                 if isinstance(free_in, (list, tuple)) else [])
    gift_day_in = _get(raw, 'giftDay')
    gift_day = None
    if _js_truthy(gift_day_in):
        day = _get(gift_day_in, 'day')
        count = _get(gift_day_in, 'count')
        if isinstance(day, str) and _is_integer(count):
            gift_day = {'day': _js_slice(day, 12), 'count': max(0, int(count))}

    def _named(table):
        """pastLives / nameOverrides：只留"卡还在 + 值是字符串"的条目，名字截 20 字。"""
        out = {}
        for key, name in _entries(_get(raw, table)):
            if key in present and isinstance(name, str):
                out[key] = _js_slice(name, 20)
        return out

    past_lives = _named('pastLives')
    name_overrides = _named('nameOverrides')

    gifted_in = _get(raw, 'gifted')
    gifted = ([key for key in gifted_in if isinstance(key, str) and key in present]
              if isinstance(gifted_in, (list, tuple)) else [])

    ur_pity = read_ur_pity(_get(raw, 'urPity'), keys, gifted, load_person)

    # ---- 预先抽好的卡包 ----
    pending = _read_pending(_get(raw, 'pending'))
    parked_in = _get(raw, 'parked')
    parked = {}
    if _js_truthy(parked_in) and isinstance(parked_in, (dict, list, tuple)):
        for key, item in _entries(parked_in):
            if not valid_pack_key(key):
                continue
            read = _read_pending(item)
            if read:
                parked[key] = read
    parked = dict(list(parked.items())[:80])

    if pending and load_person and available_wish and drama_score:
        # 待开卡包要满足当前戏剧值门槛，否则退回队列等以后再说
        person = apply_wish(load_person(pending['cards'][0]), pending.get('wishId')) \
            if apply_wish else load_person(pending['cards'][0])
        person = available_wish(person, set(wish_history))
        pending['wishId'] = person.get('wishId', _MISSING)
        if pending.get('rest') is _MISSING and pack_cards(pending['pack']) <= 1:
            pending['rest'] = []          # 原版这里就是 `pending.rest=[]`
        if (not pack_kind(pending['pack']).get('famous')
                and drama_score(person) < required_drama(drama)
                and not pending.get('rest')):
            carried = list(pending['queue']) + (list(pending['cards']) if person.get('historical') else [])
            drama['queue'] = _unique(list(drama['queue']) + carried)
            pending = None

    return _drop_missing({
        'keys': keys,
        'favorites': favorites,
        'wishHistory': wish_history,
        'cardWishes': card_wishes,
        'pending': pending,
        'draws': int(_get(raw, 'draws')) if (_is_safe_integer(_get(raw, 'draws')) and _get(raw, 'draws') >= 0) else 0,
        'sound': _get(raw, 'sound') is not False,
        'guideSeen': _get(raw, 'guideSeen') is True,
        'drama': drama,
        'packs': packs,
        'currentPack': current_pack,
        'market': market,
        'gifted': gifted,
        'pastLives': past_lives,
        'nameOverrides': name_overrides,
        'freeUsed': free_used,
        'giftDay': gift_day,
        'trophy': trophy,
        'level': level,
        'parked': parked,
        'baseLimited': True,
        'chests': int(_get(raw, 'chests')) if (_is_safe_integer(_get(raw, 'chests')) and _get(raw, 'chests') >= 0) else 0,
        'pity': read_pity(_get(raw, 'pity'), 0.8, keys),
        'pitySR': read_pity(_get(raw, 'pitySR'), 0.5, keys),
        'urPity': ur_pity,
    })


def _json_safe(value):
    """`JSON.stringify` 会把 NaN/Infinity 写成 `null`，Python 会直接报错，这里对齐。"""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def export_save(save: dict) -> str:
    """= 原版 `storeSave()`：把存档写成 JSON 文本（紧凑格式，键名与原版一致）。"""
    return json.dumps(_json_safe(save), ensure_ascii=False, separators=(',', ':'))


def import_save(text: str, rng=None, **hooks) -> dict:
    """= `normalize(json.loads(text))`；解析失败时原版会退回新档（并记 `storageIssue`）。"""
    try:
        raw = json.loads(text)
    except (TypeError, ValueError):
        return fresh_save(rng)
    return normalize(raw, rng, **hooks)
