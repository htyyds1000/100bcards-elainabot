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
import os
import time

from core.plugin.decorators import handler

from .. import runtime
from ..game import api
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


async def act_market(event):
    """市场：15 分钟货架。"""
    result = await _run(api.get_market, _uid(event))
    refresh_text = None
    refresh_at = result.get('refresh_at')
    if runtime.config_get('gameplay.market_refresh_hint', True) and isinstance(refresh_at, (int, float)):
        remain = max(0.0, float(refresh_at) - time.time() * 1000) / 1000.0
        refresh_text = texts.MARKET_REFRESH.format(minutes=int(remain // 60),
                                                   seconds=int(remain % 60))
    if not result.get('ok'):
        lines = [texts.PENDING if result.get('reason') == 'pending' else texts.MARKET_EMPTY]
        image = await _notice(texts.MARKET_TITLE, lines)
        return await _send(event, image=image, caption=texts.MARKET_TITLE,
                           body='\n'.join(lines), buttons_rows=buttons.main_menu())
    lines = texts.market_lines(result, refresh_text)
    offers = result.get('offers') or []
    tiles = [{
        'title': offer.get('name'),
        'sub': (texts.TILE_CLAIMED if offer.get('claimed')
                else (texts.TILE_FREE if offer.get('free') else '')),
        'note': str(int(offer.get('index') or 0) + 1),
        'tier': int(offer.get('tier') or 0),
        'artLabel': texts.shelf_label(offer.get('shelf')),
    } for offer in offers]
    try:
        image = await _run(service.render_market_png, tiles, width=None,
                           title=texts.MARKET_TITLE, footer=refresh_text or '')
    except Exception:
        runtime.log.exception('市场图渲染失败')
        image = await _notice(texts.MARKET_TITLE, lines)
    body = '\n'.join([texts.MARKET_TITLE] + lines + ['', texts.MARKET_HINT])
    await _send(event, image=image, caption=refresh_text or texts.MARKET_TITLE,
                body=body, buttons_rows=buttons.market_menu(result))


async def act_claim(event, index):
    """领取货架报价（按钮 bc:claim:<i>）。"""
    result = await _run(api.claim_offer, _uid(event), int(index))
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


async def _claim_result(event, result):
    """领取类动作的统一回复：领到卡 → 出卡面；领到卡包 → 出提示图；失败 → 说明原因。"""
    cards = result.get('cards') or []
    market = await _run(api.get_market, _uid(event))
    if cards:
        best = _pick_best(cards)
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
        line = texts.MARKET_GOT_PACK.format(name=name, count=count)
    else:
        line = {
            'claimed': texts.MARKET_CLAIMED,
            'cooldown': texts.MARKET_BASE_COOLDOWN,
            'level': texts.MARKET_GOLD_LEVEL.format(need=market.get('gold_need') or 10),
            'bad-index': texts.MARKET_BAD_OFFER,
            'pending': texts.PENDING,
        }.get(reason, texts.MARKET_CLAIM_FAILED)
    image = await _notice(texts.MARKET_TITLE, [line])
    await _send(event, image=image, caption=texts.MARKET_TITLE, body=line,
                buttons_rows=buttons.market_menu(market))


async def act_binder(event, tier=None, page: int = 0):
    """图鉴：按稀有度归档 + 翻页。"""
    result = await _run(api.binder, _uid(event), tier, int(page or 0),
                        buttons.BINDER_PER_PAGE)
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


async def act_gift(event, code: str | None = None):
    """领取礼物：/礼物 <码>。"""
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
    person = result.get('person') or {}
    try:
        image = await _run(service.render_card_png, person, None,
                           collect_index=person.get('collectIndex'))
    except Exception:
        runtime.log.exception('礼物卡面渲染失败')
        image = await _notice(texts.GIFT_TITLE, [texts.GIFT_OK.format(name=person.get('name'))])
    line = texts.GIFT_OK.format(name=person.get('name') or '？')
    quota = texts.GIFT_QUOTA.format(used=result.get('daily_used') or 0,
                                    limit=result.get('daily_limit') or 0)
    await _send(event, image=image, caption=_card_summary(person, person.get('collectIndex')),
                body=f'{line}\n{quota}', buttons_rows=buttons.card_menu())


async def act_share(event, serial: str | None = None):
    """分享卡：生成 600×800 分享卡 + 礼物码。"""
    profile = await _run(api.profile, _uid(event))
    person = None
    if serial:
        found = await _run(api.find_card, _uid(event), serial)
        person = found.get('person')
    if person is None:
        person = profile.get('best')
    if person is None:
        image = await _notice(texts.SHARE_TITLE, [texts.SHARE_NO_CARD])
        return await _send(event, image=image, caption=texts.SHARE_TITLE,
                           body=texts.SHARE_NO_CARD, buttons_rows=buttons.main_menu())
    code = await _run(api.share_code, _uid(event), person)
    try:
        image = await _run(service.render_share_png, person, code or None)
    except Exception:
        runtime.log.exception('分享卡渲染失败')
        image = await _notice(texts.SHARE_TITLE, [_card_summary(person)])
    lines = [texts.SHARE_HINT]
    lines.append(texts.SHARE_CODE.format(code=code) if code else texts.SHARE_NO_CODE)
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


@handler(r'^/?(?:市场|商店|market)$', name='市场', desc='15 分钟市场货架')
@_guard
async def cmd_market(event, match):
    await act_market(event)


@handler(r'^/?(?:图鉴|收藏|binder)(?:\s+(\S+))?(?:\s+(\d+))?$', name='图鉴', desc='按稀有度归档')
@_guard
async def cmd_binder(event, match):
    tier = match.group(1) if match and match.group(1) else None
    page = int(match.group(2) or 0) if match and match.group(2) else 0
    await act_binder(event, tier, max(0, page - 1) if page else 0)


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
