"""商店与金币适配层的用例。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_shop.py -q

覆盖：
1. ``game.economy`` 适配层：**没有框架经济模块时直接不可用**（``available()`` 为 False、
   ``require()`` 抛 ``EconomyUnavailable``、余额/扣款全抛异常，不自带账本）；
2. ``game.shop.price_of``：配置优先（按卡包 key / 按档位）、默认价兜底；
3. ``game.shop.buy``：没有经济模块 → ``reason='no_economy'`` 且**存档一个字节都不动**；
   有（假的）经济模块 → 扣币 + 包数增加、余额不足、非法参数；
4. ``game.shop.catalog``：照常列价格，并带 ``available`` 标志。

本机没有 ``modules/economy``，所以"有模块"的路径一律用 :class:`FakeEconomy`
（monkeypatch 到 ``game.economy.module_object``）来验证扣款金额。

注意：``tests/conftest.py`` 的 autouse 夹具会在每个用例前清掉插件子模块缓存并
换数据目录，所以**模块必须在用例里 import**（模块级 import 会拿到旧对象）。
"""

from __future__ import annotations

import asyncio

import pytest


@pytest.fixture(autouse=True)
def _live_data_dir(tmp_path):
    """把数据目录切到临时目录（等 conftest 清完模块缓存后再 import 活的 runtime）。

    ``tests/conftest.py`` 的 autouse 夹具手上拿到的 ``runtime`` 是**旧模块对象**；
    这里等清完之后再 import 一份"活"的 runtime，这样 ``game.store`` 用的数据目录
    才是这个临时目录。
    """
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
    """假模块的"余额不足"异常（适配层按关键词把它映射成 InsufficientCoins）。"""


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


@pytest.fixture()
def fake_economy(monkeypatch):
    """装上假的经济模块（返回对象，方便断言余额与调用流水）。"""
    from plugins.bcards100.game import economy

    fake = FakeEconomy({'u1': 1000, 'u2': 500})
    monkeypatch.setattr(economy, 'module_object', lambda: fake)
    return fake


def _game():
    """现取 game 包下的模块（每个用例都是全新导入的一份）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import economy, shop, store

    return runtime, economy, shop, store


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 1. 金币适配层（没有模块 = 不可用，没有兜底账本）
# ---------------------------------------------------------------------------


def test_economy_unavailable_without_module():
    """没有 modules/economy：available() 为 False，require()/余额/扣款全抛异常。"""
    _, economy, _, _ = _game()
    assert economy.available() is False
    with pytest.raises(economy.EconomyUnavailable):
        economy.require()
    with pytest.raises(economy.EconomyUnavailable):
        _run(economy.get_balance('appid', 'u1'))
    with pytest.raises(economy.EconomyUnavailable):
        _run(economy.deduct('appid', 'u1', 10, 'test'))


def test_economy_uses_framework_module(fake_economy):
    """有模块时直接用它记账（余额、扣款、加币都落到它身上）。"""
    _, economy, _, _ = _game()
    assert economy.available() is True
    assert _run(economy.get_balance('appid', 'u1')) == 1000
    assert _run(economy.deduct('appid', 'u1', 300, 'test'))['balance'] == 700
    assert _run(economy.add('appid', 'u2', 25, 'test'))['balance'] == 525
    assert fake_economy.balances['u1'] == 700
    assert fake_economy.balances['u2'] == 525


def test_economy_maps_module_insufficient_error(fake_economy):
    """底层模块抛的"余额不足"映射成 InsufficientCoins（而不是普通异常）。"""
    _, economy, _, _ = _game()
    with pytest.raises(economy.InsufficientCoins) as info:
        _run(economy.deduct('appid', 'u2', 99999, 'test'))
    assert info.value.need == 99999
    assert info.value.balance == 500
    assert fake_economy.balances['u2'] == 500


def test_economy_transfer_moves_coins(fake_economy):
    _, economy, _, _ = _game()
    _run(economy.transfer('appid', 'u1', 'u2', 200))
    assert fake_economy.balances['u1'] == 800
    assert fake_economy.balances['u2'] == 700
    with pytest.raises(economy.InsufficientCoins):
        _run(economy.transfer('appid', 'u1', 'u2', 10 ** 6))
    with pytest.raises(ValueError):
        _run(economy.transfer('appid', 'u1', 'u1', 10))


# ---------------------------------------------------------------------------
# 2. 价格
# ---------------------------------------------------------------------------


def test_price_of_defaults():
    """档位默认价：基础包 10 / 国家·时代·主题 40 / 稀有 120 / 高级 400 /
    超大稀有 800 / 超稀有 400 / 黄金·名人 1200 / 前世·同名 60。"""
    _, _, shop, _ = _game()
    assert shop.price_of('base') == 10
    assert shop.price_of('cn') == 40            # 国家包
    assert shop.price_of('ancient') == 40       # 时代包
    assert shop.price_of('women') == 40         # 主题包
    assert shop.price_of('cnRare') == 120       # 稀有中国包
    assert shop.price_of('rare') == 120         # 稀有包
    assert shop.price_of('superRare') == 400    # 超稀有包
    assert shop.price_of('mega') == 800         # 超大稀有包
    assert shop.price_of('gold') == 1200        # 黄金包
    assert shop.price_of('goldFamous') == 1200  # 黄金名人包
    assert shop.price_of('past') == 60          # 前世回忆包
    assert shop.price_of('namesake') == 60      # 同名之缘包
    assert shop.price_of('不存在的包') == 0      # 不认识的卡包不卖


def test_price_of_config_by_pack_key_wins():
    """``config.shop.prices.<卡包 key>`` 优先于默认价。"""
    runtime, _, shop, _ = _game()
    assert runtime.set_config('shop.prices.cnRare', 150) is True
    assert shop.price_of('cnRare') == 150
    assert shop.price_of('cnRare:3') == 150   # 带张数的写法同样认
    assert shop.price_of('cn') == 40          # 别的卡包不受影响


def test_price_of_config_by_shelf():
    """``config.shop.prices.<档位>`` 覆盖整档，卡包 key 仍然优先。"""
    runtime, _, shop, _ = _game()
    assert runtime.set_config('shop.prices.normal', 55) is True
    assert shop.price_of('cn') == 55
    assert shop.price_of('ancient') == 55
    assert runtime.set_config('shop.prices.cn', 45) is True
    assert shop.price_of('cn') == 45          # 精确 key 赢过档位
    assert shop.price_of('cnRare') == 120     # 稀有档没被影响


def test_price_of_ignores_bad_config():
    runtime, _, shop, _ = _game()
    assert runtime.set_config('shop.prices.cn', 'abc') is True
    assert shop.price_of('cn') == 40          # 非法配置按默认价
    assert runtime.set_config('shop.prices.cn', -3) is True
    assert shop.price_of('cn') == 40


# ---------------------------------------------------------------------------
# 3. 没有经济模块：买不了，存档不动
# ---------------------------------------------------------------------------


def test_buy_without_economy_changes_nothing():
    _, economy, shop, _ = _game()
    assert economy.available() is False
    save = {'packs': {}, 'keys': [], 'favorites': []}
    before = repr(save)
    result = _run(shop.buy(save, 'u1', 'cn', 2, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'no_economy'
    assert result['cost'] == 0
    assert repr(save) == before            # 存档一个字节都没动（没加包）
    assert save['packs'] == {}


def test_catalog_lists_prices_but_marks_unavailable():
    _, economy, shop, _ = _game()
    items = shop.catalog({'packs': {}})
    assert economy.available() is False
    assert items, '清单照样要有内容（价格可看）'
    assert all(item['available'] is False for item in items)
    by_key = {item['key']: item for item in items}
    assert by_key['cn']['price'] == 40


# ---------------------------------------------------------------------------
# 4. 有经济模块：扣币 + 包数增加
# ---------------------------------------------------------------------------


def test_buy_deducts_coins_and_adds_packs(fake_economy):
    _, _, shop, _ = _game()
    save = {'packs': {}, 'keys': []}
    result = _run(shop.buy(save, 'u1', 'cn', 2, appid='appid'))
    assert result['ok'] is True
    assert result['price'] == 40
    assert result['cost'] == 80
    assert result['count'] == 2
    assert result['pack'] == 'cn:3'          # 国家包一包 3 张
    assert save['packs']['cn:3'] == 2
    assert result['balance'] == 920
    assert fake_economy.balances['u1'] == 920
    assert ('deduct', 'u1', 80, 'shop_buy') in fake_economy.calls


def test_buy_accepts_chinese_pack_name(fake_economy):
    _, _, shop, _ = _game()
    save = {'packs': {}}
    result = _run(shop.buy(save, 'u1', '稀有中国包', 1, appid='appid'))
    assert result['ok'] is True
    assert result['kind'] == 'cnRare'
    assert result['cost'] == 120
    assert save['packs']['cnRare:3'] == 1


def test_buy_base_pack_gives_five_cards(fake_economy):
    """基础包市场能免费领，商店买的是 5 张一包（价格 10）。"""
    _, _, shop, _ = _game()
    save = {'packs': {}}
    result = _run(shop.buy(save, 'u1', 'base', 1, appid='appid'))
    assert result['ok'] is True
    assert result['pack'] == 'base:5'
    assert save['packs']['base:5'] == 1
    assert fake_economy.balances['u1'] == 990


def test_buy_insufficient_coins_changes_nothing(fake_economy):
    _, _, shop, _ = _game()
    fake_economy.balances['u2'] = 30
    save = {'packs': {}}
    result = _run(shop.buy(save, 'u2', 'cn', 2, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'insufficient'
    assert result['cost'] == 80
    assert result['balance'] == 30
    assert result['need'] == 80
    assert save['packs'] == {}                    # 没给包
    assert fake_economy.balances['u2'] == 30      # 没扣钱


@pytest.mark.parametrize('pack_key, count, reason', [
    ('不存在的包', 1, 'unknown-pack'),
    ('cn', 0, 'invalid'),
    ('cn', 1000, 'invalid'),
    ('goldFamous:3', 1, 'invalid'),   # 名人包只能 :1
])
def test_buy_bad_input(fake_economy, pack_key, count, reason):
    _, _, shop, _ = _game()
    save = {'packs': {}}
    result = _run(shop.buy(save, 'u1', pack_key, count, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == reason
    assert save['packs'] == {}
    assert fake_economy.balances['u1'] == 1000


# ---------------------------------------------------------------------------
# 5. 商店清单（有模块）
# ---------------------------------------------------------------------------


def test_catalog_has_prices_and_owned_counts(fake_economy):
    _, _, shop, _ = _game()
    save = {'packs': {'cn:3': 2, 'cn:5': 1, 'base:1': 4}}
    items = shop.catalog(save)
    by_key = {item['key']: item for item in items}
    assert by_key['cn']['price'] == 40
    assert by_key['cn']['owned'] == 3          # 'cn:3' + 'cn:5' 都算中国包
    assert by_key['cnRare']['price'] == 120
    assert by_key['goldFamous']['price'] == 1200
    assert by_key['mega']['cards'] == 10
    assert by_key['base']['free_daily'] is True
    assert all(item['available'] is True for item in items)
    assert all(item['price'] > 0 for item in items)


def test_catalog_page_slices():
    _, _, shop, _ = _game()
    page = shop.catalog_page({'packs': {}}, 0, 6)
    assert page['page'] == 0
    assert len(page['window']) == 6
    assert page['pages'] == (page['total'] + 5) // 6
    last = shop.catalog_page({'packs': {}}, page['pages'] - 1, 6)
    assert last['page'] == page['pages'] - 1
    assert last['window']
