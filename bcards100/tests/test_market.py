"""市场（货架）核心规则的用例：**每天 00:00（服务器本地时间）刷新**这一版。

规则口径（与原版 100bcards 的差异只在刷新节奏，数值全都没动）：

* 货架一天一个 slot：``slot_key(now) == 'daily#YYYY-MM-DD'``（本地日期）；
* 跨过本地 00:00 → ``offers`` 重新摇、``claimed`` 清空，其它字段不动；
* 一次 6 个报价，档位权重 ``normal 30 / blue 12 / purple 6 / gold 2``；
* 免费基础包**每天一次**（一次 5 张），今天领过就等明天 00:00；
* 等级里程碑的免费黄金包（``gold_need``）规则原封不动。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_market.py -q

注意：``tests/conftest.py`` 的 autouse 夹具会在每个用例前清掉插件子模块缓存，
所以**模块必须在用例里 import**（模块级 import 会拿到旧对象）。
"""

from __future__ import annotations

import random
import time

import pytest

#: 测试里统一用"本地时间的某个整点"构造时间戳（服务器是 CST，无夏令时）
def ts(year: int, month: int, day: int, hour: int = 0, minute: int = 0,
       second: int = 0, milli: int = 0) -> int:
    """本地时间的日期 + 时间 → 毫秒时间戳（测试固定时间点用）。"""
    return int(time.mktime((year, month, day, hour, minute, second, 0, 0, -1)) * 1000) + milli


#: 「今天」的一个普通时刻：2026-12-11 10:00
TODAY = ts(2026, 12, 11, 10, 0, 0)
#: 同一天的另一头：2026-12-11 23:59:59
TODAY_END = ts(2026, 12, 11, 23, 59, 59)
#: 刚跨过零点：2026-12-12 00:00:01
NEXT_DAY = ts(2026, 12, 12, 0, 0, 1)
#: 再下一天，用来验证"隔天"的边界
DAY_AFTER = ts(2026, 12, 13, 0, 0, 1)


def _market():
    """现取活的 ``game.market`` 模块（conftest 每个用例都会换一份）。"""
    from plugins.bcards100.game import market

    return market


def _empty_save(level: int = 1) -> dict:
    """一份干净存档：等级、空卡包、空市场段。"""
    return {'level': {'lv': level, 'charge': 0}, 'packs': {},
            'market': {'slot': '', 'offers': [], 'claimed': [],
                       'goldClaimLevel': 0, 'baseAt': 0}}


def _seeded(now: int, offers=None, claimed=None, level: int = 1,
            gold_claim_level: int = 0, base_at: int = 0) -> dict:
    """构造一份"已经在 ``now`` 这一刻刷过货架"的存档（报价固定，便于断言）。"""
    market = _market()
    save = _empty_save(level)
    save['market'].update({
        'slot': market.slot_key(now),
        'offers': list(offers or ['rare:3', 'cn:5', 'mega:10',
                                  'goldFamous:1', 'base:1', 'past:1']),
        'claimed': list(claimed or []),
        'goldClaimLevel': gold_claim_level,
        'baseAt': base_at,
    })
    return save


# ---------------------------------------------------------------------------
# 1. 货架槽位：一天一个（本地日期）
# ---------------------------------------------------------------------------


def test_slot_key_is_local_day():
    market = _market()
    assert market.slot_key(TODAY) == 'daily#2026-12-11'
    assert market.slot_key(TODAY_END) == 'daily#2026-12-11'
    assert market.slot_key(NEXT_DAY) == 'daily#2026-12-12'


def test_slot_key_uses_localtime_not_utc():
    """本地日期必须来自 ``time.localtime``：同一时刻的 UTC 日期可能是另一天。"""
    market = _market()
    now = ts(2026, 12, 11, 1, 0, 0)          # 本地 01:00
    expected = time.strftime('%Y-%m-%d', time.localtime(now / 1000))
    assert market.local_day(now) == expected
    assert market.slot_key(now) == 'daily#' + expected


def test_same_day_market_state_keeps_offers_and_slot():
    """同一天里反复读：slot 不变、offers 一个都不换。"""
    market = _market()
    save = _empty_save()
    first = market.market_state(save, TODAY, rng=random.Random(7))
    offers = list(first['offers'])
    for now in (TODAY + 60_000, ts(2026, 12, 11, 18, 30), TODAY_END):
        again = market.market_state(save, now, rng=random.Random(999))
        assert again['slot'] == market.slot_key(TODAY)
        assert again['offers'] == offers


def test_crossing_midnight_rerolls_offers_and_clears_claimed():
    """跨过本地 00:00：offer 重 roll、claimed 清空。"""
    market = _market()
    save = _empty_save()
    market.market_state(save, TODAY_END, rng=random.Random(7))
    save['market']['claimed'] = [0, 2]
    old_offers = list(save['market']['offers'])
    fresh = market.market_state(save, NEXT_DAY, rng=random.Random(1234))
    assert fresh['slot'] == 'daily#2026-12-12'
    assert fresh['claimed'] == []
    assert len(fresh['offers']) == 6
    assert fresh['offers'] != old_offers        # 换了随机源，理应重 roll 出新货


def test_crossing_midnight_keeps_other_fields():
    """换货只动 offers / claimed：里程碑与基础包时间**不许**被重置。"""
    market = _market()
    save = _seeded(TODAY_END, claimed=[1], gold_claim_level=20,
                   base_at=TODAY_END)
    market.market_state(save, NEXT_DAY, rng=random.Random(5))
    market_section = save['market']
    assert market_section['goldClaimLevel'] == 20
    assert market_section['baseAt'] == TODAY_END
    assert market_section['claimed'] == []


def test_market_state_restocks_when_offers_broken():
    """报价数量不是 6（存档被改坏）→ 当场重 roll 一次。"""
    market = _market()
    save = _seeded(TODAY, offers=['rare:3'], claimed=[0])
    state = market.market_state(save, TODAY, rng=random.Random(3))
    assert len(state['offers']) == 6
    assert state['claimed'] == []


# ---------------------------------------------------------------------------
# 2. 摇货架：6 个报价 / 权重 / 张数（规则与原版一致）
# ---------------------------------------------------------------------------


def test_roll_shelf_returns_six_kind_count_offers():
    market = _market()
    offers = market.roll_shelf(random.Random(11))
    assert len(offers) == 6
    for offer in offers:
        kind, count = offer.split(':')
        assert kind and count.isdigit()
        assert int(count) >= 1
        assert market.shelf_of(kind) in market.SHELF_TIER


def test_roll_shelf_weights_unchanged():
    """档位权重仍是 normal 30 / blue 12 / purple 6 / gold 2。"""
    market = _market()
    assert market.SHELF_WEIGHTS == [(30, 'normal'), (12, 'blue'), (6, 'purple'), (2, 'gold')]


def test_roll_shelf_card_counts_follow_tier():
    """张数：normal 3/5、blue 3、mega 10、其它档 1。"""
    market = _market()
    rng = random.Random(2024)
    for _ in range(60):
        for offer in market.roll_shelf(rng):
            kind, count = offer.split(':')
            count = int(count)
            shelf = market.shelf_of(kind)
            if shelf == 'normal':
                assert count in (3, 5)
            elif shelf == 'blue':
                assert count == 3
            elif kind == 'mega':
                assert count == 10
            else:
                assert count == 1


def test_roll_shelf_never_offers_base_pack():
    """基础包不在任何货架档位里，所以永远不会出现在报价上。"""
    market = _market()
    rng = random.Random(77)
    for _ in range(40):
        assert all(not offer.startswith('base:') for offer in market.roll_shelf(rng))


def test_restock_resets_claimed():
    market = _market()
    market_section = {'offers': ['rare:3'] * 6, 'claimed': [0, 3]}
    market.restock(market_section, random.Random(8))
    assert market_section['claimed'] == []
    assert len(market_section['offers']) == 6


# ---------------------------------------------------------------------------
# 3. 领取货架报价
# ---------------------------------------------------------------------------


def test_claim_offer_marks_and_adds_pack():
    market = _market()
    save = _seeded(TODAY)
    result = market.claim_offer(save, 0, TODAY, rng=random.Random(1))
    assert result['ok'] is True
    assert result['key'] == 'rare:3'
    assert save['market']['claimed'] == [0]
    assert save['packs']['rare:3'] == 1


def test_claim_offer_same_index_twice_is_rejected():
    market = _market()
    save = _seeded(TODAY)
    assert market.claim_offer(save, 1, TODAY)['ok'] is True
    again = market.claim_offer(save, 1, TODAY)
    assert again['ok'] is False
    assert again['reason'] == 'claimed'
    assert save['packs']['cn:5'] == 1          # 没有白送第二包


def test_claim_offer_bad_index():
    market = _market()
    save = _seeded(TODAY)
    for index in (-1, 6, 99, True, 'x'):
        result = market.claim_offer(save, index, TODAY)
        assert result['ok'] is False
        assert result['reason'] == 'bad-index'
    assert save['market']['claimed'] == []
    assert save['packs'] == {}


def test_claim_offer_records_past_and_namesake_usage():
    """前世回忆包 / 同名之缘包领过之后记到 ``freeUsed``（回退广告版存档要用）。"""
    market = _market()
    save = _seeded(TODAY, offers=['past:1', 'namesake:1', 'rare:3',
                                  'cn:5', 'mega:10', 'goldFamous:1'])
    assert market.claim_offer(save, 0, TODAY)['ok'] is True
    assert market.claim_offer(save, 1, TODAY)['ok'] is True
    assert save['freeUsed'] == ['past', 'namesake']


def test_claimed_offers_come_back_next_day():
    """今天买过的报价，明天零点之后又可以买了（claimed 已清空）。"""
    market = _market()
    save = _seeded(TODAY_END, claimed=[0, 1])
    assert save['market']['claimed'] == [0, 1]
    assert market.claim_offer(save, 0, NEXT_DAY, rng=random.Random(4))['ok'] is True
    assert save['market']['claimed'] == [0]


# ---------------------------------------------------------------------------
# 4. 免费基础包：每天一次
# ---------------------------------------------------------------------------


def test_claim_base_gives_five_packs():
    market = _market()
    save = _seeded(TODAY)
    result = market.claim_base(save, TODAY)
    assert result['ok'] is True
    assert result['key'] == market.BASE_GIFT
    assert save['packs']['base:1'] == market.BASE_GIFT_N == 5
    assert save['market']['baseAt'] == TODAY


def test_claim_base_twice_same_day_is_cooldown():
    market = _market()
    save = _seeded(TODAY)
    assert market.claim_base(save, TODAY)['ok'] is True
    again = market.claim_base(save, TODAY + 3600_000)
    assert again['ok'] is False
    assert again['reason'] == 'cooldown'
    assert save['packs']['base:1'] == 5        # 还是 5 个，没多给


def test_claim_base_ready_again_after_midnight():
    market = _market()
    save = _seeded(TODAY_END)
    assert market.claim_base(save, TODAY_END)['ok'] is True
    assert market.claim_base(save, NEXT_DAY)['ok'] is True      # 新的一天
    assert save['packs']['base:1'] == 10
    assert market.claim_base(save, DAY_AFTER)['ok'] is True     # 再隔一天
    assert save['packs']['base:1'] == 15


# ---------------------------------------------------------------------------
# 5. 黄金包里程碑（回归：规则一个字都没改）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('claimed_level,need', [
    (0, 10), (5, 10), (10, 20), (20, 40), (80, 100),
    (100, 130), (220, 250), (250, 300), (450, 500), (500, 600),
])
def test_gold_need_milestones_unchanged(claimed_level, need):
    market = _market()
    assert market.gold_need({'goldClaimLevel': claimed_level}) == need


def test_read_gold_claim_level_legacy_and_bad_values():
    market = _market()
    assert market.read_gold_claim_level({'goldClaimLevel': 30}) == 30
    assert market.read_gold_claim_level({'goldClaims': 3}) == 30       # 老存档 ×10
    assert market.read_gold_claim_level({}) == 0
    assert market.read_gold_claim_level({'goldClaimLevel': -1}) == 0
    assert market.read_gold_claim_level({'goldClaimLevel': True}) == 0


def test_claim_gold_locked_below_milestone():
    market = _market()
    save = _seeded(TODAY, level=9)
    result = market.claim_gold(save, TODAY)
    assert result['ok'] is False
    assert result['reason'] == 'level'
    assert save['packs'] == {}
    assert save['market']['goldClaimLevel'] == 0


def test_claim_gold_advances_milestone():
    market = _market()
    save = _seeded(TODAY, level=10)
    result = market.claim_gold(save, TODAY)
    assert result['ok'] is True
    assert result['key'] == market.MARKET_FREE
    assert save['packs']['goldFamous:1'] == 1
    assert save['market']['goldClaimLevel'] == 10
    # 10 级领完之后，下一个门槛是 20 级
    assert market.claim_gold(save, TODAY)['ok'] is False
    assert market.gold_need(save['market']) == 20


# ---------------------------------------------------------------------------
# 6. 角标数（free_count）
# ---------------------------------------------------------------------------


def test_free_count_counts_offers_gold_and_base():
    market = _market()
    save = _seeded(TODAY, level=10, claimed=[0])
    # 6 个报价 - 1 个已领 = 5，再加"能领基础包 1"＋"能领黄金包 1"
    assert market.free_count(save, TODAY) == 7
    assert market.claim_base(save, TODAY)['ok'] is True
    assert market.claim_gold(save, TODAY)['ok'] is True
    assert market.free_count(save, TODAY) == 5     # 两处免费都没了


def test_free_count_shows_base_again_next_day():
    market = _market()
    save = _seeded(TODAY, level=10)
    assert market.claim_base(save, TODAY)['ok'] is True
    before = market.free_count(save, TODAY_END)
    after = market.free_count(save, NEXT_DAY)
    assert after == before + 1                     # 跨零点，基础包又亮了


def test_base_left_zero_before_claim():
    market = _market()
    save = _seeded(TODAY, base_at=0)
    assert market.base_left(save, TODAY) == 0      # 0 = 现在就能领
