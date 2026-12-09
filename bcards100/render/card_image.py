"""卡牌面板：原版游戏内 `.card`（HTML/CSS）的 Pillow 复刻。

原版排版以卡片宽度 340px 为设计基准（`--ch` 最大 680px 高、aspect-ratio 1/2），
CSS 里的 `cqi`（1cqi = 1% 卡宽）与 `clamp()` 在这里统一按 `K = 宽度/340` 放大，
这样在任何输出尺寸下比例都与原版一致。

结构（对应 `.card-inner`）：
    稀有度卡纸底 → 像素头像窗（49cqi 高）→ 纸质记录区
        → 名字行（稀有度徽标 / 名字 / 分数）→ 出生与年代 → 三段寿命 → 寿命进度条
        → 此刻的愿望 → 六维雷达 → 天赋标签
"""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter

from . import draw as dw
from .fonts import draw_text, font, measure

try:  # 包内导入（插件运行时）
    from ..game.data import ABILITIES, RARITIES
except ImportError:  # 单独调试（把插件目录放进 sys.path）
    from game.data import ABILITIES, RARITIES

ABILITY_NAMES = [a['name'] for a in ABILITIES]

BASE_W = 340          # 原版卡片在页面上的实际宽度（px）
DEFAULT_W = 900       # 输出分辨率（= 2.65 倍放大）

RARITY_KEYS = ['N', 'R', 'SR', 'SSR', 'UR']

# 原版 CSS：.rarity-frame.X 的 --slab（卡纸底色）
STOCK = [
    (['#e4dccb', '#cfc5b0'], ['#d8cfbd', '#b9ae98']),
    (['#4b82dc', '#2a56a8'], ['#3f73c9', '#234a94']),
    (['#8d62e0', '#5631a6'], ['#7d52d0', '#4d2c96']),
    (['#a8720e', '#f3cf68', '#fff3c2', '#d99f2a', '#f7dc86', '#a8720e'], ['#e0ab3a', '#a9740f']),
    (['#ff5fa2', '#ffb74d', '#ffe76a', '#5fe3b0', '#56a8ff', '#b07bff', '#ff5fa2'], ['#c9a6ff', '#7b5ad0']),
]

# .rarity.X 的 --chip / --chip-ink / --rd
CHIP = [
    (['#e4dccd'], '#6a6256', '#8d8678'),
    (['#1d4590', '#3f78d6', '#1d4590'], '#eef6ff', '#2f62b8'),
    (['#4f2796', '#8d5fe0', '#4f2796'], '#f8efff', '#6b3fc0'),
    (['#a86c0d', '#f3cf68', '#a86c0d'], '#3a2500', '#b77a12'),
    (['#ffb3d1', '#ffe7a3', '#a8f0d2', '#a9c8ff', '#dcb2ff'], '#2b1c40', '#8a63d2'),
]

INK = '#221b25'
MUTED = (34, 27, 37, 166)
BRONZE = '#96672c'          # 原版 --bronze
FAVORITE_INK = (214, 61, 96, 235)  # 收藏夹 ♥ 的暖红色
WISH_INK = '#3c3140'      # 原版 .wish 正文色
TRACK = (34, 27, 37, 31)  # 原版 .life-line 轨道 #221b251f
PAPER = ['#fbf6ea', '#f1e7d3']
PAPER_UR = ['#ffe3ef', '#fff3d9']
RING_DARK = '#1c161f'
RING_LIGHT = (255, 255, 255, 140)
PORTRAIT_BG = '#2a2740'

RADAR_DIRECTIONS = [(0, -1), (math.sqrt(3) / 2, -0.5), (math.sqrt(3) / 2, 0.5),
                    (0, 1), (-math.sqrt(3) / 2, 0.5), (-math.sqrt(3) / 2, -0.5)]
RADAR_LABELS = [(50, 5.5), (87, 31), (87, 69), (50, 94.5), (13, 69), (13, 31)]
RADAR_ATTRIBUTE_ORDER = [0, 1, 2, 3, 5, 4]


def _clamp(value, low, high):
    if low is not None and value < low:
        return low
    if high is not None and value > high:
        return high
    return value


def _grad(img: Image.Image, box, colors, angle_deg: float = 160.0):
    """在 box 区域内按 CSS 角度填充线性渐变。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    theta = math.radians(angle_deg)
    dx, dy = math.sin(theta), -math.cos(theta)
    stops = [(i / (len(colors) - 1), c) for i, c in enumerate(colors)] if len(colors) > 1 \
        else [(0.0, colors[0]), (1.0, colors[0])]
    cx, cy = w / 2, h / 2
    length = abs(dx) * w + abs(dy) * h
    start = (cx - dx * length / 2, cy - dy * length / 2)
    end = (cx + dx * length / 2, cy + dy * length / 2)
    layer = dw.linear_gradient((w, h), stops, start=start, end=end)
    img.paste(layer, (x0, y0), layer)


def _rounded(img_bg: Image.Image, box, radius: int, fill=None, gradient=None,
             angle: float = 160.0):
    """画一个圆角块（纯色或渐变）。"""
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    mask = dw.rounded_mask((w, h), radius)
    if gradient:
        patch = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        _grad(patch, (0, 0, w, h), gradient, angle)
        img_bg.paste(patch, (x0, y0), mask)
    elif fill:
        patch = Image.new('RGBA', (w, h), fill if isinstance(fill, tuple) else dw.hex_rgb(fill) + (255,))
        img_bg.paste(patch, (x0, y0), mask)


def _ring(draw: ImageDraw.ImageDraw, box, radius: int, width: int, color):
    x0, y0, x1, y1 = [int(v) for v in box]
    draw.rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=radius, outline=color, width=max(1, int(width)))


def _outline_rings(img, box, radius, k):
    """原版头像/纸卡的双层描边：内层深色 + 外层半透明白。"""
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    w1, w2 = max(1, round(0.7 * k)), max(1, round(1.25 * k))
    expand = w1 + w2
    x0, y0, x1, y1 = box
    _ring(d, (x0 - expand, y0 - expand, x1 + expand, y1 + expand), radius + expand, w2, RING_LIGHT)
    _ring(d, (x0 - w1, y0 - w1, x1 + w1, y1 + w1), radius + w1, w1, dw.hex_rgb(RING_DARK) + (255,))
    img.alpha_composite(layer)


def _text(img, xy, text, size, fill, anchor='la', weight='bold', tracking=0.0,
          valign='baseline'):
    draw_text(ImageDraw.Draw(img), xy, text, font(size, weight), fill, anchor, tracking,
              valign=valign)


def _run_width(parts) -> float:
    return sum(measure(font(size, 'bold'), text) + gap for text, size, gap in parts)


def _draw_run(img, cx: float, y: float, parts):
    """若干 (文本, 字号, 与下一段间距) 居中排在同一基线上。"""
    x = cx - _run_width(parts) / 2
    for text, size, gap in parts:
        _text(img, (x, y), text, size, INK)
        x += measure(font(size, 'bold'), text) + gap


def _format_age(months: int) -> tuple[str, str]:
    """返回 (加粗数字, 单位文本)。"""
    if months < 12:
        return str(months), '个月'
    years, rest = months // 12, months % 12
    return str(years), '岁' + (f'{rest}个月' if rest else '')


def _format_remaining(months: int) -> tuple[str, str]:
    if months < 12:
        return str(months), '个月'
    return str(months // 12), '年' + (f'{months % 12}个月' if months % 12 else '')


def _calendar(year: int) -> str:
    return f'公元前{1 - year}年' if year < 1 else f'公元{year}年'


def _birth_label(person: dict) -> str:
    hist = person.get('historical')
    if not hist:
        return _calendar(person['birth'])
    detail = hist.get('birthDetail')
    if not detail:
        return _calendar(person['birth'])
    day = hist.get('birthDay')
    return _calendar(person['birth']) + f'{detail}月' + (f'{day}日' if day else '')


def _lifespan_tier(months) -> int:
    if months is None:
        return 0
    return len([y for y in (94, 115, 120, 122) if months >= y * 12])


def _chip(img, xy, key: str, tier: int, size: int):
    """稀有度小徽标（原版 .rarity）。"""
    colors, ink, _rd = CHIP[tier]
    widths = measure(font(size, 'bold'), key, 0.08 * size)
    pad_x, pad_y = int(0.5 * size), int(0.22 * size)
    box = (xy[0], xy[1], xy[0] + widths + pad_x * 2, xy[1] + size * 1.15 + pad_y * 2)
    _rounded(img, box, int(0.32 * size), gradient=colors, angle=120)
    _text(img, (box[0] + pad_x, box[1] + pad_y - size * 0.08), key, size, ink)
    return box[2] - box[0], size * 1.15 + pad_y * 2


def _radar(img, box, attributes, k: float):
    """六维雷达（原版 radarMarkup 的坐标公式）。"""
    x0, y0, x1, y1 = box
    w = x1 - x0
    scale = w / 240.0
    cx, cy = x0 + w / 2, y0 + (y1 - y0) / 2
    axes = [attributes[i] for i in RADAR_ATTRIBUTE_ORDER]
    peak = max(a['score'] for a in axes)
    full = 45 if peak > 100 else 58

    def reach(score):
        if score <= 100:
            return full * max(0, score) / 100
        return full + (58 - full) * min(1, (score - 100) / 80)

    def point(axis, score):
        dx, dy = RADAR_DIRECTIONS[axis]
        r = reach(score)
        return cx + dx * r * scale, cy + dy * r * scale

    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    grid_color = (34, 27, 37, 33)
    for value in (25, 50, 75, 100):
        d.polygon([point(i, value) for i in range(6)], outline=grid_color, width=max(1, round(k)))
    for i in range(6):
        d.line([(cx, cy), point(i, max(100, axes[i]['score']))], fill=grid_color, width=max(1, round(k)))
    shape = [point(i, axes[i]['score']) for i in range(6)]
    d.polygon(shape, fill=(150, 103, 44, 38), outline=(125, 82, 32, 255))
    img.alpha_composite(layer)

    # 顶点圆点
    draw = ImageDraw.Draw(img)
    for i, attr in enumerate(axes):
        px, py = point(i, attr['score'])
        r = (3.4 if attr['tier'] else 2.4) * scale * k / 2.2
        fill = CHIP[attr['tier']][2]
        draw.ellipse([px - r, py - r, px + r, py + r], fill=fill, outline='#fffdf6',
                     width=max(1, round(k * 0.6)))

    # 标签：属性名在上、分数（稀有度色）在下，整体居中（原版 .radar-label 纵向排列）
    label_size = max(1, int(_clamp(3.7 * 3.4 * k, 8.5 * k, 11 * k)))  # 1cqi = 3.4k
    num_size = int(label_size * 1.28)        # 原版 .radar-label b{font-size:1.28em}
    for i, attr in enumerate(axes):
        lx = x0 + (x1 - x0) * RADAR_LABELS[i][0] / 100
        ly = y0 + (y1 - y0) * RADAR_LABELS[i][1] / 100
        name = attr['name']
        score_text = str(attr['score'])
        rd = CHIP[attr['tier']][2]
        name_h = label_size * 1.15
        total_h = name_h + num_size * 1.15
        ny = ly - total_h / 2
        _text(img, (lx, ny), name, label_size, MUTED, anchor='ma', tracking=0.08 * label_size)
        badge_w = 0
        if attr['tier']:
            badge_w = measure(font(int(num_size * 0.7), 'bold'), RARITY_KEYS[attr['tier']]) \
                + num_size * 0.42
        score_w = measure(font(num_size, 'bold'), score_text)
        gap_b = num_size * 0.22 if attr['tier'] else 0
        sx = lx - (score_w + gap_b + badge_w) / 2
        _text(img, (sx, ny + name_h), score_text, num_size, rd)
        if attr['tier']:
            colors, ink, _ = CHIP[attr['tier']]
            bx = sx + score_w + gap_b
            badge_h = num_size * 0.86
            badge_top = ny + name_h + num_size * 0.28
            _rounded(img, (bx, badge_top, bx + badge_w, badge_top + badge_h),
                     int(num_size * 0.24), gradient=colors, angle=120)
            badge_ink = _ink(RARITY_KEYS[attr['tier']], int(num_size * 0.7), ink)
            img.alpha_composite(badge_ink,
                                (int(bx + (badge_w - badge_ink.width) / 2),
                                 int(badge_top + (badge_h - badge_ink.height) / 2)))


def render(person: dict, scene_pixels: bytes, width: int = DEFAULT_W,
           show_collect_index: bool = True, show_level: bool = False,
           favorite: bool = False) -> Image.Image:
    """渲染一张卡牌面板。`scene_pixels` 为 84×44 RGBA 字节串。

    ``favorite=True`` 时在右下角的收藏序号旁画一个 ♥（收藏夹标记）；
    ``person['pastLife']`` 有值时在底部左侧画一行「前世:xxx」。
    """
    w = width
    h = w * 2
    k = w / BASE_W                     # 相对设计基准的放大倍数
    cqi = w / 100.0                    # 1cqi 对应的像素

    tier = int(person.get('tier', 0))
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    # 卡纸底
    _rounded(img, (0, 0, w, h), int(13 * k), gradient=STOCK[tier][0], angle=160 if tier < 3 else 115)

    # 头像窗
    px0, py0 = 4 * cqi, 4 * cqi
    px1, py1 = w - 4 * cqi, py0 + 49 * cqi
    radius = int(2.4 * cqi)
    _rounded(img, (px0, py0, px1, py1), radius, gradient=None, fill=PORTRAIT_BG)
    art = Image.frombytes('RGBA', (84, 44), bytes(scene_pixels))
    art = art.resize((max(1, int(px1 - px0)), max(1, int(py1 - py0))), Image.NEAREST)
    mask = dw.rounded_mask(art.size, radius)
    img.paste(art, (int(px0), int(py0)), mask)
    # 顶部内阴影 + 斜向高光
    shade = Image.new('RGBA', img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    sd.rectangle([px0, py0, px1, py0 + (py1 - py0) * 0.22], fill=(0, 0, 0, 46))
    img.alpha_composite(shade.filter(ImageFilter.GaussianBlur(6 * k)))
    # 头像窗底部铭牌（原版 .portrait-meta 是左右两栏）
    # 左：卡牌编号 = 人物编号(11位，沿用原版) + 年龄码(4位月龄)，唯一标识「某人某月龄」
    # 右：稀有度名次（N 用「超越 x%」，R 以上用原版「前 N 分之一」）
    serial = f"NO. {card_serial(person)}"
    serial_size = int(_clamp(2.8 * cqi, 6.5 * k, 9 * k))
    meta_y = py1 - 4.6 * cqi   # 原版 .portrait-meta 底部 2.8cqi，这里上移一点更透气
    dw.shadow_text(img, (px0 + 3.6 * cqi, meta_y), serial, serial_size, '#ffffff',
                   anchor='la', blur=3 * k, offset=(0, 1 * k), tracking=0.12 * serial_size)
    rank_text = card_rank_label(person)
    dw.shadow_text(img, (px1 - 3.6 * cqi, meta_y), rank_text, serial_size, '#ffffff',
                   anchor='ra', blur=3 * k, offset=(0, 1 * k))
    _outline_rings(img, (px0, py0, px1, py1), radius, k)

    # 纸质记录区
    rx0, ry0 = 4 * cqi, py1 + 3.2 * cqi
    rx1, ry1 = w - 4 * cqi, h - 4 * cqi
    record_radius = int(2.4 * cqi)
    _rounded(img, (rx0, ry0, rx1, ry1), record_radius,
             gradient=PAPER_UR if tier == 4 else PAPER, angle=180)
    # 内阴影（纸张压印感）
    inner = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ImageDraw.Draw(inner).rounded_rectangle([rx0, ry0, rx1, ry1], radius=record_radius,
                                            outline=(122, 90, 42, 38), width=max(2, int(3 * k)))
    img.alpha_composite(inner.filter(ImageFilter.GaussianBlur(3 * k)))
    _outline_rings(img, (rx0, ry0, rx1, ry1), record_radius, k)

    # ---- 内容（排版：统一的间距尺度 + 共享基线 + 自适应字号）----
    cx0 = rx0 + 4 * cqi
    cw = (rx1 - 4 * cqi) - cx0
    cx1 = cx0 + cw
    cy = ry0 + 3.2 * cqi

    # 字号（原版 clamp 档位，按设计基准 340px 等比放大）
    name_size = int(_clamp(8.6 * cqi, 18 * k, 28 * k))
    grade_size = int(_clamp(6.4 * cqi, 14 * k, 21 * k))
    small_size = int(_clamp(3.3 * cqi, 8 * k, 10 * k))
    body_size = int(_clamp(4.15 * cqi, 9.5 * k, 13 * k))
    origin_size = int(_clamp(3.95 * cqi, 9.5 * k, 11.5 * k))
    wish_size = int(_clamp(4.2 * cqi, 10 * k, 12 * k))
    tag_size = int(_clamp(4.0 * cqi, 9.5 * k, 12 * k))

    # 间距尺度（cqi）：XS 0.8 / S 1.2 / M 2.0 / L 3.0
    gap_xs, gap_s, gap_m, gap_l = 0.8 * cqi, 1.2 * cqi, 2.0 * cqi, 3.0 * cqi

    def baseline(size: int) -> float:
        """文字视觉中线对应的基线偏移（用于让不同字号对齐到同一中线）。"""
        fonts = font(size, 'bold')
        ascent, descent = fonts.cjk.getmetrics()
        return (ascent + descent) / 2 - descent

    # ---------- 名字行：稀有度徽标 / 名字 / 分数（统一用墨迹图层居中，绝不重叠）----------
    grade = RARITY_KEYS[tier]
    score_text = str(person['score'])
    name = person['name']

    name_layer = _ink(name, name_size, INK)
    score_layer = _ink(score_text, name_size, INK)
    chip_h = int(grade_size * 1.15) + 2 * int(0.22 * grade_size)
    row_h = max(chip_h, name_layer.height, score_layer.height)
    row_top = cy

    chip_y = row_top + (row_h - chip_h) / 2
    chip_w, _ = _chip(img, (cx0, chip_y), grade, tier, grade_size)

    name_x = cx0 + chip_w + 2.2 * cqi
    name_max = cx1 - score_layer.width - 2.4 * cqi - name_x
    if name_layer.width > name_max > 0:
        name_layer = name_layer.resize((max(1, int(name_max)), name_layer.height), Image.LANCZOS)
    img.alpha_composite(name_layer, (int(name_x), int(row_top + (row_h - name_layer.height) / 2)))

    score_x = int(cx1 - score_layer.width)
    img.alpha_composite(score_layer, (score_x, int(row_top + (row_h - score_layer.height) / 2)))

    # 分数下方的点线：居中在数字正下方
    dash_y = row_top + (row_h - score_layer.height) / 2 + score_layer.height + 0.3 * cqi
    span = score_layer.width * 0.86
    dash = max(2.0, 0.26 * name_size)
    x = score_x + (score_layer.width - span) / 2
    while x < score_x + (score_layer.width + span) / 2:
        ImageDraw.Draw(img).line([(x, dash_y), (x + min(dash, score_x + score_layer.width - x), dash_y)],
                                 fill=(34, 27, 37, 90), width=max(1, int(1.5 * k)))
        x += dash * 2.2

    cy = row_top + row_h + gap_m + 0.2 * cqi

    # ---------- 出生与年代：两行，行距收紧，用同一个分隔符 ----------
    nation = person.get('nation') or ''
    role = person.get('role') or ''
    line1 = f"{_birth_label(person)}出生"
    if nation:
        line1 += f" · {nation}"
    if person.get('era'):
        line1 += f" · {person['era']}"
    line2 = f"{_calendar(person['year'])} · {'女' if person.get('female') else '男'}"
    if role:
        line2 += f" · {role}"
    origin_lh = origin_size * 1.42
    cxc = cx0 + cw / 2
    _text(img, (cxc, cy), line1, origin_size, MUTED, anchor='ma', tracking=0.01 * origin_size)
    _text(img, (cxc, cy + origin_lh), line2, origin_size, MUTED, anchor='ma',
          tracking=0.01 * origin_size)
    cy += origin_lh * 2 + gap_s

    # ---------- 三段寿命 ----------
    life_known = person.get('life') is not None
    life_tier = _lifespan_tier(person.get('life'))
    cols = ['抽到时', '还能活', '一生寿命']
    values = [
        _format_age(person['age']),
        _format_remaining(person['remaining']) if life_known else ('—', ''),
        _format_age(person['life']) if life_known else ('未详', ''),
    ]
    col_w = cw / 3
    line = ImageDraw.Draw(img)
    hairline = (34, 27, 37, 42)
    line.line([(cx0, cy), (cx1, cy)], fill=hairline, width=max(1, int(k)))
    ty = cy + 1.5 * cqi
    num_size = int(body_size * 1.2)      # 原版 .life dd strong{font-size:1.2em}
    unit_size = int(body_size * 0.9)
    for i, (label, (num, unit)) in enumerate(zip(cols, values)):
        cell = cx0 + col_w * i + col_w / 2
        _text(img, (cell, ty), label, small_size, MUTED, anchor='ma',
              tracking=0.14 * small_size)
        parts = [(num, num_size, 0.1 * body_size)]
        if unit:
            parts.append((unit, unit_size, 0))
        _draw_run(img, cell, ty + small_size * 2.05, parts)
        if i == 2 and life_tier:
            label_w = measure(font(small_size, 'bold'), label, 0.14 * small_size)
            badge_w = measure(font(int(small_size * 0.92), 'bold'), RARITY_KEYS[life_tier])
            pad = small_size * 0.34
            bx2 = cell + label_w / 2 + small_size * 0.5
            box = (bx2, ty - small_size * 0.16, bx2 + badge_w + pad * 2,
                   ty + small_size * 1.0)
            _rounded(img, box, int(small_size * 0.3), gradient=CHIP[life_tier][0], angle=120)
            _text(img, (bx2 + pad, ty - small_size * 0.06), RARITY_KEYS[life_tier],
                  int(small_size * 0.92), CHIP[life_tier][1])
    cy = ty + small_size * 2.05 + num_size * 1.3
    line.line([(cx0, cy), (cx1, cy)], fill=hairline, width=max(1, int(k)))
    cy += gap_s

    # ---------- 寿命进度条：原版 .life-line（轨道 + 90deg 渐变 + 右端白点）----------
    if life_known and person.get('life'):
        bar_h = max(2, int(3 * k))
        cy += 0.4 * cqi
        line.rounded_rectangle([cx0, cy, cx1, cy + bar_h], radius=bar_h // 2, fill=TRACK)
        ratio = min(1.0, max(0.0, person['age'] / person['life']))
        if ratio > 0:
            fill_w = max(bar_h, cw * ratio)
            rd = CHIP[tier][2]
            grad = dw.linear_gradient((int(fill_w), bar_h), [(0.0, '#221b25'), (1.0, rd)],
                                      start=(0, 0), end=(fill_w, 0))
            img.paste(grad, (int(cx0), int(cy)), dw.rounded_mask((int(fill_w), bar_h), bar_h // 2))
            knob = max(2, int(3.5 * k))
            kx = int(cx0 + fill_w)
            line.ellipse([kx - knob, cy + bar_h / 2 - knob, kx + knob, cy + bar_h / 2 + knob],
                         fill='#ffffff', outline=rd, width=max(1, int(2 * k)))
        cy += bar_h + gap_s

    # ---------- 此刻的愿望（原版 .wish 配色：标签青铜色 + 正文 #3c3140，整体居中）----------
    if person.get('wish'):
        cy += 1.0 * cqi
        label_size = int(wish_size * 0.8)
        _text(img, (cx0 + cw / 2, cy), '此时的愿望', label_size, dw.hex_rgb(BRONZE),
              anchor='ma', tracking=0.16 * label_size)
        cy += label_size * 1.9
        lines = _wrap(f"「{person['wish']}」", wish_size, cw * 0.96)
        shown = lines[:3]
        if len(lines) > 3:
            shown[-1] = shown[-1][:-1] + '…'
        lh = wish_size * 1.52
        for i, chunk in enumerate(shown):
            _text(img, (cx0 + cw / 2, cy + i * lh), chunk, wish_size, WISH_INK, anchor='ma')
        cy += lh * len(shown) + gap_s

    # ---------- 六维雷达 ----------
    cy += 0.8 * cqi
    radar_h = cw * 160 / 240
    _radar(img, (cx0, cy, cx1, cy + radar_h), person['attributes'], k)
    cy += radar_h + gap_m

    # ---------- 天赋（全部显示；放不下时逐级缩字号）----------
    _text(img, (cx0, cy), '天赋', small_size, MUTED, tracking=0.2 * small_size)

    cy += small_size * 2.1
    tags = person.get('tags') or []
    if not tags:
        _text(img, (cx0, cy), '无', int(body_size * 0.95), MUTED)
    else:
        # 底部留给「前世 / 收藏序号」那一行，标签不许压上去
        limit_bottom = ry1 - 3 * cqi - (small_size * 1.5 if person.get('pastLife') else 0)
        size = float(tag_size)
        rows = None
        while size > 6.0:
            rows = _layout_tags(tags, cx0, cy, cw, size, cqi)
            bottom = cy + rows[-1]['row'] * size * 2.1 + size * 1.75 if rows else cy
            if bottom <= limit_bottom:
                break
            size *= 0.93
        for item in rows:
            item['y'] = cy + item['row'] * size * 2.1
        _paint_tags(img, rows, size, cqi)
    # 底部一行：右边「♥ + 收藏序号」，左边「前世：xxx」（都不压既有信息）
    foot_size = max(1, int(small_size * 1.15))
    foot_y = ry1 - 3.4 * cqi
    collect_index = person.get('collectIndex')
    index_text = ''
    if show_collect_index and collect_index:
        try:
            index_text = f'#{int(collect_index):04d}'
        except (TypeError, ValueError):
            index_text = ''
    if favorite:
        index_text = f'♥{index_text}' if index_text else '♥'
    if index_text:
        _text(img, (rx1 - 4 * cqi, foot_y), index_text, foot_size,
              FAVORITE_INK if favorite else MUTED, anchor='ra',
              tracking=0.06 * small_size)
    past_life = person.get('pastLife')
    if past_life:
        left = rx0 + 4 * cqi
        tail = (measure(font(foot_size, 'bold'), index_text, 0.06 * small_size)
                + 2.6 * cqi) if index_text else 0
        room = max(0.0, (rx1 - 4 * cqi - tail) - left)
        label = f'前世:{past_life}'
        while label and measure(font(foot_size, 'bold'), label) > room:
            label = label[:-1]
        if label and label != f'前世:{past_life}':
            label = label[:-1] + '…' if len(label) > 1 else ''
        if label:
            _text(img, (left, foot_y), label, foot_size, BRONZE, anchor='la',
                  tracking=0.04 * foot_size)

    return img.convert('RGB')




def _tag_widths(tags, size: int):
    """每个天赋标签的 (字母块宽, 总宽)。"""
    letter_size = size * 0.78
    out = []
    for tag in tags:
        label = tag.get('name') if isinstance(tag, dict) else str(tag)
        tier = tag.get('tier', 0) if isinstance(tag, dict) else 0
        if label is None:
            label = ABILITY_NAMES[tag['i']]
        letter = RARITY_KEYS[tier]
        lw = measure(font(int(letter_size), 'bold'), letter) + letter_size * 0.75
        nw = measure(font(int(size), 'bold'), label) + size * 1.1
        out.append((lw, lw + nw, label, tier, letter))
    return out


def _layout_tags(tags, x0, y0, width, size, cqi):
    """把全部标签按行排布，返回 [{x, row, lw, total, label, tier, letter}]。"""
    rows, x, row = [], x0, 0
    for lw, total, label, tier, letter in _tag_widths(tags, size):
        if x > x0 and x + total > x0 + width:
            row += 1
            x = x0
        rows.append({'x': x, 'row': row, 'lw': lw, 'total': total,
                     'label': label, 'tier': tier, 'letter': letter})
        x += total + 1.4 * cqi
    return rows


def _paint_tags(img, rows, size, cqi):
    letter_size = int(size * 0.78)
    for item in rows:
        x = item['x']
        y = item['y']
        tag_tier = item['tier']
        chip_h = size * 1.75
        _rounded(img, (x, y, x + item['total'], y + chip_h), int(4 * cqi / 3.4),
                 fill=(255, 255, 255, 140))
        _rounded(img, (x, y, x + item['lw'], y + chip_h), int(4 * cqi / 3.4),
                 gradient=CHIP[tag_tier][0], angle=110)
        # 字母块与名字都按「墨迹高度居中」，不再用固定偏移
        letter_layer = _ink(item['letter'], letter_size, CHIP[tag_tier][1])
        img.alpha_composite(letter_layer, (int(x + (item['lw'] - letter_layer.width) / 2),
                                           int(y + (chip_h - letter_layer.height) / 2)))
        label_layer = _ink(item['label'], int(size), INK)
        img.alpha_composite(label_layer, (int(x + item['lw'] + size * 0.5),
                                         int(y + (chip_h - label_layer.height) / 2)))


def card_serial(person: dict) -> str:
    """卡牌编号：`人物编号-月龄码`，例如 0017252811549-0329。

    前 13 位是人物编号（左补 0 到 13 位；图鉴 / 后台 / 消息 / 卡面共用同一份格式），
    后 4 位是月龄，因此「同一个人不同年龄」的两张卡编号不同 —— 与存档键 `id:age` 一一对应。
    """
    return f"{int(person['id']):013d}-{int(person['age']):04d}"


def card_rank_label(person: dict) -> str:
    """头像窗右下的名次文字：N 用「超越 x%」，R 及以上用原版的「前…分之一」。"""
    tier = int(person.get('tier', 0))
    if tier > 0:
        return RARITIES[tier].get('short') or ''
    return f"超越 {int(person.get('score', 0))}%"


def card_uid(person: dict) -> str:
    """存档/分享用的 uid，等于原版 personKey。"""
    return f"{int(person['id'])}:{int(person['age'])}"



def _wrap(text: str, size: int, max_width: float) -> list[str]:
    """按像素宽度贪心折行（中英混排都按字符累加）。"""
    fonts = font(size, 'bold')
    lines, current = [], ''
    for ch in text:
        candidate = current + ch
        if current and measure(fonts, candidate) > max_width:
            lines.append(current)
            current = ch
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _ink(text: str, size: int, fill):
    """把文本渲染为透明图层并裁到墨迹范围。"""
    fonts = font(size, 'bold')
    layer = Image.new('RGBA', (int(measure(fonts, text)) + 4, int(size * 1.8) + 4), (0, 0, 0, 0))
    draw_text(ImageDraw.Draw(layer), (2, 2), text, fonts, fill, 'la')
    bbox = layer.getbbox()
    return layer.crop(bbox) if bbox else layer
