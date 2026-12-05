"""字体：原版内嵌的 Archive 字体（仅含汉字子集）+ 拉丁/数字回退字体。

原版网页里汉字用内嵌的 `Archive` 字体，拉丁字母与数字则由浏览器的 system-ui 渲染。
这里沿用同一思路：CJK 走 Archive（字形与原版完全一致），其余走拉丁字体。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

ASSETS = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'
ARCHIVE_400 = ASSETS / 'archive400.otf'
ARCHIVE_750 = ASSETS / 'archive750.otf'

# 系统里通常有 DejaVu；没有时退化为 Archive（拉丁会缺字，但不至于崩）
LATIN_CANDIDATES = [
    ASSETS / 'latin-bold.ttf',
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
    Path('/usr/share/fonts/TTF/DejaVuSans.ttf'),
]
LATIN_REGULAR_CANDIDATES = [
    ASSETS / 'latin.ttf',
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
    Path('/usr/share/fonts/TTF/DejaVuSans.ttf'),
]
MONO_CANDIDATES = [
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'),
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'),
]

# 汉字与中文标点：交给 Archive
_CJK = re.compile(
    '[\u2e80-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\ufe30-\ufe4f\uff00-\uffef]'
)


def is_cjk(ch: str) -> bool:
    return bool(_CJK.match(ch))


def split_runs(text: str):
    """把文本切成 (是否CJK, 片段) 序列，便于混排。"""
    runs = []
    for ch in text:
        cjk = is_cjk(ch)
        if runs and runs[-1][0] == cjk:
            runs[-1][1].append(ch)
        else:
            runs.append((cjk, [ch]))
    return [(cjk, ''.join(chars)) for cjk, chars in runs]


def _first_existing(paths):
    for path in paths:
        if path and Path(path).exists():
            return str(path)
    return None


@lru_cache(maxsize=None)
def _load(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


class FontSet:
    """一个字号下的三套字体（CJK / 拉丁粗 / 等宽）。"""

    __slots__ = ('size', 'cjk', 'latin', 'mono', 'latin_regular')

    def __init__(self, size: int, cjk_bold: bool = True):
        self.size = size
        self.cjk = _load(str(ARCHIVE_750 if cjk_bold else ARCHIVE_400), size)
        latin_path = _first_existing(LATIN_CANDIDATES) or str(ARCHIVE_750)
        latin_regular = _first_existing(LATIN_REGULAR_CANDIDATES) or latin_path
        mono_path = _first_existing(MONO_CANDIDATES) or latin_path
        self.latin = _load(latin_path, size)
        self.latin_regular = _load(latin_regular, size)
        self.mono = _load(mono_path, size)


@lru_cache(maxsize=256)
def font(size: int, weight: str = 'bold') -> FontSet:
    """按字号取字体（带缓存）。weight: bold / regular"""
    return FontSet(size, cjk_bold=(weight != 'regular'))


def runs_font(fonts: FontSet, cjk: bool):
    return fonts.cjk if cjk else fonts.latin


def measure(fonts: FontSet, text: str, tracking: float = 0.0) -> float:
    """混排文本宽度。"""
    width = 0.0
    for cjk, run in split_runs(text):
        f = runs_font(fonts, cjk)
        if tracking:
            width += sum(f.getlength(ch) + tracking for ch in run) - tracking
        else:
            width += f.getlength(run)
    return width


def draw_text(draw, xy, text, fonts: FontSet, fill, anchor: str = 'la',
              tracking: float = 0.0, stroke_width: int = 0, stroke_fill=None,
              valign: str = 'baseline'):
    """绘制混排文本。

    anchor: 'la' 左 / 'ma' 居中 / 'ra' 右
    valign: 'baseline' 直接按基线绘制；'middle' 按 Canvas2D 的 textBaseline='middle' 居中
    """
    total = measure(fonts, text, tracking)
    x, y = xy
    if anchor == 'ma':
        x -= total / 2
    elif anchor == 'ra':
        x -= total
    ascent, descent = fonts.cjk.getmetrics()
    if valign == 'middle':
        y += (ascent - descent) / 2
        ascent, descent = fonts.cjk.getmetrics()
    baseline = y + ascent
    for cjk, run in split_runs(text):
        f = runs_font(fonts, cjk)
        for ch in run:
            # anchor='ls'（左侧基线）：汉字与拉丁/数字共享同一条基线，
            # 否则数字会因为字体 ascent 不同而"悬"在汉字上方
            draw.text((x, baseline), ch, font=f, fill=fill, anchor='ls',
                      stroke_width=stroke_width, stroke_fill=stroke_fill)
            x += f.getlength(ch) + (tracking if tracking else 0)
    return total


class TextRenderer:
    """把混排文本画到带 alpha 的临时层上（用于阴影、描边等效果）。"""

    def __init__(self, draw, fonts: FontSet):
        self.draw = draw
        self.fonts = fonts

    def text(self, xy, text, fill, anchor='la', **kw):
        return draw_text(self.draw, xy, text, self.fonts, fill, anchor, **kw)
