"""拍卖行的用例。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_auction.py -q

覆盖：
1. 上架：卡立即从收藏里锁进拍卖行（``save['auctionLocked']`` + ``auctions`` 表）；
2. 出价：金额校验、不能自买、**出价即冻结金币**、被超价退回、余额不足直接拒绝；
3. 结算：用固定 ``now`` 触发到期，成交（卡进买家、金币进卖家、扣税）与流拍（卡退回）；
4. **没有经济模块**：上架/出价返回 ``no_economy`` 且不动存档；结算遇到"有出价"的
   场次不动卡也不动钱、只标 ``error`` 保留；没人出价的流拍照常退卡；
5. ``list_open`` / ``mine`` 的列表口径。

经济模块一律用 :class:`FakeEconomy`（monkeypatch 到 ``game.economy.module_object``），
所有时间都显式传 ``now``（秒级时间戳），不依赖真实时钟。
"""

from __future__ import annotations

import asyncio

import pytest

#: 固定的一张示例卡（伊姆霍特普，月龄 329）
CARD_KEY = '17252811549:329'
CARD_SERIAL = '0017252811549-0329'

#: 上架时刻（2023-11-14T22:13:20Z，随便挑的固定值）
T0 = 1_700_000_000
#: 24 小时之后
DAY = 86400


@pytest.fixture(autouse=True)
def _live_data_dir(tmp_path):
    """切到临时数据目录（等 conftest 清完模块缓存后再 import 活的 runtime）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import auction, store

    runtime.set_data_dir(str(tmp_path))
    store.close()
    auction.close()
    yield tmp_path
    try:
        store.close()
        auction.close()
    except Exception:
        pass
    runtime.set_data_dir(None)


class FakeInsufficientBalance(Exception):
    """假模块的"余额不足"异常（适配层按关键词映射成 InsufficientCoins）。"""


class FakeEconomy:
    """框架 ``modules/economy`` 的最小替身（协程接口）。"""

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
            raise FakeInsufficientBalance('余额不足')
        self.balances[uid] = self.balances.get(uid, 0) - amount
        self.calls.append(('deduct', uid, amount, type))
        return {'ok': True, 'balance': self.balances[uid]}


@pytest.fixture()
def fake_economy(monkeypatch):
    """装上一个有钱的假经济模块。"""
    from plugins.bcards100.game import economy

    fake = FakeEconomy({'seller': 0, 'buyer': 500, 'buyer2': 500, 'a': 500, 'b': 500})
    monkeypatch.setattr(economy, 'module_object', lambda: fake)
    return fake


@pytest.fixture()
def no_economy(monkeypatch):
    """明确把经济模块撤掉（模拟"没装 modules/economy"）。"""
    from plugins.bcards100.game import economy

    monkeypatch.setattr(economy, 'module_object', lambda: None)


def _game():
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import auction, economy, store

    return runtime, auction, economy, store


def _run(coro):
    return asyncio.run(coro)


def _save_with_card(key: str = CARD_KEY) -> dict:
    """一份带一张卡的存档（正式 schema 的关键字段）。"""
    return {'keys': [key], 'favorites': [key], 'packs': {}}


def _open_auction(price=100, now=T0, uid='seller', save=None):
    """上架一张卡，返回 (auction_id, 卖家存档)。"""
    _, auction, _, _ = _game()
    save = _save_with_card() if save is None else save
    result = auction.create(save, '卖家', uid, CARD_SERIAL, price, 24, now=now)
    assert result['ok'] is True, result
    return result['id'], save


# ---------------------------------------------------------------------------
# 1. 上架
# ---------------------------------------------------------------------------


def test_create_locks_card_into_auction(fake_economy):
    _, auction, _, _ = _game()
    save = _save_with_card()
    result = auction.create(save, '卖家', 'seller', CARD_SERIAL, 100, 24, now=T0)
    assert result['ok'] is True
    assert result['card'] == CARD_KEY
    assert result['id'] >= 1
    assert result['start_price'] == 100
    assert result['ends_at'] == T0 + 24 * 3600
    # 卡从收藏里摘掉，收藏夹里也不留悬空键，并在存档里标记"拍卖中"
    assert save['keys'] == []
    assert save['favorites'] == []
    assert save['auctionLocked'] == {'seller': result['id']}
    # 表里有记录
    row = auction.get(result['id'])
    assert row['pack'] == CARD_KEY
    assert row['uid'] == 'seller'
    assert row['status'] == 'open'
    assert row['start_price'] == 100
    assert row['top_bid'] == 0
    # 列表里能查到
    open_items = auction.list_open(now=T0)
    assert [item['id'] for item in open_items] == [result['id']]
    assert open_items[0]['next_bid'] == 100


def test_create_requires_owned_card(fake_economy):
    _, auction, _, _ = _game()
    save = _save_with_card('1:0')
    result = auction.create(save, '卖家', 'seller', CARD_SERIAL, 100, now=T0)
    assert result['ok'] is False
    assert result['reason'] == 'not-owned'
    assert save['keys'] == ['1:0']          # 收藏没被动过


def test_create_rejects_bad_price_and_card(fake_economy):
    _, auction, _, _ = _game()
    save = _save_with_card()
    assert auction.create(save, '卖家', 'seller', CARD_SERIAL, 0, now=T0)['reason'] == 'price'
    assert auction.create(save, '卖家', 'seller', CARD_SERIAL, -5, now=T0)['reason'] == 'price'
    assert auction.create(save, '卖家', 'seller', '不存在的编号', 100, now=T0)['reason'] == 'invalid'
    assert save['keys'] == [CARD_KEY]


def test_create_twice_is_rejected_while_open(fake_economy):
    _, auction, _, _ = _game()
    save = _save_with_card()
    first = auction.create(save, '卖家', 'seller', CARD_SERIAL, 100, now=T0)
    assert first['ok'] is True
    save['keys'] = [CARD_KEY]           # 就算存档里又有这张卡（异常情况）
    again = auction.create(save, '卖家', 'seller', CARD_SERIAL, 200, now=T0)
    assert again['ok'] is False
    assert again['reason'] == 'locked'
    assert again['id'] == first['id']


def test_create_hours_is_clamped_and_configurable(fake_economy):
    runtime, auction, _, _ = _game()
    save = _save_with_card()
    result = auction.create(save, '卖家', 'seller', CARD_SERIAL, 100, 999, now=T0)
    assert result['hours'] == 168                     # 最多 168 小时
    assert result['ends_at'] == T0 + 168 * 3600
    # 配置项 auction.hours 决定默认时长
    assert runtime.set_config('auction.hours', 2) is True
    save2 = _save_with_card()
    # 换一个人上架（同一个人这张卡还锁在上一场拍卖里）
    default = auction.create(save2, '卖家', 'seller2', CARD_SERIAL, 100, now=T0)
    assert default['ok'] is True
    assert default['hours'] == 2
    assert default['ends_at'] == T0 + 2 * 3600


# ---------------------------------------------------------------------------
# 2. 没有经济模块：拍卖不可用，什么都不动
# ---------------------------------------------------------------------------


def test_create_without_economy_does_not_lock(no_economy):
    _, auction, economy, _ = _game()
    assert economy.available() is False
    save = _save_with_card()
    before = repr(save)
    result = auction.create(save, '卖家', 'seller', CARD_SERIAL, 100, now=T0)
    assert result['ok'] is False
    assert result['reason'] == 'no_economy'
    assert repr(save) == before             # 卡还在收藏里，什么都没动
    assert auction.list_open(now=T0) == []  # 表里也没落记录


def test_bid_without_economy_is_rejected(no_economy):
    _, auction, _, _ = _game()
    result = _run(auction.bid(None, 'buyer', 1, 100, now=T0))
    assert result['ok'] is False
    assert result['reason'] == 'no_economy'


def test_settle_without_economy_marks_error(fake_economy, monkeypatch):
    """有出价的场次：经济模块没了 → 不动卡、不动钱，只标 error 保留。"""
    _, auction, economy, store = _game()
    auction_id, _ = _open_auction(100)
    assert _run(auction.bid(None, 'buyer', auction_id, 150, now=T0))['ok'] is True
    assert fake_economy.balances['buyer'] == 350

    monkeypatch.setattr(economy, 'module_object', lambda: None)   # 经济模块"掉了"
    result = _run(auction.settle(now=T0 + DAY))
    assert result['settled'] == 0
    assert result['sold'] == []
    assert result['unsold'] == []
    assert [item['id'] for item in result['failures']] == [auction_id]
    assert result['failures'][0]['reason'] == 'no_economy'
    # 卡没给买家、钱没给卖家、状态标 error，且不会自动重试
    assert store.get_save('buyer')['keys'] == []
    assert fake_economy.balances['seller'] == 0
    assert auction.get(auction_id)['status'] == 'error'
    assert _run(auction.settle(now=T0 + 2 * DAY))['settled'] == 0
    assert auction.get(auction_id)['status'] == 'error'


def test_settle_without_economy_still_returns_unsold_card(no_economy):
    """没人出价的流拍不涉及金币：经济模块没了也照常把卡退回卖家。"""
    _, auction, _, store = _game()
    # 直接建一条"到期且没人出价"的记录（不依赖经济模块上架）
    conn = auction._conn_get()
    conn.execute(
        'INSERT INTO auctions(seller, uid, pack, start_price, top_bid, top_bidder,'
        ' ends_at, status, created_at) VALUES(?,?,?,?,NULL,NULL,?,?,?)',
        ('卖家', 'seller', CARD_KEY, 100, T0 + 60, 'open', T0),
    )
    conn.commit()
    auction_id = int(conn.execute('SELECT MAX(id) FROM auctions').fetchone()[0])
    result = _run(auction.settle(now=T0 + DAY))
    assert [item['id'] for item in result['unsold']] == [auction_id]
    assert store.get_save('seller')['keys'] == [CARD_KEY]
    assert auction.get(auction_id)['status'] == 'unsold'


# ---------------------------------------------------------------------------
# 3. 出价（有经济模块）
# ---------------------------------------------------------------------------


def test_bid_freezes_coins(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    result = _run(auction.bid(None, 'buyer', auction_id, 120, now=T0, appid='appid'))
    assert result['ok'] is True
    assert result['amount'] == 120
    assert result['balance'] == 380                  # 出价即冻结
    assert fake_economy.balances['buyer'] == 380
    assert ('deduct', 'buyer', 120, 'auction_bid') in fake_economy.calls
    row = auction.get(auction_id)
    assert row['top_bid'] == 120
    assert row['top_bidder'] == 'buyer'


def test_bid_must_beat_start_price_and_min_step(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    low = _run(auction.bid(None, 'buyer', auction_id, 99, now=T0, appid='appid'))
    assert low['ok'] is False
    assert low['reason'] == 'low'
    assert low['min_bid'] == 100
    assert _run(auction.bid(None, 'buyer', auction_id, 100, now=T0, appid='appid'))['ok'] is True
    # 第二口至少要 +1
    again = _run(auction.bid(None, 'buyer2', auction_id, 100, now=T0, appid='appid'))
    assert again['reason'] == 'low'
    assert again['min_bid'] == 101
    assert _run(auction.bid(None, 'buyer2', auction_id, 101, now=T0, appid='appid'))['ok'] is True


def test_bid_cannot_buy_own_auction(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    result = _run(auction.bid(None, 'seller', auction_id, 150, now=T0, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'self'
    assert fake_economy.balances['seller'] == 0     # 一分没动


def test_bid_insufficient_coins_is_rejected(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    fake_economy.balances['poor'] = 50
    result = _run(auction.bid(None, 'poor', auction_id, 100, now=T0, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'insufficient'
    assert result['balance'] == 50
    assert result['need'] == 100
    assert fake_economy.balances['poor'] == 50
    assert auction.get(auction_id)['top_bid'] == 0


def test_bid_refunds_previous_bidder(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    assert _run(auction.bid(None, 'a', auction_id, 150, now=T0, appid='appid'))['ok'] is True
    assert fake_economy.balances['a'] == 350
    result = _run(auction.bid(None, 'b', auction_id, 200, now=T0, appid='appid'))
    assert result['ok'] is True
    assert result['previous_bidder'] == 'a'
    assert fake_economy.balances['a'] == 500     # a 的冻结金币已退回
    assert fake_economy.balances['b'] == 300     # b 冻结 200
    assert auction.get(auction_id)['top_bidder'] == 'b'

def test_bid_after_deadline_is_expired(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    late = T0 + 24 * 3600 + 1
    result = _run(auction.bid(None, 'buyer', auction_id, 150, now=late, appid='appid'))
    assert result['ok'] is False
    assert result['reason'] == 'expired'
    assert fake_economy.balances['buyer'] == 500


def test_bid_on_missing_auction(fake_economy):
    _, auction, _, _ = _game()
    result = _run(auction.bid(None, 'buyer', 9999, 100, now=T0))
    assert result['ok'] is False
    assert result['reason'] == 'not-found'


# ---------------------------------------------------------------------------
# 4. 结算（有经济模块）
# ---------------------------------------------------------------------------


def test_settle_gives_card_to_winner_and_coins_to_seller(fake_economy):
    _, auction, _, store = _game()
    auction_id, _ = _open_auction(100)
    assert _run(auction.bid(None, 'buyer', auction_id, 180, now=T0, appid='appid'))['ok'] is True
    # 还没到期：什么都不该发生
    assert _run(auction.settle(now=T0 + 10, appid='appid'))['settled'] == 0
    result = _run(auction.settle(now=T0 + DAY, appid='appid'))
    assert result['settled'] == 1
    assert [item['id'] for item in result['sold']] == [auction_id]
    sold = result['sold'][0]
    assert sold['buyer'] == 'buyer'
    assert sold['seller'] == 'seller'
    assert sold['amount'] == 180
    assert sold['fee'] == 0                     # 默认不收税
    assert sold['payout'] == 180
    assert result['fee_total'] == 0
    # 卡进买家收藏、卖家拿到金币、拍卖结束
    assert store.get_save('buyer')['keys'] == [CARD_KEY]
    assert fake_economy.balances['seller'] == 180
    assert fake_economy.balances['buyer'] == 320      # 出价时已经冻结
    assert auction.get(auction_id)['status'] == 'sold'
    # 再结算一次不会重复发钱/发卡
    assert _run(auction.settle(now=T0 + 2 * DAY, appid='appid'))['settled'] == 0
    assert fake_economy.balances['seller'] == 180
    assert store.get_save('buyer')['keys'] == [CARD_KEY]


def test_settle_applies_fee_rate(fake_economy):
    """``auction.fee_rate = 0.05`` 时抽 5%：300 → 税 15、卖家到账 285。"""
    runtime, auction, _, store = _game()
    assert runtime.set_config('auction.fee_rate', 0.05) is True
    auction_id, _ = _open_auction(100)
    assert _run(auction.bid(None, 'buyer', auction_id, 300, now=T0, appid='appid'))['ok'] is True
    result = _run(auction.settle(now=T0 + DAY, appid='appid'))
    sold = result['sold'][0]
    assert sold['amount'] == 300
    assert sold['fee'] == 15
    assert sold['payout'] == 285
    assert result['fee_total'] == 15
    assert fake_economy.balances['seller'] == 285
    assert store.get_save('buyer')['keys'] == [CARD_KEY]


def test_settle_returns_card_when_no_bid(fake_economy):
    _, auction, _, store = _game()
    auction_id, _ = _open_auction(100)
    result = _run(auction.settle(now=T0 + DAY, appid='appid'))
    assert result['settled'] == 1
    assert result['sold'] == []
    assert [item['id'] for item in result['unsold']] == [auction_id]
    assert auction.get(auction_id)['status'] == 'unsold'
    # 卡退回卖家收藏，谁也不掉钱
    assert store.get_save('seller')['keys'] == [CARD_KEY]
    assert fake_economy.balances['seller'] == 0


def test_settle_respects_ends_at(fake_economy):
    _, auction, _, _ = _game()
    auction_id, _ = _open_auction(100)
    row = auction.get(auction_id)
    assert row['ends_at'] == T0 + 24 * 3600
    assert _run(auction.settle(now=row['ends_at'] - 1))['settled'] == 0   # 差一秒不算到期
    assert _run(auction.settle(now=row['ends_at']))['settled'] == 1


# ---------------------------------------------------------------------------
# 5. 列表口径
# ---------------------------------------------------------------------------


def test_list_open_and_mine(fake_economy):
    _, auction, _, _ = _game()
    first, _save = _open_auction(100)
    second = auction.create({'keys': ['1:0'], 'favorites': []}, '卖家2', 'seller2',
                            '1:0', 50, 1, now=T0)
    assert second['ok'] is True
    open_items = auction.list_open(now=T0)
    assert [item['id'] for item in open_items] == [second['id'], first]   # 先到期在前
    assert [item['id'] for item in auction.mine('seller')] == [first]
    assert [item['id'] for item in auction.mine('seller2')] == [second['id']]
    assert auction.mine('nobody') == []
    # 过期的不会出现在"竞价中"列表里
    assert auction.list_open(now=T0 + 2 * DAY) == []
    # 结算完之后 mine 仍然能看到（带状态）
    _run(auction.settle(now=T0 + DAY, appid='appid'))
    mine = auction.mine('seller')
    assert mine[0]['status'] in ('sold', 'unsold')


def test_stats_counts(fake_economy):
    _, auction, _, _ = _game()
    _open_auction(100)
    stats = auction.stats()
    assert stats['open'] == 1
    assert stats['total'] == 1
    assert stats['min_step'] >= 1
    assert stats['economy'] is True
