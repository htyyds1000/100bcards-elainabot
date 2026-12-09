"""拍卖行：指令 + 按钮 + 后台结算任务。

指令
----
* ``/拍卖 <编号> <起拍价> [小时]`` 上架自己的卡（卡立即锁进拍卖行）
* ``/拍卖行`` / ``/我的拍卖`` 列表
* ``/出价 <拍卖id 或 卡牌编号> <金额>`` 竞价（金币当场冻结）
* 按钮 ``bc:auction[:id]`` / ``bc:auctions``

后台任务
--------
**在这里**用 ``@on_load`` 起一个 ``asyncio.create_task``，每 ``config.auction.interval``
秒（默认 60）把到期拍卖结算一遍，``@on_unload`` 取消（``main.py`` 一行都没改）。
结算读的是 ``auctions`` 表，卡与金币的转移由 :mod:`game.auction` 负责。
金币只有一本账：一律走框架 ``modules/economy``（:mod:`game.economy`）；
**没有经济模块时拍卖整体不可用**，指令统一回「经济模块未加载，请联系管理员」
（不会锁卡、不会冻结金币，后台任务也不会动钱）。
"""

from __future__ import annotations

import asyncio
import time

from core.plugin.decorators import handler, on_load, on_unload

from .. import runtime
from ..game import api
from . import buttons, texts

#: 结算间隔兜底（秒）；实际读 ``config.auction.interval``
SETTLE_INTERVAL = 60
#: 间隔下限（别把 sqlite 扫爆）
MIN_INTERVAL = 5

#: 后台结算任务
_settle_task: asyncio.Task | None = None


def _cmd():
    """惰性拿 commands 模块（共用 _run / _send / _notice / guard）。"""
    from . import commands as module

    return module


def _uid(event) -> str:
    return str(getattr(event, 'user_id', '') or 'unknown')


def _appid(event) -> str:
    return str(getattr(event, 'appid', '') or '')


def _seller_name(event) -> str:
    """上架者昵称（展示用）。"""
    for name in ('member_nickname', 'username', 'raw_user_id'):
        value = str(getattr(event, name, '') or '').strip()
        if value:
            return value[:32]
    return _uid(event)


def interval() -> int:
    """结算任务间隔（秒，``config.auction.interval``，最小 :data:`MIN_INTERVAL`）。"""
    value = runtime.config_get('auction.interval', SETTLE_INTERVAL)
    try:
        seconds = int(float(value))
    except (TypeError, ValueError):
        seconds = SETTLE_INTERVAL
    return max(MIN_INTERVAL, seconds)


# ---------------------------------------------------------------------------
# 动作
# ---------------------------------------------------------------------------


async def act_auctions(event):
    """拍卖行列表（还在竞价中的那些）。"""
    cmd = _cmd()
    result = await cmd._run(api.auction_list)
    if not result.get('ok'):
        lines = [texts.PENDING if result.get('reason') == 'pending' else texts.AUCTION_LIST_EMPTY]
        image = await cmd._notice(texts.AUCTION_TITLE, lines)
        return await cmd._send(event, image=image, caption=texts.AUCTION_TITLE,
                              body='\n'.join(lines), buttons_rows=buttons.main_menu())
    lines = texts.auction_lines(result)
    fee_text = (texts.AUCTION_FEE.format(percent=round(float(result.get('fee_rate') or 0) * 100, 1))
                if result.get('fee_rate') else texts.AUCTION_NO_FEE)
    footer = f'{fee_text} · 最少加价 {result.get("min_step") or 1}'
    if not result.get('available', True):
        footer = texts.NO_ECONOMY   # 经济模块没加载：列表照常看，但页脚写明不可用
    items = result.get('items') or []
    tiles = [{
        'title': item.get('name'),
        'sub': (f"{item.get('top_bid')} 金币" if item.get('top_bid')
                else f"起拍 {item.get('start_price')}"),
        'note': f"#{item.get('id')}",
        'tier': int(item.get('tier') or 0),
        'artLabel': f"还剩 {texts.remain_text(item.get('remaining'))}",
    } for item in items]
    image = None
    if items:
        try:
            image = await cmd._run(_render_tiles, texts.AUCTION_TITLE, tiles, footer)
        except Exception:
            runtime.log.exception('拍卖行图渲染失败')
    if image is None:
        image = await cmd._notice(texts.AUCTION_TITLE, lines, footer=footer)
    body = '\n'.join([texts.AUCTION_TITLE] + lines + ['', footer, texts.AUCTION_HINT])
    await cmd._send(event, image=image, caption=footer, body=body,
                    buttons_rows=buttons.auction_menu(result))


def _render_tiles(title, tiles, footer):
    """渲染拍卖行的缩略图网格（线程里跑）。"""
    from ..render import service

    return service.render_tiles_png(title, tiles, width=None, cols=2, footer=footer)


async def act_mine(event):
    """我挂过的拍卖。"""
    cmd = _cmd()
    result = await cmd._run(api.auction_mine, _uid(event))
    lines = texts.auction_mine_lines(result)
    title = texts.AUCTION_MINE_TITLE
    image = await cmd._notice(title, lines)
    body = '\n'.join([title] + lines + ['', texts.AUCTION_USAGE])
    await cmd._send(event, image=image, caption=title, body=body,
                    buttons_rows=buttons.auction_mine_menu())


async def act_view(event, auction_id):
    """按钮 ``bc:auction:<id>``：看一条拍卖并给出价入口。"""
    cmd = _cmd()
    result = await cmd._run(api.auction_get, auction_id)
    if not result.get('ok') or not result.get('item'):
        line = (texts.PENDING if result.get('reason') == 'pending'
                else texts.AUCTION_BID_NOT_FOUND)
        image = await cmd._notice(texts.AUCTION_TITLE, [line])
        return await cmd._send(event, image=image, caption=texts.AUCTION_TITLE,
                              body=line, buttons_rows=buttons.auction_menu({'items': []}))
    item = result['item']
    lines = texts.auction_lines({'items': [item]})
    lines.append(f"下一口至少 {item.get('next_bid')} 金币")
    lines.append(f'用法：/出价 {item.get("id")} <金额>')
    image = await cmd._notice(texts.AUCTION_TITLE, lines)
    body = '\n'.join([texts.AUCTION_TITLE] + lines)
    await cmd._send(event, image=image, caption=texts.AUCTION_TITLE, body=body,
                    buttons_rows=buttons.auction_menu({'items': [item]}))


async def act_create(event, card, start_price, hours=None):
    """上架拍卖：卡立即从收藏里锁进拍卖行。"""
    cmd = _cmd()
    result = await api.auction_create(_uid(event), _seller_name(event),
                                      card, start_price, hours, appid=_appid(event))
    reason = result.get('reason')
    if result.get('ok'):
        lines = [texts.AUCTION_CREATED.format(
            name=result.get('name') or '卡牌', serial=card,
            id=result.get('id'), start_price=result.get('start_price') or 0,
            hours=_hours_text(result.get('hours')))]
    elif reason == 'not-owned':
        lines = [texts.AUCTION_CREATE_NOT_OWNED.format(card=result.get('card') or card)]
    elif reason == 'locked':
        lines = [texts.AUCTION_CREATE_LOCKED.format(id=_locked_id(result, card))]
    elif reason == 'price':
        lines = [texts.AUCTION_CREATE_BAD_PRICE]
    elif reason == 'invalid':
        lines = [texts.AUCTION_CREATE_BAD_CARD]
    elif reason == 'no_economy':
        lines = [texts.NO_ECONOMY]
    elif reason == 'pending':
        lines = [texts.PENDING]
    else:
        lines = [texts.ERROR_GENERIC]
    image = await cmd._notice(texts.AUCTION_TITLE, lines)
    await cmd._send(event, image=image, caption=texts.AUCTION_TITLE,
                    body='\n'.join(lines), buttons_rows=buttons.auction_mine_menu())


def _hours_text(hours) -> str:
    try:
        value = float(hours or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value <= 0:
        return '24'
    return str(int(value)) if abs(value - int(value)) < 1e-6 else f'{value:.1f}'


def _locked_id(result, card) -> str:
    """``locked`` 的提示里带上已有的拍卖 id（拿不到就用卡号提示）。"""
    try:
        return str(result.get('id') or '')
    except Exception:
        return str(card)


async def act_bid(event, target, amount):
    """出价：金币当场冻结，余额不足直接拒绝。"""
    cmd = _cmd()
    result = await api.auction_bid(_uid(event), target, amount, appid=_appid(event))
    reason = result.get('reason')
    if result.get('ok'):
        lines = [texts.AUCTION_BID_OK.format(
            name=result.get('name') or '卡牌', id=result.get('id'),
            amount=result.get('amount') or 0, balance=result.get('balance') or 0)]
        if result.get('previous_bidder'):
            lines.append('（上一位的冻结金币已经退回给他）')
    elif reason == 'low':
        lines = [texts.AUCTION_BID_LOW.format(id=result.get('id') or target,
                                              min_bid=result.get('min_bid') or 0)]
    elif reason == 'self':
        lines = [texts.AUCTION_BID_SELF]
    elif reason == 'insufficient':
        lines = [texts.AUCTION_BID_NOT_ENOUGH.format(need=result.get('need') or 0,
                                                     balance=result.get('balance') or 0)]
    elif reason == 'closed':
        lines = [texts.AUCTION_BID_CLOSED.format(status=texts.AUCTION_STATUS.get(
            str(result.get('status') or ''), '已结束'))]
    elif reason == 'expired':
        lines = [texts.AUCTION_BID_EXPIRED]
    elif reason == 'no_economy':
        lines = [texts.NO_ECONOMY]
    elif reason in ('not-found', 'invalid'):
        lines = [texts.AUCTION_BID_NOT_FOUND]
    elif reason == 'pending':
        lines = [texts.PENDING]
    else:
        lines = [texts.ERROR_GENERIC]
    image = await cmd._notice(texts.AUCTION_TITLE, lines)
    await cmd._send(event, image=image, caption=texts.AUCTION_TITLE,
                    body='\n'.join(lines), buttons_rows=buttons.auction_menu({'items': []}))


# ---------------------------------------------------------------------------
# 指令
# ---------------------------------------------------------------------------


@handler(r'^/?(?:拍卖行|auctionlist|auctions)$', name='拍卖行', desc='拍卖列表',
         priority=10, block=True)
@_cmd().guard
async def cmd_auctions(event, match):
    """``/拍卖行``。"""
    await act_auctions(event)


@handler(r'^/?(?:我的拍卖|myauction|myauctions)$', name='我的拍卖', desc='我挂的拍卖',
         priority=10, block=True)
@_cmd().guard
async def cmd_my_auctions(event, match):
    """``/我的拍卖``。"""
    await act_mine(event)


@handler(r'^/?(?:拍卖|上架|auction)(?:\s+(\S+))?(?:\s+(\d+))?(?:\s+(\d+))?$',
         name='拍卖', desc='上架自己的卡', priority=10, block=True)
@_cmd().guard
async def cmd_auction(event, match):
    """``/拍卖 <编号> <起拍价> [小时]``。"""
    card = match.group(1) if match else None
    price = match.group(2) if match else None
    hours = match.group(3) if match else None
    if not card or not price:
        await event.reply(texts.AUCTION_USAGE, buttons=buttons.auction_menu({'items': []}))
        return None
    await act_create(event, card, int(price), int(hours) if hours else None)


@handler(r'^/?(?:出价|竞价|bid)\s+(\S+)\s+(\d+)$', name='出价', desc='拍卖出价',
         priority=10, block=True)
@_cmd().guard
async def cmd_bid(event, match):
    """``/出价 <拍卖id 或 编号> <金额>``。"""
    await act_bid(event, match.group(1), int(match.group(2)))


@handler(r'^/?(?:出价|竞价|bid)$', name='出价用法', desc='出价用法', priority=10,
         block=True)
@_cmd().guard
async def cmd_bid_usage(event, match):
    """只发 ``/出价``：给用法。"""
    await event.reply(texts.AUCTION_USAGE, buttons=buttons.auction_menu({'items': []}))


# ---------------------------------------------------------------------------
# 按钮
# ---------------------------------------------------------------------------


async def on_auction_button(event, auction_id=None):
    """按钮 ``bc:auction[:id]``：不带 id 打开列表，带 id 看详情。"""
    if auction_id in (None, ''):
        return await act_auctions(event)
    await act_view(event, auction_id)


# ---------------------------------------------------------------------------
# 后台结算任务（@on_load 起、@on_unload 取消；main.py 不改）
# ---------------------------------------------------------------------------


async def _settle_loop() -> None:
    """每 ``config.auction.interval`` 秒结算一次到期拍卖。"""
    while True:
        await asyncio.sleep(interval())
        try:
            result = await api.auction_settle()
            if result.get('settled'):
                runtime.log.info(texts.AUCTION_SETTLED.format(
                    sold=len(result.get('sold') or []),
                    unsold=len(result.get('unsold') or []),
                    fee=result.get('fee_total') or 0))
            for item in result.get('sold') or []:
                runtime.log.info(
                    f"拍卖 #{item.get('id')} 成交：{item.get('card')} 归 {item.get('buyer')}，"
                    f"卖家 {item.get('seller')} 到账 {item.get('payout')}（税 {item.get('fee')}）")
            for item in result.get('unsold') or []:
                runtime.log.info(f"拍卖 #{item.get('id')} 流拍：{item.get('card')} 退回 {item.get('seller')}")
        except asyncio.CancelledError:
            raise
        except Exception:
            runtime.log.exception('拍卖结算任务出错')


@on_load
async def _start_settle_loop() -> None:
    """插件加载：起后台结算任务。"""
    global _settle_task
    # 测试环境（pytest）不要起后台循环：它会一直挂着事件循环，让整套用例卡死
    import os as _os
    if _os.environ.get('PYTEST_CURRENT_TEST') or _os.environ.get('BCARDS_NO_LOOP'):
        return
    if interval() <= 0:
        return
    if _settle_task is None or _settle_task.done():
        _settle_task = asyncio.create_task(_settle_loop())
        runtime.log.info(f'拍卖行后台结算已启动（每 {interval()} 秒扫一次）')


@on_unload
async def _stop_settle_loop() -> None:
    """插件卸载：取消结算任务并关掉 sqlite 连接。"""
    global _settle_task
    task, _settle_task = _settle_task, None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            runtime.log.exception('拍卖结算任务退出时出错')
    try:
        await asyncio.to_thread(api.auction_close)
    except Exception:
        runtime.log.exception('关闭拍卖行连接失败')
