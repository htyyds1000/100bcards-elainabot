"""QQ 侧登录入口：``/登录``（别名 ``/登入`` ``/login``）。

主路径（v2，用户定稿）
---------------------
用户在**私聊**里发一条 ``/登录``（不带参数）→ 这里调用 :func:`game.auth.issue_for`
给这个 QQ 签发一条会话 token → 回一条带 token 的链接：

.. code-block:: text

    🔑 网页登录链接（30 天有效，一次一条，重新 /登录 会作废旧链接）
    https://<网页域名>/#token=<TOKEN>

用 ``#`` 而不是 ``?``：hash 片段不会发 Referer、不会进服务端访问日志。
网页打开后 bridge.js 会把 token 读出来存进 localStorage 并立刻从地址栏抹掉，
之后读接口用 ``?token=``、写接口用 ``Authorization: Bearer``（不用 cookie 做跨域会话）。

兼容路径
--------
``/登录 <6 位码>`` 仍是"网页发起式登录"：网页点「获取登录码」→ 用户在 QQ 里发码 →
网页轮询换 token。这条链路保留（见 :mod:`handlers.web` 的 ``/login/new`` / ``/login/poll``），
但不再是玩家需要知道的主流程。

**token 绝不写日志**：日志里只有打过掩码的 openid。
"""

from __future__ import annotations

import asyncio

from core.plugin.decorators import handler

from .. import runtime
from ..game import auth

#: 没配 ``web.site_url`` 时的兜底网页地址（= GitHub Pages 上那份）
DEFAULT_SITE_URL = 'https://htyyds1000.github.io/100bcards-elainabot/'
#: 链接有效期文案（与 :data:`game.auth.SESSION_IDLE_SECONDS` 对齐：30 天滚动续期）
LINK_TTL_TEXT = '30 天'
#: 带链接的那条回复（第一行是口径说明，第二行是链接）
LINK_TEXT = '🔑 网页登录链接（{ttl}有效，一次一条，重新 /登录 会作废旧链接）\n{link}'
#: 6 位码兼容路径：成功文案
LOGIN_OK = '网页已登录：用这个 QQ 的身份进去吧，你看到的存档就是机器人这边的。'
#: 6 位码兼容路径：失败文案
LOGIN_FAIL = '登录码无效或已过期，请在网页上重新获取。'
#: 群里 / 频道里发 ``/登录`` 的提示：链接里带凭证，不能在大庭广众下发
GROUP_HINT = '登录链接里带着你的登录凭证，只能私聊发给我：点我头像 → 私聊 → 发 /登录。'
#: 拿不到身份时的提示
NO_IDENTITY = '拿不到你的 QQ 身份，换个网络/客户端再试一次 /登录。'


def _cmd():
    """惰性拿 commands 模块（顶层 import 会和 handlers/__init__ 形成循环）。"""
    from . import commands as module

    return module


def _openid(event) -> str:
    """网页登录认的身份：优先 QQ 的 openid，退化到 user_id。"""
    return str(getattr(event, 'user_openid', '') or getattr(event, 'user_id', '') or '').strip()


def _in_group(event) -> bool:
    """这条消息是不是来自群 / 频道（是的话不许发链接，避免凭证外泄）。"""
    if bool(getattr(event, 'is_group', False)) or bool(getattr(event, 'is_channel', False)):
        return True
    return bool(str(getattr(event, 'group_id', '') or '').strip())


def site_url() -> str:
    """网页地址（配置 ``web.site_url``，默认 GitHub Pages 那份），统一补结尾斜杠。"""
    try:
        raw = str(runtime.config_get('web.site_url', '') or '').strip()
    except Exception:                      # 配置坏了也不能让 /登录 挂掉
        runtime.log.warning('读取 web.site_url 失败，使用默认网页地址')
        raw = ''
    if not raw:
        raw = DEFAULT_SITE_URL
    return raw.rstrip('/') + '/'


def login_link(token: str, base: str | None = None) -> str:
    """把 token 拼成网页登录链接（``<网页地址>#token=<TOKEN>``）。"""
    root = str(base).strip() if base else site_url()
    if not root:
        root = DEFAULT_SITE_URL
    if not root.endswith('/'):
        root += '/'
    return f'{root}#token={str(token or "").strip()}'


def link_text(token: str, base: str | None = None) -> str:
    """``/登录`` 的完整回复文案（单测与 handler 共用同一份口径）。"""
    return LINK_TEXT.format(ttl=LINK_TTL_TEXT, link=login_link(token, base))


@handler(r'^/?(?:登录|登入|login)\s*([0-9A-Za-z]{4,12})?$',
         name='网页登录', desc='私聊发 /登录 拿网页登录链接（旧的 6 位码登录仍兼容）')
@_cmd().guard
async def cmd_login(event, match):
    """``/登录``（无参数）→ 签发链接；``/登录 <码>`` → 兼容的码确认。"""
    code = (match.group(1) if match and match.lastindex else '') or ''
    openid = _openid(event)
    if not openid:
        # 拿不到身份就签不出会话，直接告诉用户，不要静默失败
        return await event.reply(NO_IDENTITY)

    if code.strip():
        # ---- 兼容路径：网页发起的 6 位码 ----
        try:
            ok = await asyncio.to_thread(auth.confirm, code, openid)
        except Exception:
            runtime.log.exception('登录码确认失败')
            return await event.reply(LOGIN_FAIL)
        if ok:
            runtime.log.info(f'网页登录码已确认（用户 {auth.mask_openid(openid)}）')
            return await event.reply(LOGIN_OK)
        return await event.reply(LOGIN_FAIL)

    # ---- 主路径：直接签发带 token 的链接 ----
    if _in_group(event):
        return await event.reply(GROUP_HINT)
    try:
        token = await asyncio.to_thread(auth.issue_for, openid)
    except Exception:
        runtime.log.exception('网页登录链接签发失败')
        return await event.reply('登录链接签发失败，请稍后再发一次 /登录。')
    runtime.log.info(f'网页登录链接已签发（用户 {auth.mask_openid(openid)}，{LINK_TTL_TEXT}有效）')
    return await event.reply(link_text(token))
