"""卡包图（pack label）——原版《1000亿分之一》的 1:1 Pillow 移植。

原版是 Canvas2D 代码（``analysis/game_original.js`` 6420~6920 行的
``paintEarth`` / ``drawGlobe2D`` / ``paintSpace`` / ``paintPattern`` /
``paintSymbol`` / ``paintGround`` / ``paintFoil`` / ``paintNation`` /
``paintEraIcon`` / ``paintJewel`` / ``paintFamousEmblem`` / ``paintFamousTitle`` /
``paintTierRow`` / ``paintLabel``）。这里用一套极小的 Canvas2D 语义层
（``Canvas``：仿射变换 + 路径 + 渐变 + 文字 + 裁剪 + 阴影）把上面每个函数
**逐函数照抄**过来，几何与颜色常量全部由 Node 侧 ``dev/tools/packart_ref.mjs``
从原版运行时 dump 生成（见下方常量块），没有手抄、没有自创颜色。

坐标系统与原版一致：逻辑画布 104×150，``s = width/104``；
``width=312`` 时逻辑 1 单位 = 3 像素，正好是原版 ``packThumb`` 的 312×450。

几个实现约定：

* 矢量图形按 2× 超采样绘制再 LANCZOS 缩小，得到和 Canvas2D 接近的抗锯齿；
* 地球（``drawGlobe2D``）是逐像素数学，**按原生的 1:1 分辨率**计算
  （原版在 312 宽下也是 R=71.7、144×144 的位图），再合成到降采样后的画布上，
  这样球面纹理不会因为超采样而变糊；
* 球面模板（每个像素的方位角/纬度/光照）与地球纹理都做了模块级缓存，
  第二次起渲染一张 312×450 只需几十毫秒。

性能：312×450 单张热缓存下 < 120ms（见 ``dev/tools/pack_image_check.py``）。
"""

from __future__ import annotations

import io
import json
import math
import os
import threading
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import draw as dw
from . import fonts

TAU = math.pi * 2
LOGICAL_W = 104.0
LOGICAL_H = 150.0

# ---------------------------------------------------------------------------
# 原版常量（由 dev/tools/packart_ref.mjs --py 从原版运行时 dump 生成，未手抄）
# ---------------------------------------------------------------------------
# PACK_ART：地面色/徽记色/墨色/辅色/形状（逐字来自原版，未经手抄）
PACK_ART = {'cn': ['#c4161c', '#ffd84a', '#b0121a', '#ffd84a', 'disc'], 'jp': ['#f3efe6', '#d7263d', '#ffffff', '#d7263d', 'disc'], 'kr': ['#f3efe6', '#1f4fa3', '#ffffff', '#d7263d', 'disc'], 'in': ['#f08a24', '#ffffff', '#138808', '#1c3f94', 'disc'], 'pk': ['#0b5d3b', '#ffffff', '#0b5d3b', '#ffffff', 'diamond'], 'vn': ['#d62a1e', '#ffde3a', '#c41f14', '#ffde3a', 'diamond'], 'th': ['#2d3a8c', '#ffffff', '#c8102e', '#c8102e', 'band'], 'ph': ['#1846a8', '#ffd23f', '#c8102e', '#ffffff', 'disc'], 'id': ['#d6202a', '#ffffff', '#d6202a', '#ffffff', 'band'], 'tr': ['#d81f2a', '#ffffff', '#d81f2a', '#ffffff', 'disc'], 'ir': ['#1f8a4c', '#ffffff', '#c8102e', '#c8102e', 'band'], 'ar': ['#0f6b4a', '#f3ecd8', '#0f6b4a', '#1a1a1a', 'diamond'], 'eg': ['#1c5fa8', '#f0c860', '#f0c860', '#ffe9a0', 'disc'], 'ng': ['#118a4e', '#ffffff', '#118a4e', '#ffffff', 'band'], 'et': ['#1c8a3c', '#ffd23f', '#d62a1e', '#d62a1e', 'disc'], 'ke': ['#1c6b3a', '#c8102e', '#ffffff', '#1a1a1a', 'band'], 'gb': ['#1c2f6e', '#ffffff', '#c8102e', '#c8102e', 'diamond'], 'fr': ['#1f3fa0', '#ffffff', '#e1343f', '#e1343f', 'band'], 'de': ['#1a1a1a', '#ffce00', '#1a1a1a', '#c8102e', 'band'], 'it': ['#128c4a', '#ffffff', '#cf2a36', '#cf2a36', 'disc'], 'es': ['#c8102e', '#ffc400', '#8a1020', '#ffc400', 'band'], 'gr': ['#1464b4', '#ffffff', '#1464b4', '#ffffff', 'diamond'], 'ru': ['#f1f1f1', '#1c4fb0', '#ffffff', '#d62a1e', 'band'], 'us': ['#1c2f6e', '#ffffff', '#c8102e', '#c8102e', 'disc'], 'mx': ['#e9d29c', '#1c8a3c', '#1c8a3c', '#c8102e', 'diamond'], 'br': ['#159a48', '#ffd400', '#1c3f94', '#1c3f94', 'diamond'], 'pe': ['#d62a1e', '#ffffff', '#d62a1e', '#ffffff', 'disc'], 'au': ['#14285a', '#ffffff', '#14285a', '#c8102e', 'diamond'], 'kid': ['#ffb53a', '#ffffff', '', '#ff5f7a', ''], 'youth': ['#2f9bff', '#ffffff', '', '#ffe066', ''], 'elder': ['#6b5a4a', '#f3e6c8', '', '#c9a24a', ''], 'women': ['#e0558a', '#ffffff', '', '#ffd0e0', ''], 'men': ['#2f6fd0', '#ffffff', '', '#bfe0ff', ''], 'genius': ['#3a2a7a', '#ffe066', '', '#c9c2e8', ''], 'beauty': ['#b03a6a', '#ffe9f0', '', '#f6c84e', ''], 'lucky': ['#1c8a4c', '#b9f27a', '', '#ffe066', ''], 'strong': ['#7a2a1a', '#f0d9c0', '', '#c9a24a', ''], 'happy': ['#ff8a3a', '#ffe066', '', '#7a3a08', ''], 'warrior': ['#3a3f4a', '#e3e8f0', '', '#c8102e', ''], 'africa': ['#b5541e', '#2a1408', '#f6c56a', '#f6c56a', 'disc'], 'asia': ['#8c1f4a', '#ffd0dc', '#8c1f4a', '#2fa58a', 'disc'], 'europe': ['#234f8a', '#e8f0ff', '#234f8a', '#f0c860', 'disc'], 'americas': ['#1f6f8a', '#ffd23f', '#167a5c', '#9bd45a', 'disc'], 'oceania': ['#0e7f9a', '#ffe9b0', '#0e6a86', '#bff6ff', 'disc']}

# ERA_ART：五个时代的地面色/暗部色/图标色
ERA_ART = {'ancient': ['#6a4124', '#2b170c', '#f0c987'], 'antiquity': ['#147078', '#082e34', '#f4ead0'], 'medieval': ['#6e1d3a', '#2a0a18', '#efd2a6'], 'earlymodern': ['#27497a', '#0c1c36', '#f3e3bd'], 'modern': ['#1d4a5c', '#08202a', '#8fecf6']}

# FOILS：三种镭射包的渐变条与墨色
FOILS = {'blue': [['#bfe0ff', '#5b93f0', '#1f4db8', '#7fb4ff', '#cfe8ff', '#3f73d8'], '#0f2a6e'], 'purple': [['#e2c8ff', '#9a63ee', '#4a1ba6', '#b488fa', '#ecd8ff', '#7038d0'], '#2a0d5e'], 'gold': [['#ffe9a0', '#eab53a', '#a66a08', '#f2cc5e', '#ffefb8', '#c98a18'], '#4a2c05']}

# PACK_SKIES：每种夜空配色（底色渐变 3 站 + 星云 5 色）
PACK_SKIES = {'base': [['#2a2f74', '#1a1c52', '#0e1136'], ['#7b52d6', '#2f7fc0', '#c25aa6', '#3a4fd0', '#5ad0d0']], 'africa': [['#5a2e3a', '#3a1d2c', '#1c0f1c'], ['#e07a3a', '#c2462e', '#f0b04a', '#8a3a6a', '#f6d08a']], 'asia': [['#4a1f3c', '#2c1430', '#140b1e'], ['#d6405a', '#2fa58a', '#f08aa6', '#6a3aa6', '#7ad6b8']], 'europe': [['#1f3f66', '#142a4a', '#0a1530'], ['#3a8ad6', '#6a5ad6', '#7ad0e6', '#2f5fb0', '#c0d8ff']], 'americas': [['#1f4a46', '#12302e', '#081a1c'], ['#2fc28a', '#7a4ad6', '#e6c04a', '#2f7fa6', '#8af0c0']], 'oceania': [['#0f4a5e', '#0a3044', '#051a28'], ['#2fd6d0', '#3a7ae6', '#8af0e6', '#1f9ab0', '#d6fff8']], 'rare': [['#3a2458', '#24163e', '#120b22'], ['#f0b43a', '#b45ae6', '#ffd97a', '#7a3ac2', '#ffe9b0']], 'gold': [['#8a5a14', '#5e3a0c', '#2e1c06'], ['#ffd060', '#f0a020', '#fff0b0', '#c87a18', '#ffe9a0']], 'namesake': [['#5e2a3c', '#42182a', '#220a14'], ['#ff9ab0', '#ffc890', '#ffe8ec', '#c84a70', '#ffd0d8']], 'past': [['#1c4a5e', '#123244', '#081a26'], ['#7ae0e8', '#b0a0ff', '#e0fbff', '#4a8ac8', '#c8f4ff']]}

# PACK_CHIPS：稀有度徽章配色
PACK_CHIPS = {'N': ['#d9d1c1', '#f3ede1', '#5a5046'], 'R': ['#1d4590', '#4a86e6', '#eef6ff'], 'SR': ['#4f2796', '#9c6cf0', '#f8efff'], 'SSR': ['#a86c0d', '#f6d470', '#3a2500'], 'UR': ['#ff3d7f', '#f5c400', '#ffffff']}

# FAMOUS_REGION_EMBLEMS：名人包区域徽记的 SVG 路径
FAMOUS_REGION_EMBLEMS = {'europe': 'M-7 2L-5-2-2-4-3-7 1-11 4-9 3-5 6-7 10-5 9 0 6 1 5 4 2 3 1 8-2 5-4 7-8 5Z M-8-5L-7-9-5-6-6-3Z', 'asia': 'M-11-4L-7-7-2-6 1-9 7-8 11-5 8-2 7 2 4 5 2 3 4 8 2 9-2 3-4 7-8 4-11 1Z M8 3L10 0 11 2 9 5Z', 'americas': 'M-10-9L-4-11 3-9 6-11 9-8 5-6 3-2-1 0 2 2 2 4-2 2-6-2-8-5Z M2 3L7 3 10 6 7 9 5 11 3 10 3 7 1 5Z'}

# EARTH_LAND：地球大陆轮廓（经度,纬度）
EARTH_LAND = [[[-168, 66], [-156, 71], [-140, 70], [-125, 70], [-110, 68], [-95, 72], [-82, 73], [-78, 68], [-64, 60], [-55, 52], [-66, 45], [-70, 42], [-75, 36], [-81, 31], [-80, 25], [-84, 30], [-90, 29], [-97, 26], [-97, 20], [-91, 18], [-87, 21], [-87, 15], [-83, 10], [-78, 8], [-80, 7], [-86, 11], [-92, 14], [-97, 16], [-105, 20], [-110, 24], [-112, 30], [-117, 33], [-123, 38], [-124, 46], [-130, 55], [-140, 60], [-152, 59], [-162, 55], [-165, 62]], [[-55, 60], [-44, 60], [-22, 70], [-20, 78], [-35, 83], [-58, 82], [-70, 77], [-55, 70]], [[-78, 8], [-72, 12], [-62, 10], [-52, 5], [-50, 0], [-35, -6], [-38, -14], [-41, -22], [-48, -27], [-54, -34], [-58, -38], [-65, -42], [-68, -52], [-72, -53], [-75, -46], [-72, -36], [-71, -20], [-76, -14], [-81, -5], [-80, 1]], [[-17, 21], [-10, 30], [-6, 35], [10, 37], [20, 32], [32, 31], [35, 28], [38, 18], [43, 12], [51, 12], [48, 4], [40, -3], [40, -15], [35, -22], [32, -28], [27, -34], [19, -35], [15, -28], [12, -17], [13, -8], [9, 0], [9, 4], [-4, 5], [-10, 5], [-16, 12]], [[-9, 37], [-9, 43], [-1, 44], [-4, 48], [2, 51], [8, 54], [8, 57], [12, 56], [5, 60], [8, 63], [15, 69], [28, 71], [40, 67], [45, 68], [60, 69], [70, 73], [90, 76], [105, 78], [115, 74], [140, 73], [160, 70], [180, 69], [180, 65], [172, 61], [162, 58], [156, 51], [142, 54], [140, 48], [132, 43], [128, 36], [126, 34], [122, 31], [121, 25], [115, 22], [108, 21], [109, 12], [105, 9], [102, 13], [99, 8], [103, 2], [101, 6], [98, 10], [97, 17], [92, 22], [87, 21], [80, 15], [78, 8], [73, 16], [72, 21], [66, 25], [57, 25], [52, 28], [48, 30], [56, 26], [59, 22], [52, 17], [45, 13], [43, 17], [39, 22], [35, 28], [34, 31], [36, 36], [30, 37], [27, 37], [23, 36], [22, 40], [19, 42], [14, 45], [18, 40], [16, 38], [12, 42], [8, 44], [3, 43], [0, 39], [-5, 36]], [[114, -22], [122, -17], [130, -12], [136, -12], [137, -16], [142, -11], [146, -19], [153, -26], [151, -34], [146, -39], [140, -38], [135, -35], [129, -32], [123, -34], [115, -34]], [[-5, 50], [1, 51], [0, 54], [-2, 57], [-5, 58], [-6, 55], [-3, 53], [-5, 52]], [[-10, 52], [-6, 52], [-6, 55], [-10, 54]], [[-24, 65], [-14, 66], [-14, 64], [-22, 63]], [[130, 32], [135, 34], [140, 36], [142, 40], [141, 43], [145, 44], [143, 42], [140, 40], [138, 36], [133, 34]], [[44, -16], [50, -15], [47, -25], [44, -23]], [[109, 1], [117, 7], [118, 1], [114, -4], [110, -2]], [[95, 5], [104, -3], [106, -6], [100, -1]], [[106, -7], [114, -7], [114, -8], [106, -8]], [[131, -1], [141, -3], [150, -6], [146, -9], [138, -8], [132, -4]], [[173, -35], [178, -38], [175, -41], [171, -44], [167, -46], [170, -42], [173, -40]], [[120, 18], [124, 14], [126, 8], [122, 7], [120, 14]], [[80, 9], [82, 7], [81, 6], [80, 7]], [[-84, 22], [-75, 20], [-78, 22]], [[-74, 19], [-68, 18], [-71, 20]]]

# RARITY_KEYS：稀有度档位键（原版 RARITIES）
RARITY_KEYS = ['N', 'R', 'SR', 'SSR', 'UR']

# SYMBOL_PACKS
SYMBOL_PACKS = ['past', 'namesake']

# 每种卡包的球面自转角（原版 packSpin）
PACK_SPIN = {'base': -99, 'africa': -2000, 'asia': -2000, 'europe': -2000, 'americas': -2000, 'oceania': -2000, 'rare': -99, 'gold': -2000, 'past': -999, 'namesake': -999, 'cn': -2000, 'cnRare': -2000, 'jp': -2000, 'jpRare': -2000, 'kr': -2000, 'krRare': -2000, 'in': -2000, 'inRare': -2000, 'pk': -2000, 'pkRare': -2000, 'vn': -2000, 'vnRare': -2000, 'th': -2000, 'thRare': -2000, 'ph': -2000, 'phRare': -2000, 'id': -2000, 'idRare': -2000, 'tr': -2000, 'trRare': -2000, 'ir': -2000, 'irRare': -2000, 'ar': -2000, 'arRare': -2000, 'eg': -2000, 'egRare': -2000, 'ng': -2000, 'ngRare': -2000, 'et': -2000, 'etRare': -2000, 'ke': -2000, 'keRare': -2000, 'gb': -2000, 'gbRare': -2000, 'fr': -2000, 'frRare': -2000, 'de': -2000, 'deRare': -2000, 'it': -2000, 'itRare': -2000, 'es': -2000, 'esRare': -2000, 'gr': -2000, 'grRare': -2000, 'ru': -2000, 'ruRare': -2000, 'us': -2000, 'usRare': -2000, 'mx': -2000, 'mxRare': -2000, 'br': -2000, 'brRare': -2000, 'pe': -2000, 'peRare': -2000, 'au': -2000, 'auRare': -2000, 'ancient': -2000, 'antiquity': -2000, 'medieval': -2000, 'earlymodern': -2000, 'modern': -2000, 'superRare': -2000, 'mega': -2000, 'kid': -2000, 'youth': -2000, 'elder': -2000, 'women': -2000, 'men': -2000, 'genius': -2000, 'beauty': -2000, 'lucky': -2000, 'strong': -2000, 'happy': -2000, 'warrior': -2000, 'goldFamous': -2000, 'europeFamous': -2000, 'asiaFamous': -2000, 'americasFamous': -2000, 'famous': -2000}

# JEWEL_PACKS
JEWEL_PACKS = ['superRare', 'mega', 'gold']

# 每种卡包一份的卡片数（原版 packCards）
PACK_CARDS = {'base': 1, 'africa': 1, 'asia': 1, 'europe': 1, 'americas': 1, 'oceania': 1, 'rare': 1, 'gold': 1, 'past': 1, 'namesake': 1, 'cn': 1, 'cnRare': 1, 'jp': 1, 'jpRare': 1, 'kr': 1, 'krRare': 1, 'in': 1, 'inRare': 1, 'pk': 1, 'pkRare': 1, 'vn': 1, 'vnRare': 1, 'th': 1, 'thRare': 1, 'ph': 1, 'phRare': 1, 'id': 1, 'idRare': 1, 'tr': 1, 'trRare': 1, 'ir': 1, 'irRare': 1, 'ar': 1, 'arRare': 1, 'eg': 1, 'egRare': 1, 'ng': 1, 'ngRare': 1, 'et': 1, 'etRare': 1, 'ke': 1, 'keRare': 1, 'gb': 1, 'gbRare': 1, 'fr': 1, 'frRare': 1, 'de': 1, 'deRare': 1, 'it': 1, 'itRare': 1, 'es': 1, 'esRare': 1, 'gr': 1, 'grRare': 1, 'ru': 1, 'ruRare': 1, 'us': 1, 'usRare': 1, 'mx': 1, 'mxRare': 1, 'br': 1, 'brRare': 1, 'pe': 1, 'peRare': 1, 'au': 1, 'auRare': 1, 'ancient': 1, 'antiquity': 1, 'medieval': 1, 'earlymodern': 1, 'modern': 1, 'superRare': 1, 'mega': 1, 'kid': 1, 'youth': 1, 'elder': 1, 'women': 1, 'men': 1, 'genius': 1, 'beauty': 1, 'lucky': 1, 'strong': 1, 'happy': 1, 'warrior': 1, 'goldFamous': 1, 'europeFamous': 1, 'asiaFamous': 1, 'americasFamous': 1, 'famous': 1}

# 每种卡包的稀有度档位（原版 packTiers）
PACK_TIERS = {'base': ['N', 'R', 'SR', 'SSR', 'UR'], 'africa': ['N', 'R', 'SR', 'SSR', 'UR'], 'asia': ['N', 'R', 'SR', 'SSR', 'UR'], 'europe': ['N', 'R', 'SR', 'SSR', 'UR'], 'americas': ['N', 'R', 'SR', 'SSR', 'UR'], 'oceania': ['N', 'R', 'SR', 'SSR', 'UR'], 'rare': ['R', 'SR', 'SSR', 'UR'], 'gold': ['SSR'], 'past': ['N', 'R', 'SR', 'SSR', 'UR'], 'namesake': ['N', 'R', 'SR', 'SSR', 'UR'], 'cn': ['N', 'R', 'SR', 'SSR', 'UR'], 'cnRare': ['R', 'SR', 'SSR', 'UR'], 'jp': ['N', 'R', 'SR', 'SSR', 'UR'], 'jpRare': ['R', 'SR', 'SSR', 'UR'], 'kr': ['N', 'R', 'SR', 'SSR', 'UR'], 'krRare': ['R', 'SR', 'SSR', 'UR'], 'in': ['N', 'R', 'SR', 'SSR', 'UR'], 'inRare': ['R', 'SR', 'SSR', 'UR'], 'pk': ['N', 'R', 'SR', 'SSR', 'UR'], 'pkRare': ['R', 'SR', 'SSR', 'UR'], 'vn': ['N', 'R', 'SR', 'SSR', 'UR'], 'vnRare': ['R', 'SR', 'SSR', 'UR'], 'th': ['N', 'R', 'SR', 'SSR', 'UR'], 'thRare': ['R', 'SR', 'SSR', 'UR'], 'ph': ['N', 'R', 'SR', 'SSR', 'UR'], 'phRare': ['R', 'SR', 'SSR', 'UR'], 'id': ['N', 'R', 'SR', 'SSR', 'UR'], 'idRare': ['R', 'SR', 'SSR', 'UR'], 'tr': ['N', 'R', 'SR', 'SSR', 'UR'], 'trRare': ['R', 'SR', 'SSR', 'UR'], 'ir': ['N', 'R', 'SR', 'SSR', 'UR'], 'irRare': ['R', 'SR', 'SSR', 'UR'], 'ar': ['N', 'R', 'SR', 'SSR', 'UR'], 'arRare': ['R', 'SR', 'SSR', 'UR'], 'eg': ['N', 'R', 'SR', 'SSR', 'UR'], 'egRare': ['R', 'SR', 'SSR', 'UR'], 'ng': ['N', 'R', 'SR', 'SSR', 'UR'], 'ngRare': ['R', 'SR', 'SSR', 'UR'], 'et': ['N', 'R', 'SR', 'SSR', 'UR'], 'etRare': ['R', 'SR', 'SSR', 'UR'], 'ke': ['N', 'R', 'SR', 'SSR', 'UR'], 'keRare': ['R', 'SR', 'SSR', 'UR'], 'gb': ['N', 'R', 'SR', 'SSR', 'UR'], 'gbRare': ['R', 'SR', 'SSR', 'UR'], 'fr': ['N', 'R', 'SR', 'SSR', 'UR'], 'frRare': ['R', 'SR', 'SSR', 'UR'], 'de': ['N', 'R', 'SR', 'SSR', 'UR'], 'deRare': ['R', 'SR', 'SSR', 'UR'], 'it': ['N', 'R', 'SR', 'SSR', 'UR'], 'itRare': ['R', 'SR', 'SSR', 'UR'], 'es': ['N', 'R', 'SR', 'SSR', 'UR'], 'esRare': ['R', 'SR', 'SSR', 'UR'], 'gr': ['N', 'R', 'SR', 'SSR', 'UR'], 'grRare': ['R', 'SR', 'SSR', 'UR'], 'ru': ['N', 'R', 'SR', 'SSR', 'UR'], 'ruRare': ['R', 'SR', 'SSR', 'UR'], 'us': ['N', 'R', 'SR', 'SSR', 'UR'], 'usRare': ['R', 'SR', 'SSR', 'UR'], 'mx': ['N', 'R', 'SR', 'SSR', 'UR'], 'mxRare': ['R', 'SR', 'SSR', 'UR'], 'br': ['N', 'R', 'SR', 'SSR', 'UR'], 'brRare': ['R', 'SR', 'SSR', 'UR'], 'pe': ['N', 'R', 'SR', 'SSR', 'UR'], 'peRare': ['R', 'SR', 'SSR', 'UR'], 'au': ['N', 'R', 'SR', 'SSR', 'UR'], 'auRare': ['R', 'SR', 'SSR', 'UR'], 'ancient': ['N', 'R', 'SR', 'SSR', 'UR'], 'antiquity': ['N', 'R', 'SR', 'SSR', 'UR'], 'medieval': ['N', 'R', 'SR', 'SSR', 'UR'], 'earlymodern': ['N', 'R', 'SR', 'SSR', 'UR'], 'modern': ['N', 'R', 'SR', 'SSR', 'UR'], 'superRare': ['SR', 'SSR', 'UR'], 'mega': ['R', 'SR', 'SSR', 'UR'], 'kid': ['N', 'R', 'SR', 'SSR', 'UR'], 'youth': ['N', 'R', 'SR', 'SSR', 'UR'], 'elder': ['N', 'R', 'SR', 'SSR', 'UR'], 'women': ['N', 'R', 'SR', 'SSR', 'UR'], 'men': ['N', 'R', 'SR', 'SSR', 'UR'], 'genius': ['N', 'R', 'SR', 'SSR', 'UR'], 'beauty': ['N', 'R', 'SR', 'SSR', 'UR'], 'lucky': ['N', 'R', 'SR', 'SSR', 'UR'], 'strong': ['N', 'R', 'SR', 'SSR', 'UR'], 'happy': ['N', 'R', 'SR', 'SSR', 'UR'], 'warrior': ['N', 'R', 'SR', 'SSR', 'UR'], 'goldFamous': ['SSR', 'UR'], 'europeFamous': ['R', 'SR', 'SSR', 'UR'], 'asiaFamous': ['R', 'SR', 'SSR', 'UR'], 'americasFamous': ['R', 'SR', 'SSR', 'UR'], 'famous': ['R', 'SR', 'SSR', 'UR']}

# 每种卡包的 packLook 结果
PACK_LOOK = {'base': {'name': 'base', 'base': 'base', 'family': 'globe', 'foil': None}, 'africa': {'name': 'africa', 'base': 'africa', 'family': 'nation', 'foil': None}, 'asia': {'name': 'asia', 'base': 'asia', 'family': 'nation', 'foil': None}, 'europe': {'name': 'europe', 'base': 'europe', 'family': 'nation', 'foil': None}, 'americas': {'name': 'americas', 'base': 'americas', 'family': 'nation', 'foil': None}, 'oceania': {'name': 'oceania', 'base': 'oceania', 'family': 'nation', 'foil': None}, 'rare': {'name': 'rare', 'base': 'rare', 'family': 'globe', 'foil': 'blue'}, 'gold': {'name': 'gold', 'base': 'gold', 'family': 'jewel', 'foil': 'gold'}, 'past': {'name': 'past', 'base': 'past', 'family': 'symbol', 'foil': None}, 'namesake': {'name': 'namesake', 'base': 'namesake', 'family': 'symbol', 'foil': None}, 'cn': {'name': 'cn', 'base': 'cn', 'family': 'nation', 'foil': None}, 'cnRare': {'name': 'cnRare', 'base': 'cn', 'family': 'nation', 'foil': 'blue'}, 'jp': {'name': 'jp', 'base': 'jp', 'family': 'nation', 'foil': None}, 'jpRare': {'name': 'jpRare', 'base': 'jp', 'family': 'nation', 'foil': 'blue'}, 'kr': {'name': 'kr', 'base': 'kr', 'family': 'nation', 'foil': None}, 'krRare': {'name': 'krRare', 'base': 'kr', 'family': 'nation', 'foil': 'blue'}, 'in': {'name': 'in', 'base': 'in', 'family': 'nation', 'foil': None}, 'inRare': {'name': 'inRare', 'base': 'in', 'family': 'nation', 'foil': 'blue'}, 'pk': {'name': 'pk', 'base': 'pk', 'family': 'nation', 'foil': None}, 'pkRare': {'name': 'pkRare', 'base': 'pk', 'family': 'nation', 'foil': 'blue'}, 'vn': {'name': 'vn', 'base': 'vn', 'family': 'nation', 'foil': None}, 'vnRare': {'name': 'vnRare', 'base': 'vn', 'family': 'nation', 'foil': 'blue'}, 'th': {'name': 'th', 'base': 'th', 'family': 'nation', 'foil': None}, 'thRare': {'name': 'thRare', 'base': 'th', 'family': 'nation', 'foil': 'blue'}, 'ph': {'name': 'ph', 'base': 'ph', 'family': 'nation', 'foil': None}, 'phRare': {'name': 'phRare', 'base': 'ph', 'family': 'nation', 'foil': 'blue'}, 'id': {'name': 'id', 'base': 'id', 'family': 'nation', 'foil': None}, 'idRare': {'name': 'idRare', 'base': 'id', 'family': 'nation', 'foil': 'blue'}, 'tr': {'name': 'tr', 'base': 'tr', 'family': 'nation', 'foil': None}, 'trRare': {'name': 'trRare', 'base': 'tr', 'family': 'nation', 'foil': 'blue'}, 'ir': {'name': 'ir', 'base': 'ir', 'family': 'nation', 'foil': None}, 'irRare': {'name': 'irRare', 'base': 'ir', 'family': 'nation', 'foil': 'blue'}, 'ar': {'name': 'ar', 'base': 'ar', 'family': 'nation', 'foil': None}, 'arRare': {'name': 'arRare', 'base': 'ar', 'family': 'nation', 'foil': 'blue'}, 'eg': {'name': 'eg', 'base': 'eg', 'family': 'nation', 'foil': None}, 'egRare': {'name': 'egRare', 'base': 'eg', 'family': 'nation', 'foil': 'blue'}, 'ng': {'name': 'ng', 'base': 'ng', 'family': 'nation', 'foil': None}, 'ngRare': {'name': 'ngRare', 'base': 'ng', 'family': 'nation', 'foil': 'blue'}, 'et': {'name': 'et', 'base': 'et', 'family': 'nation', 'foil': None}, 'etRare': {'name': 'etRare', 'base': 'et', 'family': 'nation', 'foil': 'blue'}, 'ke': {'name': 'ke', 'base': 'ke', 'family': 'nation', 'foil': None}, 'keRare': {'name': 'keRare', 'base': 'ke', 'family': 'nation', 'foil': 'blue'}, 'gb': {'name': 'gb', 'base': 'gb', 'family': 'nation', 'foil': None}, 'gbRare': {'name': 'gbRare', 'base': 'gb', 'family': 'nation', 'foil': 'blue'}, 'fr': {'name': 'fr', 'base': 'fr', 'family': 'nation', 'foil': None}, 'frRare': {'name': 'frRare', 'base': 'fr', 'family': 'nation', 'foil': 'blue'}, 'de': {'name': 'de', 'base': 'de', 'family': 'nation', 'foil': None}, 'deRare': {'name': 'deRare', 'base': 'de', 'family': 'nation', 'foil': 'blue'}, 'it': {'name': 'it', 'base': 'it', 'family': 'nation', 'foil': None}, 'itRare': {'name': 'itRare', 'base': 'it', 'family': 'nation', 'foil': 'blue'}, 'es': {'name': 'es', 'base': 'es', 'family': 'nation', 'foil': None}, 'esRare': {'name': 'esRare', 'base': 'es', 'family': 'nation', 'foil': 'blue'}, 'gr': {'name': 'gr', 'base': 'gr', 'family': 'nation', 'foil': None}, 'grRare': {'name': 'grRare', 'base': 'gr', 'family': 'nation', 'foil': 'blue'}, 'ru': {'name': 'ru', 'base': 'ru', 'family': 'nation', 'foil': None}, 'ruRare': {'name': 'ruRare', 'base': 'ru', 'family': 'nation', 'foil': 'blue'}, 'us': {'name': 'us', 'base': 'us', 'family': 'nation', 'foil': None}, 'usRare': {'name': 'usRare', 'base': 'us', 'family': 'nation', 'foil': 'blue'}, 'mx': {'name': 'mx', 'base': 'mx', 'family': 'nation', 'foil': None}, 'mxRare': {'name': 'mxRare', 'base': 'mx', 'family': 'nation', 'foil': 'blue'}, 'br': {'name': 'br', 'base': 'br', 'family': 'nation', 'foil': None}, 'brRare': {'name': 'brRare', 'base': 'br', 'family': 'nation', 'foil': 'blue'}, 'pe': {'name': 'pe', 'base': 'pe', 'family': 'nation', 'foil': None}, 'peRare': {'name': 'peRare', 'base': 'pe', 'family': 'nation', 'foil': 'blue'}, 'au': {'name': 'au', 'base': 'au', 'family': 'nation', 'foil': None}, 'auRare': {'name': 'auRare', 'base': 'au', 'family': 'nation', 'foil': 'blue'}, 'ancient': {'name': 'ancient', 'base': 'ancient', 'family': 'era', 'foil': None}, 'antiquity': {'name': 'antiquity', 'base': 'antiquity', 'family': 'era', 'foil': None}, 'medieval': {'name': 'medieval', 'base': 'medieval', 'family': 'era', 'foil': None}, 'earlymodern': {'name': 'earlymodern', 'base': 'earlymodern', 'family': 'era', 'foil': None}, 'modern': {'name': 'modern', 'base': 'modern', 'family': 'era', 'foil': None}, 'superRare': {'name': 'superRare', 'base': 'superRare', 'family': 'jewel', 'foil': 'purple'}, 'mega': {'name': 'mega', 'base': 'mega', 'family': 'jewel', 'foil': 'purple'}, 'kid': {'name': 'kid', 'base': 'kid', 'family': 'nation', 'foil': None}, 'youth': {'name': 'youth', 'base': 'youth', 'family': 'nation', 'foil': None}, 'elder': {'name': 'elder', 'base': 'elder', 'family': 'nation', 'foil': None}, 'women': {'name': 'women', 'base': 'women', 'family': 'nation', 'foil': None}, 'men': {'name': 'men', 'base': 'men', 'family': 'nation', 'foil': None}, 'genius': {'name': 'genius', 'base': 'genius', 'family': 'nation', 'foil': None}, 'beauty': {'name': 'beauty', 'base': 'beauty', 'family': 'nation', 'foil': None}, 'lucky': {'name': 'lucky', 'base': 'lucky', 'family': 'nation', 'foil': None}, 'strong': {'name': 'strong', 'base': 'strong', 'family': 'nation', 'foil': None}, 'happy': {'name': 'happy', 'base': 'happy', 'family': 'nation', 'foil': None}, 'warrior': {'name': 'warrior', 'base': 'warrior', 'family': 'nation', 'foil': None}, 'goldFamous': {'name': 'goldFamous', 'base': 'goldFamous', 'family': 'famous', 'foil': 'gold'}, 'europeFamous': {'name': 'europeFamous', 'base': 'europeFamous', 'family': 'famous', 'foil': 'purple'}, 'asiaFamous': {'name': 'asiaFamous', 'base': 'asiaFamous', 'family': 'famous', 'foil': 'purple'}, 'americasFamous': {'name': 'americasFamous', 'base': 'americasFamous', 'family': 'famous', 'foil': 'purple'}, 'famous': {'name': 'famous', 'base': 'famous', 'family': 'famous', 'foil': 'purple'}}

# 每种卡包的美术相关字段
PACK_KINDS_ART = {'base': {'name': '基础包', 'shelf': None, 'sky': None, 'lon': None, 'famous': False, 'region': None}, 'africa': {'name': '非洲包', 'shelf': 'normal', 'sky': None, 'lon': 20, 'famous': False, 'region': None}, 'asia': {'name': '亚洲包', 'shelf': 'normal', 'sky': None, 'lon': 95, 'famous': False, 'region': None}, 'europe': {'name': '欧洲包', 'shelf': 'normal', 'sky': None, 'lon': 15, 'famous': False, 'region': None}, 'americas': {'name': '美洲包', 'shelf': 'normal', 'sky': None, 'lon': -75, 'famous': False, 'region': None}, 'oceania': {'name': '大洋洲包', 'shelf': 'normal', 'sky': None, 'lon': 145, 'famous': False, 'region': None}, 'rare': {'name': '稀有包', 'shelf': 'blue', 'sky': None, 'lon': None, 'famous': False, 'region': None}, 'gold': {'name': '黄金包', 'shelf': 'gold', 'sky': None, 'lon': None, 'famous': False, 'region': None}, 'past': {'name': '前世回忆包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': False, 'region': None}, 'namesake': {'name': '同名之缘包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': False, 'region': None}, 'cn': {'name': '中国包', 'shelf': 'normal', 'sky': 'asia', 'lon': 105, 'famous': False, 'region': None}, 'cnRare': {'name': '稀有中国包', 'shelf': 'blue', 'sky': 'rare', 'lon': 105, 'famous': False, 'region': None}, 'jp': {'name': '日本包', 'shelf': 'normal', 'sky': 'asia', 'lon': 138, 'famous': False, 'region': None}, 'jpRare': {'name': '稀有日本包', 'shelf': 'blue', 'sky': 'rare', 'lon': 138, 'famous': False, 'region': None}, 'kr': {'name': '韩国包', 'shelf': 'normal', 'sky': 'asia', 'lon': 127, 'famous': False, 'region': None}, 'krRare': {'name': '稀有韩国包', 'shelf': 'blue', 'sky': 'rare', 'lon': 127, 'famous': False, 'region': None}, 'in': {'name': '印度包', 'shelf': 'normal', 'sky': 'asia', 'lon': 78, 'famous': False, 'region': None}, 'inRare': {'name': '稀有印度包', 'shelf': 'blue', 'sky': 'rare', 'lon': 78, 'famous': False, 'region': None}, 'pk': {'name': '巴基斯坦包', 'shelf': 'normal', 'sky': 'asia', 'lon': 70, 'famous': False, 'region': None}, 'pkRare': {'name': '稀有巴基斯坦包', 'shelf': 'blue', 'sky': 'rare', 'lon': 70, 'famous': False, 'region': None}, 'vn': {'name': '越南包', 'shelf': 'normal', 'sky': 'oceania', 'lon': 106, 'famous': False, 'region': None}, 'vnRare': {'name': '稀有越南包', 'shelf': 'blue', 'sky': 'rare', 'lon': 106, 'famous': False, 'region': None}, 'th': {'name': '泰国包', 'shelf': 'normal', 'sky': 'oceania', 'lon': 101, 'famous': False, 'region': None}, 'thRare': {'name': '稀有泰国包', 'shelf': 'blue', 'sky': 'rare', 'lon': 101, 'famous': False, 'region': None}, 'ph': {'name': '菲律宾包', 'shelf': 'normal', 'sky': 'oceania', 'lon': 122, 'famous': False, 'region': None}, 'phRare': {'name': '稀有菲律宾包', 'shelf': 'blue', 'sky': 'rare', 'lon': 122, 'famous': False, 'region': None}, 'id': {'name': '印尼包', 'shelf': 'normal', 'sky': 'oceania', 'lon': 113, 'famous': False, 'region': None}, 'idRare': {'name': '稀有印尼包', 'shelf': 'blue', 'sky': 'rare', 'lon': 113, 'famous': False, 'region': None}, 'tr': {'name': '土耳其包', 'shelf': 'normal', 'sky': 'africa', 'lon': 35, 'famous': False, 'region': None}, 'trRare': {'name': '稀有土耳其包', 'shelf': 'blue', 'sky': 'rare', 'lon': 35, 'famous': False, 'region': None}, 'ir': {'name': '伊朗包', 'shelf': 'normal', 'sky': 'africa', 'lon': 53, 'famous': False, 'region': None}, 'irRare': {'name': '稀有伊朗包', 'shelf': 'blue', 'sky': 'rare', 'lon': 53, 'famous': False, 'region': None}, 'ar': {'name': '阿拉伯包', 'shelf': 'normal', 'sky': 'africa', 'lon': 45, 'famous': False, 'region': None}, 'arRare': {'name': '稀有阿拉伯包', 'shelf': 'blue', 'sky': 'rare', 'lon': 45, 'famous': False, 'region': None}, 'eg': {'name': '埃及包', 'shelf': 'normal', 'sky': 'africa', 'lon': 31, 'famous': False, 'region': None}, 'egRare': {'name': '稀有埃及包', 'shelf': 'blue', 'sky': 'rare', 'lon': 31, 'famous': False, 'region': None}, 'ng': {'name': '尼日利亚包', 'shelf': 'normal', 'sky': 'africa', 'lon': 8, 'famous': False, 'region': None}, 'ngRare': {'name': '稀有尼日利亚包', 'shelf': 'blue', 'sky': 'rare', 'lon': 8, 'famous': False, 'region': None}, 'et': {'name': '埃塞俄比亚包', 'shelf': 'normal', 'sky': 'africa', 'lon': 39, 'famous': False, 'region': None}, 'etRare': {'name': '稀有埃塞俄比亚包', 'shelf': 'blue', 'sky': 'rare', 'lon': 39, 'famous': False, 'region': None}, 'ke': {'name': '肯尼亚包', 'shelf': 'normal', 'sky': 'africa', 'lon': 37, 'famous': False, 'region': None}, 'keRare': {'name': '稀有肯尼亚包', 'shelf': 'blue', 'sky': 'rare', 'lon': 37, 'famous': False, 'region': None}, 'gb': {'name': '英国包', 'shelf': 'normal', 'sky': 'europe', 'lon': -2, 'famous': False, 'region': None}, 'gbRare': {'name': '稀有英国包', 'shelf': 'blue', 'sky': 'rare', 'lon': -2, 'famous': False, 'region': None}, 'fr': {'name': '法国包', 'shelf': 'normal', 'sky': 'europe', 'lon': 2, 'famous': False, 'region': None}, 'frRare': {'name': '稀有法国包', 'shelf': 'blue', 'sky': 'rare', 'lon': 2, 'famous': False, 'region': None}, 'de': {'name': '德国包', 'shelf': 'normal', 'sky': 'europe', 'lon': 10, 'famous': False, 'region': None}, 'deRare': {'name': '稀有德国包', 'shelf': 'blue', 'sky': 'rare', 'lon': 10, 'famous': False, 'region': None}, 'it': {'name': '意大利包', 'shelf': 'normal', 'sky': 'europe', 'lon': 12, 'famous': False, 'region': None}, 'itRare': {'name': '稀有意大利包', 'shelf': 'blue', 'sky': 'rare', 'lon': 12, 'famous': False, 'region': None}, 'es': {'name': '西班牙包', 'shelf': 'normal', 'sky': 'europe', 'lon': -4, 'famous': False, 'region': None}, 'esRare': {'name': '稀有西班牙包', 'shelf': 'blue', 'sky': 'rare', 'lon': -4, 'famous': False, 'region': None}, 'gr': {'name': '希腊包', 'shelf': 'normal', 'sky': 'europe', 'lon': 22, 'famous': False, 'region': None}, 'grRare': {'name': '稀有希腊包', 'shelf': 'blue', 'sky': 'rare', 'lon': 22, 'famous': False, 'region': None}, 'ru': {'name': '俄罗斯包', 'shelf': 'normal', 'sky': 'europe', 'lon': 60, 'famous': False, 'region': None}, 'ruRare': {'name': '稀有俄罗斯包', 'shelf': 'blue', 'sky': 'rare', 'lon': 60, 'famous': False, 'region': None}, 'us': {'name': '美国包', 'shelf': 'normal', 'sky': 'americas', 'lon': -98, 'famous': False, 'region': None}, 'usRare': {'name': '稀有美国包', 'shelf': 'blue', 'sky': 'rare', 'lon': -98, 'famous': False, 'region': None}, 'mx': {'name': '墨西哥包', 'shelf': 'normal', 'sky': 'americas', 'lon': -102, 'famous': False, 'region': None}, 'mxRare': {'name': '稀有墨西哥包', 'shelf': 'blue', 'sky': 'rare', 'lon': -102, 'famous': False, 'region': None}, 'br': {'name': '巴西包', 'shelf': 'normal', 'sky': 'americas', 'lon': -50, 'famous': False, 'region': None}, 'brRare': {'name': '稀有巴西包', 'shelf': 'blue', 'sky': 'rare', 'lon': -50, 'famous': False, 'region': None}, 'pe': {'name': '秘鲁包', 'shelf': 'normal', 'sky': 'americas', 'lon': -75, 'famous': False, 'region': None}, 'peRare': {'name': '稀有秘鲁包', 'shelf': 'blue', 'sky': 'rare', 'lon': -75, 'famous': False, 'region': None}, 'au': {'name': '澳大利亚包', 'shelf': 'normal', 'sky': 'oceania', 'lon': 135, 'famous': False, 'region': None}, 'auRare': {'name': '稀有澳大利亚包', 'shelf': 'blue', 'sky': 'rare', 'lon': 135, 'famous': False, 'region': None}, 'ancient': {'name': '远古包', 'shelf': 'normal', 'sky': 'africa', 'lon': None, 'famous': False, 'region': None}, 'antiquity': {'name': '古代包', 'shelf': 'normal', 'sky': 'asia', 'lon': None, 'famous': False, 'region': None}, 'medieval': {'name': '中世纪包', 'shelf': 'normal', 'sky': 'europe', 'lon': None, 'famous': False, 'region': None}, 'earlymodern': {'name': '近代包', 'shelf': 'normal', 'sky': 'americas', 'lon': None, 'famous': False, 'region': None}, 'modern': {'name': '现代包', 'shelf': 'normal', 'sky': 'oceania', 'lon': None, 'famous': False, 'region': None}, 'superRare': {'name': '超稀有包', 'shelf': 'purple', 'sky': 'rare', 'lon': None, 'famous': False, 'region': None}, 'mega': {'name': '超大稀有包', 'shelf': 'purple', 'sky': 'rare', 'lon': None, 'famous': False, 'region': None}, 'kid': {'name': '儿童包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'youth': {'name': '青年包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'elder': {'name': '老人包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'women': {'name': '女性包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'men': {'name': '男性包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'genius': {'name': '天才包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'beauty': {'name': '美人包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'lucky': {'name': '幸运包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'strong': {'name': '强壮包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'happy': {'name': '幸福包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'warrior': {'name': '战士包', 'shelf': 'normal', 'sky': 'base', 'lon': None, 'famous': False, 'region': None}, 'goldFamous': {'name': '黄金名人包', 'shelf': 'gold', 'sky': None, 'lon': None, 'famous': True, 'region': None}, 'europeFamous': {'name': '欧洲名人包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': True, 'region': 'europe'}, 'asiaFamous': {'name': '亚洲名人包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': True, 'region': 'asia'}, 'americasFamous': {'name': '美洲名人包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': True, 'region': 'americas'}, 'famous': {'name': '名人包', 'shelf': 'purple', 'sky': None, 'lon': None, 'famous': True, 'region': None}}

# ---------------------------------------------------------------------------
# 颜色 / 渐变 / 一个够用的 Canvas2D 语义层
# ---------------------------------------------------------------------------

_RGBA_CACHE: dict = {}


def _parse_color(value):
    """把原版用到的各种颜色写法统一成 (r, g, b, a)：'#rrggbb' / '#rrggbbaa' /
    'rgb(r,g,b)' / 'rgba(r,g,b,a)' / 已经是元组的值。"""
    if isinstance(value, tuple):
        if len(value) == 4:
            return value
        return (value[0], value[1], value[2], 255)
    cached = _RGBA_CACHE.get(value)
    if cached is not None:
        return cached
    s = str(value).strip()
    out = None
    if s.startswith('#'):
        h = s[1:]
        if len(h) == 3:
            h = ''.join(c * 2 for c in h)
        if len(h) == 6:
            out = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        elif len(h) == 8:  # 原版写过 '#ffffffbf' 这种带 alpha 的短写
            out = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
    elif s.startswith('rgb'):
        body = s[s.find('(') + 1:s.rfind(')')]
        parts = [p.strip() for p in body.replace('/', ',').split(',') if p.strip()]
        if len(parts) >= 3:
            alpha = 255
            if len(parts) >= 4:
                a = float(parts[3])
                alpha = int(round((a if a > 1.0 else a * 255)))
            out = (int(round(float(parts[0]))), int(round(float(parts[1]))),
                   int(round(float(parts[2]))), max(0, min(255, alpha)))
    if out is None:
        out = (255, 255, 255, 255)
    _RGBA_CACHE[value] = out
    return out


def _stops_parsed(stops):
    out = []
    for pos, color in stops:
        out.append((float(pos), _parse_color(color)))
    return out


def _interp_stops(stops, t):
    """在 [(pos,(r,g,b,a))] 上线性插值（canvas 的 addColorStop 语义）。"""
    if t <= stops[0][0]:
        return stops[0][1]
    for i in range(1, len(stops)):
        pos, color = stops[i]
        if t <= pos:
            ppos, pcol = stops[i - 1]
            span = (pos - ppos) or 1e-9
            f = (t - ppos) / span
            return (int(pcol[0] + (color[0] - pcol[0]) * f + 0.5),
                    int(pcol[1] + (color[1] - pcol[1]) * f + 0.5),
                    int(pcol[2] + (color[2] - pcol[2]) * f + 0.5),
                    int(pcol[3] + (color[3] - pcol[3]) * f + 0.5))
    return stops[-1][1]


class Gradient:
    """createLinearGradient / createRadialGradient 的返回值。"""

    __slots__ = ('kind', 'stops', 'p0', 'p1', 'c0', 'c1', 'r0', 'r1')

    def __init__(self, kind, p0=(0.0, 0.0), p1=(0.0, 0.0), r0=0.0, r1=1.0):
        self.kind = kind
        self.stops = []
        self.p0 = p0
        self.p1 = p1
        self.c0 = p0
        self.c1 = p1
        self.r0 = float(r0)
        self.r1 = float(r1)

    def add_color_stop(self, t, color):
        self.stops.append((float(t), color))


_GRADIENT_LUT = {}
# Pillow 的 Image.radial_gradient 是"0→255 从圆心到**角**"：
# 级数 g 对应的像素距离是 g*181.019/255；放大到 side×side 后，1 级 = side/360.62 像素。
_RADIAL_UNIT = 360.62


class _AlphaPoint(Image.ImagePointHandler):
    """把 256 级 LUT 套到 L 图上；绕开 Pillow 每次 round(256 次) 的 Python 开销。"""

    __slots__ = ('lut',)

    def __init__(self, lut):
        self.lut = lut

    def point(self, im):
        return im._new(im.im.point(self.lut, None))


def _channel_luts(stops, r0, r1, dist_step):
    """径向渐变：把 256 级灰度映射成 RGBA 四张查找表。

    ``dist_step`` 是"灰度每 1 级对应的像素距离"，这样同一套表可以复用到任意分辨率。

    与原版的差别只有一处：canvas 允许内外圆不同心（锥形渐变），这里按同心处理 ——
    原版只在内半径 2~3 逻辑像素、偏心不到 10 像素的几处用到，肉眼是 1 像素级的高光位移。
    """
    key = (tuple(stops), round(r0, 4), round(r1, 4), round(dist_step, 6))
    hit = _GRADIENT_LUT.get(key)
    if hit is not None:
        return hit
    luts = ([], [], [], [])
    span = (r1 - r0) or 1e-9
    for g in range(256):
        t = (g * dist_step - r0) / span
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        c = _interp_stops(stops, t)
        for ch in range(4):
            luts[ch].append(c[ch])
    _GRADIENT_LUT[key] = luts
    return luts


@lru_cache(maxsize=48)
def _radial_gray(size):
    """size×size 的径向灰度图（圆心的角上是 255），带缓存。"""
    if size == 256:
        return Image.radial_gradient('L')
    return Image.radial_gradient('L').resize((size, size), Image.BILINEAR)


class Canvas:
    """够用的 Canvas2D 子集：仿射 + 路径 + 渐变 + 文字 + 裁剪 + 阴影。

    内部位图是设备像素（最终宽高 × 超采样倍数 ``ss``），对外坐标一律是
    最终像素（与原版 ``ctx.setTransform(s,0,0,s,0,0)`` 之后的逻辑坐标一致）。
    """

    def __init__(self, width, height, ss=2, record=False):
        self.w = int(width)
        self.h = int(height)
        self.ss = int(ss)
        self.dw = self.w * self.ss
        self.dh = self.h * self.ss
        self.img = Image.new('RGBA', (self.dw, self.dh), (0, 0, 0, 0))
        self.out = Image.new('RGBA', (self.w, self.h), (0, 0, 0, 0))
        self.opaque = False
        # 用户空间：0..LOGICAL_W / 0..LOGICAL_H 映射到 0..dw / 0..dh
        sx = self.dw / LOGICAL_W
        sy = self.dh / LOGICAL_H
        self.base = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        self.ctm = list(self.base)
        self._stack = []
        self.path = []
        self._cur = None
        self.fill_style = '#000000'
        self.stroke_style = '#000000'
        self.line_width = 1.0
        self.line_cap = 'butt'
        self.line_join = 'miter'
        self.line_dash = None
        self.global_alpha = 1.0
        self.global_composite = 'source-over'
        self.shadow_color = 'transparent'
        self.shadow_blur = 0.0
        self.shadow_offset_x = 0.0
        self.shadow_offset_y = 0.0
        self.font = '750 10px Archive,sans-serif'
        self.text_align = 'left'
        self.text_baseline = 'alphabetic'
        self.clip_mask = None
        self.record = record
        self.ops = [] if record else None

    # ---------------------------------------------------------------- 变换
    def _dev(self, x, y):
        a, b, c, d, e, f = self.ctm
        return (a * x + c * y + e, b * x + d * y + f)

    def save(self):
        self._stack.append((
            list(self.ctm), self.fill_style, self.stroke_style, self.line_width,
            self.line_cap, self.line_join, list(self.line_dash) if self.line_dash else None,
            self.global_alpha, self.global_composite, self.shadow_color, self.shadow_blur,
            self.shadow_offset_x, self.shadow_offset_y, self.font, self.text_align,
            self.text_baseline, self.clip_mask))

    def restore(self):
        if not self._stack:
            return
        (self.ctm, self.fill_style, self.stroke_style, self.line_width, self.line_cap,
         self.line_join, self.line_dash, self.global_alpha, self.global_composite,
         self.shadow_color, self.shadow_blur, self.shadow_offset_x, self.shadow_offset_y,
         self.font, self.text_align, self.text_baseline, self.clip_mask) = self._stack.pop()

    def set_transform(self, a, b, c, d, e, f):
        self.ctm = [float(a), float(b), float(c), float(d), float(e), float(f)]

    def reset_transform(self):
        self.ctm = list(self.base)

    def translate(self, x, y):
        self.ctm = _mat_mul(self.ctm, [1, 0, 0, 1, x, y])

    def scale(self, x, y):
        self.ctm = _mat_mul(self.ctm, [x, 0, 0, y, 0, 0])

    def rotate(self, angle):
        c, s = math.cos(angle), math.sin(angle)
        self.ctm = _mat_mul(self.ctm, [c, s, -s, c, 0, 0])

    def shear(self, hx, hy):
        self.ctm = _mat_mul(self.ctm, [1, hy, hx, 1, 0, 0])

    # ---------------------------------------------------------------- 度量
    def _px_scale(self):
        a, b, c, d = self.ctm[0], self.ctm[1], self.ctm[2], self.ctm[3]
        return math.sqrt(abs(a * d - b * c)) or 1.0

    def fontset(self):
        size = int(round(self._font_px() * self._px_scale()))
        return fonts.font(max(1, size), 'bold')

    def _font_px(self):
        m = self.font.find('px')
        try:
            return float(self.font[:m].split()[-1])
        except Exception:
            return 10.0

    def measure_text(self, text):
        # canvas 的 measureText 返回用户单位宽度
        return fonts.measure(self.fontset(), text) / self._px_scale()

    def create_linear_gradient(self, x0, y0, x1, y1):
        return Gradient('linear', self._dev(x0, y0), self._dev(x1, y1))

    def create_radial_gradient(self, x0, y0, r0, x1, y1, r1):
        k = self._px_scale()
        g = Gradient('radial', self._dev(x0, y0), self._dev(x1, y1),
                     float(r0) * k, float(r1) * k)
        return g

    # ---------------------------------------------------------------- 路径
    def begin_path(self):
        self.path = []
        self._cur = None

    def break_subpath(self):
        """结束当前子路径：原版中每次 beginPath() 都能做到，批量绘制时需要显式断开。"""
        self._cur = None

    def close_path(self):
        if self._cur is not None:
            self._cur[1] = True

    def move_to(self, x, y):
        self._cur = [[self._dev(x, y)], False]
        self.path.append(self._cur)

    def line_to(self, x, y):
        if self._cur is None:
            self.move_to(x, y)
        else:
            self._cur[0].append(self._dev(x, y))

    def _arc_points(self, cx, cy, rx, ry, rot, a0, a1, ccw):
        """把圆弧折线化成设备空间的点（步长按半径自适应，保证弦高 < 0.25px）。"""
        span = a1 - a0
        if ccw:
            while span > 0:
                span -= TAU
            while span < -TAU:
                span += TAU
        else:
            while span < 0:
                span += TAU
            while span > TAU:
                span -= TAU
        k = self._px_scale()
        rmax = max(abs(rx), abs(ry)) * k
        if rmax <= 0.6:
            step = math.pi / 2
        else:
            step = min(math.pi / 6, max(0.06, 2.0 * math.sqrt(max(0.05, 0.5 / rmax))))
        n = max(2, int(math.ceil(abs(span) / step)))
        if abs(span) >= TAU - 1e-9:
            n = 4 * int(math.ceil(n / 4.0))  # 整圆：保证 0/90/180/270 度都落在折点上
        pts = []
        cr, sr = math.cos(rot), math.sin(rot)
        for i in range(n + 1):
            a = a0 + span * (i / n)
            ex, ey = math.cos(a) * rx, math.sin(a) * ry
            pts.append(self._dev(cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        return pts

    def arc(self, x, y, r, a0, a1, ccw=False):
        pts = self._arc_points(x, y, r, r, 0.0, a0, a1, ccw)
        if self._cur is None:
            self.move_to(x + math.cos(a0) * r, y + math.sin(a0) * r)
            pts = pts[1:]
        self._cur[0].extend(pts)

    def ellipse(self, x, y, rx, ry, rot=0.0, a0=0.0, a1=TAU, ccw=False):
        pts = self._arc_points(x, y, rx, ry, rot, a0, a1, ccw)
        if self._cur is None:
            self.move_to(x, y)
        self._cur[0].extend(pts)

    def rect(self, x, y, w, h):
        self.move_to(x, y)
        self.line_to(x + w, y)
        self.line_to(x + w, y + h)
        self.line_to(x, y + h)
        self.close_path()

    def round_rect(self, x, y, w, h, r):
        k = min(abs(r), abs(w) / 2.0, abs(h) / 2.0)
        if k <= 0.01:
            self.rect(x, y, w, h)
            return
        self.move_to(x + k, y)
        self.line_to(x + w - k, y)
        self.arc(x + w - k, y + k, k, -math.pi / 2, 0.0)
        self.line_to(x + w, y + h - k)
        self.arc(x + w - k, y + h - k, k, 0.0, math.pi / 2)
        self.line_to(x + k, y + h)
        self.arc(x + k, y + h - k, k, math.pi / 2, math.pi)
        self.line_to(x, y + k)
        self.arc(x + k, y + k, k, math.pi, math.pi * 1.5)
        self.close_path()

    def quadratic_curve_to(self, cx, cy, x, y):
        if self._cur is None:
            self.move_to(cx, cy)
        p0 = self._cur[0][-1]
        p1 = self._dev(cx, cy)
        p2 = self._dev(x, y)
        n = 10 if abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) + abs(p2[0] - p0[0]) + abs(p2[1] - p0[1]) < 60 else 20
        for i in range(1, n + 1):
            t = i / n
            u = 1.0 - t
            self._cur[0].append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                                 u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))

    def bezier_curve_to(self, c1x, c1y, c2x, c2y, x, y):
        if self._cur is None:
            self.move_to(c1x, c1y)
        p0 = self._cur[0][-1]
        p1 = self._dev(c1x, c1y)
        p2 = self._dev(c2x, c2y)
        p3 = self._dev(x, y)
        rough = sum(abs(p[0] - p0[0]) + abs(p[1] - p0[1]) for p in (p1, p2, p3))
        n = 12 if rough < 60 else (20 if rough < 200 else 28)
        for i in range(1, n + 1):
            t = i / n
            u = 1.0 - t
            self._cur[0].append((
                u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))

    def move_to_path(self, points, closed=True):
        """直接以用户坐标点序列开始一条子路径（Path2D 的 SVG 路径用）。"""
        self.begin_path()
        for i, (x, y) in enumerate(points):
            if i == 0:
                self.move_to(x, y)
            else:
                self.line_to(x, y)
        if closed:
            self.close_path()

    # ---------------------------------------------------------------- 光栅化
    def _bounds(self, subs):
        x0 = y0 = float('inf')
        x1 = y1 = float('-inf')
        for s in subs:
            pts = s[0]
            for p in pts:
                if p[0] < x0:
                    x0 = p[0]
                if p[0] > x1:
                    x1 = p[0]
                if p[1] < y0:
                    y0 = p[1]
                if p[1] > y1:
                    y1 = p[1]
        return x0, y0, x1, y1

    def _clamp_box(self, x0, y0, x1, y1, pad=2):
        bx0 = max(0, int(math.floor(x0)) - pad)
        by0 = max(0, int(math.floor(y0)) - pad)
        bx1 = min(self.dw, int(math.ceil(x1)) + pad)
        by1 = min(self.dh, int(math.ceil(y1)) + pad)
        if bx1 <= bx0 or by1 <= by0:
            return None
        return (bx0, by0, bx1, by1)

    def _mask_for(self, subs, rule, stroke_width=0):
        x0, y0, x1, y1 = self._bounds(subs)
        if stroke_width:
            x0 -= stroke_width
            y0 -= stroke_width
            x1 += stroke_width
            y1 += stroke_width
        box = self._clamp_box(x0, y0, x1, y1)
        if box is None:
            return None, None
        w = box[2] - box[0]
        h = box[3] - box[1]
        if rule == 'evenodd' and len(subs) > 1:
            mask = None
            for s in subs:
                one = Image.new('L', (w, h), 0)
                pts = [(p[0] - box[0], p[1] - box[1]) for p in s[0]]
                if len(pts) >= 3:
                    ImageDraw.Draw(one).polygon(pts, fill=255)
                if mask is None:
                    mask = one
                else:
                    mask = ImageChops.logical_xor(mask.convert('1'), one.convert('1')).convert('L')
        else:
            mask = Image.new('L', (w, h), 0)
            d = ImageDraw.Draw(mask)
            for s in subs:
                pts = [(p[0] - box[0], p[1] - box[1]) for p in s[0]]
                if len(pts) >= 3:
                    d.polygon(pts, fill=255)
                elif len(pts) == 2:
                    d.line(pts, fill=255, width=1)
        if self.clip_mask is not None:
            mask = ImageChops.multiply(mask, self.clip_mask.crop(box))
        return box, mask

    def _stroke_mask(self, subs):
        width = max(1, int(round(self.line_width * self._px_scale())))
        x0, y0, x1, y1 = self._bounds(subs)
        box = self._clamp_box(x0, y0, x1, y1, pad=width + 2)
        if box is None:
            return None, None
        mask = Image.new('L', (box[2] - box[0], box[3] - box[1]), 0)
        d = ImageDraw.Draw(mask)
        for s in subs:
            pts = [(p[0] - box[0], p[1] - box[1]) for p in s[0]]
            if s[1] and len(pts) > 2:
                pts = pts + [pts[0]]
            if len(pts) < 2:
                if len(pts) == 1:
                    r = width / 2.0
                    d.ellipse([pts[0][0] - r, pts[0][1] - r, pts[0][0] + r, pts[0][1] + r], fill=255)
                continue
            for seg in (self._dash(pts) if self.line_dash else [pts]):
                if len(seg) < 2:
                    continue
                d.line(seg, fill=255, width=width, joint='curve')
            if self.line_cap == 'round' and not self.line_dash:
                r = width / 2.0
                for p in (pts[0], pts[-1]):
                    d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=255)
        if self.clip_mask is not None:
            mask = ImageChops.multiply(mask, self.clip_mask.crop(box))
        return box, mask

    def _dash(self, pts):
        on, off = self.line_dash[0], self.line_dash[1]
        out = []
        cur = []
        phase_on = True
        remain = on
        for i in range(1, len(pts)):
            ax, ay = pts[i - 1]
            bx, by = pts[i]
            seg = math.hypot(bx - ax, by - ay)
            pos = 0.0
            while pos < seg:
                step = min(remain, seg - pos)
                nx = ax + (bx - ax) * ((pos + step) / seg)
                ny = ay + (by - ay) * ((pos + step) / seg)
                if phase_on:
                    if not cur:
                        cur = [(ax + (bx - ax) * (pos / seg), ay + (by - ay) * (pos / seg))]
                    cur.append((nx, ny))
                pos += step
                remain -= step
                if remain <= 1e-6:
                    if phase_on and len(cur) > 1:
                        out.append(cur)
                        cur = []
                    phase_on = not phase_on
                    remain = on if phase_on else off
            if phase_on and not cur:
                cur = [(ax, ay)]
            if phase_on:
                if not cur:
                    cur = [(ax, ay)]
                cur.append((bx, by))
        if phase_on and len(cur) > 1:
            out.append(cur)
        return out

    # -- 合成 -----------------------------------------------------------
    def _alpha_lut(self, alpha):
        key = int(round(alpha * 255))
        lut = _ALPHA_LUTS.get(key)
        if lut is None:
            lut = [int(v * key / 255.0 + 0.5) for v in range(256)]
            _ALPHA_LUTS[key] = lut
        return lut

    def _fill_color(self, box, mask, color):
        r, g, b, a = _parse_color(color)
        alpha = (a / 255.0) * self.global_alpha
        if alpha <= 0.0:
            return
        if mask is None:
            if alpha >= 1.0:
                self.img.paste((r, g, b, 255), box)
                self.opaque = True
            else:
                self.img.paste((r, g, b, 255), box,
                               Image.new('L', (box[2] - box[0], box[3] - box[1]),
                                         int(round(alpha * 255))))
            return
        if alpha < 1.0:
            if self.opaque and self.global_composite == 'source-over':
                self.img.paste((r, g, b, 255), box, mask.point(_AlphaPoint(self._alpha_lut(alpha))))
                return
            mask = mask.point(_AlphaPoint(self._alpha_lut(alpha)))
        if mask is None:
            mask = Image.new('L', (box[2] - box[0], box[3] - box[1]), 255)
        if self.opaque and self.global_composite == 'source-over':
            # 画布已经不透明：paste(color, box, mask) 与 source-over 完全等价，但快得多
            self.img.paste((r, g, b, 255), box, mask)
            return
        layer = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (r, g, b, 255))
        layer.putalpha(mask)
        self._blend(layer, box)

    def _blend(self, layer, box):
        """把 layer 合成到画布上（支持 soft-light 之类的混合模式）。"""
        bx0, by0 = max(0, box[0]), max(0, box[1])
        bx1, by1 = min(self.dw, box[2]), min(self.dh, box[3])
        if bx1 <= bx0 or by1 <= by0:
            return
        if (bx0, by0, bx1, by1) != (box[0], box[1], box[2], box[3]):
            layer = layer.crop((bx0 - box[0], by0 - box[1], bx1 - box[0], by1 - box[1]))
        if self.global_composite == 'soft-light':
            base = self.img.crop((bx0, by0, bx1, by1))
            blended = ImageChops.soft_light(base.convert('RGB'),
                                           layer.convert('RGB')).convert('RGBA')
            blended.putalpha(layer.getchannel('A'))
            base.alpha_composite(blended)
            self.img.paste(base, (bx0, by0))
        else:
            self.img.alpha_composite(layer, (bx0, by0))

    def _gradient_image(self, grad, box):
        """在 box 内生成渐变 RGBA 图。

        径向渐变在 1/div 分辨率上算（div 按块的尺寸取），再放大回 box ——
        径向渐变本身极其平缓，肉眼看不出差别，但省掉 4~16 倍的工作量。
        """
        w = box[2] - box[0]
        h = box[3] - box[1]
        if not grad.stops:
            return Image.new('RGBA', (w, h), (0, 0, 0, 0))
        stops = _stops_parsed(grad.stops)
        if grad.kind == 'linear':
            p0 = (grad.p0[0] - box[0], grad.p0[1] - box[1])
            p1 = (grad.p1[0] - box[0], grad.p1[1] - box[1])
            short = min(w, h)
            div = 1 if short <= 96 else (2 if short <= 320 else 4)
            if div == 1:
                return dw.linear_gradient((w, h), [(p, c) for p, c in stops], p0, p1)
            bw = max(2, int(round(w / float(div))))
            bh = max(2, int(round(h / float(div))))
            small = dw.linear_gradient((bw, bh), [(p, c) for p, c in stops],
                                       (p0[0] / div, p0[1] / div), (p1[0] / div, p1[1] / div))
            return small.resize((w, h), Image.BILINEAR)
        r1 = max(0.5, grad.r1)
        cx, cy = grad.c1
        short = min(w, h)
        div = 1 if short <= 48 else (2 if short <= 160 else 4)
        bw = max(2, int(round(w / float(div))))
        bh = max(2, int(round(h / float(div))))
        r1w = r1 / div
        side = max(2, int(round(2 * r1w)))
        proto = _radial_gray(side)
        gx0 = int(math.floor(((cx - r1) - box[0]) / float(div)))
        gy0 = int(math.floor(((cy - r1) - box[1]) / float(div)))
        small = Image.new('L', (bw, bh), 255)  # 半径之外：t=1
        px0, py0 = max(0, gx0), max(0, gy0)
        px1, py1 = min(bw, gx0 + side), min(bh, gy0 + side)
        if px1 > px0 and py1 > py0:
            small.paste(proto.crop((px0 - gx0, py0 - gy0, px1 - gx0, py1 - gy0)), (px0, py0))
        luts = _channel_luts(stops, grad.r0 / div, r1w, side / _RADIAL_UNIT)
        out = Image.merge('RGBA', [small.point(_AlphaPoint(lut)) for lut in luts])
        if out.size != (w, h):
            out = out.resize((w, h), Image.BILINEAR)
        return out

    def _paint(self, box, mask, style, is_stroke=False):
        """mask 为 None 表示"整块覆盖"，可以完全跳过遮罩运算。"""
        if box is None:
            return
        plain = mask is None
        full = plain or (box[0] <= 0 and box[1] <= 0 and box[2] >= self.dw and box[3] >= self.dh)
        if isinstance(style, Gradient):
            gi = self._gradient_image(style, box)
            opaque_stops = all(c[3] >= 255 for _, c in _stops_parsed(style.stops))
            if plain:
                if opaque_stops and self.global_alpha >= 1.0 \
                        and self.global_composite == 'source-over':
                    self.img.paste(gi, box)
                    self.opaque = True
                else:
                    if self.global_alpha < 1.0:
                        gi = gi.copy()
                        gi.putalpha(gi.getchannel('A').point(_AlphaPoint(self._alpha_lut(self.global_alpha))))
                    self._blend(gi, box)
                return
            if self.global_alpha < 1.0:
                mask = mask.point(_AlphaPoint(self._alpha_lut(self.global_alpha)))
            if full and not is_stroke and self.global_composite == 'source-over' and opaque_stops:
                self.img.paste(gi.convert('RGB'), box, mask)  # 需要去 alpha 才能配遮罩
                self.opaque = True
                return
            gi.putalpha(ImageChops.multiply(gi.getchannel('A'), mask))
            self._blend(gi, box)
        else:
            self._fill_color(box, mask, style)
            if full and not is_stroke and _parse_color(style)[3] >= 255 \
                    and self.global_alpha >= 1.0 and self.global_composite == 'source-over':
                self.opaque = True

    def _shadow(self, box, mask):
        if self.shadow_blur <= 0 and self.shadow_color in (None, 'transparent'):
            return
        r, g, b, a = _parse_color(self.shadow_color)
        if a == 0:
            return
        layer = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (r, g, b, 255))
        layer.putalpha(mask)
        sigma = max(0.4, self.shadow_blur / 2.0 * self._px_scale())
        layer = layer.filter(ImageFilter.GaussianBlur(sigma))
        layer.putalpha(layer.getchannel('A').point(_AlphaPoint(self._alpha_lut(a / 255.0))))
        dx = int(round(self.shadow_offset_x * self._px_scale()))
        dy = int(round(self.shadow_offset_y * self._px_scale()))
        self._blend(layer, (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy))

    # -- 对外绘制 ---------------------------------------------------------
    def fill(self, rule='nonzero'):
        subs = [s for s in self.path if len(s[0]) >= 3]
        if subs:
            box, mask = self._mask_for(subs, rule)
            if box is not None:
                self._shadow(box, mask)
                self._paint(box, mask, self.fill_style)
        self._record('fill', rule=rule, style=self.fill_style, subs=subs, alpha=self.global_alpha)

    def stroke(self):
        subs = [s for s in self.path if len(s[0]) >= 2]
        if subs:
            box, mask = self._stroke_mask(subs)
            if box is not None:
                self._shadow(box, mask)
                self._paint(box, mask, self.stroke_style, True)
        self._record('stroke', style=self.stroke_style, subs=subs,
                     width=self.line_width, alpha=self.global_alpha)

    def clip(self, rule='nonzero'):
        subs = [s for s in self.path if len(s[0]) >= 3]
        if not subs:
            return
        box, mask = self._mask_for(subs, rule)
        if box is None:
            self.clip_mask = Image.new('L', (self.dw, self.dh), 0)
            self._record('clip', rule=rule, subs=subs, alpha=self.global_alpha)
            return
        full = Image.new('L', (self.dw, self.dh), 0)
        full.paste(mask, (box[0], box[1]))
        self.clip_mask = full if self.clip_mask is None else ImageChops.multiply(self.clip_mask, full)
        self._record('clip', rule=rule, subs=subs)

    def fill_rect(self, x, y, w, h):
        self.begin_path()
        self.rect(x, y, w, h)
        subs = [s for s in self.path if len(s[0]) >= 3]
        box, mask = self._mask_for(subs, 'nonzero')
        if box is not None:
            self._shadow(box, mask)
            if (self.clip_mask is None and box == (0, 0, self.dw, self.dh)):
                mask = None  # 整块覆盖：不需要遮罩
            self._paint(box, mask, self.fill_style)
        self._record('fillRect', style=self.fill_style, alpha=self.global_alpha,
                     pts=[self._dev(x, y), self._dev(x + w, y + h)])

    def stroke_rect(self, x, y, w, h):
        self.begin_path()
        self.rect(x, y, w, h)
        subs = [s for s in self.path if len(s[0]) >= 2]
        box, mask = self._stroke_mask(subs)
        if box is not None:
            self._shadow(box, mask)
            self._paint(box, mask, self.stroke_style, True)
        self._record('strokeRect', style=self.stroke_style,
                     pts=[self._dev(x, y), self._dev(x + w, y + h)],
                     width=self.line_width, alpha=self.global_alpha)

    # -- 文字 -------------------------------------------------------------
    def _text_metrics(self, text, fs):
        width = fonts.measure(fs, text)
        ascent, descent = fs.cjk.getmetrics()
        return width, ascent, descent

    def _text_layer(self, text, x, y, style, stroke_width=0):
        fs = self.fontset()
        width, ascent, descent = self._text_metrics(text, fs)
        ax, ay = self._dev(x, y)
        if self.text_align == 'center':
            ax -= width / 2.0
        elif self.text_align == 'right':
            ax -= width
        if self.text_baseline == 'middle':
            ay += (ascent - descent) / 2.0
        elif self.text_baseline == 'top':
            ay += ascent
        elif self.text_baseline == 'bottom':
            ay -= descent
        pad = int(stroke_width * 2) + 3
        bx0 = int(math.floor(ax)) - pad
        by0 = int(math.floor(ay - ascent)) - pad
        bx1 = int(math.ceil(ax + width)) + pad
        by1 = int(math.ceil(ay + descent)) + pad
        box = self._clamp_box(bx0, by0, bx1, by1, pad=0)
        if box is None:
            return None, None
        layer = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        color = _parse_color(style)
        if isinstance(style, Gradient):
            color = _parse_color(style.stops[0][1]) if style.stops else (255, 255, 255, 255)
        ox = ax - box[0]
        oy = ay - box[1]
        stroke_fill = None
        sw = 0
        if stroke_width > 0:
            sw = max(1, int(round(stroke_width * self._px_scale())))
            stroke_fill = color
        cx = ox
        for cjk, run in fonts.split_runs(text):
            f = fonts.runs_font(fs, cjk)
            for ch in run:
                d.text((cx, oy), ch, font=f, fill=color, anchor='ls',
                       stroke_width=sw, stroke_fill=stroke_fill)
                cx += f.getlength(ch)
        if self.global_alpha < 1.0:
            layer.putalpha(layer.getchannel('A').point(_AlphaPoint(self._alpha_lut(self.global_alpha))))
        if self.clip_mask is not None:
            layer.putalpha(ImageChops.multiply(layer.getchannel('A'), self.clip_mask.crop(box)))
        return box, layer

    def fill_text(self, text, x, y):
        box, layer = self._text_layer(text, x, y, self.fill_style)
        if box is not None:
            self._blend(layer, box)
        self._record('fillText', style=self.fill_style, text=text,
                     align=self.text_align, baseline=self.text_baseline,
                     font=self.font, alpha=self.global_alpha, pt=[self._dev(x, y)])

    def stroke_text(self, text, x, y):
        box, layer = self._text_layer(text, x, y, self.stroke_style,
                                      stroke_width=max(0.1, self.line_width))
        if box is not None:
            self._blend(layer, box)
        self._record('strokeText', style=self.stroke_style, text=text,
                     align=self.text_align, baseline=self.text_baseline,
                     font=self.font, alpha=self.global_alpha, pt=[self._dev(x, y)])

    def paint_path2d(self, subs, style=None):
        """Path2D(svgpath) + fill()：原版 FAMOUS_REGION_EMBLEMS 用（可能有多条子路径）。"""
        self.begin_path()
        for sub in subs:
            for i, (x, y) in enumerate(sub):
                if i:
                    self.line_to(x, y)
                else:
                    self.move_to(x, y)
            self.close_path()
        old = self.fill_style
        if style is not None:
            self.fill_style = style
        self.fill()
        self.fill_style = old

    # -- 记录（对照原版 dev/tools/packart_ref.mjs 的记录模式） -------------
    def _rec_pt(self, point):
        inv = 1.0 / self.ss
        return [round(point[0] * inv, 2), round(point[1] * inv, 2)]

    def _rec_style(self, style):
        """把 style 变成 '颜色字符串' 或 'linear'/'radial'，并返回 (style, grad 详情)。"""
        if not isinstance(style, Gradient):
            return _color_text(style), None
        stops = [[float(t), _color_text(c)] for t, c in style.stops]
        inv = 1.0 / self.ss
        if style.kind == 'linear':
            return 'linear', {'kind': 'linear', 'p0': self._rec_pt(style.p0),
                              'p1': self._rec_pt(style.p1), 'stops': stops}
        return 'radial', {'kind': 'radial', 'c1': self._rec_pt(style.c1),
                          'r0': round(style.r0 * inv, 2), 'r1': round(style.r1 * inv, 2),
                          'stops': stops}

    def _record(self, op, **kw):
        if not self.record:
            return
        entry = {'op': op}
        if 'subs' in kw:
            entry['subs'] = [[self._rec_pt(p) for p in s[0]] for s in kw.pop('subs')]
        if 'pts' in kw:
            entry['pts'] = [self._rec_pt(p) for p in kw.pop('pts')]
        if 'style' in kw:
            style, grad = self._rec_style(kw.pop('style'))
            entry['style'] = style
            if grad is not None:
                entry['grad'] = grad
        entry.update(kw)
        self.ops.append(entry)

    # -- 收尾 -------------------------------------------------------------
    def flush(self):
        """把当前超采样层降采样后合到最终图层，并开一层新的透明超采样层。"""
        if self.ss > 1 and self.dw % self.w == 0 and self.dw // self.w == self.ss:
            small = self.img.reduce(self.ss)  # 整数倍降采样：盒式滤波，等价于 SS 平均
        else:
            small = self.img.resize((self.w, self.h), Image.BOX)
        self.out.alpha_composite(small, (0, 0))
        self.img = Image.new('RGBA', (self.dw, self.dh), (0, 0, 0, 0))
        self.opaque = False

    def composite_globe(self, cx, cy, radius, spin):
        """贴地球：按最终像素 1:1 绘制（与原版 312 宽下的位图分辨率一致）。"""
        self._record('globe', pts=[(cx - radius, cy - radius)],
                     r=round(radius, 2), spin=round(spin, 4))
        self.flush()
        globe = _globe_image(radius, spin)
        self.out.alpha_composite(globe, (int(round(cx - radius)), int(round(cy - radius))))

    def result(self):
        self.flush()
        return self.out

    def downsample(self, target=None):
        target = target or (self.w, self.h)
        if self.img.size == target:
            return self.img
        return self.img.resize(target, Image.LANCZOS)


_ALPHA_LUTS: dict = {}


def _mat_mul(m, n):
    """Canvas 的变换叠加：m 之后再作用 n（先 m 后 n 的点变换 = n·m）。"""
    return [m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
            m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5]]


def _rgba(hex_or_tuple, alpha):
    """原版 ``rgba(hex, a)``。"""
    r, g, b, _ = _parse_color(hex_or_tuple)
    return 'rgba(%d,%d,%d,%s)' % (r, g, b, ('%g' % alpha))


def _shade(value, k):
    """原版 ``shade(hex, k)``：k<0 变暗，k>0 变亮，结果是 ``rgb()`` 写法。

    这里不用 ``draw.shade``：它用 Python 的 ``round``（银行家舍入），
    遇到 190.5 会给出 190，而原版 JS 的 ``Math.round`` 给 191。
    """
    r, g, b, _ = _parse_color(value)
    out = []
    for v in (r, g, b):
        x = v * (1 + k) if k < 0 else v + (255 - v) * k
        out.append(max(0, min(255, int(math.floor(x + 0.5)))))
    return 'rgb(%d,%d,%d)' % (out[0], out[1], out[2])


def _mix_hex(a, b, t):
    return dw.mix(a, b, t)


# ---------------------------------------------------------------------------
# 原版 randomFor：确定性伪随机（与 JS 的 imul/int32 语义逐位一致）
# ---------------------------------------------------------------------------

def random_for(seed, salt=0):
    """原版 ``randomFor(id, salt)``：确定性伪随机（JS imul / uint32 位移逐位一致）。"""
    m = 0xFFFFFFFF
    salt = int(salt) & m

    def mix(s):
        x = ((s ^ (s >> 16)) * 0x21F0AAAD) & m
        x = ((x ^ (x >> 15)) * 0x735A2D97) & m
        return (x ^ (x >> 15)) & m

    sid = int(seed)
    low = sid & m
    high = (sid >> 32) & m
    st = [mix((low ^ salt) & m), mix((high ^ salt ^ 0x85EBCA6B) & m),
          mix((low ^ 0x9E3779B9) & m), mix((high ^ 0x6D2B79F5) & m)]

    def nxt():
        a, b, c, d = st
        value = (a + b + d) & m
        st[3] = (d + 1) & m
        st[0] = (b ^ (b >> 9)) & m
        st[1] = (c + ((c << 3) & m)) & m
        st[2] = ((((c << 21) & m) | (c >> 11)) + value) & m
        return value / 4294967296.0

    return nxt

# ---------------------------------------------------------------------------
# 夜空 / 镭射 / 地面 / 纹样 / 符号
# ---------------------------------------------------------------------------

def paint_space(ctx, w, h, seed, kind='base'):
    """paintSpace：底色渐变 + 5 团星云 + 星点 + 7 颗十字星。"""
    u = w / 104.0
    r = random_for(seed, 0x57A2C3)
    sky = PACK_SKIES.get(kind) or PACK_SKIES['base']
    base, neb = sky[0], sky[1]
    g = ctx.create_linear_gradient(0, 0, w * 0.6, h)
    g.add_color_stop(0, base[0])
    g.add_color_stop(0.5, base[1])
    g.add_color_stop(1, base[2])
    ctx.fill_style = g
    ctx.fill_rect(0, 0, w, h)
    for x, y, rad, c, a in ((0.18, 0.22, 0.6, neb[0], 0.45), (0.88, 0.72, 0.62, neb[1], 0.38),
                            (0.62, 0.12, 0.42, neb[2], 0.24), (0.22, 0.88, 0.5, neb[3], 0.32),
                            (0.8, 0.35, 0.3, neb[4], 0.14)):
        n = ctx.create_radial_gradient(x * w, y * h, 0, x * w, y * h, rad * w)
        n.add_color_stop(0, _rgba(c, a))
        n.add_color_stop(1, _rgba(c, 0))
        ctx.fill_style = n
        ctx.fill_rect(0, 0, w, h)
    count = int(round((w / u) * (h / u) * 0.034))
    for _ in range(count):
        big = r() > 0.92
        alpha = 0.25 + r() * 0.75
        ctx.fill_style = 'rgba(255,255,255,%s)' % _num(alpha)
        ctx.begin_path()
        ctx.arc(r() * w, r() * h, (0.32 + r() * 0.3 if big else 0.1 + r() * 0.2) * u, 0, TAU)
        ctx.fill()
    for _ in range(7):
        x = r() * w
        y = r() * h
        k = (0.7 + r() * 1.3) * u
        glow = ctx.create_radial_gradient(x, y, 0, x, y, k * 3)
        glow.add_color_stop(0, 'rgba(200,215,255,.5)')
        glow.add_color_stop(1, 'rgba(200,215,255,0)')
        ctx.fill_style = glow
        ctx.fill_rect(x - k * 3, y - k * 3, k * 6, k * 6)
        ctx.fill_style = '#ffffff'
        ctx.begin_path()
        ctx.move_to(x, y - k * 2)
        ctx.quadratic_curve_to(x, y, x + k * 2, y)
        ctx.quadratic_curve_to(x, y, x, y + k * 2)
        ctx.quadratic_curve_to(x, y, x - k * 2, y)
        ctx.quadratic_curve_to(x, y, x, y - k * 2)
        ctx.fill()


def paint_foil(ctx, w, h, tone, seed):
    """paintFoil：镭射包的多色斜条 + 软光棱镜 + 高光条 + 十字星。"""
    stops = FOILS[tone][0]
    r = random_for(seed, 0x51F0)
    g = ctx.create_linear_gradient(0, 0, w, h)
    for i, c in enumerate(stops):
        g.add_color_stop(i / (len(stops) - 1), c)
    ctx.fill_style = g
    ctx.fill_rect(0, 0, w, h)
    hues = ['#ff7ad0', '#7ad8ff', '#fff3a0', '#9dffd0', '#c9a0ff']
    ctx.save()
    ctx.global_composite = 'soft-light'
    # 原版是 14 次独立的 fill（各自一条斜条，颜色按 hues 循环）。这些斜条同斜率、
    # 间隔 (w+h)/13 逻辑像素、条宽最多 10，彼此**完全不相交**，所以把同色的合成一条
    # 路径只 fill 一次，像素结果不变（soft-light 各自独立），但整画布混合从 14 次降到 5 次。
    bands = {}
    for i in range(14):
        x = -h + i * (w + h) / 13
        bw = 3 + r() * 7
        ctx.begin_path()
        ctx.move_to(x, 0)
        ctx.line_to(x + bw, 0)
        ctx.line_to(x + bw + h * 0.6, h)
        ctx.line_to(x + h * 0.6, h)
        ctx.close_path()
        bands.setdefault(i % len(hues), []).extend(ctx.path)
    for index in sorted(bands):
        ctx.path = bands[index]
        ctx.fill_style = _rgba(hues[index], 0.5)
        ctx.fill()
    ctx.restore()
    for i in range(5):
        x = -h * 0.4 + i * (w + h) / 4
        s = ctx.create_linear_gradient(x, 0, x + 16, 0)
        s.add_color_stop(0, 'rgba(255,255,255,0)')
        s.add_color_stop(0.5, 'rgba(255,255,255,.32)')
        s.add_color_stop(1, 'rgba(255,255,255,0)')
        ctx.save()
        ctx.shear(0.6, 0)
        ctx.fill_style = s
        ctx.fill_rect(x - h * 0.3, 0, 16, h)
        ctx.restore()
    for _ in range(26):
        x = r() * w
        y = r() * h
        k = 0.5 + r() * 1.1
        ctx.fill_style = 'rgba(255,255,255,.95)'
        ctx.begin_path()
        ctx.move_to(x, y - k * 2)
        ctx.quadratic_curve_to(x, y, x + k * 2, y)
        ctx.quadratic_curve_to(x, y, x, y + k * 2)
        ctx.quadratic_curve_to(x, y, x - k * 2, y)
        ctx.quadratic_curve_to(x, y, x, y - k * 2)
        ctx.fill()


def paint_ground(ctx, w, h, c1, c2):
    """paintGround：斜向双色底 + 中心提亮/压暗。"""
    g = ctx.create_linear_gradient(0, 0, w * 0.3, h)
    g.add_color_stop(0, c1)
    g.add_color_stop(1, c2)
    ctx.fill_style = g
    ctx.fill_rect(0, 0, w, h)
    v = ctx.create_radial_gradient(w / 2, h * 0.42, 10, w / 2, h * 0.42, h * 0.7)
    v.add_color_stop(0, 'rgba(255,255,255,.14)')
    v.add_color_stop(1, 'rgba(0,0,0,.22)')
    ctx.fill_style = v
    ctx.fill_rect(0, 0, w, h)


def paint_pattern(ctx, w, h, kind):
    """paintPattern：前世回忆的青海波纹样 / 同名之缘的缠枝小花。"""
    if kind == 'past':
        g = ctx.create_linear_gradient(0, 0, 0, h)
        g.add_color_stop(0, '#16324f')
        g.add_color_stop(0.55, '#1d4b5e')
        g.add_color_stop(1, '#0c1c30')
        ctx.fill_style = g
        ctx.fill_rect(0, 0, w, h)
        rr = 8.0
        ctx.line_width = 0.32
        # 原版是三重循环里逐条 beginPath/arc/stroke。**同一行**里的半圆彼此不相交
        # （圆心相距 2R，最多半径 R），所以按"行 + 半径层"合成一次 stroke 像素完全一致；
        # 只有跨行之间按原顺序叠加，波纹交叠的加深效果得以保留。
        row = 0
        y = -rr
        while y < h + rr:
            for k in range(3):
                ctx.stroke_style = 'rgba(150,230,235,%s)' % _num(0.16 - k * 0.035)
                ctx.begin_path()
                x = (rr if row % 2 else 0.0) - rr
                while x < w + rr:
                    ctx.arc(x, y, rr - k * 2.4, math.pi, TAU)
                    ctx.break_subpath()  # 每条半圆自成一段，和原版逐条 stroke 一致
                    x += rr * 2
                ctx.stroke()
            row += 1
            y += rr * 0.5
        fog = ctx.create_radial_gradient(52, 64, 4, 52, 64, 48)
        fog.add_color_stop(0, 'rgba(190,240,250,.32)')
        fog.add_color_stop(1, 'rgba(190,240,250,0)')
        ctx.fill_style = fog
        ctx.fill_rect(0, 0, w, h)
        return
    g = ctx.create_linear_gradient(0, 0, w * 0.5, h)
    g.add_color_stop(0, '#7a1f3d')
    g.add_color_stop(0.5, '#9c2a48')
    g.add_color_stop(1, '#4a0f24')
    ctx.fill_style = g
    ctx.fill_rect(0, 0, w, h)
    s = 9.0
    ctx.stroke_style = 'rgba(255,205,215,.13)'
    ctx.line_width = 0.3
    # 原版是逐条 beginPath/stroke 的 24 条斜线。同族的线互相平行、永不相交，
    # 所以把一族合成一次 stroke，像素结果与逐条绘制**完全一致**（同色同 alpha 的
    # over 叠加与顺序无关），但省掉 20 多次整画布遮罩。两组之间仍各自叠加成网格。
    for family in (0, 1):
        ctx.begin_path()
        x = -h
        while x < w + h:
            if family == 0:
                ctx.move_to(x, 0)
                ctx.line_to(x + h, h)
            else:
                ctx.move_to(x + h, 0)
                ctx.line_to(x, h)
            x += s
        ctx.stroke()
    y = 0.0
    while y < h + s:
        x = (s / 2.0 if int(y / s) % 2 else 0.0)
        while x < w + s:
            ctx.fill_style = 'rgba(255,215,190,.22)'
            for ai in range(4):
                ctx.begin_path()
                ctx.ellipse(x + math.cos(ai * math.pi / 2) * 1.1, y + math.sin(ai * math.pi / 2) * 1.1,
                            0.9, 0.55, ai * math.pi / 2, 0, TAU)
                ctx.fill()
            ctx.fill_style = 'rgba(255,230,160,.5)'
            ctx.begin_path()
            ctx.arc(x, y, 0.35, 0, TAU)
            ctx.fill()
            x += s
        y += s
    glow = ctx.create_radial_gradient(52, 64, 4, 52, 64, 46)
    glow.add_color_stop(0, 'rgba(255,200,170,.3)')
    glow.add_color_stop(1, 'rgba(255,200,170,0)')
    ctx.fill_style = glow
    ctx.fill_rect(0, 0, w, h)


def _four_star(ctx, x, y, s):
    """paintSpace/paintSymbol 通用的四角星。"""
    ctx.begin_path()
    ctx.move_to(x, y - s * 2)
    ctx.quadratic_curve_to(x, y, x + s * 2, y)
    ctx.quadratic_curve_to(x, y, x, y + s * 2)
    ctx.quadratic_curve_to(x, y, x - s * 2, y)
    ctx.quadratic_curve_to(x, y, x, y - s * 2)
    ctx.fill()


def paint_symbol(ctx, kind):
    """paintSymbol：前世回忆的沙漏 / 同名之缘的双环红线。"""
    cx, cy = 52.0, 64.6
    if kind == 'past':
        ctx.stroke_style = 'rgba(210,245,250,.85)'
        ctx.line_width = 0.6
        ctx.begin_path()
        ctx.arc(cx, cy, 23, 0, TAU)
        ctx.stroke()
        ctx.line_width = 0.25
        ctx.begin_path()
        ctx.arc(cx, cy, 20.6, 0, TAU)
        ctx.stroke()
        for i in range(12):
            a = i * math.pi / 6
            big = i % 3 == 0
            ctx.fill_style = '#ffe7a6' if big else 'rgba(210,245,250,.8)'
            ctx.begin_path()
            ctx.arc(cx + math.sin(a) * 21.8, cy - math.cos(a) * 21.8, 0.85 if big else 0.45, 0, TAU)
            ctx.fill()
        gold = ctx.create_linear_gradient(cx - 8, 0, cx + 8, 0)
        gold.add_color_stop(0, '#c8913a')
        gold.add_color_stop(0.5, '#ffe7a6')
        gold.add_color_stop(1, '#b07a2a')
        ctx.fill_style = gold
        ctx.fill_rect(cx - 9, cy - 15.5, 18, 2)
        ctx.fill_rect(cx - 9, cy + 13.5, 18, 2)
        ctx.fill_style = 'rgba(200,240,250,.22)'
        ctx.stroke_style = 'rgba(225,250,255,.9)'
        ctx.line_width = 0.45
        ctx.begin_path()
        ctx.move_to(cx - 7, cy - 13.5)
        ctx.bezier_curve_to(cx - 7, cy - 4, cx - 1.2, cy - 2, cx - 1, cy)
        ctx.bezier_curve_to(cx - 1.2, cy + 2, cx - 7, cy + 4, cx - 7, cy + 13.5)
        ctx.line_to(cx + 7, cy + 13.5)
        ctx.bezier_curve_to(cx + 7, cy + 4, cx + 1.2, cy + 2, cx + 1, cy)
        ctx.bezier_curve_to(cx + 1.2, cy - 2, cx + 7, cy - 4, cx + 7, cy - 13.5)
        ctx.close_path()
        ctx.fill()
        ctx.stroke()
        sand = ctx.create_linear_gradient(0, cy - 10, 0, cy + 13)
        sand.add_color_stop(0, '#ffd27a')
        sand.add_color_stop(1, '#e8a040')
        ctx.fill_style = sand
        ctx.begin_path()
        ctx.move_to(cx - 5.2, cy - 7.5)
        ctx.quadratic_curve_to(cx, cy - 6, cx + 5.2, cy - 7.5)
        ctx.bezier_curve_to(cx + 4, cy - 3.5, cx + 1, cy - 1.6, cx, cy)
        ctx.bezier_curve_to(cx - 1, cy - 1.6, cx - 4, cy - 3.5, cx - 5.2, cy - 7.5)
        ctx.fill()
        ctx.fill_rect(cx - 0.25, cy, 0.5, 9.5)
        ctx.begin_path()
        ctx.move_to(cx - 6.6, cy + 13.4)
        ctx.quadratic_curve_to(cx, cy + 6.5, cx + 6.6, cy + 13.4)
        ctx.fill()
        for x, y, s in ((cx - 15, cy - 24, 1), (cx + 17, cy - 19, 0.7),
                        (cx + 21, cy + 18, 0.9), (cx - 20, cy + 15, 0.6)):
            ctx.fill_style = '#e8fbff'
            _four_star(ctx, x, y, s)
        return
    def ring(x, c1, c2):
        g = ctx.create_linear_gradient(x - 11, cy - 11, x + 11, cy + 11)
        g.add_color_stop(0, c1)
        g.add_color_stop(0.5, '#fff4c8')
        g.add_color_stop(1, c2)
        ctx.stroke_style = g
        ctx.line_width = 2.6
        ctx.begin_path()
        ctx.arc(x, cy, 10.5, 0, TAU)
        ctx.stroke()

    ring(cx - 6.5, '#e0a43a', '#a8661c')
    ring(cx + 6.5, '#f0b84a', '#b87422')
    g = ctx.create_linear_gradient(cx - 17, cy - 11, cx + 4, cy + 11)
    g.add_color_stop(0, '#e0a43a')
    g.add_color_stop(0.5, '#fff4c8')
    g.add_color_stop(1, '#a8661c')
    ctx.stroke_style = g
    ctx.line_width = 2.6
    ctx.begin_path()
    ctx.arc(cx - 6.5, cy, 10.5, -0.65, 0.05)
    ctx.stroke()
    ctx.stroke_style = '#ff3a4a'
    ctx.line_width = 0.75
    ctx.line_cap = 'round'
    ctx.begin_path()
    ctx.move_to(cx - 30, cy + 20)
    ctx.bezier_curve_to(cx - 24, cy + 4, cx - 14, cy + 24, cx - 6.5, cy + 10.5)
    ctx.bezier_curve_to(cx, cy - 2, cx + 2, cy + 18, cx + 6.5, cy + 10.5)
    ctx.bezier_curve_to(cx + 14, cy - 4, cx + 22, cy + 22, cx + 30, cy + 14)
    ctx.stroke()
    ctx.line_cap = 'butt'
    for x, y, s in ((cx - 20, cy - 20, 1), (cx + 20, cy - 17, 0.8), (cx + 2, cy - 24, 0.6)):
        ctx.fill_style = '#ffe2ea'
        _four_star(ctx, x, y, s)


def paint_tier_row(ctx, cx, y, keys, scale=1.0):
    """paintTierRow：底部一排稀有度徽章（UR 是彩虹条）。"""
    ctx.font = '750 %spx Archive,sans-serif' % _num(3.3 * scale)
    pad = 1.3 * scale
    gap = 1.4 * scale
    h = 4.8 * scale
    widths = [ctx.measure_text(k) + pad * 2 for k in keys]
    x = cx - (sum(widths) + gap * (len(keys) - 1)) / 2.0
    for i, k in enumerate(keys):
        a, b, ink = PACK_CHIPS[k]
        w = widths[i]
        g = ctx.create_linear_gradient(x, 0, x + w, 0)
        if k == 'UR':
            rainbow = ['#ff3d7f', '#ff9f0a', '#f5c400', '#18c98f', '#2f9bff', '#a855f7']
            for j, c in enumerate(rainbow):
                g.add_color_stop(j / (len(rainbow) - 1), c)
        else:
            g.add_color_stop(0, a)
            g.add_color_stop(0.5, b)
            g.add_color_stop(1, a)
        ctx.fill_style = g
        ctx.begin_path()
        ctx.round_rect(x, y - h / 2.0, w, h, 1)
        ctx.fill()
        ctx.fill_style = ink
        ctx.text_align = 'center'
        ctx.text_baseline = 'middle'
        ctx.fill_text(k, x + w / 2.0, y + 0.2)
        x += w + gap
    ctx.text_align = 'left'
    ctx.text_baseline = 'alphabetic'


_COLOR_TEXT = {}


def _color_text(value):
    """把颜色还原成原版那种紧凑写法（#rrggbb / rgb() / rgba()），用于对照。"""
    if isinstance(value, str):
        return value.replace(' ', '')
    r, g, b, a = _parse_color(value)
    if a >= 255:
        return '#%02x%02x%02x' % (r, g, b)
    return 'rgba(%d,%d,%d,%s)' % (r, g, b, _num(a / 255.0))


def _num(value):
    """把 Python 浮点数写成 JS 那种紧凑形式（用于拼接 rgba 字符串）。"""
    text = ('%.6f' % value).rstrip('0').rstrip('.')
    return text if text else '0'

# ---------------------------------------------------------------------------
# NATION_ICONS：每个国家/大洲/主题包一个手绘徽记（原版 6620~6660 行逐条照抄）
# 坐标都画在 (0,0) 附近 ±30 的范围内，由 paint_nation() 平移缩放。
# ---------------------------------------------------------------------------

class IconTools:
    """原版 ``paintNation`` 里传给 NATION_ICONS 的 ``T``。"""

    __slots__ = ('x',)

    def __init__(self, x):
        self.x = x

    def poly(self, pts):
        x = self.x
        x.begin_path()
        for i, (px, py) in enumerate(pts):
            if i:
                x.line_to(px, py)
            else:
                x.move_to(px, py)
        x.close_path()
        x.fill()

    def dot(self, px, py, r):
        x = self.x
        x.begin_path()
        x.arc(px, py, r, 0.0, TAU)
        x.fill()

    def star(self, px, py, r):
        x = self.x
        x.begin_path()
        for i in range(10):
            q = i * math.pi / 5 - math.pi / 2
            k = r * 0.42 if i % 2 else r
            x.line_to(px + math.cos(q) * k, py + math.sin(q) * k)
        x.close_path()
        x.fill()

    def crescent(self, px, py, rr, dx, dy, r):
        x = self.x
        x.save()
        x.begin_path()
        x.rect(-60, -60, 120, 120)
        x.arc(px + dx, py + dy, r, 0.0, TAU, True)
        x.clip('evenodd')
        self.dot(px, py, rr)
        x.restore()

    def onion(self, px, py, r):
        x = self.x
        x.begin_path()
        x.move_to(px, py - 2.3 * r)
        x.bezier_curve_to(px + 0.3 * r, py - 1.3 * r, px + 1.45 * r, py - 0.8 * r, px + 0.8 * r, py + 0.4 * r)
        x.line_to(px - 0.8 * r, py + 0.4 * r)
        x.bezier_curve_to(px - 1.45 * r, py - 0.8 * r, px - 0.3 * r, py - 1.3 * r, px, py - 2.3 * r)
        x.fill()


def _i_kid(x, c, a, T):
    x.fill_rect(-1.3, 0, 2.6, 30)
    for i in range(4):
        x.save()
        x.rotate(i * math.pi / 2)
        x.fill_style = a if i % 2 else c
        T.poly([[0, 0], [0, -24], [15, -13]])
        x.restore()
    x.fill_style = a
    T.dot(0, 0, 3)


def _i_youth(x, c, a, T):
    T.poly([[-28, 0], [29, -20], [4, 26], [-2, 8]])
    x.fill_style = 'rgba(0,0,0,.22)'
    T.poly([[29, -20], [4, 26], [-2, 8]])
    x.stroke_style = a
    x.line_width = 1.4
    x.line_cap = 'round'
    x.line_dash = (3, 4)
    x.begin_path()
    x.move_to(-30, 24)
    x.quadratic_curve_to(-22, 12, -10, 14)
    x.stroke()
    x.line_dash = None


def _i_elder(x, c, a, T):
    x.begin_path()
    x.ellipse(-2, 8, 19, 14, 0, 0, TAU)
    x.fill()
    T.poly([[14, 2], [30, -8], [29, -2], [16, 12]])
    x.begin_path()
    x.ellipse(-2, -7, 9, 3, 0, 0, TAU)
    x.fill()
    T.dot(-2, -11, 2.6)
    x.stroke_style = c
    x.line_width = 3
    x.begin_path()
    x.arc(-22, 7, 8, 0.7, TAU - 0.9)
    x.stroke()
    x.fill_style = a
    x.fill_rect(-17, 3, 30, 2.4)
    x.stroke_style = a
    x.line_width = 1.6
    x.line_cap = 'round'
    for k in (-8, 3):
        x.begin_path()
        x.move_to(k, -18)
        x.bezier_curve_to(k + 5, -23, k - 5, -27, k, -32)
        x.stroke()


def _i_women(x, c, a, T):
    x.stroke_style = c
    x.line_width = 6
    x.line_cap = 'round'
    x.begin_path()
    x.arc(0, -10, 14, 0, TAU)
    x.stroke()
    x.begin_path()
    x.move_to(0, 4)
    x.line_to(0, 29)
    x.move_to(-11, 17)
    x.line_to(11, 17)
    x.stroke()


def _i_men(x, c, a, T):
    x.stroke_style = c
    x.line_width = 6
    x.line_cap = 'round'
    x.line_join = 'round'
    x.begin_path()
    x.arc(-6, 8, 14, 0, TAU)
    x.stroke()
    x.begin_path()
    x.move_to(4, -2)
    x.line_to(23, -21)
    x.move_to(9, -22)
    x.line_to(23.5, -21.5)
    x.line_to(23, -7)
    x.stroke()


def _i_genius(x, c, a, T):
    for i in range(7):
        q = math.pi + i * math.pi / 6
        x.stroke_style = c
        x.line_width = 2
        x.line_cap = 'round'
        x.begin_path()
        x.move_to(math.cos(q) * 23, -8 + math.sin(q) * 23)
        x.line_to(math.cos(q) * 29, -8 + math.sin(q) * 29)
        x.stroke()
    T.dot(0, -8, 16)
    T.poly([[-9, 4], [9, 4], [7, 12], [-7, 12]])
    x.fill_style = a
    x.fill_rect(-7, 13, 14, 4)
    x.fill_rect(-5, 18.5, 10, 3.5)
    T.dot(0, 24, 3)
    x.stroke_style = 'rgba(0,0,0,.35)'
    x.line_width = 1.5
    x.begin_path()
    x.move_to(-5, 2)
    x.line_to(-3, -8)
    x.line_to(0, -3)
    x.line_to(3, -8)
    x.line_to(5, 2)
    x.stroke()


def _i_beauty(x, c, a, T):
    x.fill_style = a
    x.begin_path()
    x.round_rect(-3.5, 6, 7, 24, 3.5)
    x.fill()
    x.begin_path()
    x.ellipse(0, -9, 17, 20, 0, 0, TAU)
    x.fill()
    x.fill_style = c
    x.begin_path()
    x.ellipse(0, -9, 13, 16, 0, 0, TAU)
    x.fill()
    x.stroke_style = 'rgba(255,255,255,.9)'
    x.line_width = 2
    x.line_cap = 'round'
    x.begin_path()
    x.move_to(-7, -14)
    x.line_to(-1, -20)
    x.move_to(-6, -6)
    x.line_to(3, -15)
    x.stroke()


def _i_lucky(x, c, a, T):
    x.stroke_style = c
    x.line_width = 3
    x.line_cap = 'round'
    x.begin_path()
    x.move_to(0, 4)
    x.quadratic_curve_to(4, 20, -6, 30)
    x.stroke()
    for i in range(4):
        x.save()
        x.translate(0, -4)
        x.rotate(i * math.pi / 2 + math.pi / 4)
        x.fill_style = c
        x.begin_path()
        x.move_to(0, 0)
        x.bezier_curve_to(-16, -6, -12, -24, 0, -15)
        x.bezier_curve_to(12, -24, 16, -6, 0, 0)
        x.fill()
        x.restore()
    x.fill_style = a
    T.dot(0, -4, 2.6)


def _i_strong(x, c, a, T):
    x.fill_rect(-18, -2.8, 36, 5.6)
    for s in (-1, 1):
        x.fill_style = c
        x.begin_path()
        x.round_rect(-29 if s < 0 else 21, -15, 8, 30, 2.5)
        x.fill()
        x.fill_style = a
        x.begin_path()
        x.round_rect(-21 if s < 0 else 16, -10.5, 5, 21, 2)
        x.fill()


def _i_happy(x, c, a, T):
    T.dot(0, 0, 25)
    x.fill_style = a
    T.dot(-9, -6, 3.2)
    T.dot(9, -6, 3.2)
    x.stroke_style = a
    x.line_width = 3.2
    x.line_cap = 'round'
    x.begin_path()
    x.arc(0, 1, 14, 0.25, math.pi - 0.25)
    x.stroke()


def _i_warrior(x, c, a, T):
    for s in (-1, 1):
        x.save()
        x.rotate(s * 0.72)
        x.fill_style = c
        T.poly([[-3, -26], [0, -33], [3, -26], [3, 10], [-3, 10]])
        x.fill_style = a
        x.fill_rect(-10, 10, 20, 3.6)
        x.fill_style = c
        x.fill_rect(-2.2, 13.6, 4.4, 10)
        T.dot(0, 25.5, 3)
        x.restore()


def _i_cn(x, c, a, T):
    for i in range(3):
        w = 22 + i * 13
        y = -19 + i * 11
        T.poly([[-w / 2 - 4, y + 5], [-w / 2 + 3, y], [w / 2 - 3, y], [w / 2 + 4, y + 5]])
        x.fill_rect(-w / 2 + 2, y + 5, w - 4, 6)
    T.dot(0, -22, 2.6)
    x.fill_rect(-27, 16, 54, 4)
    x.fill_rect(-31, 21, 62, 4)
    x.fill_style = a
    x.fill_rect(-3, 7, 6, 9)


def _i_jp(x, c, a, T):
    T.dot(0, -7, 20)
    x.fill_style = '#1a1a1a'
    T.poly([[-29, -8], [29, -8], [25, -2], [-25, -2]])
    x.fill_rect(-21, 3, 42, 4)
    x.fill_rect(-17, -2, 5, 30)
    x.fill_rect(12, -2, 5, 30)


def _i_kr(x, c, a, T):
    x.rotate(-0.55)
    T.dot(0, 0, 23)
    x.fill_style = a
    x.begin_path()
    x.arc(0, 0, 23, math.pi, TAU)
    x.arc(11.5, 0, 11.5, 0, math.pi)
    x.arc(-11.5, 0, 11.5, 0, math.pi, True)
    x.fill()


def _i_in(x, c, a, T):
    x.fill_rect(-28, -12, 4, 30)
    x.fill_rect(24, -12, 4, 30)
    T.dot(-26, -13, 3)
    T.dot(26, -13, 3)
    x.fill_rect(-17, -3, 34, 21)
    T.dot(0, -8, 11)
    T.dot(-12, -5, 4.5)
    T.dot(12, -5, 4.5)
    x.fill_rect(-0.8, -27, 1.6, 9)
    x.fill_rect(-31, 18, 62, 4)
    x.fill_style = a
    x.begin_path()
    x.move_to(-5, 18)
    x.line_to(-5, 8)
    x.quadratic_curve_to(0, 0, 5, 8)
    x.line_to(5, 18)
    x.fill()


def _i_pk(x, c, a, T):
    T.crescent(-3, 0, 22, 9, -4, 18)
    T.star(11, -4, 8)


def _i_vn(x, c, a, T):
    x.begin_path()
    x.move_to(0, -18)
    x.line_to(30, 10)
    x.quadratic_curve_to(0, 20, -30, 10)
    x.close_path()
    x.fill()
    x.stroke_style = 'rgba(0,0,0,.28)'
    x.line_width = 0.8
    for k in (-0.6, -0.2, 0.2, 0.6):
        x.begin_path()
        x.move_to(0, -18)
        x.line_to(k * 30, 13.5 - abs(k) * 4)
        x.stroke()
    x.stroke_style = c
    x.line_width = 1.6
    x.begin_path()
    x.move_to(-14, 14)
    x.quadratic_curve_to(0, 34, 14, 14)
    x.stroke()


def _i_th(x, c, a, T):
    x.fill_rect(-25, 19, 50, 5)
    x.fill_rect(-20, 13, 40, 6)
    x.begin_path()
    x.move_to(-15, 13)
    x.quadratic_curve_to(-15, -6, -4, -8)
    x.line_to(4, -8)
    x.quadratic_curve_to(15, -6, 15, 13)
    x.fill()
    T.poly([[-3.5, -8], [0, -32], [3.5, -8]])
    x.fill_style = a
    x.fill_rect(-15, 8, 30, 2)
    x.fill_rect(-5, -12, 10, 2)


def _i_ph(x, c, a, T):
    T.dot(0, 0, 11)
    for i in range(8):
        x.save()
        x.rotate(i * math.pi / 4)
        T.poly([[-4, -14], [0, -28], [4, -14]])
        x.restore()


def _i_id(x, c, a, T):
    for i in range(4):
        x.fill_rect(-29 + i * 6.5, 16 - i * 8, 58 - i * 13, 7)
    x.begin_path()
    x.move_to(-7, -8)
    x.quadratic_curve_to(-7, -20, 0, -22)
    x.quadratic_curve_to(7, -20, 7, -8)
    x.fill()
    x.fill_rect(-1, -30, 2, 9)


def _i_tr(x, c, a, T):
    x.begin_path()
    x.move_to(-6, 14)
    x.bezier_curve_to(-30, -2, -22, -30, 0, -30)
    x.bezier_curve_to(22, -30, 30, -2, 6, 14)
    x.close_path()
    x.fill()
    x.fill_style = a
    x.begin_path()
    x.move_to(-3, 13)
    x.bezier_curve_to(-13, -2, -10, -28, 0, -30)
    x.bezier_curve_to(10, -28, 13, -2, 3, 13)
    x.close_path()
    x.global_alpha = 0.35
    x.fill()
    x.global_alpha = 1.0
    x.fill_style = c
    x.fill_rect(-5, 20, 10, 8)
    x.stroke_style = c
    x.line_width = 0.9
    x.begin_path()
    x.move_to(-6, 14)
    x.line_to(-5, 20)
    x.move_to(6, 14)
    x.line_to(5, 20)
    x.stroke()


def _i_ir(x, c, a, T):
    x.begin_path()
    x.move_to(-12, -26)
    x.line_to(12, -26)
    x.quadratic_curve_to(14, 6, 28, 26)
    x.line_to(-28, 26)
    x.quadratic_curve_to(-14, 6, -12, -26)
    x.move_to(-9, 26)
    x.line_to(-9, 6)
    x.quadratic_curve_to(-9, -8, 0, -14)
    x.quadratic_curve_to(9, -8, 9, 6)
    x.line_to(9, 26)
    x.close_path()
    x.fill('evenodd')
    x.fill_style = a
    x.fill_rect(-12, -22, 24, 2.5)


def _i_ar(x, c, a, T):
    x.begin_path()
    x.ellipse(-2, 8, 18, 9, 0, 0, TAU)
    x.fill()
    T.poly([[12, 3], [31, -9], [30, -3], [15, 13]])
    T.poly([[-9, 0], [-2, -11], [5, 0]])
    T.dot(-2, -12, 2.2)
    T.poly([[-10, 16], [6, 16], [10, 22], [-14, 22]])
    x.stroke_style = c
    x.line_width = 2.4
    x.begin_path()
    x.arc(-22, 6, 7, 0.6, TAU - 0.9)
    x.stroke()
    x.stroke_style = a
    x.line_width = 1.2
    x.begin_path()
    x.move_to(30, -12)
    x.bezier_curve_to(36, -20, 22, -22, 28, -30)
    x.stroke()


def _i_eg(x, c, a, T):
    x.fill_style = a
    T.dot(19, -19, 6.5)
    x.fill_style = c
    T.poly([[-6, -22], [25, 20], [-31, 20]])
    T.poly([[16, -2], [31, 20], [1, 20]])
    x.fill_style = 'rgba(0,0,0,.25)'
    T.poly([[-6, -22], [25, 20], [4, 20]])
    T.poly([[16, -2], [31, 20], [21, 20]])


def _i_ng(x, c, a, T):
    T.poly([[-17, -15], [17, -15], [6, 6], [11, 26], [-11, 26], [-6, 6]])
    x.fill_style = a
    x.begin_path()
    x.ellipse(0, -15, 17, 5.5, 0, 0, TAU)
    x.fill()
    x.stroke_style = 'rgba(0,0,0,.4)'
    x.line_width = 1
    x.begin_path()
    for i in range(5):
        x.move_to(-15 + i * 7.5, -11)
        x.line_to(-5 + i * 2.5, 6)
        x.line_to(-11 + i * 7.5, -11)
    x.stroke()
    x.fill_style = 'rgba(0,0,0,.4)'
    x.fill_rect(-7, 4.5, 14, 2.4)


def _i_et(x, c, a, T):
    x.begin_path()
    x.move_to(-17, -4)
    x.line_to(17, -4)
    x.quadratic_curve_to(17, 20, 0, 20)
    x.quadratic_curve_to(-17, 20, -17, -4)
    x.fill()
    x.begin_path()
    x.ellipse(0, 24, 23, 3, 0, 0, TAU)
    x.fill()
    x.stroke_style = c
    x.line_width = 3
    x.begin_path()
    x.arc(19, 5, 6.5, -1.2, 1.4)
    x.stroke()
    x.stroke_style = a
    x.line_width = 2
    x.line_cap = 'round'
    for k in (-7, 2, 11):
        x.begin_path()
        x.move_to(k - 2, -10)
        x.bezier_curve_to(k + 4, -16, k - 6, -20, k, -28)
        x.stroke()


def _i_ke(x, c, a, T):
    x.stroke_style = '#f3efe6'
    x.line_width = 2.2
    x.line_cap = 'round'
    for s in (-1, 1):
        x.begin_path()
        x.move_to(-26 * s, 26)
        x.line_to(24 * s, -24)
        x.stroke()
        x.fill_style = '#f3efe6'
        T.poly([[24 * s, -24], [29 * s, -31], [20 * s, -27]])
        T.poly([[24 * s, -24], [29 * s, -31], [27 * s, -20]])
    x.fill_style = c
    x.begin_path()
    x.move_to(0, -28)
    x.quadratic_curve_to(19, -8, 0, 28)
    x.quadratic_curve_to(-19, -8, 0, -28)
    x.move_to(0, -28)
    x.bezier_curve_to(20, -14, 20, 14, 0, 28)
    x.bezier_curve_to(-20, 14, -20, -14, 0, -28)
    x.fill()
    x.fill_style = '#f3efe6'
    x.begin_path()
    x.ellipse(0, 0, 3.6, 13, 0, 0, TAU)
    x.fill()
    x.fill_style = a
    T.dot(0, -19, 2.4)
    T.dot(0, 19, 2.4)


def _i_gb(x, c, a, T):
    x.fill_rect(-8, -10, 16, 36)
    x.fill_rect(-10.5, -24, 21, 15)
    T.poly([[-10, -24], [10, -24], [1.2, -38], [-1.2, -38]])
    x.fill_rect(-13, 26, 26, 3.5)
    x.fill_style = a
    T.dot(0, -16.5, 5.6)
    x.fill_style = c
    T.dot(0, -16.5, 4)
    x.stroke_style = a
    x.line_width = 1
    x.begin_path()
    x.move_to(0, -16.5)
    x.line_to(0, -19.5)
    x.move_to(0, -16.5)
    x.line_to(2.4, -15.6)
    x.stroke()
    x.fill_style = 'rgba(0,0,0,.3)'
    for i in range(4):
        x.fill_rect(-5.5 + i * 3, -4, 1.4, 26)


def _i_fr(x, c, a, T):
    x.begin_path()
    x.move_to(-1.8, -32)
    x.line_to(1.8, -32)
    x.quadratic_curve_to(4, 2, 20, 28)
    x.line_to(11, 28)
    x.quadratic_curve_to(0, 6, -11, 28)
    x.line_to(-20, 28)
    x.quadratic_curve_to(-4, 2, -1.8, -32)
    x.fill()
    x.fill_rect(-7, -9, 14, 2.6)
    x.fill_rect(-11.5, 7, 23, 3.2)
    x.fill_rect(-0.6, -38, 1.2, 7)


def _i_de(x, c, a, T):
    x.fill_rect(-29, -12, 58, 7)
    x.fill_rect(-25, -16, 50, 4)
    x.fill_rect(-7, -25, 14, 9)
    T.poly([[-4, -25], [0, -31], [4, -25]])
    for i in range(6):
        x.fill_rect(-27 + i * 9.9, -5, 4.5, 25)
    x.fill_rect(-31, 20, 62, 4.5)


def _i_it(x, c, a, T):
    x.rotate(0.1)
    x.fill_rect(-10, -20, 20, 44)
    x.fill_rect(-8, -28, 16, 8)
    x.fill_style = 'rgba(0,0,0,.3)'
    for j in range(6):
        for i in range(4):
            x.begin_path()
            x.move_to(-8.4 + i * 4.4, -13 + j * 7 + 4.6)
            x.line_to(-8.4 + i * 4.4, -13 + j * 7 + 1.6)
            x.arc(-7 + i * 4.4, -13 + j * 7 + 1.6, 1.4, math.pi, 0)
            x.line_to(-5.6 + i * 4.4, -13 + j * 7 + 4.6)
            x.fill()
    x.rotate(-0.1)
    x.fill_style = a
    x.fill_rect(-28, 24, 56, 3)


def _i_es(x, c, a, T):
    x.rotate(0.62)
    T.dot(0, 13, 13)
    T.dot(0, -2, 9.5)
    x.fill_rect(-2.4, -30, 4.8, 24)
    x.fill_rect(-4, -37, 8, 8)
    x.fill_style = 'rgba(0,0,0,.45)'
    T.dot(0, 5, 4)
    x.fill_rect(-5, 17, 10, 2.2)
    x.stroke_style = 'rgba(0,0,0,.35)'
    x.line_width = 0.5
    for k in (-1.2, 0, 1.2):
        x.begin_path()
        x.move_to(k, -30)
        x.line_to(k, 18)
        x.stroke()


def _i_gr(x, c, a, T):
    x.stroke_style = c
    x.line_width = 2.6
    for s in (-1, 1):
        x.begin_path()
        x.move_to(4 * s, -21)
        x.quadratic_curve_to(17 * s, -22, 11 * s, -6)
        x.stroke()
    x.begin_path()
    x.move_to(-6, -27)
    x.line_to(6, -27)
    x.line_to(4.5, -17)
    x.bezier_curve_to(19, -10, 16, 14, 4, 22)
    x.line_to(7, 28)
    x.line_to(-7, 28)
    x.line_to(-4, 22)
    x.bezier_curve_to(-16, 14, -19, -10, -4.5, -17)
    x.close_path()
    x.fill()
    x.fill_style = a
    x.global_alpha = 0.55
    x.fill_rect(-13, -3, 26, 2)
    x.fill_rect(-13, 3, 26, 2)
    x.global_alpha = 1.0


def _i_ru(x, c, a, T):
    x.fill_rect(-5.5, -6, 11, 30)
    x.fill_rect(-20, 4, 8, 20)
    x.fill_rect(12, 4, 8, 20)
    x.fill_rect(-27, 24, 54, 4)
    T.onion(0, -10, 8.5)
    x.fill_rect(-0.7, -34, 1.4, 7)
    x.fill_style = a
    T.onion(-16, 1, 6)
    T.onion(16, 1, 6)


def _i_us(x, c, a, T):
    T.poly([[-4, 6], [4, 6], [2.6, 30], [-2.6, 30]])
    T.poly([[-13, -3], [13, -3], [7, 7], [-7, 7]])
    x.fill_rect(-14, -6, 28, 3.4)
    x.fill_style = a
    x.begin_path()
    x.move_to(0, -34)
    x.bezier_curve_to(4, -24, 13, -20, 9, -9)
    x.bezier_curve_to(8, -6, -8, -6, -9, -9)
    x.bezier_curve_to(-12, -17, -4, -18, -4, -25)
    x.bezier_curve_to(-2, -23, -1, -28, 0, -34)
    x.fill()


def _i_mx(x, c, a, T):
    x.begin_path()
    x.round_rect(-5.5, -28, 11, 54, 5.5)
    x.fill()
    x.stroke_style = c
    x.line_width = 8
    x.line_cap = 'round'
    x.line_join = 'round'
    x.begin_path()
    x.move_to(-5, 8)
    x.line_to(-18, 8)
    x.line_to(-18, -8)
    x.move_to(5, 0)
    x.line_to(18, 0)
    x.line_to(18, -17)
    x.stroke()
    x.fill_style = a
    T.dot(0, -29, 3)
    T.dot(18, -21, 2.4)
    x.fill_style = 'rgba(0,0,0,.3)'
    x.begin_path()
    x.ellipse(0, 27, 24, 2.6, 0, 0, TAU)
    x.fill()


def _i_br(x, c, a, T):
    x.fill_style = a
    x.begin_path()
    x.move_to(-31, 30)
    x.quadratic_curve_to(0, 6, 31, 30)
    x.fill()
    x.fill_style = c
    T.dot(0, -24, 4.2)
    x.fill_rect(-29, -17, 58, 5.6)
    T.poly([[-6, -17], [6, -17], [8.5, 19], [-8.5, 19]])


def _i_pe(x, c, a, T):
    x.begin_path()
    x.round_rect(-18, 0, 28, 13, 5)
    x.fill()
    x.fill_rect(-16, 10, 4, 17)
    x.fill_rect(-9, 10, 3.6, 16)
    x.fill_rect(0, 10, 3.6, 16)
    x.fill_rect(5.5, 10, 4, 17)
    x.begin_path()
    x.round_rect(4, -22, 7.5, 28, 3)
    x.fill()
    x.begin_path()
    x.round_rect(4, -28, 15, 8, 3.4)
    x.fill()
    T.poly([[5, -27], [6.5, -35], [9.5, -27]])
    T.dot(-18.5, 3, 3)
    x.fill_style = a
    x.fill_rect(-12, 0, 15, 7.5)
    x.fill_style = 'rgba(0,0,0,.4)'
    T.dot(14.5, -25, 1)


def _i_au(x, c, a, T):
    def sail(px, h):
        x.begin_path()
        x.move_to(px, 18)
        x.quadratic_curve_to(px - 3, 18 - h * 0.95, px + h * 0.6, 18 - h)
        x.quadratic_curve_to(px + h * 0.42, 18 - h * 0.35, px + h * 0.8, 18)
        x.close_path()
        x.fill()
    sail(-30, 22)
    sail(-17, 34)
    sail(2, 25)
    sail(14, 15)
    x.fill_rect(-31, 18, 62, 4)
    x.stroke_style = a
    x.line_width = 1.5
    x.line_cap = 'round'
    x.begin_path()
    for i in range(4):
        x.move_to(-28 + i * 15, 28)
        x.quadratic_curve_to(-24 + i * 15, 24.5, -20 + i * 15, 28)
    x.stroke()


def _i_africa(x, c, a, T):
    x.fill_style = a
    T.dot(13, -13, 11)
    x.fill_style = c
    T.poly([[-2.5, 26], [2.5, 26], [3.5, -2], [-3.5, -2]])
    x.stroke_style = c
    x.line_width = 2.4
    x.line_cap = 'round'
    x.begin_path()
    x.move_to(0, 6)
    x.line_to(-14, -8)
    x.move_to(0, 4)
    x.line_to(14, -6)
    x.stroke()
    x.begin_path()
    x.ellipse(0, -9, 28, 7, 0, 0, TAU)
    x.fill()
    x.begin_path()
    x.ellipse(-9, -15, 13, 5, 0, 0, TAU)
    x.fill()
    x.fill_rect(-31, 26, 62, 2.4)


def _i_asia(x, c, a, T):
    x.fill_style = a
    x.begin_path()
    x.ellipse(0, 20, 29, 6, 0, 0, TAU)
    x.fill()

    def petal(r, l, w, col):
        x.save()
        x.rotate(r)
        x.fill_style = col
        x.begin_path()
        x.move_to(0, 0)
        x.bezier_curve_to(-w, -l * 0.4, -w * 0.7, -l * 0.8, 0, -l)
        x.bezier_curve_to(w * 0.7, -l * 0.8, w, -l * 0.4, 0, 0)
        x.fill()
        x.stroke_style = 'rgba(0,0,0,.18)'
        x.line_width = 0.6
        x.stroke()
        x.restore()

    x.translate(0, 19)
    for r in (-1.25, 1.25):
        petal(r, 27, 9, c)
    for r in (-0.7, 0.7):
        petal(r, 33, 10, c)
    petal(0, 38, 11, c)


def _i_europe(x, c, a, T):
    T.poly([[-9, 28], [9, 28], [5, -6], [-5, -6]])
    T.dot(0, -8, 6)
    x.fill_style = 'rgba(0,0,0,.4)'
    x.fill_rect(-2.5, 18, 5, 10)
    x.fill_style = a
    x.translate(0, -8)
    x.rotate(0.42)
    for i in range(4):
        x.rotate(math.pi / 2)
        T.poly([[2, -1.2], [27, -1.2], [27, 5.5], [6, 5.5]])
        x.fill_rect(0, -1.2, 27, 1.6)
    T.dot(0, 0, 2.4)


def _i_americas(x, c, a, T):
    x.begin_path()
    x.ellipse(0, -5, 9.5, 24, 0, 0, TAU)
    x.fill()
    x.fill_style = 'rgba(0,0,0,.2)'
    for j in range(9):
        for i in range(3):
            T.dot(-5 + i * 5 + (2.2 if j % 2 else 0) * 0.4, -24 + j * 5, 0.9)
    x.fill_style = a
    for s in (-1, 1):
        x.begin_path()
        x.move_to(0, 30)
        x.quadratic_curve_to(-25 * s, 16, -15 * s, -12)
        x.quadratic_curve_to(-9 * s, 10, 0, 30)
        x.fill()


def _i_oceania(x, c, a, T):
    x.begin_path()
    x.move_to(-26, 22)
    x.quadratic_curve_to(-2, 6, 24, 22)
    x.fill()
    x.stroke_style = c
    x.line_width = 3
    x.line_cap = 'round'
    x.begin_path()
    x.move_to(-4, 14)
    x.quadratic_curve_to(-6, -6, 4, -16)
    x.stroke()
    x.line_width = 2.6
    for ex, ey, cx2, cy2 in ((24, -12, 16, -26), (-16, -12, -8, -26), (22, -24, 12, -30),
                             (-8, -28, 0, -26), (10, -2, 14, -14)):
        x.begin_path()
        x.move_to(4, -16)
        x.quadratic_curve_to(cx2, cy2, ex, ey)
        x.stroke()
    x.stroke_style = a
    x.line_width = 1.6
    x.begin_path()
    for i in range(4):
        x.move_to(-30 + i * 16, 28)
        x.quadratic_curve_to(-26 + i * 16, 24.5, -22 + i * 16, 28)
    x.stroke()


NATION_ICONS = {
    'kid': _i_kid, 'youth': _i_youth, 'elder': _i_elder, 'women': _i_women, 'men': _i_men,
    'genius': _i_genius, 'beauty': _i_beauty, 'lucky': _i_lucky, 'strong': _i_strong,
    'happy': _i_happy, 'warrior': _i_warrior,
    'cn': _i_cn, 'jp': _i_jp, 'kr': _i_kr, 'in': _i_in, 'pk': _i_pk, 'vn': _i_vn, 'th': _i_th,
    'ph': _i_ph, 'id': _i_id, 'tr': _i_tr, 'ir': _i_ir, 'ar': _i_ar, 'eg': _i_eg, 'ng': _i_ng,
    'et': _i_et, 'ke': _i_ke, 'gb': _i_gb, 'fr': _i_fr, 'de': _i_de, 'it': _i_it, 'es': _i_es,
    'gr': _i_gr, 'ru': _i_ru, 'us': _i_us, 'mx': _i_mx, 'br': _i_br, 'pe': _i_pe, 'au': _i_au,
    'africa': _i_africa, 'asia': _i_asia, 'europe': _i_europe, 'americas': _i_americas,
    'oceania': _i_oceania,
}
import re


# ---------------------------------------------------------------------------
# 地球（paintEarth / drawGlobe2D）
# ---------------------------------------------------------------------------

_EARTH = None
_EARTH_LOCK = threading.Lock()


def _ellipse_points(cx, cy, rx, ry, rot, steps=20):
    """旋转椭圆的折线点（原版 ctx.ellipse 带 rotation，Pillow 只能画轴对齐椭圆）。"""
    cr, sr = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(steps):
        a = TAU * i / steps
        ex, ey = math.cos(a) * rx, math.sin(a) * ry
        pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
    return pts


def _build_earth():
    """原版 paintEarth()：1024×512 的地球等距圆柱投影贴图。

    逐段照抄：底色渐变 → 大陆投影（带 #4fb3f0 外发光）→ 陆地纬度色阶 →
    2600 个明暗斑块 → 极冠 → 150 组模糊云带。
    与 Canvas2D 的唯一差别：椭圆斑块不做旋转（半径 1~6 像素，肉眼看不出）。
    """
    w, h = 1024, 512
    x_of = lambda lon: (lon + 180) / 360.0 * w
    y_of = lambda lat: (90 - lat) / 180.0 * h
    rng = random_for(4543, 0xEA27)
    base = dw.linear_gradient((w, h), [(0, '#0c3f8f'), (0.3, '#0f58b8'), (0.5, '#1668c9'),
                                       (0.7, '#0f58b8'), (1, '#0c3f8f')], (0, 0), (0, h))
    # 大陆遮罩（所有多边形 + 南极那条矩形，与原版同一个 path）
    mask = Image.new('L', (w, h), 0)
    dm = ImageDraw.Draw(mask)
    for poly in EARTH_LAND:
        dm.polygon([(x_of(lon), y_of(lat)) for lon, lat in poly], fill=255)
    dm.rectangle([0, y_of(-70), w, y_of(-70) + 60], fill=255)
    # 外发光：ctx.shadowColor='#4fb3f0', shadowBlur=9 → σ=4.5
    glow = mask.filter(ImageFilter.GaussianBlur(4.5))
    glow_layer = Image.new('RGBA', (w, h), (0x4f, 0xb3, 0xf0, 255))
    glow_layer.putalpha(glow)
    base = base.copy()
    base.alpha_composite(glow_layer)
    land_fill = Image.new('RGBA', (w, h), (0x2f, 0x8f, 0xd8, 255))
    land_fill.putalpha(mask)
    base.alpha_composite(land_fill)
    # 陆地纹理：纬度色阶
    lat_stops = [(90, '#f4f8fb'), (74, '#e3ecec'), (66, '#7f9a78'), (56, '#3f7d46'),
                 (42, '#5f9650'), (33, '#a9a866'), (25, '#d1b77b'), (17, '#b3a862'),
                 (10, '#4f9648'), (0, '#2a7a3c'), (-12, '#4f9648'), (-22, '#b9a765'),
                 (-30, '#c5ad72'), (-38, '#5c9450'), (-55, '#6f8f6a'), (-66, '#e9f0f2'),
                 (-90, '#ffffff')]
    stops = [((90 - lat) / 180.0, color) for lat, color in lat_stops]
    tex = dw.linear_gradient((w, h), stops, (0, 0), (0, h)).copy()
    speck = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ds = ImageDraw.Draw(speck)
    for _ in range(2600):
        dark = rng() < 0.5
        color = (20, 60, 25, 41) if dark else (240, 230, 170, 31)
        x = rng() * w
        y = rng() * h
        rx = 1 + rng() * 5
        ry = 1 + rng() * 3
        rng()  # 原版还有一个 rotation 参数
        ds.ellipse([x - rx, y - ry, x + rx, y + ry], fill=color)
    tex.alpha_composite(speck)
    land_tex = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    land_tex.paste(tex, (0, 0), mask)
    base.alpha_composite(land_tex)
    # 极冠
    d = ImageDraw.Draw(base)
    d.rectangle([0, 0, w, y_of(82)], fill=(0xf6, 0xfa, 0xfc, 255))
    # 云带：ctx.filter='blur(3px)' + 三份横移（原版为绕过接缝）
    clouds = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    dc = ImageDraw.Draw(clouds)
    for _ in range(150):
        lat = (rng() * 2 - 1) * 72
        x = rng() * w
        cw = 14 + rng() * 46
        ch = 2 + rng() * 7
        alpha = int(round((0.16 + rng() * 0.42) * 255))
        y = y_of(lat)
        for dx in (-1024, 0, 1024):
            rot = (rng() - 0.5) * 0.5
            dc.polygon(_ellipse_points(x + dx, y, cw, ch, rot, 14), fill=(255, 255, 255, alpha))
    clouds = clouds.filter(ImageFilter.GaussianBlur(3))
    base.alpha_composite(clouds)
    return base.convert('RGB')


def _earth_texture():
    global _EARTH
    if _EARTH is not None:
        return _EARTH
    with _EARTH_LOCK:
        if _EARTH is None:
            _EARTH = _build_earth()
    return _EARTH


_GLOBE_TEMPLATES = {}
_GLOBE_LOCK = threading.Lock()


def _globe_template(radius):
    """球面模板：每个像素的方位角、纬度行、光照与边缘透明度（与 spin 无关）。

    ``drawGlobe2D`` 里 ``u`` 只受 ``spin`` 影响，而 ``atan2``/``asin`` 与 spin 无关，
    所以把这两次昂贵三角函数的结结果预先算好，之后每张卡包图只剩下加法与查表。
    """
    key = round(radius, 4)
    hit = _GLOBE_TEMPLATES.get(key)
    if hit is not None:
        return hit
    with _GLOBE_LOCK:
        hit = _GLOBE_TEMPLATES.get(key)
        if hit is not None:
            return hit
        size = int(math.ceil(radius * 2))
        l0, l1, l2 = -0.5, -0.62, 0.6
        ct, st = math.cos(0.41), math.sin(0.41)
        inv = 1.0 / radius
        sqrt, atan2, asin = math.sqrt, math.atan2, math.asin
        tmpl = []
        for py in range(size):
            y = -(py + 0.5 - radius) * inv
            y2 = y * y
            for px in range(size):
                x = (px + 0.5 - radius) * inv
                r2 = x * x + y2
                if r2 > 1.0:
                    continue
                z = sqrt(1.0 - r2)
                tx = x * ct - y * st
                ty = x * st + y * ct
                az = (atan2(tx, z) / TAU + 0.5) * 1024.0
                v = (.5 - asin(ty) / math.pi) * 512.0
                v = int(v) if v < 511 else 511
                day = 0.3 + 0.85 * max(0.0, min(1.0, (x * l0 - y * l1 + z * l2 + 0.25) / 0.8))
                rim = (1.0 - z) ** 2.4 * 0.7
                a = (1.0 - sqrt(r2)) * radius
                tmpl.append((az, v * 1024, day * (1.0 - rim), rim,
                             1.0 if a >= 1.0 else a, (py * size + px) * 4))
        entry = (size, tmpl)
        _GLOBE_TEMPLATES[key] = entry
        return entry


def _globe_image(radius, spin):
    """drawGlobe2D 的位图版本：返回 size×size 的 RGBA（原版 putImageData 之后再 drawImage）。"""
    size, tmpl = _globe_template(radius)
    src = _earth_texture().tobytes()
    out = bytearray(size * size * 4)
    uoff = spin / TAU * 1024.0
    for az, kbase, w0, rim, alpha, o in tmpl:
        k = (kbase + (int(az + uoff) & 1023)) * 3  # 地球贴图是 RGB 三通道
        r = int(src[k] * w0 + 128 * rim)
        g = int(src[k + 1] * w0 + 190 * rim)
        b = int(src[k + 2] * w0 + 255 * rim)
        out[o] = 255 if r > 255 else r
        out[o + 1] = 255 if g > 255 else g
        out[o + 2] = 255 if b > 255 else b
        out[o + 3] = 255 if alpha >= 1.0 else int(255 * alpha)
    return Image.frombytes('RGBA', (size, size), bytes(out))


# ---------------------------------------------------------------------------
# 国家 / 时代 / 宝石 / 名人包
# ---------------------------------------------------------------------------

def paint_nation(ctx, look):
    """paintNation：地面色圆盘（镭射包）或柔光（普通包）+ 国家徽记。"""
    art = PACK_ART[look['base']]
    ground, c, a = art[0], art[1], art[3]
    cx = 52.0
    cy = 68.0 if look['foil'] else 62.0
    T = IconTools(ctx)
    if look['foil']:
        ctx.save()
        ctx.shadow_color = 'rgba(0,0,30,.45)'
        ctx.shadow_blur = 6
        ctx.shadow_offset_y = 2
        g = ctx.create_radial_gradient(cx - 8, cy - 10, 3, cx, cy, 33)
        g.add_color_stop(0, _shade(ground, 0.14))
        g.add_color_stop(1, _shade(ground, -0.22))
        ctx.fill_style = g
        ctx.begin_path()
        ctx.arc(cx, cy, 31, 0, TAU)
        ctx.fill()
        ctx.restore()
        ctx.stroke_style = '#ffffff'
        ctx.line_width = 1.6
        ctx.begin_path()
        ctx.arc(cx, cy, 31, 0, TAU)
        ctx.stroke()
    else:
        glow = ctx.create_radial_gradient(cx, cy, 4, cx, cy, 44)
        glow.add_color_stop(0, 'rgba(255,255,255,.2)')
        glow.add_color_stop(1, 'rgba(255,255,255,0)')
        ctx.fill_style = glow
        ctx.fill_rect(0, 14, 104, 100)
    ctx.save()
    ctx.translate(cx, cy)
    k = 0.74 if look['foil'] else 1.06
    ctx.scale(k, k)
    if not look['foil']:
        ctx.shadow_color = 'rgba(0,0,0,.3)'
        ctx.shadow_blur = 3
        ctx.shadow_offset_y = 1.5
    ctx.fill_style = c
    ctx.stroke_style = c
    ctx.line_join = 'round'
    NATION_ICONS[look['base']](ctx, c, a, T)
    ctx.restore()


def paint_era_icon(ctx, era, c):
    """paintEraIcon：远古篝火 / 古代神庙 / 中世纪城堡 / 近代帆船 / 现代天际线。"""
    cx, cy = 52.0, 62.0
    ctx.fill_style = c
    ctx.stroke_style = c
    ctx.line_width = 2
    ctx.line_join = 'round'
    ctx.line_cap = 'round'
    glow = ctx.create_radial_gradient(cx, cy, 4, cx, cy, 40)
    glow.add_color_stop(0, _rgba(c, 0.3))
    glow.add_color_stop(1, _rgba(c, 0))
    ctx.fill_style = glow
    ctx.fill_rect(0, 18, 104, 90)
    ctx.fill_style = c
    if era == 'ancient':
        ctx.begin_path()
        ctx.move_to(cx, cy - 30)
        ctx.bezier_curve_to(cx + 8, cy - 18, cx + 20, cy - 10, cx + 16, cy + 6)
        ctx.bezier_curve_to(cx + 14, cy + 17, cx - 14, cy + 17, cx - 16, cy + 6)
        ctx.bezier_curve_to(cx - 19, cy - 4, cx - 9, cy - 8, cx - 8, cy - 18)
        ctx.bezier_curve_to(cx - 4, cy - 14, cx - 2, cy - 22, cx, cy - 30)
        ctx.fill()
        ctx.fill_style = 'rgba(0,0,0,.28)'
        ctx.begin_path()
        ctx.move_to(cx, cy - 10)
        ctx.bezier_curve_to(cx + 9, cy - 2, cx + 8, cy + 12, cx, cy + 12)
        ctx.bezier_curve_to(cx - 8, cy + 12, cx - 7, cy + 2, cx, cy - 10)
        ctx.fill()
        ctx.line_width = 5
        ctx.begin_path()
        ctx.move_to(cx - 24, cy + 16)
        ctx.line_to(cx + 24, cy + 28)
        ctx.move_to(cx + 24, cy + 16)
        ctx.line_to(cx - 24, cy + 28)
        ctx.stroke()
    elif era == 'antiquity':
        ctx.begin_path()
        ctx.move_to(cx, cy - 30)
        ctx.line_to(cx + 30, cy - 12)
        ctx.line_to(cx - 30, cy - 12)
        ctx.close_path()
        ctx.fill()
        ctx.fill_rect(cx - 28, cy - 9, 56, 4)
        for i in range(5):
            ctx.fill_rect(cx - 25 + i * 11.5, cy - 3, 5, 24)
        ctx.fill_rect(cx - 29, cy + 22, 58, 4)
        ctx.fill_rect(cx - 33, cy + 27, 66, 4)
    elif era == 'medieval':
        def tower(x, w, top):
            ctx.fill_rect(x, top + 5, w, cy + 30 - top - 5)
            for i in range(3):
                ctx.fill_rect(x + i * (w - 4) / 2.0, top, 4, 6)
        tower(cx - 30, 16, cy - 26)
        tower(cx + 14, 16, cy - 26)
        tower(cx - 14, 28, cy - 8)
        ctx.fill_style = 'rgba(0,0,0,.45)'
        ctx.begin_path()
        ctx.move_to(cx - 6, cy + 30)
        ctx.line_to(cx - 6, cy + 16)
        ctx.arc(cx, cy + 16, 6, math.pi, 0)
        ctx.line_to(cx + 6, cy + 30)
        ctx.fill()
        ctx.fill_rect(cx - 24, cy - 12, 4, 8)
        ctx.fill_rect(cx + 20, cy - 12, 4, 8)
    elif era == 'earlymodern':
        ctx.begin_path()
        ctx.move_to(cx - 30, cy + 12)
        ctx.line_to(cx + 32, cy + 12)
        ctx.quadratic_curve_to(cx + 24, cy + 28, cx + 10, cy + 28)
        ctx.line_to(cx - 16, cy + 28)
        ctx.quadratic_curve_to(cx - 26, cy + 26, cx - 30, cy + 12)
        ctx.fill()
        ctx.fill_rect(cx - 1.5, cy - 32, 3, 44)
        ctx.begin_path()
        ctx.move_to(cx + 4, cy - 30)
        ctx.quadratic_curve_to(cx + 30, cy - 12, cx + 26, cy + 7)
        ctx.line_to(cx + 4, cy + 7)
        ctx.close_path()
        ctx.fill()
        ctx.begin_path()
        ctx.move_to(cx - 4, cy - 22)
        ctx.quadratic_curve_to(cx - 24, cy - 8, cx - 22, cy + 7)
        ctx.line_to(cx - 4, cy + 7)
        ctx.close_path()
        ctx.fill()
        ctx.line_width = 1.6
        ctx.begin_path()
        for i in range(3):
            ctx.move_to(cx - 36 + i * 24, cy + 34)
            ctx.quadratic_curve_to(cx - 30 + i * 24, cy + 30, cx - 24 + i * 24, cy + 34)
        ctx.stroke()
    else:
        blocks = [[cx - 32, cy - 2, 12], [cx - 18, cy - 22, 13], [cx - 3, cy - 10, 11],
                  [cx + 10, cy - 30, 12], [cx + 24, cy + 2, 10]]
        for x, top, w in blocks:
            ctx.fill_rect(x, top, w, cy + 30 - top)
        ctx.fill_rect(cx + 15.2, cy - 38, 1.6, 9)
        ctx.fill_style = 'rgba(0,0,0,.4)'
        for x, top, w in blocks:
            y = top + 4
            while y < cy + 26:
                for k in range(2):
                    ctx.fill_rect(x + 2.2 + k * (w - 6.4), y, 2, 3)
                y += 6


def paint_jewel(ctx, name):
    """paintJewel：黄金包的皇冠 / 超稀有包的宝石 / 超大稀有包的卡扇 + ×10。"""
    cx, cy = 52.0, 62.0
    dark = '#3a2206' if name == 'gold' else '#1e0b45'
    rim = '#ffe9a0' if name == 'gold' else '#e9d2ff'
    ctx.save()
    ctx.shadow_color = 'rgba(0,0,0,.45)'
    ctx.shadow_blur = 6
    ctx.shadow_offset_y = 2
    d = ctx.create_radial_gradient(cx - 8, cy - 10, 2, cx, cy, 30)
    d.add_color_stop(0, _shade(dark, 0.25))
    d.add_color_stop(1, dark)
    ctx.fill_style = d
    ctx.begin_path()
    ctx.arc(cx, cy, 29, 0, TAU)
    ctx.fill()
    ctx.restore()
    ctx.stroke_style = rim
    ctx.line_width = 1.6
    ctx.begin_path()
    ctx.arc(cx, cy, 29, 0, TAU)
    ctx.stroke()
    ctx.line_width = 0.4
    ctx.begin_path()
    ctx.arc(cx, cy, 25.6, 0, TAU)
    ctx.stroke()
    if name == 'gold':
        g = ctx.create_linear_gradient(0, cy - 18, 0, cy + 16)
        g.add_color_stop(0, '#fff3b8')
        g.add_color_stop(0.5, '#f5c64e')
        g.add_color_stop(1, '#c9891a')
        ctx.fill_style = g
        ctx.begin_path()
        ctx.move_to(cx - 19, cy + 10)
        ctx.line_to(cx - 21, cy - 10)
        ctx.line_to(cx - 10, cy)
        ctx.line_to(cx, cy - 17)
        ctx.line_to(cx + 10, cy)
        ctx.line_to(cx + 21, cy - 10)
        ctx.line_to(cx + 19, cy + 10)
        ctx.close_path()
        ctx.fill()
        ctx.fill_rect(cx - 19, cy + 12, 38, 4.5)
        for x, y in ((cx - 21, cy - 11), (cx, cy - 18), (cx + 21, cy - 11)):
            ctx.begin_path()
            ctx.arc(x, y, 2.6, 0, TAU)
            ctx.fill()
        ctx.fill_style = '#d7263d'
        ctx.begin_path()
        ctx.arc(cx, cy + 3, 2.6, 0, TAU)
        ctx.fill()
        ctx.fill_style = '#2f7bff'
        for x in (cx - 10, cx + 10):
            ctx.begin_path()
            ctx.arc(x, cy + 5, 1.8, 0, TAU)
            ctx.fill()
    elif name == 'superRare':
        P = [[cx - 10, cy - 16], [cx + 10, cy - 16], [cx + 20, cy - 5], [cx, cy + 20], [cx - 20, cy - 5]]
        F = [('#ffffff', '#d9b8ff', [0, 1, 5]), ('#c79bff', '#8a4df0', [1, 2, 5]),
             ('#9a5cf5', '#5a22c0', [2, 3, 5]), ('#b98cff', '#6a30d0', [3, 4, 5]),
             ('#f1e2ff', '#b98cff', [4, 0, 5])]
        Q = P + [[cx, cy - 5]]
        for a, b, idx in F:
            g = ctx.create_linear_gradient(cx - 20, cy - 16, cx + 20, cy + 20)
            g.add_color_stop(0, a)
            g.add_color_stop(1, b)
            ctx.fill_style = g
            ctx.begin_path()
            for k, i in enumerate(idx):
                if k:
                    ctx.line_to(Q[i][0], Q[i][1])
                else:
                    ctx.move_to(Q[i][0], Q[i][1])
            ctx.close_path()
            ctx.fill()
        ctx.stroke_style = 'rgba(255,255,255,.8)'
        ctx.line_width = 0.5
        ctx.begin_path()
        for i, p in enumerate(P):
            if i:
                ctx.line_to(p[0], p[1])
            else:
                ctx.move_to(p[0], p[1])
        ctx.close_path()
        ctx.stroke()
    else:
        for a, c in ((-0.42, '#8a55e0'), (-0.14, '#b888f8'), (0.14, '#d9b8ff'), (0.42, '#f7e8ff')):
            ctx.save()
            ctx.translate(cx, cy + 16)
            ctx.rotate(a)
            ctx.fill_style = c
            ctx.stroke_style = '#2a0d5e'
            ctx.line_width = 0.6
            ctx.begin_path()
            ctx.round_rect(-7, -33, 14, 20, 1.6)
            ctx.fill()
            ctx.stroke()
            ctx.restore()
        ctx.font = '750 17px Archive,sans-serif'
        ctx.text_align = 'center'
        ctx.text_baseline = 'middle'
        ctx.line_width = 2.4
        ctx.stroke_style = '#1e0b45'
        ctx.stroke_text('×10', cx, cy + 10)
        ctx.fill_style = '#ffe9a0'
        ctx.fill_text('×10', cx, cy + 10)
        ctx.text_align = 'left'
        ctx.text_baseline = 'alphabetic'


def paint_famous_emblem(ctx, kind):
    """paintFamousEmblem：名人包的浮雕人像徽章（区域徽记 = 右下的 Path2D 徽章）。"""
    gold = kind.get('shelf') == 'gold'
    rim = '#fff0b1' if gold else '#ebd7ff'
    ink = '#4a2c05' if gold else '#2a0d5e'
    ctx.save()
    ctx.translate(52, 63)
    field = ctx.create_radial_gradient(-8, -11, 3, 0, 0, 30)
    field.add_color_stop(0, '#9b5815' if gold else '#6938a3')
    field.add_color_stop(1, ink)
    ctx.fill_style = field
    ctx.stroke_style = rim
    ctx.line_width = 1.5
    ctx.begin_path()
    ctx.arc(0, 0, 29, 0, TAU)
    ctx.fill()
    ctx.stroke()
    ctx.line_width = 0.55
    ctx.begin_path()
    ctx.arc(0, 0, 25.8, 0, TAU)
    ctx.stroke()
    relief = ctx.create_linear_gradient(-12, -19, 13, 20)
    relief.add_color_stop(0, '#ffffff')
    relief.add_color_stop(0.44, rim)
    relief.add_color_stop(1, '#cd8c35' if gold else '#a171e8')
    ctx.fill_style = relief
    ctx.begin_path()
    ctx.move_to(-16, 18)
    ctx.quadratic_curve_to(-14, 12, -6, 9)
    ctx.line_to(-5, 3)
    ctx.bezier_curve_to(-12, 0, -13, -12, -7, -17)
    ctx.bezier_curve_to(-2, -22, 7, -19, 9, -13)
    ctx.line_to(10, -7)
    ctx.line_to(14, -3)
    ctx.line_to(11, -1)
    ctx.line_to(10, 3)
    ctx.quadratic_curve_to(9, 5, 5, 4)
    ctx.line_to(5, 10)
    ctx.quadratic_curve_to(14, 12, 17, 18)
    ctx.close_path()
    ctx.fill()
    ctx.fill_style = ink
    ctx.begin_path()
    ctx.arc(7, -8, 1, 0, TAU)
    ctx.fill()
    ctx.fill_style = rim
    region = kind.get('region')
    if region:
        ctx.fill_style = ink
        ctx.begin_path()
        ctx.arc(22, 16, 12.5, 0, TAU)
        ctx.fill()
        ctx.stroke()
        ctx.translate(22, 16)
        ctx.scale(0.82, 0.82)
        ctx.fill_style = rim
        ctx.paint_path2d(svg_path_points(FAMOUS_REGION_EMBLEMS[region]))
    elif gold:
        for side in (-1, 1):
            ctx.save()
            ctx.scale(side, 1)
            for i in range(5):
                angle = 0.55 + i * 0.25
                x = 22 * math.sin(angle)
                y = 22 * math.cos(angle)
                ctx.begin_path()
                ctx.ellipse(x, y, 1.15, 3.25, angle - 0.6, 0, TAU)
                ctx.fill()
            ctx.restore()
    else:
        for x in (-19, 19):
            ctx.begin_path()
            ctx.move_to(x, -9)
            ctx.line_to(x + 3, -5)
            ctx.line_to(x, -1)
            ctx.line_to(x - 3, -5)
            ctx.close_path()
            ctx.fill()
    ctx.restore()


def svg_path_points(d):
    """极简 SVG path 解析：只支持 FAMOUS_REGION_EMBLEMS 用到的 M / L / Z。

    原版路径里大量使用 "L-5-2-2-4" 这种省略分隔符的写法，所以按 'M' 切子路径、
    再用正则抓数字（数字之间的负号就是分隔符）。
    """
    subs = []
    for chunk in re.split('[Mm]', d):
        nums = [float(v) for v in re.findall(r'[-+]?(?:\d*\.\d+|\d+)', chunk)]
        if len(nums) >= 6:
            subs.append([(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)])
    return subs


def paint_famous_title(ctx, title, ink, back):
    """paintFamousTitle：名人包的标题（正面带墨色铭牌，背面只有字）。"""
    words = title.split()
    lines = [title]
    size = 8.5
    ctx.font = '750 %spx Archive,sans-serif' % _num(size)
    if ctx.measure_text(title) > 84 and len(words) > 1:
        best = float('inf')
        for split in range(1, len(words)):
            first = ' '.join(words[:split])
            second = ' '.join(words[split:])
            width = max(ctx.measure_text(first), ctx.measure_text(second))
            if width < best:
                best = width
                lines = [first, second]
    width = max(ctx.measure_text(line) for line in lines)
    if width > 84:
        size *= 84.0 / width
        ctx.font = '750 %spx Archive,sans-serif' % _num(size)
    center = 77 if back else 106
    if not back:
        w = min(width, 84) + 10
        ctx.fill_style = _rgba(ink, 0.93)
        ctx.stroke_style = '#ffffffbf'
        ctx.line_width = 0.5
        ctx.begin_path()
        ctx.round_rect(52 - w / 2.0, 96, w, 21, 4)
        ctx.fill()
        ctx.stroke()
    ctx.text_align = 'center'
    ctx.text_baseline = 'middle'
    ctx.fill_style = ink if back else '#ffffff'
    for i, line in enumerate(lines):
        ctx.fill_text(line, 52, center + (i - (len(lines) - 1) / 2.0) * 10)
    ctx.text_align = 'left'
    ctx.text_baseline = 'alphabetic'

# ---------------------------------------------------------------------------
# 卡包数据（packs.json）+ packLook / packTiers / packCards
# ---------------------------------------------------------------------------

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'packdata')


def _load_packs():
    path = os.path.join(_DATA_DIR, 'packs.json')
    try:
        with open(path, 'r', encoding='utf-8') as fp:
            raw = json.load(fp)
    except (OSError, ValueError):
        raw = dict(PACK_KINDS_ART)
    kinds = {}
    for key, value in raw.items():
        if not isinstance(value, dict):
            continue
        kinds[key] = {
            'name': value.get('name', key),
            'shelf': value.get('shelf'),
            'sky': value.get('sky'),
            'lon': value.get('lon'),
            'famous': value.get('famous'),
            'region': value.get('region'),
            'weights': value.get('weights'),
            'groups': value.get('groups'),
        }
    return kinds


PACK_KINDS = _load_packs()


def pack_kind(key):
    """原版 packKind(key)：按 ':' 前的名字取卡包定义，取不到就用 base。"""
    name = str(key).split(':')[0]
    return PACK_KINDS.get(name) or PACK_KINDS.get('base') or {
        'name': '基础包', 'shelf': None, 'sky': None, 'lon': None, 'famous': None,
        'region': None, 'weights': [40000, 10000, 400, 20, 1], 'groups': None}


def pack_cards(key):
    """原版 packCards(key)：'cn:5' → 5，没有后缀按 1。"""
    parts = str(key).split(':')
    if len(parts) > 1:
        try:
            value = int(float(parts[1]))
        except (TypeError, ValueError):
            value = 0
        return value or 1
    return 1


def pack_tiers(key):
    """原版 packTiers(key)：这一包可能开出的稀有度档位。"""
    kind = pack_kind(key)
    famous = kind.get('famous')
    if famous:
        tiers = list(famous.get('regularTiers') or []) + [4]
        return [RARITY_KEYS[t] for t in tiers if 0 <= t < len(RARITY_KEYS)]
    weights = kind.get('weights') or []
    return [RARITY_KEYS[t] for t, weight in enumerate(weights) if weight]


def look_of(pack_key):
    """= 原版 packLook(key)，并补上主色/辅色/夜空配色，便于调用方直接用。"""
    name = str(pack_key).split(':')[0]
    kind = pack_kind(pack_key)
    base = name[:-4] if (name != 'superRare' and name.endswith('Rare')) else name
    famous = kind.get('famous')
    if famous:
        family = 'famous'
    elif name in SYMBOL_PACKS:
        family = 'symbol'
    elif base in PACK_ART:
        family = 'nation'
    elif base in ERA_ART:
        family = 'era'
    elif name in JEWEL_PACKS:
        family = 'jewel'
    else:
        family = 'globe'
    if famous:
        foil = kind.get('shelf')
    elif name == 'gold':
        foil = 'gold'
    elif name in ('superRare', 'mega'):
        foil = 'purple'
    elif kind.get('shelf') == 'blue':
        foil = 'blue'
    else:
        foil = None
    sky = kind.get('sky') or name
    if family == 'nation':
        main, accent = PACK_ART[base][0], PACK_ART[base][3]
    elif family == 'era':
        main, accent = ERA_ART[base][0], ERA_ART[base][2]
    elif foil:
        main, accent = FOILS[foil][1], FOILS[foil][0][1]
    elif family == 'symbol':
        main, accent = ('#16324f', '#7ae0e8') if name == 'past' else ('#7a1f3d', '#ff3a4a')
    else:
        palette = PACK_SKIES.get(sky) or PACK_SKIES['base']
        main, accent = palette[0][0], palette[1][0]
    return {
        'key': name,
        'name': kind.get('name') or name,
        'base': base,
        'family': family,
        'foil': foil,
        'kind': kind,
        'famous': bool(famous),
        'sky': sky if family == 'globe' else None,
        'lon': kind.get('lon'),
        'main': main,
        'accent': accent,
    }


def _spaced_text(ctx, text, x, y, track):
    """原版 spacedText：逐字绘制并加字距，整体居中于 x。"""
    chars = list(text)
    widths = [ctx.measure_text(ch) for ch in chars]
    px = x - (sum(widths) + track * (len(chars) - 1)) / 2.0
    ctx.text_align = 'left'
    for ch, width in zip(chars, widths):
        ctx.fill_text(ch, px, y)
        px += width + track


def paint_label(canvas, back, flat_globe, pack_key):
    """原版 paintLabel(canvas, back, flatGlobe, packKey)：卡包正面/背面的全部绘制。"""
    look = look_of(pack_key)
    kind_name = look['key']
    kind = look['kind']
    family = look['family']
    foil = look['foil']
    canvas.reset_transform()
    seed = 11 if back else 7
    if foil:
        paint_foil(canvas, 104, 150, foil, seed)
    elif family == 'symbol':
        paint_pattern(canvas, 104, 150, kind_name)
    elif family == 'nation':
        paint_ground(canvas, 104, 150, PACK_ART[look['base']][0],
                     _shade(PACK_ART[look['base']][0], -0.32))
    elif family == 'era':
        paint_ground(canvas, 104, 150, ERA_ART[look['base']][0], ERA_ART[look['base']][1])
    else:
        paint_space(canvas, 104, 150, seed, kind.get('sky') or kind_name)
    edge = _rgba(FOILS[foil][1], 0.62) if foil else 'rgba(4,5,24,.4)'
    line = 'rgba(255,255,255,.9)' if foil else 'rgba(225,232,255,.7)'
    for y in (0, 137):
        canvas.fill_style = edge
        canvas.fill_rect(0, y, 104, 13)
    canvas.fill_style = line
    canvas.fill_rect(0, 13, 104, 0.35)
    canvas.fill_rect(0, 136.65, 104, 0.35)
    canvas.text_baseline = 'alphabetic'
    if foil:
        canvas.stroke_style = 'rgba(255,255,255,.85)'
        canvas.line_width = 0.9
        canvas.stroke_rect(4.5, 17.5, 95, 115)
        canvas.stroke_style = _rgba(FOILS[foil][1], 0.5)
        canvas.line_width = 0.35
        canvas.stroke_rect(6.3, 19.3, 91.4, 111.4)
    if back:
        canvas.stroke_style = line
        canvas.line_width = 0.35
        if not foil:
            canvas.stroke_rect(8, 24, 88, 104)
        if kind.get('famous'):
            paint_famous_title(canvas, kind.get('name') or kind_name, FOILS[foil][1], True)
        else:
            canvas.fill_style = FOILS[foil][1] if foil else '#ffffff'
            canvas.font = '750 7px Archive,sans-serif'
            _spaced_text(canvas, kind.get('name') or kind_name, 52, 78, 2)
        return
    if family == 'symbol':
        paint_symbol(canvas, kind_name)
    elif family == 'nation':
        paint_nation(canvas, look)
    elif family == 'era':
        paint_era_icon(canvas, look['base'], ERA_ART[look['base']][2])
    elif family == 'jewel':
        paint_jewel(canvas, kind_name)
    elif family == 'famous':
        paint_famous_emblem(canvas, kind)
    else:
        glow = canvas.create_radial_gradient(52, 64.6, 22, 52, 64.6, 32)
        glow.add_color_stop(0, 'rgba(120,190,255,.6)')
        glow.add_color_stop(1, 'rgba(120,190,255,0)')
        canvas.fill_style = glow
        canvas.fill_rect(0, 20, 104, 100)
        if foil:
            canvas.fill_style = '#0a1638'
            canvas.begin_path()
            canvas.arc(52, 64.6, 26.5, 0, TAU)
            canvas.fill()
            canvas.stroke_style = '#ffffff'
            canvas.line_width = 1.2
            canvas.stroke()
    if flat_globe and family == 'globe':
        # 地球按"最终像素"1:1 绘制（原版 312 宽时就是 R=71.7 的位图），
        # 因此这里把超采样层先落到最终尺寸、贴好地球、再开一层继续画铭牌。
        lon = kind.get('lon')
        spin = 1.9 if lon is None else lon * math.pi / 180.0
        canvas.composite_globe(52 * canvas.w / 104.0, 64.6 * canvas.w / 104.0,
                               23.9 * canvas.w / 104.0, spin)
    title = kind.get('name') or kind_name
    count = '%d张' % pack_cards(pack_key)
    if kind.get('famous'):
        paint_famous_title(canvas, title, FOILS[foil][1], False)
    else:
        n = len(title)
        size = 12.0 if n <= 3 else (10.5 if n == 4 else (9.0 if n == 5 else 7.6))
        sp = 1.4 if n <= 3 else 0.5
        canvas.font = '750 %spx Archive,sans-serif' % _num(size)
        tw = canvas.measure_text(title) + (n - 1) * sp
        while tw > 86 and size > 5:
            size *= 0.92
            sp = 0.0
            canvas.font = '750 %spx Archive,sans-serif' % _num(size)
            tw = canvas.measure_text(title)
        canvas.fill_style = _rgba(FOILS[foil][1], 0.86) if foil else 'rgba(6,6,26,.5)'
        canvas.begin_path()
        canvas.round_rect(52 - tw / 2.0 - 5, 100, tw + 10, 15, 3)
        canvas.fill()
        if foil:
            canvas.stroke_style = 'rgba(255,255,255,.75)'
            canvas.line_width = 0.4
            canvas.stroke()
        canvas.fill_style = '#ffffff'
        canvas.text_align = 'left'
        x = 52 - tw / 2.0
        for ch in title:
            canvas.fill_text(ch, x, 107.5 + size * 0.36)
            x += canvas.measure_text(ch) + sp
    canvas.font = '750 7px Archive,sans-serif'
    cw = canvas.measure_text(count) + 6
    canvas.fill_style = '#ffffff'
    canvas.begin_path()
    canvas.round_rect(98 - cw, 17, cw, 10.5, 2.4)
    canvas.fill()
    canvas.fill_style = FOILS[foil][1] if foil else '#1a1830'
    canvas.fill_text(count, 101 - cw, 25)
    paint_tier_row(canvas, 52, 123.5, pack_tiers(pack_key), 1.65 if kind.get('famous') else 1.0)


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------

_CACHE = {}
_CACHE_ORDER = []
_CACHE_LIMIT = 160
_CACHE_LOCK = threading.Lock()


def _render_image(pack_key, width=312, back=False, ss=2):
    width = max(64, int(width))
    height = int(round(width * LOGICAL_H / LOGICAL_W))
    canvas = Canvas(width, height, ss=ss)
    paint_label(canvas, bool(back), True, pack_key)
    return canvas.result()


def render_pack(pack_key, width=312, back=False):
    """渲染一张卡包图，返回 PNG 字节。

    同一 ``pack_key + width + back`` 输出完全一致（paintLabel 的随机数都由固定
    seed 派生），因此按 key 做 LRU 缓存。
    """
    cache_key = (str(pack_key), int(width), bool(back))
    with _CACHE_LOCK:
        hit = _CACHE.get(cache_key)
        if hit is not None:
            return hit
    image = _render_image(pack_key, width, back)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', compress_level=2)
    payload = buffer.getvalue()
    with _CACHE_LOCK:
        _CACHE[cache_key] = payload
        _CACHE_ORDER.append(cache_key)
        while len(_CACHE_ORDER) > _CACHE_LIMIT:
            old = _CACHE_ORDER.pop(0)
            _CACHE.pop(old, None)
    return payload


def render_pack_sheet(keys, width=240, cols=4):
    """把多张卡包图拼成一张总览图（市场/卡包列表用），返回 PNG 字节。"""
    keys = [str(k) for k in keys]
    if not keys:
        keys = ['base']
    cols = max(1, min(int(cols), len(keys)))
    rows = (len(keys) + cols - 1) // cols
    thumb_w = max(48, int(width))
    thumb_h = int(round(thumb_w * LOGICAL_H / LOGICAL_W))
    pad = max(6, int(round(thumb_w * 0.05)))
    label_h = max(14, int(round(thumb_w * 0.13)))
    cell_w = thumb_w + pad * 2
    cell_h = thumb_h + label_h + pad * 2
    sheet = Image.new('RGBA', (cell_w * cols, cell_h * rows), (14, 15, 26, 255))
    draw = ImageDraw.Draw(sheet)
    name_font = fonts.font(max(9, int(round(thumb_w * 0.075))), 'bold')
    for index, key in enumerate(keys):
        row, col = divmod(index, cols)
        x = col * cell_w + pad
        y = row * cell_h + pad
        image = _render_image(key, thumb_w, False, ss=2)
        sheet.alpha_composite(image, (x, y))
        name = (pack_kind(key).get('name') or key)
        fonts.draw_text(draw, (x + thumb_w / 2.0, y + thumb_h + label_h * 0.62), name,
                        name_font, (226, 232, 245, 235), 'ma', valign='middle')
    buffer = io.BytesIO()
    sheet.convert('RGB').save(buffer, format='PNG', compress_level=2)
    return buffer.getvalue()


def clear_caches():
    """测试用：清掉位图缓存（地球纹理与球面模板保留）。"""
    with _CACHE_LOCK:
        _CACHE.clear()
        _CACHE_ORDER.clear()
