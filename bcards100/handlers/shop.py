"""商店指令与按钮：``/商店``、``/买 <卡包> [数量]``、``bc:shop[:页]``、``bc:buy:<kind>``。

分工：原版市场（:mod:`game.market`，15 分钟货架 + 免费基础包 + 等级黄金包）一个字
都没改，商店只是"用金币另外买卡包"的第二条渠道。

金币只有一本账：一律走框架 ``modules/economy``（:mod:`game.economy`）。
**没有经济模块时商店整体不可用**，这里统一回「经济模块未加载，请联系管理员」，
不会自己另记余额、也不会改存档。

动作函数（``act_shop`` / ``act_buy``）同时被指令与按钮复用，写法和
:mod:`handlers.commands` 保持一致：图片 + 文本 + 键盘分两条消息发。
"""

from __future__ import annotations

from core.plugin.decorators import handler

from .. import runtime
from ..game import api
from . import buttons, texts


def _cmd():
    """惰性拿 commands 模块（那里有共用的 _run / _send / _notice / guard）。"""
    from . import commands as module

    return module


def _appid(event) -> str:
    return str(getattr(event, 'appid', '') or '')


def _uid(event) -> str:
    return str(getattr(event, 'user_id', '') or 'unknown')


# ---------------------------------------------------------------------------
# 动作
# ---------------------------------------------------------------------------


async def act_shop(event, page: int = 0, *, notice: str | None = None):
    """商店页：当前页卡包（点按钮买 1 个）。

    这里**不查余额**（查询是框架经济系统插件的 ``/余额``），只给一句指路提示；
    买完之后的余额回显属于操作结果，见 :func:`act_buy`。
    """
    cmd = _cmd()
    result = await api.shop_catalog(_uid(event), int(page or 0),
                                    buttons.PACK_PER_PAGE, appid=_appid(event))
    if not result.get('ok'):
        lines = [texts.PENDING if result.get('reason') == 'pending' else texts.SHOP_EMPTY]
        image = await cmd._notice(texts.SHOP_TITLE, lines)
        return await cmd._send(event, image=image, caption=texts.SHOP_TITLE,
                               body='\n'.join(lines), buttons_rows=buttons.main_menu())
    lines = texts.shop_lines(result)
    if notice:
        lines.insert(0, notice)
    window = result.get('window') or []
    tiles = [{
        'title': item.get('name'),
        'sub': f"{item.get('price')} 金币",
        'note': texts.PACK_OWNED.format(count=item.get('owned') or 0),
        'tier': int(item.get('tier') or 0),
        'artLabel': texts.shelf_label(item.get('shelf')),
    } for item in window]
    footer = (texts.SHOP_BALANCE_HINT if result.get('available')
              else texts.NO_ECONOMY_SHORT)
    page_text = texts.SHOP_PAGE.format(page=int(result.get('page') or 0) + 1,
                                       pages=max(1, int(result.get('pages') or 1)),
                                       total=int(result.get('total') or len(window)))
    image = None
    if tiles:
        try:
            image = await cmd._run(_render_tiles, texts.SHOP_TITLE, tiles, footer, page_text)
        except Exception:
            runtime.log.exception('商店图渲染失败')
    if image is None:
        image = await cmd._notice(texts.SHOP_TITLE, lines, footer=footer)
    body = '\n'.join([texts.SHOP_TITLE] + lines + ['', texts.SHOP_HINT])
    await cmd._send(event, image=image, caption=footer, body=body,
                    buttons_rows=buttons.shop_menu(result))


def _render_tiles(title, tiles, footer, page_text):
    """渲染商店的缩略图网格（放在线程里跑）。"""
    from ..render import service

    return service.render_tiles_png(title, tiles, width=None, cols=2,
                                    footer=f'{footer} · {page_text}')


async def act_buy(event, pack_key, count=1):
    """买卡包：扣金币 → 存档加包。所有失败原因都给一句人话。"""
    cmd = _cmd()
    result = await api.shop_buy(_uid(event), pack_key, count, appid=_appid(event))
    reason = result.get('reason')
    pack_text = str(pack_key or '')
    if result.get('ok'):
        name = _pack_name(result.get('kind') or pack_text)
        lines = [texts.SHOP_BOUGHT.format(name=name, count=result.get('count') or 1,
                                          cost=result.get('cost') or 0,
                                          balance=result.get('balance') or 0),
                 texts.SHOP_GO_DRAW]
    elif reason == 'no_economy':
        lines = [texts.NO_ECONOMY]
    elif reason == 'insufficient':
        lines = [texts.SHOP_NOT_ENOUGH.format(
            cost=result.get('cost') or 0, price=result.get('price') or 0,
            count=result.get('count') or 1, balance=result.get('balance') or 0)]
    elif reason == 'not-for-sale':
        lines = [texts.SHOP_NOT_FOR_SALE.format(pack=pack_text)]
    elif reason in ('unknown-pack', 'invalid'):
        lines = [texts.SHOP_UNKNOWN_PACK.format(pack=pack_text)]
    elif reason == 'pending':
        lines = [texts.SHOP_PENDING]
    else:
        lines = [texts.ERROR_GENERIC]
    image = await cmd._notice(texts.SHOP_TITLE, lines)
    await cmd._send(event, image=image, caption=texts.SHOP_TITLE,
                    body='\n'.join(lines), buttons_rows=buttons.main_menu())


def _pack_name(kind) -> str:
    """卡包 key → 中文名（``'cn'`` → ``'中国包'``）。"""
    from ..game import data as game_data

    info = game_data.PACK_KINDS.get(str(kind or '').split(':')[0]) or {}
    return info.get('name') or str(kind or '卡包')


# ---------------------------------------------------------------------------
# 指令
# ---------------------------------------------------------------------------


@handler(r'^/?(?:商店|商城|shop)(?:\s+(\d+))?$', name='商店', desc='用金币买卡包',
         priority=10, block=True)
@_cmd().guard
async def cmd_shop(event, match):
    """``/商店 [页码]``：金币商店。"""
    page = int(match.group(1)) - 1 if match and match.group(1) else 0
    await act_shop(event, max(0, page))


@handler(r'^/?(?:买|购买|buy)\s+(\S+)(?:\s+(\d+))?$', name='买卡包',
         desc='用金币买卡包', priority=10, block=True)
@_cmd().guard
async def cmd_buy(event, match):
    """``/买 <卡包> [数量]``。"""
    if not match or not match.group(1):
        return await event.reply(texts.SHOP_USAGE, buttons=buttons.shop_menu({'window': []}))
    pack_key = match.group(1)
    count = int(match.group(2)) if match.group(2) else 1
    from ..game import shop as shop_module

    limit = getattr(shop_module, 'MAX_BUY', 99)
    if not 1 <= count <= limit:
        return await event.reply(texts.SHOP_BAD_COUNT.format(limit=limit),
                                 buttons=buttons.main_menu())
    await act_buy(event, pack_key, count)


@handler(r'^/?(?:买|购买|buy)$', name='买卡包用法', desc='买卡包用法', priority=10,
         block=True)
@_cmd().guard
async def cmd_buy_usage(event, match):
    """只发 ``/买``：给用法。"""
    await event.reply(texts.SHOP_USAGE, buttons=buttons.shop_menu({'window': []}))


async def on_shop_button(event, page: int = 0):
    """按钮 ``bc:shop[:页]``。"""
    await act_shop(event, page)


async def on_buy_button(event, pack_key: str):
    """按钮 ``bc:buy:<kind>``：买 1 个。"""
    await act_buy(event, pack_key, 1)
