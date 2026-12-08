"""QQ 侧登录确认：``/登录 <码>``（别名 ``/login``）。

网页点「获取登录码」会得到一个 6 位码（5 分钟有效），用户在 QQ 里发给机器人，
就等于"用这个 QQ 的身份进入网页"——读写的还是机器人这边同一份存档。

这里**只做确认**，不签发 token：token 由网页下一次轮询 ``/login/poll`` 时
才生成（见 :mod:`game.auth`），并且同一 openid 只保留一条会话，
所以重新登录会让旧设备上的页面在下一次请求时吃到 401、回到登录浮层。
"""

from __future__ import annotations

import asyncio

from core.plugin.decorators import handler

from .. import runtime
from ..game import auth

#: 成功文案（与 PLAN_WEB.md 的口径一致：不是绑定，是登录）
LOGIN_OK = '网页已登录：用这个 QQ 的身份进去吧，你看到的存档就是机器人这边的。'
#: 失败文案
LOGIN_FAIL = '登录码无效或已过期，请在网页上重新获取。'
#: 不带码时的用法提示
LOGIN_USAGE = '用法：/登录 <6 位登录码>（登录码在网页上点「获取登录码」得到，5 分钟内有效）'


def _cmd():
    """惰性拿 commands 模块（顶层 import 会和 handlers/__init__ 形成循环）。"""
    from . import commands as module

    return module


def _openid(event) -> str:
    """网页登录认的身份：优先 QQ 的 openid，退化到 user_id。"""
    return str(getattr(event, 'user_openid', '') or getattr(event, 'user_id', '') or '').strip()


@handler(r'^/?(?:登录|登入|login)\s*([0-9A-Za-z]{4,12})?$',
         name='网页登录', desc='用 6 位登录码登录网页（/登录 <码>）')
@_cmd().guard
async def cmd_login(event, match):
    """``/登录 <码>``：确认网页登录码。"""
    code = (match.group(1) if match and match.lastindex else '') or ''
    openid = _openid(event)
    if not code.strip():
        return await event.reply(LOGIN_USAGE)
    if not openid:
        # 拿不到身份就签不出会话，直接告诉用户，不要静默失败
        return await event.reply(LOGIN_FAIL)
    try:
        ok = await asyncio.to_thread(auth.confirm, code, openid)
    except Exception:
        runtime.log.exception('登录码确认失败')
        return await event.reply(LOGIN_FAIL)
    if ok:
        runtime.log.info(f'网页登录已确认（用户 {auth.mask_openid(openid)}）')
        return await event.reply(LOGIN_OK)
    return await event.reply(LOGIN_FAIL)
