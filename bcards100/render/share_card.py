"""分享卡：原版 `giftPicture()` 的 1:1 移植（600×800，Pillow 版）。

原版结构（`game_original.js` 约 11801 行）：
    稀有度渐变底 → 斜纹高光 → 上下深色边 → 像素头像（84×44 放大 6 倍）
    → 名字（40px 800，超出 500px 横向压缩）→ 「稀有度 · 分数」（30px 900）
    → 12×12 位码水印 → 礼物码文本
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter

from . import draw as dw
from .fonts import draw_text, font, measure

GIFT_W, GIFT_H = 600, 800
MARK = {'x': 186, 'y': 470, 'cell': 19, 'n': 12}

# 稀有度配色：[底色亮, 底色暗, 深色（描边/文字）]
TINT = [
    ('#eef1f6', '#c7cfdc', '#5d6678'),
    ('#8cc4ff', '#2f6fe0', '#163f99'),
    ('#d2b0ff', '#7a3fe0', '#3f1a8f'),
    ('#ffe08a', '#f39a1c', '#9a4e05'),
    None,
]
RAINBOW = ['#ff4f8b', '#ffa02e', '#ffe03a', '#3ddc97', '#38a8ff', '#a35cff', '#ff4f8b']
RARITY_KEYS = ['N', 'R', 'SR', 'SSR', 'UR']


def _background(tier: int) -> Image.Image:
    tint = TINT[tier]
    if tint:
        return dw.linear_gradient((GIFT_W, GIFT_H),
                                  [(0.0, tint[0]), (1.0, tint[1])],
                                  start=(0, 0), end=(int(GIFT_W * 0.4), GIFT_H))
    stops = [(i / (len(RAINBOW) - 1), color) for i, color in enumerate(RAINBOW)]
    return dw.linear_gradient((GIFT_W, GIFT_H), stops, start=(0, 0), end=(GIFT_W, GIFT_H))


def _fit_horizontal(image: Image.Image, max_width: int) -> Image.Image:
    """模拟 Canvas2D fillText 的 maxWidth：超宽时横向压缩。"""
    if image.width <= max_width:
        return image
    return image.resize((max_width, image.height), Image.LANCZOS)


def _ink_layer(text: str, size: int, fill, weight: str = 'bold', tracking: float = 0.0):
    """把文本渲染到透明层并裁到实际墨迹范围，便于按视觉中心对齐（等价 textBaseline='middle'）。"""
    fonts = font(size, weight)
    width = int(measure(fonts, text, tracking)) + 12
    height = int(size * 2.2) + 12
    layer = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw_text(ImageDraw.Draw(layer), (6, int(size * 0.6) + 6), text, fonts, fill, 'la', tracking)
    bbox = layer.getbbox()
    return layer.crop(bbox) if bbox else layer


def _centered_text(base: Image.Image, y: int, text: str, size: int, fill,
                   weight: str = 'bold', max_width: int | None = None,
                   shadow: bool = False, tracking: float = 0.0):
    layer = _ink_layer(text, size, fill, weight, tracking)
    if max_width and layer.width > max_width:
        layer = layer.resize((max_width, max(1, round(layer.height * max_width / layer.width))),
                             Image.LANCZOS)
    x = int(GIFT_W / 2 - layer.width / 2)
    top = int(y - layer.height / 2)
    if shadow:
        halo = Image.new('RGBA', base.size, (0, 0, 0, 0))
        alpha = layer.split()[3]
        black = Image.new('RGBA', layer.size, (0, 0, 0, 110))
        halo.paste(black, (x, top + 2), alpha)
        halo = halo.filter(ImageFilter.GaussianBlur(6))
        base.alpha_composite(halo)
    base.alpha_composite(layer, (x, top))


def render(person: dict, scene_pixels: bytes, code: str | None = None,
           bits: list[int] | None = None) -> Image.Image:
    """画一张分享卡。

    person       : snapshot() 产出的卡数据（用到 name/tier/score）
    scene_pixels : 84×44 RGBA 的字节串（px_scene.paint 的输出）
    code / bits  : 礼物码与它的 125 位（可选，没有就留白）
    """
    tier = int(person.get('tier', 0))
    img = _background(tier).convert('RGBA')

    if tier > 0:
        alpha = 0.28 if tier == 4 else 0.18
        img.alpha_composite(dw.diagonal_bands((GIFT_W, GIFT_H), alpha, 120, 46, 260))

    dark = TINT[tier][2] if TINT[tier] else '#2a1450'
    light = tier > 0
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, GIFT_W, 14], fill=dark)
    draw.rectangle([0, GIFT_H - 14, GIFT_W, GIFT_H], fill=dark)

    # 像素头像：84×44 → 504×264（最近邻放大，和原版一样不做平滑）
    art = Image.frombytes('RGBA', (84, 44), bytes(scene_pixels))
    art = art.resize((504, 264), Image.NEAREST)
    draw.rectangle([40, 36, 40 + 520, 36 + 280], fill='#ffffff')
    img.alpha_composite(art, (48, 44))
    draw.rectangle([46, 42, 46 + 508, 42 + 268], outline=dark, width=4)

    text_color = '#ffffff' if light else '#231c3a'
    name = person.get('name', '')
    _centered_text(img, 358, name, 40, text_color, 'bold', max_width=500, shadow=light)
    score_line = f"{RARITY_KEYS[tier]} · {person.get('score', 0)}"
    _centered_text(img, 408, score_line, 30, text_color, 'bold', shadow=light)

    # 位码水印：白框 → 黑框 → 白底 → 12×12 黑白格
    cell, n = MARK['cell'], MARK['n']
    x, y = MARK['x'], MARK['y']
    size = cell * n
    draw.rectangle([x - cell * 2, y - cell * 2, x - cell * 2 + size + cell * 4,
                    y - cell * 2 + size + cell * 4], fill='#ffffff')
    draw.rectangle([x - cell, y - cell, x - cell + size + cell * 2, y - cell + size + cell * 2],
                   fill='#000000')
    draw.rectangle([x, y, x + size, y + size], fill='#ffffff')
    if bits:
        for i in range(n * n):
            bit = bits[i] if i < len(bits) else (i % 2)
            if bit:
                cx = x + (i % n) * cell
                cy = y + (i // n) * cell
                draw.rectangle([cx, cy, cx + cell - 1, cy + cell - 1], fill='#000000')

    if code:
        fonts = font(21, 'bold')
        draw_text(ImageDraw.Draw(img), (GIFT_W / 2, 748), code, fonts, text_color, 'ma',
                  tracking=1.0, valign='middle')
    return img.convert('RGB')
