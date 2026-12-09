"""分享 = 转移（送出）：分享后**分享者会失去这张卡**。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_share_transfer.py -q

覆盖：

1. 分享后 ``save['keys']`` 不再含该卡，其它卡不受影响；
2. ``cardWishes`` / ``favorites`` / ``nameOverrides`` / ``pastLives`` 同步清理；
3. 正在拍卖的卡不能分享（``reason='auctioning'``）；
4. 领取方 ``claim_gift`` 之后卡进对方收藏（``keys`` +1）；
5. 同一个码不能领两次；
6. 不存在的卡 / 非法编号 → 明确错误；外加"落库失败必须回滚"。

关于夹具：``tests/conftest.py`` 的 autouse 夹具会在每个用例前把
``plugins.bcards100.*`` 从 ``sys.modules`` 里删掉，所以 ``runtime.set_data_dir``
必须等**重新 import 之后**再设 —— 这就是下面 ``live`` 夹具存在的理由
（与 ``test_features.py`` 的 ``live_dir`` 同一套做法）。
"""

from __future__ import annotations

import time

import pytest

#: 固定的一张示例卡（伊姆霍特普，月龄 329）
CARD_KEY = '17252811549:329'
CARD_SERIAL = '0017252811549-0329'
#: 第二张卡（用来验证"其它卡不受影响"）
OTHER_KEY = '1:0'
OTHER_SERIAL = '0000000001-0000'

SENDER = 'share-sender'
RECEIVER = 'share-receiver'


@pytest.fixture()
def live(tmp_path):
    """临时数据目录（必须在模块缓存被清掉、重新 import 之后设置）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import store

    runtime.set_data_dir(str(tmp_path))
    store.close()
    yield tmp_path
    store.close()
    runtime.set_data_dir(None)


def _api():
    from plugins.bcards100.game import api

    return api


def _store():
    from plugins.bcards100.game import store

    return store


def _prepare(uid: str, *keys: str, **extra) -> dict:
    """写一份"只拥有这几张卡"的存档（附属表由 ``extra`` 指定）。"""
    store = _store()
    save = store.get_save(uid)
    save['keys'] = list(keys)
    save.update(extra)
    return store.put_save(uid, save)


def _keys(uid: str) -> list[str]:
    return list(_store().get_save(uid).get('keys') or [])


def _open_auction(uid: str, key: str) -> int:
    """往 ``auctions`` 表里塞一条 open 记录（拍卖模块不在可改范围，用它的连接直插）。"""
    from plugins.bcards100.game import auction

    conn = auction._conn_get()
    now = int(time.time())
    cursor = conn.execute(
        'INSERT INTO auctions(seller, uid, pack, start_price, top_bid, top_bidder,'
        ' ends_at, status, created_at) VALUES(?,?,?,?,?,?,?,?,?)',
        (uid, uid, key, 10, None, '', now + 3600, 'open', now),
    )
    conn.commit()
    return int(cursor.lastrowid)


# ---------------------------------------------------------------------------
# 1. 分享后分享者失去这张卡
# ---------------------------------------------------------------------------


def test_share_removes_card_from_sender(live):
    api = _api()
    _prepare(SENDER, CARD_KEY, OTHER_KEY)
    result = api.share_card(SENDER, CARD_SERIAL)

    assert result['ok'], result
    assert result['reason'] is None
    assert result['code'], '应该同时拿到礼物码'
    assert result['key'] == CARD_KEY
    # 存档（真库，不是内存副本）里已经没有这张卡，另一张还在
    keys = _keys(SENDER)
    assert CARD_KEY not in keys
    assert OTHER_KEY in keys
    assert result['total'] == len(keys) == 1
    # 分享出去的卡面信息仍然返回给 handler 出图用
    assert result['person']['id'] == 17252811549


def test_share_accepts_id_age_and_serial_form(live):
    api = _api()
    _prepare(SENDER, CARD_KEY, OTHER_KEY)
    # id:age 写法
    assert api.share_card(SENDER, CARD_KEY)['ok'] is True
    assert CARD_KEY not in _keys(SENDER)
    # 顺带确认"再分享一次同一张卡"会明确报错而不是重复移除
    again = api.share_card(SENDER, CARD_SERIAL)
    assert again['ok'] is False
    assert again['reason'] == 'not_owned'


# ---------------------------------------------------------------------------
# 2. 附属记录同步清理
# ---------------------------------------------------------------------------


def test_share_cleans_wishes_favorites_names_and_past_lives(live):
    api = _api()
    _prepare(SENDER, CARD_KEY, OTHER_KEY,
             favorites=[CARD_KEY, OTHER_KEY],
             cardWishes={CARD_KEY: 1, OTHER_KEY: 2},
             nameOverrides={CARD_KEY: '张三', OTHER_KEY: '李四'},
             pastLives={CARD_KEY: '小明', OTHER_KEY: '小红'})

    assert api.share_card(SENDER, CARD_SERIAL)['ok'] is True

    save = _store().get_save(SENDER)
    # 分享出去的那张：连同愿望/改名/收藏/前世一起没了
    assert CARD_KEY not in save['keys']
    assert CARD_KEY not in save['cardWishes']
    assert CARD_KEY not in save['nameOverrides']
    assert CARD_KEY not in save['pastLives']
    assert CARD_KEY not in save['favorites']
    # 另一张卡的记录一个都不能少
    assert save['cardWishes'].get(OTHER_KEY) == 2
    assert save['nameOverrides'].get(OTHER_KEY) == '李四'
    assert save['pastLives'].get(OTHER_KEY) == '小红'
    assert save['favorites'] == [OTHER_KEY]


def test_remove_card_restore_roundtrip(live):
    """``collection.remove_card`` / ``restore_card`` 本身是可回滚的一对。"""
    from plugins.bcards100.game import collection

    save = {'keys': [OTHER_KEY, CARD_KEY, CARD_KEY], 'favorites': [CARD_KEY, OTHER_KEY],
            'cardWishes': {CARD_KEY: 3}, 'nameOverrides': {CARD_KEY: '张三'},
            'pastLives': {CARD_KEY: '小明'}}
    undo = collection.remove_card(save, CARD_KEY)
    assert undo is not None
    assert save['keys'] == [OTHER_KEY]
    assert save['favorites'] == [OTHER_KEY]
    assert save['cardWishes'] == {} and save['nameOverrides'] == {} and save['pastLives'] == {}

    assert collection.restore_card(save, undo) is True
    assert save['keys'] == [OTHER_KEY, CARD_KEY, CARD_KEY]
    assert save['favorites'] == [CARD_KEY, OTHER_KEY]
    assert save['cardWishes'] == {CARD_KEY: 3}
    assert save['nameOverrides'] == {CARD_KEY: '张三'}
    assert save['pastLives'] == {CARD_KEY: '小明'}
    # 不在存档里的卡：什么都不动
    assert collection.remove_card(save, '9:9') is None


# ---------------------------------------------------------------------------
# 3. 拍卖中的卡不能分享
# ---------------------------------------------------------------------------


def test_auctioning_card_cannot_be_shared(live):
    api = _api()
    _prepare(SENDER, CARD_KEY, OTHER_KEY)
    auction_id = _open_auction(SENDER, CARD_KEY)

    result = api.share_card(SENDER, CARD_SERIAL)
    assert result['ok'] is False
    assert result['reason'] == 'auctioning'
    assert result['auction'] is not None
    assert int(result['auction'].get('id') or 0) == auction_id
    assert not result['code'], '拒绝分享时不能给出可用的礼物码'
    # 卡还在原处
    assert CARD_KEY in _keys(SENDER)


def test_other_users_auction_does_not_block_share(live):
    """卡键全局相同，但别人的拍卖不能算到我头上。"""
    api = _api()
    _prepare(SENDER, CARD_KEY)
    _open_auction('someone-else', CARD_KEY)

    result = api.share_card(SENDER, CARD_SERIAL)
    assert result['ok'] is True, result
    assert CARD_KEY not in _keys(SENDER)


# ---------------------------------------------------------------------------
# 4/5. 领取方：卡进收藏；同一个码不能领两次
# ---------------------------------------------------------------------------


def test_receiver_claims_card_after_transfer(live):
    api = _api()
    _prepare(SENDER, CARD_KEY)
    shared = api.share_card(SENDER, CARD_SERIAL)
    assert shared['ok'], shared
    code = shared['code']

    before = _keys(RECEIVER)
    claim = api.claim_gift(RECEIVER, code)
    assert claim['ok'], claim
    assert claim['added'] is True
    after = _keys(RECEIVER)
    assert len(after) == len(before) + 1
    assert CARD_KEY in after
    # 分享者那边仍然是空的（卡只在一个人手上）
    assert CARD_KEY not in _keys(SENDER)


def test_same_code_cannot_be_claimed_twice(live):
    api = _api()
    _prepare(SENDER, CARD_KEY)
    code = api.share_card(SENDER, CARD_SERIAL)['code']
    assert api.claim_gift(RECEIVER, code)['ok'] is True

    again = api.claim_gift(RECEIVER, code)
    assert again['ok'] is False
    assert again['reason'] == 'owned'
    assert _keys(RECEIVER).count(CARD_KEY) == 1


# ---------------------------------------------------------------------------
# 6. 明确错误 + 回滚
# ---------------------------------------------------------------------------


def test_share_rejects_invalid_and_not_owned(live):
    api = _api()
    _prepare(SENDER, CARD_KEY)

    invalid = api.share_card(SENDER, '这不是编号')
    assert invalid['ok'] is False
    assert invalid['reason'] == 'invalid'
    assert not invalid['code']

    # 编号合法但不在自己图鉴里 → not_owned，且不会凭空生成码
    not_owned = api.share_card(SENDER, OTHER_SERIAL)
    assert not_owned['ok'] is False
    assert not_owned['reason'] == 'not_owned'
    assert not not_owned['code']

    assert _keys(SENDER) == [CARD_KEY]


def test_share_rolls_back_when_save_fails(live, monkeypatch):
    """移除成功但落库失败 → 必须把卡放回去，并返回错误。"""
    api = _api()
    store = _store()
    _prepare(SENDER, CARD_KEY)

    real_put = store.put_save
    calls = {'n': 0}

    def flaky_put(uid, data):
        calls['n'] += 1
        if calls['n'] == 1:
            raise RuntimeError('磁盘写满（测试注入）')
        return real_put(uid, data)

    monkeypatch.setattr(store, 'put_save', flaky_put)
    result = api.share_card(SENDER, CARD_SERIAL)
    monkeypatch.undo()

    assert result['ok'] is False
    assert result['reason'] == 'store'
    assert not result['code']
    assert calls['n'] >= 2, '回滚时应该再写一次存档'
    # 卡回到图鉴里
    assert CARD_KEY in _keys(SENDER)


def test_share_code_keeps_string_interface(live):
    """``share_code()`` 是旧调用方式，仍然返回码字符串，但同样是"送出"。"""
    api = _api()
    _prepare(SENDER, OTHER_KEY)
    code = api.share_code(SENDER, OTHER_SERIAL)
    assert isinstance(code, str) and len(code.replace('-', '')) == 25
    assert OTHER_KEY not in _keys(SENDER)
    # 认不出的编号：空串
    assert api.share_code(SENDER, '这不是编号') == ''
