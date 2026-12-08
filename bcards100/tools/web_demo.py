#!/usr/bin/env python3
"""不启动整个框架，单独把插件的 HTTP 路由跑起来（curl 自测 / 本地演示）。

用法（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 plugins/bcards100/tools/web_demo.py --port 8099

    # 1) 拿登录码
    curl -s -XPOST localhost:8099/api/ext/bcards100/login/new
    # 2) 模拟"用户在 QQ 里发 /登录 <码>"
    curl -s "localhost:8099/dev/confirm?code=<码>&openid=demo-user"
    # 3) 网页轮询换 token（-c 存 cookie）
    curl -s -XPOST localhost:8099/api/ext/bcards100/login/poll -c /tmp/jar.txt \\
         -H 'Content-Type: application/json' -d '{"code":"<码>"}'
    # 4) 用 cookie 读写存档
    curl -s localhost:8099/api/ext/bcards100/state -b /tmp/jar.txt | head -c 200
    curl -s localhost:8099/api/ext/bcards100/login/whoami -b /tmp/jar.txt
    # 5) 网页本体与桥接脚本
    curl -s localhost:8099/bcards/ | head -c 120
    curl -s localhost:8099/bcards/bridge.js | head

它挂的是**真实**的处理函数，不是假实现：

* ``/api/ext/bcards100/**`` 取自 ``handlers.web.api_routes()``（与框架
  ``register_route`` 注册的同一批 handler），只跳过面板登录校验（这个进程里没有面板）；
* ``/bcards/`` 与 ``/bcards/bridge.js`` 取自 ``handlers.web.site_routes()``；
* 额外的 ``/dev/confirm`` 只是模拟 QQ 侧那条 ``/登录 <码>`` 指令，方便纯 curl 演示。

数据库落在插件自己的 ``data/`` 下（可用 ``--data-dir`` 指到临时目录，避免弄脏真档）。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
PLUGIN_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


def _bootstrap_path() -> None:
    """让脚本能直接运行：仓库根目录进 sys.path（``import plugins.bcards100``）。"""
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)


def _load_plugin():
    """按框架的方式导入插件模块（框架外 ``runtime`` 自动退化到插件自己的 data/）。"""
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import auth, store, webstate
    from plugins.bcards100.handlers import web as plugin_web

    return runtime, auth, store, webstate, plugin_web


def build_app(plugin_web, auth, *, host_hint: str = ''):
    """把插件路由拼成一个独立的 aiohttp 应用。"""
    from aiohttp import web

    app = web.Application(client_max_size=32 * 1024 * 1024)
    mounted: list[str] = []

    # ---- 插件的 /api/ext 路由（绕开面板登录，直接把 handler 挂上）----
    for method, path, handler in plugin_web.api_routes():
        app.router.add_route(method, path, handler)
        mounted.append(f'{method} {path}')

    # ---- /bcards/ 与 /bcards/bridge.js ----
    for method, path, handler in plugin_web.site_routes():
        app.router.add_get(path, handler)
        mounted.append(f'{method} {path}')
    app.router.add_get('/bcards', lambda request: web.HTTPFound(plugin_web.SITE_PATH))

    # ---- 演示用：模拟 QQ 侧的 /登录 <码> ----
    async def dev_confirm(request):
        code = request.query.get('code') or ''
        openid = request.query.get('openid') or 'demo-user'
        if not code:
            return web.json_response({'ok': False, 'error': '缺少 code 参数'}, status=400)
        ok = await asyncio.to_thread(auth.confirm, code, openid)
        return web.json_response({
            'ok': ok,
            'code': code,
            'openid': openid,
            'note': '这一步等价于用户在 QQ 里给机器人发 /登录 <码>' if ok
                    else '登录码无效或已过期，请在网页上重新获取',
        })

    async def dev_index(request):
        routes = ''.join(f'<li><code>{item}</code></li>' for item in sorted(set(mounted)))
        return web.Response(content_type='text/html', charset='utf-8', text=(
            '<!DOCTYPE html><meta charset="utf-8"><title>bcards web_demo</title>'
            '<h1>1000亿分之一 · web_demo</h1>'
            f'<p>网页本体：<a href="{plugin_web.SITE_PATH}">{plugin_web.SITE_PATH}</a>'
            f'（未放 index.html 时会显示说明页）</p>'
            f'<p>模拟 QQ 确认：<code>/dev/confirm?code=&lt;码&gt;&amp;openid=demo-user</code></p>'
            f'<ul>{routes}</ul>'))
    app.router.add_get('/', dev_index)
    app.router.add_get('/dev/confirm', dev_confirm)
    app.router.add_post('/dev/confirm', dev_confirm)
    return app, mounted


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='用 aiohttp 单独跑插件的网页接口（自测/演示）')
    parser.add_argument('--host', default='127.0.0.1', help='监听地址（默认 127.0.0.1）')
    parser.add_argument('--port', type=int, default=8099, help='监听端口（默认 8099）')
    parser.add_argument('--data-dir', default='', help='数据目录（默认插件自带 data/，可指到临时目录）')
    args = parser.parse_args(argv)

    _bootstrap_path()
    runtime, auth, store, webstate, plugin_web = _load_plugin()
    if args.data_dir:
        runtime.set_data_dir(args.data_dir)
        store.close()
        auth.close()

    from aiohttp import web

    app, mounted = build_app(plugin_web, auth)
    base = f'http://{args.host}:{args.port}'
    print('=' * 68)
    print('1000亿分之一 · 网页接口自测服务（不启动框架）')
    print(f'数据目录: {runtime.data_dir()}')
    print(f'网页本体: {base}{plugin_web.SITE_PATH}')
    print(f'原版 index.html: {plugin_web.site_index_path()}')
    print(f'桥接脚本: {base}{plugin_web.BRIDGE_PATH}')
    print('已挂载路由:')
    for item in mounted:
        print(f'  {item}')
    print('演示：')
    print(f'  curl -s -XPOST {base}/api/ext/bcards100/login/new')
    print(f'  curl -s "{base}/dev/confirm?code=<码>&openid=demo-user"')
    print(f"  curl -s -XPOST {base}/api/ext/bcards100/login/poll -c /tmp/jar.txt "
          "-H 'Content-Type: application/json' -d '{\"code\":\"<码>\"}'")
    print(f'  curl -s {base}/api/ext/bcards100/state -b /tmp/jar.txt')
    print(f'  curl -s {base}/bcards/bridge.js | head')
    print('=' * 68)
    try:
        web.run_app(app, host=args.host, port=args.port, print=None)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()
        auth.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
