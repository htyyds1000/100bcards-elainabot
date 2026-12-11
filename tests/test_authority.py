"""``game/authority.py``（服务端权威合并）+ 网页写入口的用例。

要证明的一件事
--------------
**客户端改本地数据，改不动服务器上的任何资产**：卡、卡包、开包数、等级、宝箱、
保底、剧情、市场、奖杯、已赠、待开、基础包额度全部以服务端存档为准；客户端能改的
只有装饰项（音效 / 引导 / 当前卡包 / 语言 / 改名 / 前世 / 收藏夹 / 愿望 / 礼物日），
而且这些装饰项还要过"指向的卡必须真的在图鉴里""愿望 id 必须合法"这类校验。

覆盖：

1. ``merge_upload``：加卡 / 改等级 / 改开包数 / 改保底 → 一律取服务端原值；
2. cosmetic 白名单：合法值生效，指向不存在卡片的条目被剔除，形状不对的丢弃；
3. 抽卡租约：按 seed 回放的结果落库（不是客户端给的那份），包真的被消耗；
4. 租约判不了（前世 / 同名 / 服务端没有这个包）→ 不删玩家的卡，走有界接受；
5. ``security.require_lease_for_draw`` 默认 true：无租约加卡不认 + 记
   ``draw_without_lease`` 审计；改成 false 是"有界接受"的调试口径；
6. 同一租约用两次 → 第二次不再结算；
7. ``POST /web/share``：服务端删卡 + 出码；不在图鉴 → ``not_owned``；拍卖中 →
   ``auctioning``；没有 token → 401；
8. ``POST /state`` 的响应体里永远带回**服务端最终存档**（前端拿它覆盖 localStorage）；
9. ``/导入`` 也只恢复装饰项，恢复不了资产。

全部用**真实 sqlite**（每个用例一个临时数据目录）与**真实**的 ``game.api`` /
``game.lease`` / ``game.ledger``；不 mock 经济模块（这几条路径本来就不需要它）。

跑法（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_authority.py -q

注意：``tests/conftest.py`` 的 autouse 夹具会在每个用例前清掉插件子模块缓存并换
数据目录，所以**插件模块必须在用例里 import**（模块级 import 会拿到上一轮的旧对象）。
"""

from __future__ import annotations

import asyncio
import importlib
import json
import time

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

#: 测试身份
UID = 'openid-authority'
OTHER = 'openid-authority-other'
#: 客户端"编出来"的卡（格式合法，服务端从没发过）
FAKE_CARDS = ('17252811549:300', '17252811549:301', '17252811549:302',
              '17252811549:303', '17252811549:304')
#: 一张固定存在的示例卡（伊姆霍特普 329，走引擎算出来的规范键）
SAMPLE = '17252811549:329'
#: 拿得到的卡包键（新档默认 10 个基础包）
PACK = 'base:1'


def _mod(path):
    """取"当前"的插件模块（conftest 会清掉上一轮的模块缓存）。"""
    return importlib.import_module('plugins.bcards100.' + path)


def _plugin():
    return _mod('handlers.web')


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _plugin_data_dir(tmp_path, _isolate_plugin_state):
    """把存档库指到临时目录（必须在 conftest 清完模块缓存之后再设）。"""
    _mod('runtime').set_data_dir(str(tmp_path))
    for path in ('game.store', 'game.auth'):
        try:
            _mod(path).close()
        except Exception:
            pass
    yield tmp_path
    for path in ('game.store', 'game.auth', 'game.lease', 'game.audit',
                 'game.ledger', 'game.auction'):
        try:
            _mod(path).close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 夹具 / 小工具
# ---------------------------------------------------------------------------


def _save(**overrides) -> dict:
    """一份"正常对局"的存档骨架（与 ``test_validate`` / ``test_clamp`` 同一份）。"""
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
    }
    save.update(overrides)
    return save


def _stored(keys=None, packs=None, draws=0, level=None, uid=UID) -> dict:
    """写一份服务端权威存档并读回（走过 ``store.normalize``，最接近线上真值）。"""
    store = _mod('game.store')
    save = store.get_save(uid)
    save['keys'] = list(keys or [])
    save['packs'] = dict(packs or {PACK: 3})
    save['draws'] = int(draws)
    if level is not None:
        save['level'] = dict(level)
    return store.put_save(uid, save)


def _authority():
    return _mod('game.authority')


def _lease_module():
    return _mod('game.lease')


def _take_lease(uid=UID, pack=PACK, revision=0) -> dict:
    """签发并**取用**一个租约（线上 ``POST /state`` 里就是这么取的）。"""
    lease = _lease_module()
    issued = lease.issue(uid, pack, revision)
    return lease.consume(issued['lease_id'], uid)


def _audit_rows(kind=None, actor=UID):
    from plugins.bcards100.game import audit
    return audit.query(kind=kind, actor=actor, limit=50)


def _app(plugin) -> web.Application:
    """最小应用：只挂插件的 ``/api/ext/**`` 与站点路由（不依赖面板登录态）。"""
    app = web.Application()
    for method, path, handler in plugin.api_routes():
        app.router.add_route(method, path, handler)
    for method, path, handler in plugin.site_routes():
        app.router.add_get(path, handler)
    return app


def _token(openid=UID) -> str:
    """直接签发一条 token（等价于玩家在 QQ 私聊里发了一次 /登录）。"""
    return _mod('game.auth').issue_for(openid)


def _bearer(token: str) -> dict:
    return {'Authorization': f'Bearer {token}'}


# ===========================================================================
# 一、merge_upload：派生字段一律取服务端
# ===========================================================================


def test_client_added_cards_are_ignored(data_dir):
    """客户端加 5 张卡上传 → 合并结果里一张都不多（服务端 keys 仍是 0 张）。"""
    stored = _stored(keys=[])
    incoming = {**stored, 'keys': list(FAKE_CARDS)}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert merged['keys'] == []
    assert not (set(FAKE_CARDS) & set(merged['keys']))


def test_client_level_draws_pity_are_ignored(data_dir):
    """改 ``level=99`` / ``draws=999`` / 保底 / 宝箱 → 合并结果里一个都不变。"""
    stored = _stored(keys=[SAMPLE], draws=7, level={'lv': 3, 'charge': 4, 'tints': []})
    incoming = {**stored,
                'level': {'lv': 99, 'charge': 9, 'tints': [4] * 9},
                'draws': 999,
                'pity': {'off': True, 'boost': 1.0},
                'pitySR': {'off': False, 'boost': 2.0},
                'urPity': 999,
                'chests': 88}
    merged = _authority().merge_upload(UID, incoming, stored)
    # 与服务端那份**逐字段一致**（normalize 之后的值就是真值，不做二次猜测）
    for field in ('level', 'draws', 'pity', 'pitySR', 'urPity', 'chests'):
        assert merged[field] == stored[field], field
    assert merged['level']['lv'] == 3
    assert merged['draws'] == 7


def test_client_packs_market_trophy_are_ignored(data_dir):
    """卡包 / 市场 / 奖杯 / 已赠 / 待开 / 基础包额度同样只认服务端。"""
    stored = _stored(keys=[SAMPLE], packs={PACK: 2})
    incoming = {**stored,
                'packs': {PACK: 999, 'goldFamous:1': 999},
                'market': {'claimed': [0, 1, 2, 3, 4, 5], 'goldClaimLevel': 99,
                           'baseAt': 99999999999999},
                'trophy': {'n': {'ten': 9999, 'gold': 9999}},
                'gifted': [],
                'baseLimited': False,
                'parked': {'base:1': {'cards': [SAMPLE]}}}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert merged['packs'] == {PACK: 2}          # 999 个包不会进库
    assert merged['market'] == stored['market']  # 市场（货架/黄金包档位）不动
    assert merged['trophy'] == stored['trophy']  # 奖杯计数不动
    assert merged['gifted'] == stored['gifted']  # "已赠" 不能被清空
    assert merged['baseLimited'] is True         # 基础包额度不能被打开
    assert merged['parked'] == stored['parked']  # 停放包不能被塞东西


def test_merge_never_mutates_inputs(data_dir):
    """合并只读入参：客户端存档与服务端存档都不被改写（避免"顺手写库"的隐患）。"""
    stored = _stored(keys=[SAMPLE], packs={PACK: 2})
    incoming = {**stored, 'keys': list(FAKE_CARDS), 'sound': False}
    snapshot_server = json.dumps(stored, ensure_ascii=False, sort_keys=True)
    snapshot_client = json.dumps(incoming, ensure_ascii=False, sort_keys=True)
    _authority().merge_upload(UID, incoming, stored)
    assert json.dumps(stored, ensure_ascii=False, sort_keys=True) == snapshot_server
    assert json.dumps(incoming, ensure_ascii=False, sort_keys=True) == snapshot_client


def test_merge_survives_garbage_input(data_dir):
    """入参是垃圾（列表 / 字符串 / None / 奇怪类型）也不许抛异常。"""
    merged = _authority().merge_upload(UID, {'keys': 'nope', 'packs': [1, 2],
                                             'level': 'x', 'favorites': 5,
                                             'sound': 'maybe'}, {})
    assert isinstance(merged, dict)
    assert isinstance(merged.get('keys'), list)
    merged = _authority().merge_upload(UID, None, None)
    assert isinstance(merged, dict)


# ===========================================================================
# 二、cosmetic 白名单：合法的生效，指向不存在卡片的剔除
# ===========================================================================


def test_cosmetic_sound_and_current_pack_apply(data_dir):
    """``sound`` / ``guideSeen`` / ``currentPack``（合法值）→ 真的生效。"""
    stored = _stored(keys=[SAMPLE], packs={PACK: 2, 'cn:3': 1})
    incoming = {**stored, 'sound': False, 'guideSeen': True, 'currentPack': 'cn:3'}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert merged['sound'] is False
    assert merged['guideSeen'] is True
    assert merged['currentPack'] == 'cn:3'


def test_cosmetic_current_pack_must_exist(data_dir):
    """``currentPack`` 指着一个存档里没有的包 → 不采信（保留服务端原值）。"""
    stored = _stored(keys=[SAMPLE], packs={PACK: 2})
    merged = _authority().merge_upload(
        UID, {**stored, 'currentPack': 'goldFamous:1'}, stored)
    assert merged['currentPack'] == stored.get('currentPack', PACK)


def test_cosmetic_favorites_of_missing_cards_dropped(data_dir):
    """``favorites`` 里指向"不存在的卡"的条目会被剔除，只留真的拥有的。"""
    stored = _stored(keys=[SAMPLE])
    incoming = {**stored, 'favorites': [SAMPLE, *FAKE_CARDS, 'not-a-key', 42]}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert merged['favorites'] == [SAMPLE]


def test_cosmetic_card_ref_tables_dropped(data_dir):
    """``nameOverrides`` / ``pastLives`` / ``cardWishes`` 同样只认自己图鉴里的卡。"""
    stored = _stored(keys=[SAMPLE])
    incoming = {**stored,
                'nameOverrides': {SAMPLE: '我的伊姆霍特普', FAKE_CARDS[0]: '假的'},
                'pastLives': {SAMPLE: '前世甲', FAKE_CARDS[1]: '前世乙'},
                'cardWishes': {SAMPLE: 3, FAKE_CARDS[2]: 5}}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert merged['nameOverrides'] == {SAMPLE: '我的伊姆霍特普'}
    assert merged['pastLives'] == {SAMPLE: '前世甲'}
    assert merged['cardWishes'] == {SAMPLE: 3}


def test_cosmetic_wish_history_truncated_and_validated(data_dir):
    """``wishHistory`` 裁到 99 条；非法愿望 id 落成 0（与原版 ``load()`` 同口径）。"""
    stored = _stored(keys=[SAMPLE])
    incoming = {**stored, 'wishHistory': [1] * 150 + ['x', -3, 10 ** 9]}
    merged = _authority().merge_upload(UID, incoming, stored)
    assert len(merged['wishHistory']) == 99
    assert all(isinstance(item, int) and item >= 0 for item in merged['wishHistory'])


def test_cosmetic_gift_day_only_today_and_monotonic(data_dir):
    """``giftDay``：只认"今天"，且同一天的计数只增不减（每日礼物上限不可重置）。"""
    today = time.strftime('%Y-%m-%d')
    stored = _stored(keys=[SAMPLE])
    stored['giftDay'] = {'day': today, 'count': 3}
    # ① 把今天的计数改回 0 → 不采信（保留 3）
    merged = _authority().merge_upload(
        UID, {**stored, 'giftDay': {'day': today, 'count': 0}}, stored)
    assert merged['giftDay'] == {'day': today, 'count': 3}
    # ② 换成未来日期想"重置今天" → 不采信
    merged = _authority().merge_upload(
        UID, {**stored, 'giftDay': {'day': '2099-01-01', 'count': 0}}, stored)
    assert merged['giftDay'] == {'day': today, 'count': 3}


# ===========================================================================
# 三、抽卡租约：按回放结果落库
# ===========================================================================


def test_lease_replay_wins_over_client_cards(data_dir):
    """带有效租约上传"抽卡结果" → 落库的是**回放结果**，不是客户端给的那张卡。"""
    stored = _stored(keys=[], packs={PACK: 3})
    lease = _take_lease(pack=PACK)
    server_before = _mod('game.store').get_save(UID)
    expected = _lease_module().replay(server_before, PACK, lease['seed'])
    # 客户端说"我抽到了 FAKE_CARDS[0]"（实际开包结果完全由 seed 决定）
    incoming = {**server_before, 'keys': [FAKE_CARDS[0]],
                'packs': {PACK: 2}, 'draws': 1}
    report = _authority().plan_upload(UID, incoming, server_before, lease=lease)
    merged = report['save']
    assert report['mode'] == 'lease'
    assert merged['keys'] == expected['keys']            # 与服务端回放逐字段一致
    assert FAKE_CARDS[0] not in merged['keys']           # 客户端编的那张没进来
    assert merged['packs'] == {PACK: 2}                  # 包真的被消耗了
    assert merged['draws'] == server_before['draws'] + 1
    assert report['cards'] == merged['keys']             # 报告里给出"这次真发到的卡"


def test_lease_replay_uses_seed_not_client_values(data_dir):
    """同一个客户端存档 + 两个不同 seed → 回放结果不同（说明用的是 seed 不是上传值）。"""
    stored = _stored(keys=[], packs={PACK: 5})
    server = _mod('game.store').get_save(UID)
    incoming = {**server, 'keys': [FAKE_CARDS[0]], 'packs': {PACK: 4}, 'draws': 1}
    results = set()
    lease_module = _lease_module()
    for _ in range(4):
        issued = lease_module.issue(UID, PACK, 0)
        lease = lease_module.consume(issued['lease_id'], UID)
        merged = _authority().merge_upload(UID, incoming, server, lease=lease)
        results.add(tuple(merged['keys']))
    assert len(results) > 1, '回放结果应当随 seed 变化（而不是照抄客户端上传的卡）'


def test_lease_without_stock_is_refused(data_dir):
    """服务端存档里没有这个包 → 空手开包一律不认（走有界接受，但不会白给卡）。"""
    stored = _stored(keys=[SAMPLE], packs={PACK: 0})
    lease = _take_lease(pack=PACK)
    incoming = {**stored, 'keys': [SAMPLE, FAKE_CARDS[0]], 'packs': {}}
    report = _authority().plan_upload(UID, incoming, stored, lease=lease)
    assert report['reason'] == 'no_stock'
    assert report['mode'] == 'fallback'
    assert report['needs_legacy'] is True
    assert FAKE_CARDS[0] not in report['save']['keys']


def test_lease_unverifiable_pack_goes_legacy(data_dir):
    """前世 / 同名包服务端没法 1:1 复现 → 交给有界接受（绝不因为"不会算"就删卡）。"""
    stored = _stored(keys=[SAMPLE], packs={'past:1': 1})
    lease = _take_lease(pack='past:1')
    incoming = {**stored, 'keys': [SAMPLE, FAKE_CARDS[0]], 'packs': {}}
    report = _authority().plan_upload(UID, incoming, stored, lease=lease)
    assert report['reason'] == 'unverifiable'
    assert report['needs_legacy'] is True


# ===========================================================================
# 四、put_authority：真正的落库 + 审计
# ===========================================================================


def test_put_authority_ignores_added_cards(data_dir):
    """客户端加 5 张卡上传 → 库里的 keys 还是服务端那 0 张，并记一条审计。"""
    _stored(keys=[], packs={PACK: 3})
    webstate = _mod('game.webstate')
    result = webstate.put_authority(
        UID, _save(keys=list(FAKE_CARDS), packs={PACK: 3}), 0)
    assert result['ok'] is True
    assert result['revision'] == 1
    saved = _mod('game.store').get_save(UID)
    assert saved['keys'] == []
    rows = _audit_rows('draw_without_lease')
    assert rows, '无租约加卡必须记一条 draw_without_lease 审计'
    detail = json.loads(rows[0].get('detail') or '{}')
    assert detail.get('count') == 5


def test_put_authority_apply_cosmetic(data_dir):
    """装饰项是"客户端能改"的那部分：确实写进库里。"""
    _stored(keys=[SAMPLE], packs={PACK: 2})
    webstate = _mod('game.webstate')
    result = webstate.put_authority(
        UID, _save(keys=[SAMPLE], packs={PACK: 2}, sound=False, favorites=[SAMPLE]), 0)
    assert result['ok'] is True
    saved = _mod('game.store').get_save(UID)
    assert saved['sound'] is False
    assert saved['favorites'] == [SAMPLE]


def test_put_authority_lease_settles_replay(data_dir):
    """带租约落库：keys / packs / draws 按回放结果写进库。"""
    _stored(keys=[], packs={PACK: 3})
    store = _mod('game.store')
    server = store.get_save(UID)
    lease = _take_lease(pack=PACK)
    expected = _lease_module().replay(server, PACK, lease['seed'])
    webstate = _mod('game.webstate')
    result = webstate.put_authority(
        UID, {**server, 'keys': [FAKE_CARDS[0]], 'packs': {PACK: 2}, 'draws': 1},
        0, lease)
    assert result['ok'] is True and result['mode'] == 'lease'
    saved = store.get_save(UID)
    assert saved['keys'] == expected['keys']
    assert saved['keys'], '回放应当给出至少一张卡'
    assert saved['packs'] == {PACK: 2}
    assert saved['draws'] == server['draws'] + 1


def test_put_authority_same_lease_twice_is_ignored(data_dir):
    """同一租约用两次 → 第二次取不到租约，于是"再抽一次"不成立（开包数不再增加）。"""
    _stored(keys=[], packs={PACK: 5})
    store = _mod('game.store')
    server = store.get_save(UID)
    lease_module = _lease_module()
    issued = lease_module.issue(UID, PACK, 0)
    webstate = _mod('game.webstate')

    first_lease = lease_module.consume(issued['lease_id'], UID)
    assert first_lease is not None
    first = webstate.put_authority(
        UID, {**server, 'packs': {PACK: 4}, 'draws': 1}, 0, first_lease)
    assert first['ok'] is True
    after_first = store.get_save(UID)
    assert after_first['draws'] == 1 and len(after_first['keys']) == 1

    # 第二端拿着同一条 lease_id 再来一次：consume 必然拿不到（一次性）
    second_lease = lease_module.consume(issued['lease_id'], UID)
    assert second_lease is None
    second = webstate.put_authority(
        UID, {**server, 'packs': {PACK: 4}, 'draws': 1}, first['revision'], None)
    assert second['ok'] is True and second['mode'] != 'lease'
    after_second = store.get_save(UID)
    assert after_second['draws'] == 1, '第二次不该再结算一次开包'
    assert len(after_second['keys']) == 1, '第二次不该多给卡'


def test_put_authority_revision_conflict(data_dir):
    """revision 过旧 → 不写库，把服务端最新存档交回去（HTTP 层转 409）。"""
    _stored(keys=[SAMPLE], packs={PACK: 2})
    webstate = _mod('game.webstate')
    assert webstate.put_authority(UID, _save(keys=[SAMPLE]), 0)['ok'] is True
    result = webstate.put_authority(UID, _save(keys=list(FAKE_CARDS)), 0)
    assert result['ok'] is False and result['reason'] == 'conflict'
    assert result['revision'] == 1
    assert _mod('game.store').get_save(UID)['keys'] == [SAMPLE]


def test_put_authority_require_lease_false_is_bounded(data_dir):
    """调试口径（``require_lease_for_draw=false``）：退回有界接受，卡不会被丢掉。"""
    runtime = _mod('runtime')
    _stored(keys=[], packs={'base:3': 1})
    runtime.set_config('security.require_lease_for_draw', False)
    try:
        webstate = _mod('game.webstate')
        result = webstate.put_authority(
            UID, _save(keys=[FAKE_CARDS[0]], packs={'base:3': 0}, draws=1), 0)
        assert result['ok'] is True
        assert result['mode'] == 'legacy-debug'
        saved = _mod('game.store').get_save(UID)
        assert saved['keys'] == [FAKE_CARDS[0]], '调试口径下不进 strict 丢弃逻辑'
    finally:
        runtime.set_config('security.require_lease_for_draw', True)


def test_put_authority_never_drops_server_cards(data_dir):
    """客户端上传一份"少了卡"的存档 → 服务端那张卡不会因此消失。"""
    _stored(keys=[SAMPLE], packs={PACK: 1})
    webstate = _mod('game.webstate')
    assert webstate.put_authority(UID, _save(keys=[], packs={PACK: 1}), 0)['ok'] is True
    assert _mod('game.store').get_save(UID)['keys'] == [SAMPLE]


# ===========================================================================
# 五、HTTP：/state（服务端权威）+ /draw/lease + /web/share
# ===========================================================================


def test_state_post_returns_server_save(data_dir):
    """``POST /state`` 加 5 张卡 → 200，但响应体里的 save 是服务端那份（0 张）。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[], packs={PACK: 3})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            state = await (await client.get(
                f'{plugin.STATE_PATH}?token={token}')).json()
            cheat = {**state['save'], 'keys': list(FAKE_CARDS), 'level': {'lv': 99}}
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': cheat, 'revision': state['revision']},
                headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['save']['keys'] == []
            assert body['save']['level']['lv'] != 99
            assert body['revision'] == state['revision'] + 1
            latest = await (await client.get(
                f'{plugin.STATE_PATH}?token={token}')).json()
            assert latest['save']['keys'] == []

    _run(flow())


def test_draw_lease_endpoint_issues_seed(data_dir):
    """``POST /draw/lease`` 给 ``lease_id`` + 32 位十六进制 seed，且一次只有一个可用。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[], packs={PACK: 3})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.DRAW_LEASE_PATH,
                                         json={'pack': PACK, 'revision': 0},
                                         headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['seed'] and len(body['seed']) == 32
            assert body['lease_id'] and body['ttl'] >= 30
            # 再领一次：旧租约立刻作废（同一时刻只有一个骰子）
            again = await (await client.post(
                plugin.DRAW_LEASE_PATH, json={'pack': PACK},
                headers=_bearer(token))).json()
            lease = _lease_module()
            assert lease.consume(body['lease_id'], UID) is None
            assert lease.consume(again['lease_id'], UID) is not None
            # 没 token → 401
            denied = await client.post(plugin.DRAW_LEASE_PATH, json={'pack': PACK})
            assert denied.status == 401

    _run(flow())


def test_state_post_with_lease_settles_draw(data_dir):
    """端到端：领租约 → 客户端上传抽卡结果 → 服务端按回放落库并回最终存档。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[], packs={PACK: 3})
        store = _mod('game.store')
        server = store.get_save(UID)
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            lease_body = await (await client.post(
                plugin.DRAW_LEASE_PATH, json={'pack': PACK, 'revision': 0},
                headers=_bearer(token))).json()
            expected = _lease_module().replay(
                server, PACK, lease_body['seed'])
            save = {**server, 'keys': [FAKE_CARDS[0]], 'packs': {PACK: 2}, 'draws': 1}
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': save, 'revision': 0, 'lease_id': lease_body['lease_id']},
                headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['mode'] == 'lease' and body['lease'] == 'ok'
            assert body['save']['keys'] == expected['keys']
            assert FAKE_CARDS[0] not in body['save']['keys']
            assert store.get_save(UID)['packs'] == {PACK: 2}

    _run(flow())


def test_web_share_removes_card_and_returns_code(data_dir):
    """``POST /web/share``：服务端把卡移出图鉴并返回礼物码（分享=失去，绕不过）。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[SAMPLE], packs={PACK: 1})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            assert SAMPLE in _mod('game.store').get_save(UID)['keys']
            response = await client.post(plugin.WEB_SHARE_PATH, json={'uid': SAMPLE},
                                         headers=_bearer(token))
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True, body
            assert body['code']
            assert body['card'] == SAMPLE
            assert len(body.get('bits') or []) in (0, 125)
            assert len(body['code'].replace('-', '')) == 25
            # 卡已经在服务端被删掉了（不依赖客户端删）
            assert SAMPLE not in _mod('game.store').get_save(UID)['keys']
            # 同一张卡再分享一次 → not_owned
            again = await (await client.post(plugin.WEB_SHARE_PATH, json={'uid': SAMPLE},
                                            headers=_bearer(token))).json()
            assert again['ok'] is False and again['reason'] == 'not_owned'

    _run(flow())


def test_web_share_not_owned(data_dir):
    """图鉴里没有这张卡 → ``not_owned``（不会凭空出码）。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[], packs={PACK: 1})
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHARE_PATH,
                                         json={'uid': FAKE_CARDS[0]},
                                         headers=_bearer(token))
            body = await response.json()
            assert response.status == 200
            assert body['ok'] is False and body['reason'] == 'not_owned'
            assert not body.get('code')

    _run(flow())


def test_web_share_auctioning(data_dir):
    """这张卡正在拍卖中 → ``auctioning``（卡不能同时被"送出去"）。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[SAMPLE], packs={PACK: 1})
        auction = _mod('game.auction')
        # 直接往拍卖行插一条 open 记录（不依赖经济模块）
        conn = auction._conn_get()
        conn.execute(
            'INSERT INTO auctions(seller, uid, pack, start_price, ends_at, status, created_at)'
            ' VALUES(?, ?, ?, ?, ?, ?, ?)',
            ('seller', UID, SAMPLE, 10, int(time.time()) + 3600, 'open', int(time.time())))
        conn.commit()
        token = _token()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHARE_PATH, json={'uid': SAMPLE},
                                         headers=_bearer(token))
            body = await response.json()
            assert response.status == 200
            assert body['ok'] is False and body['reason'] == 'auctioning'
            # 卡还在图鉴里（分享被拒 = 什么都没发生）
            assert SAMPLE in _mod('game.store').get_save(UID)['keys']

    _run(flow())


def test_web_share_requires_token(data_dir):
    """没有 token → 401，且不删任何卡。"""

    async def flow():
        plugin = _plugin()
        _stored(keys=[SAMPLE], packs={PACK: 1})
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.post(plugin.WEB_SHARE_PATH, json={'uid': SAMPLE})
            assert response.status == 401
            body = await response.json()
            assert body['ok'] is False and 'code' not in body
            assert SAMPLE in _mod('game.store').get_save(UID)['keys']

    _run(flow())


def test_web_share_preflight_and_routes(data_dir):
    """``/web/share`` 出现在路由表与 CORS 预检白名单里（否则 GitHub Pages 连不上）。"""
    plugin = _plugin()
    routes = {(method, path) for method, path, _handler in plugin.api_routes()}
    assert ('POST', plugin.WEB_SHARE_PATH) in routes
    assert ('OPTIONS', plugin.WEB_SHARE_PATH) in routes
    assert ('POST', plugin.DRAW_LEASE_PATH) in routes
    assert ('OPTIONS', plugin.DRAW_LEASE_PATH) in routes
    assert plugin.WEB_SHARE_PATH in plugin.WEB_API_PATHS


# ===========================================================================
# 六、/导入 与默认配置
# ===========================================================================


def test_import_text_only_restores_cosmetic(data_dir):
    """``/导入`` 只恢复装饰项：改过的存档文本变不出卡和包。"""
    _stored(keys=[SAMPLE], packs={PACK: 2})
    cheat = _save(keys=[SAMPLE, *FAKE_CARDS], packs={PACK: 999}, draws=999,
                  sound=False, favorites=[SAMPLE])
    result = _mod('game.api').import_text(UID, json.dumps(cheat, ensure_ascii=False))
    assert result['ok'] is True
    saved = _mod('game.store').get_save(UID)
    assert saved['keys'] == [SAMPLE], '导入不能加卡'
    assert saved['packs'] == {PACK: 2}, '导入不能加包'
    assert saved['draws'] == 0, '导入不能改开包数'
    assert saved['sound'] is False, '装饰项可以恢复'
    assert saved['favorites'] == [SAMPLE]


def test_default_config_requires_lease(data_dir):
    """默认配置：``require_lease_for_draw`` 为 true（抽卡强制带租约）。"""
    runtime = _mod('runtime')
    assert runtime.config_get('security.require_lease_for_draw', None) is True
    assert _mod('game.webstate').require_lease_for_draw() is True
    # 配置注释也要在（/设置 面板会显示它）
    assert 'require_lease_for_draw' in runtime.CONFIG_COMMENTS['security']


def test_authority_key_lists_are_complete(data_dir):
    """cosmetic + derived 必须覆盖原版存档的全部字段（漏一个就等于没人管它）。"""
    authority = _authority()
    fresh = _mod('game.save').fresh_save()
    covered = set(authority.COSMETIC_KEYS) | set(authority.DERIVED_KEYS)
    missing = set(fresh) - covered
    assert not missing, f'这些存档字段既不在 cosmetic 也不在 derived 里：{sorted(missing)}'
    assert not (set(authority.COSMETIC_KEYS) & set(authority.DERIVED_KEYS))


# ===========================================================================
# 七、回放与客户端所报不一致：留痕 + 可切换策略
# ===========================================================================


def test_replay_mismatch_is_audited(data_dir):
    """客户端"报"的卡与回放结果不一致 → 记 ``draw_replay_mismatch``，落库仍是回放结果。"""
    _stored(keys=[], packs={PACK: 3})
    store = _mod('game.store')
    server = store.get_save(UID)
    lease = _take_lease(pack=PACK)
    expected = _lease_module().replay(server, PACK, lease['seed'])
    incoming = {**server, 'keys': [FAKE_CARDS[0]], 'packs': {PACK: 2}, 'draws': 1}
    webstate = _mod('game.webstate')
    result = webstate.put_authority(UID, incoming, 0, lease)
    assert result['ok'] is True and result['mode'] == 'lease'
    assert store.get_save(UID)['keys'] == expected['keys']
    rows = _audit_rows('draw_replay_mismatch')
    assert rows, '回放与客户端所报不一致时必须留痕'
    detail = json.loads(rows[0].get('detail') or '{}')
    assert detail.get('client') == [FAKE_CARDS[0]]
    assert detail.get('policy') == 'replay'


def test_replay_mismatch_bounded_policy_keeps_client_card(data_dir):
    """``security.replay_mismatch=bounded``：退回有界接受（宁可放过也不删玩家的卡）。"""
    runtime = _mod('runtime')
    _stored(keys=[], packs={'base:3': 1})
    store = _mod('game.store')
    server = store.get_save(UID)
    lease = _take_lease(pack='base:3')
    runtime.set_config('security.replay_mismatch', 'bounded')
    try:
        webstate = _mod('game.webstate')
        result = webstate.put_authority(
            UID, {**server, 'keys': [FAKE_CARDS[0]], 'packs': {'base:3': 0}, 'draws': 1}, 0, lease)
        assert result['ok'] is True
        assert result['mode'] == 'legacy', result
        assert store.get_save(UID)['keys'] == [FAKE_CARDS[0]]
    finally:
        runtime.set_config('security.replay_mismatch', 'replay')
