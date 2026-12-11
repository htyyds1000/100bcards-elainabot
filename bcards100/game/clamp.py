"""宽松模式下的"必非法项"硬钳制（B 方案：只削绝不可能是合法的增量）。

为什么还要这一层
----------------
:mod:`game.validate` 是**完整**校验（卡、等级、奖杯计数、元数据指向……），但它要
做准必须等 S1 的抽卡租约回放。租约落地之前，``security.strict=false``（默认）时
它只记一条 warning、**原样接受**上传的存档（见 ``game/webstate._validate``）。
于是"网页端改 localStorage 白拿卡包"这条路是通的：客户端把 ``packs`` 改成 999，
服务端照收，卡包就真进库了。

本模块只补几条**"绝不可能是合法"**的硬规则，并且**宽松模式也照常生效**：

1. ``packs`` 每个包键：本次增量（``incoming - stored``）不得超过"服务端账本自基线
   之后真发过的数量"，超出部分削掉；**负数/减少不动**（抽卡消耗包是正常行为）；
2. ``market.claimed``：只留 ``0 <= i <= 5`` 的整数并去重（非法项删掉）；
3. ``market.goldClaimLevel``：不得大于当前等级能达到的里程碑（``market.gold_need``），
   超出压回合法值；``market.baseAt`` 必须是"过去的合法毫秒数"，否则清零；
4. **其它一律不动**：``keys``（卡片）、``level``、``draws``、``pity`` / ``drama``、
   ``trophy``、``chests``、元数据…… 全部留给 S1 的租约校验 —— 在没有"权威卡来源"
   之前动它们就有误删玩家合法卡/包的风险。

设计约束（比功能更重要）
------------------------
* **绝不误伤**：任何不确定（账本读不出来、字段类型怪、``game.market`` 缺失、
  内部异常）都选择"不动"，宁可少管；
* **幂等**：钳制结果写回存档后，同一份存档再上传一次不会再产生 action；
* 只有**真的削了东西**才记 ``save_corrected`` 审计 + 一行中文 warning。

对外 API::

    clamp_illegal(openid, incoming_save, stored_save, now_ms=None) -> (fixed_save, actions)
    action_text(actions) -> str          # 中文摘要（日志 / 提示用）
"""

from __future__ import annotations

import copy
import json
import time

from .. import runtime
from . import ledger

#: 市场货架一次几个报价（``market.claimed`` 的下标必须落在 0..5，与 ``game.validate`` 一致）
MARKET_SLOTS = 6
#: ``market.baseAt`` 允许的"未来容差"：客户端时钟比服务端快几秒不算作弊
BASE_AT_SKEW_MS = 5 * 60 * 1000
#: 黄金包里程碑逐档推进的步数上限（防御 ``gold_need`` 被改坏时死循环）
GOLD_MILESTONE_STEPS = 512


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _uid(openid) -> str:
    """和 ``store`` / ``ledger`` 一致的 ID 规范化。"""
    return str(openid or '').strip() or 'unknown'


def _as_int(value):
    """严格取整数：``bool`` / 字符串 / 小数 / ``None`` 一律返回 ``None``（= 不动）。

    刻意不学 ``int(float(x))`` 那一套：包数量只可能是 JSON 整数，遇到别的东西
    说明这份存档已经不正常了，此时"不动"比"猜一个数"安全。
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_ms(value):
    """取"毫秒时间戳"：有限数字 → ``int``；其它（含 bool / 字符串 / NaN）→ ``None``。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float('inf'), float('-inf')):   # NaN / inf
            return None
        return int(value)
    return None


def _now_ms(now_ms=None) -> int:
    """当前毫秒时间戳（显式传入优先，测试可以固定）。"""
    if now_ms is not None:
        try:
            return int(now_ms)
        except (TypeError, ValueError):
            pass
    return int(time.time() * 1000)


def _level_of(save: dict):
    """存档里的等级（``level.lv``）；取不到返回 ``None``。"""
    level = save.get('level') if isinstance(save, dict) else None
    if not isinstance(level, dict):
        return None
    return _as_int(level.get('lv'))


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def clamp_illegal(openid, incoming_save, stored_save, *, now_ms=None):
    """对一次上传做"必非法项"硬钳制，返回 ``(修正后的存档, actions)``。

    * ``incoming_save``：客户端传上来的存档（通常是 ``save.normalize`` 之后的）；
    * ``stored_save``：服务端当前权威存档（``store.get_save``）；
    * ``now_ms``：当前毫秒时间戳（判 ``market.baseAt`` 是否在未来，测试可固定）。

    ``actions`` 里每项形如 ``{'field', 'delta', 'action'}``，与 :mod:`game.validate`
    的 violations 同构；**没削任何东西时是空列表**（调用方据此决定要不要记日志）。

    本函数**不写库**、**绝不抛异常**：内部出错时原样返回入参存档（宁可不动）。
    """
    uid = _uid(openid)
    try:
        fixed = copy.deepcopy(incoming_save) if isinstance(incoming_save, dict) else {}
        stored = stored_save if isinstance(stored_save, dict) else {}
        actions: list[dict] = []
        _clamp_packs(uid, fixed, stored, actions)
        _clamp_market(fixed, stored, actions, now_ms)
        if actions:
            _report(uid, actions)
        return fixed, actions
    except Exception as error:      # 钳制自己坏了：绝不能连累正常存档
        runtime.log.warning(f'存档钳制内部异常，本次按原样放行（{uid}）：{error}')
        original = copy.deepcopy(incoming_save) if isinstance(incoming_save, dict) else {}
        return original, []


# ---------------------------------------------------------------------------
# 规则 ①：卡包数量增量 ≤ 服务端账本真发过的量
# ---------------------------------------------------------------------------


def _allowed_by_pack(uid: str):
    """该用户"自基线之后按包键累加的发放量"；账本读不出来时返回 ``None``（= 不动）。

    ``None`` 与 ``{}`` 的区别很关键：``{}`` 表示"确实发过 0 个"，可以削到
    ``stored``；``None`` 表示"我不知道"，这时削任何包都可能误伤，所以整条规则跳过。
    """
    try:
        since = int(ledger.baseline_ts(uid) or 0)
    except Exception as error:
        runtime.log.warning(f'读取账本基线失败，本次不钳制卡包（{uid}）：{error}')
        return None
    try:
        grants = ledger.granted_since(uid, since)
    except Exception as error:
        runtime.log.warning(f'读取发放账本失败，本次不钳制卡包（{uid}）：{error}')
        return None
    by_pack = grants.get('by_pack') if isinstance(grants, dict) else None
    if not isinstance(by_pack, dict):
        return None
    return by_pack


def _clamp_packs(uid: str, fixed: dict, stored: dict, actions: list) -> None:
    """规则 ①：削掉"服务端没发过"的卡包增量（只削超出部分，减少一律不动）。

    TODO(S3)：**已知缺口** —— 网页端（``assets/web/index.html`` 的 ``claimGoldPack`` /
    ``[data-base]`` / ``[data-claim]``）的"市场领取"是**纯客户端**行为：它只改
    ``localStorage`` 再整份上传，服务端账本里**没有**这笔发放（网页没有对应的
    HTTP 接口，``handlers/web.py`` 只有商店购买与抽卡租约的入口）。因此这类
    "合法但没记账"的增量会被本条误削。等 S3 把网页领取改成服务端动作
    （或在此处按"服务端可验证的领取节奏"给额度）之后再放开；
    ``ledger.record_grant`` 在 ``game/api.py`` 上已经覆盖了**全部服务端入口**
    （商店买包 / 货架购买 / 免费基础包 / 等级黄金包 / 礼物领取），没有漏记的。
    """
    incoming_packs = fixed.get('packs')
    if not isinstance(incoming_packs, dict):
        return                       # 存档里压根没有 packs 段：没有可削的增量
    stored_packs = stored.get('packs')
    if not isinstance(stored_packs, dict):
        stored_packs = {}
    by_pack = _allowed_by_pack(uid)
    if by_pack is None:
        return                       # 账本不可用 → 不确定 → 不动
    for pack_key in list(incoming_packs.keys()):
        if not isinstance(pack_key, str) or not pack_key:
            continue                 # 包键本身不合法：交给 normalize / strict 校验
        count = _as_int(incoming_packs.get(pack_key))
        if count is None:
            continue                 # 数量不是整数：不猜、不动
        base = _as_int(stored_packs.get(pack_key))
        base = base if isinstance(base, int) and base > 0 else 0
        delta = count - base
        if delta <= 0:
            continue                 # 没变 / 变少（抽卡消耗、卖卡、送人）：绝对不动
        allowed = _as_int(by_pack.get(pack_key))
        allowed = allowed if isinstance(allowed, int) and allowed > 0 else 0
        if delta <= allowed:
            continue                 # 增量在"服务端真发过的量"之内：合法
        incoming_packs[pack_key] = base + allowed
        actions.append({'field': f'packs.{pack_key}',
                        'delta': delta - allowed, 'action': 'clamp'})


# ---------------------------------------------------------------------------
# 规则 ②③：market.claimed / goldClaimLevel / baseAt
# ---------------------------------------------------------------------------


def _clamp_market(fixed: dict, stored: dict, actions: list, now_ms=None) -> None:
    """规则 ②③：``claimed`` 只留合法下标；``goldClaimLevel`` 不得超前；``baseAt`` 不得在未来。"""
    market = fixed.get('market')
    if not isinstance(market, dict):
        return                       # 存档里没有 market 段（或形状不对）：不动
    _clamp_claimed(market, actions)
    _clamp_gold_level(market, fixed, stored, actions)
    _clamp_base_at(market, actions, now_ms)


def _clamp_claimed(market: dict, actions: list) -> None:
    """``market.claimed``：只留 ``0..5`` 的整数并去重；非法项删掉。"""
    claimed = market.get('claimed')
    if not isinstance(claimed, (list, tuple)):
        return                       # 不是列表：形状已经坏了，交给 normalize
    cleaned: list[int] = []
    seen: set[int] = set()
    for index in list(claimed):
        value = _as_int(index)
        if value is None or not 0 <= value < MARKET_SLOTS or value in seen:
            continue
        seen.add(value)
        cleaned.append(value)
    dropped = len(list(claimed)) - len(cleaned)
    if dropped <= 0:
        return                       # 本来就干净：一个字节都不改（幂等）
    market['claimed'] = cleaned
    actions.append({'field': 'market.claimed', 'delta': dropped, 'action': 'drop'})


def _gold_cap(lv):
    """等级 ``lv`` 能达到的最高黄金包里程碑（= 不大于 ``lv`` 的最大里程碑）。

    ``None`` 表示算不出来（``game.market`` 不可用 / 里程碑函数异常）→ 调用方不动。
    """
    if not isinstance(lv, int) or isinstance(lv, bool) or lv < 1:
        return None
    try:
        from . import market as market_module
        gold_need = market_module.gold_need
    except Exception as error:
        runtime.log.warning(f'读取 market.gold_need 失败，本次不钳制黄金包档位：{error}')
        return None
    last = 0
    state = {'goldClaimLevel': 0}
    try:
        for _ in range(GOLD_MILESTONE_STEPS):
            need = int(gold_need(state))
            if need <= last or need > lv:   # 不再增长 / 下一档就超过等级：停
                break
            last = need
            state['goldClaimLevel'] = need
    except Exception as error:
        runtime.log.warning(f'计算黄金包里程碑失败，本次不钳制黄金包档位：{error}')
        return None
    return last


def _clamp_gold_level(market: dict, fixed: dict, stored: dict, actions: list) -> None:
    """``market.goldClaimLevel``：压回"当前等级能达到的里程碑"。"""
    gold = _as_int(market.get('goldClaimLevel'))
    if gold is None or gold <= 0:
        return                       # 0 / 非法类型：不值得动（低于门槛也不影响任何事）
    # 等级用"上传值 / 服务端值"里更大的那个：等级只涨不跌，取 max 才不会把
    # 合法领过的档位误压下去（宁可少管）。
    levels = [value for value in (_level_of(fixed), _level_of(stored)) if isinstance(value, int)]
    lv = max(levels) if levels else None
    cap = _gold_cap(lv)
    if cap is None or gold <= cap:
        return
    market['goldClaimLevel'] = cap
    actions.append({'field': 'market.goldClaimLevel',
                    'delta': gold - cap, 'action': 'clamp'})


def _clamp_base_at(market: dict, actions: list, now_ms=None) -> None:
    """``market.baseAt``：必须是"过去的合法毫秒数"，未来 / 非法一律清零。"""
    if 'baseAt' not in market:
        return                       # 存档里没有这个字段：不动（不凭空造字段）
    raw = market.get('baseAt')
    moment = _as_ms(raw)
    if moment is not None and 0 <= moment <= _now_ms(now_ms) + BASE_AT_SKEW_MS:
        return                       # 合法的历史时刻：不动
    market['baseAt'] = 0
    delta = moment if isinstance(moment, int) and moment > 0 else 1
    actions.append({'field': 'market.baseAt', 'delta': delta, 'action': 'clamp'})


# ---------------------------------------------------------------------------
# 审计 / 日志
# ---------------------------------------------------------------------------


def _report(uid: str, actions: list) -> None:
    """记一条 ``save_corrected`` 审计 + 一行中文 warning（同一份存档只会走到这里一次）。"""
    detail = json.dumps(actions, ensure_ascii=False, default=str)
    try:
        from . import audit
        audit.log('save_corrected', actor=uid, detail=detail,
                  count=len(actions), source='clamp_illegal')
    except Exception as error:
        runtime.log.warning(f'写存档钳制日志失败（{uid}）：{error}')
    try:
        runtime.log.warning(f'存档里有服务端解释不了的增量，已按服务端数据钳制：{uid} '
                            f'{action_text(actions)}')
    except Exception:                # pragma: no cover - 连日志都坏了也不能抛
        pass


def action_text(actions) -> str:
    """把 actions 拼成一句中文说明（日志 / 提示用）。"""
    if not actions:
        return ''
    parts = []
    for item in list(actions)[:8]:
        verb = '删除' if item.get('action') == 'drop' else '削减'
        parts.append(f"{item.get('field')} {verb} {item.get('delta')}")
    if len(list(actions)) > 8:
        parts.append(f'…共 {len(list(actions))} 项')
    return '；'.join(parts)
