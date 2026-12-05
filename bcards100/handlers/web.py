"""Web 预览页与预览接口（审卡面用，不用进 QQ 就能出图）。

* 页面：``register_page(key='bcards100')`` → ``assets/panel.html``
* 接口：``GET /api/ext/bcards100/preview``
    - ``?id=0017252811549-0329&age=329&width=760`` → ``image/png``
    - ``?id=...&format=json`` → ``application/json``（完整字段 + base64 图）
    - ``?count=10&seed=42`` → 随机 10 张，返回 JSON 列表
* 接口：``GET /api/ext/bcards100/status`` → 模块就绪状态 / 缓存 / 配置

``key`` 必须全局唯一，``main.on_unload`` 会调用 :func:`unregister` 注销页面与路由。
"""

from __future__ import annotations

import asyncio
import base64
import time

from aiohttp import web

from core.plugin.web_pages import register_page, register_route, unregister_page, unregister_route

from .. import runtime
from ..game import api, data as game_data
from ..render import service
from . import texts

PAGE_KEY = 'bcards100'
PREVIEW_PATH = '/api/ext/bcards100/preview'
STATUS_PATH = '/api/ext/bcards100/status'

#: 预览页允许的宽度（与前端下拉框一致）
WIDTHS = (640, 760, 900, 1080)


def register() -> None:
    """注册 Web 面板页面（导入期调用，必须早于任何请求）。"""
    register_page(
        key=PAGE_KEY,
        label='1000亿分之一',
        source='plugin',
        source_name='bcards100',
        html_file=runtime.resource_path('assets/panel.html'),
        icon='image',
    )


def unregister() -> None:
    """注销页面与路由（``on_unload`` 调用）。"""
    unregister_page(PAGE_KEY)
    unregister_route('GET', PREVIEW_PATH)
    unregister_route('GET', STATUS_PATH)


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


@register_route('GET', PREVIEW_PATH)
async def api_preview(request: web.Request):
    """``GET /api/ext/bcards100/preview``（需要面板登录）。"""
    return await handle_preview(request)


@register_route('GET', STATUS_PATH)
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
