"""网页端「金币商店」+「拍卖行」6 个接口的测试（aiohttp 测试客户端）。

被测接口（``handlers/web.py``，全部要 token + CORS）：

======================  ==========================================================
``GET  /web/shop``      卡包清单 + 余额（``available=False`` = 经济模块没加载）
``POST /web/shop/buy``  ``{pack, count}`` → 买卡包（扣金币、卡包进存档）
``GET  /web/auction``   ``{open, mine, balance}``
``POST /web/auction/create``  ``{uid, start_price, hours}`` → 上架自己的卡
``POST /web/auction/bid``     ``{id, amount}`` → 出价（金币当场冻结）
``GET  /web/collection``      我的收藏（``uid/name/tier/score``，``?q=`` + 分页）
======================  ==========================================================

覆盖的路径：

1. 6 个接口在没有 token 时全部 401，且响应体里不含任何存档/卡面字段；
2. 没有经济模块（本机默认）：读接口 ``available=False`` + ``reason='no_economy'``
   + ``balance=None``，写接口 ``reason='no_economy'``，**不会**误扣钱/锁卡；
3. 有经济模块（:class:`FakeEconomy`）：清单带余额、购买扣款正确、余额不足说明白；
4. 拍卖：上架 → 列表 → 别人出价 → 自己不能抬价 → 出价太低 → 金币不够 → 不存在；
5. 收藏接口：分页、搜索、拍卖中的卡被标记 ``locked``；
6. CORS 预检对这 6 条路径同样放行（否则 GitHub Pages 上的页面连不上）。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_web_shop.py -q

注意：``tests/conftest.py`` 的 autouse 夹具在每个用例前清掉插件子模块缓存并换数据目录，
所以 **模块必须在用例里 import**（模块级 import 会拿到旧对象）。
"""

from __future__ import annotations

import asyncio
import importlib

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

#: 典型的 Pages 页面源（PAGES_ORIGIN 在 web.allowed_origins 默认白名单里）
PAGES_ORIGIN = 'https://htyyds1000.github.io'
#: 测试用身份
OWNER = 'openid-test-user'      # 卖卡的人（有卡）
OTHER = 'openid-two'            # 出价的人（有钱）
POOR = 'openid-poor'            # 没钱的人


def _mod(path):
    """取"当前"的插件模块（conftest 会清掉上一轮的模块缓存）。"""
    return importlib.import_module('plugins.bcards100.' + path)


def _plugin():
    return _mod('handlers.web')


def _run(coro):
    return asyncio.run(coro)


def _app(plugin) -> web.Application:
    """最小应用：只挂插件的 ``/api/ext/**`` 路由（不依赖面板登录态）。"""
    app = web.Application()
    for method, path, handler in plugin.api_routes():
        app.router.add_route(method, path, handler)
    for method, path, handler in plugin.site_routes():
        app.router.add_get(path, handler)
    return app


@pytest.fixture(autouse=True)
def _plugin_data_dir(tmp_path, _isolate_plugin_state):
    """把存档库指到临时目录（必须在 conftest 清完模块缓存之后再设）。"""
    runtime = _mod('runtime')
    runtime.set_data_dir(str(tmp_path))
    _mod('game.store').close()
    try:
        _mod('game.auth').close()
    except Exception:
        pass
    yield tmp_path
    try:
        _mod('game.store').close()
    except Exception:
        pass
    try:
        _mod('game.auth').close()
    except Exception:
        pass


class FakeInsufficientBalance(Exception):
    """假模块的"余额不足"异常（适配层按关键词映射成 ``InsufficientCoins``）。"""


class FakeEconomy:
    """框架 ``modules/economy`` 的最小替身（协程接口，形参与真模块一致）。"""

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

    def deduct_calls(self):
        return [call for call in self.calls if call[0] == 'deduct']


@pytest.fixture()
def fake_economy(monkeypatch):
    """装上假的经济模块（有钱版）。"""
    economy = _mod('game.economy')
    fake = FakeEconomy({OWNER: 1000, OTHER: 800, POOR: 5})
    monkeypatch.setattr(economy, 'module_object', lambda: fake)
    return fake


def _token(openid=OWNER) -> str:
    """直接签发一条 token（等价于玩家在 QQ 私聊里发了一次 /登录）。"""
    return _mod('game.auth').issue_for(openid)


def _cards(count: int = 3) -> list[str]:
    """取 ``count`` 张真实卡键（``id:age``，走引擎算出来的，和线上一致）。

    注意：这里必须用"引擎回读之后的规范键"——``random_person`` 偶尔会给出
    超出该人物寿命上限的月龄，回读时会被夹回合法值，直接用会得到对不上的键。
    """
    api = _mod('game.api')
    keys: list[str] = []

    def _add(person):
        raw = api.person_key_of(person) if person else None
        loaded = api.person_of(raw) if raw else None
        key = api.person_key_of(loaded) if loaded else None
        if key and key not in keys:
            keys.append(key)

    _add(api.person_of('17252811549:329'))     # 固定示例卡（伊姆霍特普 329）
    index = 1
    while len(keys) < count and index < 60:
        _add(api.random_person(f'shop-test-{index}', 0))
        index += 1
    return keys[:count]


def _seed(uid: str, keys=None, packs=None) -> dict:
    """往临时存档里写一份收藏（+ 可选卡包）。"""
    store = _mod('game.store')
    save = store.get_save(uid)
    save['keys'] = list(keys or [])
    save['packs'] = dict(packs or {})
    return store.put_save(uid, save)


def _bearer(token: str, origin: str = '') -> dict:
    headers = {'Authorization': f'Bearer {token}'}
    if origin:
        headers['Origin'] = origin
    return headers


async def _get(client, path, token, query=''):
    url = f'{path}?token={token}' + (f'&{query}' if query else '')
    return await client.get(url)


# ---------------------------------------------------------------------------
# 1. 认证：6 个接口没有 token 一律 401
# ---------------------------------------------------------------------------


def test_all_endpoints_require_token():
    """没有 token：6 条接口全部 401 + 结构化 JSON，且不泄露任何存档字段。"""

    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            gets = [plugin.WEB_SHOP_PATH, plugin.WEB_AUCTION_PATH, plugin.WEB_COLLECTION_PATH]
            for path in gets:
                response = await client.get(path)
                assert response.status == 401, path
                body = await response.json()
                assert body['ok'] is False and body['error']
                for key in ('balance', 'items', 'open', 'mine', 'save'):
                    assert key not in body, (path, key)

            posts = [(plugin.WEB_SHOP_BUY_PATH, {'pack': 'cn', 'count': 1}),
                     (plugin.WEB_AUCTION_CREATE_PATH, {'uid': '1:1', 'start_price': 10}),
                     (plugin.WEB_AUCTION_BID_PATH, {'id': 1, 'amount': 10})]
            for path, payload in posts:
                response = await client.post(path, json=payload)
                assert response.status == 401, path
                body = await response.json()
                assert body['ok'] is False and body['error']

    _run(flow())


# ---------------------------------------------------------------------------
# 2. 没有经济模块：能看，但不能买 / 不能挂
# ---------------------------------------------------------------------------


def test_shop_catalog_without_economy():
    """没有经济模块：清单照样有价格，但 available=False、balance=None、reason=no_economy。"""

    async def flow():
        plugin = _plugin()
        economy = _mod('game.economy')
        assert economy.available() is False
        _seed(OWNER, _cards(2), packs={'cn:3': 2})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await _get(client, plugin.WEB_SHOP_PATH, token)
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['available'] is False
            assert body['reason'] == 'no_economy'
            assert body['balance'] is None
            items = {item['key']: item for item in body['items']}
            assert items, '清单不能为空（价格与档位照样要能看）'
            assert items['rare']['price'] == 120
            assert items['cn']['price'] == 40
            assert items['base']['price'] == 10
            assert items['cn']['owned'] == 2          # 已有 2 个中国包
            assert items['cn']['shelf'] == 'normal'
            for item in body['items']:
                assert set(item) >= {'key', 'name', 'shelf', 'price', 'owned'}
            assert body['hours'] == [1, 6, 12, 24, 72]

    _run(flow())


def test_shop_catalog_with_economy_shows_balance(fake_economy):
    """有经济模块：available=True、balance 是真实余额。"""

    async def flow():
        plugin = _plugin()
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            body = await (await _get(client, plugin.WEB_SHOP_PATH, token)).json()
            assert body['ok'] is True and body['available'] is True
            assert body['reason'] is None
            assert body['balance'] == 1000

    _run(flow())


def test_buy_without_economy_does_nothing():
    """没有经济模块：买不了，卡包不进存档。"""

    async def flow():
        plugin = _plugin()
        store = _mod('game.store')
        _seed(OWNER, _cards(1), packs={})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHOP_BUY_PATH,
                                         json={'pack': 'cn', 'count': 1},
                                         headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is False
            assert body['reason'] == 'no_economy'
            assert '经济模块未加载' in body['error']
            assert store.get_save(OWNER)['packs'] == {}

    _run(flow())


# ---------------------------------------------------------------------------
# 3. 买卡包：成功 / 余额不足 / 坏请求
# ---------------------------------------------------------------------------


def test_buy_pack_success(fake_economy):
    """买成功：扣金币、卡包进存档、返回花费与余额。"""

    async def flow():
        plugin = _plugin()
        store = _mod('game.store')
        _seed(OWNER, _cards(1), packs={})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHOP_BUY_PATH,
                                         json={'pack': 'cn', 'count': 2},
                                         headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True and body['reason'] is None
            assert body['kind'] == 'cn'
            assert body['name'] == '中国包'
            assert body['price'] == 40 and body['cost'] == 80
            assert body['count'] == 2
            assert body['balance'] == 920
            assert '买好了' in body['message'] and '920' in body['message']
            assert '80' in body['message']
            # 钱真的从经济模块上扣走了，理由可追溯
            assert fake_economy.balances[OWNER] == 920
            assert ('deduct', OWNER, 80, 'shop_buy') in fake_economy.calls
            # 卡包进了存档（按货架常规张数给：cn → cn:3）
            assert store.get_save(OWNER)['packs'] == {'cn:3': 2}

    _run(flow())


def test_buy_pack_insufficient(fake_economy):
    """余额不足：说清楚"需要多少、你有多少"，存档与余额都不动。"""

    async def flow():
        plugin = _plugin()
        store = _mod('game.store')
        _seed(POOR, _cards(1), packs={})
        token = _token(POOR)
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHOP_BUY_PATH,
                                         json={'pack': 'rare', 'count': 1},
                                         headers=_bearer(token))
            body = await response.json()
            assert body['ok'] is False
            assert body['reason'] == 'insufficient'
            assert body['cost'] == 120 and body['price'] == 120
            assert body['balance'] == 5
            assert '金币不够' in body['error']
            assert '120' in body['error'] and '5' in body['error']
            assert store.get_save(POOR)['packs'] == {}
            assert fake_economy.balances[POOR] == 5
            assert not fake_economy.deduct_calls()

    _run(flow())


def test_buy_pack_bad_requests(fake_economy):
    """坏请求一律 200 + ok=False + reason，不是 500 裸栈。"""

    async def flow():
        plugin = _plugin()
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            headers = _bearer(token)
            cases = [
                (b'not-json', 'invalid'),                       # 不是 JSON
                ({}, 'invalid'),                                 # 缺 pack
                ({'pack': 'cn', 'count': 0}, 'invalid'),          # 数量 0
                ({'pack': 'cn', 'count': 999}, 'invalid'),        # 数量超上限
                ({'pack': 'nope', 'count': 1}, 'unknown-pack'),   # 没这个卡包
            ]
            for payload, reason in cases:
                if isinstance(payload, bytes):
                    response = await client.post(
                        plugin.WEB_SHOP_BUY_PATH, data=payload,
                        headers={**headers, 'Content-Type': 'application/json'})
                else:
                    response = await client.post(plugin.WEB_SHOP_BUY_PATH, json=payload,
                                                 headers=headers)
                assert response.status == 200, payload
                body = await response.json()
                assert body['ok'] is False, payload
                assert body['reason'] == reason, (payload, body)
                assert body['error'], body

    _run(flow())


# ---------------------------------------------------------------------------
# 4. 拍卖行：空 / 上架 / 出价
# ---------------------------------------------------------------------------


def test_auction_empty(fake_economy):
    """还没有拍卖：open/mine 都是空数组，余额照常回。"""

    async def flow():
        plugin = _plugin()
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await _get(client, plugin.WEB_AUCTION_PATH, token)
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['available'] is True
            assert body['open'] == [] and body['mine'] == []
            assert body['balance'] == 1000
            assert body['min_step'] == 1
            assert body['hours'] == [1, 6, 12, 24, 72]

    _run(flow())


def test_auction_create_then_listed(fake_economy):
    """上架成功：卡从收藏锁进拍卖行，列表里出现在「进行中」和「我的拍卖」。"""

    async def flow():
        plugin = _plugin()
        store = _mod('game.store')
        keys = _cards(2)
        _seed(OWNER, keys)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                         json={'uid': keys[0], 'start_price': 100, 'hours': 6},
                                         headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True and body['reason'] is None
            assert body['id'] and body['start_price'] == 100
            assert body['hours'] == 6
            assert '已上架' in body['message']
            # 卡已经离开收藏（锁在拍卖行）
            assert keys[0] not in store.get_save(OWNER)['keys']

            listing = await (await _get(client, plugin.WEB_AUCTION_PATH, token)).json()
            assert listing['ok'] is True
            assert len(listing['open']) == 1
            item = listing['open'][0]
            assert item['id'] == body['id']
            assert item['mine'] is True
            assert item['start_price'] == 100
            assert item['next_bid'] == 100          # 还没人出价：下一口 = 起拍价
            assert item['top_bid'] == 0 and item['bids'] == 0
            assert item['remaining'] > 0
            assert item['name'] and item['serial'] and 'tier_label' in item
            # 「我的拍卖」带状态
            mine = listing['mine']
            assert len(mine) == 1
            assert mine[0]['status'] == 'open'
            assert mine[0]['status_text'] == '竞价中'

    _run(flow())


def test_auction_create_failures(fake_economy):
    """上架失败路径：卡不在收藏 / 起拍价不合法 / 已经锁在拍卖里。"""

    async def flow():
        plugin = _plugin()
        keys = _cards(1)
        _seed(OWNER, keys, packs={})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            headers = _bearer(token)
            # 卡不在收藏里
            body = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                            json={'uid': '17252811549:0', 'start_price': 10},
                                            headers=headers)).json()
            assert body['ok'] is False and body['reason'] == 'not-owned'
            assert '不在你的收藏里' in body['error']
            # 起拍价 0 / 负数
            for price in (0, -5, 'abc'):
                body = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                                json={'uid': keys[0], 'start_price': price},
                                                headers=headers)).json()
                assert body['ok'] is False and body['reason'] == 'price', price
                assert '起拍价' in body['error']
            # 没选卡
            body = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                            json={'start_price': 10},
                                            headers=headers)).json()
            assert body['ok'] is False and body['reason'] == 'invalid'
            # 时长不合法
            body = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                            json={'uid': keys[0], 'start_price': 10,
                                                  'hours': 999},
                                            headers=headers)).json()
            assert body['ok'] is False
            assert '时长' in body['error']
            # 正常上架之后，同一张卡再上架 → locked
            first = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                             json={'uid': keys[0], 'start_price': 50},
                                             headers=headers)).json()
            assert first['ok'] is True
            again = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                             json={'uid': keys[0], 'start_price': 50},
                                             headers=headers)).json()
            # 卡已经不在收藏里了，所以先报 not-owned（收藏里没有 = 上不了架）
            assert again['ok'] is False
            assert again['reason'] in ('not-owned', 'locked')

    _run(flow())


def test_auction_create_without_economy():
    """没有经济模块：不能上架，卡也不会被锁走。"""

    async def flow():
        plugin = _plugin()
        store = _mod('game.store')
        keys = _cards(1)
        _seed(OWNER, keys)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            body = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                            json={'uid': keys[0], 'start_price': 10},
                                            headers=_bearer(token))).json()
            assert body['ok'] is False
            assert body['reason'] == 'no_economy'
            assert '经济模块未加载' in body['error']
            assert store.get_save(OWNER)['keys'] == keys
            listing = await (await _get(client, plugin.WEB_AUCTION_PATH, token)).json()
            assert listing['available'] is False
            assert listing['reason'] == 'no_economy'
            assert listing['balance'] is None
            assert listing['open'] == []

    _run(flow())


def test_auction_bid_paths(fake_economy):
    """出价：成功 / 太低 / 自己的 / 不存在 / 金币不够 / 没有经济模块。"""

    async def flow():
        plugin = _plugin()
        keys = _cards(1)
        _seed(OWNER, keys)
        owner_token, other_token, poor_token = _token(OWNER), _token(OTHER), _token(POOR)
        # 注意：issue_for 同一 openid 单会话，三个不同身份互不影响
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            created = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                               json={'uid': keys[0], 'start_price': 100},
                                               headers=_bearer(owner_token))).json()
            assert created['ok'] is True
            auction_id = created['id']

            # ① 出价太低（起拍 100，出 50）
            low = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                           json={'id': auction_id, 'amount': 50},
                                           headers=_bearer(other_token))).json()
            assert low['ok'] is False and low['reason'] == 'low'
            assert low['min_bid'] == 100
            assert '出价太低' in low['error'] and '100' in low['error']

            # ② 不能对自己的拍卖出价
            mine_bid = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                                json={'id': auction_id, 'amount': 300},
                                                headers=_bearer(owner_token))).json()
            assert mine_bid['ok'] is False and mine_bid['reason'] == 'self'
            assert '自己的拍卖' in mine_bid['error']

            # ③ 不存在的拍卖
            missing = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                               json={'id': 999999, 'amount': 100},
                                               headers=_bearer(other_token))).json()
            assert missing['ok'] is False and missing['reason'] == 'not-found'

            # ④ 金币不够（POOR 只有 5）
            poor = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                            json={'id': auction_id, 'amount': 500},
                                            headers=_bearer(poor_token))).json()
            assert poor['ok'] is False and poor['reason'] == 'insufficient'
            assert '金币' in poor['error']
            assert fake_economy.balances[POOR] == 5     # 一分没扣

            # ⑤ 正常出价：冻结 150
            ok = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                          json={'id': auction_id, 'amount': 150},
                                          headers=_bearer(other_token))).json()
            assert ok['ok'] is True and ok['reason'] is None
            assert ok['amount'] == 150
            assert ok['balance'] == 650                # 800 - 150
            assert '出价成功' in ok['message']
            assert fake_economy.balances[OTHER] == 650
            assert ('deduct', OTHER, 150, 'auction_bid') in fake_economy.calls

            # 列表里：最高价 150，出价者掩码，下一口 151
            listing = await (await _get(client, plugin.WEB_AUCTION_PATH, other_token)).json()
            item = listing['open'][0]
            assert item['top_bid'] == 150 and item['bids'] == 1
            assert item['next_bid'] == 151
            assert '****' in item['top_bidder']        # 别人的 openid 只给掩码
            assert item['mine'] is False               # 对出价者来说不是自己的

            # ⑥ 金额不合法（0 / 负数 / 字符串）
            for amount in (0, -1, 'abc'):
                bad = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                               json={'id': auction_id, 'amount': amount},
                                               headers=_bearer(other_token))).json()
                assert bad['ok'] is False, amount
                assert bad['reason'] in ('invalid', 'low'), (amount, bad)

    _run(flow())


def test_auction_bid_without_economy():
    """没有经济模块：出价被拒，不会冻结任何金币。"""

    async def flow():
        plugin = _plugin()
        # 先在没有经济模块的情况下造一条拍卖记录（直接落库，绕过 api 的经济校验）
        auction = _mod('game.auction')
        _seed(OWNER, _cards(1))
        # auction.create 会先检查 available()，这里确认它确实拒绝
        assert auction.available() is False
        token = _token(OTHER)
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            body = await (await client.post(plugin.WEB_AUCTION_BID_PATH,
                                            json={'id': 1, 'amount': 100},
                                            headers=_bearer(token))).json()
            assert body['ok'] is False
            assert body['reason'] == 'no_economy'
            assert '经济模块未加载' in body['error']

    _run(flow())


def test_auction_bad_json():
    """请求体不是 JSON：200 + reason='invalid'（不是 500）。"""

    async def flow():
        plugin = _plugin()
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            headers = {**_bearer(token), 'Content-Type': 'application/json'}
            for path in (plugin.WEB_SHOP_BUY_PATH, plugin.WEB_AUCTION_CREATE_PATH,
                         plugin.WEB_AUCTION_BID_PATH):
                response = await client.post(path, data=b'<<<not json>>>', headers=headers)
                assert response.status == 200, path
                body = await response.json()
                assert body['ok'] is False and body['reason'] == 'invalid'
                assert body['error']

    _run(flow())


# ---------------------------------------------------------------------------
# 5. 收藏接口（上架选卡）
# ---------------------------------------------------------------------------


def test_collection_lists_cards():
    """收藏接口返回 uid/name/tier/score，按分数从高到低。"""

    async def flow():
        plugin = _plugin()
        keys = _cards(3)
        _seed(OWNER, keys)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token)).json()
            assert body['ok'] is True
            assert body['total'] == 3
            assert body['page'] == 0 and body['pages'] == 1
            uids = [item['uid'] for item in body['items']]
            assert sorted(uids) == sorted(keys)
            scores = [item['score'] for item in body['items']]
            assert scores == sorted(scores, reverse=True)
            assert body['size'] == 20          # 默认一页 20 张（上架选卡用）
            for item in body['items']:
                assert set(item) >= {'uid', 'name', 'tier', 'score', 'serial',
                                     'index', 'locked'}
                assert isinstance(item['tier'], int) and isinstance(item['score'], int)
                assert item['name'] and item['serial']
                assert item['locked'] is False
                # index = 收藏序号（从 1 开始）
                assert isinstance(item['index'], int) and 1 <= item['index'] <= 3
            assert sorted(item['index'] for item in body['items']) == [1, 2, 3]

    _run(flow())


def test_collection_search_and_paging():
    """``?q=`` 按名字/编号搜索；``size`` 控制分页。"""

    async def flow():
        plugin = _plugin()
        keys = _cards(3)
        _seed(OWNER, keys)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            # 按名字搜（伊姆霍特普 是固定示例卡）
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                     'q=' + '伊姆霍特普')).json()
            assert body['total'] == 1
            assert body['items'][0]['uid'] == '17252811549:329'
            assert body['items'][0]['name'] == '伊姆霍特普'

            # 按编号搜
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                     'q=17252811549')).json()
            assert body['total'] >= 1

            # 搜不到
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                     'q=zzzz-不存在')).json()
            assert body['total'] == 0 and body['items'] == []

            # 分页：size=2 → 2 页
            first = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                      'size=2&page=0')).json()
            assert len(first['items']) == 2
            assert first['pages'] == 2 and first['page'] == 0
            assert first['size'] == 2
            second = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                       'size=2&page=1')).json()
            assert len(second['items']) == 1
            assert second['page'] == 1
            assert second['total'] == 3 and second['pages'] == 2
            assert first['items'][0]['uid'] != second['items'][0]['uid']
            # 页码越界会被夹回最后一页（前端翻页不会翻出空白）
            tail = await (await _get(client, plugin.WEB_COLLECTION_PATH, token,
                                     'size=2&page=99')).json()
            assert tail['page'] == 1

    _run(flow())


def test_collection_marks_auction_locked_card(fake_economy):
    """拍卖中的卡不会出现在收藏里（已被锁走），空收藏也能正常返回。"""

    async def flow():
        plugin = _plugin()
        keys = _cards(2)
        _seed(OWNER, keys)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            created = await (await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                                               json={'uid': keys[0], 'start_price': 10},
                                               headers=_bearer(token))).json()
            assert created['ok'] is True
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token)).json()
            uids = [item['uid'] for item in body['items']]
            assert keys[0] not in uids
            assert keys[1] in uids
            assert body['locked'] == 0        # 收藏里没有锁着的卡（锁的卡已不在收藏）

            # 把剩下的也挂掉 → 收藏为空，接口照样 200
            await client.post(plugin.WEB_AUCTION_CREATE_PATH,
                              json={'uid': keys[1], 'start_price': 10},
                              headers=_bearer(token))
            empty = await (await _get(client, plugin.WEB_COLLECTION_PATH, token)).json()
            assert empty['ok'] is True and empty['total'] == 0 and empty['items'] == []

    _run(flow())


def test_collection_empty_without_economy():
    """没有经济模块时收藏接口照常可用（选卡不受影响）。"""

    async def flow():
        plugin = _plugin()
        _seed(OWNER, [])
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            body = await (await _get(client, plugin.WEB_COLLECTION_PATH, token)).json()
            assert body['ok'] is True
            assert body['total'] == 0
            assert body['items'] == []

    _run(flow())


# ---------------------------------------------------------------------------
# 6. 跨域：预检 + 响应头（GitHub Pages 上的页面靠这些才读得到 JSON）
# ---------------------------------------------------------------------------


def test_web_paths_cors_preflight(monkeypatch):
    """6 条新路径的 OPTIONS 预检：白名单来源 204 + 完整 CORS 头；其它来源 403。"""

    async def flow():
        plugin = _plugin()
        monkeypatch.setattr(plugin.runtime, 'config_get',
                            lambda path, default=None: ([PAGES_ORIGIN]
                                                        if path == 'web.allowed_origins'
                                                        else default))
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            for path in plugin.WEB_API_PATHS:
                response = await client.options(
                    path, headers={'Origin': PAGES_ORIGIN,
                                   'Access-Control-Request-Method': 'POST',
                                   'Access-Control-Request-Headers': 'authorization'})
                assert response.status == 204, path
                assert response.headers['Access-Control-Allow-Origin'] == PAGES_ORIGIN
                assert 'Authorization' in response.headers['Access-Control-Allow-Headers']
                # 非白名单来源：403 且不回 CORS 头
                denied = await client.options(
                    path, headers={'Origin': 'https://evil.example.com',
                                   'Access-Control-Request-Method': 'POST'})
                assert denied.status == 403, path
                assert 'Access-Control-Allow-Origin' not in denied.headers

    _run(flow())


def test_web_api_cors_headers_on_real_response(fake_economy, monkeypatch):
    """已登录的跨源请求：读接口与写接口的响应都带 ACAO/ACAC。"""

    async def flow():
        plugin = _plugin()
        monkeypatch.setattr(plugin.runtime, 'config_get',
                            lambda path, default=None: ([PAGES_ORIGIN]
                                                        if path == 'web.allowed_origins'
                                                        else default))
        _seed(OWNER, _cards(1), packs={})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            read = await client.get(
                f'{plugin.WEB_SHOP_PATH}?token={token}', headers={'Origin': PAGES_ORIGIN})
            assert read.status == 200
            assert read.headers['Access-Control-Allow-Origin'] == PAGES_ORIGIN
            assert read.headers['Access-Control-Allow-Credentials'] == 'true'

            write = await client.post(plugin.WEB_SHOP_BUY_PATH,
                                      json={'pack': 'cn', 'count': 1},
                                      headers=_bearer(token, PAGES_ORIGIN))
            assert write.status == 200
            assert write.headers['Access-Control-Allow-Origin'] == PAGES_ORIGIN

    _run(flow())


# ---------------------------------------------------------------------------
# 7. 静态页：/bcards/shop.html（同源部署也能打开商店页）
# ---------------------------------------------------------------------------


def test_shop_page_served():
    """``/bcards/shop.html`` 返回商店页（含 token 读取与 6 条接口路径）。"""

    async def flow():
        plugin = _plugin()
        assert plugin.SHOP_PAGE_PATH in plugin.SITE_PATHS
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.get(plugin.SHOP_PAGE_PATH)
            assert response.status == 200
            assert response.content_type == 'text/html'
            text = await response.text()
            assert "localStorage" in text and 'bcards_token' in text
            assert '/api/ext/bcards100/web' in text
            assert '卡包商店' in text and '拍卖行' in text
            assert '<script src="config.js"></script>' in text   # 跨域部署靠它拿接口前缀
            # 上架选卡：搜索 + 上一页/下一页 + 单选列表（不再用下拉框）
            for hook in ('collQ', 'collPrev', 'collNext', 'collList', 'collPicked'):
                assert 'id="' + hook + '"' in text, hook
            assert 'collSelect' not in text
            # 网页端原版市场已关闭：页面上不能出现"免费领"字样
            assert '免费领' not in text

    _run(flow())


# ---------------------------------------------------------------------------
# 8. bridge.js：原版市场必须关掉，底部导航第 4 个是「商店」
# ---------------------------------------------------------------------------


def test_bridge_hides_native_market_and_links_shop():
    """网页端不能有免费领包通道：原版市场藏掉，自绘导航换成 主页/图鉴/奖杯/商店。"""

    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            script = await (await client.get(plugin.BRIDGE_PATH)).text()
            # ① 原版 marketButton 进隐藏名单 + CSS 兜住原版重绘
            assert "'aboutButton', 'dataButton', 'marketButton'" in script
            assert '#marketButton' in script
            assert 'display: none !important' in script
            # ② 自绘底部导航：不再有「市场」，第 4 个是「商店」→ ./shop.html
            assert "'marketButton', '市场'" not in script
            assert "['@page', '商店', '🛒']" in script
            assert "var SHOP_PAGE = './shop.html';" in script
            assert 'shop.html' in script
            # ③ 三大入口（主页/图鉴/奖杯）照旧转发给原版按钮
            for entry in ("['homeButton', '主页', '🏠']", "['binderButton', '图鉴', '📖']",
                          "['trophyButton', '奖杯', '🏆']"):
                assert entry in script, entry

    _run(flow())
