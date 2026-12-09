"""管理后台（操作日志 + 撤销分享/拍卖 + 玩家列表）的用例。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_admin.py -q

覆盖：
1. **操作日志**：写入 / 读取 / 按 kind 过滤 / 分页 / 统计 / 类型列表，以及
   "写日志失败绝不影响主流程"；
2. **撤销分享**：未领取（卡退回分享者）、已领取（从领取者收回再退回）、重复撤销
   （``already_revoked`` 且不会凭空多出一张卡）、不存在的码（404）；
3. **撤回拍卖**：有出价（退买家金币 + 卡退回卖家）、无人出价（只退卡）、
   已结算 / 已到期（拒绝）、**没有经济模块**（整体拒绝，卡和钱都不动）、重复撤回
   （不会二次退款）、不存在的 id（404 而不是 500）；
4. **玩家列表**：分页 / 按 ID 搜索 / 掩码显示 / 卡牌详情（稀有度、分数、收藏序号、
   是否收藏、是否在拍卖）与卡牌搜索分页；
5. **权限**：白名单内的 openid → 200，白名单外 → 403 ``forbidden``，没有 token → 401。

经济模块一律用 :class:`FakeEconomy`（monkeypatch 到 ``game.economy.module_object``），
时间全部显式传入，不依赖真实时钟。
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

#: 固定的一张示例卡（伊姆霍特普，月龄 329，tier=3 → SSR）
CARD_KEY = '17252811549:329'
CARD_SERIAL = '0017252811549-0329'

#: 开发者 openid（与 runtime.DEFAULT_CONFIG 的 admin.openids 一致）
DEV_OPENID = '471BF80F2980B9BFD1B9A5E712ECA413'
#: 不在白名单里的普通玩家
OTHER_OPENID = 'someone-else-0001'

#: 时间基准：管理后台的 HTTP 接口（撤回拍卖 / 判断是否到期）用的是**真实时钟**，
#: 所以这里的"现在"必须跟着真实时间走（``auction`` 的纯函数另外显式传 ``now``）。
#: 早期写成 ~2023 的固定值，2026 年跑起来时那场 24 小时的拍卖早就到期了。
T0 = int(time.time())
DAY = 86400


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------


class FakeInsufficientBalance(Exception):
    """假经济模块的"余额不足"（适配层按关键词映射成 InsufficientCoins）。"""


class FakeEconomy:
    """框架 ``modules/economy`` 的最小替身（协程接口）。"""

    def __init__(self, balances=None):
        self.balances = {str(uid): int(value) for uid, value in (balances or {}).items()}
        self.calls: list[tuple] = []

    def default_appid(self):
        return 'test-app'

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
    """装上一个有钱的假经济模块（卖家 / 买家各 500 金币）。"""
    from plugins.bcards100.game import economy

    fake = FakeEconomy({'seller': 500, 'buyer': 500, 'sharer': 500, 'claimer': 500})
    monkeypatch.setattr(economy, 'module_object', lambda: fake)
    return fake


@pytest.fixture()
def no_economy(monkeypatch):
    """明确把经济模块撤掉（模拟"没装 modules/economy"）。"""
    from plugins.bcards100.game import economy

    monkeypatch.setattr(economy, 'module_object', lambda: None)


@pytest.fixture(autouse=True)
def _live_state(tmp_path):
    """每个用例都用干净的库 + 干净的单例连接（conftest 已切数据目录）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import auction, audit, auth, economy, store

    runtime.set_data_dir(str(tmp_path))
    store.close()
    audit.close()
    auction.close()
    auth.close()
    yield tmp_path
    for module in (store, audit, auction, auth):
        try:
            module.close()
        except Exception:
            pass
    runtime.set_data_dir(None)


def _run(coro):
    return asyncio.run(coro)


def _token(openid: str) -> str:
    """给某个 openid 直接签发一个插件登录 token。"""
    from plugins.bcards100.game import auth

    return auth.issue_for(openid)


def _save_with_cards(user_id: str, keys=None, favorites=None) -> dict:
    """写一份"有卡"的存档（正式 schema 的关键字段）。"""
    from plugins.bcards100.game import store

    keys = [CARD_KEY] if keys is None else list(keys)
    return store.put_save(user_id, {
        'keys': keys,
        'favorites': list(favorites if favorites is not None else []),
        'packs': {}, 'level': {'lv': 7, 'charge': 0},
    })


def _admin_app() -> web.Application:
    """把管理后台的路由挂到一个最小 aiohttp 应用上（框架的 auth=True 由面板负责）。"""
    from plugins.bcards100.handlers import web as plugin_web

    app = web.Application()
    for method, path, handler in plugin_web.admin_routes():
        if method == 'OPTIONS':
            continue
        app.router.add_route(method, path, handler)
    return app


def _call(path: str, *, openid=DEV_OPENID, method='GET', body=None, token=None):
    """请求管理后台接口，返回 ``(status, payload)``。"""
    from plugins.bcards100.handlers import web as plugin_web

    async def go():
        async with TestClient(TestServer(_admin_app())) as client:
            headers = {}
            if token is None and openid:
                headers['Authorization'] = f'Bearer {_token(openid)}'
            elif token:
                headers['Authorization'] = f'Bearer {token}'
            if method == 'GET':
                response = await client.get(plugin_web.ADMIN_PREFIX + path, headers=headers)
            else:
                response = await client.post(plugin_web.ADMIN_PREFIX + path,
                                            headers=headers, json=body or {})
            text = await response.text()
            try:
                payload = json.loads(text) if text else {}
            except json.JSONDecodeError:      # pragma: no cover - 不该发生
                payload = {'raw': text}
            return response.status, payload

    return _run(go())


# ===========================================================================
# 1. 操作日志
# ===========================================================================


def test_log_write_and_query(data_dir):
    """写入 → 读回：字段齐全、新的在前、meta 解回对象。"""
    from plugins.bcards100.game import audit

    assert audit.log('draw', actor='u1', target='base:1', detail='抽到 1 张',
                     cards=1, pack='base:1') is True
    assert audit.log('favorite', actor='u1', target=CARD_KEY, favorite=True) is True
    items = audit.query()
    assert [item['kind'] for item in items] == ['favorite', 'draw']   # 新的在前
    newest, oldest = items[0], items[1]
    assert newest['actor'] == 'u1' and newest['target'] == CARD_KEY
    assert newest['meta'] == {'favorite': True}
    assert oldest['meta']['cards'] == 1 and oldest['meta']['pack'] == 'base:1'
    assert oldest['id'] > 0 and oldest['ts'] > 0 and oldest['time']


def test_log_filter_count_and_kinds(data_dir):
    """按 kind / actor 过滤 + count + kinds()。"""
    from plugins.bcards100.game import audit

    for _ in range(3):
        audit.log('draw', actor='u1')
    audit.log('gift', actor='u2')
    assert len(audit.query()) == 4
    assert len(audit.query(kind='draw')) == 3
    assert len(audit.query(actor='u2')) == 1
    assert audit.count() == 4
    assert audit.count(kind='gift') == 1
    assert audit.count(kind='没有这种类型') == 0
    kinds = {item['kind']: item['count'] for item in audit.kinds()}
    assert kinds == {'draw': 3, 'gift': 1}


def test_log_pagination(data_dir):
    """limit / offset 分页（按 id 倒序）。"""
    from plugins.bcards100.game import audit

    for index in range(5):
        audit.log('draw', actor=f'u{index}')
    first = audit.query(limit=2, offset=0)
    second = audit.query(limit=2, offset=2)
    assert [item['actor'] for item in first] == ['u4', 'u3']
    assert [item['actor'] for item in second] == ['u2', 'u1']


def test_log_never_raises_when_storage_fails(data_dir, monkeypatch):
    """打点失败只 warning，绝不把主流程带崩。"""
    from plugins.bcards100.game import audit

    def boom():
        raise RuntimeError('数据库炸了')

    monkeypatch.setattr(audit, '_conn_get', boom)
    assert audit.log('draw', actor='u1') is False      # 不抛异常
    assert audit.query() == []                         # 读也退化成空列表
    assert audit.count() == 0
    assert audit.kinds() == []


def test_audit_module_counts_and_level(data_dir):
    """``card_count`` / ``level_of`` 对两种存档结构都认。"""
    from plugins.bcards100.game import audit

    assert audit.card_count({'keys': [CARD_KEY, CARD_KEY, '1:0']}) == 2
    assert audit.card_count({'cards': {'a': {}, 'b': {}}}) == 2
    assert audit.card_count(None) == 0
    assert audit.level_of({'level': {'lv': 9}}) == 9
    assert audit.level_of({}) == 1
    assert audit.level_of({'level': {'lv': '坏值'}}) == 1


# ===========================================================================
# 2. 撤销分享
# ===========================================================================


def _register_share(code='GIFT-CODE-1', sharer='sharer', claimer='', status='open'):
    """直接在 share_log 里造一条分享记录（sharer 已经把卡送出去了）。"""
    from plugins.bcards100.game import audit

    audit.record_share(code, sharer, CARD_KEY)
    if claimer:
        audit.claim_share(code, claimer)
    if status == 'revoked':       # pragma: no cover - 用不上也要留着方便调试
        audit.revoke_share(code)
    return audit.get_share(code)


def test_revoke_share_unclaimed_returns_card(data_dir):
    """未领取：卡退回原分享者，礼物码标记失效，并记 revoke_share 日志。"""
    from plugins.bcards100.game import audit, store

    _save_with_cards('sharer', keys=[])            # 分享时卡已经被移出去了
    record = _register_share(code='CODE-OPEN')
    assert record['status'] == audit.SHARE_OPEN

    status, payload = _call('/revoke/share', method='POST', body={'code': 'CODE-OPEN'})
    assert status == 200 and payload['ok'] is True
    assert payload['detail']['returned_to_sharer'] is True
    assert store.get_save('sharer')['keys'] == [CARD_KEY]
    assert audit.get_share('CODE-OPEN')['status'] == audit.SHARE_REVOKED

    logs = audit.query(kind='revoke_share')
    assert len(logs) == 1
    meta = logs[0]['meta']
    assert meta['code'] == 'CODE-OPEN'
    assert meta['from'] == 'sharer' and meta['to'] == ''
    assert meta['uid'] == CARD_KEY


def test_revoke_share_claimed_takes_card_back(data_dir):
    """已领取：从领取者收藏里收回，再退回原分享者。"""
    from plugins.bcards100.game import audit, store

    _save_with_cards('sharer', keys=[])
    _save_with_cards('claimer', keys=[CARD_KEY], favorites=[CARD_KEY])
    _register_share(code='CODE-CLAIMED', claimer='claimer')
    assert audit.get_share('CODE-CLAIMED')['status'] == audit.SHARE_CLAIMED

    status, payload = _call('/revoke/share', method='POST', body={'code': 'CODE-CLAIMED'})
    assert status == 200 and payload['ok'] is True
    assert payload['detail']['removed_from_claimer'] is True
    assert store.get_save('claimer')['keys'] == []          # 领取者被收回
    assert store.get_save('claimer')['favorites'] == []     # 收藏夹里的悬空键也清掉
    assert store.get_save('sharer')['keys'] == [CARD_KEY]   # 回到分享者


def test_revoke_share_twice_is_idempotent(data_dir):
    """重复撤销：第二次 already_revoked，且不会凭空多出一张卡。"""
    from plugins.bcards100.game import audit, store

    _save_with_cards('sharer', keys=[])
    _save_with_cards('claimer', keys=[CARD_KEY])
    _register_share(code='CODE-TWICE', claimer='claimer')

    first_status, first = _call('/revoke/share', method='POST', body={'code': 'CODE-TWICE'})
    second_status, second = _call('/revoke/share', method='POST', body={'code': 'CODE-TWICE'})
    assert first_status == 200 and first['ok'] is True
    assert second_status == 409
    assert second['ok'] is False and second['reason'] == 'already_revoked'
    assert store.get_save('sharer')['keys'] == [CARD_KEY]   # 只有一张，没有重复
    assert len(audit.query(kind='revoke_share')) == 1       # 只记一次


def test_revoke_share_unknown_code(data_dir):
    """不存在的礼物码：404 not_found，不报 500。"""
    status, payload = _call('/revoke/share', method='POST', body={'code': 'NO-SUCH-CODE'})
    assert status == 404
    assert payload['ok'] is False and payload['reason'] == 'not_found'


def test_revoke_share_requires_code(data_dir):
    """缺参数：400。"""
    status, payload = _call('/revoke/share', method='POST', body={})
    assert status == 400 and payload['ok'] is False and payload['reason'] == 'invalid'


# ===========================================================================
# 3. 撤回拍卖
# ===========================================================================


def _open_auction(uid='seller', price=100, now=T0, card=CARD_KEY):
    """上一场拍卖（卡从卖家收藏里锁进拍卖行），返回 auction_id。"""
    from plugins.bcards100.game import auction, store

    with store.with_lock(uid):
        save = store.get_save(uid)
        keys = save.get('keys')
        if not isinstance(keys, list):
            keys = save['keys'] = []
        if card not in keys:
            keys.append(card)
        store.put_save(uid, save)
        outcome = auction.create(save, '卖家', uid, card, price, 24, now=now)
        assert outcome['ok'] is True, outcome
        store.put_save(uid, save)
    return outcome['id']


def test_revoke_auction_with_bid_refunds_buyer(fake_economy):
    """有最高出价：退买家金币 + 卡退回卖家，并记 revoke_auction 日志。"""
    from plugins.bcards100.game import audit, auction, store

    _save_with_cards('seller', keys=[])
    _save_with_cards('buyer', keys=[])
    auction_id = _open_auction()
    assert _run(auction.bid(None, 'buyer', auction_id, 150, now=T0))['ok'] is True
    assert fake_economy.balances['buyer'] == 350          # 出价时冻结了 150

    status, payload = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert status == 200 and payload['ok'] is True
    assert payload['detail']['refund'] == 150
    assert fake_economy.balances['buyer'] == 500           # 钱退回来了
    assert store.get_save('seller')['keys'] == [CARD_KEY]   # 卡退回卖家
    assert auction.get(auction_id)['status'] == 'revoked'
    assert store.get_save('buyer')['keys'] == []           # 买家没拿到卡

    logs = audit.query(kind='revoke_auction')
    assert len(logs) == 1 and logs[0]['target'] == str(auction_id)
    assert logs[0]['meta']['refund'] == 150
    assert logs[0]['meta']['card'] == CARD_KEY


def test_revoke_auction_without_bid_only_returns_card(fake_economy):
    """没人出价：不涉及金币，只把卡退回卖家。"""
    from plugins.bcards100.game import auction, store

    _save_with_cards('seller', keys=[])
    auction_id = _open_auction()
    before = dict(fake_economy.balances)

    status, payload = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert status == 200 and payload['ok'] is True
    assert payload['detail']['refund'] == 0
    assert fake_economy.balances == before                  # 一分钱都没动
    assert store.get_save('seller')['keys'] == [CARD_KEY]
    assert auction.get(auction_id)['status'] == 'revoked'


def test_revoke_auction_settled_is_rejected(fake_economy):
    """已结算（成交/流拍）的场次拒绝撤回，卡和钱都不动。"""
    from plugins.bcards100.game import auction

    _save_with_cards('seller', keys=[])
    auction_id = _open_auction()
    _run(auction.bid(None, 'buyer', auction_id, 150, now=T0))
    result = _run(auction.settle(now=T0 + DAY))             # 正常结算掉
    assert result['settled'] == 1
    balance_after_settle = fake_economy.balances['seller']

    status, payload = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert status == 409
    assert payload['ok'] is False and payload['reason'] == 'already_settled'
    assert fake_economy.balances['seller'] == balance_after_settle
    assert auction.get(auction_id)['status'] == 'sold'


def test_revoke_auction_without_economy_is_rejected(no_economy):
    """有出价但没有经济模块：整体拒绝（no_economy），卡和钱都不动。"""
    from plugins.bcards100.game import auction, store

    _save_with_cards('seller', keys=[])
    _save_with_cards('buyer', keys=[])
    # 没有经济模块时拍卖根本不能上架，所以直接往表里塞一条"有出价"的场次
    conn = auction._conn_get()
    conn.execute(
        'INSERT INTO auctions(seller, uid, pack, start_price, top_bid, top_bidder,'
        ' ends_at, status, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)',
        ('卖家', 'seller', CARD_KEY, 100, 150, 'buyer', T0 + DAY, 'open', T0),
    )
    conn.commit()
    auction_id = conn.execute('SELECT MAX(id) FROM auctions').fetchone()[0]

    status, payload = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert status == 409
    assert payload['ok'] is False and payload['reason'] == 'no_economy'
    assert auction.get(auction_id)['status'] == 'open'          # 状态没动
    assert store.get_save('seller')['keys'] == []               # 卡没退
    assert store.get_save('buyer')['keys'] == []                # 也没给买家


def test_revoke_auction_missing_id_is_404(fake_economy):
    """不存在的拍卖 id：404 not_found（不是 500）。"""
    status, payload = _call('/revoke/auction', method='POST', body={'id': 9999})
    assert status == 404
    assert payload['ok'] is False and payload['reason'] == 'not_found'

    status, payload = _call('/revoke/auction', method='POST', body={'id': 'abc'})
    assert status == 400 and payload['reason'] == 'invalid'


def test_revoke_auction_twice_does_not_refund_twice(fake_economy):
    """重复撤回：第二次 already_settled，不会二次退款。"""
    from plugins.bcards100.game import auction

    _save_with_cards('seller', keys=[])
    _save_with_cards('buyer', keys=[])
    auction_id = _open_auction()
    _run(auction.bid(None, 'buyer', auction_id, 150, now=T0))

    first_status, _ = _call('/revoke/auction', method='POST', body={'id': auction_id})
    snapshot = dict(fake_economy.balances)
    second_status, second = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert first_status == 200
    assert second_status == 409 and second['reason'] == 'already_settled'
    assert fake_economy.balances == snapshot               # 没有再退一次


def test_revoke_auction_expired_is_rejected(fake_economy):
    """已经到期、等后台结算的场次：拒绝撤回（避免和结算任务抢同一场）。"""
    from plugins.bcards100.game import audit

    _save_with_cards('seller', keys=[])
    auction_id = _open_auction(now=T0 - 2 * DAY)           # 早已过期
    status, payload = _call('/revoke/auction', method='POST', body={'id': auction_id})
    assert status == 409
    assert payload['ok'] is False and payload['reason'] == 'already_settled'
    assert audit.query(kind='revoke_auction') == []        # 没有搬卡也没有退钱


# ===========================================================================
# 4. 玩家列表 / 卡牌列表
# ===========================================================================


def _seed_players(count: int = 25) -> None:
    """造 ``count`` 个玩家（每个 1~2 张卡）。"""
    for index in range(count):
        keys = [CARD_KEY] if index % 2 else [CARD_KEY, '1:0']
        _save_with_cards(f'player{index:03d}', keys=keys)


def test_players_pagination(data_dir):
    """玩家列表分页：总数、页数、每页条数都对。"""
    _seed_players(25)
    status, payload = _call('/players?page=0&size=10')
    assert status == 200 and payload['ok'] is True
    assert payload['total'] == 25
    assert payload['pages'] == 3
    assert len(payload['items']) == 10

    status, page3 = _call('/players?page=2&size=10')
    assert status == 200 and len(page3['items']) == 5


def test_players_search(data_dir):
    """按玩家 ID 子串搜索。"""
    _seed_players(12)
    status, payload = _call('/players?q=player00')
    assert status == 200
    assert payload['total'] == 10                      # player000 ~ player009
    assert all('player00' in item['user_id'] for item in payload['items'])

    status, empty = _call('/players?q=根本没有这个人')
    assert status == 200 and empty['total'] == 0 and empty['items'] == []


def test_players_uid_is_masked(data_dir):
    """列表里的用户 ID 是掩码（不是完整 openid）。"""
    from plugins.bcards100.game import audit

    _save_with_cards('4711ABCDEFGHIJKLMNOP')
    status, payload = _call('/players')
    assert status == 200
    item = payload['items'][0]
    assert item['uid_masked'] == audit.mask_uid('4711ABCDEFGHIJKLMNOP')
    assert '****' in item['uid_masked']
    assert item['uid_masked'] != item['user_id']
    assert item['cards'] == 1
    assert item['level'] == 7


def test_player_cards_detail(data_dir):
    """单个玩家的卡牌列表：名字 / 稀有度 / 分数 / 收藏序号 / 是否收藏。"""
    from plugins.bcards100.game import store

    store.put_save('u-detail', {'keys': [CARD_KEY, '1:0'], 'favorites': [CARD_KEY],
                                'level': {'lv': 3, 'charge': 0}, 'packs': {}})
    status, payload = _call('/player?id=u-detail')
    assert status == 200 and payload['ok'] is True
    assert payload['total'] == 2
    first = payload['items'][0]
    assert first['key'] == CARD_KEY
    assert first['name'] == '伊姆霍特普'
    assert first['serial'] == CARD_SERIAL
    assert first['rarity'] == 'SSR' and first['tier'] == 3
    assert first['score'] > 0
    assert first['collect_index'] == 1
    assert first['favorite'] is True
    assert first['auctioning'] is False
    assert payload['user']['uid_masked'].endswith('tail') or '****' in payload['user']['uid_masked']
    assert payload['user']['cards'] == 2 and payload['user']['level'] == 3


def test_player_cards_search_and_pagination(data_dir):
    """玩家卡牌列表支持按名字/编号搜索 + 分页。"""
    from plugins.bcards100.game import store

    store.put_save('u-many', {'keys': [CARD_KEY, '1:0', '2:0'], 'packs': {},
                              'level': {'lv': 1, 'charge': 0}})
    status, first = _call('/player?id=u-many&size=2&page=0')
    assert status == 200 and first['total'] == 3 and first['pages'] == 2
    assert len(first['items']) == 2

    status, second = _call('/player?id=u-many&size=2&page=1')
    assert status == 200 and len(second['items']) == 1

    status, by_name = _call('/player?id=u-many&q=伊姆霍特普')
    assert status == 200 and by_name['total'] == 1
    assert by_name['items'][0]['key'] == CARD_KEY

    status, by_serial = _call('/player?id=u-many&q=0329')
    assert status == 200 and by_serial['total'] == 1
    assert by_serial['items'][0]['key'] == CARD_KEY

    status, none = _call('/player?id=u-many&q=没有这张卡')
    assert status == 200 and none['total'] == 0


def test_player_cards_marks_auction(fake_economy):
    """在拍的卡会被标成 ``auctioning=True`` 并带上拍卖 id。"""
    from plugins.bcards100.game import store

    _save_with_cards('seller', keys=[])
    auction_id = _open_auction()
    store.put_save('seller', {'keys': [], 'packs': {}, 'level': {'lv': 1}})
    # 拍卖锁在表里（存档 mirror 可以不依赖）
    status, payload = _call('/player?id=seller')
    assert status == 200

    # 把卡放回存档模拟"存档还留着镜像"的异常情况，卡仍应被标成在拍
    store.put_save('seller', {'keys': [CARD_KEY], 'packs': {}, 'level': {'lv': 1}})
    status, payload = _call('/player?id=seller')
    item = payload['items'][0]
    assert item['auctioning'] is True
    assert item['auction_id'] == auction_id


def test_player_unknown_user_404(data_dir):
    """不存在的玩家：404，不报 500。"""
    status, payload = _call('/player?id=没有这个人')
    assert status == 404 and payload['ok'] is False


# ===========================================================================
# 5. 日志 / 分享 / 拍卖 列表接口
# ===========================================================================


def test_logs_endpoint_filters_and_pages(data_dir):
    """``GET /admin/logs``：kind 过滤 + 分页 + kinds 下拉数据。"""
    from plugins.bcards100.game import audit

    for _ in range(5):
        audit.log('draw', actor='u1')
    audit.log('gift', actor='u1')

    status, payload = _call('/logs?page=0&size=4')
    assert status == 200 and payload['total'] == 6 and payload['pages'] == 2
    assert len(payload['items']) == 4
    kinds = {item['kind'] for item in payload['kinds']}
    assert kinds == {'draw', 'gift'}

    status, only_gift = _call('/logs?kind=gift')
    assert status == 200 and only_gift['total'] == 1
    assert only_gift['items'][0]['kind'] == 'gift'

    status, kinds_only = _call('/kinds')
    assert status == 200 and {item['kind'] for item in kinds_only['items']} == {'draw', 'gift'}


def test_shares_endpoint_lists_status(data_dir):
    """``GET /admin/shares``：状态文案、卡面名字、可撤销标记。"""
    from plugins.bcards100.game import audit

    audit.record_share('CODE-A', 'sharer', CARD_KEY)
    audit.record_share('CODE-B', 'sharer', CARD_KEY)
    audit.claim_share('CODE-B', 'claimer')
    audit.record_share('CODE-C', 'sharer', CARD_KEY)
    audit.revoke_share('CODE-C')

    status, payload = _call('/shares')
    assert status == 200 and payload['total'] == 3
    by_code = {item['code']: item for item in payload['items']}
    assert by_code['CODE-A']['status_text'] == '待领取'
    assert by_code['CODE-B']['status_text'] == '已领取'
    assert by_code['CODE-B']['claimer_masked']
    assert by_code['CODE-C']['status_text'] == '已撤销'
    assert by_code['CODE-A']['revocable'] is True
    assert by_code['CODE-C']['revocable'] is False
    assert by_code['CODE-A']['name'] == '伊姆霍特普'

    status, filtered = _call('/shares?status=claimed')
    assert status == 200 and filtered['total'] == 1
    assert filtered['items'][0]['code'] == 'CODE-B'


def test_auctions_endpoint_lists_status(fake_economy):
    """``GET /admin/auctions``：列表 + 状态文案 + 不可撤回标记。"""
    from plugins.bcards100.game import auction

    _save_with_cards('seller', keys=[])
    open_id = _open_auction()
    _save_with_cards('seller2', keys=[])
    sold_id = _open_auction(uid='seller2', now=T0 - 2 * DAY)
    _run(auction.settle(now=T0))

    status, payload = _call('/auctions')
    assert status == 200 and payload['total'] >= 2
    by_id = {item['id']: item for item in payload['items']}
    assert by_id[open_id]['status_text'] == '进行中'
    assert by_id[open_id]['revocable'] is True
    assert by_id[sold_id]['status_text'] == '流拍'
    assert by_id[sold_id]['revocable'] is False

    status, only_open = _call('/auctions?status=open')
    assert status == 200
    assert [item['id'] for item in only_open['items']] == [open_id]


# ===========================================================================
# 6. 权限（面板登录态 + admin.openids 白名单）
# ===========================================================================


def test_admin_page_registered(data_dir):
    """管理页注册成功，HTML 里带"无权访问"提示（403 时整页显示）。"""
    from core.plugin.web_pages import get_page_html, get_pages
    from plugins.bcards100.handlers import web as plugin_web

    plugin_web.register()
    try:
        keys = [page['key'] for page in get_pages()]
        assert plugin_web.ADMIN_PAGE_KEY == 'bcards100-admin'
        assert plugin_web.ADMIN_PAGE_KEY in keys
        page = next(item for item in get_pages() if item['key'] == plugin_web.ADMIN_PAGE_KEY)
        assert page['label'] == '1000亿分之一 · 管理'
        assert page['icon'] == 'shield'
        html = get_page_html(plugin_web.ADMIN_PAGE_KEY)
        assert '无权访问：仅开发者可用' in html
        assert '/api/ext/bcards100/admin' in html
        # 三个 Tab 都在
        assert '分享 &amp; 拍卖' in html
    finally:
        plugin_web.unregister()
    assert plugin_web.ADMIN_PAGE_KEY not in [item['key'] for item in get_pages()]


def test_admin_whitelisted_openid_is_allowed(data_dir):
    """白名单内的 openid：whoami / players / logs 全部 200。"""
    status, payload = _call('/whoami')
    assert status == 200 and payload['ok'] is True
    assert payload['admin'] is True
    assert payload['openid'] != DEV_OPENID          # 下发的是掩码
    assert payload['user_id'] == DEV_OPENID

    assert _call('/players')[0] == 200
    assert _call('/logs')[0] == 200
    assert _call('/kinds')[0] == 200


def test_admin_foreign_openid_is_forbidden(data_dir):
    """白名单外的 openid：403 + reason='forbidden'（所有管理接口一致）。"""
    for path in ('/whoami', '/players', '/player?id=x', '/logs', '/kinds', '/shares',
                 '/auctions'):
        status, payload = _call(path, openid=OTHER_OPENID)
        assert status == 403, path
        assert payload['ok'] is False and payload['reason'] == 'forbidden', path
        assert '无权访问' in payload['error']

    status, payload = _call('/revoke/share', method='POST', openid=OTHER_OPENID,
                            body={'code': 'X'})
    assert status == 403 and payload['reason'] == 'forbidden'


def test_admin_empty_allowlist_blocks_everyone(data_dir):
    """``admin.openids`` 空列表 = 谁都不能用（配置说了算，不兜底）。"""
    from plugins.bcards100 import runtime

    assert runtime.set_config('admin.openids', []) is True
    status, payload = _call('/whoami')
    assert status == 403 and payload['reason'] == 'forbidden'


def test_admin_without_token_is_unauthorized(data_dir):
    """没有登录 token：401（页面据此提示重新 /登录）。"""
    status, payload = _call('/whoami', openid=None)
    assert status == 401
    assert payload['ok'] is False


def test_admin_denied_is_logged(data_dir):
    """越权访问会留一条 admin_denied 日志（便于排查）。"""
    from plugins.bcards100.game import audit

    _call('/whoami', openid=OTHER_OPENID)
    logs = audit.query(kind='admin_denied')
    assert len(logs) == 1
    assert logs[0]['actor'] == audit.mask_uid(OTHER_OPENID)
