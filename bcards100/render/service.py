"""渲染服务：像素场景 + 卡面 / 分享卡 / 卡包占位 / 提示图 / 缩略图网格。

这里**全部是同步函数**（Pillow 是 CPU 活），调用方必须放进 ``asyncio.to_thread``：

    png = await asyncio.to_thread(render_service.render_card_png, person, 760)

缓存分两层，键格式为 ``card:{uid}:{width}:{index}``（uid 就是 ``id:age``）：
* 内存 LRU：``OrderedDict`` + 字节数上限
* 磁盘 LRU：``data/cache/<sha1>.png``，按访问时间（mtime）清理，
  总大小超过 ``render.cache_mb`` 时删最久没用的
"""

from __future__ import annotations

import hashlib
import io
import os
import threading
import time
from collections import OrderedDict
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .. import runtime
from . import card_image, draw as dw, fonts, px_scene, share_card

try:  # 包内导入（插件运行时）
    from ..game import data as game_data
except ImportError:  # 单独调试
    from game import data as game_data  # type: ignore

_DEFAULT_WIDTH = 760
_DEFAULT_SHARE_WIDTH = 600

_lock = threading.RLock()
_mem: 'OrderedDict[str, bytes]' = OrderedDict()
_mem_bytes = 0
_mem_limit = 64 * 1024 * 1024
_settings = {
    'card_width': _DEFAULT_WIDTH,
    'share_width': _DEFAULT_SHARE_WIDTH,
    'show_collect_index': True,
    'show_level': False,
    'cache_mb': 64,
}
_hits = {'mem': 0, 'disk': 0, 'miss': 0}


# ---------------------------------------------------------------------------
# 配置与缓存基础设施
# ---------------------------------------------------------------------------


def configure(**kwargs) -> dict:
    """更新渲染设置（``main.on_load`` 从 config.yaml 注入）。

    支持的键：``card_width`` / ``share_width`` / ``show_collect_index`` /
    ``show_level`` / ``cache_mb``。
    """
    global _mem_limit
    with _lock:
        for key, value in kwargs.items():
            if value is None or key not in _settings:
                continue
            _settings[key] = value
        try:
            _mem_limit = max(1, int(_settings['cache_mb'])) * 1024 * 1024
        except (TypeError, ValueError):
            _mem_limit = 64 * 1024 * 1024
        _evict_memory()
    return dict(_settings)


def settings() -> dict:
    """当前渲染设置副本。"""
    with _lock:
        return dict(_settings)


def cache_dir() -> str:
    """磁盘缓存目录（``data/cache``）。"""
    path = runtime.data_path('cache')
    os.makedirs(path, exist_ok=True)
    return path


def _cache_path(key: str) -> str:
    digest = hashlib.sha1(key.encode('utf-8')).hexdigest()[:24]
    return os.path.join(cache_dir(), f'{digest}.png')


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def _evict_memory() -> None:
    """内存缓存超出上限时按 LRU 丢弃（调用方已持锁）。"""
    global _mem_bytes
    while _mem_bytes > _mem_limit and _mem:
        _, payload = _mem.popitem(last=False)
        _mem_bytes -= len(payload)


def _mem_get(key: str) -> bytes | None:
    global _mem_bytes
    with _lock:
        payload = _mem.get(key)
        if payload is None:
            return None
        _mem.move_to_end(key)
        _hits['mem'] += 1
        return payload


def _mem_put(key: str, payload: bytes) -> None:
    global _mem_bytes
    with _lock:
        old = _mem.pop(key, None)
        if old is not None:
            _mem_bytes -= len(old)
        _mem[key] = payload
        _mem_bytes += len(payload)
        _evict_memory()


def _disk_get(key: str) -> bytes | None:
    path = _cache_path(key)
    try:
        with open(path, 'rb') as fp:
            payload = fp.read()
        os.utime(path, None)  # 访问时间 = LRU 顺序
        return payload
    except OSError:
        return None


def _disk_put(key: str, payload: bytes) -> None:
    path = _cache_path(key)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'wb') as fp:
            fp.write(payload)
        os.replace(tmp, path)
    except OSError as error:
        runtime.log.warning(f'写入图片缓存失败: {error}')
        try:
            os.path.exists(tmp) and os.remove(tmp)
        except OSError:
            pass
        return
    _evict_disk()


def _evict_disk() -> None:
    """磁盘缓存超过 ``cache_mb`` 时按 mtime 从旧到新删除。"""
    directory = cache_dir()
    try:
        entries = []
        total = 0
        with os.scandir(directory) as iterator:
            for item in iterator:
                if not item.is_file() or not item.name.endswith('.png'):
                    continue
                stat = item.stat()
                entries.append((stat.st_mtime, stat.st_size, item.path))
                total += stat.st_size
    except OSError:
        return
    if total <= _mem_limit:
        return
    entries.sort()  # 旧 → 新
    for _, size, path in entries:
        if total <= _mem_limit * 0.8:
            break
        try:
            os.remove(path)
            total -= size
        except OSError:
            continue


def clear_expired() -> dict:
    """按 ``cache_mb`` 上限修剪磁盘缓存（后台任务周期性调用），返回最新缓存概况。"""
    _evict_disk()
    return cache_stats()


def clear_cache() -> dict:
    """清空两级缓存，返回清理结果。"""
    global _mem_bytes
    with _lock:
        count = len(_mem)
        _mem.clear()
        _mem_bytes = 0
    removed = 0
    try:
        with os.scandir(cache_dir()) as iterator:
            for item in iterator:
                if item.is_file() and item.name.endswith('.png'):
                    try:
                        os.remove(item.path)
                        removed += 1
                    except OSError:
                        pass
    except OSError:
        pass
    return {'memory_entries': count, 'disk_files': removed}


def cache_stats() -> dict:
    """缓存概况（Web 预览页与 ``/设置`` 用）。"""
    with _lock:
        files = 0
        size = 0
        try:
            with os.scandir(cache_dir()) as iterator:
                for item in iterator:
                    if item.is_file() and item.name.endswith('.png'):
                        files += 1
                        size += item.stat().st_size
        except OSError:
            pass
        return {
            'memory_entries': len(_mem),
            'memory_bytes': _mem_bytes,
            'memory_limit': _mem_limit,
            'disk_files': files,
            'disk_bytes': size,
            'hits': dict(_hits),
        }


def _cached(key: str, build) -> bytes:
    """按 key 走两级缓存；未命中时调用 ``build()`` 生成 PNG 字节。"""
    payload = _mem_get(key)
    if payload is not None:
        return payload
    payload = _disk_get(key)
    if payload is not None:
        with _lock:
            _hits['disk'] += 1
        _mem_put(key, payload)
        return payload
    with _lock:
        _hits['miss'] += 1
    payload = build()
    _mem_put(key, payload)
    _disk_put(key, payload)
    return payload


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------


def person_key(person: dict) -> str:
    """``id:age`` —— 与 ``game.identity.person_key``、存档键一致。"""
    return f"{int(person['id'])}:{int(person['age'])}"


def scene_of(person: dict) -> bytearray:
    """生成静态像素场景（t=0 帧，与原版静态卡面一致）。"""
    scene = px_scene.build_scene(person)
    return px_scene.paint(scene, 0.0)


def _with_collect_index(person: dict, collect_index) -> dict:
    """渲染前把 ``collectIndex`` 注入 person（卡面右下角显示收藏序号）。"""
    if collect_index is None:
        return person
    patched = dict(person)
    patched['collectIndex'] = int(collect_index)
    return patched


def _stops(colors):
    """颜色列表 → ``draw.linear_gradient`` 需要的 ``[(位置, 颜色)]``。"""
    colors = list(colors)
    if not colors:
        return [(0.0, '#20202c'), (1.0, '#20202c')]
    if len(colors) == 1:
        return [(0.0, colors[0]), (1.0, colors[0])]
    return [(index / (len(colors) - 1), color) for index, color in enumerate(colors)]


def _clamp_width(width, default: int) -> int:
    try:
        value = int(width)
    except (TypeError, ValueError):
        return default
    return max(320, min(1440, value))


# ---------------------------------------------------------------------------
# 卡面
# ---------------------------------------------------------------------------


def render_card_png(person: dict, width: int | None = None, *, collect_index=None,
                    show_collect_index: bool | None = None, show_level: bool | None = None,
                    favorite: bool | None = None, past_life: str | None = None,
                    use_cache: bool = True) -> bytes:
    """渲染一张卡面 PNG（卡纸 + 像素头像 + 六维雷达 + 天赋）。

    参数
    ----
    person : ``game.identity.snapshot()`` 产出的卡数据（必须有 id/age）
    width  : 输出宽度，默认取配置 ``render.card_width``
    collect_index : 收藏序号，渲染前注入 ``person['collectIndex']``
    favorite : 是否已收藏（在右下角 ``#序号`` 旁画一个 ♥）；传 ``None`` 时看
               ``person['favorite']``（``game.collection.decorate`` 会带上）
    past_life : 前世名字（底部左侧画「前世：xxx」）；传 ``None`` 时看
                ``person['pastLife']``
    use_cache : 是否使用两级缓存（Web 预览调试可关掉）

    返回 PNG 字节。纯同步函数，调用方请用 ``asyncio.to_thread``。
    """
    current = settings()
    out_width = _clamp_width(width, int(current['card_width']))
    index = None if collect_index is None else int(collect_index)
    show_ci = current['show_collect_index'] if show_collect_index is None else bool(show_collect_index)
    show_lv = current['show_level'] if show_level is None else bool(show_level)
    liked = bool(person.get('favorite')) if favorite is None else bool(favorite)
    life = person.get('pastLife') if past_life is None else past_life
    life = str(life or '')[:20]
    patched = _with_collect_index(person, index)
    if liked:
        patched = {**patched, 'favorite': True}
    if life:
        patched = {**patched, 'pastLife': life}
    # 缓存键要带上显示名：同名之缘会把卡面名字改掉，只按 id:age 缓存会拿到旧卡面
    key = (
        f"card:{person_key(patched)}:{out_width}:{'-' if index is None else index}"
        f":ci{int(show_ci)}:lv{int(show_lv)}:fav{int(liked)}:pl{life}"
        f":nm{str(patched.get('name') or '')[:20]}"
    )

    def build() -> bytes:
        pixels = scene_of(patched)
        image = card_image.render(patched, pixels, out_width, show_ci, show_lv,
                                  favorite=liked)
        return _png_bytes(image)

    if not use_cache:
        return build()
    return _cached(key, build)


def render_share_png(person: dict, code: str | None = None,
                     bits=None, width: int | None = None) -> bytes:
    """渲染分享卡（600×800，含 12×12 位码水印与礼物码）。

    ``code`` 为礼物码；``bits`` 为 125 位码（不传则按 code 现算）。
    传了 ``width`` 会等比缩放输出（原版固定 600，一般不用）。
    """
    current = settings()
    key = (f"share:{person_key(person)}:{code or '-'}"
           f":nm{str(person.get('name') or '')[:20]}")

    def build() -> bytes:
        bit_list = bits
        if bit_list is None and code:
            try:
                from ..game import gift

                bit_list = gift.watermark_bits(code)
            except Exception:  # 礼物模块不可用时留白即可
                bit_list = None
        image = share_card.render(person, scene_of(person), code=code, bits=bit_list)
        target = _clamp_width(width, int(current['share_width'])) if width else None
        if target and target != image.width:
            ratio = target / image.width
            image = image.resize((target, max(1, int(image.height * ratio))), Image.LANCZOS)
        return _png_bytes(image)

    return _cached(key, build)


def render_pack_png(pack_key: str) -> bytes:
    """卡包平面图。

    目前是**占位实现**：``assets/packs/<key>.png`` 存在就直接用，
    否则用稀有度配色 + 卡包名画一张纯色卡片。
    等卡包绘图模块（``render/pack_image.py``）就绪后替换内部实现，接口不变。
    """
    # 优先使用原版卡包美术（render/pack_image.py，1:1 移植 paintLabel）
    try:
        from .pack_image import render_pack as _render_pack
        png = _render_pack(pack_key)
        if png:
            return png
    except Exception:
        pass  # 卡包美术不可用时走下面的占位实现

    name = (game_data.PACK_KINDS.get(pack_key) or {}).get('name') or str(pack_key)
    shelf = (game_data.PACK_KINDS.get(pack_key) or {}).get('shelf') or 'normal'
    key = f'pack:{pack_key}'

    def build() -> bytes:
        asset = os.path.join(runtime.resource_path('assets'), 'packs', f'{pack_key}.png')
        if os.path.isfile(asset):
            try:
                with open(asset, 'rb') as fp:
                    return fp.read()
            except OSError:
                pass
        return _png_bytes(_placeholder_pack_image(name, shelf))

    return _cached(key, build)


def _placeholder_pack_image(name: str, shelf: str) -> Image.Image:
    """占位卡包图：按货架类型给底色，中间写卡包名。"""
    palette = {
        'normal': ('#2c3350', '#5d6b96'),
        'blue': ('#1d3f7a', '#4a86d8'),
        'purple': ('#3b2170', '#8457d6'),
        'gold': ('#7a5310', '#e6b23c'),
    }.get(shelf, ('#2c3350', '#5d6b96'))
    width, height = 312, 450
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    mask = dw.rounded_mask((width, height), 22)
    body = dw.linear_gradient((width, height), _stops(palette), (0, 0), (width, height))
    image.paste(body, (0, 0), mask)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([10, 10, width - 10, height - 10], radius=16,
                           outline=(255, 255, 255, 90), width=3)
    title_font = fonts.font(34, 'bold')
    sub_font = fonts.font(18, 'regular')
    fonts.draw_text(draw, (width / 2, height / 2 - 10), name, title_font,
                    '#ffffff', 'ma', valign='middle')
    fonts.draw_text(draw, (width / 2, height / 2 + 34), '卡包图待接入', sub_font,
                    (255, 255, 255, 190), 'ma', valign='middle')
    return image


# ---------------------------------------------------------------------------
# 提示图 / 缩略图网格（缺玩法模块、图鉴、市场都用它出图）
# ---------------------------------------------------------------------------

# ---- 提示图专用文字层 -----------------------------------------------------
# Archive 字体只包含游戏内出现过的字形（例如「稍」「吧」就没有），
# 因此我们自己画的提示图/缩略图文字走一套"系统 CJK 字体优先、Archive 兜底"的字体链。
_UI_FONT_CANDIDATES = [
    'assets/fonts/ui-bold.otf',
    'assets/fonts/ui.ttf',
    'assets/fonts/ui.otf',
    '~/.local/share/fonts/LXGWWenKaiGB.ttf',
    '~/.local/share/fonts/SourceHanSerifSC-Bold.otf',
    '~/.local/share/fonts/SourceHanSerifSC-SemiBold.otf',
    '~/.local/share/fonts/NotoSansCJKsc-Bold.otf',
    '/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
    '/System/Library/Fonts/PingFang.ttc',
    'C:/Windows/Fonts/msyhbd.ttc',
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf',
]
_ui_font_path: str | None | bool = False  # False=未探测, None=没有可用字体


def _resolve_ui_font_path():
    global _ui_font_path
    if _ui_font_path is not False:
        return _ui_font_path
    found = None
    custom = os.environ.get('BCARDS100_UI_FONT')
    candidates = ([custom] if custom else []) + _UI_FONT_CANDIDATES
    for candidate in candidates:
        if not candidate:
            continue
        expanded = os.path.expanduser(candidate)
        path = expanded if os.path.isabs(expanded) else runtime.resource_path(expanded)
        if os.path.isfile(path):
            found = path
            break
    _ui_font_path = found
    if found:
        runtime.log.info(f'提示图字体：{found}')
    else:
        runtime.log.warning('未找到可用的中文界面字体，提示图将使用内置 Archive 字体（部分字可能缺字）')
    return found


@lru_cache(maxsize=64)
def ui_font(size: int, bold: bool = True):
    """提示图用的字体（系统 CJK 字体优先，没有就退回 Archive 子集）。"""
    path = _resolve_ui_font_path()
    if path:
        try:
            return ImageFont.truetype(path, max(6, int(size)))
        except Exception as error:  # 字体文件损坏等
            runtime.log.warning(f'加载界面字体失败: {error}')
    return fonts.font(max(6, int(size)), 'bold' if bold else 'regular').cjk


#: 中文界面字体（思源/LXGW 等）没有 emoji 字形，会画成"问号豆腐块"，
#: 所以提示图里的文字统一把 emoji / 变体选择符滤掉（聊天正文里仍然保留 emoji）。
_EMOJI_STRIP = re.compile(
    '[\U0001F000-\U0001FAFF'      # emoji 主体
    '\u2600-\u27BF'               # 杂项符号 / 装饰符号（☀ ✅ ✨ …）
    '\u2B00-\u2BFF'               # ⬆ ⭐ 等
    '\u2300-\u23FF'               # ⏳ ⌛ 等
    '\u2190-\u21FF'               # 箭头
    '\u2122\u2139\u3030\u303D\u3297\u3299'
    '\uFE0E\uFE0F\u200D]'         # 变体选择符 / ZWJ
)
_MULTI_SPACE = re.compile(r'[ \t]{2,}')


def _clean_ui_text(text) -> str:
    """提示图文字清理：去掉 emoji、合并多余空格（避免画出豆腐块）。"""
    cleaned = _EMOJI_STRIP.sub('', str(text))
    cleaned = _MULTI_SPACE.sub(' ', cleaned)
    return cleaned.strip()


def ui_text_width(text: str, size: int, bold: bool = True) -> float:
    """提示图文字的像素宽度。"""
    font = ui_font(size, bold)
    return sum(font.getlength(char) for char in _clean_ui_text(text))


def draw_ui_text(draw, xy, text, size: int, fill, anchor: str = 'la', bold: bool = True) -> float:
    """画一行提示图文字。``xy`` 的 y 是**文字顶部**（不是基线）。

    anchor：``la`` 左对齐 / ``ma`` 居中 / ``ra`` 右对齐。
    """
    content = _clean_ui_text(text)
    if not content:
        return 0.0
    font = ui_font(size, bold)
    total = sum(font.getlength(char) for char in content)
    x, y = xy
    if anchor == 'ma':
        x -= total / 2
    elif anchor == 'ra':
        x -= total
    for char in content:
        draw.text((x, y), char, font=font, fill=fill, anchor='la')
        x += font.getlength(char)
    return total


def _wrap_ui(text: str, size: int, max_width: float, bold: bool = True) -> list[str]:
    """按像素宽度折行（逐字符断行，中文/英文混排都适用）。"""
    result: list[str] = []
    for paragraph in str(text).split('\n'):
        if not paragraph:
            result.append('')
            continue
        current = ''
        for char in paragraph:
            candidate = current + char
            if current and ui_text_width(candidate, size, bold) > max_width:
                result.append(current)
                current = char
            else:
                current = candidate
        if current:
            result.append(current)
    return result or ['']


def render_notice_png(title: str, lines=None, *, width: int | None = None,
                      footer: str | None = None, tier: int = 0) -> bytes:
    """渲染一张"纯文字提示卡"。

    玩法模块还没接上、或者指令只需要给结果说明时用它：
    保证任何降级路径都能给用户一张图。
    """
    out_width = _clamp_width(width, int(settings()['card_width']))
    body_lines = [str(item) for item in (lines or [])]
    key = f"notice:{out_width}:{tier}:{title}:{'|'.join(body_lines)}:{footer or ''}"

    def build() -> bytes:
        stock = card_image.STOCK[tier % len(card_image.STOCK)][1]
        pad = int(out_width * 0.055)
        inner = out_width - pad * 2
        title_size = max(22, int(out_width * 0.05))
        body_size = max(15, int(out_width * 0.033))
        foot_size = max(13, int(out_width * 0.025))

        title_lines = _wrap_ui(title, title_size, inner)
        body_wrapped: list[str] = []
        for line in body_lines:
            body_wrapped.extend(_wrap_ui(line, body_size, inner))
        footer_lines = _wrap_ui(footer, foot_size, inner) if footer else []

        title_lh = int(title_size * 1.45)
        body_lh = int(body_size * 1.65)
        foot_lh = int(foot_size * 1.7)
        height = pad + title_lh * len(title_lines) + 14
        if body_wrapped:
            height += body_lh * len(body_wrapped) + 6
        if footer_lines:
            height += foot_lh * len(footer_lines) + 10
        height += pad

        image = Image.new('RGBA', (out_width, height), (0, 0, 0, 0))
        mask = dw.rounded_mask((out_width, height), int(out_width * 0.03))
        body = dw.linear_gradient((out_width, height), _stops(stock), (0, 0),
                                  (out_width, height))
        image.paste(body, (0, 0), mask)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle([2, 2, out_width - 3, height - 3],
                               radius=int(out_width * 0.03),
                               outline=card_image.RING_LIGHT, width=2)

        y = pad
        for line in title_lines:
            draw_ui_text(draw, (pad, y), line, title_size, card_image.INK, 'la')
            y += title_lh
        y += 8
        if body_wrapped:
            draw.line([pad, y, out_width - pad, y], fill=(0, 0, 0, 46), width=2)
            y += 8
            for line in body_wrapped:
                draw_ui_text(draw, (pad, y), line, body_size, card_image.INK, 'la')
                y += body_lh
        if footer_lines:
            y += 6
            for line in footer_lines:
                draw_ui_text(draw, (pad, y), line, foot_size, card_image.BRONZE, 'la')
                y += foot_lh
        return _png_bytes(image)

    return _cached(key, build)


_TILE_LIMIT = 24


def render_tiles_png(title: str, tiles, *, width: int | None = None, cols: int = 3,
                     footer: str | None = None) -> bytes:
    """把若干"小卡"排成网格图（图鉴、市场货架、抽卡结果都用它）。

    ``tiles`` 每项是 dict：``{'person': 卡数据|None, 'title': 主标题, 'sub': 副标题,
    'note': 右下角角标, 'tier': 稀有度索引}``。
    """
    out_width = _clamp_width(width, int(settings()['card_width']))
    tile_list = [dict(item) for item in list(tiles or [])[:_TILE_LIMIT]]
    cols = max(1, min(6, int(cols or 3)))
    key = (f'tiles:{out_width}:{cols}:{title}:{footer or ""}:'
           + '|'.join(f"{t.get('title', '')}~{t.get('sub', '')}~{t.get('tier', 0)}"
                      f"~{t.get('note', '')}"
                      f"~{(t.get('person') or {}).get('id', '')}"
                      f"~{(t.get('person') or {}).get('age', '')}" for t in tile_list))

    def build() -> bytes:
        pad = int(out_width * 0.04)
        gap = int(out_width * 0.018)
        tile_w = int((out_width - pad * 2 - gap * (cols - 1)) / cols)
        scene_h = int(tile_w * 0.52)
        title_size = max(20, int(out_width * 0.042))
        name_size = max(12, int(tile_w * 0.11))
        sub_size = max(10, int(tile_w * 0.086))
        foot_size = max(11, int(out_width * 0.024))
        text_h = int(name_size * 1.6 + sub_size * 1.7) + 12
        tile_h = scene_h + text_h
        rows = max(1, (len(tile_list) + cols - 1) // cols)
        header = int(title_size * 2.2)
        footer_h = int(foot_size * 2.0) if footer else 0
        height = header + rows * tile_h + (rows - 1) * gap + footer_h + pad

        image = Image.new('RGBA', (out_width, height), (0xF6, 0xF3, 0xEC, 0xFF))
        draw = ImageDraw.Draw(image)
        draw_ui_text(draw, (pad, int(title_size * 0.5)), title, title_size, '#221b25', 'la')

        for index, tile in enumerate(tile_list):
            row, col = divmod(index, cols)
            x = pad + col * (tile_w + gap)
            y = header + row * (tile_h + gap)
            tier = int(tile.get('tier') or 0)
            stock = card_image.STOCK[tier % len(card_image.STOCK)][0]
            mask = dw.rounded_mask((tile_w, tile_h), max(6, int(tile_w * 0.05)))
            body = dw.linear_gradient((tile_w, tile_h), _stops(stock), (x, y),
                                      (x + tile_w, y + tile_h))
            image.paste(body, (x, y), mask)
            person = tile.get('person')
            art_box = (x + 4, y + 4, x + tile_w - 4, y + scene_h - 4)
            if person:
                try:
                    art = Image.frombytes('RGBA', (px_scene.PX_W, px_scene.PX_H),
                                          bytes(scene_of(person)))
                    art = art.resize((max(1, art_box[2] - art_box[0]),
                                      max(1, art_box[3] - art_box[1])), Image.NEAREST)
                    art_mask = dw.rounded_mask(art.size, max(4, int(tile_w * 0.03)))
                    image.paste(art, (art_box[0], art_box[1]), art_mask)
                except Exception as error:  # 单张小图画不出来不该毁掉整张网格
                    runtime.log.warning(f'缩略图渲染失败: {error}')
            else:
                # 没有像素头像的格子（卡包 / 市场货架）：画一块同色系渐变当封面
                cover_mask = dw.rounded_mask((art_box[2] - art_box[0], art_box[3] - art_box[1]),
                                            max(4, int(tile_w * 0.03)))
                cover = dw.linear_gradient((art_box[2] - art_box[0], art_box[3] - art_box[1]),
                                          _stops([dw.mix(stock[0], '#000000', 0.35),
                                                  dw.mix(stock[-1], '#221b25', 0.18)]),
                                          (art_box[0], art_box[1]),
                                          (art_box[2], art_box[3]))
                image.paste(cover, (art_box[0], art_box[1]), cover_mask)
                label = str(tile.get('artLabel') or '')
                if label:
                    fonts.draw_text(draw, ((art_box[0] + art_box[2]) / 2,
                                           (art_box[1] + art_box[3]) / 2 - name_size * 0.6),
                                    label[:6], fonts.font(max(12, int(tile_w * 0.12)), 'bold'),
                                    (0x22, 0x1b, 0x25, 225), 'ma')
            ty = y + scene_h + 8
            draw_ui_text(draw, (x + 8, ty), str(tile.get('title', ''))[:16], name_size,
                         card_image.INK, 'la')
            sub = str(tile.get('sub', ''))
            if sub:
                draw_ui_text(draw, (x + 8, ty + int(name_size * 1.6)), sub[:22], sub_size,
                             (70, 58, 68), 'la')
            note = tile.get('note')
            if note:
                # 收藏序号放在卡片右下角，与卡面保持一致
                draw_ui_text(draw, (x + tile_w - 8, y + tile_h - sub_size * 1.9),
                             str(note)[:10], sub_size, card_image.BRONZE, 'ra')
        if footer:
            draw_ui_text(draw, (pad, height - footer_h * 0.75), footer, foot_size,
                         '#cfc4b2', 'la')
        return _png_bytes(image)

    return _cached(key, build)



def render_binder_png(entries, *, width: int | None = None, cols: int = 4,
                      title: str = '我的图鉴', footer: str | None = None) -> bytes:
    """图鉴网格：``entries`` 为 ``[{'person': ..., 'collectIndex': n}]`` 或 person 列表。

    已收藏的卡在右下角角标前加一个 ``◆``（提示图字体没有 ♥/★ 字形，会被清理掉）。
    """
    tiles = []
    for index, entry in enumerate(entries or []):
        person = entry.get('person') if isinstance(entry, dict) and 'person' in entry else entry
        if not isinstance(person, dict):
            continue
        collect_index = entry.get('collectIndex') if isinstance(entry, dict) else None
        if collect_index is None:
            collect_index = person.get('collectIndex')
        tier = int(person.get('tier') or 0)
        note = f"#{collect_index}" if collect_index else ''
        if person.get('favorite'):
            note = f'◆{note}'
        tiles.append({
            'person': person,
            'title': person.get('name') or '',
            'sub': f"{card_image.RARITY_KEYS[tier]} · {person.get('score', 0)}",
            'note': note,
            'tier': tier,
        })
    return render_tiles_png(title, tiles, width=width, cols=cols, footer=footer)


def render_market_png(offers, *, width: int | None = None, title: str = '市场货架',
                      footer: str | None = None) -> bytes:
    """市场货架网格：``offers`` 为 ``[{'index': i, 'name': str, 'note': str, 'tier': n}]``。"""
    tiles = []
    for offer in offers or []:
        tile = dict(offer or {})
        tile.setdefault('title', str(tile.get('name') or '卡包'))
        tile.setdefault('sub', '')
        tiles.append(tile)
    return render_tiles_png(title, tiles, width=width, cols=3, footer=footer)


def prewarm(width: int | None = None) -> dict:
    """暖机：编译字体、跑一张卡（``on_load`` 用，避免第一条指令等太久）。"""
    started = time.time()
    try:
        from ..game import identity

        person = identity.load_person(f'{_warm_id()}:120')
        payload = render_card_png(person, width, use_cache=True)
        return {'ok': True, 'bytes': len(payload), 'ms': int((time.time() - started) * 1000)}
    except Exception as error:
        runtime.log.warning(f'渲染暖机失败: {error}')
        return {'ok': False, 'error': str(error), 'ms': int((time.time() - started) * 1000)}


def _warm_id() -> int:
    """暖机用的固定人物编号（取第 1 位名人，保证稳定）。"""
    try:
        return int(game_data.HISTORICAL_ROWS[0][0])
    except Exception:
        return 17252811549
