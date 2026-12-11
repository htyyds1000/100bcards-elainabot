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
from ..game import api, audit, auth, data as game_data, store, webstate
from ..game import lease as draw_lease   # S1：抽卡随机数租约 + 服务端回放验算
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
#: 抽卡随机数租约（S1）：开包前先领一个 seed，开完包带着 lease_id 回写存档
DRAW_LEASE_PATH = '/api/ext/bcards100/draw/lease'
#: 原版网页（用户自己放）与桥接脚本
SITE_PATH = '/bcards/'
BRIDGE_PATH = '/bcards/bridge.js'
#: 接口地址小配置（同源部署留空，托管到 GitHub Pages 时填插件 https 域名）
CONFIG_PATH = '/bcards/config.js'
#: config.js 在页面里的外链标签（build_site.py 与运行时注入共用同一份写法）
CONFIG_TAG = '<script src="config.js"></script>'
#: 金币商店 / 拍卖行页面（独立页：GitHub Pages 上与 config.js 同目录，同源部署在 /bcards/ 下）
SHOP_PAGE_PATH = '/bcards/shop.html'
#: 站点静态文件路径（/bcards/ 页面、桥接脚本、接口地址配置、商店页）
SITE_PATHS = (SITE_PATH, BRIDGE_PATH, CONFIG_PATH, SHOP_PAGE_PATH)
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

# ---- 网页端「金币商店」+「拍卖行」（独立页 assets/web/shop.html 用的 6 个接口）----
WEB_SHOP_PATH = '/api/ext/bcards100/web/shop'
WEB_SHOP_BUY_PATH = '/api/ext/bcards100/web/shop/buy'
WEB_AUCTION_PATH = '/api/ext/bcards100/web/auction'
WEB_AUCTION_CREATE_PATH = '/api/ext/bcards100/web/auction/create'
WEB_AUCTION_BID_PATH = '/api/ext/bcards100/web/auction/bid'
WEB_COLLECTION_PATH = '/api/ext/bcards100/web/collection'
#: 网页端「分享 = 送出」：服务端删卡 + 生成礼物码（S3：分享不可绕过、不可复制）
WEB_SHARE_PATH = '/api/ext/bcards100/web/share'
#: 这几条（GET 读 / POST 写）全部要 token 认证 + CORS 预检
WEB_API_PATHS = (WEB_SHOP_PATH, WEB_SHOP_BUY_PATH, WEB_AUCTION_PATH,
                 WEB_AUCTION_CREATE_PATH, WEB_AUCTION_BID_PATH, WEB_COLLECTION_PATH,
                 WEB_SHARE_PATH)
#: 上架时长下拉框（小时）。后端不强制只认这几档（``game.auction`` 会夹到 1~168），
#: 这里列出来是给前端下拉框与文档对齐用。
AUCTION_HOURS = (1, 6, 12, 24, 72)
#: 上架选卡时一页返回多少张收藏（前端「上一页 / 下一页」按这个步进；``?size=`` 可改）
COLLECTION_PAGE_SIZE = 20
COLLECTION_PAGE_MAX = 60
#: 商店 / 拍卖写接口限频：每个 openid 在 ECONOMY_WINDOW 秒内最多 ECONOMY_LIMIT 次
#: （与存档写入分开计数，避免"点了两下商店就写不了存档"）
ECONOMY_LIMIT = 30
ECONOMY_WINDOW = 60.0
#: 没有经济模块时统一用的机器可读原因（前端据此显示「经济模块未加载」）
NO_ECONOMY_REASON = 'no_economy'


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
    register_admin_page()
    _register_site_routes()


def unregister() -> None:
    """注销页面与路由（``on_unload`` 调用）。"""
    unregister_page(PAGE_KEY)
    unregister_admin()
    unregister_route('GET', PREVIEW_PATH)
    unregister_route('GET', STATUS_PATH)
    for method, path in (
        ('POST', LOGIN_NEW_PATH),
        ('POST', LOGIN_POLL_PATH),
        ('GET', WHOAMI_PATH),
        ('GET', STATE_PATH),
        ('POST', STATE_PATH),
        ('POST', DRAW_LEASE_PATH),
        ('OPTIONS', LOGIN_NEW_PATH),
        ('OPTIONS', LOGIN_POLL_PATH),
        ('OPTIONS', WHOAMI_PATH),
        ('OPTIONS', STATE_PATH),
        ('OPTIONS', DRAW_LEASE_PATH),
        # 网页端金币商店 / 拍卖行
        ('GET', WEB_SHOP_PATH),
        ('POST', WEB_SHOP_BUY_PATH),
        ('GET', WEB_AUCTION_PATH),
        ('POST', WEB_AUCTION_CREATE_PATH),
        ('POST', WEB_AUCTION_BID_PATH),
        ('GET', WEB_COLLECTION_PATH),
        ('POST', WEB_SHARE_PATH),
        ('OPTIONS', WEB_SHOP_PATH),
        ('OPTIONS', WEB_SHOP_BUY_PATH),
        ('OPTIONS', WEB_AUCTION_PATH),
        ('OPTIONS', WEB_AUCTION_CREATE_PATH),
        ('OPTIONS', WEB_AUCTION_BID_PATH),
        ('OPTIONS', WEB_COLLECTION_PATH),
        ('OPTIONS', WEB_SHARE_PATH),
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
    """``POST /state``：服务端权威写回（S3：客户端存档只是显示缓存）。

    流程：

    1. 有 ``lease_id`` 就**先取用租约**（一次性、带归属 / TTL 校验）；
    2. :func:`game.webstate.put_authority` 做**服务端权威合并**：卡 / 包 / 开包数 /
       等级 / 保底 / 剧情 / 市场 / 奖杯全部取服务端（带租约时取回放结果），
       客户端只能改装饰项（音效、收藏夹、改名、当前卡包……）；
    3. 落库后把**服务端最终存档**放进响应体 —— 前端拿它覆盖 localStorage，
       从此"改本地数据"不再有任何效果；
    4. revision 对不上（别的端先写过）→ **409** + 最新存档，bridge 用它纠正本地镜像。
    """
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
    revision = payload.get('revision', 0)
    lease_id = payload.get('lease_id')
    lease = None
    if isinstance(lease_id, str) and lease_id.strip():
        # ---- S1：带租约（这次写回来自一次开包）→ 服务端按 seed 回放结算 ----
        try:
            lease = await asyncio.to_thread(draw_lease.consume, lease_id.strip(), openid)
        except Exception:
            runtime.log.exception('取用抽卡租约失败（按"没有租约"处理）')
            lease = None
        if lease is None:
            runtime.log.warning(f'抽卡租约无效 / 过期 / 已用过（{openid}），本次按无租约处理')
    try:
        result = await asyncio.to_thread(
            webstate.put_authority, openid, save, revision, lease)
    except ValueError as error:
        return _error(str(error), 400)
    except Exception:
        runtime.log.exception('存档写回失败')
        return _error('存档写回失败，请稍后再试', 500)
    if not result.get('ok'):
        # 乐观锁 / strict 拒绝：把服务端权威存档交回前端（bridge 收到 409 就纠正本地）
        return _conflict_response(openid, result)
    body = {
        'ok': True,
        'revision': result.get('revision'),
        'save': result.get('save'),          # 服务端最终存档：前端拿它覆盖本地镜像
        'mode': result.get('mode'),          # lease / bare / legacy / legacy-debug
        'lease': 'ok' if lease else None,
        'lease_reason': result.get('lease_reason'),
        'cards': result.get('cards') or [],  # 这次真实结算进存档的卡（回放结果）
    }
    ignored = result.get('ignored') or []
    if ignored:
        # 客户端"多出来"的卡：服务端没认（改本地数据 / 租约对不上），明确告诉前端
        body['ignored'] = ignored
        body['warn'] = f'服务端已忽略客户端新增的 {len(ignored)} 张卡（以服务端存档为准）'
    cosmetic = result.get('cosmetic') or {}
    if cosmetic.get('dropped'):
        body['cosmetic_dropped'] = list(cosmetic.get('dropped') or [])
    return web.json_response(body)


def _conflict_response(openid: str, result: dict) -> web.Response:
    """409：把服务端权威存档整份交回前端（bridge 用它覆盖 localStorage 并刷新）。

    为什么不是 5xx：这不是错误，而是"你这边的存档已经落后了，用服务端这份"。
    ``save`` 在响应体里，前端拿到就能自愈。
    """
    body = {
        'ok': False,
        'reason': result.get('reason') or 'conflict',
        'error': '存档已被其它端更新，已采用较新的一份',
        'save': result.get('save'),
        'revision': result.get('revision'),
        'ignored': result.get('ignored') or [],
    }
    return web.json_response(body, status=409)


@register_route('POST', DRAW_LEASE_PATH, auth=False)
@_cors_wrap
async def api_draw_lease(request: web.Request):
    """``POST /draw/lease``：领一个抽卡租约（``{pack?, revision?}`` → ``{lease_id, seed, ttl}``）。

    为什么要它：网页的抽卡结果由浏览器里的 ``Math.random`` / ``crypto.getRandomValues``
    决定。开包**之前**先来领一个 seed，把这两个随机源临时换成 ``mulberry32(seed)``
    的确定性流，服务端就能用同一个 seed 在**自己的存档**上把这一包原样重放一遍，
    于是"跳过几次随机数想抽 UR""改 localStorage 直接加卡"全部失效。

    * 同一用户同一时刻只有一个可用租约（再领一次会让旧租约立刻作废）；
    * 一次性：:func:`game.lease.consume` 在 ``POST /state`` 里被调用，用过即失效。
    """
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    payload = await _read_json(request)
    if payload is None:
        return _error('请求体不是合法 JSON', 400)
    pack = payload.get('pack')
    pack = str(pack or '').strip()[:64]
    revision = payload.get('revision', 0)
    try:
        issued = await asyncio.to_thread(draw_lease.issue, openid, pack, revision)
    except Exception:
        runtime.log.exception('签发抽卡租约失败')
        return _error('领不到抽卡凭证，请稍后再试', 500)
    try:
        current = await asyncio.to_thread(webstate.peek_revision, openid)
    except Exception:
        current = None
    return web.json_response({
        'ok': True,
        'lease_id': issued.get('lease_id'),
        'seed': issued.get('seed'),
        'ttl': issued.get('ttl'),
        'revision': current,
    })


# ---------------------------------------------------------------------------
# 跨域预检：跨源页面发 POST + JSON 之前，浏览器会先发一次 OPTIONS
# ---------------------------------------------------------------------------


@register_route('OPTIONS', WEB_SHARE_PATH, auth=False)
@register_route('OPTIONS', WEB_COLLECTION_PATH, auth=False)
@register_route('OPTIONS', WEB_AUCTION_BID_PATH, auth=False)
@register_route('OPTIONS', WEB_AUCTION_CREATE_PATH, auth=False)
@register_route('OPTIONS', WEB_AUCTION_PATH, auth=False)
@register_route('OPTIONS', WEB_SHOP_BUY_PATH, auth=False)
@register_route('OPTIONS', WEB_SHOP_PATH, auth=False)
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
# 网页端「金币商店」+「拍卖行」：6 个接口（独立页 assets/web/shop.html 专用）
# ---------------------------------------------------------------------------
# 约定（前端 shop.html 依赖这几条）：
#   * 业务逻辑一律复用 :mod:`game.api`（``shop_catalog`` / ``shop_buy`` /
#     ``auction_list`` / ``auction_mine`` / ``auction_create`` / ``auction_bid``）——
#     这里只做「token → openid」「把结果压平成前端要的形状」「reason 换成中文文案」，
#     **不重写任何一条买卖规则**；
#   * 一律回 ``{'ok': bool, 'reason': str|None, 'error': 中文说明, ...}``，业务失败
#     也是 **HTTP 200**（只有未登录 401、限频 429、插件关闭 503 例外），所以前端
#     永远拿不到 500 裸栈，能照 ``reason`` / ``error`` 说清"为什么不行"；
#   * 没有经济模块（``modules/economy``）时：读接口 ``available=False`` +
#     ``reason='no_economy'`` + ``balance=None``，写接口 ``ok=False,
#     reason='no_economy'``，前端显示「经济模块未加载」。


def _reply(payload: dict, status: int = 200) -> web.Response:
    """统一 JSON 响应（``ensure_ascii=False``：中文原样输出，curl 一眼能看懂）。"""
    return web.json_response(
        payload, status=status,
        dumps=lambda data: json.dumps(data, ensure_ascii=False))


def _fail(reason: str, message: str, status: int = 200, **extra) -> web.Response:
    """统一的失败响应：``{'ok': False, 'reason': ..., 'error': 中文}``（默认 HTTP 200）。"""
    payload = {'ok': False, 'reason': reason, 'error': message}
    payload.update(extra)
    return _reply(payload, status)


def _int_of(value, default: int = 0) -> int:
    """尽量转成整数（``None`` / 非法值 → ``default``）。"""
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default


#: 商店 / 拍卖写接口的限频记录：{openid: [最近操作的时间戳]}
_economy_slots: dict[str, list[float]] = {}


def _take_economy_slot(openid: str) -> bool:
    """限频：每个 openid 在 60 秒内最多 30 次商店/拍卖写操作（超了 → 429）。"""
    now = time.monotonic()
    hits = _economy_slots.setdefault(openid, [])
    cutoff = now - ECONOMY_WINDOW
    while hits and hits[0] < cutoff:
        hits.pop(0)
    if len(hits) >= ECONOMY_LIMIT:
        return False
    hits.append(now)
    if len(_economy_slots) > 4096:      # 顺手收缩，别让字典长期长草
        for key in [k for k, v in _economy_slots.items() if not v]:
            _economy_slots.pop(key, None)
    return True


def _too_fast() -> web.Response:
    """限频响应（429 + Retry-After），文案与存档写接口保持一致。"""
    response = _fail('too-fast', f'操作太频繁了，请稍后再试（每分钟最多 {ECONOMY_LIMIT} 次）',
                     429)
    response.headers['Retry-After'] = str(int(ECONOMY_WINDOW))
    return response


async def _balance_of(openid: str):
    """金币余额：没有经济模块（或查询失败）回 ``None``（前端显示「余额未知」）。"""
    if not api.economy_ready():
        return None
    economy = api.module('economy')
    if economy is None:
        return None
    try:
        appid = economy.default_appid()
    except Exception:
        appid = ''
    try:
        return int(await economy.get_balance(appid, openid))
    except Exception:
        runtime.log.warning('网页端查询金币余额失败（按"余额未知"处理）')
        return None


def _person_serial(person: dict) -> str:
    """卡牌编号（与卡面一致：``0017252811549-0329``）。"""
    try:
        return f"{int(person['id']):013d}-{int(person['age']):04d}"
    except (KeyError, TypeError, ValueError):
        return ''


def _tier_label(tier) -> str:
    """稀有度短标签（``tier`` 越界时退回 ``N``）。"""
    try:
        return str(game_data.RARITIES[int(tier)].get('short') or 'N')
    except (IndexError, TypeError, ValueError):
        return 'N'


def _auction_locks(openid: str, save: dict) -> dict:
    """``{卡键: auction_id}``：正在拍卖中的卡（复用 ``game.auction.locked_of``）。"""
    auction = api.module('auction')
    if auction is None:
        return {}
    try:
        return {str(key): value for key, value in auction.locked_of(save, openid).items()}
    except Exception:
        runtime.log.warning('读取拍卖锁定状态失败（选卡按"未锁定"处理）')
        return {}


def _web_auction_row(row: dict, openid: str, with_status: bool = False) -> dict:
    """把拍卖记录压成前端要的形状（别人的 uid 一律掩码，不外泄完整 openid）。"""
    bidder = str(row.get('top_bidder') or '')
    item = {
        'id': int(row.get('id') or 0),
        'name': row.get('name') or '未知卡牌',
        'serial': row.get('serial') or '',
        'tier': int(row.get('tier') or 0),
        'tier_label': _tier_label(row.get('tier')),
        'start_price': int(row.get('start_price') or 0),
        'top_bid': int(row.get('top_bid') or 0),
        'next_bid': int(row.get('next_bid') or 0),
        'bids': int(row.get('bid_count') or 0),
        'top_bidder': auth.mask_openid(bidder) if bidder else '',
        'ends_at': int(row.get('ends_at') or 0),
        'remaining': int(row.get('remaining') or 0),
        'mine': str(row.get('uid') or '') == openid,
        'seller': str(row.get('seller') or ''),
    }
    if with_status:                     # 「我的拍卖」要带结算结果
        status = str(row.get('status') or '')
        item['status'] = status
        item['status_text'] = texts.AUCTION_STATUS.get(status, '未知')
    return item


@register_route('GET', WEB_SHOP_PATH, auth=False)
@_cors_wrap
async def api_web_shop(request: web.Request):
    """``GET /web/shop``：卡包清单 + 金币余额（``available=False`` = 现在买不了）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    try:
        catalog = await api.shop_catalog(openid, 0, 200)
    except Exception:
        runtime.log.exception('网页端读取商店清单失败')
        return _fail('error', texts.ERROR_GENERIC)
    items = []
    for item in catalog.get('items') or []:
        items.append({
            'key': item.get('key'),
            'name': item.get('name') or item.get('key'),
            'shelf': item.get('shelf') or 'normal',
            'price': int(item.get('price') or 0),
            'owned': int(item.get('owned') or 0),
            'cards': int(item.get('cards') or 1),
            'free_daily': bool(item.get('free_daily')),
            'tier': int(item.get('tier') or 0),
        })
    available = bool(catalog.get('available')) and api.economy_ready()
    payload = {
        'ok': bool(catalog.get('ok', True)),
        'reason': None if available else NO_ECONOMY_REASON,
        'error': None,
        'available': available,
        'balance': await _balance_of(openid) if available else None,
        'items': items,
        'hours': list(AUCTION_HOURS),
    }
    if not payload['ok']:               # shop 模块还没接上（reason='pending'）
        payload['reason'] = catalog.get('reason')
        payload['error'] = texts.PENDING
    return _reply(payload)


@register_route('POST', WEB_SHOP_BUY_PATH, auth=False)
@_cors_wrap
async def api_web_shop_buy(request: web.Request):
    """``POST /web/shop/buy``：``{pack, count}`` → 买卡包（扣金币、卡包进存档）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    if not _take_economy_slot(openid):
        return _too_fast()
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON')
    pack = str(payload.get('pack') or '').strip()
    if not pack:
        return _fail('invalid', '请选择要买的卡包')
    shop = api.module('shop')
    limit = int(getattr(shop, 'MAX_BUY', 99) or 99)
    quantity = payload.get('count', 1)
    if isinstance(quantity, str) and quantity.strip().isdigit():
        quantity = int(quantity.strip())
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        return _fail('invalid', texts.SHOP_BAD_COUNT.format(limit=limit))
    if not 1 <= quantity <= limit:
        return _fail('invalid', texts.SHOP_BAD_COUNT.format(limit=limit))
    try:
        result = await api.shop_buy(openid, pack, quantity)
    except Exception:
        runtime.log.exception('网页端购买卡包失败')
        return _fail('error', texts.ERROR_GENERIC)
    reason = result.get('reason')
    kind = str(result.get('kind') or pack)
    name = (game_data.PACK_KINDS.get(kind) or {}).get('name') or kind
    cost = int(result.get('cost') or 0)
    price = int(result.get('price') or 0)
    balance = result.get('balance')
    common = {'pack': result.get('pack'), 'kind': kind, 'name': name,
              'count': int(result.get('count') or 0), 'cost': cost, 'price': price,
              'balance': balance}
    if result.get('ok'):
        payload = {'ok': True, 'reason': None, 'error': None}
        payload.update(common)
        payload['message'] = texts.SHOP_BOUGHT.format(
            name=name, count=payload['count'], cost=cost, balance=balance or 0)
        return _reply(payload)
    if reason == NO_ECONOMY_REASON:
        message = texts.NO_ECONOMY
    elif reason == 'insufficient':
        message = texts.SHOP_NOT_ENOUGH.format(cost=cost, price=price,
                                               count=quantity, balance=balance or 0)
    elif reason == 'not-for-sale':
        message = texts.SHOP_NOT_FOR_SALE.format(pack=pack)
    elif reason in ('unknown-pack', 'invalid'):
        message = texts.SHOP_UNKNOWN_PACK.format(pack=pack)
    elif reason == 'pending':
        message = texts.PENDING
    else:
        message = texts.ERROR_GENERIC
    return _fail(reason or 'error', message, **common)


@register_route('GET', WEB_AUCTION_PATH, auth=False)
@_cors_wrap
async def api_web_auction(request: web.Request):
    """``GET /web/auction``：``{open, mine, balance}``（进行中 + 我的拍卖）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    try:
        opened = await asyncio.to_thread(api.auction_list, None, 50)
        mine = await asyncio.to_thread(api.auction_mine, openid, None, 30)
    except Exception:
        runtime.log.exception('网页端读取拍卖行失败')
        return _fail('error', texts.ERROR_GENERIC)
    available = bool(opened.get('available')) and api.economy_ready()
    payload = {
        'ok': bool(opened.get('ok', True) and mine.get('ok', True)),
        'reason': None if available else NO_ECONOMY_REASON,
        'error': None,
        'available': available,
        'balance': await _balance_of(openid) if available else None,
        'open': [_web_auction_row(row, openid) for row in opened.get('items') or []],
        'mine': [_web_auction_row(row, openid, with_status=True)
                 for row in mine.get('items') or []],
        'min_step': int(opened.get('min_step') or 1),
        'fee_rate': float(opened.get('fee_rate') or 0.0),
        'hours': list(AUCTION_HOURS),
    }
    if not payload['ok']:
        payload['reason'] = opened.get('reason') or mine.get('reason') or 'error'
        payload['error'] = texts.PENDING if payload['reason'] == 'pending' else texts.ERROR_GENERIC
    return _reply(payload)


@register_route('POST', WEB_AUCTION_CREATE_PATH, auth=False)
@_cors_wrap
async def api_web_auction_create(request: web.Request):
    """``POST /web/auction/create``：``{uid, start_price, hours}`` → 上架自己的卡。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    if not _take_economy_slot(openid):
        return _too_fast()
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON')
    card = str(payload.get('uid') or payload.get('card') or '').strip()
    if not card:
        return _fail('invalid', texts.AUCTION_CREATE_BAD_CARD)
    start_price = payload.get('start_price')
    if isinstance(start_price, str) and start_price.strip().isdigit():
        start_price = int(start_price.strip())
    if isinstance(start_price, bool) or not isinstance(start_price, int):
        return _fail('price', texts.AUCTION_CREATE_BAD_PRICE)
    if start_price < 1:
        return _fail('price', texts.AUCTION_CREATE_BAD_PRICE)
    hours = payload.get('hours')
    if hours is None:
        hours_value = None
    else:
        try:
            hours_value = float(hours)
        except (TypeError, ValueError):
            return _fail('invalid', '拍卖时长要是数字（小时，1~168）')
        if not 1 <= hours_value <= 168:
            return _fail('invalid', '拍卖时长要在 1~168 小时之间')
    try:
        result = await api.auction_create(openid, auth.mask_openid(openid), card,
                                          start_price, hours_value)
    except Exception:
        runtime.log.exception('网页端上架拍卖失败')
        return _fail('error', texts.ERROR_GENERIC)
    reason = result.get('reason')
    common = {'id': result.get('id'), 'card': result.get('card') or card,
              'name': result.get('name'), 'start_price': int(result.get('start_price') or 0),
              'ends_at': int(result.get('ends_at') or 0),
              'hours': result.get('hours') or 0}
    if result.get('ok'):
        reply = {'ok': True, 'reason': None, 'error': None}
        reply.update(common)
        reply['message'] = (f"已上架：{reply['name'] or '卡牌'} #{reply['id']}，"
                            f"起拍 {reply['start_price']} 金币，"
                            f"{int(float(reply['hours'] or 0))} 小时后结束")
        return _reply(reply)
    if reason == NO_ECONOMY_REASON:
        message = texts.NO_ECONOMY
    elif reason == 'not-owned':
        message = texts.AUCTION_CREATE_NOT_OWNED.format(card=common['card'])
    elif reason == 'locked':
        message = texts.AUCTION_CREATE_LOCKED.format(id=common['id'] or common['card'])
    elif reason == 'price':
        message = texts.AUCTION_CREATE_BAD_PRICE
    elif reason == 'invalid':
        message = texts.AUCTION_CREATE_BAD_CARD
    elif reason == 'pending':
        message = texts.PENDING
    else:
        message = texts.ERROR_GENERIC
    return _fail(reason or 'error', message, **common)


@register_route('POST', WEB_AUCTION_BID_PATH, auth=False)
@_cors_wrap
async def api_web_auction_bid(request: web.Request):
    """``POST /web/auction/bid``：``{id, amount}`` → 出价（金币当场冻结）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    if not _take_economy_slot(openid):
        return _too_fast()
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON')
    auction_id = _int_of(payload.get('id'), 0)
    if auction_id <= 0:
        return _fail('not-found', texts.AUCTION_BID_NOT_FOUND)
    amount = payload.get('amount')
    if isinstance(amount, str) and amount.strip().isdigit():
        amount = int(amount.strip())
    if isinstance(amount, bool) or not isinstance(amount, int):
        return _fail('invalid', '出价要是整数金币')
    try:
        result = await api.auction_bid(openid, auction_id, amount)
    except Exception:
        runtime.log.exception('网页端拍卖出价失败')
        return _fail('error', texts.ERROR_GENERIC)
    reason = result.get('reason')
    common = {'id': result.get('id') or auction_id,
              'amount': int(result.get('amount') or 0),
              'balance': result.get('balance'),
              'min_bid': int(result.get('min_bid') or 0),
              'name': result.get('name')}
    if result.get('ok'):
        reply = {'ok': True, 'reason': None, 'error': None}
        reply.update(common)
        reply['previous_bidder'] = auth.mask_openid(result.get('previous_bidder') or '')
        reply['message'] = texts.AUCTION_BID_OK.format(
            name=reply['name'] or '卡牌', id=reply['id'], amount=reply['amount'],
            balance=reply['balance'] or 0)
        return _reply(reply)
    if reason == 'low':
        message = texts.AUCTION_BID_LOW.format(id=common['id'], min_bid=common['min_bid'])
    elif reason == 'self':
        message = texts.AUCTION_BID_SELF
    elif reason == 'insufficient':
        message = texts.AUCTION_BID_NOT_ENOUGH.format(
            need=int(result.get('need') or amount), balance=result.get('balance') or 0)
    elif reason == 'closed':
        message = texts.AUCTION_BID_CLOSED.format(status=texts.AUCTION_STATUS.get(
            str(result.get('status') or ''), '已结束'))
    elif reason == 'expired':
        message = texts.AUCTION_BID_EXPIRED
    elif reason == NO_ECONOMY_REASON:
        message = texts.NO_ECONOMY
    elif reason in ('not-found', 'invalid'):
        message = texts.AUCTION_BID_NOT_FOUND
    elif reason == 'pending':
        message = texts.PENDING
    else:
        message = texts.ERROR_GENERIC
    return _fail(reason or 'error', message, **common)


@register_route('GET', WEB_COLLECTION_PATH, auth=False)
@_cors_wrap
async def api_web_collection(request: web.Request):
    """``GET /web/collection``：我的收藏（上架选卡用，``?q=`` 搜索 + 分页）。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    keyword = str(request.query.get('q') or '').strip()
    page = max(0, _int_of(request.query.get('page'), 0))
    size = _int_of(request.query.get('size'), COLLECTION_PAGE_SIZE)
    size = max(1, min(COLLECTION_PAGE_MAX, size))
    try:
        payload = await asyncio.to_thread(_collection_page, openid, keyword, page, size)
    except Exception:
        runtime.log.exception('网页端读取收藏失败')
        return _fail('error', texts.ERROR_GENERIC)
    return _reply(payload)


def _collection_page(openid: str, keyword: str, page: int, size: int) -> dict:
    """收藏分页：``uid/name/tier/score/index``（``locked=True`` = 这张卡正在拍卖中）。

    "有哪些卡"由 ``api.binder`` 给出（它已经处理了收藏模块 / 存档直读两条路径），
    这里只做"按关键字过滤 + 分页 + 标记拍卖锁"，不重复实现图鉴逻辑。
    ``index`` 是收藏序号（从 1 开始，= 收藏顺序），前端拿它给选卡列表编号。

    搜索命中：卡名 / 编号（``0017252811549-0329``）/ 存档键（``17252811549:329``）/
    人物编号（``17252811549``），全部按子串、不区分大小写匹配。
    """
    save = store.get_save(openid)
    locks = _auction_locks(openid, save)
    keys = save.get('keys') if isinstance(save, dict) else None
    total_keys = len(keys) if isinstance(keys, list) else 0
    raw = api.binder(openid, None, 0, max(1, total_keys))
    needle = keyword.lower()
    items: list[dict] = []
    for entry in raw.get('entries') or []:
        person = entry.get('person') or {}
        key = api.person_key_of(person)
        if not key:
            continue
        name = str(person.get('name') or '未知卡牌')
        serial = _person_serial(person)
        if needle and (needle not in name.lower() and needle not in serial.lower()
                       and needle not in key):
            continue
        item = {'uid': key, 'name': name, 'tier': int(person.get('tier') or 0),
                'tier_label': _tier_label(person.get('tier')),
                'score': int(person.get('score') or 0), 'serial': serial,
                'index': _int_of(entry.get('collectIndex'), 0) or None,
                'locked': key in locks, 'auction_id': None}
        if item['locked']:
            item['auction_id'] = _int_of(locks.get(key), 0) or None
        items.append(item)
    total = len(items)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, page))
    window = items[page * size:(page + 1) * size]
    return {'ok': True, 'reason': None, 'error': None, 'items': window, 'total': total,
            'page': page, 'pages': pages, 'size': size, 'q': keyword,
            'locked': sum(1 for item in items if item['locked'])}


# ---------------------------------------------------------------------------
# 网页端「分享 = 送出」：服务端删卡 + 出码（S3）
# ---------------------------------------------------------------------------
# 为什么必须走服务端：原版网页的分享只把卡画成图片 + 在浏览器里编码出礼物码，
# 存档一个字节都不动 —— 同一张卡能被无限复制出去，而"分享=失去"只是页面上的
# 一句文案（改 localStorage / 直接调接口就没有失去这一步）。
# 现在网页端分享 = 一次 HTTP 调用：服务端在同一把锁里把卡移出图鉴、落库、出码，
# 成功了页面才能把码给玩家。没有"客户端删卡"这一步可以绕过。


@register_route('POST', WEB_SHARE_PATH, auth=False)
@_cors_wrap
async def api_web_share(request: web.Request):
    """``POST /web/share``：``{uid}`` → 服务端删卡 + 返回礼物码。

    请求：``{'uid': '17252811549:329'}``（也接受 ``card`` / 卡片编号 ``0017252811549-0329``）。

    响应（一律 HTTP 200，业务失败也是 200 + ``ok=false``，前端照 ``reason`` 说话）::

        {'ok': True, 'code': 'XXXX-XXXX-...', 'card': 'id:age', 'name': '卡名',
         'bits': [0/1 × 125], 'total': 剩余收藏数, 'message': 中文说明'}
        {'ok': False, 'reason': 'not_owned' | 'auctioning' | 'no_economy' | ...,
         'error': 中文说明}

    ``reason`` 原样透传 :func:`game.api.share_card` 的那一套：
    ``invalid``（编号认不出）/ ``pending``（礼物模块缺失）/ ``not_owned``（图鉴里没有）/
    ``auctioning``（正在拍卖）/ ``encode`` / ``store``（落库失败已回滚）/ ``error``。
    """
    openid, denied = await _current_user(request)
    if denied is not None:
        return denied
    if not _take_economy_slot(openid):
        return _too_fast()
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON')
    card = str(payload.get('uid') or payload.get('card') or '').strip()
    if not card:
        return _fail('invalid', '缺少 uid：请先选中要分享的那张卡')
    try:
        result = await asyncio.to_thread(_share_card, openid, card)
    except Exception:
        runtime.log.exception('网页端分享卡牌失败')
        return _fail('error', texts.ERROR_GENERIC)
    reason = str(result.get('reason') or '')
    person = result.get('person') or {}
    common = {'card': result.get('key') or card,
              'name': person.get('name') or '',
              'total': int(result.get('total') or 0)}
    if result.get('ok'):
        code = str(result.get('code') or '')
        reply = {'ok': True, 'reason': None, 'error': None, 'code': code}
        reply.update(common)
        reply['bits'] = _gift_bits(code)
        reply['message'] = f"已分享：{common['name'] or '卡牌'}（这张卡已从你的图鉴移出）"
        return _reply(reply)
    message = SHARE_REASON_TEXTS.get(reason) or texts.ERROR_GENERIC
    return _fail(reason or 'error', message, **common)


#: 分享失败原因 → 中文文案（与 QQ 端 ``/分享`` 同一套口径）
SHARE_REASON_TEXTS = {
    'not_owned': '你的图鉴里没有这张卡（可能已经分享出去或卖掉了）',
    'auctioning': '这张卡正在拍卖中，先等拍卖结束（或流拍）再分享',
    'pending': '礼物码模块还没加载，暂时不能分享',
    'invalid': '卡牌编号认不出来：请刷新页面后重新点分享',
    'encode': '生成礼物码失败，这张卡没有动，请稍后再试',
    'store': '存档没写进去，这张卡已经退回来了，请稍后再试',
    'error': texts.ERROR_GENERIC,
    'no_economy': texts.NO_ECONOMY,
}


def _share_card(openid: str, card: str) -> dict:
    """调 :func:`game.api.share_card`（服务端删卡 + 出码）。

    ``api.share_code`` 只是它的"只返回码"包装（同样会删卡），所以这里直接用
    ``share_card``：失败原因（``not_owned`` / ``auctioning`` …）要原样透传给前端。
    """
    share = getattr(api, 'share_card', None)
    if share is not None:
        return share(openid, card) or {}
    # 极端降级：只有 share_code 可用时，码为空即视为失败（绝不假装成功）
    code = str(api.share_code(openid, card) or '')       # pragma: no cover
    return {'ok': bool(code), 'reason': None if code else 'error', 'code': code,
            'key': card, 'person': None, 'total': 0}     # pragma: no cover


def _gift_bits(code: str) -> list:
    """礼物码的 125 个 bit（前端画分享图/水印时用；取不到就空列表）。"""
    if not code:
        return []
    gift = api.module('gift')
    fn = getattr(gift, 'bits', None) if gift is not None else None
    if fn is None:
        return []
    try:
        return [int(bit) for bit in fn(code)]
    except Exception:
        return []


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


def shop_page_path() -> str:
    """金币商店 / 拍卖行独立页的位置（与 config.js 同目录，相对引用它）。"""
    return runtime.resource_path('assets/web/shop.html')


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


async def _site_shop(request: web.Request):
    """``GET /bcards/shop.html``：金币商店 / 拍卖行独立页（同源部署用）。

    GitHub Pages 上这个文件由 ``publish_pages.sh`` 直接放到站点根目录，与
    ``config.js`` 同级；这里再提供一份，让"页面由插件自己发"的同源部署也能打开它
    （页面里的接口前缀读相对路径 ``config.js``，两条部署路径共用同一份 HTML）。
    """
    try:
        html = await asyncio.to_thread(_read_text, shop_page_path())
    except OSError as error:
        runtime.log.warning(f'读取 shop.html 失败: {error}')
        return web.Response(
            status=404, content_type='text/html', charset='utf-8',
            text='<h1>商店页面缺失</h1>'
                 '<p>请检查 plugins/bcards100/assets/web/shop.html</p>')
    return web.Response(
        body=html.encode('utf-8'), content_type='text/html', charset='utf-8',
        headers={'Cache-Control': 'no-cache'})


def site_routes() -> list:
    """``/bcards/**`` 站点路由表 ``[(method, path, handler)]``（web_demo / 测试直接挂载）。"""
    return [('GET', SITE_PATH, _site_html),
            ('GET', BRIDGE_PATH, _site_bridge),
            ('GET', CONFIG_PATH, _site_config),
            ('GET', SHOP_PAGE_PATH, _site_shop)]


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
                CONFIG_PATH: _dispatch_current('_site_config'),
                SHOP_PAGE_PATH: _dispatch_current('_site_shop')}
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
        # 抽卡随机数租约（S1/S3）：开包前先领一个 seed，开完包带着 lease_id 回写存档
        ('POST', DRAW_LEASE_PATH, api_draw_lease),
        # 跨域预检（托管到 GitHub Pages 后，浏览器写存档前会先发 OPTIONS）
        ('OPTIONS', LOGIN_NEW_PATH, api_preflight),
        ('OPTIONS', LOGIN_POLL_PATH, api_preflight),
        ('OPTIONS', WHOAMI_PATH, api_preflight),
        ('OPTIONS', STATE_PATH, api_preflight),
        ('OPTIONS', DRAW_LEASE_PATH, api_preflight),
        # 网页端金币商店 / 拍卖行（assets/web/shop.html 专用，全部要 token）
        ('GET', WEB_SHOP_PATH, api_web_shop),
        ('POST', WEB_SHOP_BUY_PATH, api_web_shop_buy),
        ('GET', WEB_AUCTION_PATH, api_web_auction),
        ('POST', WEB_AUCTION_CREATE_PATH, api_web_auction_create),
        ('POST', WEB_AUCTION_BID_PATH, api_web_auction_bid),
        ('GET', WEB_COLLECTION_PATH, api_web_collection),
        ('POST', WEB_SHARE_PATH, api_web_share),
        ('OPTIONS', WEB_SHOP_PATH, api_preflight),
        ('OPTIONS', WEB_SHOP_BUY_PATH, api_preflight),
        ('OPTIONS', WEB_AUCTION_PATH, api_preflight),
        ('OPTIONS', WEB_AUCTION_CREATE_PATH, api_preflight),
        ('OPTIONS', WEB_AUCTION_BID_PATH, api_preflight),
        ('OPTIONS', WEB_COLLECTION_PATH, api_preflight),
        ('OPTIONS', WEB_SHARE_PATH, api_preflight),
    ] + admin_routes()


# ---------------------------------------------------------------------------
# 管理后台（网页面板里的「1000亿分之一 · 管理」页）
# ---------------------------------------------------------------------------
# 三道闸门，缺一不可：
#   1. 面板登录态（``register_route(..., auth=True)`` 由框架保证，未登录 401）；
#   2. ``admin.openids`` 白名单：当前 token 对应的 openid 必须命中，否则
#      **403 + ``{'ok': False, 'reason': 'forbidden'}``**（``runtime.DEFAULT_CONFIG``
#      里默认只放开发者那一个 openid，留空列表 = 谁都不能用）；
#   3. 插件总开关（``enabled: false`` → 503，由 :func:`_cors_wrap` 统一处理）。
# 这里**没有**第二套密码：身份完全来自面板登录态 + 配置里的 openid 名单。
#
# 数据来源：
#   * 操作日志 / 分享登记 → :mod:`game.audit`（插件库里的 ``logs`` / ``share_log``）；
#   * 玩家与卡牌 → ``saves`` 表 + :mod:`game.collection`（只读，不改存档格式）；
#   * 拍卖 → ``auctions`` 表（只读）+ 撤销时改一个 ``status`` 字段，规则一个字不动；
#   * 金币 → 框架 ``modules/economy``（没有经济模块时退款类撤销整体拒绝）。
#
# 写接口一律回 ``{'ok': bool, 'reason': str|None, 'detail': ...}``：
# 业务失败给 4xx（不存在的 id 404、状态冲突 409、缺参数 400），**永不抛 500 裸栈**。

ADMIN_PAGE_KEY = 'bcards100-admin'
ADMIN_PAGE_LABEL = '1000亿分之一 · 管理'
#: 管理接口统一前缀（页面里的 fetch 按这个拼）
ADMIN_PREFIX = '/api/ext/bcards100/admin'
ADMIN_WHOAMI_PATH = f'{ADMIN_PREFIX}/whoami'
ADMIN_PLAYERS_PATH = f'{ADMIN_PREFIX}/players'
ADMIN_PLAYER_PATH = f'{ADMIN_PREFIX}/player'
ADMIN_LOGS_PATH = f'{ADMIN_PREFIX}/logs'
ADMIN_KINDS_PATH = f'{ADMIN_PREFIX}/kinds'
ADMIN_SHARES_PATH = f'{ADMIN_PREFIX}/shares'
ADMIN_AUCTIONS_PATH = f'{ADMIN_PREFIX}/auctions'
ADMIN_REVOKE_SHARE_PATH = f'{ADMIN_PREFIX}/revoke/share'
ADMIN_REVOKE_AUCTION_PATH = f'{ADMIN_PREFIX}/revoke/auction'

#: 默认的开发者 openid（配置 ``admin.openids`` 缺失时的兜底，与 runtime.DEFAULT_CONFIG 一致）
DEFAULT_ADMIN_OPENIDS = ('471BF80F2980B9BFD1B9A5E712ECA413',)
#: 日志里记录的操作者标识（面板登录本身没有 QQ 身份，统一记这个）
ADMIN_ACTOR = 'web-panel'
#: 后台默认分页大小（玩家 / 日志 / 分享 / 拍卖）
ADMIN_PAGE_SIZE = 20
#: 日志默认分页大小（日志量大一些看着方便）
ADMIN_LOG_PAGE_SIZE = 30
#: 后台单页上限（防止一页拉爆）
ADMIN_PAGE_MAX = 100
#: 「玩家卡牌」一页多少张（与网页端收藏接口保持一致）
ADMIN_CARD_PAGE_SIZE = 24
#: 搜索时最多比对多少张卡（只有关键字非空时才需要逐张看名字）
ADMIN_SEARCH_LIMIT = 2000
#: 分享状态 / 拍卖状态的中文文案（接口直接下发，前端不用再判断）
SHARE_STATUS_TEXT = {'open': '待领取', 'claimed': '已领取', 'revoked': '已撤销'}
AUCTION_STATUS_TEXT = {'open': '进行中', 'sold': '已成交', 'unsold': '流拍',
                       'error': '结算异常', 'revoked': '已撤回'}
#: 撤销类写操作的 reason → HTTP 状态码（成功 200；业务失败给 4xx，绝不 500 裸栈）
REVOKE_STATUS_CODE = {'not_found': 404, 'already_revoked': 409, 'already_settled': 409,
                      'no_economy': 409, 'refund_failed': 409, 'expired': 409,
                      'invalid': 400, 'error': 500, 'card_failed': 500}


def admin_openids() -> set:
    """``admin.openids`` 白名单。

    读配置失败时退回 :data:`DEFAULT_ADMIN_OPENIDS`（别因为配置抖动把开发者锁在门外）；
    配置里明确写空列表就是"谁都不能用" —— 这一点不兜底。
    """
    try:
        raw = runtime.config_get('admin.openids', list(DEFAULT_ADMIN_OPENIDS))
    except Exception:
        runtime.log.warning('读取 admin.openids 失败，按内置开发者名单处理')
        return set(DEFAULT_ADMIN_OPENIDS)
    if isinstance(raw, str):
        raw = raw.replace(',', ' ').replace(';', ' ').split()
    if not isinstance(raw, (list, tuple, set)):
        return set(DEFAULT_ADMIN_OPENIDS)
    return {str(item).strip() for item in raw if str(item or '').strip()}


def _forbidden(message: str = '无权访问：仅开发者可用', status: int = 403,
               reason: str = 'forbidden') -> web.Response:
    """管理后台的拒绝响应（403 一律带 ``reason='forbidden'``，页面据此整页提示）。"""
    return _reply({'ok': False, 'reason': reason, 'error': message, 'detail': None}, status)


async def _admin_guard(request: web.Request):
    """管理后台闸门：解出 openid + 校验白名单，返回 ``(openid, 拒绝响应)``。"""
    openid, denied = await _current_user(request)
    if denied is not None:
        return None, denied
    if openid not in admin_openids():
        masked = auth.mask_openid(openid)
        runtime.log.warning(f'管理后台拒绝访问：{masked} 不在 admin.openids 白名单里')
        audit.log('admin_denied', actor=masked,
                  detail='不在 admin.openids 白名单，拒绝访问管理后台')
        return None, _forbidden()
    return openid, None


def _admin_page_params(request: web.Request, default_size: int = ADMIN_PAGE_SIZE):
    """``?page=&size=`` → ``(page, size)``（越界一律夹到合法区间）。"""
    page = max(0, _int_of(request.query.get('page'), 0))
    size = max(1, min(ADMIN_PAGE_MAX, _int_of(request.query.get('size'), default_size)))
    return page, size


def _tier_key(tier) -> str:
    """稀有度代号（``N`` / ``R`` / ``SR`` / ``SSR`` / ``UR``）。"""
    try:
        return str(game_data.RARITIES[int(tier)].get('key') or 'N')
    except (IndexError, TypeError, ValueError):
        return 'N'


def _card_brief_of(card) -> dict:
    """卡键 → 展示用的名字/编号/稀有度（查不到就给占位，不影响列表）。"""
    text = str(card or '')
    person = None
    try:
        collection = api.module('collection')
        if collection is not None and ':' in text:
            person = collection.person_of(text)
    except Exception:
        person = None
    if not person:
        return {'name': '未知卡牌', 'serial': text, 'rarity': '', 'tier': 0,
                'tier_label': 'N', 'score': 0}
    tier = int(person.get('tier') or 0)
    return {'name': person.get('name') or '未知卡牌',
            'serial': _person_serial(person) or text,
            'rarity': _tier_key(tier), 'tier': tier,
            'tier_label': _tier_label(tier),
            'score': int(person.get('score') or 0)}


async def _fill_coins(items: list) -> None:
    """给玩家列表补金币余额（经济模块不可用 / 查不到时留 ``None``）。"""
    if not items:
        return
    if not api.economy_ready():
        for item in items:
            item['coins'] = None
        return

    async def one(item: dict) -> None:
        item['coins'] = await _balance_of(item.get('user_id'))

    await asyncio.gather(*(one(item) for item in items))


def _admin_cards(user_id: str, save: dict, keyword: str = '', page: int = 0,
                 size: int = ADMIN_CARD_PAGE_SIZE) -> dict:
    """某个玩家的卡牌列表（支持按名字 / 编号模糊搜索 + 分页）。

    每张卡给：名字、稀有度、分数、收藏序号、是否在拍卖、是否收藏。
    没有关键字时只对"当前页"的卡求 person（大收藏也不会卡）；
    有关键字时必须逐张比对名字/编号（卡数据有缓存，上限 :data:`ADMIN_SEARCH_LIMIT`）。
    """
    collection = api.module('collection')
    empty = {'items': [], 'total': 0, 'page': 0, 'pages': 1, 'size': size,
             'q': keyword, 'degraded': True}
    if collection is None:
        return empty
    keys = collection.save_keys(save)
    indexes = collection.collect_indexes(save)
    favorites = set(collection.favorite_keys_of(save))
    locks = _auction_locks(user_id, save)
    needle = str(keyword or '').strip().lower()
    size = max(1, min(ADMIN_PAGE_MAX, int(size or ADMIN_CARD_PAGE_SIZE)))
    matched: list[dict] = []
    for key in (keys[:ADMIN_SEARCH_LIMIT] if needle else keys):
        person = collection.person_of(key, save) or {}
        name = str(person.get('name') or '未知卡牌')
        serial = _person_serial(person) or key
        if needle and (needle not in name.lower() and needle not in serial.lower()
                       and needle not in key):
            continue
        tier = int(person.get('tier') or 0)
        matched.append({
            'key': key, 'uid': key, 'name': name, 'serial': serial,
            'tier': tier, 'rarity': _tier_key(tier), 'tier_label': _tier_label(tier),
            'score': int(person.get('score') or 0),
            'collect_index': indexes.get(key),
            'favorite': key in favorites,
            'auctioning': key in locks,
            'auction_id': _int_of(locks.get(key), 0) or None,
        })
    total = len(matched)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    return {'items': matched[page * size:(page + 1) * size], 'total': total,
            'page': page, 'pages': pages, 'size': size, 'q': keyword,
            'degraded': False}


def _drop_auction_mirror(save: dict, uid: str, auction_id) -> bool:
    """清掉存档里的 ``auctionLocked[uid]`` 镜像（口径与 ``game.auction`` 一致）。"""
    if auction_id is None or not isinstance(save, dict):
        return False
    table = save.get('auctionLocked')
    if not isinstance(table, dict):
        return False
    try:
        same = int(table.get(uid) or 0) == int(auction_id)
    except (TypeError, ValueError):
        same = False
    if not same:
        return False
    table.pop(uid, None)
    return True


def _give_card_to(user_id: str, card: str, auction_id=None) -> bool:
    """把一张卡放回某人的收藏（``keys`` 去重；给了 auction_id 就顺手清拍卖锁）。"""
    uid = str(user_id or '').strip() or 'unknown'
    key = str(card or '').strip()
    if not key:
        return False
    with store.with_lock(uid):
        save = store.get_save(uid)
        keys = save.get('keys')
        if not isinstance(keys, list):
            keys = save['keys'] = []
        added = False
        if key not in keys:
            keys.append(key)
            added = True
        dropped = _drop_auction_mirror(save, uid, auction_id)
        if added or dropped:
            store.put_save(uid, save)
    return added


def _take_card_from(user_id: str, card: str) -> bool:
    """从某人收藏里摘掉一张卡（撤销"已领取"的分享时用）。"""
    collection = api.module('collection')
    uid = str(user_id or '').strip() or 'unknown'
    key = str(card or '').strip()
    if collection is None or not key or not hasattr(collection, 'remove_card'):
        return False
    with store.with_lock(uid):
        save = store.get_save(uid)
        undo = collection.remove_card(save, key)
        if undo is None:
            return False
        store.put_save(uid, save)
    return True


def _revoke_share(code: str) -> dict:
    """取消分享（幂等）：把卡退回原分享者，已领取的还要从领取者收藏里摘掉。

    幂等靠 ``share_log.status`` 的**条件更新**（``UPDATE ... WHERE status<>'revoked'``）：
    只有抢到这次翻转的调用才会搬卡；重复撤销直接回 ``already_revoked``，
    所以同一个码点两次也不会凭空多出一张卡。
    """
    text = str(code or '').strip()
    record = audit.get_share(text)
    if record is None:
        return {'ok': False, 'reason': 'not_found', 'detail': None,
                'error': '没有这个礼物码的分享记录（可能是别的机器人发的码）'}
    if record['status'] == audit.SHARE_REVOKED:
        return {'ok': False, 'reason': 'already_revoked', 'detail': record,
                'error': '这个礼物码已经撤销过了'}
    card, sharer, claimer = record['card'], record['sharer'], record['claimer']
    if not card or not sharer:
        return {'ok': False, 'reason': 'invalid', 'detail': record,
                'error': '分享记录不完整（缺卡牌或发起人），无法撤销'}
    previous = record['status']
    if not audit.revoke_share(text):        # 条件更新：抢到的那一次才继续
        return {'ok': False, 'reason': 'already_revoked', 'detail': audit.get_share(text),
                'error': '这个礼物码已经撤销过了'}
    removed = False
    try:
        if previous == audit.SHARE_CLAIMED and claimer and claimer != sharer:
            removed = _take_card_from(claimer, card)
        added = _give_card_to(sharer, card)
    except Exception as error:
        runtime.log.exception('撤销分享失败，回滚状态')
        audit.restore_share_status(text, previous)
        return {'ok': False, 'reason': 'error', 'detail': str(error),
                'error': '撤销分享失败，已回滚（卡和记录都没变，请稍后再试）'}
    audit.log('revoke_share', actor=ADMIN_ACTOR, target=text,
              detail=(f'取消分享 {card}：退回 {audit.mask_uid(sharer)}'
                      + (f'（从 {audit.mask_uid(claimer)} 收回）' if removed else '（未被领取）')),
              **{'code': text, 'from': sharer, 'to': claimer or '', 'uid': card,
                 'removed': removed, 'added': added})
    return {'ok': True, 'reason': None, 'error': None,
            'detail': {'code': text, 'card': card, 'from': sharer, 'to': claimer or '',
                       'removed_from_claimer': removed, 'returned_to_sharer': added},
            'card': card, 'from': sharer, 'to': claimer or '',
            'removed_from_claimer': removed, 'returned_to_sharer': added}


async def _revoke_auction(auction_id) -> dict:
    """撤回拍卖（幂等）：退买家金币 + 卡退回卖家。

    顺序（任何一步失败都不会"卡退了钱没退"）：

    1. 读记录：不存在 → ``not_found``；已成交/流拍/已撤回 → ``already_settled``；
       已到期（等后台结算）→ ``already_settled``（避免和结算任务抢同一场）；
    2. **有最高出价但经济模块不可用 → 整体拒绝（``no_economy``）**，卡和钱都不动；
    3. 条件更新把状态抢成 ``revoked``（``WHERE status='open' AND ends_at>?``）：
       抢不到说明别人先动了 → ``already_settled``（这一步就是"绝不重复退钱"的闸门）；
    4. ``economy.add`` 退买家金币；失败 → 把状态改回 ``open`` 并回滚（钱与卡都没动）；
    5. 卡退回卖家（``store.with_lock(seller)`` + ``keys`` 去重 + 清拍卖镜像）。
    """
    row = await asyncio.to_thread(audit.auction_row, auction_id)
    if row is None:
        return {'ok': False, 'reason': 'not_found', 'detail': None,
                'error': '没有这个拍卖（可能已被删除）'}
    status = row['status']
    if status != 'open':
        return {'ok': False, 'reason': 'already_settled', 'detail': row,
                'error': f'这场拍卖已经结束（{AUCTION_STATUS_TEXT.get(status, status)}），不能撤回'}
    now = int(time.time())
    if int(row['ends_at']) <= now:
        return {'ok': False, 'reason': 'already_settled', 'detail': row,
                'error': '这场拍卖已经到期，等后台结算，不能再撤回'}
    price = int(row['top_bid'] or 0)
    bidder = str(row['top_bidder'] or '')
    has_bid = bool(price and bidder)
    if has_bid and not api.economy_ready():
        return {'ok': False, 'reason': 'no_economy', 'detail': row,
                'error': '经济模块未加载：退不了买家金币，这次撤回整体取消（卡和钱都没动）'}
    if not await asyncio.to_thread(audit.mark_auction_revoked, auction_id, now):
        return {'ok': False, 'reason': 'already_settled',
                'detail': await asyncio.to_thread(audit.auction_row, auction_id),
                'error': '这场拍卖已经被结算或撤回过了'}
    refunded = 0
    try:
        if has_bid:
            economy = api.module('economy')
            try:
                appid = economy.default_appid()
            except Exception:
                appid = ''
            try:
                await economy.add(appid, bidder, price, 'auction_revoke',
                                  detail=f'auction#{auction_id} {row["pack"]}')
            except Exception as error:
                await asyncio.to_thread(audit.unmark_auction_revoked, auction_id)
                runtime.log.exception(f'撤回拍卖 #{auction_id} 退款失败，已回滚状态')
                return {'ok': False, 'reason': 'refund_failed', 'detail': str(error),
                        'error': '退买家金币失败，这次撤回已回滚（卡和钱都没动）'}
            refunded = price
        added = await asyncio.to_thread(_give_card_to, row['uid'], row['pack'], auction_id)
    except Exception as error:
        runtime.log.exception(f'撤回拍卖 #{auction_id} 退卡失败')
        audit.log('revoke_auction_error', actor=ADMIN_ACTOR, target=str(auction_id),
                  detail=(f'买家已退 {refunded} 金币，但卡 {row["pack"]} 退回卖家失败：'
                          f'{error}（需人工处理）'),
                  **{'id': row['id'], 'card': row['pack'], 'seller': row['uid'],
                     'buyer': bidder, 'refunded': refunded})
        return {'ok': False, 'reason': 'card_failed', 'detail': str(error),
                'error': f'买家已退 {refunded} 金币，但卡退回卖家失败，请人工处理'}
    detail = {'id': row['id'], 'card': row['pack'], 'seller': row['uid'],
              'buyer': bidder, 'refund': refunded, 'returned_to_seller': added}
    audit.log('revoke_auction', actor=ADMIN_ACTOR, target=str(row['id']),
              detail=(f"撤回拍卖 #{row['id']}：{row['pack']} 退回 "
                      f"{audit.mask_uid(row['uid'])}"
                      + (f"，买家 {audit.mask_uid(bidder)} 退 {refunded} 金币" if refunded else '')),
              **{'id': row['id'], 'card': row['pack'], 'seller': row['uid'],
                 'buyer': bidder, 'refund': refunded, 'returned': added})
    return {'ok': True, 'reason': None, 'error': None, 'detail': detail, **detail}


def _revoke_status(reason) -> int:
    """撤销类接口的 reason → HTTP 状态码（``None`` 表示成功）。"""
    if not reason:
        return 200
    return REVOKE_STATUS_CODE.get(str(reason), 400)


# ---- 读接口 ---------------------------------------------------------------


@register_route('GET', ADMIN_WHOAMI_PATH)
@_cors_wrap
async def api_admin_whoami(request: web.Request):
    """``GET /admin/whoami``：页面打开先调它验身份（403 就整页显示"无权访问"）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    try:
        summary = await asyncio.to_thread(audit.stats)
    except Exception:
        summary = {'logs': 0, 'shares': 0, 'last_ts': 0}
    return _reply({'ok': True, 'reason': None, 'detail': None, 'admin': True,
                   'openid': auth.mask_openid(openid), 'user_id': openid,
                   'logs': summary.get('logs') or 0,
                   'shares': summary.get('shares') or 0,
                   'economy': api.economy_ready(),
                   'modules': {'collection': api.module('collection') is not None,
                               'auction': api.module('auction') is not None}})


@register_route('GET', ADMIN_PLAYERS_PATH)
@_cors_wrap
async def api_admin_players(request: web.Request):
    """``GET /admin/players?q=&page=&size=``：玩家列表（分页 + 按用户 ID 搜索）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    keyword = str(request.query.get('q') or '').strip()
    page, size = _admin_page_params(request)
    try:
        payload = await asyncio.to_thread(audit.players, keyword, page, size)
        await _fill_coins(payload.get('items') or [])
    except Exception:
        runtime.log.exception('管理后台读取玩家列表失败')
        return _fail('error', '读取玩家列表失败，请稍后再试', 500)
    return _reply({'ok': True, 'reason': None, 'detail': None,
                   'economy': api.economy_ready(), **payload})


@register_route('GET', ADMIN_PLAYER_PATH)
@_cors_wrap
async def api_admin_player(request: web.Request):
    """``GET /admin/player?id=&q=&page=&size=``：一个玩家的档案 + 卡牌列表（可搜索分页）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    target = str(request.query.get('id') or '').strip()
    if not target:
        return _fail('invalid', '缺少玩家 id', 400)
    keyword = str(request.query.get('q') or '').strip()
    page, size = _admin_page_params(request, ADMIN_CARD_PAGE_SIZE)
    row = await asyncio.to_thread(audit.player, target)
    if row is None:
        return _fail('not_found', '没有这个玩家的存档', 404)
    try:
        cards = await asyncio.to_thread(_admin_cards, row['user_id'], row['save'],
                                        keyword, page, size)
    except Exception:
        runtime.log.exception('管理后台读取玩家卡牌失败')
        return _fail('error', '读取玩家卡牌失败，请稍后再试', 500)
    coins = await _balance_of(row['user_id'])
    user = {'user_id': row['user_id'], 'uid_masked': audit.mask_uid(row['user_id']),
            'cards': audit.card_count(row['save']),
            'level': audit.level_of(row['save']),
            'coins': coins, 'updated_at': row['updated_at'], 'time': row['time']}
    return _reply({'ok': True, 'reason': None, 'detail': None, 'user': user,
                   'economy': api.economy_ready(), **cards})


@register_route('GET', ADMIN_LOGS_PATH)
@_cors_wrap
async def api_admin_logs(request: web.Request):
    """``GET /admin/logs?kind=&page=&size=``：操作日志（按类型过滤 + 分页）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    kind = str(request.query.get('kind') or '').strip()
    page, size = _admin_page_params(request, ADMIN_LOG_PAGE_SIZE)
    try:
        items = await asyncio.to_thread(audit.query, kind or None, None, size, page * size)
        total = await asyncio.to_thread(audit.count, kind or None)
        kind_list = await asyncio.to_thread(audit.kinds)
    except Exception:
        runtime.log.exception('管理后台读取操作日志失败')
        return _fail('error', '读取操作日志失败，请稍后再试', 500)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, page))
    return _reply({'ok': True, 'reason': None, 'detail': None, 'items': items,
                   'total': total, 'page': page, 'pages': pages, 'size': size,
                   'kind': kind, 'kinds': kind_list})


@register_route('GET', ADMIN_KINDS_PATH)
@_cors_wrap
async def api_admin_kinds(request: web.Request):
    """``GET /admin/kinds``：日志类型列表（下拉框用）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    items = await asyncio.to_thread(audit.kinds)
    return _reply({'ok': True, 'reason': None, 'detail': None, 'items': items,
                   'total': len(items)})


@register_route('GET', ADMIN_SHARES_PATH)
@_cors_wrap
async def api_admin_shares(request: web.Request):
    """``GET /admin/shares?page=&status=``：分享记录（礼物码 / 发起人 / 卡 / 状态）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    status = str(request.query.get('status') or '').strip()
    page, size = _admin_page_params(request)
    try:
        payload = await asyncio.to_thread(audit.list_shares, page, size, status or None)
    except Exception:
        runtime.log.exception('管理后台读取分享记录失败')
        return _fail('error', '读取分享记录失败，请稍后再试', 500)
    for item in payload.get('items') or []:
        item.update(_card_brief_of(item.get('card')))
        item['sharer_masked'] = audit.mask_uid(item.get('sharer'))
        item['claimer_masked'] = (audit.mask_uid(item['claimer'])
                                  if item.get('claimer') else '')
        item['status_text'] = SHARE_STATUS_TEXT.get(item.get('status'),
                                                    item.get('status') or '')
        item['revocable'] = item.get('status') != audit.SHARE_REVOKED
    return _reply({'ok': True, 'reason': None, 'detail': None,
                   'status_text': SHARE_STATUS_TEXT, **payload})


@register_route('GET', ADMIN_AUCTIONS_PATH)
@_cors_wrap
async def api_admin_auctions(request: web.Request):
    """``GET /admin/auctions?status=&page=``：拍卖列表（进行中/已成交/流拍/已撤回）。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    status = str(request.query.get('status') or '').strip()
    page, size = _admin_page_params(request)
    try:
        payload = await asyncio.to_thread(audit.auctions, status or None, page, size)
    except Exception:
        runtime.log.exception('管理后台读取拍卖列表失败')
        return _fail('error', '读取拍卖列表失败，请稍后再试', 500)
    now = int(time.time())
    for item in payload.get('items') or []:
        item.update(_card_brief_of(item.get('pack')))
        item['status_text'] = AUCTION_STATUS_TEXT.get(item.get('status'),
                                                      item.get('status') or '')
        item['remaining'] = max(0, int(item.get('ends_at') or 0) - now)
        item['revocable'] = bool(item.get('status') == 'open'
                                 and int(item.get('ends_at') or 0) > now)
    return _reply({'ok': True, 'reason': None, 'detail': None, 'now': now,
                   'economy': api.economy_ready(), 'status_text': AUCTION_STATUS_TEXT,
                   **payload})


# ---- 撤销（写接口）--------------------------------------------------------


@register_route('POST', ADMIN_REVOKE_SHARE_PATH)
@_cors_wrap
async def api_admin_revoke_share(request: web.Request):
    """``POST /admin/revoke/share`` ``{code}``：取消分享，把卡退回原分享者。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON', 400)
    code = str(payload.get('code') or '').strip()
    if not code:
        return _fail('invalid', '缺少 code（礼物码）', 400)
    try:
        result = await asyncio.to_thread(_revoke_share, code)
    except Exception:
        runtime.log.exception('撤销分享失败')
        return _fail('error', '撤销分享失败，请稍后再试', 500)
    return _reply(result, _revoke_status(result.get('reason')))


@register_route('POST', ADMIN_REVOKE_AUCTION_PATH)
@_cors_wrap
async def api_admin_revoke_auction(request: web.Request):
    """``POST /admin/revoke/auction`` ``{id}``：撤回拍卖，退买家金币 + 卡退回卖家。"""
    openid, denied = await _admin_guard(request)
    if denied is not None:
        return denied
    payload = await _read_json(request)
    if payload is None:
        return _fail('invalid', '请求体不是合法 JSON', 400)
    auction_id = _int_of(payload.get('id'), 0)
    if auction_id <= 0:
        return _fail('invalid', '缺少合法的 id（拍卖编号）', 400)
    try:
        result = await _revoke_auction(auction_id)
    except Exception:
        runtime.log.exception('撤回拍卖失败')
        return _fail('error', '撤回拍卖失败，请稍后再试', 500)
    return _reply(result, _revoke_status(result.get('reason')))


@register_route('OPTIONS', ADMIN_REVOKE_SHARE_PATH, auth=False)
@register_route('OPTIONS', ADMIN_REVOKE_AUCTION_PATH, auth=False)
async def api_admin_preflight(request: web.Request):
    """管理后台写接口的跨域预检（同源部署用不到，托管到外部域名时才需要）。"""
    return await api_preflight(request)


def register_admin_page() -> None:
    """注册管理后台页面（``register()`` 调用；重复调用无副作用）。"""
    register_page(
        key=ADMIN_PAGE_KEY,
        label=ADMIN_PAGE_LABEL,
        source='plugin',
        source_name='bcards100',
        html_file=runtime.resource_path('assets/admin.html'),
        icon='shield',
    )


def unregister_admin() -> None:
    """注销管理后台页面与全部 admin 路由（``on_unload`` 调用）。"""
    unregister_page(ADMIN_PAGE_KEY)
    for method, path, _handler in admin_routes():
        unregister_route(method, path)


def admin_routes() -> list:
    """管理后台的路由表 ``[(method, path, handler)]``（``web_demo`` 与测试复用）。"""
    return [
        ('GET', ADMIN_WHOAMI_PATH, api_admin_whoami),
        ('GET', ADMIN_PLAYERS_PATH, api_admin_players),
        ('GET', ADMIN_PLAYER_PATH, api_admin_player),
        ('GET', ADMIN_LOGS_PATH, api_admin_logs),
        ('GET', ADMIN_KINDS_PATH, api_admin_kinds),
        ('GET', ADMIN_SHARES_PATH, api_admin_shares),
        ('GET', ADMIN_AUCTIONS_PATH, api_admin_auctions),
        ('POST', ADMIN_REVOKE_SHARE_PATH, api_admin_revoke_share),
        ('POST', ADMIN_REVOKE_AUCTION_PATH, api_admin_revoke_auction),
        ('OPTIONS', ADMIN_REVOKE_SHARE_PATH, api_admin_preflight),
        ('OPTIONS', ADMIN_REVOKE_AUCTION_PATH, api_admin_preflight),
    ]
