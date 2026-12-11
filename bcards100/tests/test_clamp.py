"""``game/clamp.py``（宽松模式的"必非法项"硬钳制）的用例。

覆盖 B 方案的每条规则与它**刻意不动**的部分：

1. 卡包增量 > 服务端账本真发过的量 → 只削超出部分；账本发过的量之内不削；
   减少（抽卡消耗包）完全不动；
2. ``market.claimed`` 的非法下标 / 重复 → 清理；
3. ``market.goldClaimLevel`` 超前于等级 → 压回；``market.baseAt`` 在未来 / 非法 → 清零；
4. ``keys`` / ``level`` / ``draws`` / ``trophy`` 等**明确不动**（等 S1 的租约校验）；
5. 幂等（同一份存档第二次零 action）、账本不可用时不动、审计落库；
6. 接线：``game.webstate.put_state`` 在**宽松与 strict 两种模式**下都执行钳制。

全部用**真实**的 ``ledger.record_grant`` + 真实 sqlite（每个用例一个临时数据目录），
不 mock 任何经济/账本模块。

跑法（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_clamp.py -q

注意：``tests/conftest.py`` 的 autouse 夹具会在每个用例前清掉插件子模块缓存并换
数据目录，所以**插件模块必须在用例里 import**（模块级 import 会拿到上一轮的旧对象）。
"""

from __future__ import annotations

import copy
import json
import time

UID = 'openid-clamp'

#: 篡改时塞进去的"服务端从没发过的卡"（格式合法、内容不存在）
FAKE_CARD = '17252811549:300'
#: 一张稀有档更高的卡（UR），同样没发过
FAKE_UR = '17252811549:329'


def _base_save(**overrides) -> dict:
    """一份"正常对局"的存档骨架（与 ``test_validate`` 同一份，便于对照）。"""
    save = {
        'keys': [],
        'favorites': [],
        'wishHistory': [],
        'cardWishes': {},
        'pending': None,
        'draws': 0,
        'sound': True,
        'guideSeen': False,
        'drama': {'left': [4, 10], 'targets': [6, 9], 'queue': []},
        'packs': {},
        'currentPack': 'base:1',
        'market': None,
        'gifted': [],
        'pastLives': {},
        'nameOverrides': {},
        'freeUsed': [],
        'giftDay': None,
        'trophy': None,
        'level': {'lv': 1, 'charge': 0, 'tints': []},
        'parked': {},
        'baseLimited': True,
        'chests': 0,
        'pity': {'off': False, 'boost': 0},
        'pitySR': {'off': False, 'boost': 0},
        'urPity': 0,
    }
    save.update(overrides)
    return save


def _market(**overrides) -> dict:
    """一份合法的市场段（6 个报价，``save.normalize`` 会原样保留）。"""
    market = {
        'slot': 'daily#2026-12-11',
        'offers': ['base:5', 'cn:3', 'base:3', 'cn:5', 'cnRare:1', 'base:5'],
        'claimed': [],
        'goldClaimLevel': 0,
        'baseAt': 0,
    }
    market.update(overrides)
    return market


def _modules():
    """拿到本用例的插件模块（conftest 每个用例都会换一批）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import audit, clamp, ledger, store, webstate

    return runtime, ledger, store, clamp, webstate, audit


def _fields(actions) -> set[str]:
    return {item['field'] for item in actions}


def _store_save(uid=UID, **overrides) -> dict:
    """写一份服务端权威存档并读回（走过 normalize，最接近线上真值）。"""
    _, _, store, _, _, _ = _modules()
    return store.put_save(uid, _base_save(**overrides))


# ---------------------------------------------------------------------------
# 一、规则 ①：卡包数量增量
# ---------------------------------------------------------------------------


def test_normal_save_has_no_action(data_dir):
    """原样上传服务端存档 = 零 action（钳制绝不能误伤正常存档）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={'base:1': 10})
    assert stored['packs'] == {'base:1': 10}
    fixed, actions = clamp.clamp_illegal(UID, copy.deepcopy(stored), stored)
    assert actions == []
    assert fixed['packs'] == stored['packs']
    assert ledger.stats(UID)['grants'] == 0


def test_granted_packs_are_allowed(data_dir):
    """服务端真发过 3 个 cn:3，客户端多 3 个 → 不钳（合法增量原样通过）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={'cn:3': 1})
    ledger.record_pack(UID, 'cn:3', 3, kind=ledger.KIND_SHOP)
    incoming = _base_save(packs={'cn:3': 4})
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert actions == []
    assert fixed['packs'] == {'cn:3': 4}


def test_999_packs_clamped_to_granted_amount(data_dir):
    """加 999 个 base:1（服务端只发过 5 个）→ 钳到 +5，action 记 delta=994。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM)
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 999}), stored)
    assert fixed['packs'] == {'base:1': 5}
    assert actions == [{'field': 'packs.base:1', 'delta': 994, 'action': 'clamp'}]


def test_clamp_only_cuts_the_excess(data_dir):
    """只削超出部分：服务端现值 7 + 真发过 5 → 上限 12（不是清零）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={'base:1': 7})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_SHOP)
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 100}), stored)
    assert fixed['packs'] == {'base:1': 12}
    assert actions == [{'field': 'packs.base:1', 'delta': 88, 'action': 'clamp'}]


def test_consumed_packs_are_never_touched(data_dir):
    """抽卡把包用掉（delta 为负）→ 完全不动，也不记 action。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={'base:1': 10})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_SHOP)
    incoming = _base_save(packs={'base:1': 2, 'cn:3': 0})
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert actions == []
    assert fixed['packs'] == {'base:1': 2, 'cn:3': 0}


def test_other_users_grants_do_not_count(data_dir):
    """别人的账本不算数：另一个 openid 发过 5 个 base:1，这个用户照样被钳到 +0。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    ledger.record_pack('openid-other', 'base:1', 5, kind=ledger.KIND_CLAIM)
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 5}), stored)
    assert fixed['packs'] == {'base:1': 0}
    assert actions == [{'field': 'packs.base:1', 'delta': 5, 'action': 'clamp'}]


def test_baseline_cuts_old_grants(data_dir):
    """基线之前的发放已体现在服务端存档里，不能再放宽一次（否则会叠加）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={'base:1': 5})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM, ts=100)
    ledger.snapshot_baseline(UID, stored, ts=200)          # 旧的 5 个已入档
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 10}), stored)
    assert fixed['packs'] == {'base:1': 5}                # 上限 = 5 + 0
    assert actions == [{'field': 'packs.base:1', 'delta': 5, 'action': 'clamp'}]


def test_packs_untouched_when_ledger_unavailable(data_dir, monkeypatch):
    """账本读不出来时"不动"：宁可放过，也不削玩家的包。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})

    def boom(*args, **kwargs):
        raise RuntimeError('账本坏了')

    monkeypatch.setattr(ledger, 'granted_since', boom)
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 999}), stored)
    assert actions == []
    assert fixed['packs'] == {'base:1': 999}               # 原样（不猜）


def test_non_integer_pack_count_is_left_alone(data_dir):
    """包数量不是整数（形状已坏）→ 不猜不动，交给 normalize / strict 校验。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': '999'}), stored)
    assert actions == []
    assert fixed['packs'] == {'base:1': '999'}


# ---------------------------------------------------------------------------
# 二、规则 ②③：market.claimed / goldClaimLevel / baseAt
# ---------------------------------------------------------------------------


def test_claimed_illegal_indexes_cleaned(data_dir):
    """``claimed`` 里的 7 / -1 / 重复项被清掉，合法项保留原顺序。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(market=_market())
    incoming = _base_save(market=_market(claimed=[0, 7, -1, 2, 2, 5, 3.0, '3']))
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert fixed['market']['claimed'] == [0, 2, 5]
    assert actions == [{'field': 'market.claimed', 'delta': 5, 'action': 'drop'}]


def test_gold_claim_level_clamped_to_level(data_dir):
    """``goldClaimLevel`` 超前于等级（lv=30 领到 500 档）→ 压回 20。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(level={'lv': 30, 'charge': 0, 'tints': []}, market=_market())
    incoming = _base_save(level={'lv': 30, 'charge': 0, 'tints': []},
                          market=_market(goldClaimLevel=500))
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert fixed['market']['goldClaimLevel'] == 20
    assert actions == [{'field': 'market.goldClaimLevel',
                        'delta': 480, 'action': 'clamp'}]
    # 等级 1 级时连 10 档都领不到（0 是唯一合法值）
    low = _base_save(market=_market(goldClaimLevel=10))
    fixed, actions = clamp.clamp_illegal(UID, low, _store_save(market=_market()))
    assert fixed['market']['goldClaimLevel'] == 0
    assert _fields(actions) == {'market.goldClaimLevel'}


def test_gold_claim_level_within_cap_untouched(data_dir):
    """合法范围内的档位（lv=30 领到 20 档）一个字都不改。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(level={'lv': 30, 'charge': 0, 'tints': []}, market=_market())
    incoming = _base_save(level={'lv': 30, 'charge': 0, 'tints': []},
                          market=_market(goldClaimLevel=20))
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert actions == []
    assert fixed['market']['goldClaimLevel'] == 20


def test_base_at_future_or_garbage_zeroed(data_dir):
    """``baseAt`` 是未来 / 非法 → 清零；合法的历史时刻不动。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(market=_market())
    now = int(time.time() * 1000)
    fixed, actions = clamp.clamp_illegal(
        UID, _base_save(market=_market(baseAt=now + 86_400_000)), stored, now_ms=now)
    assert fixed['market']['baseAt'] == 0
    assert _fields(actions) == {'market.baseAt'}
    # 字符串 / 负数同样是非法值
    for bad in ('明天', -5):
        fixed, actions = clamp.clamp_illegal(
            UID, _base_save(market=_market(baseAt=bad)), stored, now_ms=now)
        assert fixed['market']['baseAt'] == 0
        assert _fields(actions) == {'market.baseAt'}
    # 昨天领的（过去的合法毫秒数）原样保留
    yesterday = now - 86_400_000
    fixed, actions = clamp.clamp_illegal(
        UID, _base_save(market=_market(baseAt=yesterday)), stored, now_ms=now)
    assert actions == []
    assert fixed['market']['baseAt'] == yesterday


# ---------------------------------------------------------------------------
# 三、明确不动的字段（等 S1 租约）
# ---------------------------------------------------------------------------


def test_keys_are_not_touched(data_dir):
    """塞一张服务端没发过的 UR：本次**不动**（卡要等 S1 的租约回放校验）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    incoming = _base_save(keys=[FAKE_CARD, FAKE_UR], favorites=[FAKE_UR])
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert actions == []
    assert fixed['keys'] == [FAKE_CARD, FAKE_UR]          # 未修改
    assert fixed['favorites'] == [FAKE_UR]                # 未修改
    assert ledger.granted_since(UID, 0)['cards'] == 0


def test_level_draws_trophy_untouched(data_dir):
    """等级 / 抽卡次数 / 奖杯计数一律不动（动它们有误删风险，交给 S1）。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    incoming = _base_save(
        draws=99999,
        level={'lv': 999, 'charge': 3, 'tints': [1, 2, 3]},
        chests=999,
        trophy={'seen': {}, 'n': {'ten': 9999}, 'kinds': [], 'day': ''},
        market=None,
    )
    fixed, actions = clamp.clamp_illegal(UID, incoming, stored)
    assert actions == []
    assert fixed['draws'] == 99999
    assert fixed['level'] == {'lv': 999, 'charge': 3, 'tints': [1, 2, 3]}
    assert fixed['chests'] == 999
    assert fixed['trophy']['n'] == {'ten': 9999}


def test_market_none_or_broken_is_untouched(data_dir):
    """没有 market 段 / 形状不对 → 一条 action 都不产生，也不凭空造字段。"""
    _, _, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    fixed, actions = clamp.clamp_illegal(UID, _base_save(market=None), stored)
    assert actions == [] and fixed['market'] is None
    fixed, actions = clamp.clamp_illegal(UID, _base_save(market={'claimed': '坏了'}), stored)
    assert actions == [] and fixed['market'] == {'claimed': '坏了'}


# ---------------------------------------------------------------------------
# 四、幂等 / 审计
# ---------------------------------------------------------------------------


def test_idempotent_same_save_twice(data_dir):
    """同一份存档连续两次上传：第一次削、第二次零 action（值已落库）。"""
    _, ledger, store, clamp, _, _ = _modules()
    stored = _store_save(packs={})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM)
    fixed, actions = clamp.clamp_illegal(UID, _base_save(packs={'base:1': 999}), stored)
    assert actions and fixed['packs'] == {'base:1': 5}
    written = store.put_save(UID, fixed)                   # 钳制结果落库
    again, actions = clamp.clamp_illegal(UID, copy.deepcopy(written), written)
    assert actions == []
    assert again['packs'] == {'base:1': 5}


def test_audit_log_written_on_clamp(data_dir):
    """每次真的削了东西就落一条 ``save_corrected`` 审计（含 action 明细）。"""
    _, ledger, store, clamp, _, audit = _modules()
    stored = _store_save(packs={})
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM)
    clamp.clamp_illegal(UID, _base_save(packs={'base:1': 999}), stored)
    rows = audit.query(kind='save_corrected', actor=UID)
    assert rows, '钳制后应当有一条 save_corrected 审计'
    detail = json.loads(rows[0]['detail'])
    assert detail == [{'field': 'packs.base:1', 'delta': 994, 'action': 'clamp'}]
    # 没削东西时不写审计
    before = len(audit.query(kind='save_corrected', actor=UID))
    clamp.clamp_illegal(UID, copy.deepcopy(store.get_save(UID)), store.get_save(UID))
    assert len(audit.query(kind='save_corrected', actor=UID)) == before


# ---------------------------------------------------------------------------
# 五、接线：webstate.put_state（宽松 / strict 都钳制）
# ---------------------------------------------------------------------------


def test_put_state_loose_mode_clamps(data_dir):
    """宽松模式：999 个包被钳到 +5 后**才**落库（这才是真正堵住的那个洞）。"""
    runtime, ledger, store, _, webstate, _ = _modules()
    assert runtime.config_get('security.strict', False) is False
    store.put_save(UID, _base_save(packs={}))          # 服务端现有 0 个包
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM)
    ok, latest = webstate.put_state(UID, _base_save(packs={'base:1': 999}), 0)
    assert ok is True and latest is None
    assert store.get_save(UID)['packs'] == {'base:1': 5}
    # 同一份作弊档再传一次：服务端现值已经是 5，账本也过了基线 → 仍然只有 5
    ok, _ = webstate.put_state(UID, _base_save(packs={'base:1': 999}), 1)
    assert ok is True
    assert store.get_save(UID)['packs'] == {'base:1': 5}


def test_put_state_strict_mode_also_clamps(data_dir, monkeypatch):
    """strict 模式下钳制同样执行（这里用"validate 不管"的 baseAt 来观察）。

    ``security.strict=true`` 时 :mod:`game.validate` 会把"它管得到的"违规直接拒绝
    （``ok=False`` → 不写库），但 ``market.baseAt`` 不在它的规则里，所以这份存档会被
    接受 —— 正好用来验证"钳制在 strict 模式下也跑"。
    """
    runtime, _, store, clamp, webstate, _ = _modules()
    now = int(time.time() * 1000)
    store.get_save(UID)
    calls = []
    real = clamp.clamp_illegal

    def spy(*args, **kwargs):
        result = real(*args, **kwargs)
        calls.append(result[1])
        return result

    monkeypatch.setattr(clamp, 'clamp_illegal', spy)
    runtime.set_config('security.strict', True)
    try:
        ok, latest = webstate.put_state(
            UID, _base_save(market=_market(baseAt=now + 86_400_000)), 0)
    finally:
        runtime.set_config('security.strict', False)
    assert calls, 'strict 模式下也必须调用 clamp_illegal'
    assert ok is True and latest is None
    assert store.get_save(UID)['market']['baseAt'] == 0     # 未来时间已被清零


def test_put_state_strict_mode_rejects_pack_cheat(data_dir):
    """strict 模式下加包被 validate 拒绝 → 不写库（钳制只是兜底路径）。"""
    runtime, ledger, store, _, webstate, _ = _modules()
    stored = store.get_save(UID)
    ledger.record_pack(UID, 'base:1', 5, kind=ledger.KIND_CLAIM)
    runtime.set_config('security.strict', True)
    try:
        ok, latest = webstate.put_state(UID, _base_save(packs={'base:1': 999}), 0)
    finally:
        runtime.set_config('security.strict', False)
    assert ok is False and latest is not None
    assert store.get_save(UID)['packs'] == stored['packs']    # 库里没被改
