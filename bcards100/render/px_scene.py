"""原版像素场景渲染器（`pxBuild` / `pxPaint`）的 1:1 Python 移植。

原版每张卡面右侧的"小立体景"是一段**纯软件光栅化**代码：84×44 的 RGBA 缓冲区，
用 `raw/set/rect/oval/stamp/shade/shadow/box/roof` 这些原语一层层画上去，
再叠加若干动画闭包。这里逐行照抄，保证与
`/home/dsh/100cards/analysis/game_original.js` 第 5770~6470 行**位图逐字节一致**。

对外接口：

- `build_scene(person)` → `{'base': bytearray(84*44*4), 'anim': [...], 'phase': float}`（= 原版 `pxBuild`）
- `paint(scene, t=0.0)` → `bytearray(84*44*4)`（= 原版 `pxPaint` + `putImageData` 后的像素）
- `figure(person)` → 人物模板（= 原版 `pxFigure`）
- `culture(person)` → 文化键（= 原版 `pxCulture`）

移植注意：
- `Math.round` 统一用 `_js_round`（`floor(x+0.5)`，与 JS 的"向 +∞ 取半"一致）。
- `Uint8ClampedArray` 的写入（`shade` 里的 `d[i]*=f`）用 `_to_u8_clamp`，按规范是
  **round-half-to-even**。
- `%` 用 `_js_mod`（JS 的取余符号跟被除数走），只有动画里可能遇到负数。
- 随机数的调用**顺序与次数**与原版完全一致（多一次 `r()` 就全错）。
"""

from __future__ import annotations

import math
import re

try:  # 包内相对导入；单独运行/测试时回退
    from ..game.data import load as _load
    from ..game.rng import random_for
except ImportError:  # pragma: no cover - 仅在没有包上下文时触发
    from game.data import load as _load
    from game.rng import random_for

# ---- 画布与等距投影 ----
PX_W = 84
PX_H = 44
ISO_OX = 42
ISO_OY = -8

CHIANG_ID = 88202537867
BUFFETT_ID = 100_000_000_001


# ---------------------------------------------------------------- JS 语义小工具


def _js_round(v: float) -> int:
    """`Math.round`：向 +∞ 取半（`-2.5 → -2`）。"""
    return math.floor(v + 0.5)


def _to_u8_clamp(v: float) -> int:
    """`Uint8ClampedArray` 的写入转换（ECMA ToUint8Clamp，round-half-to-even）。"""
    if v <= 0:
        return 0
    if v >= 255:
        return 255
    f = math.floor(v)
    frac = v - f
    if frac > 0.5:
        return f + 1
    if frac < 0.5:
        return f
    return f if f % 2 == 0 else f + 1


def _js_mod(a: float, b: float) -> float:
    """JS 的 `%`（结果符号跟随被除数）。"""
    if a == 0:
        return 0.0
    m = math.fmod(a, b)
    return m


# ---------------------------------------------------------------- 颜色


_px_rgb_cache: dict[str, tuple[int, int, int]] = {}


def px_rgb(h: str) -> tuple[int, int, int]:
    """`pxRgb`：'#rrggbb' → (r,g,b)，带缓存。"""
    v = _px_rgb_cache.get(h)
    if v is None:
        v = (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
        _px_rgb_cache[h] = v
    return v


def px_mix(a: str, b: str, t: float) -> str:
    """`pxMix`：两色按 t 线性混合，逐通道 `Math.round`。"""
    x = px_rgb(a)
    y = px_rgb(b)
    return '#' + ''.join('%02x' % _js_round(v + (y[i] - v) * t) for i, v in enumerate(x))


def px_pick(r, items):
    """`pxPick`：`list[Math.floor(r()*len)]`。"""
    return items[int(r() * len(items))]


def iso_x(gx, gy):
    """`isoX`。"""
    return ISO_OX + (gx - gy) * 4


def iso_y(gx, gy, z=0):
    """`isoY`。"""
    return ISO_OY + (gx + gy) * 2 - z


# ---------------------------------------------------------------- 数据表（packdata）
PX_HEADS = _load('px_heads')          # 头（半幅，镜像拼成全幅）
PX_BODIES = _load('px_bodies')        # 身体
PX_HATS = _load('px_hats')            # 帽子 [rows, dx, dy, pal]
PX_ITEMS = _load('px_items')          # 手持物 [rows, dx, dy, pal]
PX_GROUND = _load('px_ground')        # 地面：[tile, 交替 tile, 缝]
PX_SPR = _load('px_spr')              # 小型景物（整幅）
PX_BAYER = _load('px_bayer')          # 4×4 Bayer 有序抖动矩阵
PX_SKIES = _load('px_skies')          # [[停靠色...], 权重, 时段]

# 文化 → 立体场景配置（g/mods/M/L/R/props/water/amb/…）
PX_SCENES = {'stone': {'g': 'g',
           'mods': ['pondL'],
           'M': [['peak'], ['hill', {'tree': 'pine'}]],
           'L': ['cave', 'tent'],
           'R': ['tent', ['hill', {'tree': 'tree'}]],
           'near': 'fire',
           'props': ['rock', 'pine', 'tree', 'bush', 'flowers', 'rock'],
           'amb': ['bird', 'butterfly']},
 'china': {'g': 'g',
           'mods': ['path', 'pondR', 'paddyL'],
           'M': [['hill', {'top': '#9ad0a0', 'tree': 'pine'}], ['wall', {'n': 9}], None],
           'L': ['eastHouse', 'pagoda'],
           'R': ['eastHouse', 'pagoda'],
           'near': 'lantern',
           'props': ['bamboo', 'pine', 'blossom', 'bamboo', 'rock', 'flowers'],
           'water': ['lotus'],
           'amb': ['petal', 'bird']},
 'qing': {'g': 'g',
          'mods': ['plaza', 'path'],
          'M': [None, ['wall', {'n': 9}]],
          'L': ['eastHouse'],
          'R': ['pagoda', 'eastHouse'],
          'near': 'lantern',
          'props': ['pine', 'blossom', 'rock', 'lantern', 'tree'],
          'amb': ['bird'],
          'house': {'roof': '#c8a040', 'post': '#b8433a', 'wall': '#c8443a'}},
 'republic': {'g': 'p',
              'mods': ['road'],
              'M': [None],
              'L': ['brickHouse', 'eastHouse'],
              'R': ['rowHouse', 'eastHouse'],
              'near': 'lamp',
              'props': ['tree', 'lamp', 'pole', 'bush'],
              'amb': ['bird'],
              'house': {'roof': '#4a4a58', 'post': '#6a4a3a', 'wall': '#e0d8c8'}},
 'korea': {'g': 'g',
           'mods': ['path', 'pondR'],
           'M': [['hill', {'tree': 'pine'}], ['peak', {'c': '#8a9cb0', 'h': 16}]],
           'L': ['eastHouse'],
           'R': ['pagoda', 'eastHouse'],
           'near': 'lantern',
           'props': ['pine', 'autumn', 'rock', 'pine', 'flowers'],
           'water': ['lotus'],
           'amb': ['leaf', 'bird'],
           'house': {'wall': '#f4ecd8', 'roof': '#5a5a64', 'post': '#7a4a34'}},
 'japan': {'g': 'g',
           'mods': ['path', 'pondL'],
           'M': [['peak', {'c': '#8a9ac8', 'h': 20}]],
           'L': ['eastHouse', 'torii'],
           'R': ['pagoda', 'eastHouse'],
           'near': 'lantern',
           'props': ['blossom', 'pine', 'blossom', 'bamboo', 'rock', 'flowers'],
           'water': ['lotus'],
           'amb': ['petal', 'bird'],
           'house': {'wall': '#f4ecd8', 'roof': '#4a4a5a', 'post': '#6a4a34'}},
 'india': {'g': 'd',
           'mods': ['plaza', 'pondR'],
           'M': [None],
           'L': ['shikhara', 'stupa'],
           'R': ['mudHouse', 'stupa'],
           'near': 'cow',
           'props': ['palm', 'tree', 'palm', 'bush', 'stall'],
           'water': ['lotus'],
           'amb': ['bird', 'butterfly'],
           'mud': {'wall': '#e8c8a0', 'awning': '#e85a5a'}},
 'seasia': {'g': 'j',
            'mods': ['river', 'paddyR'],
            'M': [['hill', {'top': '#6cba5a', 'tree': 'tree'}], None],
            'L': ['stilt', 'stupa'],
            'R': ['stilt'],
            'near': 'bush',
            'props': ['palm', 'palm', 'tree', 'bush', 'palm', 'flowers'],
            'water': ['reeds', 'lotus'],
            'amb': ['bird', 'butterfly']},
 'mesopotamia': {'g': 's',
                 'mods': ['river', 'fieldR'],
                 'M': ['ziggurat'],
                 'L': ['mudHouse'],
                 'R': ['mudHouse'],
                 'near': 'well',
                 'props': ['palm', 'palm', 'bush', 'rock', 'stall'],
                 'water': ['reeds', 'boat'],
                 'amb': ['bird', 'sand'],
                 'mud': {'wall': '#dcc098'}},
 'persia': {'g': 's',
            'mods': ['plaza', 'pondR'],
            'M': [['peak', {'c': '#c8a888', 'h': 15}], None],
            'L': [['mosque', {'minaret': False, 'dome': '#3ab0c0'}]],
            'R': ['ruins', 'mudHouse'],
            'near': 'well',
            'props': ['cypress', 'cypress', 'palm', 'bush', 'stall'],
            'amb': ['bird'],
            'mud': {'wall': '#e4cca0', 'awning': '#4a8ad8'}},
 'arab': {'g': 's',
          'mods': ['pondR'],
          'M': [['pyramid', {'s': 2.6, 'c': '#e8cc90'}], None],
          'L': [['tent', {'c': '#e8e0d0', 'stripe': '#b8433a'}], 'mudHouse'],
          'R': ['mosque', 'mudHouse'],
          'near': 'well',
          'props': ['palm', 'palm', 'rock', 'palm', 'stall'],
          'water': ['reeds'],
          'amb': ['sand', 'bird'],
          'mud': {'wall': '#e8d4a8', 'crenel': True}},
 'ottoman': {'g': 'p',
             'mods': ['plaza'],
             'M': [None],
             'L': [['mosque', {'wall': '#f0e8dc', 'dome': '#6a8ac8'}]],
             'R': ['mudHouse', 'brickHouse'],
             'near': 'stall',
             'props': ['cypress', 'tree', 'cypress', 'stall', 'lamp'],
             'amb': ['bird'],
             'mud': {'wall': '#f0e4d0', 'awning': '#d8433a'}},
 'swahili': {'g': 's',
             'mods': ['sea'],
             'M': [None],
             'L': ['mudHouse'],
             'R': ['hut'],
             'near': 'stall',
             'props': ['palm', 'palm', 'palm', 'bush', 'rock'],
             'amb': ['bird'],
             'mud': {'wall': '#f4f0e4', 'crenel': True},
             'boats': '#f4ecd8'},
 'eastafrica': {'g': 'y',
                'mods': ['pondL'],
                'M': [['hill', {'top': '#dcc474', 'side': '#b08a5c'}], None],
                'L': ['hut'],
                'R': ['hut'],
                'near': 'cow',
                'props': ['acacia', 'acacia', 'bush', 'rock', 'baobab', 'cow'],
                'amb': ['bird'],
                'hut': {'wall': '#b8845a', 'roof': '#d8b060'}},
 'westafrica': {'g': 'd',
                'mods': ['fieldL'],
                'M': [None],
                'L': ['hut', 'mudHouse'],
                'R': ['hut'],
                'near': 'stall',
                'props': ['baobab', 'palm', 'bush', 'hut', 'tree'],
                'amb': ['bird', 'butterfly'],
                'hut': {'wall': '#c88a54', 'roof': '#e0b85a'},
                'mud': {'wall': '#c89868', 'crenel': True}},
 'egypt': {'g': 's',
           'mods': ['river', 'fieldR'],
           'M': ['pyramid'],
           'L': ['mudHouse', 'sphinx'],
           'R': [['pyramid', {'s': 2.8}], 'obelisk'],
           'near': 'obelisk',
           'props': ['palm', 'palm', 'bush', 'palm', 'rock'],
           'water': ['reeds', 'boat'],
           'amb': ['sand', 'bird'],
           'mud': {'wall': '#e8d4a8'}},
 'classical': {'g': 'm',
               'mods': ['sea', 'plaza'],
               'M': [None],
               'L': ['temple'],
               'R': [['cottage', {'wall': '#f8f4ec', 'roof': '#d8744a', 'timber': False, 'chimney': False}], 'ruins'],
               'near': 'column',
               'props': ['cypress', 'tree', 'cypress', 'bush', 'rock'],
               'amb': ['bird'],
               'boats': '#f4f0e6'},
 'medieval': {'g': 'g',
              'mods': ['path', 'fieldR'],
              'M': [['hill', {'tree': 'tree'}], None],
              'L': ['castle', 'church'],
              'R': ['cottage', 'windmill'],
              'near': 'haystack',
              'props': ['tree', 'tree', 'bush', 'haystack', 'well', 'flowers', 'cow'],
              'amb': ['bird', 'butterfly']},
 'renaissance': {'g': 'g',
                 'mods': ['plaza', 'path'],
                 'M': [['hill', {'tree': 'tree'}], None],
                 'L': ['church'],
                 'R': [['cottage', {'wall': '#f0e0c4', 'roof': '#c8644a'}], 'windmill'],
                 'near': 'well',
                 'props': ['cypress', 'tree', 'bush', 'stall', 'flowers'],
                 'amb': ['bird', 'butterfly']},
 'georgian': {'g': 'g',
              'mods': ['path', 'fieldL'],
              'M': [None],
              'L': ['church', ['brickHouse', {'wall': '#e8dcc8', 'roof': '#6a5a5a'}]],
              'R': [['cottage', {'wall': '#e8dcc8', 'roof': '#6a5a5a'}], 'windmill'],
              'near': 'well',
              'props': ['tree', 'autumn', 'bush', 'haystack', 'flowers', 'cow'],
              'amb': ['bird', 'leaf']},
 'victorian': {'g': 'k',
               'mods': ['road'],
               'M': [None],
               'L': ['factory'],
               'R': ['rowHouse'],
               'near': 'lamp',
               'props': ['lamp', 'tree', 'lamp', 'pole'],
               'amb': ['bird']},
 'interwar': {'g': 'k',
              'mods': ['road'],
              'M': [None],
              'L': ['factory', ['apartment', {'h': 11, 'wall': '#d8c8b0'}]],
              'R': ['rowHouse', 'brickHouse'],
              'near': 'lamp',
              'props': ['lamp', 'pole', 'tree', 'tree'],
              'amb': ['bird']},
 'modern': {'g': 'p',
            'mods': ['road'],
            'M': [['tower', {'h': 26, 'c': '#8a9ac8'}]],
            'L': [['tower', {'h': 18}], 'apartment'],
            'R': [['tower', {'h': 21, 'c': '#6ab0b8'}], 'apartment'],
            'near': 'lamp',
            'props': ['tree', 'lamp', 'bush', 'tree'],
            'amb': ['bird']},
 'modernRural': {'g': 'g',
                 'mods': ['fieldR', 'path'],
                 'M': [['hill', {'tree': 'tree'}], None],
                 'L': ['farmhouse'],
                 'R': ['barn'],
                 'near': 'haystack',
                 'props': ['pole', 'tree', 'haystack', 'cow', 'bush', 'flowers'],
                 'amb': ['bird', 'butterfly']},
 'mesoamerica': {'g': 'j',
                 'mods': ['fieldL', 'pondR'],
                 'M': ['stepPyramid'],
                 'L': ['hut'],
                 'R': ['hut'],
                 'near': 'stall',
                 'props': ['palm', 'cactus', 'palm', 'bush', 'tree'],
                 'amb': ['bird', 'butterfly'],
                 'hut': {'wall': '#e8dcc0', 'roof': '#c8a050'}},
 'andes': {'g': 'm',
           'mods': ['path'],
           'M': [['peak', {'h': 21}]],
           'L': [['hut', {'wall': '#a89a8a', 'roof': '#c8a868'}]],
           'R': [['hill', {'top': '#a8b888', 'side': '#8a7a64', 'cap': '#f4f6fa'}]],
           'near': 'llama',
           'props': ['cactus', 'llama', 'rock', 'bush', 'rock', 'llama'],
           'amb': ['bird']},
 'oceania': {'g': 's',
             'mods': ['sea'],
             'M': [None],
             'L': ['hut'],
             'R': ['moai', 'hut'],
             'near': 'fire',
             'props': ['palm', 'palm', 'palm', 'bush', 'rock'],
             'amb': ['bird'],
             'boats': '#e8c890',
             'hut': {'wall': '#c8a070', 'roof': '#d8b868'}}}

# 文化 → [男头, 女头, 男身, 女身, 布料组, 帽子机会表]
PX_DRESS = {'stone': [['short', 'crop', 'long'], ['long', 'tails'], ['bare', 'wrap'], ['wrap'], ['earth'], []],
 'china': [['topknot'], ['bun', 'long'], ['robe', 'sash'], ['robe', 'sash'], ['plain', 'soft', 'deep'], [['conical', 0.25, 'farm']]],
 'qing': [['crop', 'bald'], ['bun'], ['robe', 'sash'], ['robe', 'sash'], ['deep', 'plain', 'soft'], [['conical', 0.25, 'farm'], ['skullcap', 0.3]]],
 'republic': [['short', 'crop'], ['bob', 'bun'], ['robe', 'suit'], ['dress', 'robe'], ['deep', 'dark', 'plain', 'soft'], []],
 'korea': [['topknot'], ['bun', 'long'], ['robe'], ['robe', 'dress'], ['white', 'soft'], [['gat', 0.35]]],
 'japan': [['topknot', 'crop'], ['bun', 'long'], ['sash'], ['sash'], ['deep', 'plain', 'soft'], [['conical', 0.2, 'farm']]],
 'india': [['short', 'turban'], ['long', 'scarf'], ['wrap', 'robe'], ['robe', 'dress'], ['bright', 'white'], []],
 'seasia': [['short', 'crop'], ['long', 'bun'], ['wrap', 'bare'], ['dress', 'robe'], ['bright', 'earth'], [['conical', 0.3, 'farm']]],
 'mesopotamia': [['short', 'long'], ['long', 'scarf'], ['wrap', 'toga'], ['robe'], ['plain', 'earth'], []],
 'persia': [['turban', 'short'], ['scarf', 'long'], ['robe', 'sash'], ['robe'], ['bright', 'deep'], []],
 'arab': [['turban', 'hood'], ['scarf'], ['robe'], ['robe'], ['white', 'plain', 'deep'], []],
 'ottoman': [['turban', 'short'], ['scarf'], ['robe', 'sash'], ['robe'], ['bright', 'deep'], [['fez', 0.3]]],
 'swahili': [['crop', 'turban'], ['scarf', 'bun'], ['robe', 'wrap'], ['dress', 'robe'], ['white', 'bright'], []],
 'eastafrica': [['crop', 'bald'], ['crop', 'bun'], ['wrap', 'toga'], ['dress', 'wrap'], ['bright', 'earth'], []],
 'westafrica': [['crop', 'afro'], ['afro', 'scarf'], ['robe', 'wrap'], ['dress'], ['bright'], []],
 'egypt': [['short', 'crop', 'bald'], ['long', 'bob'], ['bare', 'wrap'], ['dress'], ['white'], []],
 'classical': [['short', 'crop'], ['bun', 'long'], ['toga'], ['robe', 'toga'], ['white', 'plain'], []],
 'medieval': [['short', 'bob', 'hood'], ['long', 'scarf', 'hood'], ['shirt', 'robe'], ['dress'], ['earth', 'deep', 'plain'], []],
 'renaissance': [['bob', 'short'], ['bun', 'long'], ['shirt', 'suit'], ['dress'], ['deep', 'royal', 'earth'], [['beret', 0.3]]],
 'georgian': [['bob', 'short'], ['bun', 'long'], ['suit'], ['dress'], ['deep', 'soft', 'royal'], [['tricorn', 0.3]]],
 'victorian': [['short', 'crop'], ['bun'], ['suit', 'shirt'], ['dress'], ['dark', 'deep'], [['tophat', 0.3], ['flatcap', 0.25]]],
 'interwar': [['short', 'crop'], ['bob', 'bun'], ['suit', 'shirt'], ['dress'], ['dark', 'deep', 'earth'], [['flatcap', 0.25], ['fedora', 0.2]]],
 'modern': [['short', 'crop'], ['long', 'bob', 'tails', 'bun'], ['shirt'], ['shirt', 'dress'], ['bright', 'soft', 'dark', 'white'], [['cap', 0.12]]],
 'modernRural': [['short', 'crop'], ['long', 'bob', 'scarf'], ['shirt'], ['shirt', 'dress'], ['earth', 'bright', 'plain'], [['straw', 0.4]]],
 'mesoamerica': [['short', 'long'], ['long', 'tails'], ['bare', 'wrap'], ['dress'], ['white', 'bright'], [['feather', 0.2]]],
 'andes': [['short', 'bob'], ['tails', 'long'], ['robe', 'shirt'], ['dress'], ['bright', 'earth'], [['chullo', 0.4]]],
 'oceania': [['afro', 'short', 'long'], ['long', 'afro'], ['bare', 'wrap'], ['wrap', 'dress'], ['earth', 'bright'], [['flower', 0.3]]]}

# 布料调色组
PX_CLOTH = {'plain': ['#f4ecd8', '#e0d4b8', '#c8b890', '#a89878', '#d8c8a8'],
 'earth': ['#a8744a', '#8a6a44', '#c49a6a', '#7a5a3a', '#b8946a'],
 'bright': ['#e85a5a', '#4a8ad8', '#f0b83a', '#5ab86a', '#b86ad8', '#f08a4a', '#3ab8b8'],
 'soft': ['#f4a6b8', '#a8c8ec', '#f8d88a', '#b8e0a8', '#d8b8ec', '#ffc8a0'],
 'deep': ['#3a4a7a', '#7a2a3a', '#2a5a4a', '#4a3a6a', '#5a4a3a'],
 'dark': ['#3a3a48', '#4a4a5a', '#5a4a44', '#2a3a54'],
 'white': ['#fbf7ee', '#f0ece0'],
 'royal': ['#b8283a', '#6a3aa8', '#e8b830', '#2a4aa8']}

# 地区 → 肤色三档
PX_SKIN = {'东亚': ['#ffe0c4', '#f8d0ac', '#f0c49c'],
 '东南亚': ['#e8b88c', '#d8a478', '#c8946a'],
 '南亚': ['#d8a070', '#c08a5c', '#a8744c'],
 '西亚': ['#f0c8a0', '#e0b088', '#d09c74'],
 '北非': ['#e0b088', '#c8946a', '#b88058'],
 '东非': ['#8a5a40', '#74482f', '#5f3a26'],
 '西非': ['#7a4a32', '#643a26', '#52301f'],
 '欧洲': ['#ffe4cc', '#ffd8bc', '#f4c8a8'],
 '美洲': ['#d8a074', '#c88c60', '#e8b890'],
 '大洋洲': ['#c08a5c', '#a8744c', '#d8a070']}

# 像素材质调色板
PX_SPR_PAL = {'tree': {'g': '#5fae4a', 'G': '#86d06a', 'd': '#3f8a3a', 'D': '#2f6a30', 'o': '#8a5a3a'},
 'blossom': {'g': '#ffa8c8', 'G': '#ffd0e0', 'd': '#e87aa8', 'D': '#c85a88', 'o': '#8a5a3a'},
 'autumn': {'g': '#e8923a', 'G': '#ffc054', 'd': '#c86a2a', 'D': '#a8501e', 'o': '#8a5a3a'},
 'pine': {'g': '#3f8a54', 'G': '#5aa86a', 'd': '#2a6a44', 'o': '#6a4a30'},
 'cypress': {'g': '#3f8a54', 'G': '#5aa86a', 'd': '#2a6a44', 'o': '#6a4a30'},
 'palm': {'g': '#3f9a4a', 'G': '#6cc45a', 'o': '#9a7a50'},
 'bamboo': {'g': '#7cc45a', 'G': '#5a9a44'},
 'acacia': {'g': '#6aa040', 'G': '#86ba4a', 'd': '#4a7a30', 'o': '#5a3a2a'},
 'baobab': {'g': '#5f9a3a', 'G': '#7cba4a', 'o': '#a88a68', 'O': '#8a6c4e'},
 'cactus': {'g': '#4a9a5a', 'G': '#6aba70'},
 'bush': {'g': '#5fae4a', 'G': '#86d06a', 'd': '#3f8a3a'},
 'rock': {'l': '#b4b4be', 'r': '#94949e', 'd': '#70707a'},
 'torii': {'k': '#3a2a2a', 'r': '#d8433a'},
 'lamp': {'k': '#3a3a44', 'y': '#3a3a44', 'Y': '#ffe08a'},
 'pole': {'k': '#5a4a40'},
 'llama': {'w': '#f4ecd8'},
 'lantern': {'k': '#5a4038', 'r': '#d8433a', 'Y': '#ffe08a'},
 'column': {'w': '#f4f0e6'},
 'cow': {'k': '#3a2a2a', 'b': '#6a4a3a', 'w': '#f4ecd8'}}

# 道具摆放格（x,y）顺序即随机抽取顺序
PX_SLOTS = [[1, 7],
 [7, 1],
 [2, 6],
 [6, 2],
 [0, 9],
 [9, 0],
 [12, 5],
 [5, 12],
 [12, 7],
 [7, 12],
 [14, 6],
 [6, 14],
 [13, 10],
 [10, 13],
 [15, 9],
 [9, 15],
 [16, 8],
 [8, 16]]


def px_f3(top: str, c: str, k: float = .2):
    """`pxF3`：盒子三面（顶、左、右）。"""
    return [top, c, px_mix(c, '#2a2440', k)]


def px_r2(c: str, k: float = .22):
    """`pxR2`：屋顶两面。"""
    return [c, px_mix(c, '#2a2440', k)]


# ---------------------------------------------------------------- 光栅缓冲区


class _Buf:
    """原版 `pxBuffer(d,tint)` 返回的对象 B。

    `tint` 只作用于 `set`（`raw` 是"不调色"的原始写入），与原版一致。
    """

    __slots__ = ('d', 'col')

    def __init__(self, d: bytearray, tint=None):
        self.d = d
        self.col = tint if tint is not None else _identity

    # -- 基本原语 --
    def raw(self, x, y, c: str) -> None:
        x = _js_round(x)
        y = _js_round(y)
        if x < 0 or y < 0 or x >= PX_W or y >= PX_H:
            return
        v = px_rgb(c)
        i = (y * PX_W + x) * 4
        d = self.d
        d[i] = v[0]
        d[i + 1] = v[1]
        d[i + 2] = v[2]
        d[i + 3] = 255

    def set(self, x, y, c: str) -> None:
        self.raw(x, y, self.col(c))

    def rect(self, x, y, w, h, c: str) -> None:
        j = 0
        while j < h:
            i = 0
            while i < w:
                self.set(x + i, y + j, c)
                i += 1
            j += 1

    def oval(self, cx, cy, rx, ry, c: str, c2=None) -> None:
        y = -ry
        while y <= ry:
            x = -rx
            while x <= rx:
                if (x / rx) ** 2 + (y / ry) ** 2 <= 1.08:
                    self.set(cx + x, cy + y, c2 if (c2 and (x > rx * .25 or y > ry * .45)) else c)
                x += 1
            y += 1

    def stamp(self, rows, x, y, pal) -> None:
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch != '.' and pal.get(ch):
                    self.set(x + i, y + j, pal[ch])

    def shade(self, x, y, f: float) -> None:
        x = _js_round(x)
        y = _js_round(y)
        if x < 0 or y < 0 or x >= PX_W or y >= PX_H:
            return
        i = (y * PX_W + x) * 4
        d = self.d
        d[i] = _to_u8_clamp(d[i] * f)
        d[i + 1] = _to_u8_clamp(d[i + 1] * f)
        d[i + 2] = _to_u8_clamp(d[i + 2] * f)

    def shadow(self, cx, cy, rx) -> None:
        x = -rx
        while x <= rx:
            self.shade(cx + x, cy, .8)
            if abs(x) < rx - 1:
                self.shade(cx + x, cy + 1, .8)
            x += 1

    # -- 立体盒子：顶面 + 朝向观察者的两个立面 --
    def box(self, gx, gy, w, d2, h, cols, z0=0, opt=None):
        top, left, right = cols
        Lx = iso_x(gx, gy + d2)
        Ly = iso_y(gx, gy + d2)
        Bx = iso_x(gx, gy)
        By = iso_y(gx, gy)
        Rx = iso_x(gx + w, gy)
        Fx = iso_x(gx + w, gy + d2)
        Fy = iso_y(gx + w, gy + d2)

        def lo(x):
            return math.floor(Ly + (x - Lx + 1) / 2 if x < Fx else Fy - (x - Fx) / 2) - z0

        def up(x):
            return math.floor(Ly - (x - Lx + 1) / 2 if x < Bx else By + (x - Bx) / 2) - z0

        x0 = _js_round(Lx)
        x1 = _js_round(Rx)
        rim = px_mix(top, '#ffffff', .22)
        crenel = bool(opt.get('crenel')) if opt else False
        x = x0
        while x < x1:
            yb = lo(x) - h
            yt = up(x) - h
            y = yt
            while y < yb:
                self.set(x, y, rim if (y == yb - 1 and h > 0) else top)
                y += 1
            y = yb
            while y < yb + h:
                self.set(x, y, left if x < Fx else right)
                y += 1
            if crenel and (x - x0) % 2 == 0:
                self.set(x, yb - 1, left if x < Fx else right)
            x += 1
        if h > 1:
            fxr = _js_round(Fx)
            y = 0
            while y < h:
                self.set(fxr - 1, lo(fxr - 1) - 1 - y, px_mix(left, '#ffffff', .14))
                y += 1
        fw = _js_round(Fx) - x0
        rw = x1 - _js_round(Fx)

        def lf(i, k, c, rawc=False):
            x = x0 + i
            (self.raw if rawc else self.set)(x, lo(x) - 1 - k, c)

        def rf(i, k, c, rawc=False):
            x = _js_round(Fx) + i
            (self.raw if rawc else self.set)(x, lo(x) - 1 - k, c)

        return {'fw': fw, 'rw': rw, 'h': h, 'lf': lf, 'rf': rf,
                'topX': (Lx + Rx) / 2, 'topY': (By + Fy) / 2 - z0 - h}

    # -- 四坡屋顶 / 圆锥 / 金字塔 --
    def roof(self, gx, gy, w, d2, hh, cols, z0=0):
        left, right = cols
        Lx = iso_x(gx, gy + d2)
        Ly = iso_y(gx, gy + d2) - z0
        Rx = iso_x(gx + w, gy)
        Ry = iso_y(gx + w, gy) - z0
        Fx = iso_x(gx + w, gy + d2)
        Fy = iso_y(gx + w, gy + d2) - z0
        Ax = iso_x(gx + w / 2, gy + d2 / 2)
        Ay = iso_y(gx + w / 2, gy + d2 / 2) - z0 - hh
        dL = Ax - Lx
        if dL == 0:
            dL = 1
        dR = Rx - Ax
        if dR == 0:
            dR = 1
        x = _js_round(Lx)
        xend = _js_round(Rx)
        while x < xend:
            yb = math.floor(Ly + (x - Lx + 1) / 2 if x < Fx else Fy - (x - Fx) / 2)
            yt = _js_round(Ly + (Ay - Ly) * (x - Lx) / dL if x < Ax else Ay + (Ry - Ay) * (x - Ax) / dR)
            y = yt
            while y < yb:
                self.set(x, y, (px_mix(left, '#ffffff', .25) if y == yt else left) if x < Ax else right)
                y += 1
            x += 1
        return {'x': _js_round(Ax), 'y': _js_round(Ay)}


def _identity(c):
    return c


# ---------------------------------------------------------------- 小景物/建筑


def _sprite(C, gx, gy, name, pal_name=None, opt=None):
    """`PX_OBJ.sprite`。"""
    rows = PX_SPR[name]
    T = C['T']
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    T.shadow(x, y, min(4, len(rows[0]) >> 1))
    T.stamp(rows, x - (len(rows[0]) >> 1), y - len(rows) + 1, PX_SPR_PAL[pal_name or name])
    if name == 'lamp' or name == 'lantern':
        ly = y - len(rows) + 2
        if C['dark'] > .2:
            T.raw(x, ly, '#fff6c0')
            for dx, dy in ((-2, 0), (2, 0), (0, -1), (-1, 1), (1, 1)):
                T.shade(x + dx, ly + dy, 1.25)


def _windows(C, b, rowsK, o=None):
    """`PX_OBJ.windows`：注意 `C.r()` 每个窗格都会消耗一次随机数。"""
    o = o or {}
    glass = None if C['dark'] > .2 else (o.get('glass') or '#5a7aa8')
    step = o.get('step') or 3
    off = o.get('off') or 0
    for k in rowsK:
        i = 1 + off
        while i < b['fw'] - 1:
            lit = C['r']() < (.7 if C['dark'] > .2 else 0)
            b['lf'](i, k, '#ffe08a' if lit else (glass or '#3a4468'), lit)
            i += step
        i = 1
        while i < b['rw'] - 1:
            lit = C['r']() < (.6 if C['dark'] > .2 else 0)
            b['rf'](i, k, '#f0c868' if lit else px_mix(glass or '#3a4468', '#2a2440', .25), lit)
            i += step


def _door(C, b, i, h=3, c='#5a3828'):
    """`PX_OBJ.door`。"""
    for k in range(h):
        b['lf'](i, k, c)
        b['lf'](i + 1, k, c)


def _smoke(C, x, y):
    """`PX_OBJ.smoke`：上升的烟（动画）。"""
    def step(B, t):
        for k in range(4):
            a = _js_mod(t * .35 + k / 4, 1)
            px = x + _js_round(math.sin(a * 5 + k * 2) * 1.6 + a * 2)
            py = y - _js_round(a * 9)
            B.raw(px, py, '#e8e8f0' if a < .5 else '#d0d0dc')
            if a > .35:
                B.raw(px + 1, py, '#dcdce6')
            if a > .6:
                B.raw(px, py - 1, '#d0d0dc')
    C['anim'].append(step)


def _fire(C, gx, gy, opt=None):
    """`PX_OBJ.fire`：篝火 + 火星 + 火光。"""
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    T = C['T']
    T.rect(x - 2, y, 5, 1, '#6a4a30')
    T.set(x - 1, y + 1, '#5a3a28')
    T.set(x + 1, y + 1, '#5a3a28')
    frames = [['.r.', 'ryr', 'ryr'], ['r..', 'ryr', 'ryy'], ['..r', 'ryr', 'yyr']]

    def step(B, t):
        f = int(_js_mod(math.floor(t * 6), 3))
        B.stamp(frames[f], x - 1, y - 3, {'r': '#ff7a3a', 'y': '#ffd866'})
        if f == 1:
            B.raw(x, y - 4, '#ffb04a')
        a = _js_mod(t * .5, 1)
        B.raw(x + _js_round(math.sin(a * 7) * 2), y - 4 - _js_round(a * 7), '#ffd866' if a < .5 else '#c8c8d0')

    C['anim'].append(step)
    if C['dark'] > .1:
        for dy in range(-1, 4):
            for dx in range(-5, 6):
                if abs(dx) + abs(dy * 2) < 7:
                    T.shade(x + dx, y + dy, 1.22)


def _flag(C, x, y, c):
    """`PX_OBJ.flag`：飘动的旗。"""
    C['T'].rect(x, y, 1, 5, '#5a4a4a')

    def step(B, t):
        f = int(_js_mod(math.floor(t * 4), 2))
        B.raw(x + 1, y, c)
        B.raw(x + 2, y + (0 if f else 1), c)
        B.raw(x + 3, y + (1 if f else 0), c)
        B.raw(x + 1, y + 1, c)
        B.raw(x + 2, y + (1 if f else 2), px_mix(c, '#000000', .15))

    C['anim'].append(step)


def _eastHouse(C, gx, gy, o=None):
    """`PX_OBJ.eastHouse`：东亚房子（台基、柱、瓦顶）。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#f2e8d4'
    roof = o.get('roof') or '#565a6c'
    post = o.get('post') or '#b8433a'
    dark = C['dark'] > .2
    T.box(gx - .15, gy + .35, 3.3, 2.3, 1, px_f3('#d8d0c0', '#c4bcac'))
    b = T.box(gx, gy + .5, 3, 2, 5, px_f3(wall, wall, .14), 1)
    for i in (0, b['fw'] - 1):
        for k in range(5):
            b['lf'](i, k, post)
    for k in range(5):
        b['rf'](b['rw'] - 1, k, px_mix(post, '#2a2440', .2))
    _door(C, b, 5, 3, '#6a4030')
    b['lf'](2, 2, '#ffe08a' if dark else '#8a6a50', dark)
    b['lf'](9, 2, '#ffe08a' if dark else '#8a6a50', dark)
    b['rf'](3, 2, '#7a5a44')
    a = T.roof(gx - .45, gy + .05, 3.9, 2.9, 5, px_r2(roof), 6)
    T.set(a['x'], a['y'] - 1, o.get('tip') or '#c9a04a')
    T.set(iso_x(gx - .45, gy + 2.95), iso_y(gx - .45, gy + 2.95) - 7, roof)
    T.set(iso_x(gx + 3.45, gy + .05) - 1, iso_y(gx + 3.45, gy + .05) - 7, px_mix(roof, '#2a2440', .22))


def _pagoda(C, gx, gy, o=None):
    """`PX_OBJ.pagoda`：三层塔。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#f2e8d4'
    roof = o.get('roof') or '#565a6c'
    cx = gx + 1.5
    cy = gy + 1.5
    T.box(cx - 1.4, cy - 1.4, 2.8, 2.8, 1, px_f3('#d8d0c0', '#c4bcac'))
    z = 1
    for k in range(3):
        s = 2.1 - k * .45
        b = T.box(cx - s / 2, cy - s / 2, s, s, 3, px_f3(wall, wall, .14), z)
        b['lf'](b['fw'] >> 1, 0, '#b8433a')
        b['lf'](b['fw'] >> 1, 1, '#b8433a')
        a = T.roof(cx - s / 2 - .4, cy - s / 2 - .4, s + .8, s + .8, 2, px_r2(roof), z + 3)
        z += 4
        if k == 2:
            T.set(a['x'], a['y'] - 1, '#c9a04a')
            T.set(a['x'], a['y'] - 2, '#c9a04a')


def _torii(C, gx, gy, opt=None):
    """`PX_OBJ.torii`。"""
    _sprite(C, gx + 1, gy + 1.6, 'torii')


def _cottage(C, gx, gy, o=None):
    """`PX_OBJ.cottage`：木架小屋 + 烟囱。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#f0e4cc'
    roof = o.get('roof') or '#c9a05a'
    dark = C['dark'] > .2
    b = T.box(gx + .5, gy + .5, 2, 2, 4, px_f3(wall, wall, .16))
    if o.get('timber') is not False:
        for k in range(4):
            b['lf'](0, k, '#7a5a3a')
            b['lf'](b['fw'] - 1, k, '#7a5a3a')
        for i in range(b['fw']):
            b['lf'](i, 3, '#7a5a3a')
    _door(C, b, 3, 3)
    b['lf'](6, 2, '#ffe08a' if dark else '#6a8ab0', dark)
    b['rf'](3, 2, '#5a6a8a')
    T.roof(gx + .2, gy + .2, 2.6, 2.6, 5, px_r2(roof), 4)
    if o.get('chimney') is not False:
        cx = iso_x(gx + 2, gy + 1.2)
        cy = iso_y(gx + 2, gy + 1.2) - 7
        T.rect(cx, cy, 1, 3, '#8a6a5a')
        _smoke(C, cx, cy - 1)


def _brickHouse(C, gx, gy, o=None):
    """`PX_OBJ.brickHouse`。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#c8785a'
    b = T.box(gx + .5, gy + .5, 2, 2, 8, px_f3(wall, wall, .2))
    _windows(C, b, [2, 5], {'step': 2})
    _door(C, b, 3, 3, '#4a3428')
    T.roof(gx + .3, gy + .3, 2.4, 2.4, 3, px_r2(o.get('roof') or '#5a5058'), 8)
    cx = iso_x(gx + 2.1, gy + 1.1)
    cy = iso_y(gx + 2.1, gy + 1.1) - 11
    T.rect(cx, cy, 1, 3, '#7a5248')
    _smoke(C, cx, cy - 1)


def _rowHouse(C, gx, gy, o=None):
    """`PX_OBJ.rowHouse`：三连排屋。"""
    T = C['T']
    for k in range(3):
        wall = '#b8644a' if k % 2 else '#c8805e'
        b = T.box(gx + k, gy + .6, 1, 1.8, 7 + k % 2, px_f3('#5a5058', wall, .2))
        _windows(C, b, [2, 5], {'step': 2})
        b['lf'](1, 0, '#4a3428')
        b['lf'](1, 1, '#4a3428')
    cx = iso_x(gx + 1.5, gy + 1)
    cy = iso_y(gx + 1.5, gy + 1) - 11
    T.rect(cx, cy, 1, 3, '#7a5248')
    _smoke(C, cx, cy - 1)


def _mudHouse(C, gx, gy, o=None):
    """`PX_OBJ.mudHouse`：土坯房（注意内部有一次 `C.r()`）。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#dcc098'
    b = T.box(gx + .4, gy + .4, 2.2, 2.2, 5, px_f3(px_mix(wall, '#ffffff', .12), wall, .16))
    _door(C, b, 3, 3, '#4a3020')
    b['lf'](7, 3, '#4a3020')
    b['rf'](3, 3, '#3a2418')
    b['rf'](6, 3, '#3a2418')
    T.box(gx + .4, gy + .4, 2.2, 2.2, 1,
          px_f3(px_mix(wall, '#ffffff', .12), px_mix(wall, '#ffffff', .06), .12), 5,
          {'crenel': o.get('crenel')})
    if C['r']() < .6:
        b2 = T.box(gx + .5, gy + .5, 1.1, 1.1, 3, px_f3(px_mix(wall, '#ffffff', .12), wall, .16), 6)
        b2['lf'](2, 1, '#4a3020')
    if o.get('awning'):
        T.box(gx + .2, gy + 2.6, 1.4, .6, 1, px_f3(o['awning'], o['awning'], .2), 4)


def _hut(C, gx, gy, o=None):
    """`PX_OBJ.hut`。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#b88a5a'
    b = T.box(gx + .85, gy + .85, 1.5, 1.5, 3, px_f3(wall, wall, .2))
    b['lf'](2, 0, '#3a2418')
    b['lf'](2, 1, '#3a2418')
    b['lf'](3, 0, '#3a2418')
    b['lf'](3, 1, '#3a2418')
    T.roof(gx + .4, gy + .4, 2.4, 2.4, 6, px_r2(o.get('roof') or '#e0b85a', .2), 3)


def _stilt(C, gx, gy, o=None):
    """`PX_OBJ.stilt`：高脚屋。"""
    T = C['T']
    for px, py in ((.6, 2.4), (2.4, 2.4), (2.4, .6)):
        x = iso_x(gx + px, gy + py)
        y = iso_y(gx + px, gy + py)
        T.rect(x, y - 4, 1, 4, '#6a4a30')
    b = T.box(gx + .5, gy + .5, 2, 2, 3, px_f3('#b8845a', '#a8744a', .2), 4)
    b['lf'](3, 0, '#4a3020')
    b['lf'](3, 1, '#4a3020')
    b['lf'](6, 1, '#4a3020')
    T.roof(gx + .1, gy + .1, 2.8, 2.8, 6, px_r2('#c9a05a', .2), 7)
    x = iso_x(gx + 1, gy + 2.5)
    y = iso_y(gx + 1, gy + 2.5)
    for k in range(4):
        T.set(x - k, y - 4 + k, '#7a5a3a')


def _tent(C, gx, gy, o=None):
    """`PX_OBJ.tent`。"""
    o = o or {}
    T = C['T']
    c = o.get('c') or '#c9a878'
    a = T.roof(gx + .5, gy + .5, 2, 2, 7, px_r2(c, .2))
    x = iso_x(gx + 1.5, gy + 2.5)
    y = iso_y(gx + 1.5, gy + 2.5)
    T.set(a['x'], a['y'] - 1, '#6a4a30')
    T.set(a['x'] - 1, a['y'] - 2, '#6a4a30')
    T.set(a['x'] + 1, a['y'] - 2, '#6a4a30')
    for k in range(3):
        T.set(x - 3, y - 2 - k, '#4a3428')
        if k < 2:
            T.set(x - 2, y - 2 - k, '#4a3428')
    if o.get('stripe'):
        for k in range(1, 6, 2):
            T.set(a['x'] - k, a['y'] + k + 1, o['stripe'])


def _cave(C, gx, gy, opt=None):
    """`PX_OBJ.cave`。"""
    T = C['T']
    rock = px_f3('#a8a4b0', '#8c8894', .2)
    b = T.box(gx, gy, 3, 3, 6, rock)
    T.box(gx + .4, gy + .3, 2.1, 2.1, 4, px_f3('#b4b0bc', '#98949f', .2), 6)
    T.box(gx + .9, gy + .7, 1, 1, 3, px_f3('#bcb8c4', '#a09ca8', .2), 10)
    for i in range(3, 8):
        for k in range(3 if (i == 3 or i == 7) else 4):
            b['lf'](i, k, '#2a2430')
    for i, k in ((1, 4), (9, 3), (10, 1)):
        b['lf'](i, k, '#78747f')
    b['rf'](4, 3, '#5f5b66')
    b['rf'](8, 2, '#5f5b66')


def _hill(C, gx, gy, o=None):
    """`PX_OBJ.hill`：梯田状小山（可带树）。"""
    o = o or {}
    T = C['T']
    top = o.get('top') or '#8fd36a'
    side = o.get('side') or '#9a7a54'
    T.box(gx, gy, 3, 3, 4, px_f3(top, side, .2))
    T.box(gx + .5, gy + .4, 2, 2, 4, px_f3(top, side, .2), 4)
    T.box(gx + 1, gy + .8, 1, 1, 3, px_f3(o.get('cap') or top, o.get('capSide') or side, .2), 8)
    if o.get('tree'):
        _sprite(C, gx + 2.2, gy + 2.2, 'pine' if o['tree'] == 'pine' else 'tree', o['tree'])


def _peak(C, gx, gy, o=None):
    """`PX_OBJ.peak`：雪顶山峰。"""
    o = o or {}
    T = C['T']
    c = o.get('c') or '#8a94b0'
    h = o.get('h') or 19
    T.roof(gx - .5, gy - .5, 4, 4, h, px_r2(c, .22))
    k = 4 * 5 / h
    T.roof(gx + 1.5 - k / 2, gy + 1.5 - k / 2, k, k, 5, px_r2('#ffffff', .1), h - 5)


def _pyramid(C, gx, gy, o=None):
    """`PX_OBJ.pyramid`。"""
    o = o or {}
    T = C['T']
    s = o.get('s') or 4
    T.roof(gx, gy, s, s, s * 3.3, px_r2(o.get('c') or '#ecc880', .2))
    if s > 3:
        cx = iso_x(gx + s / 2, gy + s / 2)
        cy = iso_y(gx + s / 2, gy + s / 2) - s * 3.3 + 2
        k = 3
        while k < s * 3:
            T.set(cx - k * .6, cy + k, '#d8b468')
            k += 3


def _ziggurat(C, gx, gy, o=None):
    """`PX_OBJ.ziggurat`。"""
    o = o or {}
    T = C['T']
    c = o.get('c') or '#d4a86a'
    cs = [c, px_mix(c, '#ffffff', .1), px_mix(c, '#ffffff', .18)]
    z = 0
    for k in range(3):
        s = 4 - k * 1.1
        off = k * .55
        b = T.box(gx + off, gy + off, s, s, 3, px_f3(px_mix(cs[k], '#ffffff', .15), cs[k], .2), z)
        for q in range(3):
            b['lf']((b['fw'] >> 1) - 1, q, '#f0d8a8')
            b['lf'](b['fw'] >> 1, q, '#f0d8a8')
        z += 3
    t = T.box(gx + 1.6, gy + 1.6, .8, .8, 3, px_f3('#8ab8d8', '#6a98c0', .2), z)
    t['lf'](1, 0, '#3a2a2a')
    t['lf'](1, 1, '#3a2a2a')


def _stepPyramid(C, gx, gy, opt=None):
    """`PX_OBJ.stepPyramid`。"""
    T = C['T']
    z = 0
    for k in range(4):
        s = 4 - k * .85
        off = k * .425
        c = '#a4a894' if k % 2 else '#b0b4a0'
        b = T.box(gx + off, gy + off, s, s, 3, px_f3(px_mix(c, '#ffffff', .14), c, .22), z)
        for q in range(3):
            b['lf']((b['fw'] >> 1) - 1, q, '#d4d8c4')
            b['lf'](b['fw'] >> 1, q, '#d4d8c4')
        z += 3
    t = T.box(gx + 1.55, gy + 1.55, .9, .9, 3, px_f3('#c8584a', '#b8483c', .2), z)
    t['lf'](1, 0, '#2a2420')
    t['lf'](1, 1, '#2a2420')
    t['lf'](2, 0, '#2a2420')


def _temple(C, gx, gy, o=None):
    """`PX_OBJ.temple`：希腊神庙。"""
    o = o or {}
    T = C['T']
    T.box(gx - .1, gy + .3, 3.2, 2.4, 1, px_f3('#ece6d8', '#d8d2c4', .14))
    T.box(gx + .05, gy + .45, 2.9, 2.1, 1, px_f3('#f4f0e6', '#e0dace', .14), 1)
    b = T.box(gx + .3, gy + .7, 2.4, 1.6, 6, px_f3('#f4f0e6', '#b8b0a0', .2), 2)
    for i in range(b['fw']):
        if i % 3 == 0:
            for k in range(6):
                b['lf'](i, k, '#fbf8f0')
    for i in range(b['rw']):
        if i % 3 == 0:
            for k in range(6):
                b['rf'](i, k, '#dcd6c8')
    T.box(gx + .2, gy + .6, 2.6, 1.8, 1, px_f3('#f4f0e6', '#ece6d8', .14), 8)
    T.roof(gx + .2, gy + .6, 2.6, 1.8, 3, px_r2(o.get('roof') or '#e8e2d4', .16), 9)


def _church(C, gx, gy, o=None):
    """`PX_OBJ.church`。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#e4dccc'
    roof = o.get('roof') or '#7a5a4a'
    dark = C['dark'] > .2
    b = T.box(gx + .3, gy + .8, 2.4, 1.6, 6, px_f3(wall, wall, .16))
    for i in (2, 5, 8):
        b['lf'](i, 2, '#ffe08a' if dark else '#6a8ab0', dark)
        b['lf'](i, 3, '#ffe08a' if dark else '#6a8ab0', dark)
    T.roof(gx + .1, gy + .6, 2.8, 2, 4, px_r2(roof), 6)
    t = T.box(gx + .3, gy + 1.4, 1, 1, 12, px_f3(wall, wall, .16))
    t['lf'](1, 0, '#4a3428')
    t['lf'](1, 1, '#4a3428')
    t['lf'](2, 0, '#4a3428')
    t['lf'](2, 1, '#4a3428')
    t['lf'](2, 8, '#4a3428')
    t['lf'](1, 8, '#4a3428')
    a = T.roof(gx + .15, gy + 1.25, 1.3, 1.3, 7, px_r2(roof), 12)
    T.set(a['x'], a['y'] - 1, '#c9a04a')
    T.set(a['x'], a['y'] - 2, '#c9a04a')
    T.set(a['x'] - 1, a['y'] - 2, '#c9a04a')
    T.set(a['x'] + 1, a['y'] - 2, '#c9a04a')
    T.set(a['x'], a['y'] - 3, '#c9a04a')


def _castle(C, gx, gy, o=None):
    """`PX_OBJ.castle`：主楼 + 塔楼 + 角塔 + 旗。"""
    o = o or {}
    T = C['T']
    st = o.get('c') or '#b4b0ac'
    b = T.box(gx, gy + .3, 3, 2.7, 6, px_f3(px_mix(st, '#ffffff', .12), st, .2), 0, {'crenel': True})
    for k in range(4):
        b['lf'](5, k, '#3a2a24')
        b['lf'](6, k, '#3a2a24')
    b['lf'](4, 0, '#3a2a24')
    b['lf'](4, 1, '#3a2a24')
    b['lf'](7, 0, '#3a2a24')
    b['lf'](7, 1, '#3a2a24')
    b['lf'](2, 3, '#4a4450')
    b['lf'](10, 3, '#4a4450')
    b['rf'](3, 3, '#3a3440')
    b['rf'](7, 3, '#3a3440')
    k2 = T.box(gx + .9, gy + .9, 1.3, 1.3, 13,
               px_f3(px_mix(st, '#ffffff', .18), px_mix(st, '#ffffff', .06), .2), 0, {'crenel': True})
    k2['lf'](2, 9, '#4a4450')
    k2['rf'](2, 9, '#3a3440')
    t = T.box(gx - .1, gy + 2.3, .9, .9, 9,
              px_f3(px_mix(st, '#ffffff', .18), px_mix(st, '#ffffff', .06), .2), 0, {'crenel': True})
    t['lf'](1, 6, '#4a4450')
    _flag(C, _js_round(k2['topX']), _js_round(k2['topY']) - 6, o.get('flag') or '#d8433a')


def _mosque(C, gx, gy, o=None):
    """`PX_OBJ.mosque`：穹顶 + 宣礼塔。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#ecdcb8'
    dome = o.get('dome') or '#4aa8b8'
    b = T.box(gx + .3, gy + .3, 2.4, 2.4, 5, px_f3(px_mix(wall, '#ffffff', .14), wall, .16))
    for k in range(4):
        b['lf'](4, k, '#5a4030')
        b['lf'](5, k, '#5a4030')
    for i in (3, 6):
        for k in range(3):
            b['lf'](i, k, '#5a4030')
    b['lf'](1, 3, '#4a6a8a')
    b['lf'](8, 3, '#4a6a8a')
    b['rf'](3, 3, '#3a5a7a')
    b['rf'](6, 3, '#3a5a7a')
    tx = _js_round(b['topX'])
    ty = _js_round(b['topY'])
    T.oval(tx, ty - 2, 4, 4, dome, px_mix(dome, '#2a2440', .22))
    T.set(tx - 1, ty - 5, px_mix(dome, '#ffffff', .4))
    T.rect(tx, ty - 8, 1, 2, '#e8c048')
    if o.get('minaret') is not False:
        m = T.box(gx + 2.5, gy + 2.5, .6, .6, 14, px_f3(px_mix(wall, '#ffffff', .14), wall, .16))
        a = T.roof(gx + 2.35, gy + 2.35, .9, .9, 3, px_r2(dome), 14)
        T.set(a['x'], a['y'] - 1, '#e8c048')
        m['lf'](1, 10, '#5a4030')


def _shikhara(C, gx, gy, o=None):
    """`PX_OBJ.shikhara`：印度塔庙。"""
    o = o or {}
    T = C['T']
    c = o.get('c') or '#d8a070'
    b = T.box(gx + .3, gy + .3, 2.4, 2.4, 4, px_f3(px_mix(c, '#ffffff', .14), c, .2))
    for k in range(3):
        b['lf'](4, k, '#4a2a1c')
        b['lf'](5, k, '#4a2a1c')
    z = 4
    for k in range(5):
        s = 1.9 - k * .33
        T.box(gx + 1.5 - s / 2, gy + 1.5 - s / 2, s, s, 2,
              px_f3(px_mix(c, '#ffffff', .2), c if k % 2 else px_mix(c, '#ffffff', .1), .2), z)
        z += 2
    x = iso_x(gx + 1.5, gy + 1.5)
    y = iso_y(gx + 1.5, gy + 1.5) - z
    T.rect(x - 1, y - 1, 2, 1, '#e8c048')
    T.set(x, y - 2, '#e8c048')


def _stupa(C, gx, gy, opt=None):
    """`PX_OBJ.stupa`。"""
    T = C['T']
    b = T.box(gx + .3, gy + .3, 2.4, 2.4, 2, px_f3('#fbf7ee', '#e8e2d4', .14))
    T.box(gx + .7, gy + .7, 1.6, 1.6, 1, px_f3('#fbf7ee', '#e8e2d4', .14), 2)
    x = _js_round(b['topX'])
    y = _js_round(b['topY'])
    T.oval(x, y - 3, 4, 3, '#fbf7ee', '#dcd6c8')
    T.rect(x - 1, y - 8, 2, 2, '#e8e2d4')
    for k in range(4):
        T.set(x, y - 9 - k, '#e8c048')


def _factory(C, gx, gy, o=None):
    """`PX_OBJ.factory`：厂房 + 烟囱。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#9a6a5a'
    b = T.box(gx, gy + .5, 3, 2, 6, px_f3('#6a6068', wall, .2))
    _windows(C, b, [2, 3], {'step': 3})
    _door(C, b, 5, 2, '#3a2a2a')
    for k in range(3):
        T.roof(gx + k, gy + .5, 1, 2, 2, ['#7a7078', '#5a5058'], 6)
    ch = T.box(gx + 2.2, gy + .7, .6, .6, 15, px_f3('#8a5a4c', '#8a5a4c', .2))
    ch['lf'](0, 13, '#d8d0c8')
    ch['lf'](1, 13, '#d8d0c8')
    ch['rf'](0, 13, '#b8b0a8')
    ch['rf'](1, 13, '#b8b0a8')
    _smoke(C, _js_round(ch['topX']), _js_round(ch['topY']) - 1)


def _apartment(C, gx, gy, o=None):
    """`PX_OBJ.apartment`。"""
    o = o or {}
    T = C['T']
    wall = o.get('wall') or '#e8e0d8'
    h = o.get('h') or 15
    b = T.box(gx + .4, gy + .4, 2.2, 2.2, h, px_f3('#a89a94', wall, .16))
    _windows(C, b, [k for k in (2, 5, 8, 11) if k < h - 1], {'step': 2, 'glass': '#6aa8d8'})
    _door(C, b, 4, 2, '#5a4a4a')
    T.box(gx + 1, gy + 1, .6, .6, 2, px_f3('#b8aaa4', '#988a84', .2), h)


def _tower(C, gx, gy, o=None):
    """`PX_OBJ.tower`：玻璃塔楼（夜间随机亮灯）。"""
    o = o or {}
    T = C['T']
    h = o.get('h') or 22
    c = o.get('c') or '#7a9ac8'
    b = T.box(gx + .5, gy + .5, 2, 2, h, px_f3(px_mix(c, '#ffffff', .3), c, .24))
    k = 1
    while k < h - 1:
        for i in range(b['fw']):
            lit = C['dark'] > .2 and C['r']() < .45
            b['lf'](i, k, '#ffe9a8' if lit else px_mix(c, '#ffffff', .28 if i % 3 else .5), lit)
        for i in range(b['rw']):
            lit = C['dark'] > .2 and C['r']() < .35
            b['rf'](i, k, '#f0c868' if lit else px_mix(c, '#1a2040', .1 if i % 3 else .28), lit)
        k += 2
    x = _js_round(b['topX'])
    y = _js_round(b['topY'])
    T.rect(x, y - 4, 1, 4, '#5a5a68')
    C['anim'].append(lambda B, t: B.raw(x, y - 5, '#ff5a5a') if _js_mod(math.floor(t * 1.2), 2) else None)


def _farmhouse(C, gx, gy, o=None):
    """`PX_OBJ.farmhouse`。"""
    o = o or {}
    T = C['T']
    dark = C['dark'] > .2
    b = T.box(gx + .5, gy + .5, 2, 2, 4, px_f3('#f8f4ec', '#f0ece4', .16))
    _door(C, b, 3, 3, '#6a4a30')
    b['lf'](6, 2, '#ffe08a' if dark else '#6aa8d8', dark)
    b['rf'](3, 2, '#5a8ab8')
    T.roof(gx + .25, gy + .25, 2.5, 2.5, 5, px_r2(o.get('roof') or '#c8544a'), 4)
    cx = iso_x(gx + 2, gy + 1.2)
    cy = iso_y(gx + 2, gy + 1.2) - 7
    T.rect(cx, cy, 1, 3, '#8a6a5a')
    _smoke(C, cx, cy - 1)


def _barn(C, gx, gy, opt=None):
    """`PX_OBJ.barn`：谷仓 + 筒仓。"""
    T = C['T']
    b = T.box(gx + .4, gy + .6, 2.2, 1.8, 5, px_f3('#b8483c', '#b8483c', .22))
    for k in range(4):
        b['lf'](3, k, '#f4ecd8')
        b['lf'](6, k, '#f4ecd8')
    for i in range(3, 7):
        b['lf'](i, 3, '#f4ecd8')
    b['lf'](4, 0, '#6a2a24')
    b['lf'](5, 0, '#6a2a24')
    b['lf'](4, 1, '#6a2a24')
    b['lf'](5, 1, '#6a2a24')
    T.roof(gx + .2, gy + .4, 2.6, 2.2, 4, px_r2('#6a6470'), 5)
    s = T.box(gx + 2.5, gy + 2.3, .7, .7, 9, px_f3('#d8dce4', '#c4c8d4', .2))
    T.oval(_js_round(s['topX']), _js_round(s['topY']) - 1, 1, 1, '#e4e8f0', '#b4b8c4')


def _windmill(C, gx, gy, o=None):
    """`PX_OBJ.windmill`：转动的风车。"""
    T = C['T']
    b = T.box(gx + 1, gy + 1, 1.2, 1.2, 9, px_f3('#f4ecdc', '#ece4d4', .18))
    b['lf'](2, 0, '#5a3828')
    b['lf'](2, 1, '#5a3828')
    b['lf'](2, 5, '#5a6a8a')
    T.roof(gx + .85, gy + .85, 1.5, 1.5, 3, px_r2('#8a5a4a'), 9)
    x = iso_x(gx + 1, gy + 2.2) + 2
    y = iso_y(gx + 1, gy + 2.2) - 9
    arms_set = (((1, 0), (0, 1), (-1, 0), (0, -1)), ((1, 1), (-1, 1), (-1, -1), (1, -1)))

    def step(B, t):
        f = int(_js_mod(math.floor(t * 3), 4))
        c = '#6a4a30'
        s = '#f4ecd8'
        for dx, dy in arms_set[f % 2]:
            ox = (1 if dy else 0) * (0 if dx else 1)   # 竖直臂向右补一格
            oy = (1 if dx else 0) * (0 if dy else 1)   # 水平臂向下补一格
            for k in range(1, 5):
                B.raw(x + dx * k, y + dy * k, c)
                if k > 1:
                    B.raw(x + dx * k + ox, y + dy * k + oy, s)
        B.raw(x, y, '#3a2a2a')

    C['anim'].append(step)


def _moai(C, gx, gy, opt=None):
    """`PX_OBJ.moai`。"""
    T = C['T']
    b = T.box(gx + .3, gy + .3, .8, .8, 9, px_f3('#8c8c94', '#7a7a84', .24))
    for i in range(b['fw']):
        b['lf'](i, 6, '#4a4a54')
    b['lf'](2, 5, '#4a4a54')
    b['lf'](2, 4, '#94949c')
    b['lf'](1, 2, '#4a4a54')
    b['lf'](2, 2, '#4a4a54')
    T.box(gx + .25, gy + .25, .9, .9, 1, px_f3('#a0584a', '#904838', .2), 9)


def _obelisk(C, gx, gy, opt=None):
    """`PX_OBJ.obelisk`。"""
    T = C['T']
    T.box(gx + .1, gy + .1, .8, .8, 1, px_f3('#e0c890', '#c8b078', .2))
    b = T.box(gx + .3, gy + .3, .45, .45, 12, px_f3('#f0d8a0', '#e0c488', .22), 1)
    T.roof(gx + .3, gy + .3, .45, .45, 2, px_r2('#e8c048'), 13)
    for k in (3, 6, 9):
        b['lf'](0, k, '#b89858')


def _sphinx(C, gx, gy, opt=None):
    """`PX_OBJ.sphinx`。"""
    T = C['T']
    T.box(gx, gy + .3, 2, .9, 2, px_f3('#e8c880', '#d8b468', .2))
    h = T.box(gx, gy + .9, .8, .6, 5, px_f3('#f0d090', '#e0bc74', .2))
    h['lf'](1, 3, '#5a4030')
    T.box(gx - .05, gy + .85, .9, .7, 1, px_f3('#e8b830', '#4a6ab8', .2), 5)


def _ruins(C, gx, gy, opt=None):
    """`PX_OBJ.ruins`。"""
    T = C['T']
    for dx, dy, h in ((0, .6, 7), (.9, .6, 4), (1.8, .6, 6)):
        T.box(gx + dx, gy + dy, .5, .5, h, px_f3('#f4f0e6', '#e4dfd2', .18))
    T.box(gx, gy + .6, 1.4, .5, 1, px_f3('#f4f0e6', '#e4dfd2', .18), 7)


def _well(C, gx, gy, opt=None):
    """`PX_OBJ.well`。"""
    T = C['T']
    b = T.box(gx + .15, gy + .15, .7, .7, 2, px_f3('#3a5a8a', '#a8a4a0', .2))
    tx = _js_round(b['topX'])
    ty = _js_round(b['topY'])
    T.rect(tx - 2, ty - 4, 1, 4, '#6a4a30')
    T.rect(tx + 2, ty - 4, 1, 4, '#6a4a30')
    T.rect(tx - 2, ty - 5, 5, 1, '#8a5a3a')


def _haystack(C, gx, gy, opt=None):
    """`PX_OBJ.haystack`。"""
    C['T'].shadow(iso_x(gx + .5, gy + .5), iso_y(gx + .5, gy + .5) + 1, 3)
    C['T'].roof(gx, gy, 1, 1, 4, px_r2('#f0d070', .18))


def _stall(C, gx, gy, o=None):
    """`PX_OBJ.stall`：带遮阳篷的小摊（会抽一次随机色）。"""
    o = o or {}
    T = C['T']
    b = T.box(gx + .1, gy + .2, .9, .6, 2, px_f3('#b8845a', '#a8744a', .2))
    b['lf'](1, 1, '#e85a5a')
    b['lf'](2, 1, '#f0b83a')
    x0 = iso_x(gx + .1, gy + .8)
    y0 = iso_y(gx + .1, gy + .8)
    T.rect(x0, y0 - 5, 1, 5, '#6a4a30')
    T.rect(iso_x(gx + 1, gy + .8) - 1, iso_y(gx + 1, gy + .8) - 5, 1, 5, '#6a4a30')
    c = o.get('c') or px_pick(C['r'], ['#d8433a', '#4a8ad8', '#e8a030'])
    t = T.box(gx - .1, gy, 1.3, 1, 1, px_f3(c, '#fbf7ee', .1), 5)
    for i in range(0, t['fw'], 2):
        t['lf'](i, 0, c)


def _boat(C, gx, gy, o=None):
    """`PX_OBJ.boat`：起伏的小船（动画）。"""
    o = o or {}
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    sail = o.get('sail') or '#f4f0e6'
    rows = ['....m..', '...sm..', '..ssm..', '.sssm..', '....m..', 'hhhhhhh', '.hhhhh.']
    pal = {'m': '#6a4a30', 's': sail, 'h': '#8a5a3a'}

    def step(B, t):
        b = int(_js_mod(math.floor(t * 1.5 + gx), 2))
        B.stamp(rows, x - 3, y - 6 + b, pal)
        B.raw(x - 4, y + 1, '#a8d8f0')
        B.raw(x + 4, y + 1, '#a8d8f0')

    C['anim'].append(step)


def _wall(C, gx, gy, o=None):
    """`PX_OBJ.wall`：城墙。"""
    o = o or {}
    for i in range(o.get('n') or 0):
        tower = i % 4 == 1
        C['T'].box(gx + i, gy, 1, .7, 6 if tower else 4, px_f3('#c8b89a', '#b8a88a', .2), 0, {'crenel': True})


def _fence(C, gx, gy, o=None):
    """`PX_OBJ.fence`。"""
    o = o or {}
    T = C['T']
    for i in range(o.get('n') or 0):
        x = iso_x(gx + i + .5, gy)
        y = iso_y(gx + i + .5, gy)
        T.rect(x, y - 2, 1, 2, '#a87a4a')
        T.set(x + 1, y - 1, '#c49a6a')
        T.set(x + 2, y, '#c49a6a')
        T.set(x - 1, y - 2, '#c49a6a')


def _flowers(C, gx, gy, opt=None):
    """`PX_OBJ.flowers`：三朵随机色的花。"""
    T = C['T']
    r = C['r']
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    for _k in range(3):
        dx = math.floor(r() * 7) - 3
        dy = math.floor(r() * 3) - 1
        T.set(x + dx, y + dy, px_pick(r, ['#ffffff', '#ff9ab8', '#ffe066', '#ff7a6a']))
        T.set(x + dx, y + dy + 1, '#4f9e38')


def _reeds(C, gx, gy, opt=None):
    """`PX_OBJ.reeds`。"""
    T = C['T']
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    for dx in (-2, 0, 2):
        T.rect(x + dx, y - 3, 1, 3, '#5a9a44')
        T.set(x + dx, y - 4, '#8a5a3a')


def _lotus(C, gx, gy, opt=None):
    """`PX_OBJ.lotus`。"""
    T = C['T']
    x = iso_x(gx + .5, gy + .5)
    y = iso_y(gx + .5, gy + .5)
    T.rect(x - 1, y, 3, 1, '#5aae5a')
    T.set(x, y - 1, '#ffa8c8')
    T.rect(x + 3, y + 1, 2, 1, '#5aae5a')


PX_OBJ = {
    'sprite': _sprite, 'windows': _windows, 'door': _door, 'smoke': _smoke, 'fire': _fire,
    'flag': _flag, 'eastHouse': _eastHouse, 'pagoda': _pagoda, 'torii': _torii,
    'cottage': _cottage, 'brickHouse': _brickHouse, 'rowHouse': _rowHouse, 'mudHouse': _mudHouse,
    'hut': _hut, 'stilt': _stilt, 'tent': _tent, 'cave': _cave, 'hill': _hill, 'peak': _peak,
    'pyramid': _pyramid, 'ziggurat': _ziggurat, 'stepPyramid': _stepPyramid, 'temple': _temple,
    'church': _church, 'castle': _castle, 'mosque': _mosque, 'shikhara': _shikhara, 'stupa': _stupa,
    'factory': _factory, 'apartment': _apartment, 'tower': _tower, 'farmhouse': _farmhouse,
    'barn': _barn, 'windmill': _windmill, 'moai': _moai, 'obelisk': _obelisk, 'sphinx': _sphinx,
    'ruins': _ruins, 'well': _well, 'haystack': _haystack, 'stall': _stall, 'boat': _boat,
    'wall': _wall, 'fence': _fence, 'flowers': _flowers, 'reeds': _reeds, 'lotus': _lotus,
}

# 这些小景直接按名字画像素图（原版用 for 循环批量挂到 PX_OBJ 上）
for _name in ('tree', 'pine', 'cypress', 'palm', 'bamboo', 'acacia', 'baobab', 'cactus',
              'bush', 'rock', 'lamp', 'pole', 'llama', 'lantern', 'column', 'cow'):
    PX_OBJ[_name] = (lambda n: lambda C, gx, gy, opt=None: _sprite(C, gx, gy, n))(_name)
PX_OBJ['blossom'] = lambda C, gx, gy, opt=None: _sprite(C, gx, gy, 'tree', 'blossom')
PX_OBJ['autumn'] = lambda C, gx, gy, opt=None: _sprite(C, gx, gy, 'tree', 'autumn')

del _name


# ---------------------------------------------------------------- 文化键（pxCulture）
_RE_ROLE_RURAL = re.compile('农|牧|渔|采集|猎')
_RE_ROLE_FARM = re.compile('农|耕|渔|牧')
_RE_RURAL_ANY = re.compile('农|耕')
_RE_FISH = re.compile('渔')
_RE_SOLDIER = re.compile('兵|士卒|武士|卫|军')
_RE_HERD = re.compile('牧|猎')
_RE_SCHOLAR = re.compile('书|学|师|文|僧|吏')
_RE_SPORT = re.compile('SOCCER|BASKETBALL|TENNIS|ATHLETE|CRICKET|BOXER|SWIMMER|FOOTBALL')
_RE_PAINTER = re.compile('PAINTER|SCULPTOR|COMIC|ARCHITECT|DESIGNER')
_RE_MUSIC = re.compile('COMPOSER|MUSICIAN|SINGER')
_RE_WRITER = re.compile('WRITER|JOURNALIST|PHILOSOPHER|HISTORIAN')
_RE_MEDIC = re.compile('CHEMIST|BIOLOGIST|PHYSICIAN')
_RE_SCIENCE = re.compile('PHYSICIST|INVENTOR|ENGINEER|MATHEMATICIAN|ASTRONOMER|COMPUTER')
_RE_ZHUGE = re.compile('诸葛亮')


def culture(person: dict) -> str:
    """`pxCulture(p)`：人物 → 场景/服饰文化键（37 种）。"""
    if person['id'] == CHIANG_ID and person['year'] >= 1912:
        return 'republic'
    k = person['profile']
    y = person['year']
    c = (person.get('historical') or {}).get('country')
    role = person.get('role') or ''
    if y >= 1945:
        return 'modernRural' if _RE_ROLE_RURAL.search(role) else 'modern'
    if k == 'early' or y < -8000:
        return 'stone'
    if c == 'KR' or c == 'KP' or k == 'korea':
        return 'korea'
    if k == 'eastafrica':
        return 'eastafrica'
    if k in ('vietnam', 'thai', 'filipino'):
        return 'seasia'
    if k == 'southasiaMuslim':
        return 'india'
    if k == 'turkish':
        return 'ottoman' if 1450 <= y < 1923 else 'arab'
    if c == 'JP' or k == 'japan':
        return 'interwar' if y >= 1890 else 'japan'
    if k in ('chinaEarly', 'chinaImperial', 'chinaModern'):
        return 'republic' if y >= 1912 else ('qing' if y >= 1645 else 'china')
    if k in ('india', 'tamil'):
        return 'india'
    if k in ('southeast', 'indoModern'):
        return 'seasia'
    if k == 'westAncient':
        return 'mesopotamia'
    if k in ('iran', 'persian'):
        return 'persia'
    if k == 'west':
        return 'ottoman' if 1450 <= y < 1923 else 'arab'
    if k == 'swahili':
        return 'swahili'
    if k == 'africa':
        return 'eastafrica' if person['region'] == '东非' else 'westafrica'
    if k == 'egypt':
        return 'egypt'
    if k == 'nileLate':
        return 'classical' if y < 400 else 'arab'
    if k == 'mediterranean':
        return 'classical' if y < 500 else 'medieval'
    if k == 'americaEarly':
        return 'mesoamerica'
    if k == 'andes':
        return 'andes'
    if k == 'ocean':
        return 'oceania'
    if y < 1500:
        return 'medieval'
    if y < 1690:
        return 'renaissance'
    if y < 1800:
        return 'georgian'
    if y < 1914:
        return 'victorian'
    return 'interwar'


# ---------------------------------------------------------------- 人物模板（pxFigure）
_DARK_HAIR = ['#2a2228', '#3a2a2a', '#2a2228', '#33262a']
_LIGHT_HAIR = ['#3a2a2a', '#6a4630', '#9a5236', '#c89a4a', '#e0c070', '#b85a34', '#4a3428']
_NO_BALD = ('bald', 'turban', 'hood', 'nemes', 'helmet', 'scarf', 'topknot')
_TRIM = ['#fbf7ee', '#f0c040', '#3a4a7a', '#b8283a', '#fbf7ee']
_LEGS = ['#4a6aa8', '#5a4a44', '#3a3a48', '#8a7a5a']
_BEARD_CULTURES = ('arab', 'persia', 'ottoman', 'mesopotamia', 'medieval', 'classical', 'china', 'victorian')
_SCROLL_CULTURES = ('china', 'qing', 'japan', 'korea', 'classical', 'medieval', 'arab', 'persia', 'india')
_SPEAR_CULTURES = ('china', 'japan', 'korea')


def figure(person: dict) -> dict:
    """`pxFigure(p)`：头部/身体/帽子/手持物/配色/胡须 等模板。"""
    r = random_for(person['id'], 0x7f3a91c5)
    cult = culture(person)
    ageY = person['age'] / 12
    male = not person['female']
    H = person.get('historical')
    cat = H.get('categoryIndex') if H else None
    occ = (H.get('occupation') if H else None) or ''
    role = person.get('role') or ''
    region = person['region']
    profile = person['profile']
    year = person['year']
    D = PX_DRESS.get(cult) or PX_DRESS['modern']
    skin = px_pick(r, PX_SKIN.get(region) or PX_SKIN['欧洲'])
    dark_hair = (region != '欧洲'
                 and not (region == '美洲' and profile in ('north', 'spanish'))
                 and not (region == '大洋洲' and profile == 'north'))
    hair = px_pick(r, _DARK_HAIR if dark_hair else _LIGHT_HAIR)
    gray_roll = r()
    if ageY >= 68 or (ageY >= 52 and gray_roll < (ageY - 48) / 22):
        hair = '#eceaf0' if ageY >= 66 else '#a8a4b0'
    head = px_pick(r, D[0] if male else D[1])
    body = px_pick(r, D[2] if male else D[3])
    group = px_pick(r, D[4])
    cloth = px_pick(r, PX_CLOTH[group])
    trim = px_pick(r, _TRIM)
    legs = px_pick(r, _LEGS)
    accent = px_pick(r, PX_CLOTH['bright'])
    hat = None
    item = None
    if ageY >= 40 and male and head not in _NO_BALD and r() < (ageY - 35) / 90:
        head = 'bald'
    for spec in D[5]:
        name = spec[0]
        chance = spec[1]
        cond = spec[2] if len(spec) > 2 else None
        if cond == 'farm' and not _RE_ROLE_FARM.search(role):
            continue
        if r() < chance:
            hat = name
            break
    if cult == 'georgian' and male and H and cat != 3:
        hat = 'wig'
    # ---- 身份/职业决定手里拿什么 ----
    pre = year < 1900
    if H:
        if cat == 2 and year < 1800 and profile not in ('north', 'spanish'):
            hat = 'laurel' if (cult == 'classical' and male) else 'crown'
            if cult == 'egypt' and male:
                head = 'nemes'
                hat = None
            cloth = px_pick(r, PX_CLOTH['royal'])
            trim = '#f0c040'
            if body in ('bare', 'wrap'):
                body = 'robe'
        elif cat == 3:
            if pre:
                head = 'helmet'
                body = 'armor'
                item = 'spear' if cult in _SPEAR_CULTURES else 'sword'
                hat = None
            else:
                cloth = px_pick(r, ['#5a6a4a', '#4a5a7a', '#6a6a5a'])
                hat = 'flatcap'
        elif cat == 5:
            cloth = px_pick(r, [*PX_CLOTH['plain'], *PX_CLOTH['white'], '#e8923a', '#8a2a3a'])
            if body not in ('robe', 'toga'):
                body = 'robe'
            item = 'staff'
            hat = None
        elif cat == 1:
            item = 'scroll'
        elif cat == 4:
            item = 'scroll' if pre else None
        if _RE_SPORT.search(occ):
            body = 'shirt'
            cloth = px_pick(r, PX_CLOTH['bright'])
            legs = '#fbf7ee'
            item = 'ball'
            hat = None
        elif _RE_PAINTER.search(occ):
            item = 'palette'
        elif _RE_MUSIC.search(occ):
            item = 'lyre' if cult == 'classical' else 'note'
        elif _RE_WRITER.search(occ):
            item = 'scroll' if (pre and cult in _SCROLL_CULTURES) else 'book'
        elif _RE_MEDIC.search(occ):
            item = 'scroll' if year < 1600 else 'flask'
        elif _RE_SCIENCE.search(occ) or (cat == 0 and not item):
            item = 'scroll' if year < 1600 else 'slate'
        if H.get('qid') == 'Q8581' or _RE_ZHUGE.search(person.get('name') or ''):
            item = 'fan'
    elif ageY >= 14:
        if _RE_RURAL_ANY.search(role):
            item = 'hoe'
        elif _RE_FISH.search(role):
            item = 'rod'
        elif _RE_SOLDIER.search(role):
            item = 'spear'
            if pre and year > -3000:
                head = 'helmet'
                body = 'armor'
                hat = None
        elif _RE_HERD.search(role):
            item = 'spear' if pre else 'staff'
        elif _RE_SCHOLAR.search(role) and pre:
            item = 'scroll'
    if ageY >= 70 and not item:
        item = 'cane'
    if person['id'] == CHIANG_ID and ageY >= 24:
        head = 'bald'
        body = 'suit'
        cloth = '#59634a'
        trim = '#c5b28a'
        legs = '#454d3b'
        hat = None
        item = 'cane' if ageY >= 70 else None
    buffett = person['id'] == BUFFETT_ID and ageY >= 24
    if buffett:
        head = 'crop'
        body = 'suit'
        cloth = '#293c58'
        trim = '#b83b50'
        legs = '#2a344b'
        hat = None
        item = 'book'
    # ---- 组装 ----
    beard = False
    if ageY < 1.5:
        rows = [*PX_HEADS['bald'][1:], *PX_BODIES['baby']]
        hat = None
        item = None
        head = 'bald'
    elif ageY < 12:
        if head in ('helmet', 'turban', 'nemes', 'bald'):
            head = 'crop' if male else 'tails'
        if head == 'topknot' or head == 'bun':
            head = 'crop' if male else 'tails'
        rows = [*PX_HEADS[head],
                *(PX_BODIES['childBare'] if body in ('bare', 'wrap') else PX_BODIES['child'])]
        if hat != 'conical' and hat != 'straw':
            hat = None
        item = None
    else:
        rows = [*PX_HEADS[head], *PX_BODIES[body]]
        beard = male and ageY >= 24 and r() < (
            (.55 if cult in _BEARD_CULTURES else .2) + (.2 if ageY >= 55 else 0))
    if person['id'] == CHIANG_ID or buffett:
        beard = False
    full = [row + row[::-1] for row in rows]
    if buffett:
        full[5] = 'ksggssggsk'
        full[6] = 'ksgeggegsk'
        full[7] = 'ksggssggsk'
    if head in ('scarf', 'hood', 'turban'):
        head_cloth = px_pick(r, [*PX_CLOTH[group], *PX_CLOTH['white']])
    elif head == 'nemes':
        head_cloth = '#e8b830'
    else:
        head_cloth = '#aab4c0'
    pal = {'k': '#3b2433', 'h': hair, 'H': px_mix(hair, '#ffffff', .22), 's': skin,
           'S': px_mix(skin, '#b8604a', .25), 'e': '#3b2433', 'p': px_mix(skin, '#ff7a8a', .45),
           'a': head_cloth,
           'A': '#3a5aa8' if head == 'nemes' else px_mix(head_cloth, '#ffffff', .3),
           'c': cloth, 'C': px_mix(cloth, '#3b2433', .16), 'd': trim, 't': legs, 'o': '#5a4038'}
    if body == 'armor':
        pal['a'] = '#aab4c0'
        pal['A'] = '#d8e0e8'
        if head != 'helmet':
            pal['a'] = '#aab4c0'
    if buffett:
        pal['g'] = '#514442'
        pal['s'] = '#f2be94'
        pal['p'] = '#d99479'
    if ageY < 1.5:
        pal['h'] = skin
    return {'full': full, 'pal': pal, 'hat': hat, 'item': item, 'beard': beard, 'hair': hair,
            'accent': accent, 'culture': cult, 'headRows': 8 if ageY < 1.5 else 9,
            'baby': ageY < 1.5, 'ageY': ageY, 'headStyle': head}


# ---------------------------------------------------------------- 地面格（pxGroundKind）
def px_ground_kind(S, cx, cy) -> str:
    """`pxGroundKind(S,cx,cy)`：某个等距格子的地面种类。"""
    m = S.get('mods') or ()
    g = S['g']
    if 'sea' in m:
        if cx + cy <= 8:
            return 'w'
        if cx + cy == 9:
            return 's'
    if 'river' in m and (cx + cy == 17 or cx + cy == 18):
        return 'w'
    if 'pondR' in m and (cx - 13.6) ** 2 + (cy - 6.8) ** 2 < 2.9:
        return 'w'
    if 'pondL' in m and (cx - 6.8) ** 2 + (cy - 13.6) ** 2 < 2.9:
        return 'w'
    if 'road' in m and (cy == 12 or cy == 13):
        return 'a'
    if 'plaza' in m and abs(cx - 10) <= 2 and abs(cy - 10) <= 2:
        return 't' if g in ('p', 'k') else 'p'
    if 'path' in m and cx == 10 and cy < 10:
        return 't'
    if cx >= 12 and 9 <= cy <= 14:
        if 'fieldR' in m:
            return 'f'
        if 'paddyR' in m:
            return 'r'
    if cy >= 12 and 6 <= cx <= 10:
        if 'fieldL' in m:
            return 'f'
        if 'paddyL' in m:
            return 'r'
    return g


# ---------------------------------------------------------------- 场景构建（pxBuild）
_SMALL_NEAR = ('stall', 'well', 'haystack', 'obelisk', 'moai', 'fire')
_NO_MID_FILL = ('stall', 'cow', 'llama', 'haystack', 'well', 'lantern', 'lamp')
_MID_FAR = ('pyramid', 'ziggurat', 'stepPyramid')


def build_scene(person: dict) -> dict:
    """`pxBuild(p)`：返回 `{'base','anim','phase'}`。"""
    F = figure(person)
    S = PX_SCENES.get(F['culture']) or PX_SCENES['modern']
    r = random_for(person['id'], 0x49ca4fc1)
    # ---- 天空 ----
    total = 0
    for s in PX_SKIES:
        total += s[1]
    roll = r() * total
    sky = PX_SKIES[0]
    for s in PX_SKIES:
        roll -= s[1]
        if roll < 0:
            sky = s
            break
    stops = sky[0]
    time = sky[2]
    dark = .3 if time == 'night' else 0
    if time == 'night':
        tint = lambda c: px_mix(c, '#22307a', .34)
    elif time == 'dusk':
        tint = lambda c: px_mix(c, '#e8785a', .13)
    elif time == 'dawn':
        tint = lambda c: px_mix(c, '#ffc8c0', .08)
    else:
        tint = None
    d = bytearray(PX_W * PX_H * 4)
    T = _Buf(d, tint)
    anim = []
    C = {'T': T, 'r': r, 'anim': anim, 'dark': dark, 'time': time}
    nstop = len(stops)
    for y in range(16):
        t = y / 15 * (nstop - 1)
        i = min(math.floor(t), nstop - 2)
        f = t - i
        bayer_row = (y % 4) * 4
        for x in range(PX_W):
            q = f * 3
            qf = math.floor(q)
            lv = min(1, (qf + (1 if (q - qf) > PX_BAYER[bayer_row + x % 4] / 16 else 0)) / 3)
            T.raw(x, y, px_mix(stops[i], stops[i + 1], lv))
    sun_x = 7 if r() < .5 else 76
    if time == 'night':
        T.oval(sun_x, 4, 2, 2, '#fff3b0')
        T.raw(sun_x + 1, 3, '#141a44')
    else:
        T.oval(sun_x, 4 if time == 'day' else 8, 2 if time == 'day' else 3,
               2 if time == 'day' else 3, '#fff6c8' if time == 'day' else '#ffe9a8')
    sky_copy = d[:16 * PX_W * 4]
    # ---- 地面 ----
    water = []
    kinds: dict[int, str] = {}

    def kind_at(cx, cy):
        k = cx * 64 + cy
        v = kinds.get(k)
        if not v:
            v = px_ground_kind(S, cx, cy)
            kinds[k] = v
        return v

    sg2 = PX_GROUND[S['g']][2]
    for y in range(PX_H):
        for x in range(PX_W):
            u = (x + .5 - ISO_OX) / 4
            v = (y + .5 - ISO_OY) / 2
            gx = (u + v) / 2
            gy = (v - u) / 2
            if gx < 0 or gy < 0:
                continue
            cx = math.floor(gx)
            cy = math.floor(gy)
            fx = gx - cx
            fy = gy - cy
            kind = kind_at(cx, cy)
            G = PX_GROUND[kind]
            c = G[1] if (cx + cy) % 2 else G[0]
            if kind == 'w':
                if ((fy < .34 and cy > 0 and kind_at(cx, cy - 1) != 'w')
                        or (fx < .34 and cx > 0 and kind_at(cx - 1, cy) != 'w')):
                    c = px_mix(sg2, '#5a4030', .45)
                else:
                    water.append(y * PX_W + x)
                    if ((fy < .6 and cy > 0 and kind_at(cx, cy - 1) != 'w')
                            or (fx < .6 and cx > 0 and kind_at(cx - 1, cy) != 'w')):
                        c = G[2]
            elif fx < .13 or fy < .13:
                c = G[2]
            elif kind == 'f' and math.floor(gy * 4) % 2:
                c = G[2]
            elif kind == 'r' and math.floor(gx * 4) % 2 == 0 and math.floor(gy * 3) % 2 == 0:
                c = '#5aa878'
            elif kind == 'a' and cy == 12 and fy > .8 and math.floor(gx * 1.5) % 2:
                c = '#e8e4d8'
            elif kind == 'a' and ((cy == 12 and fy < .26) or (cy == 13 and fy > .8)):
                c = '#b8b4ac'
            elif kind in ('g', 'j', 'm', 'y') and r() < .035:
                c = px_mix(G[0], '#ffffff', .2)
            elif kind in ('s', 'd') and r() < .03:
                c = px_mix(G[2], '#7a5a30', .2)
            T.set(x, y, c)
    # 远岸的一条亮边
    lip = px_mix(PX_GROUND[S['g']][0], '#ffffff', .25)
    for x in range(PX_W):
        y = math.floor(abs(x + .5 - ISO_OX) / 2 + ISO_OY)
        if 0 <= y < PX_H:
            T.set(x, y, lip)
    # ---- 地标与小道具，从远到近画 ----
    lst = []

    def put(entry, gx, gy, depth):
        if not entry:
            return None
        if isinstance(entry, list):
            name = entry[0]
            o = entry[1] if len(entry) > 1 else None
        else:
            name = entry
            o = None
        if o is None:
            if name == 'eastHouse' or name == 'pagoda':
                o = S.get('house')
            elif name == 'mudHouse':
                o = S.get('mud')
            elif name == 'hut':
                o = S.get('hut')
        opt = o or {}
        fn = PX_OBJ[name]
        lst.append((depth, (lambda fn=fn, gx=gx, gy=gy, opt=opt: fn(C, gx, gy, opt))))
        return name

    mid = px_pick(r, S['M'])
    left = px_pick(r, S['L'])
    right = px_pick(r, S['R'])
    mid_name = mid[0] if isinstance(mid, list) else mid
    if mid:
        if mid_name == 'wall':
            put(mid, 0, 3, 3)
        elif mid_name in _MID_FAR:
            put(mid, 3.3, 3.3, 8)
        else:
            put(mid, 4, 4, 8.5)
    put(left, 2, 8, 12)
    put(right, 8, 2, 12.01)
    if not mid:
        pool = [n for n in S['props'] if n not in _NO_MID_FILL]
        for x, y in ((5, 5), (6, 4), (4, 6), (3, 3)):
            if r() < .7:
                put(px_pick(r, pool), x, y, x + y)
    near = S.get('near')
    if near and kind_at(12, 9) != 'w':
        is_small = near in _SMALL_NEAR
        put(near, 12.1 if is_small else 12, 9.1 if is_small else 9, 21)
    for x, y in PX_SLOTS:
        kind = kind_at(x, y)
        if kind == 'w':
            if S.get('water') and r() < .7:
                put(px_pick(r, S['water']), x, y, x + y + .5)
            continue
        if kind == 'a':
            continue
        if r() < (.62 if x + y > 20 else .8):
            n = px_pick(r, S['props'])
            if kind in ('f', 'r') and n not in ('haystack', 'cow'):
                continue
            put(n, x, y, x + y + .5)
    if 'sea' in (S.get('mods') or ()):
        put(['boat', {'sail': S.get('boats')}], 2 + math.floor(r() * 2), 4, 1)
        if r() < .6:
            put(['boat', {'sail': S.get('boats')}], 5, 1, 1.1)
    lst.sort(key=lambda e: e[0])
    for _depth, draw in lst:
        draw()
    # ---- 还空着的天空 ----
    sky_mask = bytearray(16 * PX_W)
    for i in range(16 * PX_W):
        i4 = i * 4
        sky_mask[i] = 1 if (d[i4] == sky_copy[i4] and d[i4 + 1] == sky_copy[i4 + 1]
                            and d[i4 + 2] == sky_copy[i4 + 2]) else 0

    def sky_px(B, x, y, c):
        x = _js_round(x)
        y = _js_round(y)
        if 0 <= x < PX_W and 0 <= y < 16 and sky_mask[y * PX_W + x]:
            B.raw(x, y, c)

    pre = []
    if time == 'night':
        stars = []
        for _i in range(26):
            stars.append((math.floor(r() * PX_W), math.floor(r() * 14), r() * 6))

        def _stars(B, t, stars=tuple(stars)):
            for x, y, ph in stars:
                k = math.sin(t * 1.8 + ph)
                if k > -.5:
                    sky_px(B, x, y, '#ffffff' if k > .5 else '#a8b0e0')
        pre.append(_stars)
    else:
        clouds = ((r() * 90, 2 + math.floor(r() * 3), 1.1),
                  (r() * 90, 6 + math.floor(r() * 4), .7))
        cc = '#ffffff' if time == 'day' else '#ffe4d8'

        def _clouds(B, t, clouds=clouds, cc=cc):
            for x0, cy, sp in clouds:
                x = math.floor(_js_mod(x0 + t * sp, PX_W + 26)) - 13
                for i in range(10):
                    sky_px(B, x + i, cy, cc)
                    sky_px(B, x + i, cy + 1, cc)
                for i in range(2, 7):
                    sky_px(B, x + i, cy - 1, cc)
                for i in range(4, 6):
                    sky_px(B, x + i, cy - 2, cc)
        pre.append(_clouds)
    if water:
        hi = '#7a9ad8' if time == 'night' else '#b8e4f8'
        lo = tint('#3f98c8') if tint else '#3f98c8'

        def _water(B, t, water=tuple(water), hi=hi, lo=lo):
            f = math.floor(t * 2.2)
            for n in water:
                x = n % PX_W
                y = n // PX_W
                k = _js_mod(x * 3 + y * 11 + f * 5, 31)
                if k < 2:
                    B.raw(x, y, hi)
                elif k == 9:
                    B.raw(x, y, lo)
        pre.append(_water)
    # ---- 氛围动画 ----
    amb = list(S.get('amb') or ())
    if time == 'night' and S['g'] in 'gjmy':
        amb.append('firefly')
    for kind in amb:
        if kind == 'bird' and time != 'night':
            n = 1 + math.floor(r() * 2)
            y0 = 3 + r() * 5
            sp = 4 + r() * 3
            off = r() * 100
            direction = 1 if r() < .5 else -1

            def _bird(B, t, n=n, y0=y0, sp=sp, off=off, direction=direction):
                for i in range(n):
                    x = _js_mod(off + t * sp + i * 7, PX_W + 20) - 10
                    if direction < 0:
                        x = PX_W - x
                    y = _js_round(y0 + i * 2 + math.sin(t * 1.3 + i) * 1.2)
                    up = _js_mod(math.floor(t * 5 + i), 2)
                    x = _js_round(x)
                    B.raw(x, y, '#3a3440')
                    B.raw(x - 1, y + (-1 if up else 0), '#3a3440')
                    B.raw(x + 1, y + (-1 if up else 0), '#3a3440')
            anim.append(_bird)
        elif kind == 'butterfly' and time != 'night':
            pts = ((14 + r() * 14, 30 + r() * 8), (56 + r() * 16, 28 + r() * 10))
            cs = ('#ffffff', '#ffd866', '#ff9ab8')

            def _butterfly(B, t, pts=pts, cs=cs):
                for i, (px, py) in enumerate(pts):
                    x = px + math.sin(t * .9 + i * 2) * 5
                    y = py + math.sin(t * 1.7 + i) * 3
                    c = cs[i % 3]
                    B.raw(x, y, c)
                    if _js_mod(math.floor(t * 8 + i), 2):
                        B.raw(x + 1, y - 1, c)
                    else:
                        B.raw(x - 1, y - 1, c)
            anim.append(_butterfly)
        elif kind == 'firefly':
            fpts = []
            for _i in range(7):
                fpts.append((8 + r() * 68, 20 + r() * 20, r() * 6))

            def _firefly(B, t, fpts=tuple(fpts)):
                for x, y, ph in fpts:
                    if math.sin(t * 2.2 + ph) > 0:
                        B.raw(x + math.sin(t * .6 + ph) * 3, y + math.cos(t * .5 + ph) * 2, '#f8ff9a')
            anim.append(_firefly)
        elif kind == 'petal' or kind == 'leaf':
            ppts = []
            for _i in range(7):
                ppts.append((r() * PX_W, r() * PX_H, .6 + r() * .6))
            pc = '#ffc0d8' if kind == 'petal' else '#f0a040'

            def _petal(B, t, ppts=tuple(ppts), pc=pc):
                for x, y, sp2 in ppts:
                    B.raw(_js_mod(x + t * sp2 * 3 + math.sin(t * 2 + y) * 2, PX_W),
                          _js_mod(y + t * sp2 * 4, PX_H), pc)
            anim.append(_petal)
        elif kind == 'sand':
            spts = []
            for _i in range(5):
                spts.append((r() * PX_W, 22 + r() * 20, r() * 9))

            def _sand(B, t, spts=tuple(spts)):
                for x, y, ph in spts:
                    a = _js_mod(t * .5 + ph, 3)
                    if a < 1:
                        px = _js_mod(x + a * 16, PX_W)
                        B.raw(px, y, '#fff0c8')
                        B.raw(px + 1, y, '#fff0c8')
                        B.raw(px + 2, y + (-1 if a > .5 else 0), '#f8e4b0')
            anim.append(_sand)
    # ---- 人物 ----
    absent = (person.get('historical') or {}).get('qid') == 'Q9458'
    if not absent:
        px_x = 37
        ground = iso_y(10.5, 10.5)
        if dark:
            ft = lambda c: px_mix(c, '#1a2050', .16)
        elif time == 'dusk':
            ft = lambda c: px_mix(c, '#e8785a', .06)
        else:
            ft = _identity
        T.shadow(px_x + 5, ground, 4)

        def map_pal(pal):
            return {k: ft(v) for k, v in pal.items()}

        pal = map_pal(F['pal'])
        pal_blink = {**pal, 'e': pal['s']}
        rows = F['full']
        nh = len(rows)
        legs = 0 if F['baby'] else min(2, nh - F['headRows'])
        upper = rows[:nh - legs] if legs else rows
        lower = rows[nh - legs:]
        hat = PX_HATS.get(F['hat']) if F['hat'] else None
        item = PX_ITEMS.get(F['item']) if F['item'] else None
        hair = ft(F['hair'])
        hat_pal = map_pal(hat[3]) if hat else None
        item_pal = map_pal(item[3]) if item else None
        phase_local = (person['id'] % 977) / 97
        head_rows = F['headRows']
        beard = F['beard']
        baby = F['baby']

        def _person(B, t0):
            t = t0 + phase_local
            bob = int(_js_mod(math.floor(t * 1.5), 2))
            blink = _js_mod(t, 3.7) < .16
            y = ground - nh + 1
            B.stamp(lower, px_x, y + nh - legs, pal)
            B.stamp(upper, px_x, y + bob, pal_blink if blink else pal)
            if beard:
                by = y + bob + head_rows - 1
                for i in range(3, 7):
                    B.raw(px_x + i, by, hair)
                B.raw(px_x + 4, by + 1, hair)
                B.raw(px_x + 5, by + 1, hair)
            if baby:
                B.raw(px_x + 4, y + bob, '#3a2a2a')
                B.raw(px_x + 5, y + bob, '#3a2a2a')
            if hat:
                B.stamp(hat[0], px_x + hat[1], y + bob + hat[2], hat_pal)
            if item:
                B.stamp(item[0], px_x + item[1], ground - 13 + item[2] + bob, item_pal)
        anim.append(_person)
    return {'base': d, 'anim': [*pre, *anim], 'phase': (person['id'] % 613) / 61}


def paint(scene: dict, t: float = 0.0) -> bytearray:
    """`pxPaint`：把 `scene['base']` 复制一份，跑完全部动画闭包，返回 RGBA 字节。"""
    d = bytearray(scene['base'])
    B = _Buf(d)
    tt = t + scene['phase']
    for step in scene['anim']:
        step(B, tt)
    return d
