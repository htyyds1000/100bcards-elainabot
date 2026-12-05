"""Pillow 绘图小工具：线性渐变、斜纹、圆角卡片、阴影文字。

原版用 Canvas2D 的 `createLinearGradient` / `addColorStop` / `globalAlpha` /
`shadowBlur`，这里给出等价实现，参数直接沿用原版数值。
"""

from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .fonts import draw_text, font, measure


def hex_rgb(value: str):
    value = value.lstrip('#')
    if len(value) == 3:
        value = ''.join(c * 2 for c in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rgba(value: str, alpha: float):
    r, g, b = hex_rgb(value)
    return (r, g, b, int(round(max(0.0, min(1.0, alpha)) * 255)))


def mix(a: str, b: str, t: float) -> str:
    """原版 pxMix / mixHex：逐通道线性插值（四舍五入同 JS Math.round）。"""
    x, y = hex_rgb(a), hex_rgb(b)
    out = [int(math.floor(v + (y[i] - v) * t + 0.5)) for i, v in enumerate(x)]
    return '#%02x%02x%02x' % tuple(max(0, min(255, v)) for v in out)


def shade(value: str, k: float) -> str:
    """原版 shade(hex,k)：k<0 变暗，k>0 变亮。"""
    r, g, b = hex_rgb(value)
    if k < 0:
        out = [int(round(v * (1 + k))) for v in (r, g, b)]
    else:
        out = [int(round(v + (255 - v) * k)) for v in (r, g, b)]
    return 'rgb(%d,%d,%d)' % tuple(max(0, min(255, v)) for v in out)


def _lerp(parsed, t):
    """在 stops 上做线性插值（parsed 为 [(位置, (r,g,b,a)), …]）。"""
    if t <= parsed[0][0]:
        return parsed[0][1]
    for i in range(1, len(parsed)):
        pos, color = parsed[i]
        if t <= pos:
            prev_pos, prev_color = parsed[i - 1]
            span = (pos - prev_pos) or 1e-9
            f = (t - prev_pos) / span
            return tuple(int(round(prev_color[j] + (color[j] - prev_color[j]) * f))
                         for j in range(4))
    return parsed[-1][1]


def linear_gradient(size, stops, start=(0, 0), end=None):
    """线性渐变图（stops 为 [(位置0..1, 颜色)]，颜色可为 '#rrggbb' 或 RGBA 元组）。

    有 numpy 时逐像素向量化；没有 numpy 时在 64×64 的小图上用纯 Python 采样再放大
    ——**不做递归**（早期版本在无 numpy 环境下会递归到 RecursionError）。
    """
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    if end is None:
        end = (w, 0)
    x0, y0 = start
    x1, y1 = end
    dx, dy = float(x1 - x0), float(y1 - y0)
    length_sq = dx * dx + dy * dy or 1.0
    parsed = []
    for pos, color in stops:
        rgb = color if isinstance(color, tuple) else hex_rgb(color)
        if len(rgb) == 3:
            rgb = (*rgb, 255)
        parsed.append((float(pos), tuple(int(v) for v in rgb)))
    try:
        import numpy as np
    except ImportError:
        sw, sh = max(2, min(64, w)), max(2, min(64, h))
        small = Image.new('RGBA', (sw, sh))
        pixels = small.load()
        for y in range(sh):
            sy = (y + 0.5) * h / sh
            for x in range(sw):
                sx = (x + 0.5) * w / sw
                t = ((sx - x0) * dx + (sy - y0) * dy) / length_sq
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                pixels[x, y] = _lerp(parsed, t)
        return small.resize((w, h), Image.BILINEAR)
    ys, xs = np.mgrid[0:h, 0:w]
    t = ((xs - x0) * dx + (ys - y0) * dy) / length_sq
    np.clip(t, 0.0, 1.0, out=t)
    positions = np.array([p for p, _ in parsed])
    colors = np.array([c for _, c in parsed], dtype=np.float64)
    out = np.empty((h, w, 4), dtype=np.uint8)
    for ch in range(4):
        out[:, :, ch] = np.interp(t, positions, colors[:, ch]).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


def diagonal_bands(size, alpha: float, spacing: int, width: int, drop: int,
                   color='#ffffff'):
    """稀有度斜纹：原版 giftPicture 里那组斜向白色条带。"""
    w, h = size
    layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    fill = rgba(color, alpha)
    i = -3
    while i * spacing < w + drop:
        x = i * spacing
        draw.polygon([(x, 0), (x + width, 0), (x + width - drop, h), (x - drop, h)], fill=fill)
        i += 1
    return layer


def rounded_mask(size, radius: int):
    mask = Image.new('L', size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], radius=radius, fill=255)
    return mask


def shadow_text(base: Image.Image, xy, text, size: int, fill, anchor='la',
                blur: float = 6, offset=(0, 2), shadow_color=(0, 0, 0, 85),
                tracking: float = 0.0, weight: str = 'bold'):
    """带阴影的文字（近似 Canvas2D 的 shadowBlur/shadowOffsetY）。"""
    fonts = font(size, weight)
    width = int(measure(fonts, text, tracking)) + size * 2 + 40
    height = size * 3 + 40
    layer = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    origin = (size + 20, size + 10)
    draw_text(draw, origin, text, fonts, shadow_color, 'la', tracking)
    if blur > 0:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    shifted = Image.new('RGBA', base.size, (0, 0, 0, 0))
    px = xy[0] - origin[0] + offset[0]
    py = xy[1] - origin[1] + offset[1]
    if anchor in ('ma', 'ra'):
        width = measure(fonts, text, tracking)
        px -= width / 2 if anchor == 'ma' else width
    shifted.alpha_composite(layer, (int(px), int(py)))
    base.alpha_composite(shifted)
    draw_text(ImageDraw.Draw(base), xy, text, fonts, fill, anchor, tracking)
    return base
