"""上传存档的增量校验（S2：堵住"直接改 localStorage 加卡 / 加包 / 改等级"）。

设计原则 —— **宁可宽松，绝不把正常存档改坏**
------------------------------------------
所有钳制都只做两件事：

1. **砍掉服务端没发过的增量**（卡、包、次数、等级、宝箱、奖杯计数、元数据指向）；
2. **把服务端已知的真值补回来**（``draws`` 倒退时按服务端值补）。

绝不会因为校验而减少一份"服务器认过的正常数据"：每个上限都是
``服务端存档现值 + 服务端账本里真发过的量``，也就是说**玩家正常玩产生的增量一定
落在上限之内**；卖过卡（``keys`` 变少但等级不回退）、分享送卡之类"减少类"操作也不会
被误判（上限一律 ``max(服务端值, 重算值)``，见 ``level`` / ``chests`` / ``trophy``）。

两档行为（``security.strict``）
------------------------------
* ``strict = false``（默认）：``ok=True``，但落库的是**修正后**的存档，并记一条
  ``save_corrected`` 审计日志（谁被削了什么），先观察一段时间；
* ``strict = true``：只要有一条 violation 就 ``ok=False, reason='invalid_save'``，
  由调用方（``game.webstate.put_state``）拒绝写库并回权威存档。

对外 API::

    validate_upload(openid, incoming_save, stored_save) -> {
        'ok': bool,                  # strict=true 且有 violation 时为 False
        'reason': 'invalid_save' | None,
        'save': 修正后的存档,         # 永远可用，直接落库
        'violations': [{'field', 'delta', 'action': 'clamp'|'drop'}, ...],
    }
"""

from __future__ import annotations

import copy
import json

from .. import runtime
from . import ledger

try:      # 存档 schema（和 store / webstate 用同一份规则）
    from . import save as save_schema  # type: ignore
except Exception:      # pragma: no cover - save.py 是随包发布的，正常不会缺席
    save_schema = None

#: 市场货架一次几个报价（``claimed`` 的下标必须落在 0..5）
MARKET_SLOTS = 6
#: 愿望历史最多留多少条（与原版 ``RECENT_WISH_LIMIT`` 一致）
WISH_HISTORY_LIMIT = 99
#: 单次上传允许的 ``draws`` 增量上限的兜底值（配置 ``security.max_draw_delta`` 优先）
DEFAULT_MAX_DRAW_DELTA = 50
#: 客户端自增类奖杯计数器的容差（这些计数器没法从服务端反推，给一点余量）
COUNTER_SLACK = 30
#: 奖杯计数器里"跟着开包次数走"的那几个（含义见 ``game/trophy.py`` 的轨道表）
DRAW_COUNTERS = frozenset({'ten', 'gold', 'blue', 'twin', 'hotMax', 'dryMax',
                           'night', 'dawn', 'streak'})

#: 卡键 → 稀有度档位的缓存（``load_person`` 一次约 0.2ms，大存档按需才有值）
_TIER_CACHE: dict[str, int] = {}
_TIER_CACHE_MAX = 20000
#: 上一次记过的 violation 指纹（``(openid, 指纹)``），用于"同一份存档重复上传只记一次"
_LAST_SIG: dict[str, str] = {}


# ---------------------------------------------------------------------------
# 配置 / 小工具
# ---------------------------------------------------------------------------


def security_config() -> dict:
    """读 ``security`` 段（缺项按默认值补齐，值非法时退回默认）。"""
    raw = runtime.config_get('security', {})
    raw = raw if isinstance(raw, dict) else {}
    try:
        max_draw_delta = int(raw.get('max_draw_delta', DEFAULT_MAX_DRAW_DELTA))
    except (TypeError, ValueError):
        max_draw_delta = DEFAULT_MAX_DRAW_DELTA
    return {
        'strict': bool(raw.get('strict', False)),
        'max_draw_delta': max(0, min(10000, max_draw_delta)),
        'log_violations': bool(raw.get('log_violations', True)),
        # 过渡期放宽：服务端还没有抽卡租约记账时，把"本次 draws 增量"也算作合法的卡来源。
        # S1 的抽卡结算开始往账本里写 ``draw`` 之后这条会自动失效（见 _draw_slack）。
        'draw_slack': bool(raw.get('draw_slack', True)),
    }


def _int(value, default: int = 0) -> int:
    """任意值 → 整数（bool / 转不动 → 默认值）。"""
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            return default
    return number


def _non_negative(value, default: int = 0) -> int:
    """任意值 → 非负整数。"""
    number = _int(value, default)
    return number if number >= 0 else default


def _uid(openid) -> str:
    return str(openid or '').strip() or 'unknown'


def valid_key(key) -> bool:
    """这张卡能不能被还原成合法的 ``id:age``（原版 ``validKey`` 的同一条规则）。"""
    if save_schema is not None and hasattr(save_schema, 'valid_key'):
        try:
            return bool(save_schema.valid_key(key))
        except Exception:
            return False
    if not isinstance(key, str) or ':' not in key:
        return False
    left, _, right = key.partition(':')
    return left.isdigit() and right.isdigit()


def valid_pack_key(key) -> bool:
    """这个卡包键是否合法（原版 ``validPackKey``）。"""
    if save_schema is not None and hasattr(save_schema, 'valid_pack_key'):
        try:
            return bool(save_schema.valid_pack_key(key))
        except Exception:
            return False
    return isinstance(key, str) and ':' in key


def tier_of(key: str) -> int:
    """卡键 → 稀有度档位（0..4）；查不到的按 0（最低档）算，绝不抛错。"""
    cached = _TIER_CACHE.get(key)
    if cached is not None:
        return cached
    tier = 0
    try:
        from . import identity
        person = identity.load_person(key)
        if isinstance(person, dict):
            tier = _non_negative(person.get('tier'))
    except Exception:
        tier = 0
    if len(_TIER_CACHE) > _TIER_CACHE_MAX:      # 防大存档把内存吃光
        _TIER_CACHE.clear()
    _TIER_CACHE[key] = tier
    return tier


def exp_of_keys(keys) -> int:
    """一批卡能带来的充能格数（= ``level.apply_exp`` 的总经验）。"""
    try:
        from . import level
        charge_of = level.charge_for
    except Exception:      # pragma: no cover
        return 0
    total = 0
    for key in keys:
        total += charge_of(tier_of(key))
    return total


def _levels_from_exp(total_exp: int) -> int:
    """``total_exp`` 个充能格最多能升到几级（10 格一级，从 1 级起步）。"""
    try:
        from . import level
        cells = int(level.LEVEL_CELLS)
    except Exception:      # pragma: no cover
        cells = 10
    return 1 + max(0, int(total_exp)) // max(1, cells)


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def validate_upload(openid, incoming_save, stored_save) -> dict:
    """校验一次存档上传，返回 ``{'ok','reason','save','violations'}``。

    * ``incoming_save``：客户端传上来的存档（可以没经过 ``normalize``，本函数足够健壮）；
    * ``stored_save``：服务端当前权威存档（``store.get_save``）。

    本函数**不写库、不改入参**，也**绝不抛异常**（内部异常时退化成"原样放行"，
    并在返回值里带 ``error`` 字段，避免一次校验 bug 把玩家的存档卡死）。
    """
    uid = _uid(openid)
    violations: list[dict] = []
    cfg = security_config()

    def note(field: str, delta: int, action: str = 'clamp') -> None:
        """记一条 violation（delta = 被削掉的量，永远取正数）。"""
        amount = _int(delta)
        if amount > 0:
            violations.append({'field': str(field), 'delta': amount, 'action': action})

    try:
        save = copy.deepcopy(incoming_save) if isinstance(incoming_save, dict) else {}
        stored = stored_save if isinstance(stored_save, dict) else {}

        # ---- 服务端账本：这个时间点之后真发过什么 ----
        since = ledger.baseline_ts(uid)
        grants = ledger.granted_since(uid, since)

        # ---- ① draws：单调不减，单次增量 ≤ max_draw_delta ----
        stored_draws = _non_negative(stored.get('draws'))
        draws = _non_negative(save.get('draws'))
        max_draw_delta = cfg['max_draw_delta']
        draw_legit = True                 # 这次 draws 增量是不是"没被削过"的正常增量
        if draws < stored_draws:
            # 倒退 = 回滚作弊（或拿着旧存档上传）：按服务端真值补回来
            note('draws', stored_draws - draws)
            draws = stored_draws
            draw_legit = False
        elif draws - stored_draws > max_draw_delta:
            note('draws', draws - stored_draws - max_draw_delta)
            draws = stored_draws + max_draw_delta
            draw_legit = False
        save['draws'] = draws

        # ---- ② keys：非法卡剔除，超出"服务端发过的量"的部分砍掉 ----
        stored_keys = _key_list(stored.get('keys'))
        stored_set = set(stored_keys)
        keys, dropped_invalid, seen = [], 0, set()
        for key in _raw_key_list(save.get('keys')):
            # 非法（不是 ``id:age`` 字符串）或重复：一律剔除并计入 violation
            if not valid_key(key):
                dropped_invalid += 1
                continue
            if key in seen:
                dropped_invalid += 1
                continue
            seen.add(key)
            keys.append(key)
        note('keys', dropped_invalid, 'drop')

        # 过渡期放宽只认"没被削过的正常 draws 增量"：draws 本身都被钳制时，
        # 说明这份存档已经在改数据，不能再用它当"多几张卡的借口"。
        draw_slack = _draw_slack(uid, draws - stored_draws if draw_legit else 0,
                                 max_draw_delta, cfg)
        allowed_keys = len(stored_set) + _non_negative(grants.get('cards')) + draw_slack
        if len(keys) > allowed_keys:
            excess = len(keys) - allowed_keys
            kept, removed = [], 0
            for key in keys:
                # 只砍"服务端存档里本来没有的"卡：已有的一张都不动
                if removed < excess and key not in stored_set:
                    removed += 1
                    continue
                kept.append(key)
            keys = kept
            note('keys', removed, 'drop')
        save['keys'] = keys
        keys_set = set(keys)

        # ---- ③ packs：每个包种 ≤ 服务端现值 + 账本累加 ----
        stored_packs = stored.get('packs') if isinstance(stored.get('packs'), dict) else {}
        by_pack = grants.get('by_pack') if isinstance(grants.get('by_pack'), dict) else {}
        packs_in = save.get('packs') if isinstance(save.get('packs'), dict) else {}
        packs: dict[str, int] = {}
        for pack_key, count in packs_in.items():
            if not valid_pack_key(pack_key):
                continue
            count = _non_negative(count)
            if count <= 0:
                continue
            cap = _non_negative(stored_packs.get(pack_key)) + _non_negative(by_pack.get(pack_key))
            if count > cap:
                note(f'packs.{pack_key}', count - cap)
                count = cap
            if count > 0:
                packs[pack_key] = count
        save['packs'] = packs
        current = save.get('currentPack')
        if not (isinstance(current, str) and packs.get(current)):
            save['currentPack'] = next(iter(packs), 'base:1')

        # ---- ④ level：从卡重算等级上限，高于上限则钳制；charge 取模 10 ----
        stored_level = stored.get('level') if isinstance(stored.get('level'), dict) else {}
        stored_lv = max(1, _non_negative(stored_level.get('lv'), 1))
        stored_charge = min(9, _non_negative(stored_level.get('charge')))
        level_in = save.get('level') if isinstance(save.get('level'), dict) else {}
        lv = max(1, _non_negative(level_in.get('lv'), 1))
        charge = _int(level_in.get('charge')) % 10
        if lv > stored_lv:
            # 只有在"等级想往上走"时才重算（正常上传几乎都走不到这条，省掉大存档的开销）
            exp_total = exp_of_keys(keys)
            new_exp = exp_of_keys([key for key in keys if key not in stored_set])
            bound_lv = max(stored_lv + (stored_charge + new_exp) // 10,
                           _levels_from_exp(exp_total))
            if lv > bound_lv:
                note('level.lv', lv - bound_lv)
                lv, charge = bound_lv, 0
        tints = level_in.get('tints')
        level_out = {'lv': lv, 'charge': charge}
        if isinstance(tints, (list, tuple)):
            # 存档 schema 里 ``tints`` 恒在（正常存档也有可能是空数组）：形状必须保住，
            # 否则 put_state 落库时会把老存档的 ``tints`` 悄悄抹掉。
            level_out['tints'] = [min(4, _non_negative(tint)) for tint in list(tints)[:charge]]
        save['level'] = level_out

        # ---- ⑤ chests：每升一级掉一个宝箱，上限跟着等级走 ----
        stored_chests = _non_negative(stored.get('chests'))
        chests = _non_negative(save.get('chests'))
        max_chests = max(stored_chests, lv - 1)
        if chests > max_chests:
            note('chests', chests - max_chests)
            chests = max_chests
        save['chests'] = chests

        # ---- ⑥ trophy.n：计数器不得大于"可达值" ----
        _clamp_trophy(save, stored, uid, draws, len(keys), grants, note)

        # ---- ⑦ market.claimed / goldClaimLevel ----
        _clamp_market(save, stored, lv, note)

        # ---- ⑧ 指向卡片的元数据：key 必须在 keys 里 ----
        _clamp_card_refs(save, keys_set, note)

        # ---- ⑨ wishHistory：最多 99 条 ----
        history = save.get('wishHistory')
        if isinstance(history, (list, tuple)) and len(history) > WISH_HISTORY_LIMIT:
            note('wishHistory', len(history) - WISH_HISTORY_LIMIT, 'drop')
            save['wishHistory'] = list(history)[-WISH_HISTORY_LIMIT:]

        # ---- ⑩ 结论：strict 决定"拒绝"还是"只记录" ----
        strict = cfg['strict']
        ok = not (strict and violations)
        reason = 'invalid_save' if (strict and violations) else None
        if violations and cfg['log_violations']:
            _audit(uid, violations, ok, strict)
        return {'ok': ok, 'reason': reason, 'save': save, 'violations': violations}
    except Exception as error:      # 校验自己坏了：绝不能连累正常存档
        runtime.log.warning(f'存档校验内部异常，已按原样放行（{uid}）：{error}')
        safe = copy.deepcopy(incoming_save) if isinstance(incoming_save, dict) else {}
        return {'ok': True, 'reason': None, 'save': safe, 'violations': violations,
                'error': str(error)}


# ---------------------------------------------------------------------------
# 各条规则的小实现
# ---------------------------------------------------------------------------


def _key_list(values) -> list[str]:
    """存档 ``keys`` → 字符串列表（非列表给空）。"""
    if not isinstance(values, (list, tuple)):
        return []
    return [key for key in values if isinstance(key, str)]


def _raw_key_list(values) -> list:
    """存档 ``keys`` 的原样列表（非字符串项也留着，好被记成"剔除"的 violation）。"""
    if not isinstance(values, (list, tuple)):
        return []
    return list(values)


def _draw_slack(uid: str, draw_delta: int, max_draw_delta: int, cfg: dict) -> int:
    """过渡期"抽卡增量"放宽额度。

    S1（抽卡租约回放）落地之前，网页抽卡是**在浏览器里抽完再上传**的，服务端账本
    里不会有抽卡记录。这时如果严格按"服务端发过的卡"卡上限，正常抽卡就会被削 ——
    所以只要账本里还没有该用户的 ``draw`` 记录，就把"本次 draws 的合法增量"
    （已经按 ``max_draw_delta`` 夹过）当成合法的卡来源。

    S1 的抽卡结算开始写 ``draw`` 之后，这条自动归零（也可以手动把
    ``security.draw_slack`` 设成 false 立刻关掉）。
    """
    if not cfg.get('draw_slack', True):
        return 0
    if ledger.has_kind(uid, ledger.KIND_DRAW):
        return 0
    return max(0, min(_non_negative(draw_delta), _non_negative(max_draw_delta)))


def _clamp_trophy(save: dict, stored: dict, uid: str, draws: int, cards: int,
                  grants: dict, note) -> None:
    """``trophy['n']`` / ``trophy['legacy']`` 的各计数器不得大于可达值。"""
    trophy = save.get('trophy')
    if not isinstance(trophy, dict):
        return
    stored_trophy = stored.get('trophy') if isinstance(stored.get('trophy'), dict) else {}
    stored_n = stored_trophy.get('n') if isinstance(stored_trophy.get('n'), dict) else {}
    stored_legacy = stored_trophy.get('legacy') \
        if isinstance(stored_trophy.get('legacy'), dict) else {}
    by_kind = grants.get('by_kind') if isinstance(grants.get('by_kind'), dict) else {}
    for field in ('n', 'legacy'):
        counters = trophy.get(field)
        if not isinstance(counters, dict):
            continue
        stored_counters = stored_n if field == 'n' else stored_legacy
        for name, value in list(counters.items()):
            value = _non_negative(value)
            if value <= 0:
                continue
            cap = _counter_cap(str(name), draws, cards, by_kind,
                              _non_negative(stored_counters.get(name)))
            if value > cap:
                note(f'trophy.{field}.{name}', value - cap)
                counters[name] = cap


def _counter_cap(name: str, draws: int, cards: int, by_kind: dict, stored_value: int) -> int:
    """单个奖杯计数器的上限（``max(服务端现值, 可达值)``，再给客户端计数器一点余量）。"""
    if name in DRAW_COUNTERS:
        # 这些计数器都是"开包时 +1/累计"，天然 ≤ 开包次数
        return max(stored_value, draws)
    if name == 'market':
        # 市场领取次数（服务端动作，账本里有）
        return max(stored_value, draws + _non_negative(by_kind.get(ledger.KIND_CLAIM)) + COUNTER_SLACK)
    if name == 'gifts':
        gifts = _non_negative(by_kind.get(ledger.KIND_GIFT))
        return max(stored_value, gifts + COUNTER_SLACK)
    if name == 'shares':
        # 分享次数由服务端 share_log 记，这里只做"不给出离谱上限"的宽松约束
        return max(stored_value, cards + COUNTER_SLACK)
    # refresh / ads / 未知计数器：纯客户端自增，只能给一个跟着开包量走的宽松上限
    return max(stored_value, draws + COUNTER_SLACK)


def _clamp_market(save: dict, stored: dict, lv: int, note) -> None:
    """``market.claimed`` 下标必须 0..5 且不重复；``goldClaimLevel`` 不得超前于等级。"""
    market = save.get('market')
    if not isinstance(market, dict):
        return
    claimed = market.get('claimed')
    cleaned, seen, dropped = [], set(), 0
    for index in (claimed if isinstance(claimed, (list, tuple)) else []):
        value = index if isinstance(index, int) and not isinstance(index, bool) else _int(index, -1)
        if 0 <= value < MARKET_SLOTS and value not in seen:
            seen.add(value)
            cleaned.append(value)
        else:
            dropped += 1
    note('market.claimed', dropped, 'drop')
    market['claimed'] = cleaned

    stored_market = stored.get('market') if isinstance(stored.get('market'), dict) else {}
    stored_gold = _non_negative(stored_market.get('goldClaimLevel'))
    gold = _non_negative(market.get('goldClaimLevel'))
    cap = max(stored_gold, max(0, lv))          # 里程碑不可能超过当前等级
    if gold > cap:
        note('market.goldClaimLevel', gold - cap)
        gold = cap
    market['goldClaimLevel'] = gold


def _clamp_card_refs(save: dict, keys: set, note) -> None:
    """``favorites`` / ``pastLives`` / ``nameOverrides`` / ``cardWishes`` 只能指向已有的卡。"""
    favorites = save.get('favorites')
    if isinstance(favorites, (list, tuple)):
        kept, dropped = [], 0
        seen = set()
        for key in favorites:
            if isinstance(key, str) and key in keys and key not in seen:
                seen.add(key)
                kept.append(key)
            else:
                dropped += 1
        note('favorites', dropped, 'drop')
        save['favorites'] = kept
    for field in ('pastLives', 'nameOverrides', 'cardWishes'):
        table = save.get(field)
        if not isinstance(table, dict):
            continue
        dropped = [key for key in table if not (isinstance(key, str) and key in keys)]
        for key in dropped:
            del table[key]
        note(field, len(dropped), 'drop')


def _audit(uid: str, violations: list[dict], accepted: bool, strict: bool) -> None:
    """记一条 ``save_corrected`` 审计日志；同一份存档重复上传不重复记。"""
    signature = json.dumps(violations, ensure_ascii=False, sort_keys=True)
    if _LAST_SIG.get(uid) == signature:
        return                      # 幂等：同一份存档反复上传只记第一次
    _LAST_SIG[uid] = signature
    if len(_LAST_SIG) > 5000:
        _LAST_SIG.clear()
    detail = json.dumps({'count': len(violations), 'violations': violations[:20],
                         'accepted': bool(accepted), 'strict': bool(strict)},
                        ensure_ascii=False)
    try:
        from . import audit
        audit.log('save_corrected', actor=uid, detail=detail,
                  accepted=bool(accepted), strict=bool(strict), count=len(violations))
        return
    except Exception as error:
        runtime.log.warning(f'写存档修正日志失败（{uid}）：{error}')
    runtime.log.warning(f'存档被修正（{uid}，strict={strict}，accepted={accepted}）：{detail}')


def reset_cache() -> None:
    """清掉档位缓存与 violation 指纹（测试 / 热重载用）。"""
    _TIER_CACHE.clear()
    _LAST_SIG.clear()


def violation_text(violations) -> str:
    """把 violations 拼成一句中文说明（handler / 日志用）。"""
    if not violations:
        return ''
    parts = []
    for item in violations[:8]:
        action = '剔除' if item.get('action') == 'drop' else '钳制'
        parts.append(f"{item.get('field')} {action} {item.get('delta')}")
    if len(violations) > 8:
        parts.append(f'…共 {len(violations)} 项')
    return '；'.join(parts)
