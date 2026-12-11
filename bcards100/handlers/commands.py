"""指令处理器：中文指令 + 按钮动作。

设计约定
--------
* 指令响应"群里 @ 我"和"单聊直接发"：正则里统一写 ``^/?(?:抽卡|…)``，
  带不带斜杠都能触发。
* **图片与按钮分两条消息**：先 ``event.reply_image(png, 摘要)``，
  再 ``event.reply(说明, buttons=…)``（QQ 富媒体消息不支持键盘）。
* 所有重活（玩法计算、Pillow 渲染）都走 :func:`_run`（``asyncio.to_thread`` + 超时），
  事件循环里不做同步 I/O。
* 出错统一 ``ctx.log.exception`` + 友好提示；玩法模块缺失时给"接入中"的图。"""

from __future__ import annotations

import asyncio
import functools
import inspect
import os
import time

from core.message.event import INTERACTION_CREATE
from core.plugin.decorators import handler

from .. import runtime
from ..game import api, audit
from ..render import service
from . import buttons, texts

#: 单个动作的超时（秒）；框架的 handler 总上限是 300 秒
ACTION_TIMEOUT = 120.0
#: QQ 正文长度保险值（超出就截断，完整内容走文件）
TEXT_LIMIT = 1800


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------


def _uid(event) -> str:
    """存档用户 ID。"""
    return str(getattr(event, 'user_id', '') or 'unknown')


def is_owner(event) -> bool:
    """是否是机器人主人（与框架 ``owner_only`` 同一套判定）。"""
    override = getattr(event, 'is_owner_override', None)
    if override is not None:  # 自测工具 tools/dev_run.py 用
        return bool(override)
    uid = _uid(event)
    try:
        from core.base.config import cfg

        bot_cfg = cfg.get_bot_config(getattr(event, 'appid', '') or '') or {}
        owners = [str(item) for item in (bot_cfg.get('owner_ids') or [])]
    except Exception:  # 框架外（单测/工具）
        return False
    if not owners:
        runtime.log.warning('bot.yaml 没有配置 owner_ids：管理指令将不可用')
        return False
    return uid in owners


async def _run(func, *args, **kwargs):
    """把同步函数丢进线程池执行，并加超时保护。"""
    return await asyncio.wait_for(
        asyncio.to_thread(func, *args, **kwargs), timeout=ACTION_TIMEOUT
    )


async def _notice(title: str, lines, *, footer: str | None = None, tier: int = 0) -> bytes | None:
    """渲染一张提示图（降级路径也一定出图）。"""
    try:
        return await _run(service.render_notice_png, title, lines,
                          footer=footer or texts.HELP_FOOTER, tier=tier)
    except Exception:
        runtime.log.exception('提示图渲染失败')
        return None


async def _upload_markdown_image(event, image: bytes, width: int = 760) -> str | None:
    """把 PNG 上传为 Markdown 素材，返回 ``qqbot-media://…`` 引用（失败返回 None）。"""
    sender = getattr(event, 'sender', None)
    upload = getattr(sender, 'upload_media_image', None)
    if upload is None:
        return None
    try:
        material = await upload(image, file_name='card.png')
    except Exception:
        runtime.log.warning('Markdown 素材上传失败，回退富媒体图片')
        return None
    if not material:
        return None
    url = material.get('url') if isinstance(material, dict) else None
    return url or None


async def _send(event, *, image: bytes | None = None, caption: str = '',
                body: str = '', buttons_rows=None, code: str = '') -> None:
    """把卡面图 + 文本 + 键盘**一次性**发出去。

    优先走 Markdown（``msg_type=2``）：图片用 ``![](qqbot-media://…)`` 内联，
    这样图片和按钮键盘在同一条消息里；素材上传不可用时回退成
    「富媒体图片 + 文本按钮」两条消息。
    """
    text = (body or caption or '')[:TEXT_LIMIT]
    url = await _upload_markdown_image(event, image) if image else None
    if url:
        size = ''
        try:
            from PIL import Image  # 只为拿宽高，失败就省略尺寸
            import io as _io
            with Image.open(_io.BytesIO(image)) as im:
                size = f' #{im.width}px #{im.height}px'
        except Exception:
            size = ''
        parts = [f'![卡面{size}]({url})']
        if text:
            parts.append(text)
        if code:
            parts.append('```\n' + code.strip('\n') + '\n```')
        markdown = '\n\n'.join(parts)
        try:
            await event.reply(markdown, msg_type=2, buttons=buttons_rows)
            return
        except Exception:
            runtime.log.warning('Markdown 发送失败，回退富媒体图片')
    if image:
        await event.reply_image(image, (caption or '')[:200])
    fallback = text
    if code:
        fallback = (fallback + '\n```\n' + code.strip('\n') + '\n```').strip()
    if fallback or buttons_rows:
        await event.reply(fallback[:TEXT_LIMIT] or ' ', buttons=buttons_rows)


def _card_summary(person: dict, collect_index=None) -> str:
    """图片摘要：``SSR 伊姆霍特普 · 144 分``。"""
    parts = [f"{texts.rarity_label(person.get('tier'))} {person.get('name') or '？'}",
             f"{person.get('score') or 0} 分"]
    if collect_index:
        parts.append(f'#{collect_index}')
    return ' · '.join(parts)


def _pick_best(cards):
    """抽卡结果里分数最高的那张（用来出图）。"""
    if not cards:
        return None
    return max(cards, key=lambda person: int(person.get('score') or 0))


def _guard(func):
    """统一的总开关 / 超时 / 异常处理。"""

    @functools.wraps(func)
    async def wrapper(event, match=None, *args, **kwargs):
        if not runtime.enabled():
            return await event.reply(texts.MAINTENANCE)
        try:
            return await func(event, match, *args, **kwargs)
        except asyncio.TimeoutError:
            runtime.log.warning(f'{func.__name__} 超时')
            return await event.reply(texts.ERROR_TIMEOUT)
        except Exception:
            runtime.log.exception(f'{func.__name__} 执行失败')
            try:
                return await event.reply(texts.ERROR_GENERIC)
            except Exception:
                runtime.log.exception('错误提示发送失败')
                return None

    return wrapper


#: 供其它 handler 模块复用（``handlers/share.py``）
guard = _guard


def _store():
    """惰性拿存档仓库（``game.store``）；模块级 import 会和 runtime 形成环。"""
    from ..game import store

    return store


def _collection():
    """惰性拿收藏模块（``game.collection``）。"""
    from ..game import collection

    return collection


def _save_of(user_id) -> dict:
    """读一份存档（同步；调用方用 ``_run`` 包起来）。"""
    return _store().get_save(user_id)


def _update_save(user_id, mutate):
    """读-改-写一份存档（同一用户串行），返回 ``mutate`` 的结果。"""
    with _store().with_lock(user_id):
        save = _store().get_save(user_id)
        outcome = mutate(save)
        _store().put_save(user_id, save)
    return outcome


async def _decorated(event, person: dict) -> dict:
    """出图前把"收藏状态 / 前世"这些存档字段补到 person 上（卡面 ♥ 与「前世:」靠它）。"""
    if not isinstance(person, dict):
        return person
    return await _run(_decorate, person, await _run(_save_of, _uid(event)))


def _decorate(person: dict, save: dict | None) -> dict:
    """给 person 补上收藏 / 前世的附加字段（卡面 ♥ 与「前世:」用它）。"""
    try:
        return _collection().decorate(person, save)
    except Exception:  # 装饰失败不该挡出图
        runtime.log.warning('卡面附加字段补全失败', exc_info=True)
        return person


def _tier_index(tier):
    """稀有度键 / 索引 → ``0..4`` 或 ``None``（与 ``api`` 的口径一致）。"""
    if tier is None or isinstance(tier, bool):
        return None
    if isinstance(tier, int):
        return tier if 0 <= tier <= 4 else None
    value = str(tier).strip().upper()
    if not value or value == 'ALL':
        return None
    if value.isdigit():
        return int(value) if 0 <= int(value) <= 4 else None
    try:
        return texts.RARITY_KEYS.index(value)
    except ValueError:
        return None


def _api_binder_takes_sort() -> bool:
    """``api.binder`` 是否已经支持 ``sort=``（保持向前兼容：以后支持就自动接管）。"""
    try:
        return 'sort' in inspect.signature(api.binder).parameters
    except (TypeError, ValueError):
        return False


def _binder_page(user_id, tier_index, page: int, size: int, sort: str) -> dict:
    """图鉴分页（同步；返回结构与 ``api.binder`` 一致）。

    优先走 ``api.binder``；它目前还没有 ``sort`` 参数，所以要排序时直接问
    ``game.collection.binder``（同一份存档、同一套分页/统计数据），
    顺便把 ``favorite`` / ``pastLife`` 这些卡面附加字段带出来。
    """
    if _api_binder_takes_sort():
        try:
            result = api.binder(user_id, tier_index, page, size, sort=sort)
            result['sort'] = sort
            return result
        except TypeError:  # 签名检查过时了，退回下面的直连实现
            pass
    collection = api.module('collection')
    if collection is not None and hasattr(collection, 'binder'):
        try:
            save = _save_of(user_id)
            raw = collection.binder(save, tier_index, page, size, sort)
            entries = []
            for item in raw.get('entries') or []:
                person = item.get('person') if isinstance(item, dict) and 'person' in item else item
                if not isinstance(person, dict):
                    continue
                collect_index = item.get('collectIndex') if isinstance(item, dict) else None
                if collect_index is None:
                    collect_index = person.get('collectIndex')
                entries.append({'person': person, 'collectIndex': collect_index})
            return {
                'ok': True, 'reason': None, 'detail': None, 'degraded': False,
                'entries': entries, 'total': raw.get('total') or 0,
                'page': raw.get('page') or 0, 'pages': max(1, raw.get('pages') or 1),
                'tier': tier_index, 'counts': raw.get('counts'), 'sort': sort,
            }
        except Exception:
            runtime.log.warning('图鉴排序直连失败，回退 api.binder', exc_info=True)
    result = api.binder(user_id, tier_index, page, size)
    result['sort'] = texts.BINDER_SORT_DEFAULT
    return result


# ---------------------------------------------------------------------------
# 各指令的动作（按钮回调复用同一批函数）
# ---------------------------------------------------------------------------


async def act_draw(event, pack_key=None, count=None):
    """抽卡：开当前卡包（或指定卡包），出一张卡面图 + 结果列表 + 键盘。"""
    result = await _run(api.open_pack, _uid(event), pack_key, count)
    cards = result.get('cards') or []
    if not cards:
        reason = result.get('reason')
        lines = [texts.PENDING if reason == 'pending' else texts.DRAW_NOTHING]
        if result.get('detail') and reason == 'error':
            lines.append(texts.DRAW_ERROR_LOGGED)
        image = await _notice(texts.DRAW_TITLE, lines)
        return await _send(event, image=image, caption=texts.DRAW_TITLE,
                           body='\n'.join(lines), buttons_rows=buttons.draw_menu())
    best = _pick_best(cards)
    collect = result.get('collect') or []
    best_index = None
    for index, person in enumerate(cards):
        if person is best and index < len(collect):
            best_index = collect[index]
    if best_index is None:
        best_index = best.get('collectIndex')
    best = await _decorated(event, best)
    try:
        image = await _run(service.render_card_png, best, None, collect_index=best_index)
    except Exception:
        runtime.log.exception('卡面渲染失败')
        image = await _notice(texts.DRAW_TITLE, texts.card_lines(cards, collect))
    lines = texts.card_lines(cards, collect)
    if result.get('degraded'):
        lines.append(texts.DRAW_DEGRADED)
    level_up = result.get('level_up') or {}
    if int(level_up.get('levels') or 0) > 0:
        lines.append(texts.DRAW_LEVEL_UP.format(lv=level_up.get('lv') or 1))
    if int(level_up.get('chests') or 0) > 0:
        lines.append(texts.DRAW_CHEST.format(count=int(level_up['chests'])))
    body = '\n'.join([texts.DRAW_TITLE, texts.DRAW_HINT])
    await _send(event, image=image, caption=_card_summary(best, best_index),
                body=body, buttons_rows=buttons.draw_menu(),
                code=texts.card_table(cards, collect))


async def act_packs(event, page: int = 0):
    """卡包列表：当前页的卡包缩略图 + 列表 + 切换按钮。"""
    items = await _run(api.list_packs, _uid(event))
    current = next((item for item in items if item.get('current')), None)
    per_page = buttons.PACK_PER_PAGE
    pages = max(1, (len(items) + per_page - 1) // per_page)
    page = max(0, min(pages - 1, int(page or 0)))
    window = items[page * per_page:(page + 1) * per_page]
    tiles = [{
        'title': item.get('name'),
        'sub': f"{texts.TILE_OWNED} {item.get('owned') or 0}",
        'note': texts.TILE_CURRENT if item.get('current') else '',
        'tier': int(item.get('tier') or 0),
        'artLabel': texts.shelf_label(item.get('shelf')),
    } for item in window]
    title = texts.PACK_CURRENT.format(name=(current or {}).get('name') or '基础包')
    try:
        image = await _run(service.render_tiles_png, title, tiles, width=None, cols=2,
                           footer=texts.PACK_PAGE.format(page=page + 1, pages=pages))
    except Exception:
        runtime.log.exception('卡包图渲染失败')
        image = await _notice(texts.PACK_TITLE, [title])
    body = '\n'.join([title, texts.PACK_HINT, '',
                      texts.PACK_PAGE.format(page=page + 1, pages=pages)])
    await _send(event, image=image, caption=title, body=body,
                buttons_rows=buttons.pack_menu(items, page))


async def act_switch_pack(event, pack_key: str):
    """切换当前卡包（按钮 bc:pack:<key>），切换后重画一次卡包列表。"""
    result = await _run(api.set_current_pack, _uid(event), pack_key)
    if not result.get('ok'):
        if result.get('reason') == 'not_owned':
            items = await _run(api.list_packs, _uid(event))
            page = next((index // buttons.PACK_PER_PAGE for index, item in enumerate(items)
                         if item.get('key') == str(pack_key).split(':')[0]), 0)
            await event.reply(texts.PACK_NOT_OWNED, buttons=buttons.pack_menu(items, page))
        else:
            await event.reply(texts.INVALID_INPUT, buttons=buttons.main_menu())
        return None
    items = await _run(api.list_packs, _uid(event))
    page = next((index // buttons.PACK_PER_PAGE for index, item in enumerate(items)
                 if item.get('current')), 0)
    await act_packs(event, page)


def _market_daily(result: dict, now_ms: int | None = None) -> dict:
    """把市场结果里的"刷新时间 / 基础包能不能领"换成**每天 00:00**（本地时间）口径。

    ``game.api.get_market`` 里那两处仍是"固定间隔"的老算法（``SHELF_INTERVAL`` /
    ``BASE_CD`` 兜底），而新规则跟的是本地日历零点，所以这里统一用
    :mod:`game.market` 的 :func:`~game.market.next_midnight` /
    :func:`~game.market.base_left` 重算一遍。
    展示文案（倒计时、免费基础包状态）与键盘按钮都用这一份结果。
    """
    try:
        from ..game import market as market_module

        now = int(now_ms if now_ms is not None else time.time() * 1000)
        result = dict(result)
        result['refresh_at'] = market_module.next_midnight(now)
        result['refresh_in'] = max(0, result['refresh_at'] - now)
        result['slot'] = market_module.slot_key(now)
        save = result.get('save') or {}
        try:
            left = int(market_module.base_left(save, now))
        except Exception:
            left = 0
        result['base_left_ms'] = left
        result['base_available'] = left <= 0
        result['base_ready_at'] = market_module.next_midnight(now) if left > 0 else None
        return result
    except Exception:
        runtime.log.warning('重算市场每日刷新时间失败，沿用 api 层的兜底值')
        return result


async def act_market(event):
    """市场：每天 00:00（本地时间）刷新的货架（报价要花金币买；基础包每天一次 / 黄金包免费）。"""
    result = _market_daily(await _run(api.get_market, _uid(event)))
    refresh_text = None
    if runtime.config_get('gameplay.market_refresh_hint', True):
        refresh_text = texts.market_refresh_text(result.get('refresh_in'))
    if not result.get('ok'):
        lines = [texts.PENDING if result.get('reason') == 'pending' else texts.MARKET_EMPTY]
        image = await _notice(texts.MARKET_TITLE, lines)
        return await _send(event, image=image, caption=texts.MARKET_TITLE,
                           body='\n'.join(lines), buttons_rows=buttons.main_menu())
    lines = texts.market_lines(result, refresh_text)
    can_buy = result.get('available', True)
    if not can_buy:  # 价格照常显示，但要先说清楚现在买不了
        lines.insert(0, texts.MARKET_NO_ECONOMY)
    offers = result.get('offers') or []
    tiles = [{
        'title': offer.get('name'),
        'sub': (texts.MARKET_SOLD if offer.get('claimed')
                else (f"{int(offer.get('price') or 0)} 金币" if int(offer.get('price') or 0) > 0
                      else texts.TILE_FREE)),
        'note': str(int(offer.get('index') or 0) + 1),
        'tier': int(offer.get('tier') or 0),
        'artLabel': texts.shelf_label(offer.get('shelf')),
    } for offer in offers]
    footer = ' · '.join(part for part in (
        refresh_text,
        texts.MARKET_BALANCE_HINT if can_buy else texts.NO_ECONOMY_SHORT) if part)
    try:
        image = await _run(service.render_market_png, tiles, width=None,
                           title=texts.MARKET_TITLE, footer=footer)
    except Exception:
        runtime.log.exception('市场图渲染失败')
        image = await _notice(texts.MARKET_TITLE, lines)
    body = '\n'.join([texts.MARKET_TITLE] + lines + ['', texts.MARKET_HINT])
    await _send(event, image=image, caption=refresh_text or texts.MARKET_TITLE,
                body=body, buttons_rows=buttons.market_menu(result))


async def act_claim(event, index):
    """买下货架报价（按钮 ``bc:claim:<i>``）：花金币买，成功后卡包进存档。"""
    try:
        result = await asyncio.wait_for(
            api.claim_offer(_uid(event), int(index),
                            appid=str(getattr(event, 'appid', '') or '')),
            timeout=ACTION_TIMEOUT)
    except asyncio.TimeoutError:
        await event.reply(texts.ERROR_TIMEOUT, buttons=buttons.main_menu())
        return None
    except Exception:
        runtime.log.exception('购买货架报价失败')
        result = {'ok': False, 'reason': 'error'}
    await _claim_result(event, result)


async def act_claim_base(event):
    """领取免费基础包。"""
    await _claim_result(event, await _run(api.claim_base, _uid(event)))


async def act_claim_gold(event):
    """领取黄金包。"""
    await _claim_result(event, await _run(api.claim_gold, _uid(event)))


def _pack_name_count(pack) -> tuple[str, int]:
    """``'base:5'`` → ``('基础包', 5)``。"""
    from ..game import data as game_data

    text = str(pack or '')
    kind = text.split(':')[0]
    name = (game_data.PACK_KINDS.get(kind) or {}).get('name') or kind or '卡包'
    try:
        count = int(text.split(':')[1])
    except (IndexError, ValueError):
        count = 1
    return name, max(1, count)


def _free_pack_count(pack, count: int) -> int:
    """免费渠道实际给了几个包：基础包一次给 ``BASE_GIFT_N`` 个（键名里写的是 1 张/包）。"""
    text = str(pack or '')
    try:
        from ..game import market as market_module
    except Exception:
        return max(1, int(count or 1))
    if text == getattr(market_module, 'BASE_GIFT', 'base:1'):
        return int(getattr(market_module, 'BASE_GIFT_N', 5) or 5)
    return max(1, int(count or 1))


async def _claim_result(event, result):
    """领取类动作的统一回复：领到卡 → 出卡面；领到卡包 → 出提示图；失败 → 说明原因。"""
    cards = result.get('cards') or []
    market = _market_daily(await _run(api.get_market, _uid(event)))
    if cards:
        best = await _decorated(event, _pick_best(cards))
        try:
            image = await _run(service.render_card_png, best, None,
                               collect_index=best.get('collectIndex'))
        except Exception:
            runtime.log.exception('卡面渲染失败')
            image = await _notice(texts.DRAW_TITLE, texts.card_lines(cards))
        body = '\n'.join([texts.DRAW_TITLE] + texts.card_lines(cards) +
                          ['', texts.MARKET_HINT])
        return await _send(event, image=image,
                           caption=_card_summary(best, best.get('collectIndex')),
                           body=body, buttons_rows=buttons.market_menu(market))
    reason = result.get('reason')
    if result.get('ok') and result.get('pack'):
        name, count = _pack_name_count(result['pack'])
        if int(result.get('cost') or 0) > 0:  # 货架报价：花金币买的
            line = texts.MARKET_BOUGHT.format(name=name, count=count,
                                              cost=int(result.get('cost') or 0),
                                              balance=int(result.get('balance') or 0))
        else:                                  # 免费渠道：基础包 / 黄金包
            line = texts.MARKET_GOT_PACK.format(name=name,
                                                count=_free_pack_count(result['pack'], count))
    else:
        line = {
            'claimed': texts.MARKET_CLAIMED,
            'cooldown': texts.MARKET_BASE_COOLDOWN,
            'level': texts.MARKET_GOLD_LEVEL.format(need=market.get('gold_need') or 10),
            'bad-index': texts.MARKET_BAD_OFFER,
            'no_economy': texts.MARKET_NO_ECONOMY,
            'insufficient': texts.MARKET_NOT_ENOUGH.format(
                cost=int(result.get('cost') or result.get('need') or 0),
                balance=int(result.get('balance') or 0)),
            'pending': texts.PENDING,
        }.get(reason, texts.MARKET_CLAIM_FAILED)
    image = await _notice(texts.MARKET_TITLE, [line])
    await _send(event, image=image, caption=texts.MARKET_TITLE, body=line,
                buttons_rows=buttons.market_menu(market))


async def act_binder(event, tier=None, page: int = 0, sort: str | None = None):
    """图鉴：按稀有度筛选 + 排序（分数 / 收录 / 时间）+ 翻页。"""
    sort = texts.binder_sort_key(sort)
    tier_index = _tier_index(tier)
    result = await _run(_binder_page, _uid(event), tier_index, int(page or 0),
                        buttons.BINDER_PER_PAGE, sort)
    entries = result.get('entries') or []
    tier_key = result.get('tier')
    tier_name = texts.RARITY_KEYS[tier_key] if isinstance(tier_key, int) else texts.BINDER_TIER_ALL
    title = f"{texts.BINDER_TITLE} · {tier_name}"
    footer = texts.binders_stats_text(result)
    if not entries:
        image = await _notice(title, [texts.BINDER_EMPTY], footer=footer)
        return await _send(event, image=image, caption=title,
                           body=f'{texts.BINDER_EMPTY}\n{footer}',
                           buttons_rows=buttons.binder_menu(result))
    try:
        image = await _run(service.render_binder_png, entries, width=None, cols=4,
                           title=title, footer=footer)
    except Exception:
        runtime.log.exception('图鉴图渲染失败')
        image = await _notice(title, [footer])
    lines = [texts.card_line(index, entry.get('person'), entry.get('collectIndex'))
             for index, entry in enumerate(entries, 1 + int(result.get('page') or 0) * buttons.BINDER_PER_PAGE)]
    body = '\n'.join([title] + lines + ['', footer, texts.BINDER_HINT])
    await _send(event, image=image, caption=footer, body=body,
                buttons_rows=buttons.binder_menu(result))


async def act_trophies(event):
    """奖杯。"""
    result = await _run(api.trophies, _uid(event))
    lines = texts.trophy_lines(result)
    image = await _notice(texts.TROPHY_TITLE, lines)
    await _send(event, image=image, caption=texts.TROPHY_TITLE,
                body='\n'.join([texts.TROPHY_TITLE] + lines),
                buttons_rows=buttons.trophy_menu())


async def act_level(event):
    """等级与充能。"""
    info = await _run(api.level_info, _uid(event))
    lines = texts.level_lines(info)
    image = await _notice(texts.LEVEL_TITLE, lines, tier=min(4, int(info.get('lv') or 1) // 10))
    await _send(event, image=image, caption=texts.LEVEL_SUMMARY.format(
        lv=info.get('lv'), charge=info.get('charge'), cells=info.get('cells')),
        body='\n'.join([texts.LEVEL_TITLE] + lines), buttons_rows=buttons.level_menu())


async def act_my(event):
    """我的统计。"""
    profile = await _run(api.profile, _uid(event))
    lines = texts.my_lines(profile)
    image = await _notice(texts.MY_TITLE, lines)
    await _send(event, image=image, caption=texts.MY_TITLE,
                body='\n'.join([texts.MY_TITLE] + lines), buttons_rows=buttons.my_menu())


# ---------------------------------------------------------------------------
# 收藏夹（原版 `save.favorites`）
# ---------------------------------------------------------------------------


def _find_key(user_id, query: str) -> str | None:
    """``/收藏`` 的参数 → 卡键 ``id:age``（编号、uid、纯人物编号都认）。"""
    found = api.find_card(user_id, query)
    person = found.get('person')
    return api.person_key_of(person) if person else None


def _toggle_favorite(user_id, key: str):
    """切换收藏状态，返回 ``(是否已收藏, 是否在收藏里)``。"""
    def mutate(save):
        keys = set(_collection().save_keys(save))
        if key not in keys:
            return (False, False)
        return (_collection().toggle_favorite(save, key), True)

    return _update_save(user_id, mutate)


def _favorites_page(user_id, page: int, size: int) -> dict:
    """收藏夹分页（person 里带 ``favorite=True`` / ``collectIndex``）。"""
    save = _save_of(user_id)
    persons = _collection().favorites(save)
    total = len(persons)
    size = max(1, int(size or 1))
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    return {'ok': True, 'total': total, 'page': page, 'pages': pages,
            'persons': persons[page * size:(page + 1) * size]}


async def act_favorite(event, query: str | None = None):
    """收藏夹：``/收藏 <编号>`` 切换收藏，``/收藏`` 查看收藏夹。"""
    uid = _uid(event)
    if query:
        key = await _run(_find_key, uid, query)
        if not key:
            image = await _notice(texts.UNKNOWN_CARD, [texts.FIND_EXAMPLE])
            return await _send(event, image=image, caption=texts.UNKNOWN_CARD,
                               body=texts.UNKNOWN_CARD, buttons_rows=buttons.main_menu())
        state, owned = await _run(_toggle_favorite, uid, key)
        if not owned:
            image = await _notice(texts.FAV_TITLE, [texts.FAV_NOT_OWNED])
            return await _send(event, image=image, caption=texts.FAV_TITLE,
                               body=texts.FAV_NOT_OWNED, buttons_rows=buttons.main_menu())
        audit.log('favorite', actor=uid, target=key,
                  detail='加入收藏夹' if state else '移出收藏夹', favorite=bool(state))
        found = await _run(api.find_card, uid, key)
        person = found.get('person') or {}
        decorated = await _run(_decorate, person, await _run(_save_of, uid))
        line = texts.FAV_ADDED.format(name=decorated.get('name') or '？',
                                      serial=texts.serial_of(decorated)) if state else \
            texts.FAV_REMOVED.format(name=decorated.get('name') or '？',
                                     serial=texts.serial_of(decorated))
        try:
            image = await _run(service.render_card_png, decorated, None,
                               collect_index=found.get('collectIndex'),
                               favorite=state)
        except Exception:
            runtime.log.exception('收藏卡面渲染失败')
            image = await _notice(texts.FAV_TITLE, [line])
        return await _send(event, image=image,
                           caption=_card_summary(decorated, found.get('collectIndex')),
                           body='\n'.join([texts.FAV_TITLE, line, texts.FAV_HINT]),
                           buttons_rows=buttons.card_menu(found.get('serial') or ''))
    return await act_favorites_list(event)


async def act_favorites_list(event, page: int = 0):
    """收藏夹列表（``/收藏`` 与按钮 ``bc:fav:<page>`` 共用）。"""
    result = await _run(_favorites_page, _uid(event), int(page or 0),
                        buttons.BINDER_PER_PAGE)
    persons = result.get('persons') or []
    footer = texts.favorites_stats_text(result)
    if not persons:
        image = await _notice(texts.FAV_TITLE, [texts.FAV_EMPTY], footer=footer)
        return await _send(event, image=image, caption=texts.FAV_TITLE,
                           body=f'{texts.FAV_EMPTY}\n{texts.FAV_USAGE}',
                           buttons_rows=buttons.main_menu())
    entries = [{'person': person, 'collectIndex': person.get('collectIndex')}
               for person in persons]
    try:
        image = await _run(service.render_binder_png, entries, width=None, cols=4,
                           title=texts.FAV_TITLE, footer=footer)
    except Exception:
        runtime.log.exception('收藏夹图渲染失败')
        image = await _notice(texts.FAV_TITLE, [footer])
    lines = [texts.favorite_line(index, person) for index, person in
             enumerate(persons, 1 + int(result.get('page') or 0) * buttons.BINDER_PER_PAGE)]
    body = '\n'.join([texts.FAV_TITLE] + lines + ['', footer, texts.FAV_HINT])
    await _send(event, image=image, caption=footer, body=body,
                buttons_rows=buttons.favorites_menu(result))


# ---------------------------------------------------------------------------
# 前世回忆 / 同名之缘（原版 `save.pastLives` / `save.nameOverrides`）
# ---------------------------------------------------------------------------


def _record_name(user_id, name: str, table: str):
    """把名字记到"最近收录的一张卡"上，返回 ``(卡键, person, 写入的名字)``。"""
    def mutate(save):
        key = _collection().newest_key(save)
        if not key:
            return (None, None, None)
        record = (_collection().record_past_life if table == 'pastLives'
                  else _collection().record_namesake)
        written = record(save, key, name)
        if not written:
            return (None, None, None)
        return (key, _collection().person_of(key, save), written)

    return _update_save(user_id, mutate)


def _named_records(user_id, table: str) -> list[dict]:
    """读全部"前世"/"同名"记录。"""
    save = _save_of(user_id)
    loader = _collection().past_lives if table == 'pastLives' else _collection().namesakes
    return loader(save)


def _current_pack_name(user_id) -> str:
    """当前卡包的中文名（``/回忆`` 的提示用）。"""
    try:
        from ..game import data as game_data

        key = api.current_pack(user_id)
        kind = str(key or '').split(':')[0]
        return (game_data.PACK_KINDS.get(kind) or {}).get('name') or kind or '卡包'
    except Exception:
        return '卡包'


async def act_recall(event, name: str | None = None):
    """前世回忆：``/回忆 <名字>`` 记录，``/回忆`` 查看。"""
    uid = _uid(event)
    name = str(name or '').strip()
    if not name:
        records = await _run(_named_records, uid, 'pastLives')
        if not records:
            image = await _notice(texts.RECALL_TITLE, [texts.RECALL_EMPTY])
            return await _send(event, image=image, caption=texts.RECALL_TITLE,
                               body='\n'.join([texts.RECALL_EMPTY, texts.RECALL_USAGE]),
                               buttons_rows=buttons.recall_menu())
        entries = [{'person': item['person'], 'collectIndex': item['person'].get('collectIndex')}
                   for item in records[:buttons.BINDER_PER_PAGE]]
        footer = texts.RECALL_STATS.format(total=len(records))
        try:
            image = await _run(service.render_binder_png, entries, width=None, cols=4,
                               title=texts.RECALL_TITLE, footer=footer)
        except Exception:
            runtime.log.exception('前世回忆图渲染失败')
            image = await _notice(texts.RECALL_TITLE, [footer])
        lines = [texts.recall_line(index, record)
                 for index, record in enumerate(records[:buttons.BINDER_PER_PAGE], 1)]
        return await _send(event, image=image, caption=footer,
                           body='\n'.join([texts.RECALL_TITLE] + lines +
                                          ['', footer, texts.RECALL_HINT]),
                           buttons_rows=buttons.recall_menu())
    key, person, written = await _run(_record_name, uid, name, 'pastLives')
    if not key or not person:
        image = await _notice(texts.RECALL_TITLE, [texts.RECALL_EMPTY])
        return await _send(event, image=image, caption=texts.RECALL_TITLE,
                           body='\n'.join([texts.RECALL_EMPTY, texts.RECALL_USAGE]),
                           buttons_rows=buttons.recall_menu())
    decorated = await _run(_decorate, person, await _run(_save_of, uid))
    line = texts.recall_done(written, decorated)
    pack = await _run(_current_pack_name, uid)
    try:
        image = await _run(service.render_card_png, decorated, None,
                           collect_index=decorated.get('collectIndex'))
    except Exception:
        runtime.log.exception('前世卡面渲染失败')
        image = await _notice(texts.RECALL_TITLE, [line])
    await _send(event, image=image,
                caption=_card_summary(decorated, decorated.get('collectIndex')),
                body='\n'.join([texts.RECALL_TITLE, line,
                                texts.RECALL_ON_PACK.format(pack=pack),
                                texts.RECALL_PACK_HINT, texts.NAME_PACK_HINT]),
                buttons_rows=buttons.recall_menu())


async def act_namesake(event, name: str | None = None):
    """同名之缘：``/同名 <名字>`` 记录，``/同名`` 查看。"""
    uid = _uid(event)
    name = str(name or '').strip()
    if not name:
        records = await _run(_named_records, uid, 'nameOverrides')
        if not records:
            image = await _notice(texts.NAMESAKE_TITLE, [texts.NAMESAKE_EMPTY])
            return await _send(event, image=image, caption=texts.NAMESAKE_TITLE,
                               body='\n'.join([texts.NAMESAKE_EMPTY, texts.NAMESAKE_USAGE]),
                               buttons_rows=buttons.namesake_menu())
        entries = [{'person': item['person'], 'collectIndex': item['person'].get('collectIndex')}
                   for item in records[:buttons.BINDER_PER_PAGE]]
        footer = texts.NAMESAKE_STATS.format(total=len(records))
        try:
            image = await _run(service.render_binder_png, entries, width=None, cols=4,
                               title=texts.NAMESAKE_TITLE, footer=footer)
        except Exception:
            runtime.log.exception('同名之缘图渲染失败')
            image = await _notice(texts.NAMESAKE_TITLE, [footer])
        lines = [texts.recall_line(index, record)
                 for index, record in enumerate(records[:buttons.BINDER_PER_PAGE], 1)]
        return await _send(event, image=image, caption=footer,
                           body='\n'.join([texts.NAMESAKE_TITLE] + lines +
                                          ['', footer, texts.NAMESAKE_HINT]),
                           buttons_rows=buttons.namesake_menu())
    key, person, written = await _run(_record_name, uid, name, 'nameOverrides')
    if not key or not person:
        image = await _notice(texts.NAMESAKE_TITLE, [texts.NAMESAKE_EMPTY])
        return await _send(event, image=image, caption=texts.NAMESAKE_TITLE,
                           body='\n'.join([texts.NAMESAKE_EMPTY, texts.NAMESAKE_USAGE]),
                           buttons_rows=buttons.namesake_menu())
    decorated = await _run(_decorate, person, await _run(_save_of, uid))
    line = texts.NAMESAKE_DONE.format(who=written)
    try:
        image = await _run(service.render_card_png, decorated, None,
                           collect_index=decorated.get('collectIndex'))
    except Exception:
        runtime.log.exception('同名卡面渲染失败')
        image = await _notice(texts.NAMESAKE_TITLE, [line])
    await _send(event, image=image,
                caption=_card_summary(decorated, decorated.get('collectIndex')),
                body='\n'.join([texts.NAMESAKE_TITLE, line, texts.NAMESAKE_HINT,
                                texts.NAME_PACK_HINT]),
                buttons_rows=buttons.namesake_menu())


async def act_gift(event, code: str | None = None, source: str | None = None):
    """领取礼物：/礼物 <码>（``source='image'`` 表示码是从图片里解出来的）。"""
    if not code:
        image = await _notice(texts.GIFT_TITLE, [texts.GIFT_USAGE])
        return await _send(event, image=image, caption=texts.GIFT_TITLE,
                           body=texts.GIFT_USAGE, buttons_rows=buttons.gift_menu())
    result = await _run(api.claim_gift, _uid(event), code)
    if not result.get('ok'):
        reason = result.get('reason')
        if reason == 'owned':
            line = texts.GIFT_OWNED
        elif reason == 'limit':
            line = texts.GIFT_LIMIT
        elif reason == 'pending':
            line = texts.GIFT_PENDING
        else:
            line = texts.GIFT_INVALID
        image = await _notice(texts.GIFT_TITLE, [line])
        return await _send(event, image=image, caption=texts.GIFT_TITLE, body=line,
                           buttons_rows=buttons.gift_menu())
    person = await _decorated(event, result.get('person') or {})
    try:
        image = await _run(service.render_card_png, person, None,
                           collect_index=person.get('collectIndex'))
    except Exception:
        runtime.log.exception('礼物卡面渲染失败')
        image = await _notice(texts.GIFT_TITLE, [texts.GIFT_OK.format(name=person.get('name'))])
    line = texts.GIFT_OK.format(name=person.get('name') or '？')
    quota = texts.GIFT_QUOTA.format(used=result.get('daily_used') or 0,
                                    limit=result.get('daily_limit') or 0)
    lines = [line, quota]
    if source == 'image':
        lines.insert(0, texts.IMAGE_FOUND)
    await _send(event, image=image, caption=_card_summary(person, person.get('collectIndex')),
                body='\n'.join(lines), buttons_rows=buttons.card_menu())


#: 分享失败原因码 → 友好文案（``texts`` 里取，缺的走通用失败）
SHARE_REASON_TEXTS = {
    'auctioning': 'SHARE_AUCTIONING',
    'not_owned': 'SHARE_NOT_OWNED',
    'invalid': 'SHARE_INVALID',
    'pending': 'SHARE_PENDING',
    'encode': 'SHARE_FAILED',
    'store': 'SHARE_ROLLBACK',
    'error': 'SHARE_FAILED',
}


async def act_share(event, serial: str | None = None):
    """分享卡 = **把这张卡送出去**：生成 600×800 分享卡 + 礼物码，卡立刻移出图鉴。"""
    if not serial:
        lines = [texts.SHARE_USAGE, texts.SHARE_WARN]
        image = await _notice(texts.SHARE_TITLE, lines)
        return await _send(event, image=image, caption=texts.SHARE_TITLE,
                           body='\n'.join([texts.SHARE_TITLE] + lines),
                           buttons_rows=buttons.main_menu())
    result = await _run(api.share_card, _uid(event), serial)
    person = result.get('person')
    if not result.get('ok'):
        reason = str(result.get('reason') or '')
        line = getattr(texts, SHARE_REASON_TEXTS.get(reason, 'SHARE_FAILED'), texts.SHARE_FAILED)
        lines = [line]
        if person is None and reason == 'invalid':
            lines.append(texts.SHARE_USAGE)
        image = await _notice(texts.SHARE_TITLE, lines)
        return await _send(event, image=image, caption=texts.SHARE_TITLE,
                           body='\n'.join([texts.SHARE_TITLE] + lines),
                           buttons_rows=buttons.main_menu())
    code = result.get('code') or ''
    person = person or {}
    # 卡已经从存档里移出了：分享图用"移出前"的卡面与收藏序号，不再回读存档
    try:
        image = await _run(service.render_share_png, person, code or None)
    except Exception:
        runtime.log.exception('分享卡渲染失败')
        image = await _notice(texts.SHARE_TITLE, [_card_summary(person)])
    lines = [texts.SHARE_TRANSFERRED]
    if code:
        lines.append(texts.SHARE_HINT)
        lines.append(texts.SHARE_CODE.format(code=code))
    else:
        lines.append(texts.SHARE_NO_CODE)
    lines.append(texts.SHARE_REMAIN.format(total=result.get('total') or 0))
    await _send(event, image=image, caption=_card_summary(person),
                body='\n'.join([texts.SHARE_TITLE] + lines),
                buttons_rows=buttons.card_menu(texts.serial_of(person)))


async def act_find(event, query: str | None = None):
    """查卡：/查卡 <编号>。"""
    if not query:
        image = await _notice(texts.UNKNOWN_CARD, [texts.FIND_EXAMPLE])
        return await _send(event, image=image, caption=texts.UNKNOWN_CARD,
                           body=texts.UNKNOWN_CARD, buttons_rows=buttons.main_menu())
    found = await _run(api.find_card, _uid(event), query)
    person = found.get('person')
    if not person:
        image = await _notice(texts.UNKNOWN_CARD, [texts.FIND_EXAMPLE])
        return await _send(event, image=image, caption=texts.UNKNOWN_CARD,
                           body=texts.UNKNOWN_CARD, buttons_rows=buttons.main_menu())
    person = await _decorated(event, person)
    try:
        image = await _run(service.render_card_png, person, None,
                           collect_index=found.get('collectIndex'))
    except Exception:
        runtime.log.exception('查卡渲染失败')
        image = await _notice(person.get('name') or '？', texts.card_meta(person))
    lines = texts.card_meta(person)
    if not found.get('owned'):
        lines.append(texts.CARD_NOT_OWNED)
    await _send(event, image=image, caption=_card_summary(person, found.get('collectIndex')),
                body='\n'.join(lines), buttons_rows=buttons.card_menu(found.get('serial') or ''))


async def act_export(event):
    """导出存档：短文本直接发，长文本发文件。"""
    if runtime.config_get('owner_only_admin', True) and not is_owner(event):
        return await event.reply(texts.NEED_OWNER, buttons=buttons.main_menu())
    text = await _run(api.export_text, _uid(event))
    if not text:
        return await event.reply(texts.EXPORT_FAILED, buttons=buttons.main_menu())
    if len(text) <= TEXT_LIMIT:
        body = f"{texts.EXPORT_TITLE}\n{texts.EXPORT_HINT}\n\n{text}"
        return await event.reply(body[:TEXT_LIMIT + 200], buttons=buttons.main_menu())
    path = os.path.join(runtime.data_dir(), f'export_{_uid(event)}.json')
    try:
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write(text)
        await event.reply_file(path, texts.EXPORT_TOO_LONG, file_name='bcards100-save.json')
    except Exception:
        runtime.log.exception('导出文件失败')
        await event.reply(texts.EXPORT_FAILED, buttons=buttons.main_menu())


async def act_import(event, text: str | None = None):
    """导入存档：/导入 <文本>。"""
    if runtime.config_get('owner_only_admin', True) and not is_owner(event):
        return await event.reply(texts.NEED_OWNER, buttons=buttons.main_menu())
    if not text or not text.strip():
        return await event.reply(texts.IMPORT_USAGE, buttons=buttons.main_menu())
    result = await _run(api.import_text, _uid(event), text.strip())
    if not result.get('ok'):
        reason = result.get('detail') or result.get('reason') or texts.INVALID_INPUT
        return await event.reply(texts.IMPORT_FAILED.format(reason=reason)[:400],
                                 buttons=buttons.main_menu())
    profile = await _run(api.profile, _uid(event))
    await event.reply(texts.IMPORT_OK.format(total=profile.get('total') or 0),
                      buttons=buttons.main_menu())


async def act_help(event):
    """帮助：指令一览（出图 + 键盘）。"""
    lines = texts.help_lines()
    image = await _notice(texts.HELP_TITLE, lines)
    body = '\n'.join([texts.HELP_TITLE] + lines)
    await _send(event, image=image, caption=f'{texts.BRAND} · {texts.HELP_CHANNEL_TIP}',
                body=body, buttons_rows=buttons.help_menu())


async def act_settings(event):
    """设置：展示配置 + 开关按钮。"""
    if runtime.config_get('owner_only_admin', True) and not is_owner(event):
        return await event.reply(texts.NEED_OWNER, buttons=buttons.main_menu())
    config = runtime.config()
    module_ready = await _run(api.module_ready)
    save_stats = await _run(_store_stats)
    cache_stats = await _run(service.cache_stats)
    lines = texts.settings_lines(config, module_ready, save_stats, cache_stats)
    lines.append(texts.SETTINGS_HINT)
    image = await _notice(texts.SETTINGS_TITLE, lines)
    await _send(event, image=image, caption=texts.SETTINGS_TITLE,
                body='\n'.join([texts.SETTINGS_TITLE] + lines),
                buttons_rows=buttons.settings_menu(config))


async def act_toggle_setting(event, path: str):
    """切换一个布尔设置（按钮 bc:set:<path>）。"""
    if runtime.config_get('owner_only_admin', True) and not is_owner(event):
        return await event.reply(texts.NEED_OWNER, buttons=buttons.main_menu())
    current = bool(runtime.config_get(path, False))
    if not runtime.set_config(path, not current):
        return await event.reply(texts.ERROR_GENERIC, buttons=buttons.main_menu())
    config = runtime.config()
    if path.startswith('render.'):
        await apply_render_settings(config)
    lines = texts.settings_lines(config, await _run(api.module_ready),
                                 await _run(_store_stats), await _run(service.cache_stats))
    image = await _notice(texts.SETTINGS_TITLE, lines)
    await _send(event, image=image, caption=texts.SETTINGS_TITLE,
                body='\n'.join([texts.SETTINGS_TITLE] + lines),
                buttons_rows=buttons.settings_menu(config))


async def act_reset(event):
    """重置存档（按钮二次确认后触发）。"""
    result = await _run(api.reset, _uid(event))
    if not result.get('ok'):
        return await event.reply(texts.ERROR_GENERIC, buttons=buttons.main_menu())
    image = await _notice(texts.RESET_TITLE, [texts.RESET_OK])
    await _send(event, image=image, caption=texts.RESET_TITLE, body=texts.RESET_OK,
                buttons_rows=buttons.main_menu())


def _store_stats() -> dict:
    """存档库统计（放在函数里 import，避免模块级循环依赖）。"""
    from ..game import store

    return store.stats()


async def apply_render_settings(config: dict) -> None:
    """把 config.yaml 里的渲染设置同步给渲染服务。"""
    render = config.get('render') or {}
    service.configure(
        card_width=render.get('card_width'),
        share_width=render.get('share_width'),
        show_collect_index=render.get('show_collect_index'),
        show_level=render.get('show_level'),
        cache_mb=render.get('cache_mb'),
    )


# ---------------------------------------------------------------------------
# 指令注册
# ---------------------------------------------------------------------------


@handler(r'^/?(?:抽卡|抽一次|开包|draw)$', name='抽卡', desc='开当前卡包')
@_guard
async def cmd_draw(event, match):
    await act_draw(event)


@handler(r'^/?(?:卡包|卡池)(?:\s+(\d+))?$', name='卡包', desc='卡包列表与切换')
@_guard
async def cmd_packs(event, match):
    await act_packs(event, int(match.group(1) or 0))


@handler(r'^/?(?:市场|market)$', name='市场', desc='每天 00:00 刷新的市场货架')
@_guard
async def cmd_market(event, match):
    await act_market(event)


@handler(r'^/?(?:图鉴|binder)(?:\s+(\S+))?(?:\s+(\d+))?$', name='图鉴', desc='按稀有度筛选 + 排序')
@_guard
async def cmd_binder(event, match):
    tier = match.group(1) if match and match.group(1) else None
    page = int(match.group(2) or 0) if match and match.group(2) else 0
    await act_binder(event, tier, max(0, page - 1) if page else 0, texts.BINDER_SORT_DEFAULT)


@handler(r'^/?(?:收藏|收藏夹|favorite|favorites|fav)(?:\s+(\S+))?$',
         name='收藏夹', desc='收藏 / 取消收藏一张卡，或查看收藏夹')
@_guard
async def cmd_favorite(event, match):
    await act_favorite(event, match.group(1) if match else None)


@handler(r'^/?(?:回忆|前世|前世回忆|recall)(?:\s+(\S+))?$',
         name='前世回忆', desc='给最近收录的卡记录前世')
@_guard
async def cmd_recall(event, match):
    await act_recall(event, match.group(1) if match else None)


@handler(r'^/?(?:同名|同名之缘|namesake)(?:\s+(\S+))?$',
         name='同名之缘', desc='给最近收录的卡记录同名之缘')
@_guard
async def cmd_namesake(event, match):
    await act_namesake(event, match.group(1) if match else None)


@handler(r'^/?(?:奖杯|成就|trophy)$', name='奖杯', desc='奖杯与成就')
@_guard
async def cmd_trophies(event, match):
    await act_trophies(event)


@handler(r'^/?(?:等级|升级|level)$', name='等级', desc='等级与充能')
@_guard
async def cmd_level(event, match):
    await act_level(event)


@handler(r'^/?(?:我的|我的收藏|我的资料|me)$', name='我的', desc='我的统计')
@_guard
async def cmd_my(event, match):
    await act_my(event)


@handler(r'^/?(?:查卡|找卡|find)(?:\s+(\S+))?$', name='查卡', desc='按编号查看一张卡')
@_guard
async def cmd_find(event, match):
    await act_find(event, match.group(1) if match else None)


@handler(r'^/?(?:帮助|菜单|help|\?)$', name='帮助', desc='指令一览')
@_guard
async def cmd_help(event, match):
    await act_help(event)


@handler(r'^/?(?:设置|配置|settings)$', name='设置', desc='插件设置')
@_guard
async def cmd_settings(event, match):
    await act_settings(event)


# ---------------------------------------------------------------------------
# 图鉴的筛选 / 排序 / 翻页按钮
#
# 这几个按钮比 ``handlers/interactions.py`` 的总入口（``^bc:``）更具体，所以这里
# 用更高的 priority + ``block=True`` 单独接管：命中后不再交给总入口，
# 免得同一条回调被处理两次（总入口会把 ``bc:sort:index`` 当成"未知按钮"）。
# ---------------------------------------------------------------------------

@handler(r'^bc:(?:tier|sort|pg|fav)(?::.*)?$', name='图鉴按钮', desc='图鉴筛选/排序/翻页',
         event_types=[INTERACTION_CREATE], priority=30, block=True)
async def on_binder_interaction(event, match):
    """``bc:tier:<稀有度>:<排序>`` / ``bc:sort:<排序>:<稀有度>`` /
    ``bc:pg:<页码>:<稀有度>:<排序>`` / ``bc:fav:<页码>`` 的统一入口。"""
    try:
        event.set_callback_code(0)
    except Exception:
        runtime.log.exception('交互应答失败')
    if not runtime.enabled():
        return await event.reply(texts.MAINTENANCE)
    data = str(getattr(event, 'content', '') or '').strip()
    if not data.startswith(texts.PREFIX):
        return None
    parts = [part for part in data[len(texts.PREFIX):].split(':') if part != '']
    head, args = (parts[0] if parts else ''), parts[1:]
    try:
        if head == 'tier':
            tier = args[0] if args else 'all'
            sort = args[1] if len(args) > 1 else texts.BINDER_SORT_DEFAULT
            await act_binder(event, _tier_arg(tier), 0, sort)
        elif head == 'sort':
            sort = args[0] if args else texts.BINDER_SORT_DEFAULT
            tier = args[1] if len(args) > 1 else 'all'
            await act_binder(event, _tier_arg(tier), 0, sort)
        elif head == 'pg':
            page = int(args[0]) if args and args[0].isdigit() else 0
            tier = args[1] if len(args) > 1 else 'all'
            sort = args[2] if len(args) > 2 else texts.BINDER_SORT_DEFAULT
            await act_binder(event, _tier_arg(tier), page, sort)
        elif head == 'fav':
            page = int(args[0]) if args and args[0].isdigit() else 0
            await act_favorites_list(event, page)
    except asyncio.TimeoutError:
        runtime.log.warning(f'图鉴按钮超时: {data}')
        await event.reply(texts.ERROR_TIMEOUT, buttons=buttons.binder_menu({}))
    except Exception:
        runtime.log.exception(f'图鉴按钮失败: {data}')
        await event.reply(texts.ERROR_GENERIC, buttons=buttons.main_menu())
    return None


def _tier_arg(text):
    """``'all'`` / 空 → ``None``；``'SR'`` 原样返回（``_tier_index`` 再换算）。"""
    if not text or str(text).lower() == 'all':
        return None
    return str(text).upper()
