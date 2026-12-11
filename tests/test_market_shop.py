"""市场货架「领取 → 花金币购买」的用例。

原版货架的**数值规则**一个字都没改（6 个报价、档位权重、张数、价格按档位算）；
改的只有：**刷新节奏**（``game/market.py`` 改成每天 00:00 本地时间换货、免费基础包
每天一次）以及 **api 层**（``game.api.claim_offer`` 先校验、再按档位定价、再走
``game.economy`` 扣费，扣费成功之后才 ``market.claim_offer`` 落库）。

覆盖：

1. 扣费成功 → ``claimed`` 增加、``save['packs']`` 增加、余额减少；
2. 余额不足 → 不 ``claimed``、余额不变、不给包；
3. 没有经济模块 → ``reason='no_economy'`` 且不 ``claimed``；
4. 两处免费渠道（每日基础包 / 等级里程碑黄金包）**一分钱都不扣**；
5. 价格按卡包档位算、**不随张数变化**（``rare:3`` 与 ``rare:1`` 同价）；
6. ``/市场`` 的展示：每个报价带金币价，已买下显示"已购买"，免费渠道标"免费"；
7. 每日节奏：货架 slot 是本地日期、跨天重 roll、免费基础包一天只能领一次。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_market_shop.py -q

本机没有 ``modules/economy``，所以"有模块"的路径一律用 :class:`FakeEconomy`
（monkeypatch 到 ``game.economy.module_object``）来验证扣款金额。

注意：``tests/conftest.py`` 的 autouse 夹具会在每个用例前清掉插件子模块缓存并换
数据目录，所以**模块必须在用例里 import**（模块级 import 会拿到旧对象）。
"""

from __future__ import annotations

import asyncio

import pytest

#: 固定的毫秒时间戳（本地时区 2023-11-15，正好落在"今天"的货架上）
T0 = 1_700_000_000_000

#: 一份固定的货架：稀有包 3 张 / 国家包 5 张 / 超大稀有 10 张 / 黄金名人 1 张 /
#: 基础包 1 张 / 前世回忆包 1 张（价格分别是 120 / 40 / 800 / 1200 / 10 / 60）
SHELF = ['rare:3', 'cn:5', 'mega:10', 'goldFamous:1', 'base:1', 'past:1']


@pytest.fixture(autouse=True)
def _live_data_dir(tmp_path):
    """把数据目录切到临时目录（等 conftest 清完模块缓存后再 import 活的 runtime）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import store

    runtime.set_data_dir(str(tmp_path))
    store.close()
    yield tmp_path
    try:
        store.close()
    except Exception:
        pass
    runtime.set_data_dir(None)


class FakeInsufficientBalance(Exception):
    """假模块的"余额不足"异常（适配层按关键词把它映射成 ``InsufficientCoins``）。"""


class FakeEconomy:
    """框架 ``modules/economy`` 的最小替身：协程接口，形参与真模块一致。"""

    def __init__(self, balances=None):
        self.balances = {str(uid): int(value) for uid, value in (balances or {}).items()}
        self.calls: list[tuple] = []

    async def get_balance(self, appid, user_id):
        return int(self.balances.get(str(user_id), 0))

    async def add_coins(self, appid, user_id, amount, type='', detail=''):
        uid = str(user_id)
        self.balances[uid] = self.balances.get(uid, 0) + int(amount)
        self.calls.append(('add', uid, int(amount), type))
        return {'ok': True, 'balance': self.balances[uid]}

    async def deduct_coins(self, appid, user_id, amount, type='', detail=''):
        uid = str(user_id)
        amount = int(amount)
        if self.balances.get(uid, 0) < amount:
            raise FakeInsufficientBalance(
                f'余额不足：需要 {amount}，只有 {self.balances.get(uid, 0)}')
        self.balances[uid] = self.balances.get(uid, 0) - amount
        self.calls.append(('deduct', uid, amount, type))
        return {'ok': True, 'balance': self.balances[uid]}

    async def transfer(self, appid, user_id, to_user_id, amount):
        uid, target, amount = str(user_id), str(to_user_id), int(amount)
        if self.balances.get(uid, 0) < amount:
            raise FakeInsufficientBalance('余额不足')
        self.balances[uid] = self.balances.get(uid, 0) - amount
        self.balances[target] = self.balances.get(target, 0) + amount
        return {'ok': True, 'balance': self.balances[uid]}

    # ---- 断言小工具 ----
    def deduct_calls(self):
        return [call for call in self.calls if call[0] == 'deduct']


@pytest.fixture()
def fake_economy(monkeypatch):
    """装上假的经济模块（返回对象，方便断言余额与调用流水）。"""
    from plugins.bcards100.game import economy

    fake = FakeEconomy({'u1': 1000, 'u2': 50})
    monkeypatch.setattr(economy, 'module_object', lambda: fake)
    return fake


def _game():
    """现取 game 包下的模块（每个用例都是全新导入的一份）。"""
    from plugins.bcards100.game import api, economy, market, shop, store

    return api, economy, market, shop, store


def _run(coro):
    return asyncio.run(coro)


def _seed(uid: str = 'u1', offers=None, level: int = 1, claimed=None) -> dict:
    """往临时存档里写一份"当前 slot 的货架"（固定报价，用例才有确定的价格）。"""
    _, _, market, _, store = _game()
    save = store.get_save(uid)
    save['packs'] = {}
    save['level'] = {'lv': int(level), 'charge': 0}
    save['market'] = {
        'slot': market.slot_key(T0),
        'offers': list(offers or SHELF),
        'claimed': list(claimed or []),
        'goldClaimLevel': 0,
        'baseAt': 0,
    }
    return store.put_save(uid, save)


# ---------------------------------------------------------------------------
# 1. 扣费成功 → claimed / packs / 余额
# ---------------------------------------------------------------------------


def test_buy_offer_deducts_and_marks_claimed(fake_economy):
    """先扣费，扣费成功后才标记 claimed 并把卡包写进存档。"""
    api, _, _, _, store = _game()
    _seed('u1')
    result = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert result['ok'] is True
    assert result['pack'] == 'rare:3'
    assert result['kind'] == 'rare'
    assert result['price'] == 120 and result['cost'] == 120
    assert result['balance'] == 880
    # 钱真的从经济模块上扣走了，且理由是可追溯的 market_buy
    assert fake_economy.balances['u1'] == 880
    assert ('deduct', 'u1', 120, 'market_buy') in fake_economy.calls
    # 存档：claimed 记下这个下标，卡包进了 packs
    save = store.get_save('u1')
    assert save['market']['claimed'] == [0]
    assert save['packs']['rare:3'] == 1
    assert set(save['packs']) == {'rare:3'}     # 没有白送别的包


def test_buy_offer_twice_charges_once(fake_economy):
    """同一个报价买第二次：直接说"已购买"，不再扣钱。"""
    api, _, _, _, store = _game()
    _seed('u1')
    first = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert first['ok'] is True
    second = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert second['ok'] is False
    assert second['reason'] == 'claimed'
    assert second['pack'] == 'rare:3'
    assert fake_economy.balances['u1'] == 880
    assert len(fake_economy.deduct_calls()) == 1
    assert store.get_save('u1')['packs']['rare:3'] == 1


def test_buy_offer_bad_index_changes_nothing(fake_economy):
    """下标不合法：不扣钱、不标记、不给包。"""
    api, _, _, _, store = _game()
    _seed('u1')
    for index in (6, -1, True):
        result = _run(api.claim_offer('u1', index, T0, appid='appid'))
        assert result['ok'] is False
        assert result['reason'] == 'bad-index'
    assert fake_economy.balances['u1'] == 1000
    assert not fake_economy.deduct_calls()
    save = store.get_save('u1')
    assert save['market']['claimed'] == []
    assert save['packs'] == {}


# ---------------------------------------------------------------------------
# 2. 余额不足 → 什么都不动
# ---------------------------------------------------------------------------


def test_buy_offer_insufficient_keeps_balance_and_shelf(fake_economy):
    api, _, _, _, store = _game()
    _seed('u2')                                     # u2 只有 50 金币
    before = store.get_save('u2')
    result = _run(api.claim_offer('u2', 0, T0, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'insufficient'
    assert result['cost'] == 120 and result['price'] == 120
    assert result['balance'] == 50 and result['need'] == 120
    # 钱没动、包没给、claimed 没标记
    assert fake_economy.balances['u2'] == 50
    assert not fake_economy.deduct_calls()
    save = store.get_save('u2')
    assert save['market']['claimed'] == []
    assert save['packs'] == {}
    assert save['market']['offers'] == before['market']['offers']


def test_buy_offer_survives_balance_drift(fake_economy):
    """预检余额够、真扣的时候又不够（并发花掉）：仍然要干净失败。

    预检只是"提前说清楚"，``deduct`` 抛的 ``InsufficientCoins`` 才是权威判定。
    """
    api, _, _, _, store = _game()
    _seed('u1')

    async def stingy_deduct(appid, user_id, amount, type='', detail=''):
        raise FakeInsufficientBalance(f'余额不足：需要 {amount}')

    fake_economy.deduct_coins = stingy_deduct
    result = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'insufficient'
    assert result['balance'] == 1000               # 预检看到的余额
    save = store.get_save('u1')
    assert save['market']['claimed'] == []
    assert save['packs'] == {}


# ---------------------------------------------------------------------------
# 3. 没有经济模块 → 不能买
# ---------------------------------------------------------------------------


def test_buy_offer_without_economy_marks_nothing():
    api, economy, _, shop, store = _game()
    _seed('u1')
    assert economy.available() is False
    result = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'no_economy'
    assert result['cost'] == 0 and result['balance'] is None
    save = store.get_save('u1')
    assert save['market']['claimed'] == []
    assert save['packs'] == {}
    # 价格照样能算出来（展示不受影响）
    assert shop.price_of('rare:3') == 120


def test_market_page_shows_prices_without_economy():
    """/市场 在没有经济模块时也要能看到价格（只是买不了）。"""
    api, economy, _, _, _ = _game()
    _seed('u1')
    assert economy.available() is False
    page = api.get_market('u1', T0)
    assert page['ok'] is True
    assert page['available'] is False
    prices = {offer['key']: offer['price'] for offer in page['offers']}
    assert prices == {'rare:3': 120, 'cn:5': 40, 'mega:10': 800,
                      'goldFamous:1': 1200, 'base:1': 10, 'past:1': 60}


# ---------------------------------------------------------------------------
# 4. 两处免费渠道照旧免费
# ---------------------------------------------------------------------------


def test_free_base_pack_costs_nothing(fake_economy):
    api, _, _, _, store = _game()
    _seed('u1')
    result = api.claim_base('u1')
    assert result['ok'] is True
    assert result['pack'] == 'base:1'
    assert result['cost'] == 0 and result['balance'] is None
    assert store.get_save('u1')['packs']['base:1'] == 5      # 一次 5 张
    assert fake_economy.balances['u1'] == 1000              # 一分没扣
    assert not fake_economy.deduct_calls()


def test_free_gold_pack_costs_nothing(fake_economy):
    api, _, _, _, store = _game()
    _seed('u1', level=10)                                    # 到 10 级里程碑
    result = api.claim_gold('u1')
    assert result['ok'] is True
    assert result['pack'] == 'goldFamous:1'
    assert result['cost'] == 0
    assert store.get_save('u1')['packs']['goldFamous:1'] == 1
    assert fake_economy.balances['u1'] == 1000
    assert not fake_economy.deduct_calls()


def test_free_channels_work_without_economy():
    """没有经济模块时，两处免费渠道照旧能用（不是"整块市场都关掉"）。"""
    api, economy, _, _, store = _game()
    _seed('u1', level=10)
    assert economy.available() is False
    assert api.claim_base('u1')['ok'] is True
    assert api.claim_gold('u1')['ok'] is True
    save = store.get_save('u1')
    assert save['packs']['base:1'] == 5
    assert save['packs']['goldFamous:1'] == 1


# ---------------------------------------------------------------------------
# 5. 价格按档位算，不乘张数
# ---------------------------------------------------------------------------


def test_price_is_by_shelf_not_by_card_count():
    _, _, _, shop, _ = _game()
    assert shop.price_of('rare:1') == shop.price_of('rare:3') == 120
    assert shop.price_of('mega:1') == shop.price_of('mega:10') == 800
    assert shop.price_of('cn:3') == shop.price_of('cn:5') == 40
    assert shop.price_of('base:1') == shop.price_of('base:5') == 10


def test_buy_offer_charges_shelf_price_not_card_count(fake_economy):
    """货架上 3 张的稀有包、10 张的超大稀有包，都只按"一包"的档位价收钱。"""
    api, _, _, _, _ = _game()
    _seed('u1')
    rare = _run(api.claim_offer('u1', 0, T0, appid='appid'))     # rare:3（3 张）
    assert rare['cost'] == 120
    mega = _run(api.claim_offer('u1', 2, T0, appid='appid'))     # mega:10（10 张）
    assert mega['cost'] == 800
    assert fake_economy.balances['u1'] == 1000 - 120 - 800
    assert [call[2] for call in fake_economy.deduct_calls()] == [120, 800]


def test_price_of_follows_shop_config(fake_economy):
    """``shop.prices`` 配了价就按配置收（配置优先于档位默认价）。"""
    from plugins.bcards100 import runtime

    api, _, _, shop, _ = _game()
    _seed('u1')
    assert runtime.set_config('shop.prices.rare', 150) is True
    assert shop.price_of('rare:3') == 150
    result = _run(api.claim_offer('u1', 0, T0, appid='appid'))
    assert result['ok'] is True
    assert result['cost'] == 150
    assert fake_economy.balances['u1'] == 850


# ---------------------------------------------------------------------------
# 6. 展示文案：价格 + 已购买 + 免费渠道
# ---------------------------------------------------------------------------


def test_market_lines_show_price_and_free_channels(fake_economy):
    from plugins.bcards100.handlers import texts

    api, _, _, _, _ = _game()
    _seed('u1')
    page = api.get_market('u1', T0)
    assert page['available'] is True
    lines = texts.market_lines(page)
    assert '1. 稀有包 ×3 · 120 金币' in lines
    assert any('免费渠道' in line and '免费' in line for line in lines)
    # 买掉一个之后变成"已购买"
    assert _run(api.claim_offer('u1', 0, T0, appid='appid'))['ok'] is True
    lines = texts.market_lines(api.get_market('u1', T0))
    assert '1. 稀有包 ×3 · 已购买' in lines


def test_market_offer_line_format():
    from plugins.bcards100.handlers import texts

    assert texts.market_offer_line(
        {'index': 0, 'name': '稀有包', 'count': 3, 'price': 120}) == '1. 稀有包 ×3 · 120 金币'
    assert texts.market_offer_line(
        {'index': 2, 'name': '黄金名人包', 'count': 1, 'price': 1200}) == \
        '3. 黄金名人包 ×1 · 1200 金币'
    assert texts.market_offer_line(
        {'index': 1, 'name': '稀有包', 'count': 3, 'price': 120, 'claimed': True}) == \
        '2. 稀有包 ×3 · 已购买'
    # 价格 0（正常不会出现）按"免费"显示，绝不写成 0 金币
    assert '0 金币' not in texts.market_offer_line(
        {'index': 0, 'name': '基础包', 'count': 5, 'price': 0})


# ---------------------------------------------------------------------------
# 7. 每日节奏（api 层）：货架一天一个 slot、基础包一天一次
# ---------------------------------------------------------------------------


def test_shelf_slot_is_local_daily_key():
    """货架 slot 键就是本地日期（不再是 15 分钟一档）。"""
    _, _, market, _, _ = _game()
    assert market.slot_key(T0) == 'daily#' + market.local_day(T0)
    assert market.slot_key(T0 + 20 * 60 * 1000) == market.slot_key(T0)   # 20 分钟后同一档
    assert market.slot_key(T0 + 24 * 3600 * 1000) != market.slot_key(T0)


def test_stale_shelf_slot_rerolls_on_read(fake_economy):
    """存档里的 slot 是"昨天"的 → 读一次就重 roll，并把 claimed 清空。"""
    api, _, market, _, store = _game()
    _seed('u1')
    save = store.get_save('u1')
    yesterday = market.local_midnight(T0) - 60 * 1000        # 昨天 23:59
    save['market']['slot'] = market.slot_key(yesterday)
    save['market']['claimed'] = [0, 1]
    store.put_save('u1', save)
    page = api.get_market('u1', T0)
    assert page['ok'] is True and len(page['offers']) == 6
    saved = store.get_save('u1')['market']
    assert saved['slot'] == market.slot_key(T0)
    assert saved['claimed'] == []                            # 新的一天，重新可买


def test_free_base_pack_once_per_day(fake_economy):
    """免费基础包一天只能领一次：第二次直接 ``cooldown``，不多给也不扣钱。"""
    api, _, _, _, store = _game()
    _seed('u1')
    assert api.claim_base('u1')['ok'] is True
    again = api.claim_base('u1')
    assert again['ok'] is False
    assert again['reason'] == 'cooldown'
    assert store.get_save('u1')['packs']['base:1'] == 5
    assert fake_economy.balances['u1'] == 1000
    assert not fake_economy.deduct_calls()


def test_free_base_pack_ready_again_after_local_midnight():
    """昨天领过（``baseAt`` 落在昨天）→ 今天又能领。"""
    api, _, market, _, store = _game()
    _seed('u1')
    save = store.get_save('u1')
    save['market']['baseAt'] = market.local_midnight() - 3600 * 1000    # 昨天 23:00
    store.put_save('u1', save)
    result = api.claim_base('u1')
    assert result['ok'] is True
    assert store.get_save('u1')['packs']['base:1'] == 5


def test_market_page_reports_daily_refresh_window(fake_economy):
    """``/市场`` 的刷新时间由命令层改成"下一个本地 00:00"（api 层字段照旧兜底）。"""
    from plugins.bcards100.handlers import commands

    api, _, market, _, _ = _game()
    _seed('u1')
    fixed = commands._market_daily(api.get_market('u1', T0), T0)
    assert fixed['refresh_at'] == market.next_midnight(T0)
    assert fixed['slot'] == market.slot_key(T0)
    assert fixed['base_available'] is True                  # baseAt=0 → 现在就能领
