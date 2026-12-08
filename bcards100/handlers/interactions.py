"""按钮回调分发（``INTERACTION_CREATE``）。

所有 ``type=1`` 按钮的 data 都以 ``bc:`` 开头，统一从这个入口进：
先 ``event.set_callback_code(0)`` 应答平台（必须在做耗时工作之前），
再按 data 里的短 ID 分发到 :mod:`handlers.commands` 里同一批动作函数，
这样指令与按钮共用一套逻辑，不会出现"按钮能做、指令不能做"的分叉。
"""

from __future__ import annotations

import asyncio

from core.message.event import INTERACTION_CREATE
from core.plugin.decorators import handler

from .. import runtime
from . import auction, buttons, commands, shop as shop_handlers, texts


async def _dispatch(event, action: str) -> None:
    """解析 ``bc:<动作>[:参数…]`` 并执行。"""
    parts = [part for part in str(action or '').split(':') if part != '']
    if not parts:
        return
    head, args = parts[0], parts[1:]
    if head == 'draw':
        return await commands.act_draw(event)
    if head == 'pack':
        return await commands.act_switch_pack(event, args[0] if args else 'base')
    if head == 'pk':
        return await commands.act_packs(event, int(args[0]) if args and args[0].isdigit() else 0)
    if head == 'market':
        return await commands.act_market(event)
    if head == 'claim':
        return await commands.act_claim(event, int(args[0]) if args and args[0].isdigit() else 0)
    if head == 'base':
        return await commands.act_claim_base(event)
    if head == 'gold':
        return await commands.act_claim_gold(event)
    if head == 'binder':
        return await commands.act_binder(event)
    if head == 'tier':
        tier = args[0] if args else None
        return await commands.act_binder(event, _tier_value(tier), 0)
    if head == 'pg':
        page = int(args[0]) if args and args[0].isdigit() else 0
        tier = args[1] if len(args) > 1 else None
        return await commands.act_binder(event, _tier_value(tier), page)
    if head == 'level':
        return await commands.act_level(event)
    if head == 'trophy':
        return await commands.act_trophies(event)
    if head == 'my':
        return await commands.act_my(event)
    if head == 'share':
        return await commands.act_share(event, args[0] if args else None)
    if head == 'find':
        return await commands.act_find(event, args[0] if args else None)
    if head == 'gift':
        return await commands.act_gift(event, args[0] if args else None)
    if head == 'help':
        return await commands.act_help(event)
    if head == 'settings':
        return await commands.act_settings(event)
    if head == 'set':
        # bc:set:render.show_collect_index（路径里带点，split(':') 不影响）
        return await commands.act_toggle_setting(event, ':'.join(args))
    if head == 'reset':
        return await commands.act_reset(event)
    if head == 'shop':
        # bc:shop[:页]：商店页（按钮里的页码是 0 起，直接用）
        page = int(args[0]) if args and str(args[0]).isdigit() else 0
        return await shop_handlers.act_shop(event, page)
    if head == 'buy':
        # bc:buy:<kind>：买 1 个
        return await shop_handlers.act_buy(event, args[0] if args else '', 1)
    if head == 'auction':
        # bc:auction[:<id>]：拍卖详情
        return await auction.on_auction_button(event, args[0] if args else None)
    if head == 'auctions':
        return await auction.act_auctions(event)
    if head == 'auctions_mine':
        return await auction.act_mine(event)
    runtime.log.warning(f'未识别的按钮数据: {action}')
    await event.reply(texts.INVALID_INPUT, buttons=buttons.main_menu())


def _tier_value(text):
    """``'all'`` → ``None``，``'SR'`` 原样返回（api 会把它换算成索引）。"""
    if not text or str(text).lower() == 'all':
        return None
    return str(text).upper()


@handler(r'^bc:', name='按钮回调', desc='bc: 前缀按钮的统一入口',
         event_types=[INTERACTION_CREATE], priority=20)
async def on_interaction(event, match):
    """按钮回调总入口。"""
    # 先应答，再干活：QQ 侧 2 秒内没 ACK 会提示加载失败
    try:
        event.set_callback_code(0)
    except Exception:
        runtime.log.exception('交互应答失败')
    data = str(getattr(event, 'content', '') or '').strip()
    if not data.startswith(texts.PREFIX):
        return None
    if not runtime.enabled():
        return await event.reply(texts.MAINTENANCE)
    try:
        await asyncio.wait_for(_dispatch(event, data[len(texts.PREFIX):]),
                               timeout=commands.ACTION_TIMEOUT)
    except asyncio.TimeoutError:
        runtime.log.warning(f'按钮动作超时: {data}')
        await event.reply(texts.ERROR_TIMEOUT)
    except Exception:
        runtime.log.exception(f'按钮动作失败: {data}')
        await event.reply(texts.ERROR_GENERIC)
    return None
