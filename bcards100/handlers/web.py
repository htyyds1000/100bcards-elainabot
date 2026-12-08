"""Web 预览页、预览接口，以及网页端登录 + 存档托管（P1/P2/P3）。

* 页面：``register_page(key='bcards100')`` → ``assets/panel.html``
* 接口：``GET /api/ext/bcards100/preview``
    - ``?id=0017252811549-0329&age=329&width=760`` → ``image/png``
    - ``?id=...&format=json`` → ``application/json``（完整字段 + base64 图）
    - ``?count=10&seed=42`` → 随机 10 张，返回 JSON 列表
* 接口：``GET /api/ext/bcards100/status`` → 模块就绪状态 / 缓存 / 配置
* 网页端登录（v2：**私聊 ``/登录`` 拿带 token 的链接**，见 :mod:`handlers.login`）：
    - ``GET  /api/ext/bcards100/state?token=<TOKEN>``  → 读存档（**简单请求，无预检**，
      所以网页首屏能用同步 XHR 预取）
    - ``POST /api/ext/bcards100/state`` + ``Authorization: Bearer <TOKEN>`` → 写存档
      （异步请求，预检白名单里已放行 ``Authorization``）
    - 兼容：``POST /api/ext/bcards100/login/new`` + ``/login/poll``（6 位码网页发起式登录）
    - ``GET  /api/ext/bcards100/login/whoami``   → ``{openid(掩码), user_id(完整 openid), cards}``，
      未登录 401（``user_id`` 供网页拼 QQ 头像地址）
* **插件总开关**（``enabled: false``）：所有 ``/api/ext/bcards100/**`` 回 **503** +
  ``{"ok": false, "reason": "disabled", "error": "插件已关闭，网页暂不可用"}``；
  ``GET /bcards/`` 直接回一页静态"插件已关闭"（HTTP 200、不注入 bridge、不读 7MB 页面、
  页面带 ``data-bcards="disabled"``）。见 :func:`is_disabled` / :func:`disabled_page`。
* **认证三通道**（优先级 ``Authorization`` > ``?token=`` > cookie，见
  :func:`game.auth.token_from_request`）：不用 cookie 做跨域会话 —— iOS Safari
  默认阻止第三方 cookie，所以主路径是"URL 里的 token / Authorization 头"。
  cookie 通道保留给同源部署（``/login/poll`` 仍会下发 ``httpOnly`` cookie）。
* 存档托管（服务端 sqlite 是唯一权威来源）：
    - ``GET  /api/ext/bcards100/state``          → ``{save, revision}``
    - ``POST /api/ext/bcards100/state``          → 200 / **409**（附最新 ``save, revision``）
* 网页本体：``GET /bcards/``（返回用户自己放的原版 index.html，并在 ``</head>`` 前注入
  ``bridge.js``）、``GET /bcards/bridge.js``、``GET /bcards/config.js``。
* 跨域（把网页托管到 GitHub Pages）：接口按配置 ``web.allowed_origins`` 白名单回
  ``Access-Control-Allow-Origin`` + ``Allow-Credentials``，``OPTIONS`` 预检回 204；
  来自其它源时 token cookie 用 ``SameSite=None; Secure``（同源仍是 ``Lax``）。
  没配白名单 = 空列表 = 只支持同源，行为与以前完全一致。

token 绝不写日志；cookie 通道之外它只出现在用户手里的链接（hash 片段）与
``?token=`` 查询参数里。``key`` 必须全局唯一，``main.on_unload`` 会调用
:func:`unregister` 注销页面与路由。
"""

from __future__ import annotations

import hashlib

import asyncio
import base64
import json
import os
import sys
import time

from aiohttp import web

from core.plugin.web_pages import register_page, register_route, unregister_page, unregister_route

from .. import runtime
from ..game import api, auth, data as game_data, store, webstate
from ..render import service
from . import texts

PAGE_KEY = 'bcards100'
PREVIEW_PATH = '/api/ext/bcards100/preview'
STATUS_PATH = '/api/ext/bcards100/status'

# ---- 网页端登录 / 存档托管 -------------------------------------------------
LOGIN_NEW_PATH = '/api/ext/bcards100/login/new'
LOGIN_POLL_PATH = '/api/ext/bcards100/login/poll'
WHOAMI_PATH = '/api/ext/bcards100/login/whoami'
STATE_PATH = '/api/ext/bcards100/state'
#: 原版网页（用户自己放）与桥接脚本
SITE_PATH = '/bcards/'
BRIDGE_PATH = '/bcards/bridge.js'
#: 接口地址小配置（同源部署留空，托管到 GitHub Pages 时填插件 https 域名）
CONFIG_PATH = '/bcards/config.js'
#: config.js 在页面里的外链标签（build_site.py 与运行时注入共用同一份写法）
CONFIG_TAG = '<script src="config.js"></script>'
#: 三个站点路径（/bcards/ 页面、桥接脚本、接口地址配置）
SITE_PATHS = (SITE_PATH, BRIDGE_PATH, CONFIG_PATH)
# 桥接脚本**内联**注入（原来是 <script src="/bcards/bridge.js">，容易被代理/浏览器
# 缓存成旧版本，导致"改了没生效"）。内联后 HTML 的 ETag 会随脚本变化，天然无缓存问题。
BRIDGE_SRC_MARK = '/bcards/bridge.js'
#: 登录态 cookie 的有效期：30 天（服务端另按 SESSION_IDLE_SECONDS 回收）
COOKIE_MAX_AGE = 30 * 24 * 3600
#: 写接口限频：每个 openid 在 WRITE_WINDOW 秒内最多 WRITE_LIMIT 次
WRITE_LIMIT = 20
WRITE_WINDOW = 60.0
#: 原版存档键（与原版 ``STORE`` 完全一致，bridge 也用它）
SAVE_KEY = 'human-archive-pixel-2'

#: 预览页允许的宽度（与前端下拉框一致）
WIDTHS = (640, 760, 900, 1080)

#: 跨域预检（OPTIONS）返回的固定内容：bridge.js 会发 GET 与"带 Authorization 的 JSON POST"
CORS_METHODS = 'GET, POST, OPTIONS'
#: 写接口用 ``Authorization: Bearer <token>``，所以这个头必须在白名单里，
#: 否则浏览器会在预检阶段就把 POST 拦掉（报"不被允许的请求头"）。
CORS_HEADERS = 'Content-Type, Authorization'
#: 让浏览器把预检结果缓存 10 分钟，省掉每次写存档前的一次 OPTIONS
CORS_MAX_AGE = '600'


def register() -> None:
    """注册 Web 面板页面与 ``/bcards/`` 站点路由（导入期调用，必须早于任何请求）。"""
    register_page(
        key=PAGE_KEY,
        label='1000亿分之一',
        source='plugin',
        source_name='bcards100',
        html_file=runtime.resource_path('assets/panel.html'),
        icon='image',
    )
    _register_site_routes()


def unregister() -> None:
    """注销页面与路由（``on_unload`` 调用）。"""
    unregister_page(PAGE_KEY)
    unregister_route('GET', PREVIEW_PATH)
    unregister_route('GET', STATUS_PATH)
    for method, path in (
        ('POST', LOGIN_NEW_PATH),
        ('POST', LOGIN_POLL_PATH),
        ('GET', WHOAMI_PATH),
        ('GET', STATE_PATH),
        ('POST', STATE_PATH),
        ('OPTIONS', LOGIN_NEW_PATH),
        ('OPTIONS', LOGIN_POLL_PATH),
        ('OPTIONS', WHOAMI_PATH),
        ('OPTIONS', STATE_PATH),
    ):
        unregister_route(method, path)
    # /bcards/ 与 /bcards/bridge.js 挂在 aiohttp 应用路由上（框架只收 /api/ext/**），
    # aiohttp 不支持安全地"摘掉"已注册路由，所以保留：插件重新加载后会复用它们，
    # 插件卸载后由 :func:`_dispatch_current` 回 503。


# ---------------------------------------------------------------------------
# 插件总开关（``enabled: false``）：网页端要给**明确的一页提示**，不能黑屏 / 报错
# ---------------------------------------------------------------------------
# 关掉插件后：
#   * ``/api/ext/bcards100/**`` 一律 503 + ``{"ok":false,"reason":"disabled",...}``
#     （``reason`` 是给 bridge.js 用的机器可读标记，网页据此区分"插件关闭"和"网络不通"）；
#   * ``/bcards/`` 直接返回一页静态说明（HTTP **200**，避免浏览器把它当错误页，
#     也避免白等 7MB 的原版页面下载）——页面里带 ``data-bcards="disabled"`` 便于排查。
#: 关闭时的机器可读原因（前端 bridge.js 认这个值）
DISABLED_REASON = 'disabled'
#: 关闭时的中文说明（接口与静态页共用同一句）
DISABLED_ERROR = '插件已关闭，网页暂不可用'


def is_disabled() -> bool:
    """插件总开关是否已关闭；读配置失败时按"开着"处理（配置抖动不该把网页锁死）。"""
    try:
        return not runtime.enabled()
    except Exception:
        runtime.log.warning('读取插件总开关失败，按"已开启"处理')
        return False


def disabled_response() -> web.Response:
    """关闭状态下所有接口的统一响应：503 + 结构化 JSON（登录/状态/预览都一样）。

    ``ensure_ascii=False``：中文原样输出（默认会被转成 ``\\uXXXX``），
    运维 ``curl`` 一眼就能看懂，不用再找工具解码。
    """
    return web.json_response(
        {'ok': False, 'reason': DISABLED_REASON, 'error': DISABLED_ERROR}, status=503,
        dumps=lambda payload: json.dumps(payload, ensure_ascii=False))


def _png_base64(png: bytes) -> str:
    return base64.b64encode(png).decode('ascii')


def _width_of(value, default=None):
    """解析宽度参数，非法值退回配置默认。"""
    try:
        width = int(value)
    except (TypeError, ValueError):
        width = int(default or service.settings()['card_width'])
    return max(320, min(1440, width))


def _resolve(params) -> tuple[dict | None, str | None]:
    """按 ``id`` / ``age`` 参数还原一张卡；返回 (person, 错误说明)。"""
    raw_id = (params.get('id') or '').strip()
    if not raw_id:
        return None, texts.PREVIEW_NO_ID
    parsed = api.parse_card_query(raw_id)
    if parsed is None:
        return None, texts.PREVIEW_BAD_ID.format(value=raw_id)
    person_id, age = parsed
    raw_age = (params.get('age') or '').strip()
    if raw_age:
        try:
            age = int(raw_age)
        except ValueError:
            return None, texts.PREVIEW_BAD_AGE.format(value=raw_age)
    if age is None:
        age = 0
    person = api.person_of(f'{person_id}:{age}')
    if person is None:
        return None, texts.PREVIEW_NO_CARD.format(value=f'{person_id}:{age}')
    return person, None


def _card_payload(person: dict, png: bytes | None, width: int) -> dict:
    """接口返回的卡数据（字段全给，方便前端表格展示）。"""
    return {
        'fields': api.card_fields(person),
        'width': width,
        'image': f'data:image/png;base64,{_png_base64(png)}' if png else None,
        'bytes': len(png or b''),
    }


async def handle_preview(request: web.Request):
    """预览接口：默认返回 PNG，``format=json`` 或 ``count>1`` 时返回 JSON。"""
    params = request.query
    width = _width_of(params.get('width'))
    use_cache = (params.get('cache') or '1') not in ('0', 'false', 'no')
    want_json = (params.get('format') or '').lower() == 'json'
    try:
        count = int(params.get('count') or 0)
    except ValueError:
        count = 0
    try:
        if count > 0:
            return await _random_batch(count, params.get('seed'), width)
        person, error = _resolve(params)
        if error:
            return web.json_response({'ok': False, 'error': error}, status=400)
        collect_index = params.get('collect')
        try:
            collect_index = int(collect_index) if collect_index else None
        except ValueError:
            collect_index = None
        png = await asyncio.to_thread(
            service.render_card_png, person, width,
            collect_index=collect_index, use_cache=use_cache,
        )
        if want_json:
            payload = _card_payload(person, png, width)
            payload['ok'] = True
            return web.json_response(payload)
        return web.Response(body=png, content_type='image/png',
                            headers={'Cache-Control': 'no-store'})
    except Exception as error:  # 预览页出错也要给结构化信息，方便排查
        runtime.log.exception('预览接口失败')
        return web.json_response({'ok': False, 'error': str(error)}, status=500)


async def _random_batch(count: int, seed, width: int) -> web.Response:
    """随机 ``count`` 张卡（批量出图，审不同文化/时代的像素场景）。"""
    count = max(1, min(24, int(count)))
    seed = str(seed or int(time.time() * 1000))
    persons = await asyncio.to_thread(_draw_random, count, seed)
    cards = []
    for person in persons:
        png = await asyncio.to_thread(service.render_card_png, person, width, use_cache=True)
        cards.append(_card_payload(person, png, width))
    return web.json_response({'ok': True, 'seed': seed, 'count': len(cards), 'cards': cards})


def _draw_random(count: int, seed: str):
    persons = []
    for index in range(count):
        person = api.random_person(f'{seed}:{index}', index)
        if person:
            persons.append(person)
    return persons


# ---------------------------------------------------------------------------
# 跨域（把网页托管到 GitHub Pages）：CORS 白名单 + 跨站 cookie
# ---------------------------------------------------------------------------
# 页面搬到 Pages 之后，网页和接口**不同源**：浏览器要求接口明确回
#   Access-Control-Allow-Origin: <页面的源>   （带 cookie 时不能用 ``*``，必须精确匹配）
#   Access-Control-Allow-Credentials: true
#   Vary: Origin                              （否则缓存会把 A 源的响应喂给 B 源）
# 并且 token cookie 必须是 ``SameSite=None; Secure``，否则浏览器既不带 cookie 也不给读响应。
#
# 白名单读 ``web.allowed_origins``（**不写进** runtime.DEFAULT_CONFIG，用 .get 带默认值）：
# 不配置就是空列表 → 一个 CORS 头都不回 → 与以前一样只支持同源部署。
# 想开 Pages，在 data/config.yaml 里加：
#   web:
#     allowed_origins:
#       - https://<用户名>.github.io      # 注意：是"源"，不带仓库路径、不带结尾斜杠


def _allowed_origins() -> set:
    """``web.allowed_origins`` 白名单（精确匹配的 origin 字符串集合）。"""
    try:
        raw = runtime.config_get('web.allowed_origins', [])
    except Exception:            # 配置坏了也不能让接口挂掉，退化回"只支持同源"
        runtime.log.warning('读取 web.allowed_origins 失败，按空白名单处理')
        return set()
    if isinstance(raw, str):
        raw = raw.replace(',', ' ').split()
    origins: set = set()
    if isinstance(raw, (list, tuple, set)):
        for item in raw:
            text = str(item or '').strip().rstrip('/')
            if text:
                origins.add(text)
    return origins


def _origin_of(request: web.Request) -> str:
    """请求带的 ``Origin``（没有就返回空串）。"""
    return (request.headers.get('Origin') or '').strip().rstrip('/')


def _allowed_origin(request: web.Request) -> str:
    """命中白名单时返回该 origin，否则返回空串（= 不回任何 CORS 头）。"""
    origin = _origin_of(request)
    if not origin:
        return ''
    return origin if origin in _allowed_origins() else ''


def _origin_host(origin: str) -> str:
    """``https://a.b:443`` → ``a.b:443``（只留 host[:port]，用于判断是否同源）。"""
    text = str(origin or '').strip()
    if '//' in text:
        text = text.split('//', 1)[1]
    return text.split('/', 1)[0].lower()


def _cross_site(request: web.Request) -> bool:
    """请求是否来自"另一个源"——决定 token cookie 用 ``None; Secure`` 还是 ``Lax``。

    这里只比 ``Origin`` 的 host 与 ``Host`` 头（不比 scheme：反代后面 scheme 常被改写，
    而 SameSite 只看站点，不看 https/http）。
    """
    origin = _origin_of(request)
    if not origin:
        return False
    host = (request.headers.get('Host') or '').strip().lower()
    if not host:
        return True
    return _origin_host(origin) != host


def _apply_cors(request: web.Request, response: web.Response) -> web.Response:
    """给响应补 CORS 头（只有命中白名单的 origin 才补，避免把接口变成公开接口）。"""
    origin = _allowed_origin(request)
    if not origin:
        return response
    response.headers['Access-Control-Allow-Origin'] = origin
    response.headers['Access-Control-Allow-Credentials'] = 'true'
    response.headers['Vary'] = 'Origin'
    return response


def _cors_wrap(handler):
    """给处理函数统一套上"插件总开关闸门 + 回程补 CORS 头"（401/403/409/429/503 也一样补）。

    关掉插件时这里直接短路成 503：所有 ``/api/ext/bcards100/**`` 接口行为一致，
    而且**照样带上 CORS 头**——否则托管在 GitHub Pages 的网页读不到那段 JSON，
    只能退化显示"连不上服务器"这种含糊文案。
    """

    async def wrapped(request: web.Request):
        if request.method != 'OPTIONS' and is_disabled():
            # 预检（OPTIONS）故意放行：浏览器先要过预检才会发真正的请求，
            # 预检也被 503 的话页面只会看到 CORS 报错，看不到"插件已关闭"。
            return _apply_cors(request, disabled_response())
        response = await handler(request)
        if isinstance(response, web.Response):
            return _apply_cors(request, response)
        return response

    wrapped.__name__ = getattr(handler, '__name__', 'cors_wrapped')
    wrapped.__doc__ = handler.__doc__
    return wrapped


@register_route('GET', PREVIEW_PATH)
@_cors_wrap
async def api_preview(request: web.Request):
    """``GET /api/ext/bcards100/preview``（需要面板登录）。"""
    return await handle_preview(request)


@register_route('GET', STATUS_PATH)
@_cors_wrap
async def api_status(request: web.Request):
    """插件自检信息：模块就绪状态、存档统计、缓存。"""
    from ..game import store

    payload = {
        'ok': True,
        'plugin': texts.BRAND,
        'modules': api.module_ready(),
        'render': service.settings(),
        'cache': service.cache_stats(),
        'widths': list(WIDTHS),
        'rarities': [item.get('key') for item in game_data.RARITIES],
        'save': await asyncio.to_thread(store.stats),
    }
    try:
        payload['config'] = runtime.config()
    except Exception:
        payload['config'] = {}
    return web.json_response(payload)


# ---------------------------------------------------------------------------
# 网页端登录（兼容路径）：网页要 6 位码 → QQ 里 /登录 <码> → 网页轮询换 token
#
# 主路径已经改成"QQ 私聊发 /登录 → 机器人回带 token 的链接"（见 handlers/login.py），
# 这三条接口保留是为了老链接、老脚本和"网页发起式登录"还能用。
# ---------------------------------------------------------------------------


def _error(message: str, status: int) -> web.Response:
    """统一的 JSON 错误响应（浏览器永远拿到结构化错误，不是裸栈）。"""
    return web.json_response({'ok': False, 'error': message}, status=status)


async def _read_json(request: web.Request):
    """读 JSON 请求体：合法对象 → dict，空 body → ``{}``，坏 JSON → ``None``。"""
    try:
        raw = await request.text()
    except Exception:
        return None
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _set_token_cookie(response: web.Response, token: str,
                      cross_site: bool = False) -> web.Response:
    """把 token 写进 ``httpOnly`` cookie（**同源部署的兼容通道**）。

    主路径（GitHub Pages + 插件域名这种跨域部署）不用 cookie：iOS Safari 默认阻止
    第三方 cookie，所以网页用链接里的 token（localStorage）→ ``?token=`` / ``Bearer``。
    这里仍然下发 cookie，让"页面由插件自己发"的同源部署一切照旧。

    ``cross_site=True``（请求来自 GitHub Pages 等其它源）时必须 ``SameSite=None; Secure``：
    SameSite 默认的 ``Lax`` 在跨站 XHR 里根本不会被带上。
    """
    kwargs = {'max_age': COOKIE_MAX_AGE, 'path': '/', 'httponly': True}
    if cross_site:
        kwargs['samesite'] = 'None'
        kwargs['secure'] = True
    else:
        kwargs['samesite'] = 'Lax'
    response.set_cookie(auth.TOKEN_COOKIE, token, **kwargs)
    return response


def _clear_token_cookie(response: web.Response,
                        cross_site: bool = False) -> web.Response:
    """清掉失效的 cookie，避免浏览器一直带着死 token。"""
    try:
        kwargs = {'path': '/'}
        if cross_site:            # 属性与下发时保持一致，跨域下才能真正删掉
            kwargs['samesite'] = 'None'
            kwargs['secure'] = True
        response.del_cookie(auth.TOKEN_COOKIE, **kwargs)
    except Exception:
        pass
    return response


async def _current_user(request: web.Request):
    """解出请求里的 openid；未登录返回 ``(None, 401 响应)``。

    认证三通道（优先级由 :func:`game.auth.token_from_request` 决定）::

        Authorization: Bearer <token>   ← 写接口用（异步请求，允许预检）
        ?token=<token>                  ← 读接口用（简单请求，无预检，可同步 XHR）
        Cookie: bcards_token=<token>    ← 同源部署的兼容通道

    token 的读取放在事件循环里（只是读属性），校验/续期落库走线程池。
    """
    cross_site = _cross_site(request)
    token, _source = auth.token_from_request(request)
    openid = None
    if token:
        try:
            openid = await asyncio.to_thread(auth.resolve, token)
        except Exception:
            runtime.log.exception('登录态校验失败')
            return None, _error('登录态校验失败，请稍后再试', 500)
    if not openid:
        # 未授权的跨域请求同样是 401：只回一句错误说明，不带任何存档字段
        return None, _clear_token_cookie(
            _error('未登录或登录已失效：请在 QQ 私聊里给我发 /登录，再点它回复的链接打开网页', 401),
            cross_site)
    return openid, None


@register_route('POST', LOGIN_NEW_PATH, auth=False)
@_cors_wrap
async def api_login_new(request: web.Request):
    """``POST /login/new``：签发一个 6 位登录码（5 分钟有效）。"""
    try:
        code, expires_in = await asyncio.to_thread(auth.new_code)
    except Exception:
        runtime.log.exception('登录码签发失败')
        return _error('登录码签发失败，请稍后再试', 500)
    return web.json_response({'ok': True, 'code': code, 'expires_in': expires_in})


@register_route('POST', LOGIN_POLL_PATH, auth=False)
@_cors_wrap
async def api_login_poll(request: web.Request):
    """``POST /login/poll``：码已确认 → 签发 token（``Set-Cookie``）；未确认 202；作废 410。"""
    payload = await _read_json(request)
    if payload is None:
        return _error('请求体不是合法 JSON', 400)
    code = str(payload.get('code') or '').strip()
    if not code:
        return _error('缺少 code', 400)
    try:
        token = await asyncio.to_thread(auth.claim, code)
        if token is None:
            phase = await asyncio.to_thread(auth.peek, code)
            if phase == 'pending':
                # QQ 侧还没发 /登录：网页继续每 2 秒轮询
                return web.json_response({'ok': False, 'status': 'pending'}, status=202)
            if phase == 'confirmed':
                # 极端并发：另一个标签页刚好把码换走了，让它再轮询一次
                return web.json_response(
                    {'ok': False, 'status': 'pending', 'hint': '正在处理，请稍候'}, status=202)
            return web.json_response(
                {'ok': False, 'status': 'gone',
                 'error': '登录码无效或已过期，请在网页上重新获取'}, status=410)
    except Exception:
        runtime.log.exception('登录码校验失败')
        return _error('服务器开小差了，请稍后再试', 500)
    response = web.json_response({'ok': True, 'token': token})
    return _set_token_cookie(response, token, _cross_site(request))


@register_route('GET', WHOAMI_PATH, auth=False)
@_cors_wrap
async def api_login_whoami(request: web.Request):
    """``GET /login/whoami``：当前登录身份（掩码）+ 卡片数，用于网页显示"已登录为 xxx"。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    try:
        payload = await asyncio.to_thread(_whoami_payload, openid)
    except Exception:
        runtime.log.exception('读取登录身份失败')
        return _error('读取登录身份失败，请稍后再试', 500)
    return web.json_response(payload)


def _whoami_payload(openid: str) -> dict:
    """登录身份：``openid`` 是掩码（给人看），``user_id`` 是完整 openid（给头像用）。

    ``user_id`` 就是存档的 user key，也就是本 token 自己的身份 —— 拿 token 的人本来
    就拥有它，所以回给网页不算额外泄露；页面只把它拼进 QQ 官方头像地址，不落盘。
    """
    save = store.get_save(openid)
    keys = save.get('keys') if isinstance(save, dict) else None
    return {
        'ok': True,
        'openid': auth.mask_openid(openid),
        'user_id': openid,
        'cards': len(keys) if isinstance(keys, list) else 0,
        'revision': webstate.peek_revision(openid),
    }


# ---------------------------------------------------------------------------
# 存档托管：GET 取存档（带 revision）/ POST 带 revision 写回
# ---------------------------------------------------------------------------


#: 写接口限频记录：{openid: [最近写入的时间戳]}
_write_slots: dict[str, list[float]] = {}


def _take_write_slot(openid: str) -> bool:
    """限频：每个 openid 在 60 秒内最多 20 次写，超了返回 False（→ 429）。"""
    now = time.monotonic()
    hits = _write_slots.setdefault(openid, [])
    cutoff = now - WRITE_WINDOW
    while hits and hits[0] < cutoff:
        hits.pop(0)
    if len(hits) >= WRITE_LIMIT:
        return False
    hits.append(now)
    if len(_write_slots) > 4096:  # 顺手做一次收缩，避免长期运行后字典长草
        for key in [k for k, v in _write_slots.items() if not v]:
            _write_slots.pop(key, None)
    return True


@register_route('GET', STATE_PATH, auth=False)
@_cors_wrap
async def api_state_get(request: web.Request):
    """``GET /state``：取服务端存档 + revision（网页打开页面时第一步就调它）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    try:
        state = await asyncio.to_thread(webstate.get_state, openid)
    except Exception:
        runtime.log.exception('读取存档失败')
        return _error('读取存档失败，请稍后再试', 500)
    return web.json_response({
        'ok': True,
        'save': state['save'],
        'revision': state['revision'],
    })


@register_route('POST', STATE_PATH, auth=False)
@_cors_wrap
async def api_state_post(request: web.Request):
    """``POST /state``：带 revision 写回存档；revision 对不上 → 409 + 最新存档。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    if not _take_write_slot(openid):
        response = _error('写得太频繁了，请稍后再试（每个账号 60 秒内最多 20 次）', 429)
        response.headers['Retry-After'] = str(int(WRITE_WINDOW))
        return response
    payload = await _read_json(request)
    if payload is None:
        return _error('请求体不是合法 JSON', 400)
    save = payload.get('save')
    if isinstance(save, str):  # 允许直接传 JSON 文本（原版 storeSave 就是这么序列化的）
        try:
            save = json.loads(save)
        except Exception:
            return _error('save 不是合法的存档 JSON', 400)
    if not isinstance(save, dict):
        return _error('缺少 save 字段（应为存档对象）', 400)
    try:
        ok, _latest = await asyncio.to_thread(
            webstate.put_state, openid, save, payload.get('revision', 0))
    except ValueError as error:
        return _error(str(error), 400)
    except Exception:
        runtime.log.exception('存档写回失败')
        return _error('存档写回失败，请稍后再试', 500)
    if not ok:
        try:
            state = await asyncio.to_thread(webstate.get_state, openid)
        except Exception:
            runtime.log.exception('读取最新存档失败')
            return _error('存档已被其它端更新，但读取最新存档失败，请刷新页面', 500)
        return web.json_response({
            'ok': False,
            'error': '存档已被其它端更新，已采用较新的一份',
            'save': state['save'],
            'revision': state['revision'],
        }, status=409)
    try:
        revision = await asyncio.to_thread(webstate.peek_revision, openid)
    except Exception:
        revision = None
    return web.json_response({'ok': True, 'revision': revision})


# ---------------------------------------------------------------------------
# 跨域预检：跨源页面发 POST + JSON 之前，浏览器会先发一次 OPTIONS
# ---------------------------------------------------------------------------


@register_route('OPTIONS', STATE_PATH, auth=False)
@register_route('OPTIONS', WHOAMI_PATH, auth=False)
@register_route('OPTIONS', LOGIN_POLL_PATH, auth=False)
@register_route('OPTIONS', LOGIN_NEW_PATH, auth=False)
async def api_preflight(request: web.Request):
    """``OPTIONS``：命中白名单回 204 + CORS 头；没命中 403（不回任何数据）。

    这些接口本身不产生副作用，所以预检不需要鉴权（``auth=False``）——浏览器发预检时
    **不带 cookie**，带鉴权的预检只能永远失败。
    """
    origin = _allowed_origin(request)
    if not origin:
        return _error('该来源不在 web.allowed_origins 白名单里：请在插件配置里加上它的源', 403)
    response = web.Response(status=204)
    response.headers['Access-Control-Allow-Origin'] = origin
    response.headers['Access-Control-Allow-Credentials'] = 'true'
    response.headers['Access-Control-Allow-Methods'] = CORS_METHODS
    response.headers['Access-Control-Allow-Headers'] = CORS_HEADERS
    response.headers['Access-Control-Max-Age'] = CORS_MAX_AGE
    response.headers['Vary'] = ('Origin, Access-Control-Request-Method, '
                               'Access-Control-Request-Headers')
    return response


# ---------------------------------------------------------------------------
# 网页本体：/bcards/ 返回原版 index.html（注入 bridge.js）+ /bcards/bridge.js
# ---------------------------------------------------------------------------


def site_index_path() -> str:
    """原版 index.html 的位置（**用户自己放**，插件不内置这个 7MB 文件）。"""
    return runtime.resource_path('assets/web/index.html')


def bridge_js_path() -> str:
    """桥接脚本的位置（插件自带）。"""
    return runtime.resource_path('assets/web/bridge.js')


def config_js_path() -> str:
    """接口地址配置的位置（同源部署留空，托管到 Pages 时填插件 https 域名）。"""
    return runtime.resource_path('assets/web/config.js')


#: 网页左上角头像用的默认 QQ 官号 AppID（= 本机器人）
QLOGO_DEFAULT_APPID = '102000590'


def qlogo_appid() -> str:
    """``web.qlogo_appid``（纯数字字符串）；配置缺失或写错时退回 :data:`QLOGO_DEFAULT_APPID`。

    头像地址规则：``https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒>``，
    前端拼串（见 ``assets/web/bridge.js`` 的 ``qlogoUrl``），服务端只负责下发这个 appid。
    """
    try:
        raw = str(runtime.config_get('web.qlogo_appid', QLOGO_DEFAULT_APPID) or '')
    except Exception:
        raw = ''
    digits = ''.join(ch for ch in raw if ch.isdigit())
    return digits or QLOGO_DEFAULT_APPID


def _inject_bridge(html: str) -> str:
    """在 ``</head>`` 之前插入 ``bridge.js``。

    必须抢在原版游戏脚本之前执行（原版脚本在 body 里、解析即运行），
    所以注入点选 ``</head>``；没有 head 时退到 ``</body>``，再没有就直接放最前面。
    """
    if 'bcards:inline-bridge' in html or '/bcards/bridge.js' in html:
        return html  # 幂等：已经注入过
    lower = html.lower()
    for tag in ('</head>', '</body>'):
        index = lower.find(tag)
        if index >= 0:
            return html[:index] + _inline_bridge_tag() + html[index:]
    return _inline_bridge_tag() + html


def _inline_bridge_tag() -> str:
    """把 config.js 外链 + bridge.js 内容一起内联/插入（bridge 失败时退回外链脚本）。

    config.js 必须在 bridge **之前**：bridge 启动第一件事就是读 ``window.BCARDS_API_BASE``
    决定接口前缀（同源留空，Pages 部署填插件 https 域名）。
    """
    head = '<!-- bcards:config-js -->\n' + CONFIG_TAG + '\n'
    try:
        script = _read_text(bridge_js_path())
    except OSError:
        return head + '<script src="/bcards/bridge.js"></script>'
    # </script> 会提前结束内联脚本，必须转义
    safe = script.replace('</script', '<\\/script')
    return (head + '<!-- bcards:inline-bridge -->\n<script>\n' + safe + '\n</script>')


_MISSING_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>1000亿分之一 · 网页还没放进来</title>
<style>
  html,body{margin:0;height:100%;background:#07070d;color:#e8e6f0;
    font:16px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
  .box{max-width:640px;margin:0 auto;padding:12vh 24px}
  h1{font-size:22px;margin:0 0 18px}
  code,pre{font-family:ui-monospace,Menlo,Consolas,monospace}
  pre{background:#12121c;border:1px solid #26263a;border-radius:10px;padding:14px 16px;
    overflow-x:auto;color:#9fe6c4}
  p{color:#b9b7c9}
  .tip{color:#8a88a0;font-size:14px}
</style>
</head>
<body>
<div class="box">
  <h1>还没把原版网页放进来</h1>
  <p>插件不内置原版那个 7MB 的 <code>index.html</code>（版权 + 体积），需要你放一份：</p>
  <pre>cp 原版/index.html  plugins/bcards100/assets/web/index.html</pre>
  <p>也就是这个路径：<br><code>plugins/bcards100/assets/web/index.html</code></p>
  <p>放好之后刷新本页即可。服务端会在返回 HTML 时自动把
     <code>bridge.js</code> 注入到 <code>&lt;/head&gt;</code> 之前，
     磁盘上的原版文件一行都不用改，随时可以换成官方新版。</p>
  <p class="tip">__DETAIL__</p>
</div>
</body>
</html>
"""


def _missing_page(detail: str = '') -> str:
    """没有原版 index.html 时的说明页。"""
    return _MISSING_PAGE.replace('__DETAIL__', detail or '当前路径：' + site_index_path())


#: 插件关闭时的静态页（**不注入 bridge、不读 7MB 原版页面**，纯 CSS 居中卡片）。
#: ``<body data-bcards="disabled">`` 是给排查用的机器可读标记（也方便 grep / 外部监控）。
_DISABLED_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>1000亿分之一 · 插件已关闭</title>
<style>
  html,body{margin:0;height:100%;background:#07070d;color:#e8e6f0;
    font:16px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
  .wrap{min-height:100%;display:flex;align-items:center;justify-content:center;
    padding:24px;box-sizing:border-box}
  .card{width:100%;max-width:380px;background:#12121c;border:1px solid #2b2b40;
    border-radius:16px;padding:26px 22px;box-sizing:border-box;text-align:center;
    box-shadow:0 20px 60px rgba(0,0,0,.55)}
  .icon{font-size:30px;line-height:1;margin-bottom:12px}
  h1{font-size:19px;line-height:1.45;margin:0 0 12px}
  p{margin:0;color:#a9a7bd;font-size:14px;word-break:break-word}
  .tip{margin-top:14px;color:#6f6d85;font-size:12px}
</style>
</head>
<body data-bcards="disabled">
<div class="wrap">
  <div class="card">
    <div class="icon">🛠</div>
    <h1>1000亿分之一 · 插件已关闭</h1>
    <p>管理员已关闭本插件，网页端暂不可用。请在 QQ 里联系管理员。</p>
    <p class="tip">存档没有丢：重新开启插件后刷新本页就能接着玩。</p>
  </div>
</div>
</body>
</html>
"""


def disabled_page() -> str:
    """插件关闭时的整页提示（HTTP 200，浏览器不会当成错误页）。"""
    return _DISABLED_PAGE


_inject_cache: dict = {'key': None, 'html': None}


def _site_html_text() -> str:
    """读原版 index.html 并注入 bridge.js（按 mtime 缓存，7MB 文件不必每次重切）。"""
    path = site_index_path()
    try:
        stat = os.stat(path)
    except OSError:
        return _missing_page()
    key = (path, stat.st_mtime, stat.st_size)
    if _inject_cache.get('key') == key:
        return _inject_cache['html']
    try:
        with open(path, encoding='utf-8', errors='replace') as handle:
            html = handle.read()
    except OSError as error:
        runtime.log.warning(f'读取原版 index.html 失败: {error}')
        return _missing_page(f'读取失败：{error}')
    injected = _inject_bridge(html)
    _inject_cache.update(key=key, html=injected)
    return injected


def _read_text(path: str) -> str:
    with open(path, encoding='utf-8', errors='replace') as handle:
        return handle.read()


async def _site_html(request: web.Request):
    """``GET /bcards/``：原版 index.html + 注入的 ``bridge.js``；插件关闭时给一页静态提示。"""
    if is_disabled():
        # 关闭时**不注入 bridge、也不读那 7MB**：直接一页静态提示，HTTP 200。
        # Cache-Control 必须是 no-store —— 否则浏览器会把"已关闭"缓存下来，
        # 重新开启后用户刷新还是看到关闭页。
        return web.Response(
            status=200, content_type='text/html', charset='utf-8',
            body=disabled_page().encode('utf-8'),
            headers={'Cache-Control': 'no-store, must-revalidate'})
    try:
        html = await asyncio.to_thread(_site_html_text)
    except Exception:
        runtime.log.exception('网页 index.html 处理失败')
        return web.Response(
            status=500, content_type='text/html', charset='utf-8',
            text='<h1>网页加载失败</h1><p>详细原因见机器人日志。</p>')
    # 原版页面 7.3MB：加 ETag + 允许浏览器缓存，避免每次打开都重新下载 7MB；
    # 首屏体积另由 nginx 的 gzip 压到 ~1.4MB（部署文档里有配置片段）。
    body = html.encode('utf-8')
    etag = hashlib.md5(body).hexdigest()
    cache_headers = {'ETag': etag, 'Cache-Control': 'private, max-age=300'}
    if request.headers.get('If-None-Match') == etag:
        return web.Response(status=304, headers=cache_headers)
    return web.Response(body=body, content_type='text/html', charset='utf-8',
                        headers=cache_headers)


async def _site_bridge(request: web.Request):
    """``GET /bcards/bridge.js``：桥接脚本（纯原生 JS，无依赖）。"""
    try:
        script = await asyncio.to_thread(_read_text, bridge_js_path())
    except OSError as error:
        runtime.log.warning(f'读取 bridge.js 失败: {error}')
        return web.Response(
            status=404, content_type='application/javascript', charset='utf-8',
            text='/* bridge.js 缺失：请检查 plugins/bcards100/assets/web/bridge.js */')
    return web.Response(
        text=script, content_type='application/javascript', charset='utf-8',
        headers={'Cache-Control': 'no-cache'})


async def _site_config(request: web.Request):
    """``GET /bcards/config.js``：接口地址小配置（不是 7MB 页面的一部分，改它不用重建）。

    同源部署时内容是 ``window.BCARDS_API_BASE = '';``（接口走相对路径）；
    托管到 GitHub Pages 时把它改成插件的 https 域名。

    末尾再追加一行 ``BCARDS_QLOGO_APPID``：值来自配置 ``web.qlogo_appid``（默认
    102000590），写进页面后 bridge.js 拼头像地址时用它。追加在文件内容**之后**，
    所以配置文件里写死的那行会被覆盖，改配置不必改静态文件（GitHub Pages 上那份
    config.js 由 publish_pages.sh 生成，没有这一行时 bridge.js 用内置默认值）。
    """
    try:
        script = await asyncio.to_thread(_read_text, config_js_path())
    except OSError as error:
        runtime.log.warning(f'读取 config.js 失败: {error}')
        # 没有这个文件也不该把页面弄挂：回一句空配置，bridge 会按同源处理
        script = "window.BCARDS_API_BASE = '';\n"
    script = script.rstrip() + f"\nwindow.BCARDS_QLOGO_APPID = '{qlogo_appid()}';\n"
    return web.Response(
        text=script, content_type='application/javascript', charset='utf-8',
        headers={'Cache-Control': 'no-cache'})


def site_routes() -> list:
    """``/bcards/**`` 站点路由表 ``[(method, path, handler)]``（web_demo / 测试直接挂载）。"""
    return [('GET', SITE_PATH, _site_html),
            ('GET', BRIDGE_PATH, _site_bridge),
            ('GET', CONFIG_PATH, _site_config)]


def _live_app():
    """当前框架的 aiohttp 应用；框架外运行（单测/工具）返回 ``None``。"""
    try:
        from core.application import get_app
    except Exception:
        return None
    holder = get_app()
    return getattr(holder, 'web_app', None) if holder is not None else None


def _missing_site_paths(app) -> list:
    """应用路由表里还缺哪些站点路径（热重载时用来避免重复添加）。"""
    wanted = list(SITE_PATHS)
    try:
        for route in app.router.routes():
            canonical = getattr(getattr(route, 'resource', None), 'canonical', '') or ''
            if canonical in wanted:
                wanted.remove(canonical)
    except Exception:
        return list(SITE_PATHS)
    return wanted


def _dispatch_current(name: str):
    """稳定的分发器：热重载后仍然调用"当前模块"里的处理函数。"""

    async def handler(request: web.Request):
        module = sys.modules.get(__name__)
        target = getattr(module, name, None) if module is not None else None
        if target is None:
            return web.Response(
                status=503, content_type='text/plain', charset='utf-8',
                text='插件已卸载，网页暂不可用。')
        return await target(request)

    return handler


def register_site_routes(app=None) -> bool:
    """把 ``/bcards/`` 与 ``/bcards/bridge.js`` 挂到 aiohttp 应用上。

    框架的 ``register_route`` 只收 ``/api/ext/**``，所以这两个"站点路径"走应用路由表；
    插件在 ``Application.start()`` 第 4 步导入、HTTP 服务第 9 步才启动，
    此时路由表还没 freeze，加得进去。运行时热重载（路由表已 freeze）失败只告警，
    不影响其它接口——处理函数走 :func:`_dispatch_current`，插件重新加载后依旧指向新代码。
    """
    target = app if app is not None else _live_app()
    if target is None:
        return False
    missing = _missing_site_paths(target)
    if not missing:
        return True  # 已经挂过（热重载 / 重复调用），不重复添加
    handlers = {SITE_PATH: _dispatch_current('_site_html'),
                BRIDGE_PATH: _dispatch_current('_site_bridge'),
                CONFIG_PATH: _dispatch_current('_site_config')}
    try:
        for path in missing:
            target.router.add_get(path, handlers[path])
    except Exception as error:
        runtime.log.warning(f'/bcards/ 站点路由挂载失败（框架 Web 服务可能已启动完成）: {error}')
        return False
    runtime.log.info(f'网页站点路由已注册: {SITE_PATH}（原版 index.html + 注入 {BRIDGE_PATH}）')
    return True


def _register_site_routes() -> None:
    """先按框架方式注册（若框架放宽了 /api/ext/** 限制），再挂到 aiohttp 应用路由。"""
    for method, path, handler in site_routes():
        try:
            register_route(method, path, handler, auth=False)
        except Exception:
            pass  # 框架只允许 /api/ext/**，改由应用路由提供（下面这行）
    register_site_routes()


def api_routes() -> list:
    """本插件 ``/api/ext/**`` 下的路由表 ``[(method, path, handler)]``。

    真实部署里由框架按 ``register_route`` 的记录分发；``tools/web_demo.py`` 与
    测试想把这套接口挂到自己的 aiohttp 应用上时用这张表（不必去翻框架内部注册表，
    那里也不保存 handler）。
    """
    return [
        ('GET', PREVIEW_PATH, api_preview),
        ('GET', STATUS_PATH, api_status),
        ('POST', LOGIN_NEW_PATH, api_login_new),
        ('POST', LOGIN_POLL_PATH, api_login_poll),
        ('GET', WHOAMI_PATH, api_login_whoami),
        ('GET', STATE_PATH, api_state_get),
        ('POST', STATE_PATH, api_state_post),
        # 跨域预检（托管到 GitHub Pages 后，浏览器写存档前会先发 OPTIONS）
        ('OPTIONS', LOGIN_NEW_PATH, api_preflight),
        ('OPTIONS', LOGIN_POLL_PATH, api_preflight),
        ('OPTIONS', WHOAMI_PATH, api_preflight),
        ('OPTIONS', STATE_PATH, api_preflight),
    ]
