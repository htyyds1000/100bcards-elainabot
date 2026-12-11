"""「每天 00:00（服务器本地时间）刷新」这一版市场规则的用例。

这里专门盯**时间口径**，核心规则的回归用例在 ``test_market.py``：

1. 本地日期 / 零点工具（``local_day`` / ``local_midnight`` / ``next_midnight``）；
2. 一天一个 slot：同日内稳定，跨 00:00 换货并清空 ``claimed``；
3. 免费基础包每天一次：``base_left`` 指向"明天 00:00"；
4. ``/市场`` 的倒计时文案（``01:23:45``）与免费基础包状态文案；
5. 命令层 ``_market_daily`` 把 api 的旧"固定间隔"字段改成日历口径。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_market_daily.py -q
"""

from __future__ import annotations

import random
import time

import pytest


def ts(year: int, month: int, day: int, hour: int = 0, minute: int = 0,
       second: int = 0, milli: int = 0) -> int:
    """本地时间的日期 + 时间 → 毫秒时间戳。"""
    return int(time.mktime((year, month, day, hour, minute, second, 0, 0, -1)) * 1000) + milli


DAY_MS = 24 * 60 * 60 * 1000

#: 2026-12-11 的各个关键时刻（全部按本地时区构造）
DAY_START = ts(2026, 12, 11, 0, 0, 0)                    # 今天 00:00:00
DAY_MORNING = ts(2026, 12, 11, 9, 30, 0)
DAY_LAST_MS = ts(2026, 12, 11, 23, 59, 59, 999)          # 今天 23:59:59.999
NEXT_START = ts(2026, 12, 12, 0, 0, 0)                   # 明天 00:00:00
NEXT_FIRST_SEC = ts(2026, 12, 12, 0, 0, 1)               # 明天 00:00:01


def _market():
    from plugins.bcards100.game import market

    return market


def _save(**market_fields) -> dict:
    """干净存档；``market`` 段可以按需覆盖字段。"""
    section = {'slot': '', 'offers': [], 'claimed': [],
               'goldClaimLevel': 0, 'baseAt': 0}
    section.update(market_fields)
    return {'level': {'lv': 1}, 'packs': {}, 'market': section}


# ---------------------------------------------------------------------------
# 1. 本地日期 / 零点工具
# ---------------------------------------------------------------------------


def test_local_day_matches_localtime():
    """``local_day`` 必须就是 ``time.localtime`` 的日期（服务器本地时区）。"""
    market = _market()
    for now in (DAY_START, DAY_MORNING, DAY_LAST_MS, NEXT_START):
        assert market.local_day(now) == time.strftime('%Y-%m-%d', time.localtime(now / 1000))
    assert market.local_day(DAY_MORNING) == '2026-12-11'
    assert market.local_day(NEXT_FIRST_SEC) == '2026-12-12'


def test_local_day_handles_none():
    """``now=None`` 时用当前时间（不抛异常、格式正确）。"""
    market = _market()
    today = market.local_day()
    assert today == time.strftime('%Y-%m-%d')
    assert len(today) == 10 and today[4] == '-' and today[7] == '-'


def test_local_midnight_and_next_midnight_one_day_apart():
    market = _market()
    assert market.local_midnight(DAY_MORNING) == DAY_START
    assert market.next_midnight(DAY_MORNING) == NEXT_START
    assert market.next_midnight(DAY_MORNING) - market.local_midnight(DAY_MORNING) == DAY_MS


def test_next_midnight_is_strictly_after_now():
    """零点整读到的"下一个 00:00"是**明天**，不是刚刚过去的今天。"""
    market = _market()
    assert market.next_midnight(DAY_START) == NEXT_START
    assert market.next_midnight(DAY_START) > DAY_START


def test_next_midnight_one_ms_before_midnight():
    """23:59:59.999 → 距离下一个 00:00 只剩 **1 毫秒**（毫秒精度没丢）。"""
    market = _market()
    assert market.next_midnight(DAY_LAST_MS) == NEXT_START
    assert market.ms_until_next_midnight(DAY_LAST_MS) == 1


def test_slot_key_switches_exactly_at_midnight():
    """23:59:59.999 与 00:00:00.001 分属两个 slot，且都带 ``daily#`` 前缀。"""
    market = _market()
    last = market.slot_key(DAY_LAST_MS)
    first = market.slot_key(NEXT_FIRST_SEC)
    assert last == 'daily#2026-12-11'
    assert first == 'daily#2026-12-12'
    assert last != first


# ---------------------------------------------------------------------------
# 2. 货架：同日内稳定 / 跨零点换货
# ---------------------------------------------------------------------------


def test_same_local_day_keeps_slot_and_offers():
    """同一本地日期内多次 ``market_state``：slot 与 offers 都不变。"""
    market = _market()
    save = _save()
    state = market.market_state(save, DAY_START, rng=random.Random(21))
    offers = list(state['offers'])
    for now in (DAY_MORNING, ts(2026, 12, 11, 20, 0), DAY_LAST_MS):
        again = market.market_state(save, now, rng=random.Random(22))
        assert again['slot'] == 'daily#2026-12-11'
        assert again['offers'] == offers


def test_crossing_midnight_changes_slot_and_rerolls():
    """跨过 00:00：slot 变、offers 重 roll、claimed 清空。"""
    market = _market()
    save = _save()
    market.market_state(save, DAY_LAST_MS, rng=random.Random(31))
    save['market']['claimed'] = [0, 5]
    old_offers = list(save['market']['offers'])
    state = market.market_state(save, NEXT_FIRST_SEC, rng=random.Random(32))
    assert state['slot'] == 'daily#2026-12-12'
    assert state['claimed'] == []
    assert len(state['offers']) == 6
    assert state['offers'] != old_offers


def test_midnight_refresh_is_not_fixed_15_minutes():
    """反例回归：同一小时内间隔 20 分钟**不**换货（旧版 15 分钟会换两次）。"""
    market = _market()
    save = _save()
    first = market.market_state(save, ts(2026, 12, 11, 8, 0), rng=random.Random(41))
    offers = list(first['offers'])
    later = market.market_state(save, ts(2026, 12, 11, 8, 20), rng=random.Random(42))
    assert later['slot'] == first['slot'] == 'daily#2026-12-11'
    assert later['offers'] == offers


# ---------------------------------------------------------------------------
# 3. 免费基础包：每天一次
# ---------------------------------------------------------------------------


def test_base_left_about_24_hours_right_after_claiming_at_midnight():
    """00:00 刚过就领掉 → ``base_left`` 约等于 24 小时（指向明天 00:00）。"""
    market = _market()
    save = _save()
    assert market.claim_base(save, DAY_START)['ok'] is True
    left = market.base_left(save, DAY_START)
    assert left == DAY_MS
    assert DAY_START + left == NEXT_START


def test_base_left_points_to_tomorrow_midnight_when_claimed_today():
    market = _market()
    save = _save()
    assert market.claim_base(save, DAY_MORNING)['ok'] is True
    left = market.base_left(save, DAY_MORNING)
    assert DAY_MORNING + left == NEXT_START          # 正好是明天 00:00
    assert 0 < left < DAY_MS


def test_base_left_zero_when_not_claimed_today():
    """今天还没领 → 0（现在就能领）；昨天的领取记录不算今天领过。"""
    market = _market()
    save = _save()
    assert market.base_left(save, DAY_MORNING) == 0
    save['market']['baseAt'] = ts(2026, 12, 10, 23, 0)     # 昨天晚上领的
    assert market.base_claimed_today(save['market'], DAY_MORNING) is False
    assert market.base_left(save, DAY_MORNING) == 0


def test_base_left_resets_when_midnight_passes():
    """今天领过 → 跨过 00:00 之后立刻恢复可领。"""
    market = _market()
    save = _save()
    assert market.claim_base(save, DAY_MORNING)['ok'] is True
    assert market.base_left(save, DAY_LAST_MS) > 0
    assert market.base_left(save, NEXT_START) == 0
    assert market.claim_base(save, NEXT_START)['ok'] is True


# ---------------------------------------------------------------------------
# 4. 展示文案（{time} 占位，不硬编码时间）
# ---------------------------------------------------------------------------


def test_market_refresh_text_format():
    """倒计时是 ``每天 00:00 刷新 · 今天 00:00 后刷新 · 距离刷新：01:23:45``。"""
    from plugins.bcards100.handlers import texts

    text = texts.market_refresh_text(ts(2026, 1, 1, 1, 23, 45) - ts(2026, 1, 1, 0, 0, 0))
    assert text.startswith('每天 00:00 刷新')
    assert '今天 00:00 后刷新' in text
    assert '距离刷新：01:23:45' in text


def test_market_refresh_text_zero_and_negative():
    """0 / 负数 / None 一律显示 ``00:00:00``（正好零点那一瞬间也不会崩）。"""
    from plugins.bcards100.handlers import texts

    for value in (0, -1, -999, None):
        assert texts.market_refresh_text(value).endswith('距离刷新：00:00:00')


def test_market_free_line_shows_daily_state():
    """免费基础包一行：领过显示"今天已领，明天 00:00 后可再领"，没领显示"现在就能领"。"""
    from plugins.bcards100.handlers import texts

    ready = texts.market_free_line({'base_available': True, 'gold_need': 10})
    done = texts.market_free_line({'base_available': False, 'gold_need': 10})
    assert '每天一次' in ready and '现在就能领' in ready
    assert '今天已领' in done and '明天 00:00 后可再领' in done
    assert '免费渠道' in ready
    # 没有任何时间被硬编码成"15 分钟 / 5 分钟"
    for line in (ready, done):
        assert '15 分钟' not in line and '5 分钟' not in line


def test_market_texts_have_no_stale_intervals():
    """``texts`` 里市场相关文案不再出现 15 分钟 / 5 分钟的老节奏。"""
    from plugins.bcards100.handlers import texts

    assert '15 分钟' not in texts.MARKET_HINT
    assert '每天 00:00 刷新' in texts.MARKET_HINT
    assert '15 分钟' not in texts.MARKET_REFRESH
    assert '{time}' in texts.MARKET_REFRESH
    assert '5 分钟' not in texts.MARKET_FREE_BASE
    assert '每天一次' in texts.MARKET_FREE_BASE
    assert '5 分钟' not in texts.MARKET_BASE_COOLDOWN
    assert '明天 00:00 后可再领' in texts.MARKET_BASE_COOLDOWN
    assert not any('15 分钟' in line for line in texts.HELP_LINES)


# ---------------------------------------------------------------------------
# 5. 命令层：把 api 的旧字段改成日历口径
# ---------------------------------------------------------------------------


def test_market_daily_overrides_refresh_at_to_next_midnight():
    """``_market_daily`` 把 ``refresh_at`` 换成"下一个本地零点"（api 层仍是固定间隔）。"""
    from plugins.bcards100.handlers import commands

    now = DAY_MORNING
    result = commands._market_daily({'ok': True, 'refresh_at': now + 15 * 60 * 1000,
                                     'save': _save()}, now)
    assert result['refresh_at'] == NEXT_START
    assert result['refresh_in'] == NEXT_START - now
    assert result['slot'] == 'daily#2026-12-11'


def test_market_daily_flags_base_state_from_base_at():
    """``_market_daily`` 用 ``base_left`` 重新判定基础包能不能领。"""
    from plugins.bcards100.handlers import commands

    fresh = commands._market_daily({'ok': True, 'save': _save(baseAt=0)}, DAY_MORNING)
    assert fresh['base_available'] is True
    assert fresh['base_ready_at'] is None

    used = commands._market_daily({'ok': True, 'save': _save(baseAt=DAY_MORNING)},
                                  DAY_MORNING + 60_000)
    assert used['base_available'] is False
    assert used['base_ready_at'] == NEXT_START


def test_market_daily_survives_broken_payload():
    """缺 ``save`` / 空 dict 也不能炸（降级路径照常出图）。"""
    from plugins.bcards100.handlers import commands

    result = commands._market_daily({'ok': False, 'reason': 'pending'}, DAY_MORNING)
    assert result['reason'] == 'pending'
    assert result['refresh_at'] == NEXT_START
    assert result['base_available'] is True


# ---------------------------------------------------------------------------
# 6. 黄金包里程碑回归（每天 00:00 刷新**不影响**等级里程碑）
# ---------------------------------------------------------------------------


def test_gold_milestone_unaffected_by_daily_refresh():
    """跨零点换货之后，黄金包里程碑仍按等级走，不会被重置。"""
    market = _market()
    save = _save()
    save['level'] = {'lv': 20}
    assert market.claim_gold(save, DAY_LAST_MS)['ok'] is True
    assert save['market']['goldClaimLevel'] == 10
    state = market.market_state(save, NEXT_FIRST_SEC, rng=random.Random(51))
    assert state['goldClaimLevel'] == 10            # 换货不动里程碑
    assert market.gold_need(state) == 20            # 下一个门槛还是 20 级
    assert market.gold_taken(save, state) is False   # 20 级正好到门槛
    assert market.claim_gold(save, NEXT_FIRST_SEC)['ok'] is True
    assert save['market']['goldClaimLevel'] == 20


def test_gold_need_series_is_still_reference_values():
    """``gold_need`` 档位序列（回归，防止有人顺手改了"每天"逻辑把它带歪）。"""
    market = _market()
    series = [market.gold_need({'goldClaimLevel': level})
              for level in (0, 10, 20, 40, 80, 100, 130, 160, 250, 300)]
    assert series == [10, 20, 40, 60, 100, 130, 160, 190, 300, 350]
