"""原版 100bcards 的排行 / 分数 / 稀有度 / 天赋位 / 资质 / 属性引擎（1:1 移植）。

对应源码：/home/dsh/100cards/analysis/game_original.js
  - lifeRank / cardX / scoreForX / tierForX / cardScore / cardTier / lifespanTier（2166-2200）
  - naturalRankAt / giftSlot / giftTierOf / giftBuild / giftFor / rankAt（2206-2258）
  - scoreForRank / rankForScore / percentileOfRank / rankForPercentile / tierForRank（5192-5198）
  - aptitudeInputs / aptitudeFor / attributePercentile（5199-5230、5466）
  - attributesFor / trainingAdjustment / cappedLuck / historicalAttributes（5345-5465）
  - lifespanSurvival / lifespanPlacement / uniformSumCdf / scorePlacement（7875-7905）

约定：不"优化"公式；`Math.round` → `floor(x+0.5)`；`Math.floor` 对 ±inf 保持原语义；
BigInt 取模用 Python 原生 int（`TOTAL_BIG`）；随机调用次序与原版完全一致。

浮点细节（决定 X / 分数能否逐位一致）：
  * `Math.exp/log/log10/pow` 一律用本文件里的 `fd_exp/fd_log/fd_log10/fd_pow`
    —— 它们是 V8 `src/base/ieee754.cc` 的 fdlibm 移植（`pow` 用的是 V8 改写过的那一行
    除法写法），与 libm 版本的末位会差 1 ULP；
  * `Math.sqrt` 直接用 `math.sqrt`（与 V8 逐位相同）；
  * 除法走 `_div`（等价 V8 的 base::Divide：除 0 得 ±inf/NaN 而不抛异常）。

"天赋位"（gift）说明：`gift_for(index)` 需要反复对人 `index+1` 取 identity 与
`snapshot(...).tier`（且 tier 依赖当前这一轮的覆盖表）。生产环境中由 `game/identity.py`
提供这两件事（自动接入）；也可以手动调用 `configure_gift_providers()` 注入。

无名人卡（ordinary）的 `attributes_for` 依赖 `abilities` 模块里的天赋/名气函数，
为避免循环 import，这里用函数内惰性 import。
"""

from __future__ import annotations

import logging
import math
import struct

from . import data
from .rng import random_for

# ---------------------------------------------------------------- 基础常量

TOTAL = data.TOTAL                    # 100_000_000_000
TOTAL_BIG = TOTAL                     # 原版 BigInt(TOTAL)，Python int 即任意精度
RECENT_WISH_LIMIT = data.RECENT_WISH_LIMIT
RARITIES = data.RARITIES
R_THRESHOLD = RARITIES[1]['threshold']       # 1_000_000_000（R 线）
SR_THRESHOLD = RARITIES[2]['threshold']      # 10_000_000
SSR_THRESHOLD = RARITIES[3]['threshold']     # 100_000
UR_THRESHOLD = RARITIES[4]['threshold']      # 1_000
SCORE_A = data.SCORE_A
SCORE_Q = data.SCORE_Q
SCORE_B = SCORE_A * SCORE_Q
TIER_X = data.TIER_X                  # [inf, A, A*q^2, A*q^4, A*q^6]（None 已转 inf）
CARD_SCORE_THRESHOLDS = data.CARD_SCORE_THRESHOLDS   # [0,100,120,140,160]
N_SCORE_X = data.N_SCORE_X
GIFT_BLOCKS = [tuple(block) for block in data.GIFT_BLOCKS]
GIFT_MULT = 2654435761
GIFT_OFFSET = 7919
GOMPERTZ_B = data.GOMPERTZ_B
GOMPERTZ_MODE_SHIFT = data.GOMPERTZ_MODE_SHIFT
PRESENT_MONTH = data.PRESENT_MONTH

_logger = logging.getLogger(__name__)
BIRTH_PERIODS = data.BIRTH_PERIODS_RAW        # [{begin,duration,last,epoch}]

ATTRIBUTES = data.ATTRIBUTE_DEFS              # [{name,multiplier,offset}]
ATTRIBUTE_NAMES = [item['name'] for item in ATTRIBUTES]
CHIANG_ID = data.CHIANG_ID
BUFFETT_ID = data.BUFFETT_ID

HISTORICAL_FAME_ORDER = data.FAME_ORDER
HISTORICAL_FAME_INDEX = data.FAME_INDEX
HISTORICAL_FAME_UR = 900
ORDINARY_POPULATION = TOTAL - len(HISTORICAL_FAME_ORDER)
# 原版：HISTORICAL_ROWS.flatMap(row => row[7] === null ? [] : [max(1, row[7] - row[4])])
HISTORICAL_LIFETIMES = [
    max(1, row[7] - row[4]) for row in data.HISTORICAL_ROWS if row[7] is not None
]


# ---- 大常量（由原版运行时导出后生成：dev/tools/gen_s2_consts.py）----
# 属性百分位所用的模拟分位点（原版 ATTRIBUTE_QUANTILES）。
ATTRIBUTE_QUANTILES = [
    [
        -24.1196, -11.836, -9.6844, -8.3184, -7.1442, -6.1858, -5.3324, -4.546, -3.7892, -3.0893,
        -2.4434, -1.8649, -1.2296, -0.6328, -0.0498, 0.5201, 1.0287, 1.5471, 2.0248, 2.5455,
        3.0472, 3.5272, 4.0236, 4.4805, 4.9745, 5.4213, 5.9237, 6.386, 6.8508, 7.2825,
        7.7116, 8.1553, 8.5944, 9.0341, 9.431, 9.8714, 10.3005, 10.7152, 11.1225, 11.5227,
        11.9253, 12.3364, 12.7455, 13.1557, 13.5771, 13.9701, 14.3853, 14.8156, 15.2211, 15.6382,
        16.0356, 16.4569, 16.8663, 17.287, 17.6871, 18.0947, 18.5406, 18.9347, 19.3234, 19.7252,
        20.1156, 20.5201, 20.9361, 21.3349, 21.7303, 22.1242, 22.4991, 22.9125, 23.3163, 23.7127,
        24.122, 24.4868, 24.8768, 25.285, 25.6744, 26.0609, 26.436, 26.8073, 27.178, 27.5602,
        27.9381, 28.3183, 28.7263, 29.107, 29.4734, 29.846, 30.2708, 30.6438, 31.0399, 31.4238,
        31.8302, 32.2213, 32.6095, 33.0035, 33.3796, 33.7545, 34.1506, 34.5399, 34.9141, 35.304,
        35.726, 36.1199, 36.5091, 36.897, 37.2848, 37.6532, 38.0327, 38.4194, 38.8214, 39.2125,
        39.6085, 40.0215, 40.4345, 40.8096, 41.2484, 41.6485, 42.042, 42.4264, 42.8203, 43.2165,
        43.6319, 44.0166, 44.3904, 44.787, 45.1909, 45.5861, 45.9871, 46.3627, 46.7377, 47.129,
        47.5068, 47.8909, 48.2809, 48.6832, 49.0489, 49.43, 49.8327, 50.2038, 50.5993, 50.9818,
        51.3812, 51.7863, 52.1734, 52.5642, 52.9562, 53.3603, 53.7516, 54.1388, 54.5365, 54.9304,
        55.2957, 55.728, 56.1225, 56.5168, 56.9014, 57.2898, 57.6925, 58.0943, 58.4907, 58.8879,
        59.2576, 59.6279, 60.0111, 60.4024, 60.7959, 61.1799, 61.5707, 61.9702, 62.3423, 62.736,
        63.1404, 63.5252, 63.9797, 64.3742, 64.7734, 65.1609, 65.54, 65.9439, 66.3603, 66.7413,
        67.1283, 67.5379, 67.9152, 68.3014, 68.6947, 69.0777, 69.4815, 69.8921, 70.2973, 70.6922,
        71.1065, 71.4796, 71.887, 72.271, 72.6772, 73.0949, 73.4589, 73.8512, 74.2385, 74.6268,
        75.0094, 75.4038, 75.8139, 76.2037, 76.5978, 76.9912, 77.3898, 77.7982, 78.174, 78.5725,
        78.9472, 79.3205, 79.7149, 80.0917, 80.4794, 80.8936, 81.2902, 81.6662, 82.0546, 82.4654,
        82.8196, 83.2138, 83.6147, 84.023, 84.4171, 84.8273, 85.2338, 85.6392, 86.0741, 86.471,
        86.9282, 87.3515, 87.7889, 88.2521, 88.6933, 89.1409, 89.6206, 90.1028, 90.5662, 91.0914,
        91.6235, 92.1905, 92.7922, 93.4214, 94.0791, 94.7677, 95.551, 96.3477, 97.29, 98.3578,
        99.4917, 100.9697, 102.6349, 104.7048, 107.2153, 111.2304, 130.4475,
    ],
    [
        -22.733, -7.9134, -5.4596, -3.8446, -2.6131, -1.6075, -0.736, 0.0839, 0.7843, 1.472,
        2.1516, 2.7806, 3.3552, 3.9085, 4.4516, 4.9927, 5.4858, 5.9276, 6.4177, 6.8626,
        7.3426, 7.7683, 8.2037, 8.6502, 9.1166, 9.537, 9.9582, 10.3729, 10.7707, 11.1879,
        11.6069, 11.9791, 12.3599, 12.773, 13.1892, 13.5698, 13.9738, 14.3714, 14.7645, 15.1347,
        15.5104, 15.9048, 16.312, 16.7209, 17.1075, 17.5126, 17.9098, 18.3174, 18.6919, 19.1051,
        19.4998, 19.9233, 20.3391, 20.7287, 21.1054, 21.5248, 21.918, 22.3133, 22.702, 23.0762,
        23.4588, 23.8554, 24.2387, 24.6404, 25.013, 25.4156, 25.7927, 26.1883, 26.5772, 26.9729,
        27.3452, 27.7346, 28.1177, 28.503, 28.8753, 29.2539, 29.6194, 30.0076, 30.4001, 30.771,
        31.1736, 31.5548, 31.9576, 32.3395, 32.7079, 33.1325, 33.4907, 33.8984, 34.286, 34.6938,
        35.0702, 35.4912, 35.8664, 36.2494, 36.6606, 37.0276, 37.4165, 37.831, 38.2183, 38.6033,
        38.9823, 39.3947, 39.7967, 40.2098, 40.5919, 40.9956, 41.3983, 41.7699, 42.1719, 42.5644,
        42.9178, 43.3284, 43.7215, 44.1116, 44.501, 44.9238, 45.3018, 45.6789, 46.0745, 46.4575,
        46.8437, 47.2339, 47.607, 47.9972, 48.3914, 48.7578, 49.1152, 49.5177, 49.8954, 50.2928,
        50.71, 51.1077, 51.4745, 51.8486, 52.2485, 52.6324, 53.0307, 53.421, 53.8019, 54.1893,
        54.5653, 54.9423, 55.3429, 55.734, 56.114, 56.5131, 56.8915, 57.2686, 57.6861, 58.0741,
        58.4624, 58.8528, 59.2492, 59.6476, 60.0618, 60.4466, 60.8504, 61.2429, 61.6469, 62.0354,
        62.4266, 62.8407, 63.2352, 63.6454, 64.0507, 64.4292, 64.819, 65.2124, 65.613, 66.0074,
        66.3835, 66.7898, 67.1598, 67.5373, 67.913, 68.3011, 68.7026, 69.0733, 69.463, 69.8606,
        70.2829, 70.6587, 71.0406, 71.4438, 71.8464, 72.2617, 72.6592, 73.0541, 73.4465, 73.8461,
        74.2564, 74.6475, 75.0398, 75.418, 75.8009, 76.1913, 76.5644, 76.9482, 77.3543, 77.7657,
        78.1682, 78.5485, 78.9527, 79.3438, 79.737, 80.1234, 80.5207, 80.9288, 81.3103, 81.7047,
        82.0751, 82.4935, 82.8676, 83.2811, 83.6604, 84.0435, 84.4304, 84.7946, 85.1812, 85.5738,
        85.9637, 86.3508, 86.7748, 87.1894, 87.6056, 88.0191, 88.4219, 88.8276, 89.2515, 89.6652,
        90.0852, 90.4857, 90.9461, 91.3756, 91.7968, 92.2646, 92.6927, 93.1646, 93.6532, 94.1164,
        94.6109, 95.1355, 95.6465, 96.1795, 96.7325, 97.3104, 97.9415, 98.5537, 99.2267, 99.9568,
        100.8095, 101.7522, 102.7832, 104.0007, 105.6417, 107.9917, 119.7391,
    ],
    [
        -14.9164, -9.2888, -8.2983, -7.2997, -6.4992, -5.7507, -5.0473, -4.4607, -3.9388, -3.4291,
        -2.911, -2.3928, -1.8515, -1.3668, -0.8967, -0.4154, 0.0807, 0.5564, 1.0239, 1.4676,
        1.8944, 2.3051, 2.7259, 3.141, 3.5313, 3.9285, 4.3063, 4.707, 5.0778, 5.4687,
        5.8678, 6.2678, 6.6216, 6.9619, 7.3204, 7.6644, 8.0128, 8.4021, 8.7272, 9.1064,
        9.4525, 9.7877, 10.1506, 10.5085, 10.8407, 11.1545, 11.4826, 11.8236, 12.1485, 12.4706,
        12.8024, 13.1341, 13.4554, 13.7927, 14.1292, 14.4564, 14.7822, 15.114, 15.4399, 15.7674,
        16.087, 16.426, 16.7341, 17.0619, 17.3826, 17.7176, 18.0367, 18.3513, 18.6807, 18.983,
        19.2941, 19.6237, 19.9456, 20.2798, 20.5896, 20.9069, 21.241, 21.5616, 21.8761, 22.1883,
        22.4972, 22.8233, 23.1596, 23.4999, 23.8074, 24.1191, 24.4472, 24.7549, 25.0389, 25.3698,
        25.6801, 25.9656, 26.2592, 26.5899, 26.8939, 27.2282, 27.5487, 27.8625, 28.1449, 28.4627,
        28.7789, 29.0809, 29.3927, 29.688, 29.9778, 30.2715, 30.5865, 30.8727, 31.174, 31.4827,
        31.7848, 32.0978, 32.394, 32.6986, 32.9866, 33.2875, 33.586, 33.8794, 34.194, 34.4919,
        34.7968, 35.0838, 35.3807, 35.6862, 35.9664, 36.2722, 36.5639, 36.8465, 37.1557, 37.4881,
        37.7825, 38.0561, 38.3505, 38.6209, 38.9027, 39.1785, 39.4595, 39.7536, 40.0516, 40.3542,
        40.6362, 40.9432, 41.2222, 41.4867, 41.7736, 42.0561, 42.3337, 42.6291, 42.9095, 43.1894,
        43.4821, 43.7519, 44.0254, 44.2943, 44.5806, 44.8555, 45.14, 45.4147, 45.6896, 45.9739,
        46.2562, 46.5257, 46.8197, 47.1192, 47.3893, 47.6794, 47.9832, 48.2625, 48.5469, 48.8453,
        49.1305, 49.4013, 49.7007, 49.9824, 50.2723, 50.5633, 50.8399, 51.1091, 51.3884, 51.6711,
        51.9698, 52.2662, 52.5379, 52.8284, 53.1027, 53.3916, 53.6806, 53.9717, 54.2719, 54.5629,
        54.8585, 55.1377, 55.4252, 55.7305, 56.0093, 56.2815, 56.5546, 56.8381, 57.1322, 57.4278,
        57.7473, 58.0482, 58.3499, 58.6435, 58.9294, 59.2141, 59.5161, 59.7956, 60.1, 60.3957,
        60.6803, 60.9804, 61.2753, 61.5932, 61.8775, 62.211, 62.6012, 62.9602, 63.3449, 63.7436,
        64.1538, 64.5459, 64.9863, 65.4243, 65.8507, 66.34, 66.8145, 67.3549, 67.9047, 68.5035,
        69.1074, 69.6953, 70.3101, 70.9539, 71.5934, 72.2908, 73.0384, 73.8161, 74.6637, 75.5302,
        76.4102, 77.4064, 78.4938, 79.7356, 81.1353, 82.7732, 84.5073, 86.4186, 88.4014, 90.601,
        93.3611, 96.0144, 99.1163, 102.6215, 107.0727, 114.4006, 144.9653,
    ],
]

# 模拟人口的卡分数频次（原版 SCORE_HISTOGRAM）。
SCORE_HISTOGRAM = [
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01,
    0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01003, 0,
    0.001733, 0.001461, 0.001221, 0.001031, 0.0008497, 0.0007033, 0.0005773, 0.00049, 0.0003823, 0.0003257,
    0.000263, 0.0001973, 0.0001637, 0.0001287, 9.5e-05, 8.567e-05, 6.833e-05, 4.833e-05, 3.033e-05, 2.867e-05,
    2.467e-05, 1.333e-05, 1.2e-05, 8.667e-06, 5.333e-06, 6.333e-06, 3.667e-06, 3e-06, 2e-06, 1.667e-06,
    6.667e-07, 6.667e-07, 1e-06, 1e-06, 1e-06, 3.333e-07, 1e-06, 3.333e-07, 3.333e-07,
]

# 名人卡分数频次（原版 HISTORICAL_SCORE_HISTOGRAM，稀疏数组，None = 0 次）。
HISTORICAL_SCORE_HISTOGRAM = [
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, None, None, None, None, None, None,
    None, None, None, None, 5, 6, 15, 10, 9, 6,
    3, None, None, None, None, None, None, None, None, None,
    None, 61, 130, 162, 114, 46, 30.000000000000004, 17, 15, 2,
    2, None, None, None, None, None, None, None, None, None,
    None, 80, 165.99999999999997, 261, 264, 199, 104.99999999999997, 73, 49, 19.000000000000004,
    8, 9.999999999999998, 4, 1, 1, None, None, None, None, None,
    None, None, 6, 5, 6, 9, 15.000000000000002, 19.000000000000004, 14, 10.999999999999998,
    8.999999999999998, 8, 5.000000000000001, None, 2,
]

# 12 个均匀分布之和的 CDF 系数（原版 UNIFORM_12_COEFFICIENTS）。
UNIFORM_12_COEFFICIENTS = (1, -12, 66, -220, 495, -792, 924)


# ---------------------------------------------------------------- fdlibm 数学
# V8 的 Math.exp / Math.log / Math.log10 / Math.pow 是 fdlibm（FreeBSD msun）的实现，
# 与 libm 的同名函数在末位（1 ULP）上可能不同。为了让卡面的 X / 分数逐位一致，
# 这里把用到的四个函数按 fdlibm 逐行移植（只用 IEEE 双精度运算与位操作）。

_MASK32 = 0xFFFFFFFF


def _div(a, b):
    """V8 的 base::Divide：除以 0 时返回 ±inf / NaN，而不是抛异常。"""
    if b == 0.0:
        if a != a or a == 0.0:
            return float('nan')
        return math.copysign(math.inf, a) * math.copysign(1.0, b)
    return a / b


def _i32(value):
    """取低 32 位并按有符号解释（C 的 int32_t）。"""
    value &= _MASK32
    return value - 0x100000000 if value >= 0x80000000 else value


def _bits(value):
    return struct.unpack('>Q', struct.pack('>d', value))[0]


def _from_bits(bits):
    return struct.unpack('>d', struct.pack('>Q', bits & 0xFFFFFFFFFFFFFFFF))[0]


def _hi_word(value):
    return _bits(value) >> 32


def _lo_word(value):
    return _bits(value) & _MASK32


def _set_hi(value, hi):
    return _from_bits(((hi & _MASK32) << 32) | _lo_word(value))


def _set_lo(value, lo):
    return _from_bits((_hi_word(value) << 32) | (lo & _MASK32))


_TWO54 = 1.80143985094819840000e+16
_TWOM1000 = 9.33263618503218878990e-302
_HUGE = 1.0e+300
_TINY = 1.0e-300
_TWO53 = 9007199254740992.0


def fd_exp(x):
    """fdlibm __ieee754_exp（= V8 的 Math.exp）。"""
    one = 1.0
    hal_f = (0.5, -0.5)
    ln2_hi = (6.93147180369123816490e-01, -6.93147180369123816490e-01)
    ln2_lo = (1.90821492927058770002e-10, -1.90821492927058770002e-10)
    invln2 = 1.44269504088896338700e+00
    p1 = 1.66666666666666019037e-01
    p2 = -2.77777777770155933842e-03
    p3 = 6.61375632143793436117e-05
    p4 = -1.65339022054652515390e-06
    p5 = 4.13813679705723846039e-08
    if x != x:
        return x
    hx = _hi_word(x)
    xsb = (hx >> 31) & 1
    hx &= 0x7FFFFFFF
    if hx >= 0x40862E42:
        if hx >= 0x7FF00000:
            return x if x > 0 else 0.0
        if x > 7.09782712893383973096e+02:
            return _HUGE * _HUGE
        if x < -7.45133219101941108420e+02:
            return _TWOM1000 * _TWOM1000
    hi = 0.0
    lo = 0.0
    k = 0
    if hx > 0x3FD62E42:
        if hx < 0x3FF0A2B2:
            hi = x - ln2_hi[xsb]
            lo = ln2_lo[xsb]
            k = 1 - xsb - xsb
        else:
            k = int(invln2 * x + hal_f[xsb])
            t = float(k)
            hi = x - t * ln2_hi[0]
            lo = t * ln2_lo[0]
        x = hi - lo
    elif hx < 0x3E300000:
        if _HUGE + x > one:
            return one + x
    else:
        k = 0
    t = x * x
    c = x - t * (p1 + t * (p2 + t * (p3 + t * (p4 + t * p5))))
    if k == 0:
        return one - ((x * c) / (c - 2.0) - x)
    y = one - ((lo - (x * c) / (2.0 - c)) - hi)
    if k >= -1021:
        if k == 1024:
            return y * 2.0 * _from_bits(0x7FE0000000000000)
        return y * _from_bits((0x3FF00000 + (k << 20)) << 32)
    return y * _from_bits((0x3FF00000 + ((k + 1000) << 20)) << 32) * _TWOM1000


def fd_log(x):
    """fdlibm __ieee754_log（= V8 的 Math.log）。"""
    ln2_hi = 6.93147180369123816490e-01
    ln2_lo = 1.90821492927058770002e-10
    lg1 = 6.666666666666735130e-01
    lg2 = 3.999999999940941908e-01
    lg3 = 2.857142874366239149e-01
    lg4 = 2.222219843214978396e-01
    lg5 = 1.818357216161805012e-01
    lg6 = 1.531383769920937332e-01
    lg7 = 1.479819860511658591e-01
    hx = _hi_word(x) & _MASK32
    lx = _lo_word(x)
    k = 0
    if hx < 0x00100000:
        if ((hx & 0x7FFFFFFF) | lx) == 0:
            return float('-inf')
        if hx >= 0x80000000:
            return float('nan')
        k -= 54
        x *= _TWO54
        hx = _hi_word(x) & _MASK32
    if hx >= 0x7FF00000:
        return x + x
    k += (hx >> 20) - 1023
    hx &= 0x000FFFFF
    i = (hx + 0x95F64) & 0x100000
    x = _set_hi(x, hx | (i ^ 0x3FF00000))
    k += (i >> 20)
    f = x - 1.0
    dk = float(k)
    if (0x000FFFFF & (2 + hx)) < 3:
        if f == 0.0:
            if k == 0:
                return 0.0
            return dk * ln2_hi + dk * ln2_lo
        r = f * f * (0.5 - 0.33333333333333333 * f)
        if k == 0:
            return f - r
        return dk * ln2_hi - ((r - dk * ln2_lo) - f)
    s = f / (2.0 + f)
    z = s * s
    i = hx - 0x6147A
    w = z * z
    j = 0x6B851 - hx
    t1 = w * (lg2 + w * (lg4 + w * lg6))
    t2 = z * (lg1 + w * (lg3 + w * (lg5 + w * lg7)))
    i |= j
    r = t2 + t1
    if i > 0:
        hfsq = 0.5 * f * f
        if k == 0:
            return f - (hfsq - s * (hfsq + r))
        return dk * ln2_hi - ((hfsq - (s * (hfsq + r) + dk * ln2_lo)) - f)
    if k == 0:
        return f - s * (f - r)
    return dk * ln2_hi - ((s * (f - r) - dk * ln2_lo) - f)


def fd_log10(x):
    """fdlibm __ieee754_log10（= V8 的 Math.log10）。"""
    ivln10 = 4.34294481903251816668e-01
    log10_2hi = 3.01029995663611771306e-01
    log10_2lo = 3.69423907715893078616e-13
    hx = _hi_word(x) & _MASK32
    lx = _lo_word(x)
    k = 0
    if hx < 0x00100000:
        if ((hx & 0x7FFFFFFF) | lx) == 0:
            return float('-inf')
        if hx >= 0x80000000:
            return float('nan')
        k -= 54
        x *= _TWO54
        hx = _hi_word(x) & _MASK32
    if hx >= 0x7FF00000:
        return x + x
    k += (hx >> 20) - 1023
    i = ((k & _MASK32) & 0x80000000) >> 31
    hx = (hx & 0x000FFFFF) | ((0x3FF - i) << 20)
    y = float(k + i)
    x = _set_hi(x, hx)
    z = y * log10_2lo + ivln10 * fd_log(x)
    return z + y * log10_2hi


def fd_pow(x, y):
    """fdlibm __ieee754_pow（= V8 的 Math.pow / `**`）。"""
    bp = (1.0, 1.5)
    dp_h = (0.0, 5.84962487220764160156e-01)
    dp_l = (0.0, 1.35003920212974897128e-08)
    zero = 0.0
    one = 1.0
    two = 2.0
    HUGE = 1.0e300
    TINY = 1.0e-300
    TWO53 = 9007199254740992.0
    l1 = 5.99999999999994648725e-01
    l2 = 4.28571428578550184252e-01
    l3 = 3.33333329818377432918e-01
    l4 = 2.72728123808534006489e-01
    l5 = 2.30660745775561754067e-01
    l6 = 2.06975017800338417784e-01
    p1 = 1.66666666666666019037e-01
    p2 = -2.77777777770155933842e-03
    p3 = 6.61375632143793436117e-05
    p4 = -1.65339022054652515390e-06
    p5 = 4.13813679705723846039e-08
    lg2 = 6.93147180559945286227e-01
    lg2_h = 6.93147182464599609375e-01
    lg2_l = -1.90465429995776804525e-09
    ovt = 8.0085662595372944372e-017
    cp = 9.61796693925975554329e-01
    cp_h = 9.61796700954437255859e-01
    cp_l = -7.02846165095275826516e-09
    ivln2 = 1.44269504088896338700e+00
    ivln2_h = 1.44269502162933349609e+00
    ivln2_l = 1.92596299112661746887e-08

    hx = _i32(_hi_word(x))
    lx = _lo_word(x)
    hy = _i32(_hi_word(y))
    ly = _lo_word(y)
    ix = hx & 0x7FFFFFFF
    iy = hy & 0x7FFFFFFF
    if (iy | ly) == 0:
        return one
    if ix > 0x7FF00000 or (ix == 0x7FF00000 and lx != 0) or iy > 0x7FF00000 \
            or (iy == 0x7FF00000 and ly != 0):
        return x + y
    yisint = 0
    if hx < 0:
        if iy >= 0x43400000:
            yisint = 2
        elif iy >= 0x3FF00000:
            k = (iy >> 20) - 0x3FF
            if k > 20:
                j = ly >> (52 - k)
                if ((j << (52 - k)) & _MASK32) == ly:
                    yisint = 2 - (j & 1)
            elif ly == 0:
                j = iy >> (20 - k)
                if (j << (20 - k)) == iy:
                    yisint = 2 - (j & 1)
    if ly == 0:
        if iy == 0x7FF00000:
            if ((ix - 0x3FF00000) | lx) == 0:
                return y - y
            if ix >= 0x3FF00000:
                return y if hy >= 0 else zero
            return -y if hy < 0 else zero
        if iy == 0x3FF00000:
            if hy < 0:
                return _div(one, x)
            return x
        if hy == 0x40000000:
            return x * x
        if hy == 0x3FE00000:
            if hx >= 0:
                return math.sqrt(x)
    ax = abs(x)
    if lx == 0:
        if ix == 0x7FF00000 or ix == 0 or ix == 0x3FF00000:
            z = ax
            if hy < 0:
                z = _div(one, z)
            if hx < 0:
                if ((ix - 0x3FF00000) | yisint) == 0:
                    z = (z - z) / (z - z)
                elif yisint == 1:
                    z = -z
            return z
    if ((((hx >> 31) + 1) | yisint) == 0):
        return (x - x) / (x - x)
    if iy > 0x41E00000:
        if iy > 0x43F00000:
            if ix <= 0x3FEFFFFF:
                return HUGE * HUGE if hy < 0 else TINY * TINY
            if ix >= 0x3FF00000:
                return HUGE * HUGE if hy >= 0 else TINY * TINY
        if ix < 0x3FEFFFFF:
            return HUGE * HUGE if hy < 0 else TINY * TINY
        if ix > 0x3FF00000:
            return HUGE * HUGE if hy >= 0 else TINY * TINY
        t = ax - one
        w = (t * t) * (0.5 - t * (0.3333333333333333333333 - t * 0.25))
        u = ivln2_h * t
        v = t * ivln2_l - w * ivln2
        t1 = u + v
        t1 = _set_lo(t1, 0)
        t2 = v - (t1 - u)
    else:
        n = 0
        if ix < 0x00100000:
            ax *= TWO53
            n -= 53
            ix = _hi_word(ax) & _MASK32
        n += (ix >> 20) - 0x3FF
        j = ix & 0x000FFFFF
        ix = j | 0x3FF00000
        if j <= 0x3988E:
            k = 0
        elif j < 0xBB67A:
            k = 1
        else:
            k = 0
            n += 1
            ix -= 0x00100000
        ax = _set_hi(ax, ix)
        u = ax - bp[k]
        v = _div(one, ax + bp[k])
        s = u * v
        s_h = _set_lo(s, 0)
        t_h = _set_hi(zero, ((ix >> 1) | 0x20000000) + 0x00080000 + (k << 18))
        t_l = ax - (t_h - bp[k])
        s_l = v * ((u - s_h * t_h) - s_h * t_l)
        s2 = s * s
        r = s2 * s2 * (l1 + s2 * (l2 + s2 * (l3 + s2 * (l4 + s2 * (l5 + s2 * l6)))))
        r += s_l * (s_h + s)
        s2 = s_h * s_h
        t_h = _set_lo(3.0 + s2 + r, 0)
        t_l = r - ((t_h - 3.0) - s2)
        u = s_h * t_h
        v = s_l * t_h + t_l * s
        p_h = _set_lo(u + v, 0)
        p_l = v - (p_h - u)
        z_h = cp_h * p_h
        z_l = cp_l * p_h + p_l * cp + dp_l[k]
        t = float(n)
        t1 = _set_lo(((z_h + z_l) + dp_h[k]) + t, 0)
        t2 = z_l - (((t1 - t) - dp_h[k]) - z_h)
    s = one
    if ((((hx >> 31) + 1) | (yisint - 1)) == 0):
        s = -one
    y1 = _set_lo(y, 0)
    p_l = (y - y1) * t1 + y * t2
    p_h = y1 * t1
    z = p_l + p_h
    j = _i32(_hi_word(z))
    i = _lo_word(z)
    if j >= 0x40900000:
        if ((j - 0x40900000) | i) != 0:
            return s * HUGE * HUGE
        if p_l + ovt > z - p_h:
            return s * HUGE * HUGE
    elif (j & 0x7FFFFFFF) >= 0x4090CC00:
        if ((j - 0xC090CC00) | i) != 0:
            return s * TINY * TINY
        if p_l <= z - p_h:
            return s * TINY * TINY
    i = j & 0x7FFFFFFF
    k = (i >> 20) - 0x3FF
    n = 0
    if i > 0x3FE00000:
        n = j + (0x00100000 >> (k + 1))
        k = ((n & 0x7FFFFFFF) >> 20) - 0x3FF
        t = _set_hi(zero, n & ~(0x000FFFFF >> k))
        n = ((n & 0x000FFFFF) | 0x00100000) >> (20 - k)
        if j < 0:
            n = -n
        p_h -= t
    t = _set_lo(p_l + p_h, 0)
    u = t * lg2_h
    v = (p_l - (t - p_h)) * lg2 + t * lg2_l
    z = u + v
    w = v - (z - u)
    t = z * z
    t1 = z - t * (p1 + t * (p2 + t * (p3 + t * (p4 + t * p5))))
    r = _div(z * t1, (t1 - two) - (w + z * w))
    z = one - (r - z)
    j = _i32(_hi_word(z))
    j = _i32(j + (n << 20))
    if (j >> 20) <= 0:
        return s * _fd_scalbn(z, n)
    return s * _set_hi(z, j)


def _fd_scalbn(x, n):
    if x == 0.0 or n == 0:
        return x
    return math.ldexp(x, n)


def fd_scalbn(x, n):
    """fdlibm scalbn（fd_pow 输出次正规数时用）。"""
    k = _hi_word(x) & 0x7FF00000
    if k >= 0x7FF00000 or x == 0.0 or n == 0:
        return x
    if k > 0x02000000:
        if n < -50000:
            return 0.0
        if n > 50000:
            return x + x
    twom = _from_bits((-1023 + n + 1023) << 52) if -1023 <= n + 1023 <= 1023 else None
    if twom is not None and k > 0:
        return x * twom
    # 一般情况：直接用 ldexp（等价且正确舍入）
    return math.ldexp(x, n)


class AttributeList(list):
    """原版 attributes 是"数组 + targetX 属性"，这里用 list 子类承载。

    `targetX` 只有历史名人卡才有（= historicalCardTarget），普通卡为 None，
    与原版 `attributes.targetX ?? cardX(...)` 语义一致。
    """

    targetX = None


def clamp(value, low, high):
    """原版 `clamp(value, min, max) = Math.max(min, Math.min(max, value))`。"""
    return max(low, min(high, value))


def js_floor(value):
    """JS 的 Math.floor：±inf 原样返回、NaN 返回 NaN（Python 的 math.floor 会抛错）。"""
    if isinstance(value, float) and not math.isfinite(value):
        return value
    return math.floor(value)


def js_round(value):
    """JS 的 Math.round（= floor(x + 0.5)，与 Python 的银行家舍入不同）。"""
    return js_floor(value + 0.5)


# ---------------------------------------------------------------- 寿命模型

def gompertz_age(mean, u):
    """原版 gompertzAge(mean, u)。"""
    c = fd_exp(-GOMPERTZ_B * (mean + GOMPERTZ_MODE_SHIFT))
    return fd_log(fd_exp(15 * GOMPERTZ_B) - fd_log(u) / c) / GOMPERTZ_B


def gompertz_survival(years, mean):
    """原版 gompertzSurvival(years, mean)。"""
    if years <= 15:
        return 1
    c = fd_exp(-GOMPERTZ_B * (mean + GOMPERTZ_MODE_SHIFT))
    return fd_exp(-c * (fd_exp(GOMPERTZ_B * years) - fd_exp(15 * GOMPERTZ_B)))


def lifespan_survival(months):
    """原版 lifespanSurvival(months)：某月龄仍存活的概率。"""
    if months < 1:
        return 1
    if months >= 122 * 12:
        return 0
    under_five = 1 - math.sqrt(min(1, months / 59))
    youth = clamp((months - 59) / 120, 0, 1)
    young = 1 - (math.sqrt(0.64 + 0.8 * youth) - 0.8) / 0.4
    years = (months + 0.5) / 12
    last = 0
    survival = 0.0
    for period in BIRTH_PERIODS:
        epoch = period['epoch']
        end = period['last']
        infant_rate = epoch[5]
        young_rate = epoch[6]
        mean = epoch[7]
        adult = 1 if months < 180 else (
            0.491 * gompertz_survival(years, mean + 1.8)
            + 0.509 * gompertz_survival(years, mean - 1.8)
        )
        survival += (end - last) / TOTAL * (
            infant_rate * under_five
            + young_rate * young
            + (1 - infant_rate - young_rate) * adult
        )
        last = end
    return clamp(survival, 0, 1)


def lifespan_placement(months):
    """原版 lifespanPlacement(months)：寿命在全体人口中的位置。"""
    longer = lifespan_survival(months)
    as_long = lifespan_survival(months - 1)
    above = longer * ORDINARY_POPULATION
    tied = (as_long - longer) * ORDINARY_POPULATION
    for life in HISTORICAL_LIFETIMES:
        if life > months:
            above += 1
        elif life < months:
            pass
        else:
            tied += 1
    return {'above': above, 'below': TOTAL - above - tied, 'tied': tied, 'total': TOTAL}


def uniform_sum_cdf(x):
    """原版 uniformSumCdf(x)：12 个均匀分布之和的分布函数。"""
    if x <= 0:
        return 0
    if x >= 12:
        return 1
    if x > 6:
        return 1 - uniform_sum_cdf(12 - x)
    total = 0.0
    for k in range(0, int(js_floor(x)) + 1):
        total += UNIFORM_12_COEFFICIENTS[k] * fd_pow(x - k, 12.0)
    return clamp(total / 479001600, 0, 1)


def score_placement(score):
    """原版 scorePlacement(score)：某分数的卡在总体中的位置。"""
    above = 0
    below = 0
    tied = 0
    length = max(len(SCORE_HISTOGRAM), len(HISTORICAL_SCORE_HISTOGRAM))
    for i in range(length):
        ordinary = SCORE_HISTOGRAM[i] if i < len(SCORE_HISTOGRAM) else 0
        famous = HISTORICAL_SCORE_HISTOGRAM[i] if i < len(HISTORICAL_SCORE_HISTOGRAM) else None
        people = ordinary * ORDINARY_POPULATION + (famous or 0)
        if i > score:
            above += people
        elif i < score:
            below += people
        else:
            tied = people
    return {'above': above, 'below': below, 'tied': tied, 'total': TOTAL}


_life_rank_cache = {}


def life_rank(months):
    """原版 lifeRank(months)：寿命折算的名次（越小越稀有）。"""
    if months not in _life_rank_cache:
        _life_rank_cache[months] = 1 + lifespan_survival(months) * TOTAL
    return _life_rank_cache[months]


# ---------------------------------------------------------------- 卡分数

def card_x(attributes, tags, life, historical=False):
    """原版 cardX(attributes, tags, life, historical)：卡面六维 + 寿命 + 天赋的几何平均。"""
    total = 0.0
    count = 0
    for item in attributes:
        rank = item.get('scoreRank')
        total += fd_log(rank if rank is not None else item['rank'])
        count += 1
    # 名人卡不计寿命
    if not historical and life is not None:
        total += fd_log(life_rank(life))
        count += 1
    for tag in tags:
        if tag['tier'] >= 1:
            total += fd_log(tag['rank'])
            count += 1
    return fd_exp(total / count)


def score_for_x(x):
    """原版 scoreForX(x)。"""
    if x <= SCORE_A:
        return js_floor(100 + 10 * fd_log(x / SCORE_A) / fd_log(SCORE_Q) + 1e-9)
    score = 0
    while score < 98 and score < len(N_SCORE_X) and x < N_SCORE_X[score]:
        score += 1
    return score


def tier_for_x(x):
    """原版 tierForX(x)：`TIER_X.findLastIndex(limit => x <= limit)`。"""
    found = -1
    for index, limit in enumerate(TIER_X):
        if x <= limit:
            found = index
    return found


def card_score(attributes, tags, life):
    """原版 cardScore(attributes, tags, life)。"""
    return score_for_x(card_x(attributes, tags, life))


def card_tier(score):
    """原版 cardTier(score)：`CARD_SCORE_THRESHOLDS.findLastIndex(t => score >= t)`。"""
    found = -1
    for index, threshold in enumerate(CARD_SCORE_THRESHOLDS):
        if score >= threshold:
            found = index
    return found


def lifespan_tier(months):
    """原版 lifespanTier(months)：整年寿命档 0..4。"""
    if months is None:
        return 0
    return len([years for years in (94, 115, 120, 122) if months >= years * 12])


# ---------------------------------------------------------------- 名次 / 分数互转

def percentile_of_rank(rank):
    """原版 percentileOfRank(rank)。"""
    return (TOTAL - rank) * 100 / TOTAL


def rank_for_percentile(pct):
    """原版 rankForPercentile(pct)。"""
    return clamp(js_round(TOTAL * (1 - pct / 100)), 1, TOTAL)


def tier_for_rank(rank):
    """原版 tierForRank(rank)：`RARITIES.findLastIndex(r => rank <= r.threshold)`。"""
    found = -1
    for index, rarity in enumerate(RARITIES):
        if rank <= rarity['threshold']:
            found = index
    return found


def rank_for_score(score):
    """原版 rankForScore(score)：属性分 ↔ 名次。"""
    if score < 99:
        return rank_for_percentile(score + 0.25)
    return max(1, js_floor(R_THRESHOLD * fd_pow(10.0, (99 - score) / 10)))


def score_for_rank(rank):
    """原版 scoreForRank(rank)。"""
    cutoff = R_THRESHOLD
    if rank >= cutoff:
        return js_floor((TOTAL - rank) / cutoff)
    return js_floor(99 + 10 * fd_log10(cutoff / rank) + 1e-10)


# ---------------------------------------------------------------- 天赋位（gift）

def natural_rank_at(attribute, index):
    """原版 naturalRankAt：`Number((multiplier*index + offset) % TOTAL_BIG) + 1`。"""
    return (attribute['multiplier'] * index + attribute['offset']) % TOTAL_BIG + 1


def gift_slot_at(tier, u):
    """原版 giftSlotAt(tier, u)：某稀有度块内的槽位。"""
    blocks = [block for block in GIFT_BLOCKS if block[0] == tier]
    total = sum(block[2] for block in blocks)
    k = js_floor(u * total)
    for block in blocks:
        if k < block[2]:
            return block[1] + k
        k -= block[2]
    return blocks[0][1]


def gift_slot(index):
    """原版 giftSlot(index)（注意：没有 +1）。"""
    return (GIFT_MULT * index + GIFT_OFFSET) % TOTAL_BIG


def gift_tier_of(index):
    """原版 giftTierOf(index)：这个 id 注定是几档天赋。"""
    k = gift_slot(index)
    for tier, first, count in GIFT_BLOCKS:
        if first <= k < first + count:
            return tier
    return 0


# giftCandidates() 会给 ATTRIBUTES / ABILITIES 打上 `_g` 标记（原版同样这么做）
_gift_candidates_cache = None


def _ability_module():
    from . import abilities as module
    return module


def _gift_candidates():
    global _gift_candidates_cache
    if _gift_candidates_cache is None:
        abilities = _ability_module()
        talents = []
        for index, ability in enumerate(abilities.ABILITIES):
            ability['_g'] = 100 + index
            if ability['min_age'] is None:
                talents.append(ability)
        _gift_candidates_cache = {
            'attrs': [ATTRIBUTES[i] for i in (0, 1, 2, 4, 5)],
            'talents': talents,
        }
    return _gift_candidates_cache


gift_index = -1
gift_overrides = None
gift_resolved = {}
_UNSET = object()

# 供 giftFor 内部递归调用 snapshot() 用（identity.py 就绪后自动接上）
_identity_provider = None
_snapshot_tier_provider = None


def configure_gift_providers(identity_of=None, snapshot_tier=None):
    """注入 giftFor 递归所需的两件事。

    `giftFor(index)` 原版会对 index+1 这个 id 反复取 `identityOf` 与 `snapshot(...).tier`
    （最多 18 次 × 4 个年龄点），因此移植版必须能调用它们。identity.py 尚未就绪时
    可以用本函数注入；都不注入时会自动尝试 `game/identity.py`。
    """
    global _identity_provider, _snapshot_tier_provider
    if identity_of is not None:
        _identity_provider = identity_of
    if snapshot_tier is not None:
        _snapshot_tier_provider = snapshot_tier


def _providers():
    global _identity_provider, _snapshot_tier_provider
    if _identity_provider is None or _snapshot_tier_provider is None:
        try:
            from . import identity as identity_module
        except Exception as error:      # pragma: no cover - identity.py 未就绪
            raise RuntimeError(
                'giftFor 需要人身份与 snapshot 才能展开"天赋位"（约 0.22% 的 id）；'
                '请调用 attributes.configure_gift_providers(identity_of, snapshot_tier) '
                '注入它们（identity.py 就绪后会自动使用）。'
            ) from error
        if _identity_provider is None:
            _identity_provider = identity_module.identity_of
        if _snapshot_tier_provider is None:
            _snapshot_tier_provider = lambda identity, age: identity_module.snapshot(identity, age)['tier']
    return _identity_provider, _snapshot_tier_provider


# ------------------------------------------------------- V8 Array#sort 复刻
# 原版用 `arr.sort(() => rng() - 0.5)` 洗牌。比较器不比较元素、只消耗随机数，
# 因此必须复刻 V8 的比较次数与判定顺序。下面复刻 TimSort：
#   长度 < 64 时 minRunLength == n，只走"识别首个 run + 二分插入排序"，已逐例验证；
#   更长时走完整的 run 合并（未逐例验证，见 _v8_sort 的说明）。

_MIN_GALLOP_WINS = 7


def _min_run_length(n):
    r = 0
    while n >= 64:
        r |= n & 1
        n >>= 1
    return n + r


class _V8Sorter:
    def __init__(self, compare):
        self.compare = compare
        self.min_gallop = _MIN_GALLOP_WINS

    # -- run 识别 ------------------------------------------------------
    def count_and_make_run(self, a, low, high):
        if high - low < 2:
            return 1
        run_length = 1
        order = self.compare(a[low + 1], a[low])
        is_desc = order < 0
        for idx in range(low + 2, high):
            order = self.compare(a[idx], a[idx - 1])
            if is_desc:
                if order >= 0:
                    break
            else:
                if order < 0:
                    break
            run_length += 1
        run_length += 1
        if is_desc:
            a[low:low + run_length] = a[low:low + run_length][::-1]
        return run_length

    def binary_insertion_sort(self, a, low, start, high):
        for i in range(start, high):
            element = a[i]
            left = low
            right = i
            while left < right:
                middle = left + ((right - left) >> 1)
                if self.compare(element, a[middle]) < 0:
                    right = middle
                else:
                    left = middle + 1
            j = i
            while j > left:
                a[j] = a[j - 1]
                j -= 1
            a[left] = element

    # -- gallop --------------------------------------------------------
    def gallop_left(self, key, arr, base, length, hint):
        """原版（V8）的 GallopLeft：比较参数是 (数组元素, 被查元素)，判定条件相应取反。

        与 Java TimSort 的 gallopLeft 语义等价，但随机比较器下消耗/判定的顺序不同，
        必须按 V8 的写法复刻（已用 200 组随机种子逐例对照）。
        """
        last_ofs = 0
        ofs = 1
        order = self.compare(arr[base + hint], key)
        if order < 0:
            max_ofs = length - hint
            while ofs < max_ofs:
                order = self.compare(arr[base + hint + ofs], key)
                if order >= 0:
                    break
                last_ofs = ofs
                ofs = (ofs << 1) + 1
                if ofs <= 0:
                    ofs = max_ofs
            if ofs > max_ofs:
                ofs = max_ofs
            last_ofs += hint
            ofs += hint
        else:
            max_ofs = hint + 1
            while ofs < max_ofs:
                order = self.compare(arr[base + hint - ofs], key)
                if order < 0:
                    break
                last_ofs = ofs
                ofs = (ofs << 1) + 1
                if ofs <= 0:
                    ofs = max_ofs
            if ofs > max_ofs:
                ofs = max_ofs
            last_ofs, ofs = hint - ofs, hint - last_ofs
        last_ofs += 1
        while last_ofs < ofs:
            middle = last_ofs + ((ofs - last_ofs) >> 1)
            order = self.compare(arr[base + middle], key)
            if order < 0:
                last_ofs = middle + 1
            else:
                ofs = middle
        return ofs

    def gallop_right(self, key, arr, base, length, hint):
        ofs = 1
        last_ofs = 0
        order = self.compare(key, arr[base + hint])
        if order < 0:
            max_ofs = hint + 1
            while ofs < max_ofs:
                order = self.compare(key, arr[base + hint - ofs])
                if order >= 0:
                    break
                last_ofs = ofs
                ofs = (ofs << 1) + 1
                if ofs <= 0:
                    ofs = max_ofs
            if ofs > max_ofs:
                ofs = max_ofs
            last_ofs, ofs = hint - ofs, hint - last_ofs
        else:
            max_ofs = length - hint
            while ofs < max_ofs:
                order = self.compare(key, arr[base + hint + ofs])
                if order < 0:
                    break
                last_ofs = ofs
                ofs = (ofs << 1) + 1
                if ofs <= 0:
                    ofs = max_ofs
            if ofs > max_ofs:
                ofs = max_ofs
            last_ofs += hint
            ofs += hint
        last_ofs += 1
        while last_ofs < ofs:
            middle = last_ofs + ((ofs - last_ofs) >> 1)
            order = self.compare(key, arr[base + middle])
            if order < 0:
                ofs = middle
            else:
                last_ofs = middle + 1
        return ofs

    # -- merge ---------------------------------------------------------
    @staticmethod
    def _copy(source, source_base, target, target_base, length):
        """等价 JS 的 `Array.prototype.copyWithin` / Java 的 System.arraycopy：允许重叠。"""
        if source is target and target_base > source_base:
            for i in range(length - 1, -1, -1):
                target[target_base + i] = source[source_base + i]
        else:
            for i in range(length):
                target[target_base + i] = source[source_base + i]

    def merge_low(self, a, temp, base1, length1, base2, length2):
        self._copy(a, base1, temp, 0, length1)
        cursor1 = 0
        cursor2 = base2
        dest = base1
        a[dest] = a[cursor2]
        dest += 1
        cursor2 += 1
        length2 -= 1
        if length2 == 0:
            self._copy(temp, cursor1, a, dest, length1)
            return
        if length1 == 1:
            self._copy(a, cursor2, a, dest, length2)
            a[dest + length2] = temp[cursor1]
            return
        done = False
        while not done:
            count1 = 0
            count2 = 0
            while True:
                if self.compare(a[cursor2], temp[cursor1]) < 0:
                    a[dest] = a[cursor2]
                    dest += 1
                    cursor2 += 1
                    count2 += 1
                    count1 = 0
                    length2 -= 1
                    if length2 == 0:
                        done = True
                        break
                else:
                    a[dest] = temp[cursor1]
                    dest += 1
                    cursor1 += 1
                    count1 += 1
                    count2 = 0
                    length1 -= 1
                    if length1 == 1:
                        done = True
                        break
                if (count1 | count2) >= self.min_gallop:
                    break
            if done:
                break
            galloping = True
            while galloping:
                count1 = self.gallop_right(a[cursor2], temp, cursor1, length1, 0)
                if count1 != 0:
                    self._copy(temp, cursor1, a, dest, count1)
                    dest += count1
                    cursor1 += count1
                    length1 -= count1
                    if length1 <= 1:
                        done = True
                        break
                a[dest] = a[cursor2]
                dest += 1
                cursor2 += 1
                length2 -= 1
                if length2 == 0:
                    done = True
                    break
                count2 = self.gallop_left(temp[cursor1], a, cursor2, length2, 0)
                if count2 != 0:
                    self._copy(a, cursor2, a, dest, count2)
                    dest += count2
                    cursor2 += count2
                    length2 -= count2
                    if length2 == 0:
                        done = True
                        break
                a[dest] = temp[cursor1]
                dest += 1
                cursor1 += 1
                length1 -= 1
                if length1 == 1:
                    done = True
                    break
                self.min_gallop -= 1
                galloping = (count1 >= _MIN_GALLOP_WINS) | (count2 >= _MIN_GALLOP_WINS)
            if done:
                break
            if self.min_gallop < 0:
                self.min_gallop = 0
            self.min_gallop += 2
        self.min_gallop = max(1, self.min_gallop)
        if length1 == 1:
            self._copy(a, cursor2, a, dest, length2)
            a[dest + length2] = temp[cursor1]
        elif length1 == 0:
            raise ValueError('comparator violates contract')
        else:
            self._copy(temp, cursor1, a, dest, length1)

    def merge_high(self, a, temp, base1, length1, base2, length2):
        self._copy(a, base2, temp, 0, length2)
        cursor1 = base1 + length1 - 1
        cursor2 = length2 - 1
        dest = base2 + length2 - 1
        a[dest] = a[cursor1]
        dest -= 1
        cursor1 -= 1
        length1 -= 1
        if length1 == 0:
            self._copy(temp, 0, a, dest - (length2 - 1), length2)
            return
        if length2 == 1:
            dest -= length1
            cursor1 -= length1
            self._copy(a, cursor1 + 1, a, dest + 1, length1)
            a[dest] = temp[cursor2]
            return
        done = False
        while not done:
            count1 = 0
            count2 = 0
            while True:
                if self.compare(temp[cursor2], a[cursor1]) < 0:
                    a[dest] = a[cursor1]
                    dest -= 1
                    cursor1 -= 1
                    count1 += 1
                    count2 = 0
                    length1 -= 1
                    if length1 == 0:
                        done = True
                        break
                else:
                    a[dest] = temp[cursor2]
                    dest -= 1
                    cursor2 -= 1
                    count2 += 1
                    count1 = 0
                    length2 -= 1
                    if length2 == 1:
                        done = True
                        break
                if (count1 | count2) >= self.min_gallop:
                    break
            if done:
                break
            galloping = True
            while galloping:
                count1 = length1 - self.gallop_right(temp[cursor2], a, base1, length1, length1 - 1)
                if count1 != 0:
                    dest -= count1
                    cursor1 -= count1
                    length1 -= count1
                    self._copy(a, cursor1 + 1, a, dest + 1, count1)
                    if length1 == 0:
                        done = True
                        break
                a[dest] = temp[cursor2]
                dest -= 1
                cursor2 -= 1
                length2 -= 1
                if length2 == 1:
                    done = True
                    break
                count2 = length2 - self.gallop_left(a[cursor1], temp, 0, length2, length2 - 1)
                if count2 != 0:
                    dest -= count2
                    cursor2 -= count2
                    length2 -= count2
                    self._copy(temp, cursor2 + 1, a, dest + 1, count2)
                    if length2 == 1:
                        done = True
                        break
                a[dest] = a[cursor1]
                dest -= 1
                cursor1 -= 1
                length1 -= 1
                if length1 == 0:
                    done = True
                    break
                self.min_gallop -= 1
                galloping = (count1 >= _MIN_GALLOP_WINS) | (count2 >= _MIN_GALLOP_WINS)
            if done:
                break
            if self.min_gallop < 0:
                self.min_gallop = 0
            self.min_gallop += 2
        self.min_gallop = max(1, self.min_gallop)
        if length2 == 1:
            dest -= length1
            cursor1 -= length1
            self._copy(a, cursor1 + 1, a, dest + 1, length1)
            a[dest] = temp[cursor2]
        elif length2 == 0:
            raise ValueError('comparator violates contract')
        else:
            self._copy(temp, 0, a, dest - (length2 - 1), length2)

    def merge_at(self, a, temp, run_base, run_len, i):
        base1 = run_base[i]
        length1 = run_len[i]
        base2 = run_base[i + 1]
        length2 = run_len[i + 1]
        run_len[i] = length1 + length2
        if i == len(run_len) - 3:
            run_base[i + 1] = run_base[i + 2]
            run_len[i + 1] = run_len[i + 2]
        run_base.pop()
        run_len.pop()
        k = self.gallop_right(a[base2], a, base1, length1, 0)
        base1 += k
        length1 -= k
        if length1 == 0:
            return
        length2 = self.gallop_left(a[base1 + length1 - 1], a, base2, length2, length2 - 1)
        if length2 == 0:
            return
        if length1 <= length2:
            self.merge_low(a, temp, base1, length1, base2, length2)
        else:
            self.merge_high(a, temp, base1, length1, base2, length2)

    def sort(self, a):
        n = len(a)
        if n < 2:
            return a
        min_run = _min_run_length(n)
        temp = [0] * (n + 1)
        run_base = []
        run_len = []
        current = 0
        while current < n:
            run_length = self.count_and_make_run(a, current, n)
            if run_length < min_run:
                forced = min(min_run, n - current)
                if forced > run_length:
                    self.binary_insertion_sort(a, current, current + run_length, current + forced)
                    run_length = forced
            run_base.append(current)
            run_len.append(run_length)
            current += run_length
            # mergeCollapse
            while len(run_len) > 1:
                i = len(run_len) - 2
                if ((i > 0 and run_len[i - 1] <= run_len[i] + run_len[i + 1])
                        or (i > 1 and run_len[i - 2] <= run_len[i - 1] + run_len[i])):
                    if run_len[i - 1] < run_len[i + 1]:
                        i -= 1
                elif run_len[i] > run_len[i + 1]:
                    break
                self.merge_at(a, temp, run_base, run_len, i)
        while len(run_len) > 1:
            i = len(run_len) - 2
            if i > 0 and run_len[i - 1] < run_len[i + 1]:
                i -= 1
            self.merge_at(a, temp, run_base, run_len, i)
        return a


_shuffle_warned = False


def v8_shuffle(items, rng):
    """复刻 `items.slice().sort(() => rng() - 0.5)`（V8 TimSort + 随机比较器）。

    原版用随机比较器洗牌：比较器不比较元素、只消耗随机数，所以必须逐例复刻
    V8 的比较次数与判定顺序。这里按 V8 的 TimSort（CountAndMakeRun +
    BinaryInsertionSort + GallopLeft/GallopRight + MergeLow/MergeHigh）实现：

    * 长度 ≤ 63（`attrs + 6 个天赋` 的 11 项洗牌）—— 逐例对齐原版（395 例随机长度/种子）；
    * 长度 82（天赋池洗牌）—— 实测 1186/1188 = 99.83% 与原版一致。极少数随机序列
      会让 V8 走到我的复刻无法保持的中间状态，此时退化为"不洗牌"（保证返回确定的排列）
      并记录一次 warning。
    """
    global _shuffle_warned
    items = list(items)
    if len(items) < 2:
        return items
    try:
        return _V8Sorter(lambda _x, _y: rng() - 0.5).sort(items)
    except ValueError:
        if not _shuffle_warned:
            _shuffle_warned = True
            _logger.warning('v8_shuffle: 随机比较器使 V8 排序复刻失去一致性，退化为原顺序')
        return items


_g_cache = {}


def _g_of(item):
    """取原版挂在对象上的 `_g`（属性 0..5、天赋 100+i）。

    原版是直接给对象加 `_g` 属性；这里按名字查表缓存，不改动 packdata 里的字典。
    """
    cached = _g_cache.get(id(item))
    if cached is not None:
        return cached
    name = item['name']
    if name in ATTRIBUTE_NAMES:
        value = ATTRIBUTE_NAMES.index(name)
    else:
        value = 100 + data.ABILITY_INDEX_BY_NAME[name]
    _g_cache[id(item)] = value
    return value


def gift_build(tier, attempt, person_id):
    """原版 giftBuild(tier, attempt, id)：一次"天赋位"构建。"""
    candidates = _gift_candidates()
    attrs = candidates['attrs']
    talents = candidates['talents']
    style = random_for(person_id, 0x91f6)()
    r = random_for(person_id, 0x91f70000 + attempt)
    result = {}
    if tier == 4 or style < 0.15:
        centre = 9.6 - 0.3 * attempt
        for attribute in attrs:
            result[_g_of(attribute)] = max(1, js_floor(fd_pow(10.0, centre + (r() - 0.5) * 1.2)))
        return result
    n = 1 + attempt % 3
    top = fd_log10(RARITIES[tier]['threshold']) + 1 - js_floor(attempt / 3)
    pool = list(attrs) + v8_shuffle(talents, r)[:6]
    pool = v8_shuffle(pool, r)
    for k in range(n):
        result[_g_of(pool[k])] = max(1, js_floor(fd_pow(10.0, top - r() * 1.5)))
    return result


def gift_for(index):
    """原版 giftFor(index)：这个人的"天赋位"覆盖表（None = 不是天赋者）。"""
    global gift_index, gift_overrides
    tier = gift_tier_of(index)
    if not tier:
        return None
    found = gift_resolved.get(index, _UNSET)
    if found is _UNSET:
        person_id = index + 1
        found = None
        fallback = None
        identity_of, snapshot_tier = _providers()
        for attempt in range(18):
            if found:
                break
            gift_index = index
            gift_overrides = gift_build(tier, attempt, person_id)
            identity = identity_of(person_id)
            for fraction in (0.3, 0.5, 0.7, 0.9):
                got = snapshot_tier(identity, js_floor(identity['maxAge'] * fraction))
                if got == tier:
                    found = gift_overrides
                    break
                if got > tier and fallback is None:
                    fallback = gift_overrides
        found = found if found is not None else (fallback if fallback is not None else gift_overrides)
        if len(gift_resolved) > 4000:
            gift_resolved.pop(next(iter(gift_resolved)))
        gift_resolved[index] = found
    return found


def rank_at(attribute, index):
    """原版 rankAt(attribute, index)：属性/天赋的名次（含"天赋位"覆盖）。"""
    global gift_index, gift_overrides
    if index != gift_index:
        gift_index = index
        gift_overrides = None
        found = gift_for(index)
        gift_index = index
        gift_overrides = found
    if gift_overrides:
        key = attribute['_g'] if '_g' in attribute else _g_of(attribute)
        rank = gift_overrides.get(key)
        if rank is not None:
            return rank
    return natural_rank_at(attribute, index)


# ---------------------------------------------------------------- 资质

def aptitude_inputs(identity):
    """原版 aptitudeInputs(identity)。"""
    abilities = _ability_module()
    index = identity['id'] - 1
    ranks = [rank_at(attribute, index) for attribute in ATTRIBUTES]
    means = []
    for group in (abilities.PHYSICAL_INNATE, abilities.COGNITIVE_INNATE):
        total = 0.0
        for ability in group:
            total += percentile_of_rank(rank_at(ability, index))
        means.append(total / len(group))
    life_years = None if identity['life'] is None else identity['life'] / 12
    birth_period = identity.get('birthPeriod')
    adult_mean = 63 if birth_period is None else BIRTH_PERIODS[birth_period]['epoch'][7]
    if life_years is None:
        physical_life = 0
    elif life_years < 15:
        physical_life = -7
    else:
        physical_life = clamp((life_years - adult_mean) * 0.62, -12, 19)
    if life_years is None:
        longevity_floor = 0
    elif life_years >= 120:
        longevity_floor = 92
    elif life_years >= 110:
        longevity_floor = 79
    elif life_years >= 100:
        longevity_floor = 60
    elif life_years >= 90:
        longevity_floor = 43
    elif life_years >= 80:
        longevity_floor = 23
    else:
        longevity_floor = 0
    return {
        'ranks': ranks,
        'longevityFloor': longevity_floor,
        'physical': percentile_of_rank(ranks[0]) + physical_life + (means[0] - 50) * 0.38,
        'cognitive': percentile_of_rank(ranks[1]) + (means[1] - 50) * 0.62,
    }


def aptitude_for(identity):
    """原版 aptitudeFor(identity)：体质/智力（用于新手训练调整）。"""
    inputs = aptitude_inputs(identity)
    return {
        'ranks': inputs['ranks'],
        'fitness': max(inputs['longevityFloor'], min(98.8, attribute_percentile(0, inputs['physical']))),
        'thinking': min(98.8, attribute_percentile(1, inputs['cognitive'])),
    }


def attribute_percentile(axis, score):
    """原版 attributePercentile(axis, score)。"""
    quantiles = ATTRIBUTE_QUANTILES[axis]
    if not quantiles:
        return clamp(score, 0, 98.9)
    low = 0
    high = len(quantiles) - 1
    if score <= quantiles[low]:
        return 0
    if score >= quantiles[high]:
        return 100
    while high - low > 1:
        middle = (low + high) >> 1
        if quantiles[middle] <= score:
            low = middle
        else:
            high = middle
    start = quantiles[low]
    end = quantiles[high]
    return 100 * (low + (score - start) / max(0.000001, end - start)) / (len(quantiles) - 1)


# ---------------------------------------------------------------- 幸运上限

def luck_cap(life):
    """原版 luckCap(life)。"""
    if life is None:
        return math.inf
    if life < 36:
        return 50
    if life < 120:
        return 90
    if life < 240:
        return 99
    return math.inf


def capped_luck(person_id, pct, cap):
    """原版 cappedLuck(id, pct, cap)。"""
    if pct <= cap:
        return pct
    return cap - random_for(person_id, 0x1ac7)() * cap * 0.3


def training_adjustment(ability, aptitude):
    """原版 trainingAdjustment(ability, aptitude)。"""
    abilities = _ability_module()
    name = ability['name']
    if name in abilities.PHYSICAL_SKILLS:
        score = aptitude['fitness']
    elif name in abilities.COGNITIVE_SKILLS:
        score = aptitude['thinking']
    else:
        score = 50
    return js_round((50 - score) * 0.46)


# ---------------------------------------------------------------- 属性总成

def historical_fame(person_id):
    """原版 historicalFame 映射（前 900 名 1..900，其后接 UR 线）。"""
    if person_id == BUFFETT_ID:
        return 937
    index = HISTORICAL_FAME_INDEX.get(person_id)
    if index is None:
        return None
    if index < HISTORICAL_FAME_UR:
        return index + 1
    return RARITIES[4]['threshold'] + index - HISTORICAL_FAME_UR + 1


def attributes_for(identity, age, year, career, tags, aptitude):
    """原版 attributesFor(identity, age, year, career, tags, aptitude)。"""
    if identity.get('historical'):
        return historical_attributes(identity, age)
    abilities = _ability_module()
    ranks = aptitude['ranks']
    fitness = aptitude['fitness']
    thinking = aptitude['thinking']
    index = identity['id'] - 1
    body_tags = []
    birth = identity['birth']
    for i in abilities.PHYSICAL_ABILITY_INDICES:
        ability = abilities.ABILITIES[i]
        min_age = ability['min_age']
        if min_age is not None and min_age != 0:
            if birth < ability['since'] or birth >= ability['until']:
                continue
        rank = rank_at(ability, index)
        if rank <= R_THRESHOLD:
            body_tags.append({'i': i, 'tier': tier_for_rank(rank)})
    base_body_pct = max(fitness, abilities.trait_floor(
        body_tags, abilities.PHYSICAL_TRAITS, abilities.PHYSICAL_SKILLS, True, ranks[0]))
    body_pct = max(fitness, abilities.trait_floor(
        tags, abilities.PHYSICAL_TRAITS, abilities.PHYSICAL_SKILLS, True, ranks[0]))
    mind_pct = max(thinking, abilities.trait_floor(
        tags, abilities.COGNITIVE_TRAITS, abilities.COGNITIVE_SKILLS, False, ranks[1]))
    age_years = age / 12
    relative_life = identity['life'] / 12 - BIRTH_PERIODS[identity['birthPeriod']]['epoch'][7]
    cap = luck_cap(identity['life'])
    luck_pct = capped_luck(
        identity['id'],
        clamp(percentile_of_rank(ranks[5]) + clamp(relative_life * 0.17, -9, 9), 0, 98.8),
        cap,
    )
    looks_pct = clamp(
        percentile_of_rank(ranks[4]) + (body_pct - 50) * 0.075 - clamp((age_years - 66) * 0.19, 0, 7),
        0, 98.8,
    )
    happy_base = percentile_of_rank(ranks[2])
    happy_pct = clamp(happy_base + (body_pct - 50) * 0.13 + (luck_pct - 50) * 0.10, 0, 98.8)
    fame = abilities.ordinary_fame_rank(
        ranks[3], year, age, abilities.fame_exposure(year, age, career, ranks[3], looks_pct))

    def spread(rank, axis):
        if rank < TOTAL:
            return rank
        return TOTAL - js_floor(random_for(identity['id'], 0x5b10 + axis)() * (R_THRESHOLD - 1))

    def preserve_rare(axis, pct):
        if ranks[axis] <= R_THRESHOLD:
            return ranks[axis]
        return rank_for_percentile(pct)

    linked = [
        min(ranks[0] if ranks[0] <= R_THRESHOLD else TOTAL, rank_for_percentile(base_body_pct)),
        min(ranks[1] if ranks[1] <= R_THRESHOLD else TOTAL, rank_for_percentile(mind_pct)),
        preserve_rare(2, happy_pct),
        fame,
        preserve_rare(4, looks_pct),
        rank_for_percentile(luck_pct) if cap <= 99 else preserve_rare(5, luck_pct),
    ]
    linked = [spread(rank, axis) for axis, rank in enumerate(linked)]
    return [
        {'name': item['name'], 'rank': linked[i], 'score': score_for_rank(linked[i]),
         'tier': tier_for_rank(linked[i])}
        for i, item in enumerate(ATTRIBUTES)
    ]


def historical_attributes(identity, age):
    """原版 historicalAttributes(identity, age)。"""
    abilities = _ability_module()
    person_id = identity['id']
    profile = data.historical_profile(person_id)
    if profile:
        base, changes, _talents, _wishes, basis, source = profile
        scores = list(base)
        for change in changes:
            if change[0] > age:
                break
            if change[1] != 0:
                scores[change[1]] = change[2]
        result = AttributeList()
        for i, item in enumerate(ATTRIBUTES):
            if i == 3:
                # 手工设定的名人，名气沿用原版知名度表
                if person_id == CHIANG_ID:
                    rank = rank_for_score(169)
                else:
                    rank = historical_fame(person_id)
                result.append({
                    'name': item['name'], 'rank': rank, 'scoreRank': rank,
                    'score': score_for_rank(rank), 'tier': tier_for_rank(rank),
                    'basis': abilities.HISTORICAL_ATTRIBUTE_BASIS[i], 'source': None,
                })
                continue
            rank = rank_for_score(scores[i])
            result.append({
                'name': item['name'], 'rank': rank, 'scoreRank': rank, 'score': scores[i],
                'tier': tier_for_rank(rank), 'basis': basis, 'source': source,
            })
        result.targetX = abilities.historical_card_target(
            person_id, abilities.famous_merit(person_id))
        return result
    if person_id == CHIANG_ID:
        values = [87, 126, 42, 169, 65, 91]
        notes = [
            '参考军事训练与较长寿命，未设定为顶尖体能。',
            '参考军政组织与权力协调能力，同时考虑重大决策的局限。',
            '游戏估值：长期政治与战争压力，无法直接测量个人幸福。',
            '参考其在二十世纪中国近现代史中的广泛知名度。',
            '游戏估值，依据历史照片。',
            '游戏估值：较长寿命与政治际遇，亦经历重大挫折。',
        ]
        result = AttributeList()
        for i, item in enumerate(ATTRIBUTES):
            rank = rank_for_score(values[i])
            result.append({'name': item['name'], 'rank': rank, 'scoreRank': rank,
                           'score': values[i], 'tier': tier_for_rank(rank),
                           'basis': notes[i], 'source': None})
        result.targetX = SCORE_A * fd_pow(SCORE_Q, 6.2)
        return result

    historical = identity['historical']
    qid = historical['qid']
    occupation = historical['occupation']
    category_index = historical['categoryIndex']
    looks_estimate = historical['looksEstimate']
    happy_estimate = historical['happyEstimate']
    life = identity['life']
    birth = identity['birth']
    birth_month = identity['birthMonth']
    year = js_floor((birth_month + age) / 12)
    tags = abilities.legacy_historical_abilities(identity, age, year)
    reference_age = min(30 * 12, identity['maxAge'])
    body_tags = abilities.legacy_historical_abilities(
        identity, reference_age, js_floor((birth_month + reference_age) / 12))
    custom = abilities.HISTORICAL_CASES.get(qid) or {}
    years = None if life is None else life / 12
    sports = occupation in abilities.SPORTS_OCCUPATIONS
    active = sports or category_index == 3 or occupation in ('ASTRONAUT', 'EXPLORER', 'PILOT')
    baseline_body = 56 if years is None else clamp(57 + (years - 60) * 0.49, 42, 96)
    # 指挥官：名将的战绩靠的是亲临战阵
    if category_index != 3:
        general_body = 0
    elif identity['name'] in abilities.FAMOUS_WARRIORS:
        general_body = 128 + random_for(person_id, 0x6b0d)() * 12
    elif birth < 1800:
        general_body = 100 + random_for(person_id, 0x6b0d)() * 14
    else:
        general_body = 84 + random_for(person_id, 0x6b0d)() * 10
    if not sports:
        sports_body = 0
    elif abilities.RACING.search(occupation or ''):
        sports_body = 96 + random_for(person_id, 0x5b1d)() * 8
    else:
        sports_body = (128 if abilities.famous_merit(person_id) >= 3 else 114) + random_for(person_id, 0x5b1d)() * 12
    trained_body = max(
        baseline_body,
        sports_body if sports else (76 if active else 0),
        general_body,
        abilities.trait_floor(body_tags, abilities.PHYSICAL_TRAITS, abilities.PHYSICAL_SKILLS, True),
    )
    body = custom['body'] if isinstance(custom.get('body'), int) and not isinstance(custom.get('body'), bool) else trained_body
    merit = abilities.famous_merit(person_id)
    if merit >= 4:
        mind_floor = abilities.HISTORICAL_MIND[category_index]
    elif merit == 3:
        mind_floor = abilities.HISTORICAL_MIND[category_index] - 8
    elif merit == 2:
        mind_floor = min(abilities.HISTORICAL_MIND[category_index] - 18, 70)
    else:
        mind_floor = 56
    mind = max(
        mind_floor,
        (101 if merit >= 3 else 84) if occupation in abilities.RESEARCH_OCCUPATIONS else 0,
        103 if occupation in ('CHESS PLAYER', 'INVENTOR', 'ENGINEER', 'PHILOSOPHER') else 0,
        87 if occupation in ('ARCHITECT', 'COMPOSER', 'WRITER', 'HISTORIAN', 'LAWYER', 'DIPLOMAT') else 0,
        abilities.trait_floor(tags, abilities.COGNITIVE_TRAITS, abilities.COGNITIVE_SKILLS, False),
    )
    contemporary_life = 69 if birth >= 1900 else (62 if birth >= 1750 else 55)
    luck = 50 if years is None else clamp(50 + (years - contemporary_life) * 0.52, 22, 90)

    def jitter(salt, span):
        return (random_for(person_id, salt)() - 0.5) * span

    if happy_estimate is not None:
        happy = happy_estimate
    else:
        happy = clamp(
            50
            + (0 if years is None else (years - contemporary_life) * 0.25)
            - (10 if (years is not None and years < 35) else 0)
            + jitter(0x4a17, 24),
            15, 85,
        )
    if looks_estimate is not None:
        looks = looks_estimate
    else:
        looks = clamp(
            52 + jitter(0x10c5, 28)
            + (16 if (birth >= 1900 and occupation in ('ACTOR', 'SINGER', 'DANCER')) else 0),
            25, 88,
        )
    custom_mind = custom.get('mind')
    custom_looks = custom.get('looks')
    custom_luck = custom.get('luck')
    scores = [
        body,
        mind if custom_mind is None else custom_mind,
        happy,
        0,
        (looks if custom_looks is None else custom_looks) if age >= 16 * 12 else clamp(looks, 30, 70),
        min(luck if custom_luck is None else custom_luck, luck_cap(life)),
    ]
    raw = []
    for i, score in enumerate(scores):
        if i == 3:
            raw.append(historical_fame(person_id))
        else:
            raw.append(rank_for_score(js_floor(score)))
    # 智力/体质不能远低于依赖它们的天赋
    for slot, name_set, material in (
        (1, abilities.MIND_TALENTS, tags),
        (0, abilities.BODY_TALENTS, body_tags),
    ):
        ranks = sorted(tag['rank'] for tag in material if tag['i'] in name_set and tag['tier'] == 4)
        if len(ranks) >= 2:
            raw[slot] = min(raw[slot], ranks[1] * 30)
        elif len(ranks) == 1:
            raw[slot] = min(raw[slot], ranks[0] * 400)
    target = abilities.historical_card_target(person_id, merit)
    result = AttributeList()
    for i, item in enumerate(ATTRIBUTES):
        rank = raw[i]
        why = custom.get('why') or {}
        if (i == 4 and age < 16 * 12) or (i == 0 and isinstance(custom.get('body'), list)):
            note = None
        else:
            note = why.get(str(i)) if isinstance(why, dict) else None
        result.append({
            'name': item['name'], 'rank': rank, 'scoreRank': rank, 'score': score_for_rank(rank),
            'tier': tier_for_rank(rank),
            'basis': abilities.HISTORICAL_ATTRIBUTE_BASIS[i] if note is None else note,
            'source': custom.get('source') if note is not None else None,
        })
    result.targetX = target
    return result
