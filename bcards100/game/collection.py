"""图鉴与收藏统计（原版「收藏 + 图鉴」的移植，供 api/handlers 调用）。

存档契约来自原版 `save`：
    keys        : ["id:age", ...]  按首次收录顺序追加，**只增不减**
    cardWishes  : {"id:age": wishId}
    nameOverrides: {"id:age": "名字"}
    favorites   : ["id:age", ...]

收藏序号（方案 C）= `keys` 里的位置（从 1 开始）。重复卡（同 `id:age`）不会再次追加，
所以序号天然稳定；如果外部存档已经带了 `cards[id:age].collectIndex`，优先用它。
"""

from __future__ import annotations

from . import data
from .identity import load_person, person_key
from .wishes import apply_wish

RARITY_KEYS = [r['key'] for r in data.RARITIES]
TROPHY_ERAS = [-1000, 500, 1500, 1900]


def save_keys(save: dict) -> list[str]:
    """存档里的卡列表（原版 `keys`，去重保序）。"""
    keys = (save or {}).get('keys') or []
    seen, out = set(), []
    for key in keys:
        if isinstance(key, str) and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def collect_indexes(save: dict) -> dict[str, int]:
    """uid → 收藏序号（1 起）。"""
    explicit = {}
    cards = (save or {}).get('cards')
    if isinstance(cards, dict):
        for key, entry in cards.items():
            if isinstance(entry, dict):
                value = entry.get('collectIndex')
                if isinstance(value, int) and value > 0:
                    explicit[key] = value
    out = {}
    for i, key in enumerate(save_keys(save), start=1):
        out[key] = explicit.get(key, i)
    return out


def person_of(key: str, save: dict | None = None) -> dict | None:
    """`id:age` → 卡数据（套用存档里的愿望/改名/收藏序号）。"""
    if not isinstance(key, str) or ':' not in key:
        return None
    try:
        person = load_person(key)
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    save = save or {}
    wish_id = (save.get('cardWishes') or {}).get(key)
    if wish_id:
        try:
            person = apply_wish(person, int(wish_id))
        except Exception:  # 愿望数据异常时保持原样，不影响图鉴浏览
            pass
    name = (save.get('nameOverrides') or {}).get(key)
    if name:
        person = {**person, 'name': name}
    index = collect_indexes(save).get(key) if isinstance(save.get('keys'), list) else None
    if index:
        person = {**person, 'collectIndex': index}
    return person


def _entries(save: dict, tier=None):
    indexes = collect_indexes(save)
    favorites = set((save or {}).get('favorites') or [])
    entries = []
    for key in save_keys(save):
        person = person_of(key, save)
        if not person:
            continue
        if tier is not None and int(person.get('tier') or 0) != int(tier):
            continue
        person['collectIndex'] = indexes.get(key)
        person['favorite'] = key in favorites
        entries.append(person)
    return entries


def binder(save: dict, tier=None, page: int = 0, size: int = 12, sort: str = 'score') -> dict:
    """图鉴分页。

    tier : None 全部 / 0..4 稀有度索引
    sort : 'score'（分数高→低，原版图鉴默认）/ 'index'（收录顺序）/ 'time'（同 index 反序）
    """
    entries = _entries(save, tier)
    if sort == 'index':
        entries.sort(key=lambda p: p.get('collectIndex') or 0)
    elif sort == 'time':
        entries.sort(key=lambda p: -(p.get('collectIndex') or 0))
    else:
        entries.sort(key=lambda p: (-int(p.get('score') or 0), p.get('collectIndex') or 0))
    total = len(entries)
    size = max(1, int(size or 12))
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    window = entries[page * size:(page + 1) * size]
    return {
        'ok': True, 'reason': None, 'detail': None, 'degraded': False,
        # entries 直接给 person 列表（每个 person 内含 collectIndex），
        # 这样 api._normalize_binder 与 handler 都能直接用
        'entries': window,
        'total': total, 'page': page, 'pages': pages, 'tier': tier,
        'counts': tier_counts(save),
    }


def tier_counts(save: dict) -> list[int]:
    counts = [0, 0, 0, 0, 0]
    for key in save_keys(save):
        try:
            tier = int(load_person(key).get('tier') or 0)
        except Exception:
            continue
        if 0 <= tier < 5:
            counts[tier] += 1
    return counts


def stats(save: dict) -> dict:
    """收藏统计（奖杯系统直接复用，口径与原版 `trophyStats` 一致）。"""
    tiers = [0, 0, 0, 0, 0]
    attr = [0, 0, 0, 0, 0, 0]
    places, roles, talent_ids = {}, set(), set()
    eras = [0, 0, 0, 0, 0]
    famous = old = now = elders = century = babies = gifted = genius = peak = hexa = 0
    for key in save_keys(save):
        try:
            person = load_person(key)
        except Exception:
            continue
        tier = int(person.get('tier') or 0)
        if 0 <= tier < 5:
            tiers[tier] += 1
        place = person.get('place') or ''
        places[place] = places.get(place, 0) + 1
        eras[len([y for y in TROPHY_ERAS if (person.get('birth') or 0) >= y])] += 1
        roles.add(person.get('role') or '')
        if person.get('historical'):
            famous += 1
        if (person.get('birth') or 0) < -5000:
            old += 1
        if (person.get('birth') or 0) >= 1950:
            now += 1
        life = person.get('life')
        if life is not None and life >= 960:
            elders += 1
        if life is not None and life >= 1200:
            century += 1
        if (person.get('age') or 0) < 12:
            babies += 1
        tags = person.get('tags') or []
        if len(tags) >= 3:
            gifted += 1
        for tag in tags:
            talent_ids.add(tag.get('i'))
            if int(tag.get('tier') or 0) >= 3:
                genius += 1
        attr_tiers = [int(a.get('tier') or 0) for a in person.get('attributes') or []]
        for i, value in enumerate(attr_tiers[:6]):
            if value >= 1:
                attr[i] += 1
        if any(value >= 3 for value in attr_tiers):
            peak += 1
        scores = [int(a.get('score') or 0) for a in person.get('attributes') or []]
        if scores and min(scores) >= 60:
            hexa += 1
    total_keys = len(save_keys(save))
    return {
        'cards': total_keys, 'tiers': tiers, 'attr': attr, 'famous': famous,
        'old': old, 'now': now, 'elders': elders, 'century': century, 'babies': babies,
        'gifted': gifted, 'genius': genius, 'peak': peak, 'hex': hexa,
        'places': len(places), 'placeMax': max(places.values()) if places else 0,
        'placeCounts': places, 'eraMin': min(eras) if eras else 0, 'eras': eras,
        'roles': len(roles), 'talents': len(talent_ids),
    }


def list_cards(save: dict, tier=None, offset: int = 0, limit: int = 12, **kwargs) -> dict:
    """`binder` 的别名（兼容 api 的多种调用方式）。"""
    size = max(1, int(limit or 12))
    return binder(save, tier=tier, page=int(offset or 0) // size, size=size)


def find_card(save: dict, text: str) -> dict | None:
    """按编号/uid 找卡：支持 `0017252811549-0329`、`17252811549:329`、纯人物编号。"""
    raw = str(text or '').strip()
    if not raw:
        return None
    index = None
    for separator in ('-', ':'):
        if separator in raw:
            head, _, tail = raw.partition(separator)
            try:
                pid, age = int(head.replace(' ', '')), int(tail)
            except ValueError:
                continue
            index = (pid, age)
            break
    if index is None and raw.isdigit():
        pid = int(raw)
        for key in save_keys(save):
            person = person_of(key, save)
            if person and person['id'] == pid:
                return person
        return None
    if index is None:
        return None
    key = f'{index[0]}:{index[1]}'
    if key in save_keys(save):
        return person_of(key, save)
    return person_of(key, save)  # 不在收藏里也允许查看（转成卡面预览）


def is_collected(save: dict, person: dict) -> bool:
    return person_key(person) in set(save_keys(save))
