"""玩法门面：handler 与玩法模块之间**唯一的集成点**。

handler 只调用本模块的函数，从不直接 import ``packs`` / ``market`` / ``gift`` /
``level`` / ``trophy`` / ``collection``。这样并行开发期间：

* 玩法模块还没写完 → :func:`module` 的 lazy import 拿到 ``None``，
  对应函数返回 ``{'ok': False, 'reason': 'pending', ...}``，插件照常加载、照常出图；
* 玩法模块提交后 → 重启/热重载即自动接管，handler 一行都不用改。

返回值约定（所有函数一致）::

    {
      'ok': bool,          # 动作是否成功
      'reason': str|None,  # 失败原因码：'pending'（模块未就绪）/ 'invalid' / 'owned' / 'error'
      'detail': str|None,  # 排错用的细节（不直接给用户看）
      'degraded': bool,    # 是否走了降级实现
      ...                  # 各函数自己的字段
    }

用户可见文案一律在 ``handlers/texts.py``，这里只给原因码。

与正式存档 schema（``game/save.fresh_save()``，与原始网页 localStorage 同名）的关系：
卡键在 ``save['keys']``（``"id:age"`` 的列表，顺序即收藏顺序），卡包在
``save['packs']``（``"kind:N" -> 数量``），当前卡包 ``save['currentPack']``，
等级 ``save['level'] = {'lv','charge'}``，礼物 ``save['giftDay'] / save['gifted']``。
本模块读存档时两种结构都认（正式 schema 优先，本插件的最小骨架兜底）。

玩法模块期望的接口（调用时用 :func:`_call` 适配签名差异）::

    game.packs      : open_pack(pack_key, save_state=None, rng=None) -> {'cards','state'}
                      / owned_keys(save) / draw_person(...)
    game.market     : market_state(save, now_ms=None) / claim_offer(save, index, now_ms=None)
                      / claim_base(save) / claim_gold(save) / roll_shelf(...)
    game.gift       : encode(person_or_tuple) / decode(code) / bits(code) / watermark_bits(code)
    game.level      : apply_exp(level_state, tiers) / level_weights(lv) / exp_for_cards(tiers)
    game.wishes     : apply_wish(person, wish_id)
    game.trophy     : trophies(save) / state(save)
    game.collection : binder(...) / list_cards(...) / remove_card(save, key)
                      / restore_card(save, undo)   # 分享 = 把卡移出存档
    game.auction    : locked_of(save, user_id) / open_of_card(card)   # 拍卖中的卡不能分享
    game.save       : fresh_save() / normalize(data) / export_save(data) / import_save(text)
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import random
import time
from functools import lru_cache

from .. import runtime
from . import audit
from . import data as game_data
from . import identity, ledger, store

#: 玩法模块名（与 ``game/`` 下的文件名一致）
MODULE_NAMES = ('packs', 'market', 'gift', 'level', 'wishes', 'trophy', 'collection', 'save')

#: 允许的卡包张数（原版 validPackKey 只认 1 / 3 / 5 / 10）
PACK_SIZES = (1, 3, 5, 10)

_modules: dict[str, object | None] = {}
_warned: set[str] = set()


# ---------------------------------------------------------------------------
# 模块装载与降级基础设施
# ---------------------------------------------------------------------------


def module(name: str):
    """惰性导入玩法模块；缺失或导入失败时返回 ``None``（每个模块只记一次日志）。

    导入失败**不缓存失败结果**：模块文件稍后出现时，下一次调用就能拿到它。
    """
    if name in _modules:
        return _modules[name]
    try:
        mod = importlib.import_module(f'.{name}', __package__)
    except ImportError:
        if name not in _warned:
            _warned.add(name)
            runtime.log.info(f'玩法模块 game.{name} 尚未就绪：相关指令走降级路径')
        return None
    _modules[name] = mod
    return mod


def forget_modules() -> None:
    """丢掉模块缓存（热重载 / 测试用）。"""
    _modules.clear()
    _warned.clear()


def module_ready() -> dict:
    """各玩法模块的就绪状态（Web 预览页与 ``/设置`` 展示）。"""
    return {name: module(name) is not None for name in MODULE_NAMES}


def _pending(**extra) -> dict:
    """降级返回值：模块还没接上。"""
    result = {'ok': False, 'reason': 'pending', 'detail': None, 'degraded': True}
    result.update(extra)
    return result


def _failed(error, **extra) -> dict:
    """降级返回值：玩法模块抛异常（调用方已记日志）。"""
    result = {'ok': False, 'reason': 'error', 'detail': str(error), 'degraded': False}
    result.update(extra)
    return result


def _call(fn, values: dict):
    """按目标函数签名挑参数后调用。

    玩法模块的形参命名（``save`` / ``save_state`` / ``state`` / ``pack_key``…）
    可能与这里的预期不完全一致，因此先 introspect 签名，只传它认识的键；
    实在调不通时抛 ``TypeError``，由调用方降级。
    """
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn()
    params = signature.parameters
    if any(param.kind is param.VAR_KEYWORD for param in params.values()):
        return fn(**values)
    allowed = (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    kwargs = {
        name: value
        for name, value in values.items()
        if name in params and params[name].kind in allowed
    }
    return fn(**kwargs)


# ---------------------------------------------------------------------------
# 卡数据小工具
# ---------------------------------------------------------------------------


@lru_cache(maxsize=512)
def _load_person_cached(key: str) -> dict | None:
    try:
        return identity.load_person(key)
    except Exception as error:
        runtime.log.warning(f'还原卡数据失败 [{key}]: {error}')
        return None


def person_key_of(value) -> str | None:
    """任意卡表示 → ``'id:age'``；无法识别返回 ``None``。"""
    if isinstance(value, dict):
        pid, age = value.get('id'), value.get('age')
        if pid is None or age is None:
            for name in ('key', 'uid', 'serial'):
                if value.get(name):
                    return person_key_of(value[name])
            return None
        try:
            return f'{int(pid)}:{int(age)}'
        except (TypeError, ValueError):
            return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            return f'{int(value[0])}:{int(value[1])}'
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip().upper().replace('NO.', '').replace('NO', '').replace('#', '').strip()
        if ':' in text:
            left, _, right = text.partition(':')
            if left.strip().isdigit() and right.strip().isdigit():
                return f'{int(left)}:{int(right)}'
        parsed = parse_card_query(text)
        if parsed and parsed[1] is not None:
            return f'{parsed[0]}:{parsed[1]}'
    return None


def person_of(value) -> dict | None:
    """任意卡表示 → 完整 person 字典（走引擎重算，保证字段齐全）。"""
    if isinstance(value, dict) and value.get('name') and value.get('attributes'):
        key = person_key_of(value)
        person = _load_person_cached(key) if key else None
        if person is not None:
            merged = dict(person)
            for extra_key in ('collectIndex', 'collectAt', 'wishId'):
                if extra_key in value:
                    merged[extra_key] = value[extra_key]
            return merged
        return value
    key = person_key_of(value)
    return _load_person_cached(key) if key else None


def parse_card_query(text) -> tuple[int, int | None] | None:
    """解析 ``/查卡`` 的输入：``0017252811549-0329``、``17252811549:329``、``17252811549``。"""
    if not isinstance(text, str):
        return None
    raw = text.strip().upper().replace('NO.', '').replace('NO', '').replace('#', '').strip()
    if not raw:
        return None
    for sep in (':', '-', '_'):
        if sep in raw:
            left, _, right = raw.partition(sep)
            left, right = left.strip(), right.strip()
            if left.isdigit() and right.isdigit():
                return int(left), int(right)
    if raw.isdigit():
        return int(raw), None
    return None


def _card_keys(save: dict) -> list[str]:
    """存档里的卡键列表（正式 schema 的 ``keys`` 优先，骨架 ``cards`` 兜底）。"""
    if not isinstance(save, dict):
        return []
    keys = save.get('keys')
    if isinstance(keys, list):
        return [key for key in keys if isinstance(key, str)]
    cards = save.get('cards')
    if isinstance(cards, dict):
        return [str(key) for key in cards]
    return []


def _collect_index_lookup(save: dict) -> dict[str, int]:
    """``{卡键: 收藏序号}``，序号从 1 开始（= 收藏顺序）。"""
    lookup: dict[str, int] = {}
    for index, key in enumerate(_card_keys(save)):
        lookup[key] = index + 1
    cards = save.get('cards') if isinstance(save, dict) else None
    if isinstance(cards, dict):
        for key, entry in cards.items():
            if isinstance(entry, dict) and entry.get('collectIndex') and key not in lookup:
                try:
                    lookup[str(key)] = int(entry['collectIndex'])
                except (TypeError, ValueError):
                    continue
    return lookup


def _collect_index_of(save: dict, person) -> int | None:
    """查一张卡在存档里的收藏序号（没有就 ``None``）。"""
    return _collect_index_lookup(save).get(person_key_of(person) or '')


def _add_to_save(save: dict, persons) -> list[int]:
    """把卡写进存档，返回各自的收藏序号。

    正式 schema：``save['keys']`` 追加卡键；
    本插件骨架：``save['cards']`` 追加记录。两条路径都只是"加一张卡"，
    不做保底/奖杯以外的记账（那些属于玩法模块）。
    """
    indexes: list[int] = []
    keys = save.get('keys')
    if isinstance(keys, list):
        for person in persons:
            key = person_key_of(person)
            if not key:
                continue
            if key not in keys:
                keys.append(key)
            person['collectIndex'] = keys.index(key) + 1
            indexes.append(person['collectIndex'])
        return indexes
    cards = save.get('cards')
    if not isinstance(cards, dict):
        cards = save['cards'] = {}
    now = int(time.time() * 1000)
    for person in persons:
        key = person_key_of(person)
        if not key:
            continue
        entry = cards.get(key)
        if not isinstance(entry, dict):
            entry = cards[key] = {
                'id': int(person['id']),
                'age': int(person['age']),
                'tier': int(person.get('tier') or 0),
                'score': int(person.get('score') or 0),
                'wishId': int(person.get('wishId') or 0),
                'collectIndex': len(cards) + 1,
                'collectAt': now,
            }
        person['collectIndex'] = int(entry.get('collectIndex') or 0)
        indexes.append(person['collectIndex'])
    return indexes


# ---------------------------------------------------------------------------
# 服务端发放记账（S2：game.ledger，存档增量校验的权威依据）
#
# 原则：**只要服务端真给了东西，就记一行**。网页上传存档时 game.validate 会拿这本账
# 去判断"多出来的包/卡是不是服务端发过的"，所以这里漏记的后果是"玩家自己吃亏"
# （下次上传被当成作弊削掉），多记的后果是"放宽一点点"——因此宁可多记。
# 记账点全部放在 game/api.py 的这些出口上（QQ 指令与网页接口共用同一条路径），
# 不放在 handler 里，避免同一笔发放被记两次。
# ---------------------------------------------------------------------------


def _pack_counts(save: dict) -> dict[str, int]:
    """存档里的卡包数量表（只认正整数）。"""
    packs = save.get('packs') if isinstance(save, dict) else None
    out: dict[str, int] = {}
    if isinstance(packs, dict):
        for key, value in packs.items():
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                out[key] = value
    return out


def _record_pack_grants(user_id, before: dict, after: dict, kind: str) -> None:
    """把"这次动作让存档里多出来的卡包"写进服务端账本。

    用"前后差值"而不是"按规则推算"：免费包/货架包/商店包给的张数各不相同，
    差值法对任何路径都成立，也不会因为规则改动而错账。
    """
    try:
        after_counts = _pack_counts(after)
        for pack_key, count in after_counts.items():
            delta = count - int(before.get(pack_key) or 0)
            if delta > 0:
                ledger.record_pack(user_id, pack_key, delta, kind=kind)
    except Exception as error:      # 记账是旁路，绝不影响主流程
        runtime.log.warning(f'卡包发放记账失败（{user_id}）：{error}')


def _record_card_grant(user_id, card_key, kind: str) -> None:
    """把"服务端发了一张卡"写进账本（礼物领取用）。"""
    try:
        if isinstance(card_key, str) and card_key:
            ledger.record_card(user_id, card_key, kind=kind)
    except Exception as error:
        runtime.log.warning(f'卡片发放记账失败（{user_id}）：{error}')


# ---------------------------------------------------------------------------
# 降级抽卡（玩法模块未就绪时的演示实现）
# ---------------------------------------------------------------------------


def _random_person(seed, index: int = 0) -> dict | None:
    """用引擎随机生成一张卡（与抽卡算法无关，仅用于接入期预览）。"""
    rng = random.Random(f'{seed}:{index}')
    for _ in range(6):
        person_id = rng.randrange(1, int(game_data.TOTAL))
        try:
            person = identity.snapshot(identity.identity_of(person_id), rng.randrange(0, 720))
        except Exception as error:
            runtime.log.warning(f'随机卡生成失败 [{person_id}]: {error}')
            continue
        if person:
            return person
    return None


def random_person(seed=None, index: int = 0) -> dict | None:
    """随机取一张卡（Web 预览页"随机 10 张"用；与抽卡算法无关）。"""
    return _random_person(seed if seed is not None else time.time_ns(), index)


def _degraded_draw(save: dict, count: int, user_id, pack_key: str | None):
    """模块缺失时的演示抽卡：随机出 ``count`` 张卡，并推进等级充能。"""
    count = max(1, min(10, int(count or 1)))
    persons = []
    for index in range(count):
        person = _random_person(f'{user_id}:{pack_key}:{time.time_ns()}', index)
        if person:
            persons.append(person)
    level_up = apply_level_growth(save, persons)
    return persons, level_up


def apply_level_growth(save: dict, persons) -> dict | None:
    """按稀有度推进等级充能（``game.level`` 就绪时就是真实数值）。"""
    level_module = module('level')
    if level_module is None or not hasattr(level_module, 'apply_exp') or not persons:
        return None
    state = save.get('level') if isinstance(save.get('level'), dict) else {}
    state = {'lv': int(state.get('lv') or 1),
             'charge': int(state.get('charge') or 0),
             'tints': list(state.get('tints') or [])}
    try:
        outcome = level_module.apply_exp(state, [int(p.get('tier') or 0) for p in persons])
    except Exception as error:
        runtime.log.warning(f'等级推进失败: {error}')
        return None
    new_level = {'lv': int(outcome.get('lv', state['lv'])),
                 'charge': int(outcome.get('charge', state['charge']))}
    if outcome.get('tints'):
        new_level['tints'] = list(outcome['tints'])
    save['level'] = new_level
    save['chests'] = int(save.get('chests') or 0) + int(outcome.get('chests') or 0)
    return outcome


# ---------------------------------------------------------------------------
# 抽卡
# ---------------------------------------------------------------------------


def pack_with_size(pack_key: str, count: int | None) -> str:
    """``'base:1'`` + 张数 5 → ``'base:5'``；张数不合法时保持原样。"""
    kind = str(pack_key).split(':')[0]
    try:
        size = int(count or 0)
    except (TypeError, ValueError):
        return pack_key
    if size <= 0:
        return pack_key
    if size not in PACK_SIZES:
        size = max(1, min(10, size))
        size = min(PACK_SIZES, key=lambda value: abs(value - size))
    return f'{kind}:{size}'


def open_pack(user_id, pack_key: str | None = None, count: int | None = None) -> dict:
    """开卡包。

    参数
    ----
    user_id : 存档用户
    pack_key : ``'base:5'`` / ``'cnRare:1'``；``None`` 用存档里的当前卡包
    count : 想开几张（1/3/5/10）；``None`` 时取配置 ``gameplay.base_pack_size``（0 → 按卡包自带张数）

    返回
    ----
    ``{'ok', 'cards': [person...], 'save': dict, 'level_up': dict|None,
       'collect': [收藏序号...], 'pack': 'kind:N', 'degraded', 'reason', 'detail'}``

    降级
    ----
    ``game.packs`` 缺失 → 用引擎随机生成演示卡（``degraded=True``），
    并把这批卡记进存档（正式 schema 记 ``keys``，骨架记 ``cards``），
    这样图鉴/等级等界面在没有玩法模块时也能有内容可看。
    """
    started = time.time()
    with store.with_lock(user_id):
        save = store.get_save(user_id)
        packs = module('packs')
        target = pack_key or current_pack(user_id)
        kind_key = str(target).split(':')[0]
        is_famous = bool((game_data.PACK_KINDS.get(kind_key) or {}).get('famous'))
        if count is None:
            try:
                count = int(runtime.config_get('gameplay.base_pack_size', 0) or 0)
            except (TypeError, ValueError):
                count = 0
        # 名人包在原版里只能是 :1（validPackKey 的限制），改写张数会导致
        # 存档里不存在 'famous:N' 这个包 → 不扣包、等于免费无限开
        if is_famous:
            target = f'{kind_key}:1'
        elif count:
            target = pack_with_size(target, count)
        collect: list[int] = []
        if packs is not None:
            fn = (getattr(packs, 'open_pack', None)
                  or getattr(packs, 'draw_pack', None)
                  or getattr(packs, 'open', None))
            if fn is None:
                result = _pending(cards=[], save=save, level_up=None, collect=[])
                result['detail'] = 'game.packs 没有 open_pack 函数'
            else:
                try:
                    raw = _call(fn, {
                        'pack_key': target, 'pack': target, 'key': target,
                        'save': save, 'data': save, 'state': save, 'save_state': save,
                        'user_id': user_id, 'uid': user_id,
                        'count': count or None, 'size': count or None, 'n': count or None,
                        'now_ms': int(time.time() * 1000),
                    })
                    result = _normalize_pack(raw, save)
                    result['pack'] = target
                    if result.get('save') is not None:
                        result['save'] = store.put_save(user_id, result['save'])
                except Exception as error:
                    runtime.log.exception('开包失败')
                    result = _failed(error, cards=[], save=save, level_up=None, collect=[])
        else:
            persons, level_up = _degraded_draw(save, count or 1, user_id, target)
            collect = _add_to_save(save, persons)
            save['draws'] = int(save.get('draws') or 0) + 1
            store.put_save(user_id, save)
            result = {
                'ok': bool(persons), 'reason': None if persons else 'error', 'detail': None,
                'degraded': True, 'cards': persons, 'save': save,
                'level_up': level_up, 'collect': collect, 'pack': target,
            }
        result.setdefault('pack', target)
        result['elapsed_ms'] = int((time.time() - started) * 1000)
        audit.log('draw', actor=user_id, target=str(result.get('pack') or ''),
                  detail=f"抽出 {len(result.get('cards') or [])} 张",  # type: ignore[arg-type]
                  pack=result.get('pack'), count=len(result.get('cards') or []),
                  degraded=bool(result.get('degraded')))
        return result


def _normalize_pack(raw, save: dict) -> dict:
    """把玩法模块的返回值整理成统一结构。"""
    cards = []
    provided_save = None
    level_up = None
    pack_key = None
    if isinstance(raw, dict):
        for name in ('cards', 'drawn', 'people', 'persons', 'results'):
            if isinstance(raw.get(name), (list, tuple)):
                cards = list(raw[name])
                break
        for name in ('save', 'state', 'save_state'):
            if isinstance(raw.get(name), dict):
                provided_save = raw[name]
                break
        level_up = raw.get('level_up') or raw.get('levelUp') or raw.get('level')
        pack_key = raw.get('pack') or raw.get('pack_key')
    elif isinstance(raw, (list, tuple)):
        cards = list(raw)
    persons = [person for person in (person_of(item) for item in cards) if person]
    final_save = provided_save if provided_save is not None else save
    collect: list[int] = []
    if provided_save is None and persons:
        collect = _add_to_save(final_save, persons)
        if level_up is None:
            level_up = apply_level_growth(final_save, persons)
    return {
        'ok': bool(persons),
        'reason': None if persons else 'error',
        'detail': None if persons else '玩法模块没有返回卡牌',
        'degraded': False,
        'cards': persons,
        'save': final_save,
        'level_up': level_up,
        'collect': collect,
        'pack': pack_key,
    }


# ---------------------------------------------------------------------------
# 市场
# ---------------------------------------------------------------------------


_SHELF_TIERS = {'normal': 0, 'blue': 1, 'purple': 2, 'gold': 3}


def _offers_of(result) -> list[dict]:
    """把市场模块的报价列表整理成统一结构。

    ``game.market`` 的货架是 **卡包 key 列表**（``['cnRare:5', 'base:1', …]``），
    这里补上中文名、货架稀有度和张数；也兼容已经是字典的写法。
    """
    raw_offers = []
    claimed = []
    if isinstance(result, dict):
        for name in ('offers', 'shelf', 'slots', 'items'):
            if isinstance(result.get(name), (list, tuple)):
                raw_offers = list(result[name])
                break
        if isinstance(result.get('claimed'), (list, tuple)):
            claimed = [int(item) for item in result['claimed'] if isinstance(item, int)]
    elif isinstance(result, (list, tuple)):
        raw_offers = list(result)
    offers = []
    for index, raw in enumerate(raw_offers):
        if isinstance(raw, str):
            raw = {'pack': raw}
        if not isinstance(raw, dict):
            continue
        key = raw.get('pack') or raw.get('key') or raw.get('pack_key')
        kind = str(key).split(':')[0] if key else None
        info = game_data.PACK_KINDS.get(kind) or {}
        shelf = raw.get('shelf') or info.get('shelf') or 'normal'
        count = raw.get('count') or raw.get('cards')
        if count is None and key and ':' in str(key):
            try:
                count = int(str(key).split(':')[1])
            except (IndexError, ValueError):
                count = None
        position = int(raw.get('index', index))
        offers.append({
            'index': position,
            'key': key,
            'kind': kind,
            'name': raw.get('name') or info.get('name') or str(key or '卡包'),
            'shelf': shelf,
            'tier': int(raw.get('tier', _SHELF_TIERS.get(shelf, 0))),
            'count': count,
            'free': bool(raw.get('free')),
            'claimed': bool(raw.get('claimed')) or position in claimed,
            'note': raw.get('note') or '',
        })
    return offers


def _market_helpers(market):
    """取市场模块里的常量与辅助函数（缺失时用同样的默认值兜底）。"""
    now_ms = int(time.time() * 1000)

    def get(name, default):
        value = getattr(market, name, default) if market is not None else default
        return default if value is None else value

    return {
        'interval': int(get('SHELF_INTERVAL', 15 * 60 * 1000)),
        'base_cd': int(get('BASE_CD', 5 * 60 * 1000)),
        'base_gift': get('BASE_GIFT', 'base:1'),
        'base_gift_n': int(get('BASE_GIFT_N', 5)),
        'market_free': get('MARKET_FREE', 'goldFamous:1'),
        'gold_taken': getattr(market, 'gold_taken', None) if market is not None else None,
        'gold_need': getattr(market, 'gold_need', None) if market is not None else None,
        'base_left': getattr(market, 'base_left', None) if market is not None else None,
        'now': now_ms,
    }


def _price_of(shop, pack_key) -> int:
    """货架报价卖多少金币（一律走 ``game.shop.price_of``）。

    **按卡包档位算，不乘张数**：``rare:3`` 与 ``rare:1`` 一个价（配置
    ``shop.prices`` 优先，没配就按档位默认价）。拿不到价格就返回 0。
    """
    if shop is None:
        return 0
    try:
        return max(0, int(shop.price_of(pack_key)))
    except Exception:
        runtime.log.warning(f'读取卡包价格失败：{pack_key}')
        return 0


def get_market(user_id, now_ms: int | None = None) -> dict:
    """读市场货架状态（15 分钟一个 slot）。

    返回
    ----
    ``{'ok', 'offers': [{'index','key','name','count','shelf','tier','price','claimed'}],
       'refresh_at', 'base_available', 'base_ready_at', 'gold_available', 'gold_need',
       'available', 'degraded', 'reason'}``

    ``refresh_at`` / ``base_ready_at`` 都是毫秒时间戳（0 表示没有冷却）；
    每个报价都带 ``price``（金币，按档位算，不乘张数）；``available=False`` 表示
    没有框架经济模块 —— 价格照样显示，但货架上的报价买不了（免费渠道不受影响）。
    降级：``game.market`` 缺失时 ``ok=False, reason='pending'``、``offers`` 为空。
    """
    market = module('market')
    if market is None:
        return _pending(offers=[], refresh_at=None, base_available=False,
                        base_ready_at=None, gold_available=False, gold_need=None)
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    save = store.get_save(user_id)
    fn = getattr(market, 'market_state', None) or getattr(market, 'state', None)
    if fn is None:
        result = _pending(offers=[])
        result['detail'] = 'game.market 没有 market_state 函数'
        return result
    try:
        raw = _call(fn, {'save': save, 'data': save, 'save_state': save,
                         'user_id': user_id, 'uid': user_id, 'now_ms': now, 'now': now})
    except Exception as error:
        runtime.log.exception('读取市场失败')
        return _failed(error, offers=[])
    helpers = _market_helpers(market)
    offers = _offers_of(raw)
    # 每个报价都标上金币价（按档位算，不乘张数）：展示与购买用同一份价格
    shop = module('shop')
    for offer in offers:
        offer['price'] = _price_of(shop, offer.get('key'))
    interval = helpers['interval']
    # 下一次换货的时间：slot 起点 + 间隔
    refresh_at = (now // interval + 1) * interval
    base_at = int((raw or {}).get('baseAt') or 0) if isinstance(raw, dict) else 0
    gold_need = None
    gold_available = False
    if helpers['gold_taken'] is not None and isinstance(raw, dict):
        try:
            gold_available = not bool(helpers['gold_taken'](save, raw))
        except Exception:
            gold_available = False
    if helpers['gold_need'] is not None and isinstance(raw, dict):
        try:
            gold_need = int(helpers['gold_need'](raw))
        except Exception:
            gold_need = None
    # market_state 会原地 restock（改 save['market']），这里落盘以免每次重开都换货架
    try:
        store.put_save(user_id, save)
    except Exception:
        runtime.log.warning('保存货架状态失败')
    return {
        'ok': True, 'reason': None, 'detail': None, 'degraded': False,
        'offers': offers,
        'refresh_at': refresh_at,
        'base_available': base_at + helpers['base_cd'] <= now,
        'base_ready_at': base_at + helpers['base_cd'] if base_at else None,
        'gold_available': gold_available,
        'gold_need': gold_need,
        'available': economy_ready(),
        'save': save,
    }


async def claim_offer(user_id, index: int, now_ms: int | None = None, appid: str = '') -> dict:
    """**花金币买下**货架上的第 ``index`` 个报价（买到的还是卡包，不是卡）。

    与原版唯一的差别就是"要钱"：价格走 :func:`game.shop.price_of`
    （配置 ``shop.prices`` 优先，否则档位默认价；**按档位算，不乘张数**），
    扣费走 :mod:`game.economy`（框架 ``modules/economy`` 唯一一本账）。

    顺序（任何一步失败都不会出现"扣了钱没给包"或"给了包没扣钱"）：

    1. ``market.market_state`` 读货架；
    2. 校验下标合法、这个报价还没买过；
    3. 定价 ``shop.price_of(kind)``；
    4. ``economy.get_balance`` 预检（不够直接返回，存档一个字节都不动）；
    5. ``economy.deduct`` 扣费（``reason='market_buy'``）；
    6. 扣费成功后才 ``market.claim_offer`` 落库 + ``store.put_save``；
    7. 第 6 步出异常 → ``economy.add`` 退款并记 error 日志。

    返回 ``{'ok','reason','detail','degraded','cards','save','pack','kind',
    'cost','price','balance'}``；``reason`` 可能是 ``'claimed'``（已买过）/
    ``'bad-index'`` / ``'no_economy'``（经济模块未加载）/
    ``'insufficient'``（金币不够，带 ``need`` 与 ``balance``）/ ``'pending'``。
    降级：``game.market`` 缺失时 ``reason='pending'``。
    """
    market = module('market')
    empty = {'cards': [], 'pack': None, 'kind': None,
             'cost': 0, 'price': 0, 'balance': None}
    if market is None:
        return _pending(**empty)
    fn = getattr(market, 'claim_offer', None)
    state_fn = getattr(market, 'market_state', None) or getattr(market, 'state', None)
    if fn is None or state_fn is None:
        result = _pending(**empty)
        result['detail'] = ('game.market 没有 claim_offer 函数' if fn is None
                            else 'game.market 没有 market_state 函数')
        return result
    economy = _economy()
    if economy is None or not economy_ready():
        result = {'ok': False, 'reason': 'no_economy', 'detail': None, 'degraded': False}
        result.update(empty)
        return result
    slot_index = None if isinstance(index, bool) else _as_index(index)
    if slot_index is None:
        result = {'ok': False, 'reason': 'bad-index', 'detail': None, 'degraded': False}
        result.update(empty)
        return result
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    uid = str(user_id or '').strip() or 'unknown'
    app = _appid_of(appid)
    with store.with_lock(uid):
        save = store.get_save(uid)
        before_packs = _pack_counts(save)
        values = {'save': save, 'data': save, 'save_state': save,
                  'user_id': uid, 'uid': uid, 'now_ms': now, 'now': now}
        # 1) 读货架（与原版同一套规则：跨 slot 会重新铺货）
        try:
            state = _call(state_fn, values)
        except Exception as error:
            runtime.log.exception('读取市场失败')
            return _failed(error, **empty)
        offers = list(state.get('offers') or []) if isinstance(state, dict) else []
        claimed = list(state.get('claimed') or []) if isinstance(state, dict) else []
        # 2) 校验下标与"是否已经买过"（这两步都不动钱、不动存档）
        if not 0 <= slot_index < len(offers):
            result = {'ok': False, 'reason': 'bad-index', 'detail': None,
                      'degraded': False, 'save': save}
            result.update(empty)
            return result
        key = str(offers[slot_index])
        kind = key.split(':')[0]
        if slot_index in claimed:
            result = {'ok': False, 'reason': 'claimed', 'detail': None,
                      'degraded': False, 'save': save}
            result.update(empty)
            result.update({'pack': key, 'kind': kind})
            return result
        # 3) 定价：按档位算，不乘张数
        price = _price_of(module('shop'), key)
        # 4) 余额预检：不够就当场说清楚，不扣钱、不标记 claimed
        try:
            balance = await economy.get_balance(app, uid)
        except economy.EconomyUnavailable:
            result = {'ok': False, 'reason': 'no_economy', 'detail': None, 'degraded': False}
            result.update(empty)
            return result
        except Exception:  # 余额查不到不影响下单：下面 deduct 才是权威判定
            balance = None
        if price > 0 and balance is not None and balance < price:
            result = {'ok': False, 'reason': 'insufficient', 'detail': None,
                      'degraded': False, 'save': save}
            result.update(empty)
            result.update({'pack': key, 'kind': kind, 'price': price, 'cost': price,
                           'balance': balance, 'need': price})
            return result
        # 5) 扣费（只有这一步成功才继续往下走）
        paid = {'balance': balance}
        if price > 0:
            try:
                paid = await economy.deduct(app, uid, price, 'market_buy', detail=key)
            except economy.EconomyUnavailable:
                result = {'ok': False, 'reason': 'no_economy', 'detail': None,
                          'degraded': False}
                result.update(empty)
                return result
            except economy.InsufficientCoins as error:
                result = {'ok': False, 'reason': 'insufficient', 'detail': None,
                          'degraded': False, 'save': save}
                result.update(empty)
                result.update({'pack': key, 'kind': kind, 'price': price, 'cost': price,
                               'balance': error.balance, 'need': error.need})
                return result
            except Exception as error:
                runtime.log.exception('市场扣费失败')
                return _failed(error, **empty)
        # 6) 扣费成功 → 落库（标记 claimed + 卡包进 save['packs']）
        try:
            raw = _call(fn, dict(values, index=slot_index, i=slot_index, slot=slot_index))
            result = _normalize_claim(raw, save)
            if not result.get('ok'):
                raise RuntimeError(f"市场领取失败：{result.get('reason')}")
        except Exception as error:
            # 7) 落库失败 → 退款（钱和包必须同进同出）
            runtime.log.error(f'市场领取落库失败，尝试退款：{uid} {key} {price} 金币')
            runtime.log.exception('市场领取落库失败')
            if price > 0:
                try:
                    await economy.add(app, uid, price, 'market_refund', detail=key)
                except Exception:
                    runtime.log.exception(f'市场退款失败：{uid} {key} {price} 金币')
            return _failed(error, **empty)
        result.update({'kind': kind, 'price': price, 'cost': price,
                       'balance': (paid or {}).get('balance'),
                       'detail': None, 'degraded': False})
        result['save'] = store.put_save(uid, save)
        # S2：货架购买的包记进服务端账本
        _record_pack_grants(uid, before_packs, save, ledger.KIND_SHOP)
        audit.log('market_buy', actor=uid, target=key, detail=f'货架购买 {key}',
                  cost=price, balance=result.get('balance'))
        return result


def _as_index(value):
    """报价下标：整数（不含 bool）通过，其余返回 ``None``。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _claim_market(user_id, name: str, index=None, now_ms=None) -> dict:
    """**免费**领取类动作的统一实现（模块原地改 save，这里负责落盘）。

    只剩两条免费渠道在用：``claim_base``（每日基础包）与 ``claim_gold``
    （等级里程碑黄金包）。货架报价要花金币，走 :func:`claim_offer`。
    """
    market = module('market')
    if market is None:
        return _pending(cards=[], pack=None)
    fn = getattr(market, name, None)
    if fn is None:
        result = _pending(cards=[], pack=None)
        result['detail'] = f'game.market 没有 {name} 函数'
        return result
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    with store.with_lock(user_id):
        save = store.get_save(user_id)
        before_packs = _pack_counts(save)
        values = {'save': save, 'data': save, 'save_state': save,
                  'user_id': user_id, 'uid': user_id, 'now_ms': now, 'now': now}
        if index is not None:
            values.update({'index': int(index), 'i': int(index), 'slot': int(index)})
        try:
            raw = _call(fn, values)
        except Exception as error:
            runtime.log.exception(f'{name} 失败')
            return _failed(error, cards=[], pack=None)
        result = _normalize_claim(raw, save)
        if result.get('ok'):
            result['save'] = store.put_save(user_id, save)
            # S2：市场免费渠道（基础包 / 等级黄金包）领到的包记进服务端账本
            _record_pack_grants(user_id, before_packs, save, ledger.KIND_CLAIM)
        return result


def _normalize_claim(raw, save: dict) -> dict:
    """领取类结果统一化。

    注意：``game.market`` 的返回值里 ``state`` 是**货架状态**而不是存档，
    所以这里只认 ``save`` / ``save_state``，绝不把 ``state`` 当存档写回去。
    """
    cards = []
    provided_save = None
    pack_key = None
    ok = True
    reason = None
    if isinstance(raw, dict):
        for name in ('cards', 'drawn', 'people', 'persons'):
            if isinstance(raw.get(name), (list, tuple)):
                cards = list(raw[name])
                break
        for name in ('save', 'save_state'):
            if isinstance(raw.get(name), dict):
                provided_save = raw[name]
                break
        pack_key = raw.get('pack') or raw.get('pack_key') or raw.get('key')
        ok = bool(raw.get('ok', True))
        reason = raw.get('reason')
    elif isinstance(raw, (list, tuple)):
        cards = list(raw)
    elif raw is None:
        ok, reason = False, 'error'
    persons = [person for person in (person_of(item) for item in cards) if person]
    final_save = provided_save if provided_save is not None else save
    if provided_save is None and persons:
        _add_to_save(final_save, persons)
    # cost/price/balance：免费渠道永远是 0 / 0 / None（付费购买由 claim_offer 覆盖）
    return {'ok': ok, 'reason': reason, 'detail': None, 'degraded': False,
            'cards': persons, 'save': final_save, 'pack': pack_key,
            'cost': 0, 'price': 0, 'balance': None}


def claim_base(user_id) -> dict:
    """**免费**领取基础包（5 分钟冷却，一次给 5 个）。返回结构同 :func:`claim_offer`。"""
    return _claim_market(user_id, 'claim_base')


def claim_gold(user_id) -> dict:
    """**免费**领取等级里程碑的黄金名人包。返回结构同 :func:`claim_offer`。"""
    return _claim_market(user_id, 'claim_gold')


# ---------------------------------------------------------------------------
# 卡包列表
# ---------------------------------------------------------------------------


def list_packs(user_id) -> list[dict]:
    """卡包清单（含拥有数量与是否为当前卡包）。

    返回 ``[{'key','name','shelf','tier','owned','current'}]``，``key`` 是
    ``packdata/packs.json`` 的卡包 key（不含 ``:张数``）。
    降级：``game.packs`` 缺失时直接读 ``packdata/packs.json``（数据是真的，
    只是"拥有数量"取自存档里的 ``packs`` 记录）。
    """
    save = store.get_save(user_id)
    packs = module('packs')
    owned: dict = {}
    if packs is not None:
        try:
            fn = getattr(packs, 'owned_keys', None) or getattr(packs, 'owned', None)
            if fn is not None:
                raw = _call(fn, {'save': save, 'data': save, 'state': save,
                                 'save_state': save, 'user_id': user_id})
                if isinstance(raw, dict):
                    owned = raw
                elif isinstance(raw, (list, tuple)):
                    owned = {str(key): 1 for key in raw}
        except Exception as error:
            runtime.log.warning(f'读取卡包拥有情况失败: {error}')
    if not owned:
        save_packs = save.get('packs')
        if isinstance(save_packs, dict):
            for key, value in save_packs.items():
                kind = str(key).split(':')[0]
                try:
                    owned[kind] = owned.get(kind, 0) + int(value or 0)
                except (TypeError, ValueError):
                    continue
        elif isinstance(save_packs, (list, tuple)):
            owned = {str(key).split(':')[0]: 1 for key in save_packs}
    current = current_pack(user_id).split(':')[0]
    items = []
    for key, info in game_data.PACK_KINDS.items():
        try:
            owned_count = int(owned.get(key) or 0)
        except (TypeError, ValueError):
            owned_count = 0
        items.append({
            'key': key,
            'name': info.get('name') or key,
            'shelf': info.get('shelf') or 'normal',
            'tier': _SHELF_TIERS.get(info.get('shelf') or 'normal', 0),
            'owned': owned_count,
            'current': key == current,
        })
    return items


def current_pack(user_id) -> str:
    """当前卡包（``'base:5'`` 这种带张数的完整 key；缺失时 ``'base:1'``）。"""
    save = store.get_save(user_id)
    for name in ('currentPack', 'current_pack', 'pack'):
        value = save.get(name)
        if isinstance(value, str) and str(value).split(':')[0] in game_data.PACK_KINDS:
            return value
    packs = save.get('packs')
    if isinstance(packs, dict):
        current = packs.get('current') or packs.get('pack')
        if isinstance(current, str) and str(current).split(':')[0] in game_data.PACK_KINDS:
            return current
    return 'base:1'


def set_current_pack(user_id, pack_key: str) -> dict:
    """切换当前卡包（写 ``save['currentPack']``，与原始存档字段一致）。

    原版只允许切换到**已拥有**的卡包（``save['packs']`` 里有剩余数量），
    因此这里先校验拥有情况，再挑同品类里张数最多的那一档。

    返回 ``{'ok': bool, 'reason': None|'invalid'|'not_owned', 'current': 'kind:N'}``。
    """
    kind = str(pack_key).split(':')[0]
    target = str(pack_key) if ':' in str(pack_key) else f'{kind}:1'
    if kind not in game_data.PACK_KINDS:
        return {'ok': False, 'reason': 'invalid', 'current': current_pack(user_id)}
    with store.with_lock(user_id):
        save = store.get_save(user_id)
        owned = save.get('packs') if isinstance(save.get('packs'), dict) else {}
        if owned:
            if not int(owned.get(target) or 0):
                same_kind = [key for key, count in owned.items()
                             if str(key).split(':')[0] == kind and int(count or 0) > 0]
                if not same_kind:
                    return {'ok': False, 'reason': 'not_owned', 'current': current_pack(user_id)}
                same_kind.sort(key=lambda key: -int(str(key).split(':')[1] or 1))
                target = same_kind[0]
        save['currentPack'] = target
        store.put_save(user_id, save)
    return {'ok': True, 'reason': None, 'current': target}


# ---------------------------------------------------------------------------
# 图鉴 / 奖杯 / 等级 / 我的
# ---------------------------------------------------------------------------


def binder(user_id, tier=None, page: int = 0, size: int = 12) -> dict:
    """图鉴分页。

    参数
    ----
    tier : ``None`` 全部 / ``0..4`` 稀有度索引 / ``str`` 稀有度键（``N``/``R``/``SR``/``SSR``/``UR``）
    page : 从 0 开始
    size : 每页条数

    返回 ``{'ok','entries':[{'person','collectIndex'}],'total','page','pages','tier','degraded'}``
    降级：``game.collection`` 缺失时直接读存档的卡键列表（用户真实收藏）。
    """
    tier_index = _tier_index(tier)
    save = store.get_save(user_id)
    collection = module('collection')
    degraded = True
    if collection is not None:
        fn = (getattr(collection, 'binder', None) or getattr(collection, 'list_cards', None)
              or getattr(collection, 'binder_page', None))
        if fn is not None:
            try:
                raw = _call(fn, {'save': save, 'data': save, 'state': save, 'save_state': save,
                                 'user_id': user_id, 'tier': tier_index, 'tier_key': tier,
                                 'page': page, 'size': size, 'offset': page * size,
                                 'limit': size})
                normalized = _normalize_binder(raw, tier_index, page, size)
                if normalized is not None:
                    normalized['degraded'] = False
                    return normalized
            except Exception as error:
                runtime.log.warning(f'图鉴模块调用失败，改用存档直读: {error}')
    lookup = _collect_index_lookup(save)
    entries = []
    for key in _card_keys(save):
        person = _load_person_cached(key)
        if not person:
            continue
        if tier_index is not None and int(person.get('tier') or 0) != tier_index:
            continue
        entries.append({'person': person, 'collectIndex': lookup.get(key)})
    entries.sort(key=lambda item: -int(item['person'].get('score') or 0))
    total = len(entries)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    tiers = [0, 0, 0, 0, 0]
    for entry in entries:
        tier_value = int(entry['person'].get('tier') or 0)
        if 0 <= tier_value < 5:
            tiers[tier_value] += 1
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': degraded,
            'entries': entries[page * size:(page + 1) * size], 'total': total,
            'page': page, 'pages': pages, 'tier': tier_index, 'counts': tiers}


def _tier_index(tier):
    """稀有度键 → 索引（``'SR'`` → 2）；已经是数字则直接返回。"""
    if tier is None or isinstance(tier, bool):
        return None
    if isinstance(tier, int):
        return tier if 0 <= tier <= 4 else None
    text = str(tier).strip().upper()
    if text.isdigit():
        value = int(text)
        return value if 0 <= value <= 4 else None
    for index, rarity in enumerate(game_data.RARITIES):
        if text in {str(rarity.get('key', '')).upper(), str(rarity.get('short', '')).upper()}:
            return index
    return None


def _normalize_binder(raw, tier_index, page, size):
    """图鉴模块返回值统一化；结构不符时返回 ``None`` 交给本地实现。

    兼容两种条目结构：``{'person': {...}, 'collectIndex': n}`` 与直接是 person 字典。
    """
    if isinstance(raw, dict):
        items = raw.get('entries') or raw.get('items') or raw.get('cards')
        if not isinstance(items, (list, tuple)):
            return None
    elif isinstance(raw, (list, tuple)):
        items = raw
    else:
        return None
    entries = []
    for item in items:
        collect_index = None
        if isinstance(item, dict) and isinstance(item.get('person'), dict):
            person = person_of(item['person'])
            collect_index = item.get('collectIndex', item['person'].get('collectIndex'))
        else:
            person = person_of(item)
            collect_index = item.get('collectIndex') if isinstance(item, dict) else None
        if not person:
            continue
        entries.append({'person': person, 'collectIndex': collect_index})
    total = int(raw.get('total')) if isinstance(raw, dict) and raw.get('total') is not None else len(entries)
    pages = int(raw.get('pages') or 0) if isinstance(raw, dict) else 0
    if pages <= 0:
        pages = max(1, (total + size - 1) // size)
    # 模块返回的 page 才是裁剪过的真实页码；没有就用请求值
    current_page = raw.get('page') if isinstance(raw, dict) else None
    try:
        current_page = int(current_page)
    except (TypeError, ValueError):
        current_page = int(page or 0)
    current_page = max(0, min(pages - 1, current_page))
    counts = raw.get('counts') if isinstance(raw, dict) else None
    return {'ok': True, 'reason': None, 'detail': None,
            'entries': entries, 'total': total, 'page': current_page,
            'pages': pages, 'tier': tier_index, 'counts': counts}


def trophies(user_id) -> dict:
    """奖杯列表。

    返回 ``{'ok','items':[{'track','name','level','value','target','done'}],
    'done','total','degraded','reason'}``。
    降级：``game.trophy`` 缺失时展示存档里已有的奖杯计数（``save['trophy']['n']``）。
    """
    save = store.get_save(user_id)
    trophy = module('trophy')
    if trophy is not None:
        fn = (getattr(trophy, 'trophies', None) or getattr(trophy, 'state', None)
              or getattr(trophy, 'list_trophies', None))
        if fn is not None:
            try:
                raw = _call(fn, {'save': save, 'data': save, 'state': save,
                                 'save_state': save, 'user_id': user_id})
                items = _normalize_trophies(raw)
                if items is not None:
                    done = sum(1 for item in items if item.get('done'))
                    return {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
                            'items': items, 'done': done, 'total': len(items)}
            except Exception as error:
                runtime.log.warning(f'奖杯模块调用失败，改用存档直读: {error}')
    state = save.get('trophy') if isinstance(save.get('trophy'), dict) else {}
    counters = state.get('n') if isinstance(state.get('n'), dict) else {}
    items = [{'track': str(key), 'name': str(key), 'level': 0,
              'value': int(value or 0), 'target': None, 'done': False}
             for key, value in counters.items()
             if isinstance(value, (int, float))]
    items.sort(key=lambda item: -item['value'])
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': True,
            'items': items, 'done': 0, 'total': len(items)}


def _normalize_trophies(raw):
    """把各种奖杯结构整理成 ``[{track,name,level,value,target,done}]``。"""
    if isinstance(raw, dict):
        if isinstance(raw.get('items'), (list, tuple)):
            source = list(raw['items'])
        else:
            source = [{'track': str(key), 'value': value} for key, value in raw.items()
                      if isinstance(value, (int, float))]
    elif isinstance(raw, (list, tuple)):
        source = list(raw)
    else:
        return None
    items = []
    for entry in source:
        if isinstance(entry, str):
            entry = {'track': entry}
        if not isinstance(entry, dict):
            continue
        level = int(entry.get('level') or entry.get('tier') or 0)
        count = int(entry.get('count') or entry.get('value') or 0)
        target = entry.get('target')
        track = str(entry.get('track') or entry.get('key') or entry.get('name') or '')
        items.append({
            'id': entry.get('id') or track,
            'track': track,
            'name': str(entry.get('name') or entry.get('title') or track),
            'level': level,
            'reached': int(entry.get('reached') or level),
            'value': count,
            'target': int(target) if isinstance(target, (int, float)) else None,
            'done': bool(entry.get('done') or (isinstance(target, (int, float))
                                               and count >= target)),
            # 目标文案（原版 `goal(n)` 渲染结果，例如「拥有 50 张 R」）
            'goal': entry.get('goal'),
            'grade': entry.get('grade'),
            'retired': bool(entry.get('retired')),
        })
    return items


def level_info(user_id) -> dict:
    """等级与充能进度。

    返回 ``{'ok','lv','charge','cells','tints','chests','weights','progress','degraded'}``；
    ``weights`` 是当前等级下 5 档稀有度的权重（``game.level`` 就绪时是真实值）。
    """
    save = store.get_save(user_id)
    state = save.get('level') if isinstance(save.get('level'), dict) else {}
    lv = int(state.get('lv') or 1)
    charge = int(state.get('charge') or 0)
    tints = list(state.get('tints') or [])
    level_module = module('level')
    cells = int(getattr(level_module, 'LEVEL_CELLS', 10) or 10) if level_module else 10
    weights = None
    if level_module is not None:
        try:
            weights = [float(value) for value in level_module.level_weights(lv)]
        except Exception as error:
            runtime.log.warning(f'等级权重计算失败: {error}')
    return {
        'ok': True, 'reason': None, 'detail': None, 'degraded': level_module is None,
        'lv': lv, 'charge': max(0, min(cells, charge)), 'cells': cells,
        'tints': tints, 'chests': int(save.get('chests') or 0),
        'weights': weights, 'progress': round(min(1.0, charge / cells), 3) if cells else 0.0,
    }


def profile(user_id) -> dict:
    """``/我的`` 用的个人统计（``game.collection.stats`` 就绪时口径与原版一致）。"""
    save = store.get_save(user_id)
    tiers = [0, 0, 0, 0, 0]
    best = None
    for key in _card_keys(save):
        person = _load_person_cached(key)
        if not person:
            continue
        tier = int(person.get('tier') or 0)
        if 0 <= tier < len(tiers):
            tiers[tier] += 1
        if best is None or int(person.get('score') or 0) > int(best.get('score') or 0):
            best = person
    level = level_info(user_id)
    extra = None
    collection = module('collection')
    if collection is not None and hasattr(collection, 'stats'):
        try:
            extra = collection.stats(save)
        except Exception as error:
            runtime.log.warning(f'收藏统计失败: {error}')
    return {
        'ok': True, 'reason': None, 'detail': None, 'degraded': level['degraded'],
        'total': len(_card_keys(save)), 'tiers': tiers, 'best': best,
        'lv': level['lv'], 'charge': level['charge'], 'cells': level['cells'],
        'chests': level['chests'], 'draws': int(save.get('draws') or 0),
        'gifted': len(save.get('gifted') or []) if isinstance(save.get('gifted'), list) else 0,
        'packs': save.get('packs') if isinstance(save.get('packs'), dict) else {},
        'stats': extra,
        'save': save,
    }


# ---------------------------------------------------------------------------
# 礼物与分享
# ---------------------------------------------------------------------------


def _auction_of_card(save: dict, key: str, user_id) -> dict | None:
    """这张卡是不是**正挂在拍卖行**里（是则返回那条拍卖记录的摘要）。

    只认"自己挂的"那一条：卡键是 ``id:age``，不同用户可能拥有同一个卡键，
    按卡键全局匹配会把别人的拍卖算到自己头上。
    """
    auction = module('auction')
    if auction is None:
        return None
    found = None
    locked = getattr(auction, 'locked_of', None)
    if locked is not None:
        try:
            locks = locked(save, user_id) or {}
            if key in locks:
                found = {'id': locks.get(key), 'key': key, 'uid': str(user_id or '')}
        except Exception as error:  # 拍卖模块坏了也不该把分享打挂
            runtime.log.warning(f'拍卖锁检查失败: {error}')
    if found is not None:
        return found
    opener = getattr(auction, 'open_of_card', None)
    if opener is None:
        return None
    try:
        row = opener(key)
    except Exception as error:
        runtime.log.warning(f'拍卖记录查询失败: {error}')
        return None
    if isinstance(row, dict) and str(row.get('uid') or '') == str(user_id or ''):
        return row
    return None


def share_card(user_id, uid) -> dict:
    """把一张卡**转移**给别人：生成礼物码，并立刻把它从分享者的收藏里移出。

    「分享 = 送出」：码生成成功的那一刻，这张卡就已经不在分享者图鉴里了；对方
    ``claim_gift`` 领到之后才进他的收藏。码一直没人领，这张卡就悬空消失
    （符合"分享出去就失去"的语义，不做回收）。

    一致性：**移除卡片与写库在同一个** ``store.with_lock(user_id)`` 里完成，
    不会出现"码生成了、卡还在"；``put_save`` 失败会把卡按原位置放回去并返回
    ``reason='store'``。正在拍卖的卡直接拒绝（``reason='auctioning'``），
    因为它的归属已经交给拍卖行了。

    参数 ``uid`` 可以是卡数据、``'id:age'`` 或卡牌编号。

    返回 ``{'ok','reason','detail','degraded','person','key','code','save','total',
    'auction'}``；``reason`` 可能是 ``'invalid'``（编号认不出）/ ``'pending'``
    （礼物模块缺失）/ ``'not_owned'``（图鉴里没有这张卡）/ ``'auctioning'``/
    ``'encode'``（编码失败，卡未动）/ ``'store'``（落库失败，已回滚）/
    ``'error'``（收藏模块缺失，分享整体取消，卡未动）。
    """
    person = person_of(uid)
    base = {'ok': False, 'reason': None, 'detail': None, 'degraded': False,
            'person': person, 'key': None, 'code': '', 'save': None,
            'total': 0, 'auction': None}
    if person is None:
        return {**base, 'reason': 'invalid', 'detail': '编号认不出来'}
    key = person_key_of(person)
    if not key:
        return {**base, 'reason': 'invalid', 'detail': '卡数据里没有 id/age'}
    base['key'] = key
    gift = module('gift')
    if gift is None or not hasattr(gift, 'encode'):
        return {**base, 'reason': 'pending', 'degraded': True}
    collection = module('collection')
    remove = getattr(collection, 'remove_card', None) if collection is not None else None
    restore = getattr(collection, 'restore_card', None) if collection is not None else None
    if remove is None or restore is None:
        # game.collection 缺失时宁可整条分享失败，也不要在"移不掉卡"的情况下发出码
        return {**base, 'reason': 'error', 'degraded': True,
                'detail': 'game.collection 不可用，分享已取消'}
    with store.with_lock(user_id):
        save = store.get_save(user_id)
        base['save'] = save
        auction = _auction_of_card(save, key, user_id)
        if auction is not None:
            return {**base, 'reason': 'auctioning', 'auction': auction}
        if key not in set(_card_keys(save)):
            return {**base, 'reason': 'not_owned'}
        try:
            code = str(gift.encode(person))
        except Exception as error:
            runtime.log.warning(f'生成礼物码失败: {error}')
            return {**base, 'reason': 'encode', 'detail': str(error)}
        index = _collect_index_of(save, person)
        person = dict(person)
        if index:
            person['collectIndex'] = index
        base['person'] = person
        undo = remove(save, key)
        if undo is None:  # keys 与 cards 都没这张卡（正常不会走到）
            return {**base, 'reason': 'not_owned'}
        try:
            save = store.put_save(user_id, save)
        except Exception as error:
            # 码已经算出来了，但存档没写进去 → 必须把卡放回去，不能"码在外、卡没了"
            runtime.log.exception('分享落库失败，回滚这张卡')
            try:
                restore(save, undo)
                store.put_save(user_id, save)
            except Exception:
                runtime.log.exception('分享回滚失败（请用 /导入 恢复存档）')
            return {**base, 'reason': 'store', 'detail': str(error)}
        audit.log('share', actor=user_id, target=key,
                  detail=f'分享礼物码 {code}（卡已移出图鉴）', code=code, card=key)
        audit.record_share(code, user_id, key)
        return {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
                'person': person, 'key': key, 'code': code, 'save': save,
                'total': len(_card_keys(save)), 'auction': None}


def share_code(user_id, uid) -> str:
    """兼容旧调用：只返回礼物码字符串（内部走 :func:`share_card`，**同样会把卡送出去**）。

    无法分享时返回 ``''``。新代码请直接用 :func:`share_card` 拿原因码。
    """
    return str(share_card(user_id, uid).get('code') or '')


def claim_gift(user_id, code: str) -> dict:
    """用礼物码领一张卡（原版 ``redeemGift`` + ``confirmGift`` 的等价实现）。

    与原版一致：每日上限 ``gift.daily_limit``（默认 3）、同一张卡不能重复领、
    愿望随礼物码一起带过来（写入 ``save['cardWishes']``）、并推进等级充能。

    返回 ``{'ok','person','save','added','daily_used','daily_limit','degraded','reason'}``；
    ``reason`` 可能是 ``'pending'``（礼物模块缺失）/ ``'invalid'``（码不合法）/ ``'owned'``。
    """
    gift = module('gift')
    if gift is None or not hasattr(gift, 'decode'):
        return _pending(person=None, added=False, daily_used=0, daily_limit=0)
    try:
        decoded = gift.decode(code)
    except Exception as error:
        runtime.log.warning(f'礼物码解析失败: {error}')
        decoded = None
    if not decoded:
        return {'ok': False, 'reason': 'invalid', 'detail': None, 'degraded': False,
                'person': None, 'added': False, 'daily_used': 0, 'daily_limit': 0}
    person = person_of(decoded)
    if person is None:
        return {'ok': False, 'reason': 'invalid', 'detail': 'decode 结果无法还原卡牌',
                'degraded': False, 'person': None, 'added': False,
                'daily_used': 0, 'daily_limit': 0}
    limit = int(runtime.config_get('gift.daily_limit', 3) or 0)
    wish = decoded.get('wish') if isinstance(decoded, dict) else None
    if wish:
        wishes = module('wishes')
        if wishes is not None and hasattr(wishes, 'apply_wish'):
            try:
                person = wishes.apply_wish(person, wish)
            except Exception as error:
                runtime.log.warning(f'礼物愿望应用失败: {error}')
    with store.with_lock(user_id):
        save = store.get_save(user_id)
        today = time.strftime('%Y-%m-%d')
        day = save.get('giftDay') if isinstance(save.get('giftDay'), dict) else None
        if not day or day.get('day') != today:
            day = {'day': today, 'count': 0}
            save['giftDay'] = day
        used = int(day.get('count') or 0)
        base = {'person': person, 'save': save, 'added': False,
                'daily_used': used, 'daily_limit': limit, 'degraded': False}
        if limit and used >= limit:
            return {'ok': False, 'reason': 'limit', 'detail': None, **base}
        key = person_key_of(person)
        owned = key in _card_keys(save)
        if owned and isinstance(save.get('keys'), list):
            return {'ok': False, 'reason': 'owned', 'detail': None, **base}
        _add_to_save(save, [person])
        if isinstance(save.get('keys'), list):
            if wish and int(wish) != int(person.get('wishId') or 0):
                wishes_map = save.get('cardWishes')
                if not isinstance(wishes_map, dict):
                    wishes_map = save['cardWishes'] = {}
                wishes_map[key] = int(wish)
            gifted = save.get('gifted')
            if not isinstance(gifted, list):
                gifted = save['gifted'] = []
            gifted.append(key)
        day['count'] = used + 1
        trophy_state = save.get('trophy')
        if isinstance(trophy_state, dict):
            counters = trophy_state.get('n')
            if isinstance(counters, dict):
                counters['gifts'] = int(counters.get('gifts') or 0) + 1
        apply_level_growth(save, [person])
        save = store.put_save(user_id, save)
        # S2：礼物码领到的卡记进服务端账本
        _record_card_grant(user_id, key, ledger.KIND_GIFT)
    audit.log('gift', actor=user_id, target=key, detail=f'领取礼物码 {code}',
              code=code, card=key)
    audit.claim_share(code, user_id)
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
            'person': person, 'save': save, 'added': True,
            'daily_used': used + 1, 'daily_limit': limit}


def gift_bits(code: str):
    """礼物码 → 125 位（分享卡水印用）；模块缺失返回 ``None``。"""
    gift = module('gift')
    if gift is None:
        return None
    try:
        fn = getattr(gift, 'watermark_bits', None) or getattr(gift, 'bits', None)
        return fn(code) if fn else None
    except Exception as error:
        runtime.log.warning(f'礼物码位图失败: {error}')
        return None


# ---------------------------------------------------------------------------
# 查卡
# ---------------------------------------------------------------------------


def find_card(user_id, serial_or_uid) -> dict:
    """按卡牌编号 / ``id:age`` 查一张卡。

    返回 ``{'ok','person','owned','collectIndex','serial','reason'}``；
    ``owned=False`` 表示这张卡不在该用户收藏里（卡面照样可以算出来）。
    """
    parsed = parse_card_query(serial_or_uid) if isinstance(serial_or_uid, str) else None
    if parsed is None:
        key = person_key_of(serial_or_uid)
        parsed = parse_card_query(key) if key else None
    if parsed is None:
        return {'ok': False, 'reason': 'invalid', 'detail': None,
                'person': None, 'owned': False, 'collectIndex': None, 'serial': None}
    person_id, age = parsed
    save = store.get_save(user_id)
    lookup = _collect_index_lookup(save)
    collection = module('collection')
    if collection is not None and hasattr(collection, 'find_card'):
        try:
            person = collection.find_card(save, serial_or_uid if isinstance(serial_or_uid, str)
                                          else f'{person_id}:{age}')
        except Exception as error:
            runtime.log.warning(f'收藏模块查卡失败，改用本地实现: {error}')
            person = None
        if person:
            key = person_key_of(person)
            return {'ok': True, 'reason': None, 'detail': None, 'person': person,
                    'owned': key in lookup, 'collectIndex': lookup.get(key),
                    'serial': _serial_of(person)}
    if age is not None:
        person = _load_person_cached(f'{person_id}:{age}')
        if person:
            key = person_key_of(person)
            return {'ok': True, 'reason': None, 'detail': None, 'person': person,
                    'owned': key in lookup, 'collectIndex': lookup.get(key),
                    'serial': _serial_of(person)}
    best = None
    for key in _card_keys(save):
        person = _load_person_cached(key)
        if person and int(person.get('id') or 0) == person_id:
            if best is None or int(person.get('score') or 0) > int(best.get('score') or 0):
                best = person
    if best is not None:
        return {'ok': True, 'reason': None, 'detail': None, 'person': best,
                'owned': True, 'collectIndex': lookup.get(person_key_of(best)),
                'serial': _serial_of(best)}
    person = _load_person_cached(f'{person_id}:0')
    if person is None:
        return {'ok': False, 'reason': 'invalid', 'detail': None, 'person': None,
                'owned': False, 'collectIndex': None, 'serial': None}
    return {'ok': True, 'reason': None, 'detail': None, 'person': person,
            'owned': False, 'collectIndex': None, 'serial': _serial_of(person)}


def _serial_of(person: dict) -> str:
    """卡牌编号（与卡面完全一致：复用 ``render.card_image.card_serial``）。"""
    try:
        from ..render import card_image

        return card_image.card_serial(person)
    except Exception:
        pass
    try:
        return f"{int(person['id']):013d}-{int(person['age']):04d}"
    except (KeyError, TypeError, ValueError):
        return ''


def card_fields(person: dict) -> dict:
    """Web 预览页展示用的字段摘要（稀有度/分数/六维/天赋/愿望/编号）。"""
    if not isinstance(person, dict):
        return {}
    rarity = game_data.RARITIES[int(person.get('tier') or 0)]
    attributes = person.get('attributes') or []
    return {
        'serial': _serial_of(person),
        'key': person_key_of(person),
        'name': person.get('name'),
        'tier': int(person.get('tier') or 0),
        'rarity': rarity.get('key'),
        'rarity_label': rarity.get('label'),
        'rarity_short': rarity.get('short'),
        'score': person.get('score'),
        'role': person.get('role'),
        'age': person.get('age'),
        'year': person.get('year'),
        'era': person.get('era'),
        'nation': person.get('nation'),
        'place': person.get('place'),
        'wish': person.get('wish'),
        'attributes': [
            {'name': item.get('name'), 'score': item.get('score'), 'rank': item.get('rank')}
            for item in attributes if isinstance(item, dict)
        ],
        'talents': [
            {
                'name': (game_data.ABILITIES[item['i']]['name']
                         if isinstance(item, dict) and 0 <= int(item.get('i') or 0) < len(game_data.ABILITIES)
                         else None),
                'tier': int(item.get('tier') or 0) if isinstance(item, dict) else 0,
            }
            for item in (person.get('tags') or [])
        ],
        'collectIndex': person.get('collectIndex'),
    }


# ---------------------------------------------------------------------------
# 存档导入导出（转发给 store，handler 少 import 一层）
# ---------------------------------------------------------------------------


def export_text(user_id) -> str:
    """导出用户存档文本。"""
    return store.export_text(user_id)


def import_text(user_id, text: str) -> dict:
    """导入存档文本，返回 ``{'ok','save','reason','detail','violations'}``。

    导入是玩家能自己塞存档的另一条入口（和网页的 ``POST /state`` 等价），所以它走
    **和网页完全一样的两道闸**：

    1. ``game.validate.validate_upload`` —— 增量校验（``security.strict=true`` 时只要有
       服务端解释不了的增量就直接拒绝，``reason='invalid_save'``）；
    2. ``game.authority.merge_upload`` —— **服务端权威合并**：卡 / 包 / 开包数 / 等级 /
       保底 / 剧情 / 市场 / 奖杯一律取服务端现值，导入进来的只有装饰项（音效、收藏夹、
       改名、愿望……）能生效，而且照样要过"指向的卡必须真的在图鉴里"这类校验。

    换句话说：``/导入`` 能恢复"设置"，恢复不了"资产" —— 手里拿着一份改过的存档文本
    也变不出卡和包来（导入**不带抽卡租约**，所以它永远走"只认服务端资产"这条路）。
    """
    # 先解析（不落库），再校验，最后才写库：避免"写进去了才发现是作弊档"
    parse = getattr(store, '_from_text', None)
    try:
        parsed = parse(text) if parse is not None else None
    except ValueError as error:
        return {'ok': False, 'reason': 'invalid', 'detail': str(error), 'save': None}
    except Exception as error:
        runtime.log.exception('解析导入存档失败')
        return {'ok': False, 'reason': 'error', 'detail': str(error), 'save': None}
    if not isinstance(parsed, dict):        # 解析器不可用：退回"直通导入"
        try:
            save = store.import_text(user_id, text)
        except ValueError as error:
            return {'ok': False, 'reason': 'invalid', 'detail': str(error), 'save': None}
        except Exception as error:
            runtime.log.exception('导入存档失败')
            return {'ok': False, 'reason': 'error', 'detail': str(error), 'save': None}
        return {'ok': True, 'reason': None, 'detail': None, 'save': save, 'violations': []}
    uid = str(user_id or '').strip() or 'unknown'
    with store.with_lock(uid):
        stored = store.get_save(uid)
        try:
            from . import validate as validate_module
            outcome = validate_module.validate_upload(uid, parsed, stored)
        except Exception as error:          # 校验自己坏了：不能卡住导入
            runtime.log.warning(f'导入校验异常（{uid}），按原样导入：{error}')
            outcome = {'ok': True, 'reason': None, 'save': parsed, 'violations': []}
        violations = outcome.get('violations') or []
        if not outcome.get('ok'):
            return {'ok': False, 'reason': outcome.get('reason') or 'invalid_save',
                    'detail': '存档里有服务端解释不了的增量，已拒绝导入',
                    'save': stored, 'violations': violations}
        # ---- S3：服务端权威合并（导入也只能改装饰项，改不了资产）----
        try:
            from . import authority as authority_module
            merged = authority_module.merge_upload(uid, parsed, stored)
        except Exception as error:          # 合并坏了：退回校验后的那份（绝不卡住导入）
            runtime.log.warning(f'导入权威合并异常（{uid}），改用校验结果：{error}')
            merged = outcome.get('save') or parsed
        if not isinstance(merged, dict):
            merged = stored
        save = store.put_save(uid, merged)
        try:
            ledger.snapshot_baseline(uid, save)
        except Exception as error:
            runtime.log.warning(f'导入后写账本基线失败（{uid}）：{error}')
    detail = None
    if violations:
        try:
            from . import validate as validate_module
            detail = '已按服务端数据修正：' + validate_module.violation_text(violations)
        except Exception:
            detail = '已按服务端数据修正'
    else:
        detail = ('导入完成：音效 / 收藏夹 / 改名 / 愿望等设置已恢复，'
                  '卡与卡包以服务端为准')
    return {'ok': True, 'reason': None, 'detail': detail, 'save': save,
            'violations': violations}


def reset(user_id) -> dict:
    """重置用户存档。"""
    return {'ok': True, 'reason': None, 'detail': None, 'save': store.reset_save(user_id)}


def prewarm() -> dict:
    """暖机：把引擎常用数据表跑一遍（``on_load`` 用）。"""
    started = time.time()
    try:
        person = identity.snapshot(identity.identity_of(17252811549), 329)
        return {'ok': bool(person), 'name': person.get('name') if person else None,
                'ms': int((time.time() - started) * 1000)}
    except Exception as error:
        runtime.log.warning(f'引擎暖机失败: {error}')
        return {'ok': False, 'error': str(error), 'ms': int((time.time() - started) * 1000)}

# ---------------------------------------------------------------------------
# 商店：金币买卡包（原版市场 market 完全不动）
#
# 金币只有一本账：一律走框架 ``modules/economy``（:mod:`game.economy`）。
# 没有经济模块时，商店与拍卖整体不可用：这里的函数返回 ``reason='no_economy'``，
# handler 回"经济模块未加载，请联系管理员"，**不会**自己另记余额、也不会改存档。
# 需要钱的动作都是 ``async``（框架模块是协程接口），异步里只做事件循环上的等待，
# sqlite / 存档这类阻塞活在 ``asyncio.to_thread`` 里干。
# ---------------------------------------------------------------------------


def _economy():
    """惰性拿金币适配层（``game.economy``）。"""
    return module('economy')


def _appid_of(appid='') -> str:
    """``appid`` 兜底：没传就用 ``bot.yaml`` 里第一个机器人（后台任务没有事件）。"""
    if appid:
        return str(appid)
    economy = _economy()
    try:
        return economy.default_appid() if economy is not None else ''
    except Exception:
        return ''


def economy_ready() -> bool:
    """框架经济模块是否可用（商店 / 拍卖据此决定能不能用）。"""
    economy = _economy()
    try:
        return bool(economy is not None and economy.available())
    except Exception:
        return False


async def shop_catalog(user_id, page: int = 0, per_page: int = 6, appid: str = '') -> dict:
    """商店清单（分页 + "能不能买"）。

    返回 ``{'ok','available','items','window','page','pages','total'}``；每项是
    ``{'key','name','shelf','tier','price','owned','cards','free_daily','available'}``。
    ``available=False``（没有经济模块）时清单照样有价格，但商店不可下单 ——
    前端据此把按钮置灰。

    注意：这里**不查余额**（金币查询是框架「经济系统」插件的事，本插件只在
    花钱/收钱的调用点用 ``get_balance`` 做校验或回显操作结果）。``appid`` 参数
    只为与其它门面函数保持一致的签名，商店页用不到。
    """
    shop = module('shop')
    empty = {'items': [], 'window': [], 'page': 0, 'pages': 1, 'total': 0,
             'available': economy_ready()}
    if shop is None:
        return _pending(**empty)
    try:
        page_data = await asyncio.to_thread(shop.catalog_page, store.get_save(user_id),
                                           page, per_page)
    except Exception as error:
        runtime.log.exception('读取商店清单失败')
        return _failed(error, **empty)
    result = {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
              'available': economy_ready()}
    result.update(page_data)
    return result


async def shop_buy(user_id, pack_key, count=1, appid: str = '') -> dict:
    """金币买卡包（扣币 + 存档加包，同一个用户锁里完成）。

    返回 ``{'ok','reason','cost','price','balance','pack','kind','count'}``；
    ``reason`` 可能是 ``'no_economy'``（没有经济模块，不动存档）、``'invalid'`` /
    ``'unknown-pack'`` / ``'not-for-sale'`` / ``'insufficient'``（见 :func:`game.shop.buy`）。
    """
    shop = module('shop')
    if shop is None:
        return _pending(cost=0, price=0, balance=None, pack=None, kind=None, count=0)
    if not economy_ready():
        return {'ok': False, 'reason': 'no_economy', 'detail': None, 'degraded': False,
                'cost': 0, 'price': 0, 'balance': None, 'pack': None, 'kind': None,
                'count': 0}
    uid = str(user_id or '').strip() or 'unknown'
    with store.with_lock(uid):
        save = store.get_save(uid)
        before_packs = _pack_counts(save)
        try:
            result = await shop.buy(save, uid, pack_key, count, appid=_appid_of(appid))
        except Exception as error:
            runtime.log.exception('购买卡包失败')
            return _failed(error, cost=0, price=0, balance=None, pack=None,
                           kind=None, count=0)
        if result.get('ok'):
            store.put_save(uid, save)
            # S2：金币商店买到的包记进服务端账本
            _record_pack_grants(uid, before_packs, save, ledger.KIND_SHOP)
    result.update({'detail': None, 'degraded': False})
    audit.log('shop_buy', actor=uid, target=str(result.get('pack') or pack_key),
              detail=(f"买 {result.get('count') or count} 个 {result.get('kind') or pack_key}"
                      f"，花了 {result.get('cost') or 0} 金币" if result.get('ok')
                      else f"买包失败：{result.get('reason')}"),
              ok=bool(result.get('ok')), reason=result.get('reason'),
              cost=result.get('cost') or 0, count=result.get('count') or 0)
    return result


def shop_price(pack_key) -> int:
    """某个卡包的金币售价（配置优先、档位兜底；模块缺失时 0）。"""
    shop = module('shop')
    if shop is None:
        return 0
    try:
        return int(shop.price_of(pack_key))
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# 拍卖行
# ---------------------------------------------------------------------------


def _card_brief(key) -> dict:
    """卡键 → 展示用的 ``{'key','name','serial','tier'}``（查不到就给个占位）。"""
    text = str(key or '')
    person = _load_person_cached(text) if ':' in text else None
    if not person:
        return {'key': text, 'name': '未知卡牌', 'serial': '', 'tier': 0}
    return {'key': text, 'name': person.get('name') or '？',
            'serial': _serial_of(person), 'tier': int(person.get('tier') or 0)}


def _decorate_auctions(rows) -> list[dict]:
    """拍卖记录补上卡面信息（名称/编号/稀有度）。"""
    items = []
    for row in rows or []:
        item = dict(row)
        item.update(_card_brief(item.get('pack')))
        item['key'] = item.get('pack')
        items.append(item)
    return items


def auction_list(now=None, limit: int = 20) -> dict:
    """拍卖行列表（还在竞价中的）。

    返回 ``{'ok','items','count','min_step','fee_rate','available'}``；``items``
    每项在拍卖记录之外还有 ``name`` / ``serial`` / ``tier`` / ``remaining`` / ``next_bid``。
    """
    auction = module('auction')
    if auction is None:
        return _pending(items=[], count=0, min_step=1, fee_rate=0.0, available=False)
    try:
        rows = auction.list_open(now, limit)
    except Exception as error:
        runtime.log.exception('读取拍卖行失败')
        return _failed(error, items=[], count=0, min_step=1, fee_rate=0.0,
                       available=economy_ready())
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
            'items': _decorate_auctions(rows), 'count': len(rows),
            'min_step': auction.min_step(), 'fee_rate': auction.fee_rate(),
            'available': economy_ready()}


def auction_mine(user_id, now=None, limit: int = 20) -> dict:
    """我挂过的拍卖（新的在前）。返回结构同 :func:`auction_list`。"""
    auction = module('auction')
    if auction is None:
        return _pending(items=[], count=0, min_step=1, fee_rate=0.0, available=False)
    try:
        rows = auction.mine(user_id, limit, now=now)
    except Exception as error:
        runtime.log.exception('读取我的拍卖失败')
        return _failed(error, items=[], count=0, min_step=1, fee_rate=0.0,
                       available=economy_ready())
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': False,
            'items': _decorate_auctions(rows), 'count': len(rows),
            'min_step': auction.min_step(), 'fee_rate': auction.fee_rate(),
            'available': economy_ready()}


def auction_get(auction_id, now=None) -> dict:
    """按 id 看一条拍卖（按钮 ``bc:auction:<id>`` 用）。

    返回 ``{'ok','reason','item','min_step','fee_rate','available'}``；
    找不到时 ``reason='not-found'``。
    """
    auction = module('auction')
    if auction is None:
        return _pending(item=None, min_step=1, fee_rate=0.0, available=False)
    try:
        row = auction.get(auction_id)
    except Exception as error:
        runtime.log.exception('读取拍卖详情失败')
        return _failed(error, item=None, min_step=1, fee_rate=0.0,
                       available=economy_ready())
    if row is None:
        return {'ok': False, 'reason': 'not-found', 'detail': None, 'degraded': False,
                'item': None, 'min_step': auction.min_step(), 'fee_rate': auction.fee_rate(),
                'available': economy_ready()}
    item = _decorate_auctions([row])[0]
    stamp = int(now if now is not None else time.time())
    step = auction.min_step()
    item['remaining'] = max(0, int(row['ends_at']) - stamp)
    item['next_bid'] = (int(row['top_bid']) + step) if row['top_bid'] else int(row['start_price'])
    return {'ok': True, 'reason': None, 'detail': None, 'degraded': False, 'item': item,
            'min_step': step, 'fee_rate': auction.fee_rate(), 'available': economy_ready()}


def auction_id_of(value):
    """``/出价`` 的第一个参数 → 拍卖 id（纯数字当 id，卡牌编号当卡去找在拍的那条）。"""
    text = str(value or '').strip()
    if not text:
        return None
    if text.lstrip('#').isdigit():
        return int(text.lstrip('#'))
    auction = module('auction')
    if auction is None:
        return None
    parsed = parse_card_query(text)
    key = person_key_of(f'{parsed[0]}:{parsed[1]}') if parsed else None
    if not key:
        return None
    try:
        row = auction.open_of_card(key)
    except Exception:
        runtime.log.exception('按卡牌编号找拍卖失败')
        return None
    return int(row['id']) if row else None


async def auction_create(user_id, seller, card, start_price, hours=None,
                         appid: str = '') -> dict:
    """把一张卡上架拍卖（卡立即锁进拍卖行）。

    返回 ``{'ok','reason','id','card','start_price','ends_at','hours','name'}``；
    ``reason`` 可能是 ``'no_economy'``（没有经济模块，卡不会锁）/ ``'invalid'`` /
    ``'not-owned'`` / ``'locked'`` / ``'price'``。
    """
    auction = module('auction')
    if auction is None:
        return _pending(id=None, card=None, start_price=0, ends_at=0, hours=0)
    if not economy_ready():
        return {'ok': False, 'reason': 'no_economy', 'detail': None, 'degraded': False,
                'id': None, 'card': None, 'start_price': 0, 'ends_at': 0, 'hours': 0}
    uid = str(user_id or '').strip() or 'unknown'

    def _work():
        with store.with_lock(uid):
            save = store.get_save(uid)
            outcome = auction.create(save, seller, uid, card, start_price, hours)
            if outcome.get('ok'):
                store.put_save(uid, save)
            return outcome

    try:
        result = await asyncio.to_thread(_work)
    except Exception as error:
        runtime.log.exception('上架拍卖失败')
        return _failed(error, id=None, card=None, start_price=0, ends_at=0, hours=0)
    result.update({'detail': None, 'degraded': False})
    if result.get('card'):
        result['name'] = _card_brief(result['card'])['name']
    audit.log('auction_create', actor=user_id, target=str(result.get('id') or ''),
              detail=(f"上架 {result.get('card')}，起拍 {result.get('start_price')} 金币"
                      if result.get('ok') else f"上架失败：{result.get('reason')}"),
              ok=bool(result.get('ok')), card=result.get('card'),
              price=result.get('start_price') or 0)
    return result


async def auction_bid(user_id, auction_id, amount, appid: str = '') -> dict:
    """出价（金币当场冻结，余额不足直接拒绝）。

    返回 ``{'ok','reason','id','amount','balance','min_bid','previous_bidder'}``；
    ``reason`` 可能是 ``'no_economy'``（没有经济模块，不冻结）/ ``'not-found'`` /
    ``'closed'`` / ``'expired'`` / ``'self'`` / ``'invalid'`` / ``'low'`` / ``'insufficient'``。
    """
    auction = module('auction')
    if auction is None:
        return _pending(id=None, amount=0, balance=None, min_bid=0, previous_bidder='')
    if not economy_ready():
        return {'ok': False, 'reason': 'no_economy', 'detail': None, 'degraded': False,
                'id': None, 'amount': 0, 'balance': None, 'min_bid': 0,
                'previous_bidder': ''}
    target = auction_id
    if not str(target or '').strip().lstrip('#').isdigit():
        target = auction_id_of(target)
        if target is None:
            return {'ok': False, 'reason': 'not-found', 'detail': None, 'degraded': False,
                    'id': None, 'amount': 0, 'balance': 0, 'min_bid': 0,
                    'previous_bidder': ''}
    auction_id = int(target)
    try:
        result = await auction.bid(None, user_id, auction_id, amount,
                                   appid=_appid_of(appid))
    except Exception as error:
        runtime.log.exception('拍卖出价失败')
        return _failed(error, id=None, amount=0, balance=None, min_bid=0,
                       previous_bidder='')
    result.update({'detail': None, 'degraded': False})
    if result.get('ok'):
        row = auction.get(auction_id) or {}
        result['card'] = (row or {}).get('pack')
        if result['card']:
            result['name'] = _card_brief(result['card'])['name']
    audit.log('auction_bid', actor=user_id, target=str(auction_id),
              detail=(f"出价 {result.get('amount')} 金币" if result.get('ok')
                      else f"出价失败：{result.get('reason')}"),
              ok=bool(result.get('ok')), amount=result.get('amount') or 0)
    return result


async def auction_settle(now=None, appid: str = '') -> dict:
    """结算到期拍卖（后台任务每 60 秒调一次）。返回结构见 :func:`game.auction.settle`。"""
    auction = module('auction')
    if auction is None:
        return _pending(settled=0, sold=[], unsold=[], fee_total=0)
    try:
        result = await auction.settle(now, appid=_appid_of(appid))
    except Exception as error:
        runtime.log.exception('拍卖结算失败')
        return _failed(error, settled=0, sold=[], unsold=[], fee_total=0)
    result.update({'reason': None, 'detail': None, 'degraded': False})
    for item in result.get('sold') or []:
        item.update(_card_brief(item.get('card')))
        audit.log('auction_settle', actor='settle', target=str(item.get('id') or ''),
                  detail=(f"成交：{item.get('card')} 归 {item.get('buyer')}，"
                          f"{item.get('amount')} 金币（税 {item.get('fee')}）"),
                  result='sold', card=item.get('card'), amount=item.get('amount') or 0)
    for item in result.get('unsold') or []:
        item.update(_card_brief(item.get('card')))
        audit.log('auction_settle', actor='settle', target=str(item.get('id') or ''),
                  detail=f"流拍：{item.get('card')} 退回 {item.get('seller')}",
                  result='unsold', card=item.get('card'))
    return result


def auction_close() -> None:
    """插件卸载时关掉拍卖行的 sqlite 连接。"""
    auction = module('auction')
    if auction is None:
        return
    try:
        auction.close()
    except Exception:
        runtime.log.exception('关闭拍卖行连接失败')


def auction_stats() -> dict:
    """拍卖行统计（``/设置`` 与后台诊断用）。"""
    auction = module('auction')
    if auction is None:
        return {'open': 0, 'sold': 0, 'unsold': 0, 'error': 0, 'total': 0,
                'fee_rate': 0.0, 'min_step': 1, 'hours': 24, 'economy': False}
    try:
        return auction.stats()
    except Exception:
        runtime.log.exception('读取拍卖行统计失败')
        return {'open': 0, 'sold': 0, 'unsold': 0, 'error': 0, 'total': 0,
                'fee_rate': 0.0, 'min_step': 1, 'hours': 24, 'economy': economy_ready()}
