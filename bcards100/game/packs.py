"""抽卡体系（原版 100bcards 的 pack 系统 1:1 移植）。

对应原版 `analysis/game_original.js` 的这几段（行号即原文件行号）：

- 卡包定义与工具：`PACK_KINDS` / `packKind` / `packCards` / `packTiers`（7537~7650）
- 稀有度抽取：`rollCardTier` / `inverseRankMultiplier` / `RANK_SOURCES` /
  `famousPackPool` / `drawFamousPack` / `drawNamedCandidate` / `LONGEVITY_IDS` /
  `drawTierId` / `drawGifted` / `drawTierCandidate`（7643~7849）
- 剧情保底（drama）：`DRAMA_WINDOWS` ~ `advanceDrama`（7918~8107）
- 存档键校验与保底读取：`validKey` / `readPity` / `readUrPity`（8111~8133）
- 筛选包与开包：`filterAccepts` / `drawFiltered` / `pityWeights` / `urPityWeights` /
  `drawPityUR` / `drawFromPack` / `collectCard` / `drawPackRest`（10753~10896）

市场（货架）在 `game/market.py`，对应原版 11534~11600 与领取逻辑。

公开 API（签名稳定，接入层 `game/api.py` 依赖它）
--------------------------------------------
```python
draw_person(pack_key, save_state=None, rng=None) -> dict          # 下一张卡（person 字典）
open_pack(pack_key, save_state=None, rng=None)  -> {'cards': [person…], 'state': save}
owned_keys(save) -> set[str]                                      # 已收录的 'id:age'
```

`rng` 入参约定（`packs.py` / `market.py` 统一，见 `rng_sample`）
--------------------------------------------------------------
* 可传 `None`（模块默认 `random.Random()`）、`random.Random(seed)` / `SystemRandom()`、
  任意无参取样函数（如 `packs.mulberry32(seed)`），或任何带可调用 `.random` 的对象；
* 所有函数在入口处用 `rng_sample(rng)` 归一化成 `() -> float`，内部统一 `rng()`；
  因此**传实例、传函数都能用**，不会被当成函数再调用（历史 bug：
  `TypeError: 'Random' object is not callable`）。

约定
----
* 所有"随机"都通过 `rng` 参数注入（默认用模块内的 `random.Random()`）；原版用的
  `Math.random` 与 `crypto.getRandomValues` 在 Python 侧**各自对应一次 `rng()` 调用**。
  随机数的**调用顺序与次数**必须和原版逐字一致，否则分布会跑偏。
* 所有"按 id 决定"的量（身份、快照、属性、天赋、愿望）一律走 `game.identity` 等
  已完成模块，本模块不重算任何 id 派生量。
* `save` 字典（存档片段）用原版字段名：`keys/pity/pitySR/urPity/drama/gifted/packs/
  draws/trophy/wishHistory/cardWishes/level`；缺字段由 `normalize_save` 补默认值。
* 数据表来源见 `packdata/pack_*.json`（由 `dev/tools/pack_ref.mjs` 的 `dump`/`tiers`
  命令从原版运行时导出，未手抄）。
"""

from __future__ import annotations

import math
import random
import re
import unicodedata

from . import abilities, attributes, data, identity, places, rng as rngmod, wishes

# ---------------------------------------------------------------- 常量（原版同名）

TOTAL = data.TOTAL                                  # 100_000_000_000
TOTAL_BIG = TOTAL                                   # 原版 BigInt(TOTAL)
RECENT_WISH_LIMIT = data.RECENT_WISH_LIMIT          # 99
RARITIES = data.RARITIES
GIFT_BLOCKS = [tuple(block) for block in data.GIFT_BLOCKS]
GIFT_MULT = attributes.GIFT_MULT                    # 2654435761
GIFT_OFFSET = attributes.GIFT_OFFSET                # 7919
BUFFETT_ID = data.BUFFETT_ID

# 等级：只影响"基础权重"与 UR 保底（等级模块不在本模块内，这里保留原版常量）
LEVEL_START = [int(v) for v in data.LEVEL_START]    # [40000,10000,400,20,1]
LEVEL_FULL = [1000, 500, 100, 10, 1]                # 原版 BASE_CARD_WEIGHTS 初值
LEVEL_REFERENCE = 100
LEVEL_CELLS = 10
LEVEL_CHARGE = [1, 2, 5, 10, 50]

# 原版 `BASE_CARD_WEIGHTS` 在 `applyLevel()` 之后（lv=1）等于 LEVEL_START；
# packs.json 是在这一步之后导出的，所以其中"继承基础权重"的卡包都是 LEVEL_START。
LEVEL_ONE_WEIGHTS = list(LEVEL_START)

HISTORICAL_BONUS = 99
DRAW_WEIGHT = 0        # 下面用 pack_meta 的值覆盖（= TOTAL + 99*历史人数）
FAMOUS_UR_SHARE = 0.0  # 同上

DRAMA_WINDOWS = [
    {'low': 6, 'high': 7, 'minimum': 3, 'maximum': 6},
    {'low': 9, 'high': 9, 'minimum': 9, 'maximum': 12},
]
DRAMA_RESERVE_LEVELS = [0, 2, 4, 6, 7, 9]

# ---------------------------------------------------------------- 追加数据表

_BIRTH_GEO = data.load('pack_birth_geo')
BIRTH_GROUPS = _BIRTH_GEO['groups']
BIRTH_GROUP_WEIGHTS = [(w, g) for w, g in _BIRTH_GEO['weights']]
BIRTH_GEOGRAPHY_ACCEPT = _BIRTH_GEO['accept']

_PACK_META = data.load('pack_meta')
TRAIT_NAMES = _PACK_META['traitNames']
HISTORICAL_TIER_MASS = _PACK_META['tierMass']
FAMOUS_UR_SHARE = _PACK_META['famousUrShare']
DRAW_WEIGHT = _PACK_META['drawWeight']

RETIRED_HISTORICAL_IDS = [int(v) for v in data.load('pack_retired_ids')]
retired_historical_ids = frozenset(RETIRED_HISTORICAL_IDS)
_historical_ids = frozenset(row[0] for row in data.HISTORICAL_ROWS)

LONGEVITY_IDS = data.load('pack_longevity_ids')
REGIONAL_RESERVES = data.load('pack_regional_reserves')

# HISTORICAL_TIERS[tier] = [(权重, id, 起始月龄, 跨度), …]
HISTORICAL_TIERS = [[tuple(entry) for entry in pool] for pool in data.load('pack_historical_tiers')]

# 原版 HISTORICAL_TIERS 里直接存了 identity 对象；Python 侧首次用到某档时再还原并缓存。
_TIER_POOLS: dict = {}


def tier_pool(tier: int) -> list:
    """某一档的历史卡池：[{'weight','identity','start','span'}, …]（与原版同序）。"""
    pool = _TIER_POOLS.get(tier)
    if pool is None:
        pool = [{'weight': weight, 'identity': identity.identity_of(person_id),
                 'start': start, 'span': span}
                for weight, person_id, start, span in HISTORICAL_TIERS[tier]]
        _TIER_POOLS[tier] = pool
    return pool

# ---------------------------------------------------------------- 存档片段

def normalize_save(save: dict | None = None, rng=None) -> dict:
    """补齐存档片段里本模块用到的字段（原地修改并返回同一个 dict）。"""
    save = {} if save is None else save
    save.setdefault('keys', [])
    save.setdefault('pity', {'off': False, 'boost': 0})
    save.setdefault('pitySR', {'off': False, 'boost': 0})
    save.setdefault('urPity', 0)
    save.setdefault('draws', 0)
    save.setdefault('gifted', [])
    save.setdefault('packs', {})
    save.setdefault('wishHistory', [])
    save.setdefault('cardWishes', {})
    save.setdefault('trophy', None)
    save.setdefault('drama', None)
    if save.get('drama') is None:
        # 全新存档：剧情保底的窗口要现抽（原版在 load() 里做，消耗 4 次随机）
        save['drama'] = drama_state(None, rng)
    if save.get('level') is None:
        save['level'] = {'lv': 1, 'charge': 0}
    return save


def _fresh_drama(save: dict, rng=None) -> dict:
    if save.get('drama') is None:
        save['drama'] = drama_state(None, rng)
    return save['drama']


# ---------------------------------------------------------------- 卡包工具


def level_weights(lv: int) -> list[float]:
    """原版 `levelWeights(lv)`：基础包的五档权重随等级变化。"""
    k = .045
    t = (1 - math.exp(-k * (lv - 1))) / (1 - math.exp(-k * (LEVEL_REFERENCE - 1)))
    return [LEVEL_START[i] ** (1 - t) * LEVEL_FULL[i] ** t for i in range(5)]


def pack_kind(key) -> dict:
    """原版 `packKind(key)`：`'cn:3'` → `PACK_KINDS['cn']`（找不到就用 base）。"""
    name = str(key).split(':')[0]
    return data.PACK_KINDS.get(name) or data.PACK_KINDS['base']


def pack_cards(key) -> int:
    """原版 `packCards(key)`：包里有几张卡（默认 1）。"""
    parts = str(key).split(':')
    if len(parts) < 2:
        return 1
    try:
        value = int(parts[1])
    except (TypeError, ValueError):
        return 1
    return value or 1


def kind_weights(kind: dict, lv: int = 1) -> list | None:
    """卡包的五档权重；继承基础权重的包在 lv≠1 时按等级重算。"""
    weights = kind.get('weights')
    if weights is None:
        return None
    if lv != 1 and list(weights) == LEVEL_ONE_WEIGHTS:
        return level_weights(lv)
    return weights


def pack_tiers(key) -> list[str]:
    """原版 `packTiers(key)`：这个包可能出现的稀有度键（'N','R',…）。"""
    kind = pack_kind(key)
    if kind.get('famous'):
        return [RARITIES[tier]['key'] for tier in [*kind['famous']['regularTiers'], 4]]
    weights = kind.get('weights') or []
    return [RARITIES[tier]['key'] for tier, weight in enumerate(weights) if weight]


def kind_filter(kind: dict):
    """原版 `kind.filter`。注意：主题包的 `test` 是函数，JSON 里存不下，
    导出后就成了空对象 `{}`；所以判"有没有筛选"必须看**键在不在**。"""
    return kind['filter'] if 'filter' in kind else None


def shelf_of(key) -> str:
    """原版 `shelfOf(key)`：这包在货架上的档位。"""
    return pack_kind(key).get('shelf') or 'normal'


def valid_pack_key(key) -> bool:
    """原版 `validPackKey(key)`：存档里合法的卡包键。"""
    if not isinstance(key, str):
        return False
    parts = key.split(':')
    kind = parts[0]
    if kind not in data.PACK_KINDS:
        return False
    cards = parts[1] if len(parts) > 1 else None
    extra = parts[2] if len(parts) > 2 else None
    if data.PACK_KINDS[kind].get('famous'):
        return cards == '1' and extra is None
    if extra is not None:
        return False
    try:
        return int(cards) in (1, 3, 5, 10)
    except (TypeError, ValueError):
        return False


def owned_packs(save: dict) -> list[str]:
    """原版 `ownedPacks()`：手上还有的卡包键（基础包排最前）。"""
    keys = [key for key, count in (save.get('packs') or {}).items() if count > 0]
    if 'base:1' in keys:
        return ['base:1', *[key for key in keys if key != 'base:1']]
    return keys


def supported_person_id(person_id: int) -> bool:
    return person_id == BUFFETT_ID or 1 <= person_id <= TOTAL


_KEY_RE = re.compile(r'^\d{1,12}:\d{1,4}$')


def valid_key(key) -> bool:
    """原版 `validKey(key)`：`id:age` 且 id/age 都在范围内。"""
    if not isinstance(key, str) or not _KEY_RE.match(key):
        return False
    person_id, age = (int(part) for part in key.split(':'))
    return supported_person_id(person_id) and age < 122 * 12 and person_id not in retired_historical_ids


def owned_keys(save: dict) -> set:
    """原版 `ownedHistoricalStages(keys)`：已收录的 `id:age` 集合。"""
    keys = (save or {}).get('keys') or []
    return {key for key in keys if valid_key(key)}


# 别名，方便对照原版命名
owned_historical_stages = owned_keys


# ---------------------------------------------------------------- 出生地分组


def birth_group(person: dict) -> int:
    """原版 `birthGroup(person)`：11 个出生大区之一（-1 = 不在表里）。"""
    if person['region'] == '东亚':
        return 3 if str(person['profile']).startswith('china') else 4
    try:
        return BIRTH_GROUPS.index(person['region'])
    except ValueError:
        return -1


def accepts_birth_date(person: dict, group: int, rng=None) -> bool:
    """原版 `acceptsBirthDate(person,group)`：这一期出生地在 group 的概率。"""
    rng = _rng(rng)
    return rng() < BIRTH_GEOGRAPHY_ACCEPT[person['birthPeriod']][group]


def roll_birth_group(rng=None) -> int:
    """原版 `rollBirthGroup()`：按人口质量抽一个出生大区。"""
    return rngmod.weighted(BIRTH_GROUP_WEIGHTS, _rng(rng))


# ---------------------------------------------------------------- 随机数


_DEFAULT_RNG = random.Random()


def rng_sample(rng):
    """把各种 `rng` 入参归一化成 `() -> float`（返回 `[0,1)` 的取值函数）。

    接受（**全部公开函数的 rng 入参都用这个约定**）：

    * `None` → 模块默认 `random.Random()`（进程内共用，等价原版 `Math.random`）；
    * `random.Random(seed)` / `random.SystemRandom()` 等 `Random` 实例 → 取其 `.random`；
    * 任意无参取值函数（如 `packs.mulberry32(seed)`、`lambda: ...`）→ 原样返回；
    * 任何带可调用 `.random` 的对象 → 取其 `.random`。

    其余情况（例如把 `random.Random` **类**本身、或 `int` 传进来）直接 `TypeError`，
    避免"把实例当函数调用"这种错误一路飘到 `TypeError: 'Random' object is not callable`。
    """
    if rng is None:
        return _DEFAULT_RNG.random
    if isinstance(rng, random.Random):          # 含 SystemRandom 等子类
        return rng.random
    if isinstance(rng, type):                   # 传了类（callable 但不是取样器）
        raise TypeError(f'rng 需要 Random 实例或无参取样函数，不能传类 {rng!r}')
    if callable(rng):
        return rng
    sample = getattr(rng, 'random', None)
    if callable(sample):
        return sample
    raise TypeError(f'rng 需要 Random 实例或无参取样函数，收到 {type(rng)!r}')


# 内部沿用短名
_rng = rng_sample


def mulberry32(seed: int):
    """参考随机源：与 `dev/tools/pack_ref.mjs` 里的 mulberry32 逐位一致。

    用于 Python ↔ Node 的**逐次**对比（同一个 seed 下两边抽到的卡应完全相同）。
    """
    state = seed & 0xFFFFFFFF

    def next_u32() -> int:
        nonlocal state
        state = (state + 0x6D2B79F5) & 0xFFFFFFFF
        t = rngmod.imul(state ^ (state >> 15), 1 | state) & 0xFFFFFFFF
        t = ((t + rngmod.imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return (t ^ (t >> 14)) & 0xFFFFFFFF

    def rng() -> float:
        return next_u32() / 4294967296

    rng.next_u32 = next_u32
    return rng


# ---------------------------------------------------------------- 名次反演（天赋位）


def inverse_rank_multiplier(value: int) -> int:
    """原版 `inverseRankMultiplier(value)`：模 TOTAL 的乘法逆元（扩展欧几里得）。"""
    coefficient, next_coefficient = 0, 1
    divisor, next_divisor = TOTAL_BIG, value
    while next_divisor:
        quotient = divisor // next_divisor
        divisor, next_divisor = next_divisor, divisor - quotient * next_divisor
        coefficient, next_coefficient = next_coefficient, coefficient - quotient * next_coefficient
    return (coefficient + TOTAL_BIG) % TOTAL_BIG


def _rank_sources() -> list:
    sources = [(a['offset'], inverse_rank_multiplier(a['multiplier'])) for a in abilities.ABILITIES]
    sources += [(a['offset'], inverse_rank_multiplier(a['multiplier'])) for a in data.ATTRIBUTE_DEFS]
    return sources


# 原版 `ABILITIES.concat(ATTRIBUTES).map(entry=>({offset,inverse}))`
RANK_SOURCES = _rank_sources()
# 原版 `RANK_SOURCES.slice(0,TRAITS.length)`：先天特质的部分
INNATE_RANK_SOURCES = RANK_SOURCES[:len(TRAIT_NAMES)]

# 原版 `GIFT_INVERSE=inverseRankMultiplier(GIFT_MULT)`
GIFT_INVERSE = inverse_rank_multiplier(GIFT_MULT)


def gift_id(slot: int) -> int:
    """原版 `giftId(slot)`：天赋槽位 → 人物 id。"""
    return ((slot - GIFT_OFFSET + TOTAL_BIG) % TOTAL_BIG) * GIFT_INVERSE % TOTAL_BIG + 1


gift_slot_at = attributes.gift_slot_at


# ---------------------------------------------------------------- 稀有度抽取


def roll_card_tier(weights, rng=None) -> int:
    """原版 `rollCardTier(weights)`：按权重抽一档稀有权。"""
    return rngmod.weighted([(weight, tier) for tier, weight in enumerate(weights)], _rng(rng))


def draw_snapshot(identity_of_person: dict, rng=None) -> dict:
    """原版 `drawSnapshot(identity)`：在身份允许的月龄里随机取一个快照。"""
    rng = _rng(rng)
    value = rng()
    special = identity.SPECIAL_PEOPLE.get(identity_of_person['id'])
    fixed = special.get('age') if special else None
    age = fixed if fixed is not None else math.floor(value * (identity_of_person['maxAge'] + 1))
    return identity.snapshot(identity_of_person, age)


def draw_tier_id(tier: int, rng=None) -> int:
    """原版 `drawTierId(tier)`：按名次反演抽一个注定是这一档的 id。"""
    rng = _rng(rng)
    if tier < 2 or rng() < .18:
        return 1 + math.floor(rng() * TOTAL)
    long_life = LONGEVITY_IDS[tier]
    if long_life and rng() < .17:
        return rngmod.pick(long_life, rng)
    source = rngmod.pick(INNATE_RANK_SOURCES if rng() < .64 else RANK_SOURCES, rng)
    minimum = RARITIES[tier + 1]['threshold'] if tier + 1 < len(RARITIES) else 0
    rank = minimum + 1 + math.floor(rng() * (RARITIES[tier]['threshold'] - minimum))
    rank_index = (rank - 1 - source[0] + TOTAL_BIG) % TOTAL_BIG
    return rank_index * source[1] % TOTAL_BIG + 1


def _gift_block(tier: int):
    for block in GIFT_BLOCKS:
        if block[0] == tier:
            return block
    return None


def draw_gifted(tier: int, group, owned, rng=None) -> dict | None:
    """原版 `drawGifted(tier,group,owned)`：SR 及以上从"天赋位"里取。"""
    rng = _rng(rng)
    block = _gift_block(tier)
    if block is None:
        return None
    person_id = gift_id(gift_slot_at(tier, rng()))
    ident = identity.identity_of(person_id)
    if ident['historical'] or (group is not None and (
            birth_group(ident) != group or not accepts_birth_date(ident, group, rng))):
        return None
    for _ in range(10):
        person = draw_snapshot(ident, rng)
        if person['tier'] == tier and not _is_owned(owned, person):
            return person
    for fraction in (.3, .5, .7, .9):
        person = identity.snapshot(ident, math.floor(ident['maxAge'] * fraction))
        if person['tier'] == tier and not _is_owned(owned, person):
            return person
    return None


def draw_tier_candidate(tier: int, group, owned, rng=None) -> dict | None:
    """原版 `drawTierCandidate(tier,group,owned)`：抽一张指定稀有度的卡。"""
    rng = _rng(rng)
    if tier >= 2 or (tier == 1 and group is not None and rng() < .7):
        return draw_gifted(tier, group, owned, rng)
    person_id = draw_tier_id(tier, rng)
    if person_id in retired_historical_ids:
        return None
    ident = identity.identity_of(person_id)
    if group is not None and (ident['historical'] or birth_group(ident) != group
                              or not accepts_birth_date(ident, group, rng)):
        return None
    person = draw_snapshot(ident, rng)
    return None if _is_owned(owned, person) else person


def _patch_career_fit() -> None:
    """兼容 shim：`abilities._career_fits()` 把 `CAREER_FIT` 的首项（本身已经就是
    天赋索引）当成名字去查 `ABILITY_INDEX_BY_NAME`，现代成年人走到这里就 KeyError。

    本模块不改别人的文件，只在导入时把**已经正确的**缓存预填进去（值与原版
    `ABILITY_INDEX_BY_NAME.get(name)` 完全一致，已逐项核对）。
    """
    fits = getattr(abilities, 'CAREER_FIT', ())
    if not fits or not isinstance(fits[0][0], int):
        return
    if getattr(abilities, 'CAREER_FIT_INDICES', None) is None:
        abilities.CAREER_FIT_INDICES = [
            {'i': index, 'fits': pattern, 'job': job} for index, pattern, job in fits]


_patch_career_fit()


def _patch_v8_shuffle() -> None:
    """兜底 shim：`attributes.v8_shuffle`（复刻 V8 `sort(()=>rng()-0.5)`）在**长列表**
    的 run 合并路径上偶尔会把内部 `temp` 的 0 写回数组（约 0.05% 的随机序列），
    结果不再是输入的一个排列——`gift_build` 拿到 0 就会 `TypeError`。

    本模块不改别人的文件，只在导入时包一层：结果不是排列时退回"保持原顺序"
    （对方模块自己文档里写明的降级行为），这样抽卡不会因为偶发畸形洗牌直接崩。

    复现（不装 shim 时）：``random_for(7000195, 0x91F70000)`` 之后
    ``v8_shuffle(attributes._gift_candidates()['talents'], rng)`` 的前几项会变成 0。
    """
    original = getattr(attributes, 'v8_shuffle', None)
    if original is None or getattr(original, '_packs_wrapped', False):
        return

    def safe_v8_shuffle(items, rng):
        data_in = list(items)
        out = original(data_in, rng)
        if len(out) == len(data_in) and sorted(map(id, out)) == sorted(map(id, data_in)):
            return out
        return data_in

    safe_v8_shuffle._packs_wrapped = True
    attributes.v8_shuffle = safe_v8_shuffle


_patch_v8_shuffle()


def _is_owned(owned, person: dict) -> bool:
    return bool(owned) and identity.person_key(person) in owned


# ---------------------------------------------------------------- 名人包


def famous_pack_pool(tiers, groups) -> list:
    """原版 `famousPackPool(tiers,groups)`：把历史卡池按人合并。"""
    people: dict = {}
    for tier in tiers:
        for entry in tier_pool(tier):
            ident, start, span = entry['identity'], entry['start'], entry['span']
            if ident['id'] in retired_historical_ids:
                continue
            if groups and birth_group(ident) not in groups:
                continue
            entry = people.get(ident['id'])
            if entry is None:
                entry = {'identity': ident, 'ages': [], 'months': 0}
                people[ident['id']] = entry
            entry['ages'].append({'start': start, 'span': span})
            entry['months'] += span
    return list(people.values())


_FAMOUS_PACK_POOLS: dict = {}


def famous_pack_pools(kind: dict) -> dict:
    key = id(kind)
    pools = _FAMOUS_PACK_POOLS.get(key)
    if pools is None:
        pools = {
            'ur': famous_pack_pool([4], kind.get('groups')),
            'regular': famous_pack_pool(kind['famous']['regularTiers'], kind.get('groups')),
        }
        _FAMOUS_PACK_POOLS[key] = pools
    return pools


def draw_famous_pack(kind: dict, rng=None) -> dict:
    """原版 `drawFamousPack(kind)`：名人包先抽人、再抽这段人生的月龄。"""
    rng = _rng(rng)
    pools = famous_pack_pools(kind)
    pool = pools['ur'] if rng() < kind['famous']['urChance'] else pools['regular']
    entry = pool[math.floor(rng() * len(pool))]
    offset = math.floor(rng() * entry['months'])
    stage = None
    for candidate in entry['ages']:
        if offset < candidate['span']:
            stage = candidate
            break
        offset -= candidate['span']
    return identity.snapshot(entry['identity'], stage['start'] + offset)


def draw_named_candidate(tier: int, weights, owned, groups, rng=None) -> dict | None:
    """原版 `drawNamedCandidate(tier,weights,owned,groups)`：偶然抽到历史名人。"""
    rng = _rng(rng)
    if not weights[tier] or not HISTORICAL_TIER_MASS[tier]:
        return None
    # 原版此处还推导了一个 `chance`（= 档位质量 * 名人加成 * 总权重 / …），
    # 但紧接着就用固定的绝对概率闸门，推导结果并不参与判定，故略去。
    threshold = ([0, .00002, .002, .05][tier] if tier < 4 else min(1, FAMOUS_UR_SHARE * 10))
    if rng() >= threshold:
        return None
    pool = [entry for entry in tier_pool(tier)
            if not groups or birth_group(entry['identity']) in groups]
    if not pool:
        return None
    pairs = [(entry['weight'], entry) for entry in pool]
    for _ in range(60):
        entry = rngmod.weighted(pairs, rng)
        person = identity.snapshot(entry['identity'],
                                  entry['start'] + math.floor(rng() * entry['span']))
        if not _is_owned(owned, person):
            return person
    return None


# ---------------------------------------------------------------- 剧情分（drama）

_DRAMA_STRIP = re.compile(r"[\s·・.'’\-]")
_REPEAT_PAIR = re.compile(r'(.{2,})\1')


def normalize_name(name: str) -> str:
    """原版 `normalizeName(name)`：NFKC + 去掉空白与间隔符 + 小写。"""
    return _DRAMA_STRIP.sub('', unicodedata.normalize('NFKC', name)).lower()


famous_names = {normalize_name(row[1]) for row in data.HISTORICAL_ROWS}
vivid_bynames = frozenset(['岩雀', '赤石', '小鹿', '北风', '芦苇', '细雨', '白羽', '星火', '稻香',
                           '雨季', '白鹭', '河湾', '木棉', '玉米', '雨水', '白云', '山谷', '白石'])


def name_drama(person: dict) -> int:
    """原版 `nameDrama(person)`：名字本身有多戏剧性。"""
    if person.get('historical'):
        return 0
    full = normalize_name(person['name'])
    if full in famous_names:
        return 3
    parts = person['name'].split('·')
    if len(set(parts)) < len(parts):
        return 3
    if _REPEAT_PAIR.search(full):
        return 2
    if len(parts) > 1 and any(part in vivid_bynames for part in parts):
        return 1
    return 0


_SERIAL_RUN3 = re.compile(r'(\d)\1{3,}')
_SERIAL_HIGH = re.compile(r'(\d{2})\1\1\1|(\d{3})\2\2|123321|314159|5201314')
_SERIAL_MID = re.compile(r'(\d{2})\1\1|(\d{3})\2|12121|89898|24680|13579|8888|6666')
_SERIAL_LOW = re.compile(r'(\d{2})\1|1314|520520|250250|6767')


def serial_drama(person_id: int) -> int:
    """原版 `serialDrama(id)`：id 里的连号/回文/谐音。"""
    digits = str(person_id)
    score = 0
    for match in _SERIAL_RUN3.finditer(digits):
        score = max(score, min(3, len(match.group(0)) - 3))
    for i in range(len(digits) - 3):
        for length in range(4, 8):
            if i + length > len(digits):
                break
            run = digits[i:i + length]
            if '0123456789'.find(run) >= 0 or '9876543210'.find(run) >= 0:
                score = max(score, min(3, length - 3))
            if length >= 5 and run == run[::-1]:
                score = max(score, 2 if length >= 7 else 1)
    if _SERIAL_HIGH.search(digits):
        score = max(score, 3)
    elif _SERIAL_MID.search(digits):
        score = max(score, 2)
    elif _SERIAL_LOW.search(digits):
        score = max(score, 1)
    return score


def wish_drama(person: dict) -> int:
    """原版 `wishDrama(person)`：愿望和处境的反差。"""
    body, intellect, happiness, fame = (item['score'] for item in person['attributes'][:4])
    remaining, life = person.get('remaining'), person.get('life')
    wish_kind, age = person.get('wishKind'), person['age']
    if not wish_kind:
        return 0
    future = wish_kind in ('longLife', 'familyLives', 'stayTogether', 'seeFuture', 'returnHome', 'growUp')
    if remaining is not None:
        if remaining <= 12 and future:
            return 9 if remaining <= 1 else 8 if remaining <= 3 else 5
        if remaining <= 36 and wish_kind in ('longLife', 'growUp', 'stayTogether'):
            return 3
        if remaining <= 6 and wish_kind in ('heal', 'care'):
            return 5 if body <= 20 else 3
        if remaining <= 6 and wish_kind in ('money', 'recognition'):
            return 3
        if life is not None and life >= 1128 and age >= 1080 and wish_kind == 'longLife':
            return 2
    if wish_kind == 'quiet' and fame >= 95:
        return 4 if fame >= 119 else 3
    if wish_kind == 'strength' and body <= 12:
        return 3 if body <= 4 else 2
    if wish_kind == 'recognition' and fame <= 12 and intellect >= 80:
        return 3
    if wish_kind == 'learn' and intellect <= 9:
        return 2
    if wish_kind == 'food' and happiness <= 20:
        return 1
    return 0


def talent_drama(person: dict) -> int:
    """原版 `talentDrama(person)`：稀世天赋与职业错位。"""
    if person.get('historical'):
        return 0
    score = 0
    for tag in person['tags']:
        if tag.get('early'):
            score = max(score, min(6, 3 + tag['tier']))
    talent = abilities.career_talent(person['tags'], person['year'], person['age'])
    if talent and not talent['fits'].search(person['role']):
        score = max(score, min(6, 2 + talent['tag']['tier']))
    return score


def drama_score(person: dict) -> int:
    """原版 `dramaScore(person)`：一张卡的"戏剧性"分值（0~10）。"""
    scores = [attribute['score'] for attribute in person['attributes']]
    body, intellect, happiness, fame, looks, luck = scores[:6]
    high, low = max(scores), min(scores)
    life, remaining, age = person.get('life'), person.get('remaining'), person['age']
    wish_kind, tags = person.get('wishKind'), person['tags']
    score = name_drama(person) + serial_drama(person['id']) + wish_drama(person) + talent_drama(person)
    if high >= 99 and low <= 4:
        score += 3
    elif high >= 95 and low <= 8:
        score += 2
    elif (high >= 88 and low <= 14) or (happiness >= 78 and body <= 28) or (intellect >= 84 and fame <= 22):
        score += 1
    elif (looks >= 93 and luck <= 10) or (luck >= 96 and happiness <= 8):
        score += 1

    if life is not None:
        if life <= 24 and age < 12 and len(tags) >= 2:
            score += 3 + min(2, len(tags) - 2)
        if happiness >= 99 and remaining is not None and remaining <= 12:
            score += (5 if age < 360 else 4) if remaining <= 3 else 3
        if life >= 984 and body <= 38:
            score += 3 if body <= 10 else 2 if body <= 23 else 1
        if 72 <= life <= 360 and body >= 70:
            score += 2 if body >= 91 else 1
        if remaining is not None and remaining <= 3 and age >= 72:
            score += 1
    if happiness <= 26 and wish_kind in ('stayTogether', 'familyLives', 'returnHome', 'quiet', 'play'):
        score += 1
    if age >= 768 and happiness >= 78:
        score += 1
    return min(score, 10)


def drama_roll(low: int, high: int, rng=None) -> int:
    """原版 `dramaRoll(low,high)`：闭区间整数。"""
    return low + math.floor(_rng(rng)() * (high - low + 1))


def valid_drama_queue(keys) -> list:
    """原版 `validDramaQueue(keys)`：待兑现的名人卡键（必须是历史人物）。"""
    if not isinstance(keys, (list, tuple)):
        return []
    return [key for key in keys
            if valid_key(key) and int(str(key).split(':')[0]) in _historical_ids]


def drama_state(raw=None, rng=None) -> dict:
    """原版 `dramaState(raw)`：剧情保底的两个窗口状态。"""
    raw = raw or {}
    left_raw = raw.get('left') or []
    targets_raw = raw.get('targets') or []
    left, targets = [], []
    for i, window in enumerate(DRAMA_WINDOWS):
        value = left_raw[i] if i < len(left_raw) else None
        ok = isinstance(value, int) and not isinstance(value, bool) and 0 < value <= window['maximum']
        left.append(value if ok else drama_roll(window['minimum'], window['maximum'], rng))
    for i, window in enumerate(DRAMA_WINDOWS):
        value = targets_raw[i] if i < len(targets_raw) else None
        ok = isinstance(value, int) and not isinstance(value, bool) and window['low'] <= value <= window['high']
        targets.append(value if ok else drama_roll(window['low'], window['high'], rng))
    return {'left': left, 'targets': targets, 'queue': valid_drama_queue(raw.get('queue'))}


def required_drama(state: dict) -> int:
    """原版 `requiredDrama(state)`：这一包必须兑现的戏剧性下限。"""
    return max([0, *[target for target, left in zip(state['targets'], state['left']) if left == 1]])


def reserve_level(drama: int) -> int:
    """原版 `reserveLevel(drama)`：兜底快照表的档位（0~5）。"""
    for index, level in enumerate(DRAMA_RESERVE_LEVELS):
        if level >= drama:
            return index
    return 0


def advance_drama(state: dict, person: dict, queue, rng=None) -> dict:
    """原版 `advanceDrama(state,person,queue)`：这一包之后窗口怎么走。"""
    rng = _rng(rng)
    score = drama_score(person)
    completed = [score >= (state['targets'][i] if left == 1 else DRAMA_WINDOWS[i]['low'])
                 for i, left in enumerate(state['left'])]
    left = [drama_roll(window['minimum'], window['maximum'], rng) if completed[i]
            else max(1, state['left'][i] - 1) for i, window in enumerate(DRAMA_WINDOWS)]
    targets = [drama_roll(window['low'], window['high'], rng) if completed[i]
               else state['targets'][i] for i, window in enumerate(DRAMA_WINDOWS)]
    return {'left': left, 'targets': targets, 'queue': queue}


# ---------------------------------------------------------------- 保底


def read_pity(pity, cap: float, keys) -> dict:
    """原版 `readPity(p,cap,keys)`：老存档没有保底字段时按"关掉"处理。"""
    if isinstance(pity, dict) and not pity.get('off'):
        boost = pity.get('boost')
        try:
            boost = float(boost) if boost is not None else 0.0
        except (TypeError, ValueError):
            boost = 0.0
        return {'off': False, 'boost': max(0.0, min(cap, boost))}
    return {'off': True if pity else len(keys) > 0, 'boost': 0.0}


def read_ur_pity(value, keys, gifted) -> int:
    """原版 `readUrPity(value,keys,gifted)`：UR 保底计数（-1 = 已用过首 UR 加成）。"""
    if value == -1 or (isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 500):
        return value
    gifts = set(gifted or [])
    for key in keys:
        if key in gifts:
            continue
        if valid_key(key) and identity.load_person(key)['tier'] == 4:
            return -1
    return 0


def pity_weights(weights, save: dict) -> list:
    """原版 `pityWeights(w)`：新手 R/SR 保底加权。"""
    if not weights[0]:
        return weights
    total = sum(weights)
    out = list(weights)
    for field, tier in (('pity', 1), ('pitySR', 2)):
        pity = save.get(field)
        if not pity or pity.get('off') or not pity.get('boost'):
            continue
        move = min(out[0], total * pity['boost'])
        out[0] -= move
        out[tier] += move
    return out


def ur_pity_weights(weights, lv: int, save: dict) -> list:
    """原版 `urPityWeights(weights,lv)`：满级后 UR 保底把权重往 UR 挪。"""
    if lv < LEVEL_REFERENCE or (save.get('urPity') or 0) <= 0:
        return weights
    total = sum(weights)
    ur = weights[4]
    other = total - ur
    if other <= 0:
        return weights
    move = min(other, total * save['urPity'] / 500)
    scale = (other - move) / other
    return [ur + move if tier == 4 else weight * scale for tier, weight in enumerate(weights)]


def draw_pity_ur(owned, groups=None, accepts=None, rng=None) -> dict:
    """原版 `drawPityUR(owned,groups,accepts)`：把已抽到的 UR 保住。"""
    rng = _rng(rng)
    accepts = accepts or (lambda person: True)
    pool = tier_pool(4)
    offset = math.floor(rng() * len(pool))
    fallback = None
    for n in range(len(pool)):
        entry = pool[(offset + n) % len(pool)]
        person = identity.snapshot(entry['identity'],
                                  entry['start'] + math.floor(rng() * entry['span']))
        if _is_owned(owned, person):
            continue
        if person['tier'] != 4:
            continue
        if (not groups or birth_group(person) in groups) and accepts(person):
            return person
        if fallback is None:
            fallback = person
    if fallback is not None:
        return fallback
    return draw_person_by_id(11451419198, rng)


def draw_person_by_id(person_id: int, rng=None) -> dict:
    """原版 `drawPerson(id)`。"""
    return draw_snapshot(identity.identity_of(person_id), rng)


def pack_pity_progress(save: dict) -> dict:
    """原版 `packPityProgress()`：等级进度（开包时按卡档推进）。"""
    level = save.get('level') or {'lv': 1, 'charge': 0}
    return {'lv': level.get('lv', 1), 'charge': level.get('charge', 0)}


def advance_pack_pity(progress: dict, tier: int, save: dict) -> None:
    """原版 `advancePackPity(progress,tier)`：UR 保底计数与等级进度。"""
    if tier == 4:
        save['urPity'] = -1
    elif progress['lv'] >= LEVEL_REFERENCE and (save.get('urPity') or 0) >= 0:
        save['urPity'] = min(500, (save.get('urPity') or 0) + 1)
    charge = progress.get('charge', 0) + LEVEL_CHARGE[tier]
    progress['lv'] += charge // LEVEL_CELLS
    progress['charge'] = charge % LEVEL_CELLS


def pity_after_pack(people, save: dict) -> None:
    """原版 `pityAfterPack(people)`：整包抽完之后推进 R/SR 保底。"""
    best = max(person['tier'] for person in people)
    for field, tier, step, cap in (('pity', 1, .2, .8), ('pitySR', 2, .02, .5)):
        pity = save.get(field)
        if not pity or pity.get('off'):
            continue
        if best >= tier:
            save[field] = {'off': True, 'boost': 0}
            continue
        if (save.get('draws') or 0) >= 2:
            pity['boost'] = min(cap, (pity.get('boost') or 0) + step)


# ---------------------------------------------------------------- 卡包内筛选（国家/时代/主题）

# 主题包的 `test` 在原版是函数，JSON 里存不下，这里按包键还原（与原版逐字一致）。
def _attr_at_least(index: int, minimum: int = 85):
    return lambda person: person['attributes'][index]['score'] >= minimum


_WARRIOR_ROLE = re.compile('兵|武士|战士|骑士|卫士|弓手|军')
FILTER_TESTS = {
    'genius': _attr_at_least(1),
    'beauty': _attr_at_least(4),
    'lucky': _attr_at_least(5),
    'strong': _attr_at_least(0),
    'happy': _attr_at_least(2),
    'warrior': lambda person: bool(_WARRIOR_ROLE.search(person['role'])),
}


def filter_accepts(flt: dict, ident: dict) -> bool:
    """原版 `filterAccepts(f,identity)`：这个人能不能进这个包。"""
    if 'from' in flt and ((flt.get('from') is not None and ident['birth'] < flt['from'])
                          or (flt.get('to') is not None and ident['birth'] >= flt['to'])):
        return False
    if flt.get('countries') and not ident.get('historical'):
        # 普通人的国籍看卡面
        if places.nation_of(ident) not in flt['countries']:
            return False
    else:
        if flt.get('profiles') and ident['profile'] not in flt['profiles']:
            return False
        if flt.get('places') and ident['place'] not in flt['places']:
            return False
    if 'female' in flt and ident['female'] != flt['female']:
        return False
    if flt.get('age') and ident['maxAge'] < flt['age'][0]:
        return False
    return True


def filter_ages(flt: dict, ident: dict, many: bool, rng=None) -> list:
    """原版 `filterAges(f,identity,many)`：这个包允许的月龄（顺序与次数保持一致）。"""
    rng = _rng(rng)
    if flt.get('age'):
        low = flt['age'][0]
        high = min(flt['age'][1], ident['maxAge'])
        return [low + math.floor(rng() * (high - low + 1)) for _ in range(4 if many else 1)]
    if many:
        return [math.floor(ident['maxAge'] * k) for k in (.3, .5, .7, .9)]
    return [math.floor(rng() * (ident['maxAge'] + 1))]


def _filter_test(kind_key: str, flt: dict):
    if kind_key in FILTER_TESTS:
        return FILTER_TESTS[kind_key]
    return flt.get('test')


def draw_filtered(kind: dict, weights, lv: int, keep_ur: bool, save: dict, rng=None,
                  kind_key: str | None = None) -> dict:
    """原版 `drawFiltered(kind,weights,lv,keepUR)`：带筛选的卡包（可能很慢）。"""
    rng = _rng(rng)
    flt = kind_filter(kind) or {}
    test = _filter_test(kind_key, flt)
    owned = owned_keys(save)
    fits = lambda person: (test is None or test(person))
    tries = 9000 if (test is not None or flt.get('age')) else 60000
    tier = roll_card_tier(weights, rng)
    while tier >= 0:
        if tier == 4 or (tier == 3 and rng() < .05):
            # 名人里符合这个包的人
            if flt.get('countries'):
                pool = [row for row in data.HISTORICAL_ROWS if row[11] in flt['countries']]
            else:
                narrow = {**flt, 'profiles': None, 'places': None}
                pool = [row for row in data.HISTORICAL_ROWS
                        if filter_accepts(narrow, identity.identity_of(row[0]))]
            n = 0
            while n < 40 and pool:
                ident = identity.identity_of(pool[math.floor(rng() * len(pool))][0])
                person = identity.snapshot(ident, filter_ages(flt, ident, False, rng)[0])
                if person['tier'] == tier and fits(person) and not _is_owned(owned, person):
                    return person
                n += 1
        block = _gift_block(tier)
        for _ in range(tries):
            if block:
                person_id = gift_id(gift_slot_at(tier, rng()))
            else:
                person_id = 1 + math.floor(rng() * TOTAL)
            ident = identity.identity_of(person_id)
            if ident['historical'] or not filter_accepts(flt, ident):
                continue
            for age in filter_ages(flt, ident, bool(block), rng):
                person = identity.snapshot(ident, age)
                if person['tier'] == tier and fits(person) and not _is_owned(owned, person):
                    return person
        if tier == 4 and keep_ur:
            age_range = flt.get('age')
            return draw_pity_ur(
                owned, None,
                lambda person: (filter_accepts(flt, person) and fits(person)
                                and (not age_range or age_range[0] <= person['age'] <= age_range[1])),
                rng)
        if not any(kind.get('weights', [])[:tier]):
            break
        tier -= 1
    return draw_from_pack('base:1', save, lv, rng)['person']


# ---------------------------------------------------------------- 一包一张


def draw_dramatic_pack(state: dict, seen_wishes, weights, recent_names=None, owned=None,
                       groups=None, keep_ur: bool = False, rng=None) -> dict:
    """原版 `drawDramaticPack(...)`：带剧情保底的抽卡核心。"""
    rng = _rng(rng)
    recent_names = recent_names or set()
    owned = owned or set()
    if not any(weight > 0 for weight in weights):
        weights = [1, 0, 0, 0, 0]
    tier = roll_card_tier(weights, rng)
    minimum = required_drama(state)
    if groups:
        allowed = [(weight, group) for weight, group in BIRTH_GROUP_WEIGHTS if group in groups]
        group = rngmod.weighted(allowed, rng)
    else:
        group = roll_birth_group(rng)
    named = draw_named_candidate(tier, weights, owned, groups, rng)
    queue = list(state['queue'])
    if named is not None:
        queue.append(identity.person_key(named))
    for i, key in enumerate(queue):
        person = identity.load_person(key)
        if (person['tier'] != tier or _is_owned(owned, person)
                or (groups and birth_group(person) not in groups)):
            continue
        if drama_score(person) < minimum:
            near_end = identity.snapshot(person, person['maxAge'])
            if near_end['tier'] != tier or drama_score(near_end) < minimum:
                continue
            del queue[i]
            return {'person': near_end, 'queue': queue}
        del queue[i]
        return {'person': person, 'queue': queue}
    if named is not None and tier == 4:
        # 原版：queue.splice(queue.indexOf(key),1)。indexOf 找不到时是 -1，
        # splice(-1,1) 会删掉最后一个元素——这里照抄这个边界行为。
        key = identity.person_key(named)
        index = queue.index(key) if key in queue else -1
        if queue:
            if index < 0:
                queue.pop()
            else:
                del queue[index]
        return {'person': named, 'queue': queue}

    seen = set(list(seen_wishes)[-RECENT_WISH_LIMIT:])
    preferred = minimum or (2 if rng() < .48 else 0)
    # 外地出生的人会被廉价地剔除，所以小地区会试到更多候选
    tried = 0
    for _ in range(8000):
        if tried >= 480:
            break
        person = draw_tier_candidate(tier, group, owned, rng)
        if person is not None:
            tried += 1
        if (person is None or person['tier'] != tier or person['name'] in recent_names
                or _is_owned(owned, person)):
            continue
        if drama_score(person) < preferred:
            if preferred < 6 or person.get('life') is None:
                continue
            late = identity.snapshot(person, person['maxAge'])
            if late['tier'] != tier or drama_score(late) < preferred:
                continue
            return {'person': wishes.available_wish(late, seen), 'queue': queue}
        return {'person': wishes.available_wish(person, seen), 'queue': queue}

    def fresh(items):
        return [key for key in items if key not in owned]

    level = reserve_level(preferred)
    reserve = fresh(REGIONAL_RESERVES[tier][group][level])
    if not reserve:
        for sub in REGIONAL_RESERVES[tier][group]:
            picked = fresh(sub)
            if picked:
                reserve = picked
                break
        else:
            reserve = []
    # 池子太薄：先放开出生地，再退到名人，再退一档稀有度
    if not reserve:
        flat = []
        for g, lists in enumerate(REGIONAL_RESERVES[tier]):
            if groups and g not in groups:
                continue
            for sub in lists:
                flat.extend(sub)
        reserve = fresh(flat)
    if not reserve and HISTORICAL_TIERS[tier]:
        pool = [entry for entry in tier_pool(tier)
                if not groups or birth_group(entry['identity']) in groups]
        if pool:
            pairs = [(entry['weight'], entry) for entry in pool]
            for _ in range(80):
                entry = rngmod.weighted(pairs, rng)
                person = identity.snapshot(entry['identity'],
                                           entry['start'] + math.floor(rng() * entry['span']))
                if not _is_owned(owned, person):
                    return {'person': person, 'queue': queue}
    if not reserve:
        if tier == 4 and keep_ur:
            return {'person': draw_pity_ur(owned, groups, None, rng), 'queue': queue}
        return draw_dramatic_pack(state, seen_wishes, [w if i < tier else 0 for i, w in enumerate(weights)],
                                  recent_names, owned, groups, False, rng)
    if minimum > 0:
        # 稀有档人少：翻遍所有允许的出生地，也看每个人的晚年
        flat = []
        for g, lists in enumerate(REGIONAL_RESERVES[tier]):
            if groups and g not in groups:
                continue
            for sub in lists:
                flat.extend(sub)
        pool = fresh(flat)
        offset = math.floor(rng() * len(pool)) if pool else 0
        for n in range(min(len(pool), 240)):
            person = identity.load_person(pool[(offset + n) % len(pool)])
            if person['name'] in recent_names:
                continue
            if drama_score(person) >= minimum:
                return {'person': wishes.available_wish(person, seen), 'queue': queue}
            if person.get('life') is not None:
                late = identity.snapshot(person, person['maxAge'])
                if (late['tier'] == tier and drama_score(late) >= minimum
                        and not _is_owned(owned, late)):
                    return {'person': wishes.available_wish(late, seen), 'queue': queue}
        # 小地区可能根本没有这一档的这类卡：先兑现剧情，从低一档取
        if tier > 1 and not (tier == 4 and keep_ur):
            return draw_dramatic_pack(state, seen_wishes,
                                      [w if i < tier else 0 for i, w in enumerate(weights)],
                                      recent_names, owned, groups, False, rng)
    start = math.floor(rng() * len(reserve))
    first = identity.load_person(reserve[start])
    if first['name'] not in recent_names:
        return {'person': wishes.available_wish(first, seen), 'queue': queue}
    for i in range(1, len(reserve)):
        person = identity.load_person(reserve[(start + i) % len(reserve)])
        if person['name'] not in recent_names:
            return {'person': wishes.available_wish(person, seen), 'queue': queue}
    return {'person': wishes.available_wish(first, seen), 'queue': queue}


def draw_from_pack(key, save: dict | None = None, lv: int | None = None, rng=None) -> dict:
    """原版 `drawFromPack(key,state,lv)`：抽下一张卡（含保底、剧情、重复跳过）。"""
    rng = _rng(rng)
    save = normalize_save(save, rng)
    state = _fresh_drama(save, rng)
    if lv is None:
        lv = (save.get('level') or {}).get('lv', 1)
    kind = pack_kind(key)
    if kind.get('famous'):
        return {'person': draw_famous_pack(kind, rng), 'queue': list(state['queue'])}
    weights = kind_weights(kind, lv)
    base_weights = pity_weights(weights, save)
    weights = ur_pity_weights(base_weights, lv, save)
    keep_ur = weights is not base_weights
    if kind_filter(kind) is not None:
        return {'person': wishes.available_wish(
                    draw_filtered(kind, weights, lv, keep_ur, save, rng,
                                  kind_key=str(key).split(':')[0]),
                    set(save['wishHistory'])),
                'queue': list(state['queue'])}
    # 原版：new Set(save.keys.slice(-99).map(key=>identityOf(Number(key.split(':')[0])).name))
    recent_names = set()
    for item in save['keys'][-99:]:
        try:
            recent_names.add(identity.identity_of(int(str(item).split(':')[0]))['name'])
        except (TypeError, ValueError):
            continue
    if not save.get('draws') and not save['keys']:
        # 新玩家的第一张卡永远是 N
        for _ in range(12):
            first = draw_dramatic_pack(state, save['wishHistory'], [1, 0, 0, 0, 0],
                                       recent_names, set(), kind.get('groups'), False, rng)
            if first['person']['tier'] == 0:
                return first
    got = draw_dramatic_pack(state, save['wishHistory'], weights, recent_names,
                             owned_keys(save), kind.get('groups'), keep_ur, rng)
    if got['person']['tier'] == 4 and rng() < .05:
        # 偶尔把 UR 换成那两个史前"撞脸"的人
        choices = []
        for person_id in (1635859085, 4469487301):
            for _ in range(8):
                person = draw_person_by_id(person_id, rng)
                if identity.person_key(person) not in save['keys']:
                    choices.append(person)
                    break
        if choices:
            return {'person': choices[math.floor(rng() * len(choices))], 'queue': got['queue']}
    return got


def collect_card(person: dict, queue, save: dict, rng=None) -> None:
    """原版 `collectCard(who,queue)`：收下一张卡的记账。"""
    key = identity.person_key(person)
    if key not in save['keys']:
        save['keys'].append(key)
    save['wishHistory'] = wishes.remember_wish(save['wishHistory'], person.get('wishId'))
    original = identity.load_person(key)['wishId']
    if person.get('wishId') and person['wishId'] != original:
        save['cardWishes'][key] = person['wishId']
    else:
        save['cardWishes'].pop(key, None)
    save['drama'] = advance_drama(save['drama'], person, queue, rng)


def draw_pack_rest(first: dict, queue, pack_key, save: dict, rng=None) -> list:
    """原版 `drawPackRest(first,queue,packKey)`：整包剩下的卡（模拟后回滚存档）。"""
    total = pack_cards(pack_key)
    if total <= 1:
        return []
    keep = {
        'keys': list(save['keys']),
        'wishHistory': list(save['wishHistory']),
        'cardWishes': dict(save['cardWishes']),
        'drama': {'left': list(save['drama']['left']), 'targets': list(save['drama']['targets']),
                  'queue': list(save['drama']['queue'])},
        'urPity': save.get('urPity'),
    }
    rest = []
    progress = pack_pity_progress(save)
    try:
        collect_card(first, queue, save, rng)
        advance_pack_pity(progress, first['tier'], save)
        for _ in range(1, total):
            nxt = draw_from_pack(pack_key, save, progress['lv'], rng)
            who = wishes.available_wish(nxt['person'], set(save['wishHistory']))
            collect_card(who, nxt['queue'], save, rng)
            advance_pack_pity(progress, who['tier'], save)
            rest.append({'key': identity.person_key(who), 'wishId': who.get('wishId'),
                         'queue': nxt['queue'], 'tier': who['tier']})
    finally:
        save.update(keep)
    return rest


# ---------------------------------------------------------------- 公开 API


def draw_person(pack_key, save_state: dict | None = None, rng=None) -> dict:
    """开一包得到的下一张卡（person 字典）。

    等价于原版 `createPending()` 的第一步：只调 `drawFromPack`（内部已经把
    愿望去重、剧情保底、重复跳过都做完了），不改动 `keys/wishHistory/drama`
    ——需要记账请用 `open_pack`。想固定随机数就传 `rng`（如
    `packs.mulberry32(seed)` 或 `random.Random(seed)`）。
    """
    rng = _rng(rng)
    save = normalize_save(save_state, rng)
    got = draw_from_pack(pack_key, save, None, rng)
    person = got['person']
    if kind_filter(pack_kind(pack_key)) is not None:
        return person  # draw_from_pack 里已经过 availableWish
    return wishes.available_wish(person, set(save['wishHistory']))


def open_pack(pack_key, save_state: dict | None = None, rng=None) -> dict:
    """开整包：返回 `{'cards': [person…], 'state': 存档片段}`。

    流程与 `createPending()` + `finishPack()` 一致：先抽第一张，再把整包剩下的
    卡在"模拟存档"里抽完（`drawPackRest`），最后按顺序记账（keys / wishHistory /
    cardWishes / drama / urPity / draws / pity / 等级进度 / 卡包数量）。
    """
    rng = _rng(rng)
    save = normalize_save(save_state, rng)
    first = draw_from_pack(pack_key, save, None, rng)
    person, queue = first['person'], first['queue']
    # 第一张卡由 drawFromPack 决定（filter 包与剧情包都已做过 availableWish）；
    # 多卡包剩下的卡在"模拟存档"里预抽（原版 drawPackRest），这里再按序记账。
    rest = draw_pack_rest(person, queue, pack_key, save, rng)

    progress = pack_pity_progress(save)
    save['draws'] = (save.get('draws') or 0) + 1
    collect_card(person, queue, save, rng)
    advance_pack_pity(progress, person['tier'], save)
    cards = [person]
    for entry in rest:
        who = wishes.apply_wish(identity.load_person(entry['key']), entry['wishId'])
        collect_card(who, entry['queue'], save, rng)
        advance_pack_pity(progress, who['tier'], save)
        cards.append(who)
    packs = save.get('packs') or {}
    if packs.get(pack_key):
        packs[pack_key] -= 1
        if not packs[pack_key]:
            del packs[pack_key]
    pity_after_pack(cards, save)
    return {'cards': cards, 'state': save}
