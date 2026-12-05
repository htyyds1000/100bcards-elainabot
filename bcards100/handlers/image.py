"""图片消息 → 礼物码（原版「从相册导入」的等价能力）。

原版网页版可以点「从相册导入」选一张别人发来的分享卡图片，浏览器解码图片里
的 12×12 水印拿到礼物码再领卡（`readGiftPicture`）。QQ 里没有相册选择器，
所以这里做成"直接把图片发进聊天"：

    @我 + 一张分享卡图片  →  下载图片 → `gift.read_gift_picture()` → 解出码
                          →  当成用户发了 `/礼物 <码>`（复用 `commands.act_gift`）

三条硬约定（避免变成刷屏机器人）：

* **解不出来就完全静默**：没有图片 / 图片里没有水印 / 水印校验不过 / 下载失败，
  一律不回任何消息（只写日志），不打扰群聊。
* 下载超时 8 秒、体积上限 8MB：手机上拍的巨图直接放弃，不拖住事件循环。
* 解码（纯 CPU 的洪泛扫描）走 ``asyncio.to_thread``，异常由 ``commands.guard``
  统一兜底成友好提示。
"""

from __future__ import annotations

import asyncio
import html

from core.message.event import (
    C2C_MESSAGE_CREATE,
    DIRECT_MESSAGE_CREATE,
    GROUP_AT_MESSAGE_CREATE,
    GROUP_MESSAGE_CREATE,
)
from core.plugin.decorators import handler

from .. import runtime
from . import commands

#: 下载超时（秒），比框架的 handler 上限短得多，超时就当"没这张图"
DOWNLOAD_TIMEOUT = 8.0
#: 图片体积上限（字节）：超过直接放弃（分享卡本身只有 ~60KB）
MAX_IMAGE_BYTES = 8 * 1024 * 1024
#: 触发本处理器的消息类型（群里 @ 我 / 单聊）
MESSAGE_TYPES = (
    GROUP_AT_MESSAGE_CREATE,
    GROUP_MESSAGE_CREATE,
    C2C_MESSAGE_CREATE,
    DIRECT_MESSAGE_CREATE,
)


def image_url_of(event) -> str | None:
    """取消息里第一张图片的 URL（``event.image_url`` 优先，其次 ``attachments``）。"""
    url = getattr(event, 'image_url', None)
    if isinstance(url, str) and url.strip():
        return html.unescape(url.strip())
    attachments = getattr(event, 'attachments', None) or []
    if not isinstance(attachments, (list, tuple)):
        return None
    for item in attachments:
        if not isinstance(item, dict):
            continue
        content_type = str(item.get('content_type') or '')
        if not content_type.startswith('image/'):
            continue
        value = item.get('url') or ''
        if str(value).strip():
            return html.unescape(str(value).strip())
    return None


async def download(url: str) -> bytes | None:
    """下载图片字节（失败/超时/过大都返回 ``None``，不抛异常）。"""
    try:
        import aiohttp
    except ImportError:  # 框架里一定有 aiohttp；没有就安静跳过
        runtime.log.warning('aiohttp 不可用，跳过图片礼物码')
        return None
    timeout = aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as response:
                if response.status != 200:
                    runtime.log.info(f'图片礼物码：下载失败 HTTP {response.status}')
                    return None
                payload = await response.content.read(MAX_IMAGE_BYTES + 1)
    except asyncio.TimeoutError:
        runtime.log.info('图片礼物码：下载超时')
        return None
    except Exception as error:  # 断网、URL 过期、非法响应……
        runtime.log.info(f'图片礼物码：下载失败 {error}')
        return None
    if not payload or len(payload) > MAX_IMAGE_BYTES:
        runtime.log.info('图片礼物码：图片为空或过大')
        return None
    return payload


def decode(payload: bytes) -> str | None:
    """在图片里找水印并解出礼物码（同步、CPU 密集，调用方套 ``to_thread``）。"""
    from ..game import gift

    read = getattr(gift, 'read_gift_picture', None)
    if read is None:
        runtime.log.warning('gift.read_gift_picture 不存在，跳过图片礼物码')
        return None
    try:
        return read(payload)
    except Exception as error:
        runtime.log.warning(f'图片礼物码解码失败: {error}')
        return None


async def extract_code(event) -> str | None:
    """图片消息 → 礼物码（没有就 ``None``）。"""
    url = image_url_of(event)
    if not url:
        return None
    payload = await download(url)
    if not payload:
        return None
    return await asyncio.to_thread(decode, payload)


@handler(r'.*', name='图片礼物码', desc='从分享卡图片里解出礼物码并领卡',
         priority=-10, event_types=MESSAGE_TYPES)
@commands.guard
async def on_image_message(event, match):
    """收到图片时试着解礼物码；解不出来就静默。"""
    code = await extract_code(event)
    if not code:
        return None
    runtime.log.info(f'图片礼物码：识别到 {str(code)[:5]}…，当作 /礼物 处理')
    return await commands.act_gift(event, code, source='image')
