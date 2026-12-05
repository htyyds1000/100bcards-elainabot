"""国家 / 时代标签：「哪国人」「什么时期」（原版 nationOf / originOf / eraFor）。"""

from __future__ import annotations

from . import data
from .rng import random_for

NATION_ALIAS = {'TW': 'CN', 'HK': 'CN', 'MO': 'CN', 'KP': 'KR'}

TIMELINE_BY_COUNTRY = {
    'CN': 'china', 'JP': 'japan', 'EG': 'egypt', 'IT': 'italy', 'GR': 'greece',
    'IQ': 'mesopotamia', 'IR': 'iran', 'GB': 'britain', 'FR': 'france',
    'KR': 'korea', 'KP': 'korea',
}

TIMELINE_BY_PLACE = {
    '日本列岛': 'japan', '尼罗河流域': 'egypt', '意大利半岛': 'italy', '两河流域': 'mesopotamia',
    '伊朗高原': 'iran', '恒河平原': 'northIndia', '印度河流域': 'indus', '南印度沿岸': 'southIndia',
    '德干高原南缘': 'southIndia', '中美洲': 'mesoamerica', '墨西哥高原': 'mesoamerica',
    '安第斯山地': 'andes', '东非沿岸': 'swahili', '不列颠群岛': 'britain', '德干高原': 'deccan',
    '中南半岛': 'mainlandSEA', '湄公河流域': 'mainlandSEA', '马来群岛': 'maritimeSEA',
    '伊比利亚半岛': 'iberia', '莱茵河流域': 'rhine', '马格里布': 'maghreb', '西非草原': 'westAfrica',
    '尼日尔河流域': 'westAfrica',
}


def prehistory(year: int) -> str:
    return '旧石器时代' if year < -10000 else '新石器时代'


def _find_last(rows, predicate):
    """等价于 JS 的 Array.prototype.findLast。"""
    for row in reversed(rows):
        if predicate(row):
            return row
    return None


def nation_of(identity: dict):
    """普通人的当今国家归属：由出生地、年份与姓名文化确定（同一个人固定）。"""
    if identity.get('historical'):
        return identity['historical'].get('country') or None
    place = identity['place']
    birth = identity['birth']
    profile = identity['profile']
    entries = data.PLACE_NATIONS.get(place) or []
    entries = [
        e for e in entries
        if (len(e) < 3 or e[2] is None or birth >= e[2]) and (len(e) < 4 or e[3] is None or birth < e[3])
    ]
    by_name = next((e for e in entries if len(e) > 4 and e[4] == profile), None)
    if by_name:
        return by_name[0]
    pool = [e for e in entries if not (len(e) > 4 and e[4])]
    total = sum(e[1] for e in pool)
    rng = random_for(identity['id'], 0x7A11E5)
    x = rng() * total
    code = None
    for e in pool:
        x -= e[1]
        if x < 0:
            code = e[0]
            break
    if code is None:
        code = pool[0][0] if pool else None
    return code


def origin_of(identity: dict):
    """卡面上的 [国家, 时期]。"""
    code = nation_of(identity)
    year = identity['birth']
    if not code:
        return [identity['place'], prehistory(year) if year < -3000 else '史前时期']
    nation = data.NATIONS.get(code)
    if nation:
        name, tl, later, since = (nation + [None, None, None, None])[:4]
    else:
        name, tl, later, since = identity['place'], NATION_ALIAS.get(code, code), None, None
    rows = data.NATION_TL.get(tl)
    if not rows:
        return [name, '']
    entry = _find_last(rows, lambda r: year >= r[0])
    if later is not None and since is not None and year >= since:
        return [later, entry[1] if entry else (prehistory(year) if year < -3000 else '史前时期')]
    return [name, entry[1] if entry else (prehistory(year) if year < -3000 else '史前时期')]


def century_label(year: int) -> str:
    if year <= -9999:
        return '史前时期'
    return ''


def old_era_for(person: dict) -> str:
    country = (person.get('historical') or {}).get('country')
    if country:
        timeline = TIMELINE_BY_COUNTRY.get(country)
    elif str(person.get('profile', '')).startswith('china'):
        timeline = 'china'
    else:
        timeline = TIMELINE_BY_PLACE.get(person.get('place'))
    rows = data.LOCAL_TIMELINES.get(timeline) if timeline else None
    entry = _find_last(rows, lambda r: person['birth'] >= (r[0] + 1 if r[0] < 0 else r[0])) if rows else None
    if entry and entry[1]:
        return entry[1]
    return century_label(person['birth'])


def era_for(person: dict) -> str:
    period = origin_of(person)[1]
    return period or old_era_for(person)
