"""Web 预览页 / 预览接口的测试（aiohttp 测试客户端直接请求处理器）。

真实部署里 ``/api/ext/**`` 由面板的 ``handle_ext_route`` 分发并做登录校验，
这里为了不依赖面板登录态，直接把插件注册的处理器挂到一个最小 aiohttp 应用上，
验证的是"route handler + 渲染服务"这条链路本身。
"""

from __future__ import annotations

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from plugins.bcards100.handlers import web as plugin_web


def _client_app() -> web.Application:
    app = web.Application()
    app.router.add_get(plugin_web.PREVIEW_PATH, plugin_web.api_preview)
    app.router.add_get(plugin_web.STATUS_PATH, plugin_web.api_status)
    return app


def _run(coro):
    return asyncio.run(coro)


async def _preview(url: str) -> tuple[int, bytes, str]:
    async with TestClient(TestServer(_client_app())) as client:
        response = await client.get(url)
        return response.status, await response.read(), response.headers.get('Content-Type', '')


def test_preview_returns_png(data_dir):
    status, body, content_type = _run(_preview(
        f'{plugin_web.PREVIEW_PATH}?id=0017252811549-0329&width=640'))
    assert status == 200
    assert content_type.startswith('image/png')
    assert body[:8] == b'\x89PNG\r\n\x1a\n'
    assert len(body) > 20 * 1024


def test_preview_json_fields(data_dir):
    async def call():
        async with TestClient(TestServer(_client_app())) as client:
            response = await client.get(
                f'{plugin_web.PREVIEW_PATH}?id=17252811549:329&format=json&width=640')
            assert response.status == 200
            return json.loads(await response.text())

    payload = _run(call())
    assert payload['ok'] is True
    fields = payload['fields']
    # 编号格式以卡面绘制模块为准（两边共用同一个函数），这里只校验"能被解析回来"
    assert fields['serial'].endswith('-0329')
    assert fields['serial'].lstrip('0') == '17252811549-0329'
    assert fields['rarity'] in ('N', 'R', 'SR', 'SSR', 'UR')
    assert isinstance(fields['score'], int)
    assert len(fields['attributes']) == 6
    assert payload['image'].startswith('data:image/png;base64,')
    assert payload['width'] == 640


def test_preview_random_batch(data_dir):
    async def call():
        async with TestClient(TestServer(_client_app())) as client:
            response = await client.get(
                f'{plugin_web.PREVIEW_PATH}?count=4&width=640&seed=dev')
            assert response.status == 200
            return json.loads(await response.text())

    payload = _run(call())
    assert payload['ok'] is True
    assert len(payload['cards']) == 4
    for card in payload['cards']:
        assert card['image'].startswith('data:image/png;base64,')
        assert card['fields']['serial']


def test_preview_bad_id(data_dir):
    status, body, _ = _run(_preview(f'{plugin_web.PREVIEW_PATH}?id=乱写的东西'))
    assert status == 400
    payload = json.loads(body)
    assert payload['ok'] is False
    assert 'id' in payload['error'] or '编号' in payload['error']


def test_status_endpoint(data_dir):
    async def call():
        async with TestClient(TestServer(_client_app())) as client:
            response = await client.get(plugin_web.STATUS_PATH)
            assert response.status == 200
            return json.loads(await response.text())

    payload = _run(call())
    assert payload['ok'] is True
    assert 'modules' in payload and 'cache' in payload
    assert payload['widths'] == list(plugin_web.WIDTHS)


def test_page_registered(data_dir):
    """页面注册表里能看到插件页面，且 HTML 能读出来（on_unload 才注销）。"""
    from core.plugin.web_pages import get_page_html, get_pages

    plugin_web.register()
    keys = [page['key'] for page in get_pages()]
    assert plugin_web.PAGE_KEY in keys
    html = get_page_html(plugin_web.PAGE_KEY)
    assert 'bcards100/preview' in html
    plugin_web.unregister()
    assert plugin_web.PAGE_KEY not in [page['key'] for page in get_pages()]
