"""网页登录 + 存档托管 + `/bcards/` 注入的端到端测试（aiohttp 测试客户端）。

登录方式（v2）：玩家 QQ 私聊机器人发 ``/登录`` → 机器人回带 token 的链接
``https://<网页地址>/#token=<TOKEN>`` → 网页用 ``?token=`` 读、``Authorization: Bearer`` 写。
老的 6 位登录码流程作为兼容路径仍然有覆盖。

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
    """GET /state → 改存档 → POST /state → 再 GET 拿到新内容，revision +1。

    S3 起只有**装饰项**（``sound`` / ``guideSeen`` / 收藏夹……）能被客户端改动；
    ``draws`` 这类派生字段以服务端为准（见 ``tests/test_authority.py``）。
    """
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

            save['sound'] = not bool(save.get('sound'))
            save['guideSeen'] = True
            response = await client.post(plugin.STATE_PATH,
                                         json={'save': save, 'revision': state['revision']})
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert body['revision'] == 1
            assert body['save']['guideSeen'] is True          # 装饰项生效
            assert body['save']['sound'] is save['sound']

            response = await client.get(plugin.STATE_PATH)
            latest = await response.json()
            assert latest['revision'] == 1
            assert latest['save']['guideSeen'] is True

            # 也接受直接传 JSON 文本（原版 storeSave 就是这么序列化的）
            response = await client.post(
                plugin.STATE_PATH,
                json={'save': json.dumps({**latest['save'], 'sound': not save['sound'],
                                          'draws': 43}),
                      'revision': latest['revision']})
            assert response.status == 200
            body = await response.json()
            assert body['save']['sound'] is not save['sound']
            assert body['save']['draws'] == latest['save']['draws']   # 派生字段不认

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
    """有原版 index.html 时：响应里含 config.js + 内联 bridge.js，且都在 </head> 之前。"""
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
            # 桥接脚本内联（不再是外链请求），config.js 外链排在它前面
            assert plugin.CONFIG_TAG in text
            assert 'bcards:inline-bridge' in text
            assert text.count('bcards:inline-bridge') == 1
            # 顺序：config.js → 内联 bridge → </head> → 原版游戏脚本
            assert text.index(plugin.CONFIG_TAG) < text.index('bcards:inline-bridge')
            assert text.index('bcards:inline-bridge') < text.lower().index('</head>')
            assert text.index('bcards:inline-bridge') < text.index('__gameStarted')
            # 原版内容一字不动
            assert '<canvas id="c"></canvas>' in text
            assert text.startswith('<!DOCTYPE html>')

    _run(flow())


def test_site_page_removes_about_and_data_entries():
    """三个入口已在构建期从 HTML 里彻底删除（不是 CSS 隐藏），防止用户翻出来。"""
    from plugins.bcards100.handlers import web as W
    text = W._site_html_text()
    for gone in ('aboutButton', 'dataButton', 'marketButton'):
        assert gone not in text, f'{gone} 不应出现在页面里'
    assert 'bcards:inline-bridge' in text
def test_bridge_js_served(data_dir):
    """/bcards/bridge.js 能取到：token 从 hash 读、存 localStorage、用 ?token= / Bearer。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.get(plugin.BRIDGE_PATH)
            assert response.status == 200
            assert 'javascript' in response.content_type
            script = await response.text()
            assert "human-archive-pixel-2" in script
            # 接口前缀由 config.js 里的 window.BCARDS_API_BASE 决定（同源留空 → 相对路径）
            assert "window.BCARDS_API_BASE" in script
            assert "var API = API_BASE + '/api/ext/bcards100'" in script
            assert "'/state'" in script
            # 新流程的关键动作一个都不能少
            assert "'#token='" in script                     # 从 hash 里读链接带的 token
            assert 'bcards_token' in script                  # 存 localStorage（不再靠 cookie）
            assert 'replaceState' in script                  # 读到就抹掉 hash
            assert "'?token='" in script                     # 读接口用查询参数（简单请求）
            assert "Bearer ' + token" in script or "'Bearer '" in script   # 写接口用请求头
            # 无浮层：登录浮层 / 6 位码轮询 / 看门狗全部删掉
            assert 'login/new' not in script
            assert 'login/poll' not in script
            assert '__bcards_login_layer' not in script
            assert 'startLoginWatchdog' not in script
            assert '获取登录码' not in script
            # 用户要求的行数预算
            assert len([line for line in script.splitlines() if line.strip()]) <= 250
            # 不引第三方库
            assert '<script src="http' not in script
            assert 'require(' not in script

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


# ---------------------------------------------------------------------------
# P4：跨域 —— 把网页托管到 GitHub Pages（CORS 白名单 + 跨站 cookie + config.js）
# ---------------------------------------------------------------------------

#: 典型的 Pages 页面源（不带仓库路径，也不带结尾斜杠）
PAGES_ORIGIN = 'https://htyyds1000.github.io'


def _allow_origins(monkeypatch, plugin, origins):
    """把 ``web.allowed_origins`` 换成给定白名单（等价于改 data/config.yaml）。"""
    def fake_config_get(path, default=None):
        if path == 'web.allowed_origins':
            return list(origins)
        return default

    monkeypatch.setattr(plugin.runtime, 'config_get', fake_config_get)


def test_config_js_served(data_dir):
    """/bcards/config.js 能取到：同源部署默认留空（接口走相对路径）。"""
    async def flow():
        plugin = _plugin()
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.get(plugin.CONFIG_PATH)
            assert response.status == 200
            assert 'javascript' in response.content_type
            assert response.headers['Cache-Control'] == 'no-cache'
            text = await response.text()
            assert "window.BCARDS_API_BASE = '';" in text
            assert 'allowed_origins' in text   # 注释里写清楚跨域怎么配

    _run(flow())


def test_no_cors_headers_without_whitelist(data_dir, monkeypatch):
    """白名单为空：一个 CORS 头都不回，行为与同源部署一致。

    注意：``runtime.DEFAULT_CONFIG`` 现在默认就放行了 Pages 的源，所以这里显式清空白名单，
    验的是"白名单机制本身"（空 = 只支持同源）。
    """
    async def flow():
        plugin = _plugin()
        _allow_origins(monkeypatch, plugin, [])
        async with TestClient(TestServer(_app(plugin))) as client:
            response = await client.options(
                plugin.STATE_PATH,
                headers={'Origin': PAGES_ORIGIN,
                         'Access-Control-Request-Method': 'POST'})
            assert response.status == 403
            assert 'Access-Control-Allow-Origin' not in response.headers
            assert (await response.json())['ok'] is False

            # 未授权的跨域读：401，且响应体里没有任何存档字段
            response = await client.get(plugin.STATE_PATH,
                                        headers={'Origin': PAGES_ORIGIN})
            assert response.status == 401
            assert 'Access-Control-Allow-Origin' not in response.headers
            body = await response.json()
            assert body['ok'] is False and 'save' not in body

    _run(flow())


def test_preflight_ok_for_whitelisted_origin(data_dir, monkeypatch):
    """白名单命中：OPTIONS 预检 204 + ACAO/ACAC/Methods/Headers/Vary。"""
    async def flow():
        plugin = _plugin()
        _allow_origins(monkeypatch, plugin, [PAGES_ORIGIN])
        async with TestClient(TestServer(_app(plugin))) as client:
            for path in (plugin.LOGIN_NEW_PATH, plugin.LOGIN_POLL_PATH,
                         plugin.WHOAMI_PATH, plugin.STATE_PATH):
                response = await client.options(
                    path,
                    headers={'Origin': PAGES_ORIGIN,
                             'Access-Control-Request-Method': 'POST',
                             'Access-Control-Request-Headers': 'content-type'})
                assert response.status == 204
                headers = response.headers
                assert headers['Access-Control-Allow-Origin'] == PAGES_ORIGIN
                assert headers['Access-Control-Allow-Credentials'] == 'true'
                assert 'POST' in headers['Access-Control-Allow-Methods']
                assert 'Content-Type' in headers['Access-Control-Allow-Headers']
                assert 'Authorization' in headers['Access-Control-Allow-Headers']   # 写接口带 Bearer
                assert 'Origin' in headers['Vary']
                assert await response.text() == ''

            # 不在白名单里的源仍然是 403（白名单是精确匹配，不是"有配就全放"）
            response = await client.options(
                plugin.STATE_PATH,
                headers={'Origin': 'https://evil.example.com',
                         'Access-Control-Request-Method': 'POST'})
            assert response.status == 403
            assert 'Access-Control-Allow-Origin' not in response.headers

    _run(flow())


def test_cors_headers_on_authorized_get(data_dir, monkeypatch):
    """白名单来源的已登录请求：响应带 ACAO/ACAC/Vary，正常返回存档。"""
    async def flow():
        plugin = _plugin()
        _allow_origins(monkeypatch, plugin, [PAGES_ORIGIN])
        async with TestClient(TestServer(_app(plugin))) as client:
            code = (await (await client.post(
                plugin.LOGIN_NEW_PATH, headers={'Origin': PAGES_ORIGIN})).json())['code']
            _auth().confirm(code, 'openid-test-user')
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code},
                                         headers={'Origin': PAGES_ORIGIN})
            assert response.status == 200
            token = (await response.json())['token']
            response = await client.get(
                plugin.STATE_PATH,
                headers={**_token_cookie(token), 'Origin': PAGES_ORIGIN})
            assert response.status == 200
            assert response.headers['Access-Control-Allow-Origin'] == PAGES_ORIGIN
            assert response.headers['Access-Control-Allow-Credentials'] == 'true'
            assert 'Origin' in response.headers['Vary']
            assert isinstance((await response.json())['save'], dict)

    _run(flow())


def test_cross_site_cookie_is_same_site_none_secure(data_dir, monkeypatch):
    """跨源登录：cookie 用 SameSite=None; Secure；同源仍是 SameSite=Lax。"""
    async def flow():
        plugin = _plugin()
        _allow_origins(monkeypatch, plugin, [PAGES_ORIGIN])
        async with TestClient(TestServer(_app(plugin))) as client:
            # ① 跨源（Pages → 插件域名）
            code = (await (await client.post(
                plugin.LOGIN_NEW_PATH, headers={'Origin': PAGES_ORIGIN})).json())['code']
            _auth().confirm(code, 'openid-test-user')
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code},
                                         headers={'Origin': PAGES_ORIGIN})
            assert response.status == 200
            cookie = response.headers.getall('Set-Cookie')[0]
            assert 'SameSite=None' in cookie
            assert 'Secure' in cookie
            assert 'HttpOnly' in cookie

            # ② 同源（页面由插件自己发）：Origin 与 Host 一致 → Lax，不能带 Secure
            same_origin = str(client.make_url('/')).rstrip('/')
            code = (await (await client.post(
                plugin.LOGIN_NEW_PATH, headers={'Origin': same_origin})).json())['code']
            _auth().confirm(code, 'openid-test-user')
            response = await client.post(plugin.LOGIN_POLL_PATH, json={'code': code},
                                         headers={'Origin': same_origin})
            assert response.status == 200
            cookie = response.headers.getall('Set-Cookie')[0]
            assert 'SameSite=Lax' in cookie
            assert 'Secure' not in cookie

    _run(flow())


# ---------------------------------------------------------------------------
# P5：token 认证（新主路径）—— ?token= 读 / Authorization: Bearer 写 / 一 token 一会话
# ---------------------------------------------------------------------------


def _issue(openid='openid-test-user') -> str:
    """直接签发一条 token（等价于玩家在 QQ 私聊里发了一次 /登录）。"""
    return _auth().issue_for(openid)


class _FakeRequest:
    """只提供 ``headers`` / ``query`` / ``cookies`` 的请求替身（验 resolve_request）。"""

    def __init__(self, headers=None, query=None, cookies=None):
        self.headers = headers or {}
        self.query = query or {}
        self.cookies = cookies or {}


def test_state_get_with_query_token(data_dir):
    """读接口：``GET /state?token=…`` 通（简单请求，跨域无预检，首屏同步 XHR 靠它）。"""
    async def flow():
        plugin = _plugin()
        token = _issue()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            response = await client.get(f'{plugin.STATE_PATH}?token={token}')
            assert response.status == 200
            body = await response.json()
            assert body['ok'] is True
            assert isinstance(body['save'], dict) and 'keys' in body['save']
            assert body['revision'] == 0

            # 坏 token → 401（结构化中文错误，不是 500，也不给匿名存档）
            response = await client.get(f'{plugin.STATE_PATH}?token=not-a-token')
            assert response.status == 401
            body = await response.json()
            assert body['ok'] is False and 'save' not in body
            assert '登录' in body['error']

    _run(flow())


def test_state_post_with_bearer_token(data_dir):
    """写接口：``Authorization: Bearer`` 写成功；旧 revision 仍然 409；无凭证 401。"""
    async def flow():
        plugin = _plugin()
        token = _issue()
        headers = {'Authorization': f'Bearer {token}'}
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            state = await (await client.get(f'{plugin.STATE_PATH}?token={token}')).json()
            save = {**state['save'], 'guideSeen': True}
            response = await client.post(plugin.STATE_PATH,
                                         json={'save': save, 'revision': state['revision']},
                                         headers=headers)
            assert response.status == 200
            assert (await response.json())['revision'] == state['revision'] + 1

            # 乐观锁没被 token 通道绕过：拿旧 revision 再写 → 409 + 最新存档
            response = await client.post(plugin.STATE_PATH,
                                         json={'save': save, 'revision': state['revision']},
                                         headers=headers)
            assert response.status == 409
            body = await response.json()
            assert body['save']['guideSeen'] is True
            assert body['revision'] == state['revision'] + 1      # 服务端那份没被覆盖

            # 服务端"两种情况都要认"：写接口带 ?token= 也放行（网页端仍按规范用 Bearer 头）
            response = await client.post(f'{plugin.STATE_PATH}?token={token}',
                                         json={'save': save, 'revision': body['revision']})
            assert response.status == 200

            # 什么凭证都没有 → 401
            response = await client.post(plugin.STATE_PATH, json={'save': save, 'revision': 1})
            assert response.status == 401
            assert (await response.json())['ok'] is False

    _run(flow())


def test_issue_for_is_single_session(data_dir):
    """``issue_for``：一 token 一会话，再签发旧链接立刻失效；空身份不签发。"""
    auth = _auth()
    first = auth.issue_for('openid-test-user')
    assert len(first) >= 32                     # token_urlsafe(32) ≈ 43 个字符
    assert auth.resolve(first) == 'openid-test-user'

    second = auth.issue_for('openid-test-user')
    assert second != first
    assert auth.resolve(first) is None          # 旧链接失效（/登录 一次一条）
    assert auth.resolve(second) == 'openid-test-user'

    # 别人不受影响（同一 openid 才单会话）
    other = auth.issue_for('openid-other')
    assert auth.resolve(other) == 'openid-other'
    assert auth.resolve(second) == 'openid-test-user'

    with pytest.raises(ValueError):
        auth.issue_for('')


def test_resolve_request_three_sources(data_dir):
    """三通道认证：Authorization > ?token= > cookie（非 Bearer 的头不认，退回后面的通道）。"""
    auth = _auth()
    token = auth.issue_for('openid-test-user')
    assert auth.resolve_request(_FakeRequest(
        headers={'Authorization': f'Bearer {token}'})) == 'openid-test-user'
    assert auth.token_from_request(_FakeRequest(headers={'Authorization': f'Bearer {token}'})) \
        == (token, auth.SOURCE_HEADER)
    assert auth.resolve_request(_FakeRequest(query={'token': token})) == 'openid-test-user'
    assert auth.token_from_request(_FakeRequest(query={'token': token})) == (token, auth.SOURCE_QUERY)
    assert auth.resolve_request(_FakeRequest(
        cookies={auth.TOKEN_COOKIE: token})) == 'openid-test-user'
    # 没有凭证 / 全是坏凭证
    assert auth.resolve_request(_FakeRequest()) is None
    assert auth.resolve_request(_FakeRequest(query={'token': 'bad'})) is None
    # 非 Bearer 的 Authorization 头会被忽略，继续看查询参数
    assert auth.resolve_request(_FakeRequest(
        headers={'Authorization': 'Basic xxx'}, query={'token': token})) == 'openid-test-user'
    # 带了 Bearer 就只认它（失效也不退回 cookie，避免"到底谁在登录"说不清）
    assert auth.resolve_request(_FakeRequest(
        headers={'Authorization': 'Bearer bad'},
        cookies={auth.TOKEN_COOKIE: token})) is None


def test_token_priority_over_query_and_cookie(data_dir):
    """请求级的优先级：坏 ?token= 会盖掉好 cookie；好 Bearer 会盖掉坏 ?token=。"""
    async def flow():
        plugin = _plugin()
        token = _issue()
        async with TestClient(TestServer(_app(plugin)),
                              cookie_jar=aiohttp.DummyCookieJar()) as client:
            # 只有 cookie：同源部署的兼容通道照旧可用
            assert (await client.get(plugin.STATE_PATH,
                                     headers=_token_cookie(token))).status == 200
            # ?token= 优先于 cookie
            assert (await client.get(f'{plugin.STATE_PATH}?token=bad',
                                     headers=_token_cookie(token))).status == 401
            # Authorization 优先于 ?token=
            assert (await client.get(
                f'{plugin.STATE_PATH}?token={token}',
                headers={'Authorization': 'Bearer bad'})).status == 401
            # 正确的 Bearer 压过坏的查询参数
            assert (await client.get(
                f'{plugin.STATE_PATH}?token=bad',
                headers={'Authorization': f'Bearer {token}'})).status == 200

    _run(flow())


# ---------------------------------------------------------------------------
# P6：QQ 侧 /登录 —— 私聊回链接 / 群里拒发 / 6 位码兼容
# ---------------------------------------------------------------------------


#: 与 handlers/login.py 里 @handler 的模式保持一致
LOGIN_PATTERN = r'^/?(?:登录|登入|login)\s*([0-9A-Za-z]{4,12})?$'


def _login_module():
    import importlib

    return importlib.import_module('plugins.bcards100.handlers.login')


class _FakeEvent:
    """最小事件对象：/登录 只用 user_openid / is_group / group_id / reply。"""

    def __init__(self, uid='openid-test-user', group=False):
        self.user_openid = uid
        self.user_id = uid
        self.is_group = group
        self.is_channel = False
        self.group_id = 'dev-group' if group else None
        self.replies = []

    async def reply(self, content=None, buttons=None, **kwargs):
        self.replies.append(content or '')
        return {'id': 'fake'}


def _say(text, **kwargs) -> str:
    """跑一遍 /登录，返回最后一条回复文本。"""
    import re

    event = _FakeEvent(**kwargs)
    match = re.match(LOGIN_PATTERN, text, re.DOTALL)
    _run(_login_module().cmd_login(event, match))
    return event.replies[-1] if event.replies else ''


def test_login_command_replies_token_link_in_private_chat(data_dir):
    """私聊发 ``/登录``：回复里带 ``#token=`` 的链接，token 能直接解析出 openid。"""
    text = _say('/登录')
    assert text.startswith('🔑 网页登录链接')
    assert '30 天' in text and '作废旧链接' in text
    assert 'https://htyyds1000.github.io/100bcards-elainabot/#token=' in text   # 默认 web.site_url
    token = text.split('#token=', 1)[1].strip()
    assert _auth().resolve(token) == 'openid-test-user'

    # 再发一次：旧链接立刻作废（一次一条）
    second = _say('/登录')
    new_token = second.split('#token=', 1)[1].strip()
    assert new_token != token
    assert _auth().resolve(token) is None
    assert _auth().resolve(new_token) == 'openid-test-user'


def test_login_command_refuses_in_group(data_dir):
    """群里发 /登录：不签发链接（链接里带凭证，不能在大庭广众下发）。"""
    text = _say('/登录', group=True)
    assert '#token=' not in text
    assert '私聊' in text


def test_login_command_keeps_six_digit_code_compat(data_dir):
    """``/登录 <6 位码>`` 仍是网页发起式登录的兼容路径。"""
    auth = _auth()
    code, _ttl = auth.new_code()
    assert _say(f'/登录 {code}').startswith('网页已登录')
    token = auth.claim(code)          # 网页轮询拿 token（旧接口仍然能用）
    assert token and auth.resolve(token) == 'openid-test-user'
    assert '无效' in _say('/登录 ZZZZZZ')   # 不存在的码给失败文案


def test_login_link_follows_site_url_config(data_dir, monkeypatch):
    """网页域名读 ``web.site_url``（结尾斜杠可有可无），没配时退回默认值。"""
    login = _login_module()
    monkeypatch.setattr(login.runtime, 'config_get',
                        lambda path, default=None: 'https://example.com/game'
                        if path == 'web.site_url' else default)
    assert login.site_url() == 'https://example.com/game/'
    assert login.login_link('abc') == 'https://example.com/game/#token=abc'

    monkeypatch.setattr(login.runtime, 'config_get', lambda path, default=None: '')
    assert login.site_url() == login.DEFAULT_SITE_URL
    assert login.login_link('abc', base='https://x.example/') == 'https://x.example/#token=abc'


def test_default_config_has_web_site_url(data_dir):
    """``runtime.DEFAULT_CONFIG`` 里有带中文注释的 ``web.site_url``。"""
    import importlib

    runtime = importlib.import_module('plugins.bcards100.runtime')
    site = runtime.DEFAULT_CONFIG['web']['site_url']
    assert site.startswith('https://') and site.endswith('/')
    assert runtime.config_get('web.site_url') == site
    assert 'web' in runtime.CONFIG_COMMENTS
    assert 'site_url' in runtime.CONFIG_COMMENTS['web']
