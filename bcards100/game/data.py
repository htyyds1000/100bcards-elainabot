"""原版数据表的加载器。

`packdata/*.json` 由 `/home/dsh/100cards/dev/tools/dump_data.mjs` 从原版 JS 的**运行时**
导出（不是手抄），因此结构就是原版代码实际使用的结构：直接按原版的读法取用即可。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PACKDATA = Path(__file__).resolve().parent.parent / 'packdata'


@lru_cache(maxsize=None)
def load(name: str):
    """读取 packdata/<name>.json（带缓存，进程内只解析一次）。"""
    path = PACKDATA / f'{name}.json'
    with path.open('r', encoding='utf-8') as fp:
        return json.load(fp)


# ---- 基础常量 ----
CONSTS = load('consts')
TOTAL = CONSTS['TOTAL']                      # 100_000_000_000
TOTAL_TICKETS = TOTAL
RECENT_WISH_LIMIT = CONSTS['RECENT_WISH_LIMIT']
BASE_CARD_WEIGHTS = CONSTS['BASE_CARD_WEIGHTS']
GIFT_BLOCKS = CONSTS['GIFT_BLOCKS']
SCORE_A = CONSTS['SCORE_A']
SCORE_Q = CONSTS['SCORE_Q']
CARD_SCORE_THRESHOLDS = CONSTS['CARD_SCORE_THRESHOLDS']
TIER_X = [float('inf') if v is None else v for v in CONSTS['TIER_X']]
GOMPERTZ_B = CONSTS['GOMPERTZ_B']
GOMPERTZ_MODE_SHIFT = CONSTS['GOMPERTZ_MODE_SHIFT']
PRESENT_MONTH = CONSTS['PRESENT_MONTH']
N_SCORE_X = CONSTS['N_SCORE_X']
HISTORICAL_CATEGORIES = CONSTS['HISTORICAL_CATEGORIES']
LEVEL_START = CONSTS['LEVEL_START']

RARITIES = load('rarities')                  # [{key,threshold,label,rank,short}]
ATTRIBUTE_DEFS = load('attributes')          # [{name,multiplier,offset}]
PACK_KINDS = load('packs')                   # {key: {name,groups,weights,lon,sky,filter,shelf,...}}
EPOCHS = load('epochs')
BIRTH_ANCHORS = load('birth_anchors')
BIRTH_PERIODS_RAW = load('birthperiods')
REGIONS = load('regions')
REGIONAL_WEIGHTS = load('regional_weights')
PROFILES = load('profiles')
NAME_POOLS = load('name_pools')
PROFILE_JOBS_RAW = load('profile_jobs')
MODERN_JOBS_RAW = load('modern_jobs')
SETTLED_JOBS = [(w, role) for w, role in load('settled_jobs')]
EARLY_MODERN_JOBS = [(w, role) for w, role in load('early_modern_jobs')]
NATIONS = load('nations')
PLACE_NATIONS = load('place_nations')
NATION_TL = load('nation_tl')
LOCAL_TIMELINES = load('local_timelines')
OCC_NAMES = load('occ_names')
OCC_CODES = load('occ_codes')
CHIANG_ROLES = load('chiang_roles')
WU_ZETIAN_ROLES = load('wu_roles')
FAMOUS_TALENT_POOLS = load('famous_talent_pools')
FAMOUS_OCCUPATION_POOLS = load('famous_occupation_pools')
FAMOUS_FALLBACK = load('famous_fallback')
HISTORICAL_EDITORIAL_TALENTS = load('historical_editorial_talents')
HISTORICAL_PROFILES = load('historical_profiles')
HISTORICAL_OCCUPATIONS = load('historical_occupations')
WISH_CATALOG = load('wish_catalog')
WISH_GROUPS = load('wish_groups')

# ---- 天赋表（220 项，索引即卡面上的 tag.i）----
ABILITIES = load('abilities')
ABILITY_INDEX_BY_NAME = {a['name']: i for i, a in enumerate(ABILITIES)}

# ---- 名人（1982 行；行结构与原版 HISTORICAL_ROWS 一致）----
HISTORICAL_ROWS = load('people')
PEOPLE_BY_ID = {row[0]: row for row in HISTORICAL_ROWS}
FAME_ORDER = load('historical_fame_order')
FAME_INDEX = {pid: i for i, pid in enumerate(FAME_ORDER)}

CHIANG_ID = 88202537867
BUFFETT_ID = 100_000_000_001


def occupation_of(person_id: int):
    return HISTORICAL_OCCUPATIONS.get(str(person_id))


def editorial_talents(person_id: int):
    return HISTORICAL_EDITORIAL_TALENTS.get(str(person_id))


def historical_profile(person_id: int):
    return HISTORICAL_PROFILES.get(str(person_id))
