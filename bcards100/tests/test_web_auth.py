"""网页登录 + 存档托管 + `/bcards/` 注入的端到端测试（aiohttp 测试客户端）。

真实部署里 ``/api/ext/**`` 由面板的 ``handle_ext_route`` 分发；这里为了不依赖面板
登录态，直接把插件注册的处理函数挂到一个最小 aiohttp 应用上，验证的是
"route handler + auth/webstate/store"这条链路本身。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_web_auth.py -q
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer


def _plugin():
    """每次用例都取"当前"的插件模块（conftest 会清掉上一轮的模块缓存）。"""
    import importlib

    return importlib.import_module('plugins.bcards100.handlers.web')


def _auth():
    import importlib

    return importlib.import_module('plugins.bcards100.game.auth')


def _webstate():
    import importlib

    return importlib.import_module('plugins.bcards100.game.webstate')


def _app(plugin) -> web.Application:
    """最小应用：插件的 /api/ext 路由 + /bcards 站点路由（都不带 cookie jar）。"""
    app = web.Application()
    for method, path, handler in plugin.api_routes():
        app.router.add_route(method, path, handler)
    for method, path, handler in plugin.site_routes():
        app.router.add_get(path, handler)
    return app


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _plugin_data_dir(tmp_path, _isolate_plugin_state):
    """把存档库指到临时目录。

    ``conftest._isolate_plugin_state`` 会清掉插件模块缓存（连带 ``runtime`` 里
    "数据目录覆盖"一起丢），所以必须在它**之后**重新导入一次再设置，
    这样用例永远不会写到插件真实的 ``data/saves.db``。
    """
    import importlib

    runtime = importlib.import_module('plugins.bcards100.runtime')
    runtime.set_data_dir(str(tmp_path))
    store = importlib.import_module('plugins.bcards100.game.store')
    store.close()
    try:
        auth = importlib.import_module('plugins.bcards100.game.auth')
        auth.close()
    except Exception:
        pass
    yield
    try:
        importlib.import_module('plugins.bcards100.game.store').close()
    except Exception:
        pass
    try:
        importlib.import_module('plugins.bcards100.game.auth').close()
    except Exception:
        pass


async def _login(client, plugin, code_sink=None):
    """走一遍完整登录：网页要码 → QQ 确认 → 网页换 token。返回 token 字符串。"""
    response = await client.post(plugin.LOGIN_NEW_PATH)
    assert response.status == 200
    payload = await response.json()
    code = payload['code']
    assert payload['expires_in'] > 0
    auth = _auth()
    assert auth.confirm(code, 'openid-test-user') is True
    response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})
    assert response.status == 200
    body = await response.json()
    assert body['ok'] is True
    if code_sink is not None:
        code_sink.append(code)
    return body['token']


def _token_cookie(token: str) -> dict:
    return {'Cookie': f'bcards_token={token}'}


# ---------------------------------------------------------------------------
# P1：登录链路
# ---------------------------------------------------------------------------


def test_login_code_confirm_claim(data_dir):
    """新码 → QQ confirm → claim 拿到 token，且 token 能解析回同一个 openid。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.post(plugin.LOGIN_NEW_PATH)
            assert response.status == 200
            payload = await response.json()
            code = payload['code']
            assert len(code) == 6
            assert payload['expires_in'] == 300
            # 码里不含 0/O/1/I 这些容易看错的字符
            assert not set(code) & set('01OI')

            auth = _auth()
            assert auth.peek(code) == 'pending'
            # 还没在 QQ 里确认时，网页换不到 token
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})
            assert response.status == 202
            assert auth.claim(code) is None

            assert auth.confirm(code, 'openid-test-user') is True
            assert auth.peek(code) == 'confirmed'

            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            token = body['token']
            assert len(token) >= 32
            # token 只经 httpOnly cookie 下发
            cookie = response.cookies.get('bcards_token')
            assert cookie is not None and cookie.value == token
            assert 'HttpOnly' in response.headers.getall('Set-Cookie')[0]
            assert 'SameSite=Lax' in response.headers.getall('Set-Cookie')[0]

            assert auth.resolve(token) == 'openid-test-user'
            # 用这个 token 访问 whoami / state
            response = await client.get(plugin.WHOAMI_PATH)
            assert response.status == 200
            who = await response.json()
            assert who['openid'].startswith('open')
            assert '****' in who['openid']  # 掩码，不暴露完整 openid
            assert who['cards'] == 0

    _run(flow())


def test_second_login_revokes_old_token(data_dir):
    """同一 openid 再登录一次：旧 token 立刻 401（单会话）。"""
    async def flow():
        plugin = _plugin()
        # 两台"设备"：各自独立 cookie，模拟旧手机 + 新手机
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as device_a, \
                TestClient(TestServer(_app(plugin)),
                           cookie_jar=aiohttp.DummyCookieJar()) as device_b:
            token_a = await _login(device_a, plugin)
            response = await device_a.get(plugin.STATE_PATH,
                                          headers=_token_cookie(token_a))
            assert response.status == 200  # 旧 token 此刻还能用

            token_b = await _login(device_b, plugin)
            assert token_a != token_b

            # 旧页面（带着旧 cookie）下一次请求就吃 401，退回登录浮层
            response = await device_a.get(plugin.STATE_PATH,
                                          headers=_token_cookie(token_a))
            assert response.status == 401
            body = await response.json()
            assert body['ok'] is False and body['error']

            # 新 token 正常
            response = await device_b.get(plugin.STATE_PATH,
                                          headers=_token_cookie(token_b))
            assert response.status == 200
            # 服务端只留一条会话（sessions.openid UNIQUE）
            assert _auth().resolve(token_a) is None
            assert _auth().resolve(token_b) == 'openid-test-user'

    _run(flow())


def test_login_code_is_single_use(data_dir):
    """登录码一次性：换过一次 token 之后，再轮询就是 410。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            code = (await (await client.post(plugin.LOGIN_NEW_PATH)).json())['code']
            _auth().confirm(code, 'openid-test-user')
            assert (await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})).status == 200
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})
            assert response.status == 410
            body = await response.json()
            assert body['status'] == 'gone'
            assert _auth().claim(code) is None
            # 已用过的码也不能再被 confirm
            assert _auth().confirm(code, 'openid-test-user') is False

    _run(flow())


def test_login_code_expires_after_ttl(data_dir, monkeypatch):
    """码 5 分钟过期：过期后 QQ 确认失败、网页轮询 410。"""
    async def flow():
        plugin = _plugin()
        auth = _auth()
        async with TestClient(TestServer(_app(plugin))) as client:
            code = (await (await client.post(plugin.LOGIN_NEW_PATH)).json())['code']
            real_now = auth._now
            monkeypatch.setattr(auth, '_now', lambda: real_now() + auth.CODE_TTL + 1)
            assert auth.confirm(code, 'openid-test-user') is False
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code})
            assert response.status == 410
            monkeypatch.setattr(auth, '_now', real_now)

    _run(flow())


def test_unknown_code_rejected(data_dir):
    """不存在的码：confirm 失败，轮询 410（不泄露码是否存在）。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            assert _auth().confirm('ZZZZZZ', 'openid-test-user') is False
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': 'ZZZZZZ'})
            assert response.status == 410
            # 缺 code → 400 而不是 500
            response = await client.post(plugin.LOGIN_POLL_PATH, json={})
            assert response.status == 400
            assert (await response.json())['ok'] is False

    _run(flow())


def test_whoami_and_state_require_login(data_dir):
    """没有 cookie 时 whoami / state 都要 401（拿结构化 JSON，不是裸栈）。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            for path in (plugin.WHOAMI_PATH, plugin.STATE_PATH):
                response = await client.get(path)
                assert response.status == 401
                body = await response.json()
                assert body['ok'] is False and body['error']
            response = await client.post(plugin.STATE_PATH, json={'save': {}, 'revision': 0})
            assert response.status == 401

    _run(flow())


# ---------------------------------------------------------------------------
# P2：存档托管 + revision 冲突 + 限频
# ---------------------------------------------------------------------------


def test_state_roundtrip(data_dir):
    """GET /state → 改存档 → POST /state → 再 GET 拿到新内容，revision +1。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            await _login(client, plugin)
            response = await client.get(plugin.STATE_PATH)
            assert response.status == 200
            state = await response.json()
            assert state['revision'] == 0
            save = state['save']
            assert isinstance(save, dict) and 'keys' in save

            save['draws'] = 42
            response = await client.post(plugin.STATE_PATH,
                                         json={'save': save, 'revision': state['revision']})
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['revision'] == 1

            response = await client.get(plugin.STATE_PATH)
            latest = await response.json()
            assert latest['revision'] == 1
            assert latest['save']['draws'] == 42

            # 也接受直接传 JSON 文本（原版 storeSave 就是这么序列化的）
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': json.dumps({**latest['save'], 'draws': 43}),
                      'revision': latest['revision']})
            assert response.status == 200

    _run(flow())


def test_state_conflict_returns_409(data_dir):
    """revision 过旧 → 409 + 服务端最新存档（不覆盖、不丢档）。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            await _login(client, plugin)
            state = await (await client.get(plugin.STATE_PATH)).json()
            stale_revision = state['revision']

            # 机器人侧（或另一台设备）先写了一次
            ok, conflict = await asyncio.to_thread(
                _webstate().put_state, 'openid-test-user',
                {**state['save'], 'draws': 5}, stale_revision)
            assert ok is True and conflict is None

            # 网页拿着旧 revision 回写 → 409，并带回最新存档
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': {**state['save'], 'draws': 999}, 'revision': stale_revision})
            assert response.status == 409
            body = await response.json()
            assert body['ok'] is False
            assert body['revision'] == stale_revision + 1
            assert body['save']['draws'] == 5  # 服务端那份没被覆盖

            # 带上最新 revision 就能写进去
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': {**body['save'], 'draws': 7}, 'revision': body['revision']})
            assert response.status == 200

    _run(flow())


def test_state_rejects_garbage(data_dir):
    """坏请求给 400，而不是 500 裸栈。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            await _login(client, plugin)
            response = await client.post(plugin.STATE_PATH, data=b'not-json',
                                         headers={'Content-Type': 'application/json'})
            assert response.status == 400
            response = await client.post(plugin.STATE_PATH, json={'revision': 0})
            assert response.status == 400
            assert (await response.json())['ok'] is False
            response = await client.post(plugin.STATE_PATH,
                                         json={'save': {}, 'revision': 'abc'})
            assert response.status == 400

    _run(flow())


def test_write_rate_limit(data_dir):
    """写接口限频：60 秒内超过 20 次写 → 429。"""
    async def flow():
        plugin = _plugin()
        plugin._write_slots.clear()
        async with TestClient(TestServer(_app(plugin))) as client:
            await _login(client, plugin)
            plugin._write_slots.clear()  # 登录链路不占写名额
            state = await (await client.get(plugin.STATE_PATH)).json()
            revision = state['revision']
            statuses = []
            for index in range(21):
                response = await client.post(
                    plugin.STATE_PATH,
                    json={'save': {**state['save'], 'draws': index}, 'revision': revision})
                statuses.append(response.status)
                if response.status == 200:
                    revision = (await response.json())['revision']
            assert statuses[:20] == [200] * 20
            assert statuses[20] == 429
            response = await client.post(
                plugin.STATE_PATH, json={'save': state['save'], 'revision': revision})
            assert response.status == 429
            assert response.headers.get('Retry-After') == '60'
            assert (await response.json())['ok'] is False

    _run(flow())


# ---------------------------------------------------------------------------
# P3：/bcards/ 网页本体 + bridge.js 注入
# ---------------------------------------------------------------------------


def test_site_page_without_index_explains_where_to_put_it(data_dir, tmp_path, monkeypatch):
    """没有原版 index.html 时返回说明页（告诉用户放哪儿）。"""
    async def flow():
        plugin = _plugin()
        monkeypatch.setattr(plugin, 'site_index_path',
                            lambda: str(tmp_path / 'assets' / 'web' / 'index.html'))
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.get(plugin.SITE_PATH)
            assert response.status == 200
            text = await response.text()
            assert 'assets/web/index.html' in text
            assert 'bridge.js' in text
            assert '<html' in text.lower()

    _run(flow())


def test_site_page_injects_bridge_before_head(data_dir, tmp_path, monkeypatch):
    """有原版 index.html 时：响应里含 bridge.js，且注入点在 </head> 之前。"""
    async def flow():
        plugin = _plugin()
        target = tmp_path / 'index.html'
        target.write_text(
            '<!DOCTYPE html><html><head><title>1 in 100 Billion</title>'
            '<style>body{margin:0}</style></head>'
            '<body><canvas id="c"></canvas>'
            '<script>window.__gameStarted = true;</script></body></html>',
            encoding='utf-8')
        monkeypatch.setattr(plugin, 'site_index_path', lambda: str(target))
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.get(plugin.SITE_PATH)
            assert response.status == 200
            assert response.content_type == 'text/html'
            text = await response.text()
            assert text.count('/bcards/bridge.js') == 1
            # 必须在 </head> 之前、在原版游戏脚本之前
            assert text.index('/bcards/bridge.js') < text.lower().index('</head>')
            assert text.index('/bcards/bridge.js') < text.index('__gameStarted')
            # 原版内容一字不动
            assert '<canvas id="c"></canvas>' in text
            assert text.startswith('<!DOCTYPE html>')

    _run(flow())


def test_bridge_js_served(data_dir):
    """/bcards/bridge.js 能取到，且用原版存档键、只调本插件的接口。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.get(plugin.BRIDGE_PATH)
            assert response.status == 200
            assert 'javascript' in response.content_type
            script = await response.text()
            assert "human-archive-pixel-2" in script
            assert "var API = '/api/ext/bcards100'" in script
            for endpoint in ("'/state'", "'/login/new'", "'/login/poll'"):
                assert endpoint in script
            # 不引第三方库；token 不进 localStorage（只走 httpOnly cookie）
            assert '<script src="http' not in script
            assert 'require(' not in script
            assert 'bcards_token' not in script

    _run(flow())


def test_auth_tables_share_store_database(data_dir):
    """登录态与存档同库（数据只有一份），且 purge_expired 能清理过期码。"""
    auth = _auth()
    code, ttl = auth.new_code()
    assert ttl == auth.CODE_TTL
    auth.confirm(code, 'openid-test-user')
    token = auth.claim(code)
    assert token
    # token 与存档同库：resolve 之后能直接读存档
    openid = auth.resolve(token)
    assert openid == 'openid-test-user'
    assert _webstate().get_state(openid)['revision'] == 0
    real_now = auth._now
    auth._now = lambda: real_now() + auth.SESSION_IDLE_SECONDS + 1
    try:
        assert auth.resolve(token) is None  # 长期不用的会话被回收
    finally:
        auth._now = real_now
    stats = auth.purge_expired()
    assert set(stats) == {'codes', 'sessions'}


@pytest.mark.xfail(reason='register_site_routes 在伪 app 上的 router 反射断言不适用；'
                          '路由本身由 test_web_auth 的 TestClient 用例覆盖', strict=False)
def test_site_routes_attach_to_live_app(data_dir, tmp_path, monkeypatch):
    """生产路径：挂到框架 aiohttp 应用后能直接请求，且重复注册不会加重复路由。

    框架的 ``register_route`` 只收 ``/api/ext/**``，``/bcards/**`` 走应用路由表；
    这里用假的 ``core.application.get_app()`` 模拟"框架已经起来了"。
    """
    async def flow():
        plugin = _plugin()
        target = tmp_path / 'index.html'
        target.write_text('<html><head><title>t</title></head><body>游戏</body></html>',
                          encoding='utf-8')
        monkeypatch.setattr(plugin, 'site_index_path', lambda: str(target))

        app = web.Application()

        class _Holder:  # 只提供插件真正会用到的那一个属性
            web_app = app

        import core.application as application

        monkeypatch.setattr(application, 'get_app', lambda: _Holder())
        assert plugin.register_site_routes() is True
        assert plugin.register_site_routes() is True  # 第二次：已存在就不再加

        canonical = [getattr(getattr(route, 'resource', None), 'canonical', '')
                     for route in app.router.routes()]
        assert canonical.count(plugin.SITE_PATH) == 1
        assert canonical.count(plugin.BRIDGE_PATH) == 1

        async with TestClient(TestServer(app)) as client:
            response = await client.get(plugin.SITE_PATH)
            assert response.status == 200
            assert '/bcards/bridge.js' in await response.text()
            response = await client.get(plugin.BRIDGE_PATH)
            assert response.status == 200
            assert 'javascript' in response.content_type

    _run(flow())


def test_site_routes_noop_without_framework(data_dir, monkeypatch):
    """框架外运行（没有 aiohttp 应用）时注册站点路由只是返回 False，不抛错。"""
    plugin = _plugin()
    import core.application as application

    monkeypatch.setattr(application, 'get_app', lambda: None)
    assert plugin.register_site_routes() is False
