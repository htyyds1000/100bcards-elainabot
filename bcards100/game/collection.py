"""图鉴与收藏统计（原版「收藏 + 图鉴」的移植，供 api/handlers 调用）。

存档契约来自原版 `save`：
    keys        : ["id:age", ...]  按首次收录顺序追加（**唯一会变少的场景是分享/送出**，
                  见 :func:`remove_card`：原版分享只是复制一张，本插件分享 = 把卡送出去）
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

#: 名字类字段（前世 / 同名）的名字长度上限，与原版 `slice(0,20)` 一致
NAME_LIMIT = 20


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
    favorite_keys = set(favorite_keys_of(save))
    entries = []
    for key in save_keys(save):
        person = person_of(key, save)
        if not person:
            continue
        if tier is not None and int(person.get('tier') or 0) != int(tier):
            continue
        person['collectIndex'] = indexes.get(key)
        person['favorite'] = key in favorite_keys
        past_life = past_life_of(save, key)
        if past_life:
            person['pastLife'] = past_life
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


# ---------------------------------------------------------------------------
# 收藏夹（原版 `save.favorites`：一个 `id:age` 列表，点击卡面 ♥ 切换）
# ---------------------------------------------------------------------------


def favorite_keys_of(save: dict) -> list[str]:
    """收藏夹里的卡键（去重、只留还在收藏里的卡，保持原顺序）。"""
    present = set(save_keys(save))
    raw = (save or {}).get('favorites')
    if not isinstance(raw, (list, tuple)):
        return []
    seen, out = set(), []
    for key in raw:
        if isinstance(key, str) and key in present and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def is_favorite(save: dict, key: str) -> bool:
    """这张卡是否已收藏。"""
    return bool(key) and key in set(favorite_keys_of(save))


def toggle_favorite(save: dict, key: str) -> bool:
    """切换收藏状态，返回**切换后**是否已收藏。

    与网页版一致（`toggleFav`）：在列表里就删掉，不在就追加到末尾。
    ``key`` 不在收藏（``save['keys']``）里时什么也不做、返回 ``False`` ——
    调用方应先确认这张卡是不是自己的（见 :func:`save_keys`）。
    """
    if not isinstance(key, str) or key not in set(save_keys(save)):
        return False
    favs = favorite_keys_of(save)
    if key in favs:
        favs = [item for item in favs if item != key]
        state = False
    else:
        favs.append(key)
        state = True
    if isinstance(save, dict):
        save['favorites'] = favs
    return state


def favorites(save: dict) -> list[dict]:
    """收藏夹里的卡（person 列表，按收藏序号升序，每张带 ``favorite=True``）。"""
    indexes = collect_indexes(save)
    out = []
    for key in sorted(favorite_keys_of(save),
                      key=lambda item: (indexes.get(item) or 10 ** 9, item)):
        person = person_of(key, save)
        if not person:
            continue
        person['favorite'] = True
        out.append(person)
    return out


# ---------------------------------------------------------------------------
# 前世回忆 / 同名之缘（原版 `save.pastLives` / `save.nameOverrides`）
#
# 原版口径（源码 11201~11202 行）：在「前世回忆包」撕包时把玩家输入的名字
# 写进 `pastLives[卡键]`，在「同名之缘包」撕包时写进 `nameOverrides[卡键]`
# （同时把卡面显示名换成这个名字）。卡面/卡册只在中文下显示
# `save.pastLives[卡键] + '的前世是：'`。
# 移植版没有"输入名字才能撕包"的弹窗，改成用 `/回忆 <名字>`、`/同名 <名字>`
# 两条指令给"最近收录的一张卡"补记（详见 docs/FEATURES.md 的差异说明）。
# ---------------------------------------------------------------------------


def _named_table(save: dict, table: str) -> dict[str, str]:
    """读一张"卡键 → 名字"表（只留还在收藏里的卡，名字截 20 字）。"""
    raw = (save or {}).get(table)
    if not isinstance(raw, dict):
        return {}
    present = set(save_keys(save))
    out = {}
    for key, name in raw.items():
        if key in present and isinstance(name, str) and name.strip():
            out[key] = name.strip()[:NAME_LIMIT]
    return out


def clean_name(name) -> str:
    """名字规范化：去首尾空白、截 20 字（原版输入框 ``maxlength=20``）。"""
    return str(name or '').strip()[:NAME_LIMIT]


def past_life_of(save: dict, key: str) -> str | None:
    """这张卡记录的前世名字（没有返回 ``None``）。"""
    return _named_table(save, 'pastLives').get(key)


def record_past_life(save: dict, key: str, name) -> str | None:
    """给一张卡记"前世"（``save.pastLives[卡键] = 名字``），返回写入的名字。"""
    name = clean_name(name)
    if not name or key not in set(save_keys(save)):
        return None
    table = save.get('pastLives')
    if not isinstance(table, dict):
        table = save['pastLives'] = {}
    table[key] = name
    return name


def past_lives(save: dict) -> list[dict]:
    """全部"前世"记录：``[{'key','name','person'}]``，按收藏序号升序。"""
    return _named_records(save, 'pastLives')


def name_of(save: dict, key: str) -> str | None:
    """这张卡记录的"同名之缘"名字（原版 `save.nameOverrides`）。"""
    return _named_table(save, 'nameOverrides').get(key)


def record_namesake(save: dict, key: str, name) -> str | None:
    """给一张卡记"同名"：``save.nameOverrides[卡键] = 名字``，卡面显示名随之改变。"""
    name = clean_name(name)
    if not name or key not in set(save_keys(save)):
        return None
    table = save.get('nameOverrides')
    if not isinstance(table, dict):
        table = save['nameOverrides'] = {}
    table[key] = name
    return name


def namesakes(save: dict) -> list[dict]:
    """全部"同名"记录：``[{'key','name','person'}]``，按收藏序号升序。"""
    return _named_records(save, 'nameOverrides')


def _named_records(save: dict, table: str) -> list[dict]:
    indexes = collect_indexes(save)
    records = []
    for key, name in _named_table(save, table).items():
        person = person_of(key, save)
        if not person:
            continue
        records.append({'key': key, 'name': name, 'person': person})
    records.sort(key=lambda item: (indexes.get(item['key']) or 10 ** 9, item['key']))
    return records


def newest_key(save: dict) -> str | None:
    """最近收录的一张卡的卡键（原版 `save.keys` 末尾，也就是最后一次抽到/领到的卡）。"""
    keys = save_keys(save)
    return keys[-1] if keys else None


# ---------------------------------------------------------------------------
# 分享 = 送出（原版 `giftSeal` 只"复制一张"，本插件改成"转移"）
#
# 分享成功后这张卡就**离开分享者的图鉴**了，所以除了 `save['keys']`，挂在同一个
# 卡键上的附属记录也必须一起摘掉（愿望 / 改名 / 收藏夹 / 前世）——否则以后重新
# 抽到同一张卡时，会莫名带上"上一个主人"留下的标签。
#
# `save['gifted']`（收到过几张礼物卡，奖杯口径）**不动**：那是历史计数，不是这张
# 卡的附属数据。
# ---------------------------------------------------------------------------

#: `remove_card()` 撤销凭据里"这一项本来没有"的哨兵（区别于"值是 None"）
_MISSING = object()

#: 挂在卡键上的附属表（卡键 → 值）
_KEYED_TABLES = ('cardWishes', 'nameOverrides', 'pastLives')


def remove_card(save: dict, key: str) -> dict | None:
    """把一张卡从存档里彻底移出，返回可回滚的撤销凭据。

    ``key``（``'id:age'``）不在存档里时返回 ``None``，存档一个字节都不动。
    撤销凭据交给 :func:`restore_card` 就能原样放回去（分享落库失败时的回滚）。

    清理范围：``keys``（连同重复项）、``cards``（骨架 schema）、``cardWishes``、
    ``nameOverrides``、``pastLives``、``favorites``。
    """
    if not isinstance(save, dict) or not isinstance(key, str) or not key:
        return None
    undo = {'key': key, 'index': None, 'dup': 0,
            'card': _MISSING, 'tables': {}, 'favorite_index': None}
    found = False
    keys = save.get('keys')
    if isinstance(keys, list):
        kept, removed = [], 0
        for item in keys:
            if item == key:
                if undo['index'] is None:
                    undo['index'] = len(kept)     # 记下原来的位置，回滚时插回去
                removed += 1
                continue
            kept.append(item)
        if removed:
            undo['dup'] = removed - 1             # 原始列表里除第一个之外的重复项
            save['keys'] = kept
            found = True
    cards = save.get('cards')
    if isinstance(cards, dict) and key in cards:
        undo['card'] = cards.pop(key)
        found = True
    for table in _KEYED_TABLES:
        bucket = save.get(table)
        if isinstance(bucket, dict) and key in bucket:
            undo['tables'][table] = bucket.pop(key)
            found = True
    favorites = save.get('favorites')
    if isinstance(favorites, list) and key in favorites:
        undo['favorite_index'] = favorites.index(key)
        save['favorites'] = [item for item in favorites if item != key]
        found = True
    return undo if found else None


def restore_card(save: dict, undo: dict | None) -> bool:
    """把 :func:`remove_card` 摘掉的卡放回存档（顺序、附属记录都还原）。"""
    if not isinstance(save, dict) or not isinstance(undo, dict):
        return False
    key = undo.get('key')
    if not isinstance(key, str) or not key:
        return False
    keys = save.get('keys')
    if isinstance(keys, list):
        if key not in keys:
            index = undo.get('index')
            position = len(keys) if index is None else max(0, min(len(keys), int(index)))
            keys.insert(position, key)
        for _ in range(int(undo.get('dup') or 0)):
            keys.append(key)
    card = undo.get('card', _MISSING)
    if card is not _MISSING:
        cards = save.get('cards')
        if not isinstance(cards, dict):
            cards = save['cards'] = {}
        cards.setdefault(key, card)
    for table, value in (undo.get('tables') or {}).items():
        bucket = save.get(table)
        if not isinstance(bucket, dict):
            bucket = save[table] = {}
        bucket.setdefault(key, value)
    index = undo.get('favorite_index')
    if index is not None:
        favorites = save.get('favorites')
        if not isinstance(favorites, list):
            favorites = save['favorites'] = []
        if key not in favorites:
            position = max(0, min(len(favorites), int(index)))
            favorites.insert(position, key)
    return True


def decorate(person: dict, save: dict | None) -> dict:
    """给一张 person 补上"存档相关"字段：收藏状态 / 前世。

    卡面渲染（♥ 标记、前世一行）与 ``/查卡`` 详情靠这三个字段；``api`` 会重算
    person 而丢掉这些附加字段，所以 handler 出图前统一调一次本函数。
    """
    if not isinstance(person, dict):
        return person
    save = save or {}
    key = person_key(person)
    patched = dict(person)
    patched['favorite'] = is_favorite(save, key)
    past_life = past_life_of(save, key)
    if past_life:
        patched['pastLife'] = past_life
    return patched
