"""等级系统（`game/level.py`）的黄金基准测试。

黄金值来自原版引擎（`dev/tools/misc_ref.mjs` 导出 `levelWeights` /
`originalLevelWeights` / `gainExp`），重新生成：

    cd /home/dsh/100cards && python3 dev/tools/gift_check.py --emit level

**浮点一位都不许差**：`LEVEL_WEIGHTS_B64` 是 200 个等级 × 5 档权重的原始 IEEE-754
bit（`struct.pack('<5d')` 依次拼接再 base64），测试直接按位比较，相对误差恒为 0。
这正是为什么 `level.py` 里搬了一份 V8 的 `pow`/`exp`/`expm1`：本机 glibc 的
`pow` 是正确舍入的，而浏览器用的是 fdlibm 版本，两者会差 1~2 ULP。
"""

from __future__ import annotations

import base64
import os
import struct
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ELAINABOT = os.path.dirname(_HERE)
_REPO = os.path.dirname(_ELAINABOT)
if _ELAINABOT not in sys.path:
    sys.path.insert(0, _ELAINABOT)

from plugins.bcards100.game import data, level  # noqa: E402

import json  # noqa: E402  （只给可选的 Node 对照用）

LEVEL_WEIGHTS_B64 = (
    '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'
    'jGMLSCxiRz8='
)
APPLY_EXP_CASES = [
    (207, 6, [3, 0, 0, 0, 0], 209, 0, [], 2),
    (103, 9, [2], 104, 4, [2, 2, 2, 2], 1),
    (92, 3, [0, 2, 0, 0, 0, 2, 0, 0, 0, 1], 94, 2, [1, 1], 2),
    (128, 2, [0, 0, 1, 3, 0], 129, 7, [3, 3, 3, 3, 3, 3, 0], 1),
    (390, 1, [0, 0, 2, 0, 0], 391, 0, [], 1),
    (129, 6, [0, 1, 0, 1, 1, 2, 1, 0, 0, 0], 131, 4, [1, 0, 0, 0], 2),
    (272, 8, [0, 1, 1, 0, 0], 273, 5, [1, 1, 1, 0, 0], 1),
    (46, 9, [1, 0, 0, 0, 0], 47, 5, [1, 0, 0, 0, 0], 1),
    (251, 3, [0, 0, 0, 0, 0, 0, 0, 0, 0, 1], 252, 4, [0, 0, 1, 1], 1),
    (216, 9, [1, 0, 0, 0, 0], 217, 5, [1, 0, 0, 0, 0], 1),
    (302, 3, [2, 0, 0], 303, 0, [], 1),
    (192, 6, [0], 192, 7, [0], 0),
    (350, 3, [0, 0, 0], 350, 6, [0, 0, 0], 0),
    (78, 7, [0, 1, 2, 0, 0], 79, 7, [2, 2, 2, 2, 2, 0, 0], 1),
    (339, 2, [1, 0, 0, 0, 0], 339, 8, [1, 1, 0, 0, 0, 0], 0),
    (291, 5, [0, 3, 0, 0, 1], 293, 0, [], 2),
    (43, 8, [1], 44, 0, [], 1),
    (347, 1, [1], 347, 3, [1, 1], 0),
    (241, 5, [1, 1, 2], 242, 4, [2, 2, 2, 2], 1),
    (207, 0, [1, 0, 1, 0, 0, 0, 0, 0, 0, 0], 208, 2, [0, 0], 1),
    (138, 8, [1], 139, 0, [], 1),
    (4, 6, [1, 0, 0], 5, 0, [], 1),
    (105, 5, [1, 0, 0, 0, 0], 106, 1, [0], 1),
    (274, 1, [1, 0, 0, 1, 1, 0, 1, 3, 0, 1], 276, 5, [3, 3, 0, 1, 1], 2),
    (237, 8, [0, 0, 1], 238, 2, [1, 1], 1),
    (102, 9, [1, 0, 0], 103, 3, [1, 0, 0], 1),
    (237, 0, [1, 0, 0, 0, 1], 237, 7, [1, 1, 0, 0, 0, 1, 1], 0),
    (184, 2, [0, 0, 0, 0, 0], 184, 7, [0, 0, 0, 0, 0], 0),
    (111, 2, [1, 0, 0, 0, 0], 111, 8, [1, 1, 0, 0, 0, 0], 0),
    (383, 7, [0], 383, 8, [0], 0),
    (305, 2, [1, 0, 2, 0, 0, 2, 4, 1, 0, 1], 312, 2, [1, 1], 7),
    (258, 2, [2], 258, 7, [2, 2, 2, 2, 2], 0),
    (19, 1, [0, 0, 0], 19, 4, [0, 0, 0], 0),
    (12, 2, [0], 12, 3, [0], 0),
    (243, 6, [1, 0, 0, 0, 0], 244, 2, [0, 0], 1),
    (42, 6, [0], 42, 7, [0], 0),
    (324, 1, [1, 0, 0, 1, 2], 325, 2, [2, 2], 1),
    (74, 4, [0], 74, 5, [0], 0),
    (317, 0, [1, 2, 0, 0, 2], 318, 4, [2, 2, 2, 2], 1),
    (196, 5, [0, 0, 1, 0, 0], 197, 1, [0], 1),
    (70, 8, [0], 70, 9, [0], 0),
    (208, 3, [0, 0, 0, 2, 0], 209, 2, [2, 0], 1),
    (29, 3, [0, 0, 0], 29, 6, [0, 0, 0], 0),
    (227, 4, [0, 1, 0, 1, 0], 228, 1, [0], 1),
    (280, 6, [3, 2, 0, 0, 1, 0, 0, 2, 1, 1], 283, 6, [2, 2, 1, 1, 1, 1], 3),
    (392, 2, [0], 392, 3, [0], 0),
    (182, 7, [3, 2, 1, 1, 0, 0, 0, 0, 0, 1], 185, 3, [0, 1, 1], 3),
    (29, 2, [0, 0, 0, 0, 0], 29, 7, [0, 0, 0, 0, 0], 0),
    (379, 9, [0, 1, 0], 380, 3, [1, 1, 0], 1),
    (399, 2, [0, 0, 1, 1, 0, 0, 1, 2, 1, 0], 401, 0, [], 2),
    (312, 6, [0, 0, 1], 313, 0, [], 1),
    (64, 1, [0, 2, 0, 1, 0], 65, 1, [0], 1),
    (61, 2, [0], 61, 3, [0], 0),
    (152, 2, [3, 0, 1, 0, 0, 0, 0, 0, 2, 1], 154, 7, [2, 2, 2, 2, 2, 1, 1], 2),
    (91, 6, [0], 91, 7, [0], 0),
    (75, 3, [1, 0, 2], 76, 1, [2], 1),
    (288, 5, [1, 0, 3, 0, 0], 290, 0, [], 2),
    (395, 7, [0, 0, 0, 0, 2], 396, 6, [0, 2, 2, 2, 2, 2], 1),
    (120, 4, [1, 0, 0, 0, 0], 121, 0, [], 1),
    (61, 5, [0], 61, 6, [0], 0),
    (96, 1, [1, 0, 2, 0, 0], 97, 1, [0], 1),
    (257, 4, [2, 1, 4], 263, 1, [4], 6),
    (6, 9, [0, 0, 0], 7, 2, [0, 0], 1),
    (25, 5, [0], 25, 6, [0], 0),
    (111, 6, [0, 0, 0, 0, 0], 112, 1, [0], 1),
    (205, 5, [0, 0, 1, 0, 0], 206, 1, [0], 1),
    (205, 6, [0], 205, 7, [0], 0),
    (213, 5, [1, 1, 0], 214, 0, [], 1),
    (274, 1, [3], 275, 1, [3], 1),
    (93, 0, [1], 93, 2, [1, 1], 0),
    (191, 6, [0], 191, 7, [0], 0),
    (395, 7, [0, 0, 2, 1, 0, 0, 2, 2, 0, 0], 398, 0, [], 3),
    (118, 4, [0], 118, 5, [0], 0),
    (336, 3, [2, 0, 0], 337, 0, [], 1),
    (335, 4, [1, 0, 0, 0, 1], 336, 1, [1], 1),
    (55, 5, [2, 0, 0, 0, 0, 2, 0, 0, 4, 0], 62, 2, [4, 0], 7),
    (112, 3, [0], 112, 4, [0], 0),
    (197, 4, [0], 197, 5, [0], 0),
    (225, 1, [1, 1, 0], 225, 6, [1, 1, 1, 1, 0], 0),
    (225, 6, [0], 225, 7, [0], 0),
    (132, 1, [1], 132, 3, [1, 1], 0),
    (258, 4, [0], 258, 5, [0], 0),
    (351, 5, [0, 2, 1, 0, 0], 352, 5, [2, 1, 1, 0, 0], 1),
    (245, 8, [0, 0, 0, 1, 0, 0, 2, 0, 1, 1], 247, 5, [0, 1, 1, 1, 1], 2),
    (66, 4, [0, 1, 1, 0, 1, 1, 0, 0, 1, 0], 67, 9, [1, 1, 1, 1, 0, 0, 1, 1, 0], 1),
    (221, 4, [0], 221, 5, [0], 0),
    (210, 9, [0], 211, 0, [], 1),
    (82, 4, [0, 0, 1, 0, 0], 83, 0, [], 1),
    (195, 9, [1], 196, 1, [1], 1),
    (317, 7, [0, 1, 0, 1, 2], 318, 8, [0, 1, 1, 2, 2, 2, 2, 2], 1),
    (100, 6, [3, 2, 0, 0, 1, 0, 1, 0, 0, 0], 103, 1, [0], 3),
    (173, 3, [0, 0, 1, 0, 1], 174, 0, [], 1),
    (177, 0, [1], 177, 2, [1, 1], 0),
    (342, 5, [0, 0, 0, 0, 0], 343, 0, [], 1),
    (356, 4, [0, 1, 0, 2, 1], 357, 5, [2, 2, 2, 1, 1], 1),
    (99, 2, [0, 0, 0, 2, 0, 2, 0, 0, 3, 0], 101, 9, [3, 3, 3, 3, 3, 3, 3, 3, 0], 2),
    (328, 4, [2, 1, 0, 0, 1], 329, 5, [1, 0, 0, 1, 1], 1),
    (337, 6, [0, 0, 1, 0, 0, 2, 0, 0, 0, 0], 339, 1, [0], 2),
    (381, 3, [1], 381, 5, [1, 1], 0),
    (210, 5, [0, 0, 1, 1, 0, 3, 0, 0, 0, 0], 212, 6, [3, 3, 0, 0, 0, 0], 2),
    (337, 6, [0, 0, 0], 337, 9, [0, 0, 0], 0),
    (2, 1, [1], 2, 3, [1, 1], 0),
    (257, 8, [0, 3, 1, 0, 0, 1, 1, 0, 0, 2], 260, 4, [2, 2, 2, 2], 3),
    (104, 0, [0, 3, 0, 0, 0], 105, 4, [3, 0, 0, 0], 1),
    (268, 4, [1], 268, 6, [1, 1], 0),
    (345, 2, [0, 0, 2, 1, 3], 347, 1, [3], 2),
    (262, 7, [0], 262, 8, [0], 0),
    (106, 4, [0, 0, 2, 0, 1], 107, 4, [2, 0, 1, 1], 1),
    (384, 6, [0, 0, 1, 1, 1], 385, 4, [1, 1, 1, 1], 1),
    (240, 8, [0], 240, 9, [0], 0),
    (272, 9, [1, 0, 1, 2, 0], 274, 0, [], 2),
    (394, 9, [0], 395, 0, [], 1),
    (394, 4, [4, 0, 0, 0, 0], 399, 8, [4, 4, 4, 4, 0, 0, 0, 0], 5),
    (103, 0, [0, 3, 0, 0, 2], 104, 8, [3, 0, 0, 2, 2, 2, 2, 2], 1),
    (54, 4, [1], 54, 6, [1, 1], 0),
    (39, 9, [0], 40, 0, [], 1),
    (17, 0, [0, 0, 0], 17, 3, [0, 0, 0], 0),
    (214, 4, [3, 1, 1, 0, 0], 216, 0, [], 2),
    (190, 8, [0], 190, 9, [0], 0),
    (321, 9, [2], 322, 4, [2, 2, 2, 2], 1),
    (295, 4, [1], 295, 6, [1, 1], 0),
    (100, 1, [1], 100, 3, [1, 1], 0),
    (203, 6, [0, 0, 0, 0, 0], 204, 1, [0], 1),
    (89, 4, [0, 0, 1], 89, 8, [0, 0, 1, 1], 0),
    (236, 5, [2], 237, 0, [], 1),
    (66, 2, [0], 66, 3, [0], 0),
    (229, 6, [1], 229, 8, [1, 1], 0),
    (215, 8, [2], 216, 3, [2, 2, 2], 1),
    (367, 2, [1], 367, 4, [1, 1], 0),
    (185, 4, [0, 2, 1, 2, 0], 186, 8, [1, 1, 2, 2, 2, 2, 2, 0], 1),
    (107, 4, [1, 0, 0], 107, 8, [1, 1, 0, 0], 0),
    (238, 9, [0], 239, 0, [], 1),
    (359, 6, [0, 1, 0, 0, 0], 360, 2, [0, 0], 1),
    (95, 7, [0], 95, 8, [0], 0),
    (294, 7, [0, 0, 1, 0, 1], 295, 4, [1, 0, 1, 1], 1),
    (341, 2, [1], 341, 4, [1, 1], 0),
    (39, 8, [0, 0, 0, 0, 0, 0, 2, 0, 0, 0], 41, 2, [0, 0], 2),
    (123, 7, [0], 123, 8, [0], 0),
    (268, 0, [0, 0, 0], 268, 3, [0, 0, 0], 0),
    (59, 5, [3], 60, 5, [3, 3, 3, 3, 3], 1),
    (253, 1, [0, 2, 2, 0, 0], 254, 4, [2, 2, 0, 0], 1),
    (172, 0, [0, 0, 0], 172, 3, [0, 0, 0], 0),
    (292, 8, [0, 2, 1, 0, 4], 298, 7, [4, 4, 4, 4, 4, 4, 4], 6),
    (141, 0, [0, 1, 0, 1, 0], 141, 7, [0, 1, 1, 0, 1, 1, 0], 0),
    (299, 5, [0, 0, 1, 0, 0], 300, 1, [0], 1),
    (212, 4, [2, 0, 0], 213, 1, [0], 1),
    (85, 2, [1, 0, 2, 2, 0, 0, 1, 0, 0, 1], 87, 3, [0, 1, 1], 2),
    (302, 0, [0], 302, 1, [0], 0),
    (204, 0, [0, 1, 0, 0, 1], 204, 7, [0, 1, 1, 0, 0, 1, 1], 0),
    (25, 5, [0, 1, 1], 26, 0, [], 1),
    (262, 3, [0], 262, 4, [0], 0),
    (285, 4, [0], 285, 5, [0], 0),
    (82, 7, [0, 0, 2], 83, 4, [2, 2, 2, 2], 1),
    (30, 6, [0, 1, 1, 2, 0], 31, 7, [1, 2, 2, 2, 2, 2, 0], 1),
    (118, 3, [0, 0, 2], 119, 0, [], 1),
    (60, 7, [1, 0, 2, 0, 1, 2, 1, 1, 0, 0], 62, 9, [2, 2, 2, 1, 1, 1, 1, 0, 0], 2),
    (88, 4, [0], 88, 5, [0], 0),
    (142, 5, [0], 142, 6, [0], 0),
    (37, 8, [1], 38, 0, [], 1),
    (102, 8, [0], 102, 9, [0], 0),
    (89, 5, [0], 89, 6, [0], 0),
    (335, 8, [0, 0, 0, 0, 2, 1, 0, 0, 2, 2], 338, 1, [2], 3),
    (42, 1, [3, 1, 0, 0, 0], 43, 6, [3, 1, 1, 0, 0, 0], 1),
    (372, 2, [0], 372, 3, [0], 0),
    (71, 2, [2, 3, 1, 0, 0, 1, 1, 0, 0, 3], 74, 7, [3, 3, 3, 3, 3, 3, 3], 3),
    (280, 1, [0, 0, 0, 0, 0, 0, 0, 0, 0, 0], 281, 1, [0], 1),
    (17, 8, [0, 0, 0, 3, 1], 19, 3, [3, 1, 1], 2),
    (332, 6, [0, 3, 0], 333, 8, [3, 3, 3, 3, 3, 3, 3, 0], 1),
    (86, 5, [0], 86, 6, [0], 0),
    (368, 3, [2], 368, 8, [2, 2, 2, 2, 2], 0),
    (315, 9, [2, 0, 0], 316, 6, [2, 2, 2, 2, 0, 0], 1),
    (390, 9, [0, 0, 1], 391, 3, [0, 1, 1], 1),
    (83, 5, [2, 1, 3, 1, 0], 85, 5, [3, 3, 1, 1, 0], 2),
    (396, 0, [0], 396, 1, [0], 0),
    (176, 6, [1, 0, 2, 0, 0, 1, 1, 1, 1, 1], 178, 6, [1, 1, 1, 1, 1, 1], 2),
    (97, 4, [1], 97, 6, [1, 1], 0),
    (92, 1, [0, 0, 0, 0, 1], 92, 7, [0, 0, 0, 0, 1, 1], 0),
    (76, 7, [2, 1, 0], 77, 5, [2, 2, 1, 1, 0], 1),
    (330, 8, [1, 1, 0, 0, 1, 4, 0, 1, 1, 0], 337, 2, [1, 0], 7),
    (375, 0, [2, 1, 0, 0, 1], 376, 1, [1], 1),
    (119, 6, [1, 0, 0, 0, 0], 120, 2, [0, 0], 1),
    (350, 1, [0, 0, 1, 0, 0], 350, 7, [0, 0, 1, 1, 0, 0], 0),
    (121, 9, [0, 2, 1, 1, 1, 1, 1, 0, 1, 3], 124, 8, [3, 3, 3, 3, 3, 3, 3, 3], 3),
    (228, 9, [0, 1, 0, 2, 4], 234, 8, [4, 4, 4, 4, 4, 4, 4, 4], 6),
    (42, 2, [0, 0, 0, 1, 1], 42, 9, [0, 0, 0, 1, 1, 1, 1], 0),
    (86, 7, [3, 1, 1, 0, 3, 0, 2, 0, 0, 0], 90, 1, [0], 4),
    (192, 4, [0, 1, 2], 193, 2, [2, 2], 1),
    (161, 9, [1], 162, 1, [1], 1),
    (24, 9, [1, 1, 1, 0, 0, 3, 0, 2, 2, 0], 27, 9, [2, 2, 2, 2, 2, 2, 2, 2, 0], 3),
    (204, 0, [0, 1, 2, 0, 0, 2, 0, 2, 0, 3], 207, 2, [3, 3], 3),
    (154, 2, [0, 1, 0, 0, 0, 0, 2, 0, 0, 1], 155, 8, [2, 2, 2, 2, 0, 0, 1, 1], 1),
    (68, 0, [0, 0, 0, 0, 1], 68, 6, [0, 0, 0, 0, 1, 1], 0),
    (147, 8, [1], 148, 0, [], 1),
    (152, 4, [2, 0, 1, 0, 0], 153, 4, [1, 1, 0, 0], 1),
    (64, 7, [0], 64, 8, [0], 0),
    (219, 1, [0, 1, 0, 0, 0], 219, 7, [0, 1, 1, 0, 0, 0], 0),
    (21, 5, [0, 2, 1, 0, 1, 1, 0, 0, 0, 1], 23, 3, [0, 1, 1], 2),
    (84, 9, [0, 1, 1, 0, 0], 85, 6, [1, 1, 1, 1, 0, 0], 1),
    (350, 5, [0, 0, 0], 350, 8, [0, 0, 0], 0),
    (172, 5, [1, 2, 2], 173, 7, [2, 2, 2, 2, 2, 2, 2], 1),
    (18, 6, [0, 1, 0, 1, 2], 19, 7, [1, 1, 2, 2, 2, 2, 2], 1),
    (139, 9, [2, 0, 0, 1, 0, 0, 1, 2, 0, 0], 141, 9, [1, 1, 2, 2, 2, 2, 2, 0, 0], 2),
    (117, 8, [0, 0, 1, 0, 0, 0, 0, 0, 1, 2], 119, 4, [2, 2, 2, 2], 2),
    (78, 0, [0, 2, 0], 78, 7, [0, 2, 2, 2, 2, 2, 0], 0),
    (392, 4, [2], 392, 9, [2, 2, 2, 2, 2], 0),
    (379, 6, [0], 379, 7, [0], 0),
    (215, 8, [1, 3, 0, 0, 1], 217, 4, [0, 0, 1, 1], 2),
    (367, 3, [1], 367, 5, [1, 1], 0),
    (90, 8, [0, 1, 0, 0, 2, 0, 0, 0, 1, 0], 92, 4, [0, 1, 1, 0], 2),
    (209, 0, [1, 1, 2, 2, 0], 210, 5, [2, 2, 2, 2, 0], 1),
    (109, 3, [0, 0, 0, 1, 2], 110, 3, [2, 2, 2], 1),
    (332, 4, [0, 0, 0, 0, 1], 333, 0, [], 1),
    (84, 9, [0, 2, 0, 1, 0, 1, 0, 3, 2, 0], 87, 8, [3, 3, 2, 2, 2, 2, 2, 0], 3),
    (49, 6, [0, 1, 0, 0, 0], 50, 2, [0, 0], 1),
    (3, 9, [1], 4, 1, [1], 1),
    (15, 3, [0, 0, 0, 0, 0], 15, 8, [0, 0, 0, 0, 0], 0),
    (68, 2, [1], 68, 4, [1, 1], 0),
    (323, 4, [3], 324, 4, [3, 3, 3, 3], 1),
    (32, 4, [0, 1, 0, 0, 0, 2, 0, 2, 0, 0], 34, 3, [2, 0, 0], 2),
    (94, 9, [1, 1, 0, 0, 0], 95, 6, [1, 1, 1, 0, 0, 0], 1),
    (392, 6, [0, 0, 0, 0, 0, 0, 0, 0, 0, 2], 394, 0, [], 2),
    (77, 0, [0, 0, 1], 77, 4, [0, 0, 1, 1], 0),
    (330, 0, [0], 330, 1, [0], 0),
    (258, 6, [1, 0, 0], 259, 0, [], 1),
    (229, 1, [0, 0, 1, 0, 0, 0, 2, 1, 0, 0], 230, 7, [2, 2, 2, 1, 1, 0, 0], 1),
    (85, 9, [0], 86, 0, [], 1),
    (120, 5, [0, 0, 1, 0, 1], 121, 2, [1, 1], 1),
    (223, 2, [0, 1, 1, 1, 3, 1, 0, 0, 0, 0], 225, 5, [1, 0, 0, 0, 0], 2),
    (245, 9, [0, 0, 1, 0, 0], 246, 5, [0, 1, 1, 0, 0], 1),
    (47, 5, [0], 47, 6, [0], 0),
    (258, 2, [1, 1, 0], 258, 7, [1, 1, 1, 1, 0], 0),
    (120, 9, [0], 121, 0, [], 1),
    (249, 3, [0, 0, 0, 2, 2], 250, 6, [2, 2, 2, 2, 2, 2], 1),
    (367, 1, [1, 0, 1], 367, 6, [1, 1, 0, 1, 1], 0),
    (224, 9, [0, 0, 1, 0, 0], 225, 5, [0, 1, 1, 0, 0], 1),
    (104, 2, [1, 1, 1, 1, 1, 0, 0, 2, 0, 2], 106, 5, [2, 2, 2, 2, 2], 2),
    (69, 7, [0], 69, 8, [0], 0),
    (378, 3, [0, 2, 1, 2, 1], 379, 8, [1, 2, 2, 2, 2, 2, 1, 1], 1),
    (89, 4, [1, 0, 0], 89, 8, [1, 1, 0, 0], 0),
    (86, 8, [1], 87, 0, [], 1),
    (345, 8, [0, 2, 2, 1, 0], 347, 2, [1, 0], 2),
    (279, 1, [0, 1, 0, 0, 2], 280, 1, [2], 1),
    (121, 3, [0], 121, 4, [0], 0),
    (269, 3, [0, 3, 1, 0, 0], 270, 8, [3, 3, 3, 3, 1, 1, 0, 0], 1),
    (352, 6, [0], 352, 7, [0], 0),
    (203, 8, [0], 203, 9, [0], 0),
    (288, 1, [1], 288, 3, [1, 1], 0),
    (124, 4, [3], 125, 4, [3, 3, 3, 3], 1),
    (166, 9, [0], 167, 0, [], 1),
    (172, 7, [1], 172, 9, [1, 1], 0),
    (97, 1, [0, 0, 1, 0, 0, 0, 2, 0, 0, 0], 98, 6, [2, 2, 2, 0, 0, 0], 1),
    (322, 0, [0, 1, 0, 1, 1], 322, 8, [0, 1, 1, 0, 1, 1, 1, 1], 0),
    (20, 6, [0, 1, 0, 2, 1], 21, 7, [2, 2, 2, 2, 2, 1, 1], 1),
    (32, 5, [0], 32, 6, [0], 0),
    (98, 0, [0], 98, 1, [0], 0),
    (340, 4, [1], 340, 6, [1, 1], 0),
    (95, 4, [0, 1, 0, 1, 0], 96, 1, [0], 1),
    (344, 4, [1], 344, 6, [1, 1], 0),
    (6, 9, [0, 1, 0], 7, 3, [1, 1, 0], 1),
    (272, 4, [0, 0, 0, 0, 0, 1, 0, 0, 1, 1], 273, 7, [1, 0, 0, 1, 1, 1, 1], 1),
    (101, 5, [1, 0, 1, 0, 0], 102, 2, [0, 0], 1),
    (59, 2, [0], 59, 3, [0], 0),
    (177, 6, [1, 0, 3], 178, 9, [3, 3, 3, 3, 3, 3, 3, 3, 3], 1),
    (73, 4, [1, 1, 2], 74, 3, [2, 2, 2], 1),
    (272, 4, [0], 272, 5, [0], 0),
    (102, 7, [0, 0, 2, 1, 0], 103, 7, [2, 2, 2, 2, 1, 1, 0], 1),
    (29, 0, [0], 29, 1, [0], 0),
    (182, 3, [0], 182, 4, [0], 0),
    (73, 9, [0], 74, 0, [], 1),
    (41, 6, [0, 0, 1], 42, 0, [], 1),
    (10, 5, [0, 0, 0, 0, 0], 11, 0, [], 1),
    (163, 6, [1], 163, 8, [1, 1], 0),
    (126, 8, [2], 127, 3, [2, 2, 2], 1),
    (79, 1, [3, 0, 0, 2, 0, 0, 1, 0, 0, 0], 81, 5, [1, 1, 0, 0, 0], 2),
    (12, 0, [0, 0, 0], 12, 3, [0, 0, 0], 0),
    (91, 3, [0, 0, 2, 1, 2], 92, 7, [1, 1, 2, 2, 2, 2, 2], 1),
    (114, 5, [1, 0, 0, 1, 3, 2, 1, 0, 0, 2], 117, 5, [2, 2, 2, 2, 2], 3),
    (318, 4, [1], 318, 6, [1, 1], 0),
    (390, 1, [0, 0, 0], 390, 4, [0, 0, 0], 0),
    (331, 0, [1], 331, 2, [1, 1], 0),
    (223, 1, [0, 0, 0, 1, 0, 0, 0, 1, 0, 0], 224, 3, [1, 0, 0], 1),
    (337, 6, [0, 0, 0, 0, 3], 339, 0, [], 2),
    (42, 5, [0], 42, 6, [0], 0),
    (255, 6, [0, 2, 0, 0, 0, 0, 0, 0, 0, 0], 257, 0, [], 2),
    (286, 6, [1, 0, 0, 2, 0], 287, 6, [2, 2, 2, 2, 2, 0], 1),
    (394, 8, [0], 394, 9, [0], 0),
    (331, 4, [1], 331, 6, [1, 1], 0),
    (168, 5, [0, 2, 1], 169, 3, [2, 1, 1], 1),
    (60, 4, [0, 2, 0, 2, 1], 61, 8, [0, 2, 2, 2, 2, 2, 1, 1], 1),
    (272, 3, [1, 3, 0, 1, 1], 274, 0, [], 2),
    (33, 0, [0, 3, 0], 34, 2, [3, 0], 1),
    (113, 4, [1, 0, 0], 113, 8, [1, 1, 0, 0], 0),
    (167, 9, [0], 168, 0, [], 1),
    (53, 4, [2], 53, 9, [2, 2, 2, 2, 2], 0),
    (158, 9, [0], 159, 0, [], 1),
    (320, 3, [0, 0, 0, 1, 0], 320, 9, [0, 0, 0, 1, 1, 0], 0),
    (109, 7, [0, 1, 2, 2, 1], 111, 2, [1, 1], 2),
    (341, 7, [0, 0, 0], 342, 0, [], 1),
    (268, 0, [1], 268, 2, [1, 1], 0),
    (309, 4, [0], 309, 5, [0], 0),
    (40, 6, [0], 40, 7, [0], 0),
    (63, 0, [0], 63, 1, [0], 0),
    (145, 7, [2, 1, 0, 1, 3], 147, 7, [3, 3, 3, 3, 3, 3, 3], 2),
    (392, 7, [0, 0, 1, 0, 0], 393, 3, [1, 0, 0], 1),
    (219, 5, [2, 0, 2, 0, 0], 220, 8, [0, 2, 2, 2, 2, 2, 0, 0], 1),
    (261, 3, [0, 1, 0, 1, 1], 262, 1, [1], 1),
    (310, 8, [1, 0, 2], 311, 6, [0, 2, 2, 2, 2, 2], 1),
    (55, 4, [2, 2, 1, 3, 2], 58, 1, [2], 3),
    (204, 3, [2, 1, 2, 0, 1], 205, 8, [2, 2, 2, 2, 2, 0, 1, 1], 1),
    (35, 9, [0, 0, 0, 3, 1], 37, 4, [3, 3, 1, 1], 2),
    (144, 7, [0, 0, 1, 0, 2, 3, 0, 0, 1, 1], 147, 3, [1, 1, 1], 3),
    (381, 7, [1], 381, 9, [1, 1], 0),
    (174, 9, [0, 1, 1, 0, 1], 175, 7, [1, 1, 1, 1, 0, 1, 1], 1),
    (44, 0, [0, 0, 0, 0, 1], 44, 6, [0, 0, 0, 0, 1, 1], 0),
    (25, 9, [1], 26, 1, [1], 1),
    (43, 2, [1], 43, 4, [1, 1], 0),
    (210, 3, [0], 210, 4, [0], 0),
    (217, 9, [0, 2, 0, 1, 0], 218, 9, [2, 2, 2, 2, 2, 0, 1, 1, 0], 1),
    (297, 0, [2, 1, 0, 0, 0], 298, 0, [], 1),
    (11, 1, [1, 0, 0], 11, 5, [1, 1, 0, 0], 0),
    (165, 3, [1, 1, 0, 1, 1], 166, 2, [1, 1], 1),
    (105, 1, [2], 105, 6, [2, 2, 2, 2, 2], 0),
    (7, 6, [0, 0, 1, 1, 1], 8, 4, [1, 1, 1, 1], 1),
    (147, 2, [0], 147, 3, [0], 0),
    (70, 4, [1, 0, 0, 1, 1, 0, 0, 0, 0, 1], 71, 8, [1, 1, 0, 0, 0, 0, 1, 1], 1),
    (91, 6, [0, 0, 0], 91, 9, [0, 0, 0], 0),
    (54, 4, [0, 0, 4, 0, 0], 59, 8, [4, 4, 4, 4, 4, 4, 0, 0], 5),
    (95, 6, [0, 0, 0, 0, 2], 96, 5, [2, 2, 2, 2, 2], 1),
    (198, 1, [0], 198, 2, [0], 0),
    (40, 4, [1], 40, 6, [1, 1], 0),
    (270, 4, [1, 0, 0, 0, 0, 0, 0, 0, 0, 1], 271, 6, [0, 0, 0, 0, 1, 1], 1),
    (129, 2, [2], 129, 7, [2, 2, 2, 2, 2], 0),
    (386, 4, [0, 0, 0, 0, 2], 387, 3, [2, 2, 2], 1),
    (373, 1, [2, 0, 1, 2, 1, 1, 0, 1, 0, 0], 375, 3, [1, 0, 0], 2),
    (18, 9, [0], 19, 0, [], 1),
    (36, 4, [0, 0, 0, 0, 0, 4, 0, 1, 0, 0], 42, 4, [1, 1, 0, 0], 6),
    (243, 6, [1, 1, 1, 0, 0, 0, 0, 0, 1, 1], 245, 1, [1], 2),
    (66, 4, [0, 1, 0, 1, 1], 67, 2, [1, 1], 1),
    (307, 7, [0], 307, 8, [0], 0),
    (112, 8, [0, 1, 0, 3, 0], 114, 3, [3, 3, 0], 2),
    (157, 7, [0, 0, 0], 158, 0, [], 1),
    (130, 8, [1, 1, 2], 131, 7, [1, 1, 2, 2, 2, 2, 2], 1),
    (130, 2, [2, 0, 0], 130, 9, [2, 2, 2, 2, 2, 0, 0], 0),
    (236, 4, [0], 236, 5, [0], 0),
    (77, 3, [0], 77, 4, [0], 0),
    (169, 8, [1, 1, 0, 2, 2], 171, 3, [2, 2, 2], 2),
    (66, 8, [0], 66, 9, [0], 0),
    (118, 9, [2], 119, 4, [2, 2, 2, 2], 1),
    (182, 9, [0, 1, 0, 1, 0, 0, 3, 0, 3, 0], 185, 9, [3, 3, 3, 3, 3, 3, 3, 3, 0], 3),
    (265, 1, [1, 0, 0, 1, 4], 270, 7, [4, 4, 4, 4, 4, 4, 4], 5),
    (117, 8, [0], 117, 9, [0], 0),
    (223, 2, [1, 2, 0], 224, 0, [], 1),
    (294, 0, [0, 0, 1, 1, 0, 0, 2, 0, 0, 2], 296, 0, [], 2),
    (173, 6, [0, 2, 0, 2, 0], 174, 9, [2, 2, 0, 2, 2, 2, 2, 2, 0], 1),
    (298, 1, [0, 0, 2], 298, 8, [0, 0, 2, 2, 2, 2, 2], 0),
    (6, 6, [0], 6, 7, [0], 0),
    (46, 6, [0], 46, 7, [0], 0),
    (235, 1, [1, 2, 0, 1, 0], 236, 2, [1, 0], 1),
    (43, 0, [1], 43, 2, [1, 1], 0),
    (100, 1, [0, 0, 1, 2, 0], 101, 1, [0], 1),
    (398, 3, [0], 398, 4, [0], 0),
    (153, 3, [0, 0, 0], 153, 6, [0, 0, 0], 0),
    (59, 2, [0, 0, 0], 59, 5, [0, 0, 0], 0),
    (375, 4, [0], 375, 5, [0], 0),
    (363, 4, [1, 0, 1, 0, 1], 364, 2, [1, 1], 1),
    (89, 8, [1], 90, 0, [], 1),
    (347, 3, [0, 0, 1], 347, 7, [0, 0, 1, 1], 0),
    (46, 9, [1], 47, 1, [1], 1),
    (58, 5, [3, 0, 3, 0, 0], 60, 8, [3, 3, 3, 3, 3, 3, 0, 0], 2),
    (13, 3, [0, 1, 0, 2, 1], 14, 4, [2, 2, 1, 1], 1),
    (153, 6, [0, 0, 1], 154, 0, [], 1),
    (172, 8, [1], 173, 0, [], 1),
    (22, 7, [0], 22, 8, [0], 0),
    (333, 4, [0, 0, 1, 2, 0], 334, 4, [2, 2, 2, 0], 1),
    (246, 8, [2, 0, 0, 0, 0], 247, 7, [2, 2, 2, 0, 0, 0, 0], 1),
    (316, 5, [0], 316, 6, [0], 0),
    (112, 5, [2, 1, 2, 1, 3], 114, 9, [3, 3, 3, 3, 3, 3, 3, 3, 3], 2),
    (67, 0, [0, 0, 3, 1, 0, 0, 0, 0, 1, 1], 69, 2, [1, 1], 2),
    (360, 5, [2], 361, 0, [], 1),
    (357, 8, [2], 358, 3, [2, 2, 2], 1),
    (345, 3, [0, 2, 0, 2, 2], 347, 0, [], 2),
    (107, 8, [0, 3, 0, 2, 0], 109, 6, [2, 2, 2, 2, 2, 0], 2),
    (310, 6, [0, 1, 0, 1, 0], 311, 3, [1, 1, 0], 1),
    (368, 7, [2, 0, 1], 369, 5, [2, 2, 0, 1, 1], 1),
    (84, 9, [2, 1, 0], 85, 7, [2, 2, 2, 2, 1, 1, 0], 1),
    (178, 8, [0], 178, 9, [0], 0),
    (91, 8, [1], 92, 0, [], 1),
    (274, 4, [2, 1, 3, 0, 1], 276, 4, [3, 0, 1, 1], 2),
    (11, 0, [0, 1, 1, 2, 1], 12, 2, [1, 1], 1),
    (311, 9, [0, 1, 1, 1, 0, 1, 0, 0, 1, 2], 313, 8, [0, 1, 1, 2, 2, 2, 2, 2], 2),
    (177, 2, [0], 177, 3, [0], 0),
    (66, 6, [0, 0, 0], 66, 9, [0, 0, 0], 0),
    (24, 1, [0], 24, 2, [0], 0),
    (274, 5, [1, 0, 1, 0, 0], 275, 2, [0, 0], 1),
    (345, 8, [0, 1, 1, 0, 0, 0, 0, 1, 2, 1], 347, 6, [2, 2, 2, 2, 1, 1], 2),
    (150, 5, [1], 150, 7, [1, 1], 0),
    (89, 8, [0], 89, 9, [0], 0),
    (169, 1, [2, 0, 1], 169, 9, [2, 2, 2, 2, 2, 0, 1, 1], 0),
    (373, 8, [1], 374, 0, [], 1),
    (152, 0, [0], 152, 1, [0], 0),
    (342, 5, [0, 0, 0], 342, 8, [0, 0, 0], 0),
    (217, 3, [0, 1, 0, 1, 0], 218, 0, [], 1),
    (326, 2, [0, 1, 0, 0, 1], 326, 9, [0, 1, 1, 0, 0, 1, 1], 0),
    (21, 2, [0, 0, 0, 1, 0, 0, 0, 1, 3, 1], 23, 4, [3, 3, 1, 1], 2),
    (322, 1, [0, 0, 0, 0, 2, 0, 0, 0, 1, 0], 323, 6, [0, 0, 0, 1, 1, 0], 1),
    (244, 6, [0, 0, 1, 0, 0, 1, 0, 0, 1, 0], 245, 9, [0, 0, 1, 1, 0, 0, 1, 1, 0], 1),
    (220, 8, [1, 3, 0, 0, 0, 0, 1, 0, 0, 1], 223, 0, [], 3),
    (279, 6, [1, 3, 0, 1, 1], 281, 3, [1, 1, 1], 2),
    (191, 9, [0], 192, 0, [], 1),
    (329, 6, [1, 3, 1, 0, 2], 331, 6, [0, 2, 2, 2, 2, 2], 2),
    (133, 1, [0], 133, 2, [0], 0),
    (105, 5, [1, 0, 0, 1, 1, 0, 0, 1, 1, 1], 107, 1, [1], 2),
    (69, 1, [1], 69, 3, [1, 1], 0),
    (135, 1, [0], 135, 2, [0], 0),
    (3, 5, [0, 1, 1, 0, 2], 4, 6, [0, 2, 2, 2, 2, 2], 1),
    (200, 5, [2, 1, 0, 1, 0], 201, 6, [1, 1, 0, 1, 1, 0], 1),
    (304, 3, [0, 1, 2], 305, 1, [2], 1),
    (304, 1, [0], 304, 2, [0], 0),
    (310, 4, [0, 0, 1, 0, 1], 311, 1, [1], 1),
    (142, 6, [2, 1, 2, 0, 1, 0, 0, 1, 2, 0], 145, 1, [0], 3),
    (67, 2, [0, 0, 0, 0, 0], 67, 7, [0, 0, 0, 0, 0], 0),
    (342, 2, [0, 0, 1, 0, 0], 342, 8, [0, 0, 1, 1, 0, 0], 0),
    (148, 0, [0, 1, 2, 0, 1], 149, 1, [1], 1),
    (281, 8, [0], 281, 9, [0], 0),
    (274, 4, [0, 2, 0, 2, 0], 275, 7, [0, 2, 2, 2, 2, 2, 0], 1),
    (73, 3, [1, 0, 3], 74, 6, [3, 3, 3, 3, 3, 3], 1),
    (211, 8, [1, 0, 0, 0, 0, 0, 0, 0, 1, 1], 213, 1, [1], 2),
    (283, 2, [0, 0, 0, 0, 0, 0, 1, 2, 0, 4], 289, 6, [4, 4, 4, 4, 4, 4], 6),
    (136, 4, [0], 136, 5, [0], 0),
    (223, 6, [1], 223, 8, [1, 1], 0),
    (48, 5, [0, 2, 0, 0, 1, 1, 3, 0, 2, 0], 51, 4, [2, 2, 2, 0], 3),
    (16, 7, [1, 1, 0, 1, 0], 17, 5, [1, 0, 1, 1, 0], 1),
    (117, 7, [1], 117, 9, [1, 1], 0),
    (334, 1, [1], 334, 3, [1, 1], 0),
    (256, 4, [1], 256, 6, [1, 1], 0),
    (124, 8, [0, 0, 3, 2, 0, 3, 0, 0, 0, 0], 128, 0, [], 4),
    (20, 2, [3], 21, 2, [3, 3], 1),
    (233, 1, [0, 1, 1, 0, 0, 1, 1, 1, 0, 0], 234, 6, [1, 1, 1, 1, 0, 0], 1),
    (182, 8, [1, 0, 0], 183, 2, [0, 0], 1),
    (67, 5, [0], 67, 6, [0], 0),
    (398, 8, [0, 0, 0, 1, 1], 399, 5, [0, 1, 1, 1, 1], 1),
    (21, 1, [0, 1, 0, 0, 1], 21, 8, [0, 1, 1, 0, 0, 1, 1], 0),
    (8, 3, [2, 0, 0, 3, 0], 10, 1, [0], 2),
    (371, 0, [0], 371, 1, [0], 0),
    (231, 3, [1, 0, 0, 1, 1, 1, 3, 0, 0, 0], 233, 6, [3, 3, 3, 0, 0, 0], 2),
    (330, 8, [1, 1, 0], 331, 3, [1, 1, 0], 1),
    (391, 7, [0, 1, 0], 392, 1, [0], 1),
    (255, 0, [0, 0, 0, 1, 3], 256, 5, [3, 3, 3, 3, 3], 1),
    (111, 0, [3, 1, 1, 0, 0, 4, 0, 2, 0, 1], 118, 5, [2, 2, 0, 1, 1], 7),
    (311, 3, [0, 0, 1], 311, 7, [0, 0, 1, 1], 0),
    (80, 6, [1, 2, 0, 1, 1, 0, 0, 0, 0, 0], 82, 3, [0, 0, 0], 2),
    (95, 2, [3], 96, 2, [3, 3], 1),
    (282, 7, [1, 0, 0, 1, 1], 283, 5, [0, 1, 1, 1, 1], 1),
    (148, 9, [1, 3, 2, 0, 0], 150, 8, [3, 2, 2, 2, 2, 2, 0, 0], 2),
    (11, 0, [1], 11, 2, [1, 1], 0),
    (155, 0, [0, 0, 0, 0, 1], 155, 6, [0, 0, 0, 0, 1, 1], 0),
    (321, 0, [0, 1, 1, 1, 2, 0, 0, 0, 0, 0], 322, 7, [2, 2, 0, 0, 0, 0, 0], 1),
    (352, 3, [1, 0, 0], 352, 7, [1, 1, 0, 0], 0),
    (292, 6, [0, 1, 0], 293, 0, [], 1),
    (191, 7, [0], 191, 8, [0], 0),
    (392, 2, [1, 0, 2, 0, 0], 393, 2, [0, 0], 1),
    (146, 9, [0, 1, 1, 2, 0], 148, 0, [], 2),
    (179, 2, [0, 0, 0], 179, 5, [0, 0, 0], 0),
    (354, 0, [1], 354, 2, [1, 1], 0),
    (169, 9, [0, 0, 1, 1, 0, 0, 0, 1, 0, 0], 171, 2, [0, 0], 2),
    (191, 8, [1, 2, 0], 192, 6, [2, 2, 2, 2, 2, 0], 1),
    (103, 6, [0, 1, 0], 104, 0, [], 1),
    (347, 4, [1, 3, 1, 0, 0], 349, 0, [], 2),
    (91, 8, [0, 2, 0], 92, 5, [2, 2, 2, 2, 0], 1),
    (131, 7, [1, 2, 1, 1, 1, 0, 1, 0, 0, 2], 134, 0, [], 3),
    (41, 6, [0, 0, 1, 1, 3, 0, 0, 2, 1, 0], 44, 2, [1, 0], 3),
    (363, 6, [0], 363, 7, [0], 0),
    (369, 4, [0, 0, 0, 1, 0], 370, 0, [], 1),
    (311, 4, [0], 311, 5, [0], 0),
    (246, 0, [1], 246, 2, [1, 1], 0),
    (286, 2, [0], 286, 3, [0], 0),
    (395, 0, [2, 0, 1, 0, 1], 396, 1, [1], 1),
    (360, 4, [3], 361, 4, [3, 3, 3, 3], 1),
    (119, 2, [0, 1, 0], 119, 6, [0, 1, 1, 0], 0),
    (346, 0, [0, 0, 0, 1, 0], 346, 6, [0, 0, 0, 1, 1, 0], 0),
    (82, 8, [1, 0, 0, 0, 0, 0, 0, 0, 0, 0], 83, 9, [0, 0, 0, 0, 0, 0, 0, 0, 0], 1),
    (114, 4, [0, 0, 2, 0, 0, 1, 0, 0, 0, 0], 115, 9, [2, 0, 0, 1, 1, 0, 0, 0, 0], 1),
    (131, 5, [0], 131, 6, [0], 0),
    (202, 5, [1, 1, 0], 203, 0, [], 1),
    (206, 2, [0, 2, 0, 0, 0], 207, 1, [0], 1),
    (136, 5, [0, 0, 1], 136, 9, [0, 0, 1, 1], 0),
    (85, 0, [0, 0, 0, 0, 0], 85, 5, [0, 0, 0, 0, 0], 0),
    (80, 8, [0, 0, 0], 81, 1, [0], 1),
    (238, 7, [1, 0, 3, 0, 0], 240, 2, [0, 0], 2),
    (143, 7, [0], 143, 8, [0], 0),
    (323, 5, [1], 323, 7, [1, 1], 0),
    (375, 2, [1], 375, 4, [1, 1], 0),
    (168, 9, [0, 0, 0], 169, 2, [0, 0], 1),
    (73, 9, [0, 2, 1, 0, 0], 74, 9, [2, 2, 2, 2, 2, 1, 1, 0, 0], 1),
    (25, 8, [1], 26, 0, [], 1),
    (205, 8, [0, 0, 0, 0, 1], 206, 4, [0, 0, 1, 1], 1),
    (343, 9, [0], 344, 0, [], 1),
    (79, 7, [2], 80, 2, [2, 2], 1),
    (109, 8, [0, 2, 0], 110, 5, [2, 2, 2, 2, 0], 1),
    (61, 6, [0, 0, 0, 0, 1], 62, 2, [1, 1], 1),
]

POW_CASES = [
    (40000, 0.5033856024537142, 0x4069E9C654A4EB9C),
    (40000, -0.0005173349338019051, 0x3FEFD336D911654E),
    (20, 0.49661439754628584, 0x4011B5415F8CC92D),
    (1, 0.39501934383572873, 0x3FF0000000000000),
    (1000, 1.000517334933802, 0x408F5CA3DF7E64C7),
    (40000, 0.0, 0x3FF0000000000000),
    (40000, 1.0, 0x40E3880000000000),
    (1000, 0.5, 0x403F9F6E4990F227),
    (1000, 2.0, 0x412E848000000000),
    (647128.8548805399, 2.9585756367998046, 0x438148ECC240D728),
    (0.001, 1.5, 0x3F009456549BE1BD),
    (1e300, 0.25, 0x4F81AFD6EC0E1411),
]


# 黄金权重按位比较用的辅助
def _golden_weights():
    raw = base64.b64decode(LEVEL_WEIGHTS_B64)
    assert len(raw) == 200 * 5 * 8
    flat = struct.unpack('<1000d', raw)
    return [list(flat[i * 5:(i + 1) * 5]) for i in range(200)]


def _bits(value: float) -> int:
    return struct.unpack('<Q', struct.pack('<d', value))[0]


def test_level_weights_match_reference_bit_for_bit():
    """lv=1..200 的 1000 个权重与 `levelWeights(lv)` 逐个浮点相等（相对误差 0）。"""
    golden = _golden_weights()
    for index, expected in enumerate(golden):
        lv = index + 1
        got = level.level_weights(lv)
        assert len(got) == 5
        for j, (mine, want) in enumerate(zip(got, expected)):
            assert _bits(mine) == _bits(want), f'lv={lv} tier={j}: {mine!r} != {want!r}'


def test_original_level_weights_curve():
    """`originalLevelWeights`：1 级取 LEVEL_START、100 级取 LEVEL_FULL。"""
    assert level.original_level_weights(1) == [float(v) for v in level.LEVEL_START]
    at_reference = level.original_level_weights(level.LEVEL_REFERENCE)
    for mine, want in zip(at_reference, level.LEVEL_FULL):
        assert abs(mine - want) <= abs(want) * 1e-15


def test_weight_shares():
    shares = level.weight_shares([500, 250, 150, 80, 20])
    assert abs(sum(shares) - 1) < 1e-15
    assert shares[0] == 0.5
    assert level.weight_shares([1000, 500, 100, 10, 1]) == level.LEVEL_REFERENCE_SHARES


def test_high_level_curves_shape():
    """三条收敛曲线：SSR→10%、UR→1%、更稀→0.1%，起点是 100 级的份额。"""
    curves = level.HIGH_LEVEL_CURVES
    assert len(curves) == 3
    for curve, target in zip(curves, (0.10, 0.01, 0.001)):
        assert curve['gap'] == pytest.approx(target - curve['start'], rel=0, abs=1e-18)
        assert curve['rate'] < 0


def test_level_weights_above_reference_taper():
    """100 级以上 N 的份额让给 SSR/UR，R 的份额不动，总和仍为 1。"""
    for lv in (101, 150, 300, 1000):
        weights = level.level_weights(lv)
        assert sum(weights) == pytest.approx(1, rel=0, abs=1e-15)
        # R 档不参与重新分配：它的份额就是 originalLevelWeights(lv) 归一化后的那一份
        assert weights[1] == level.weight_shares(level.original_level_weights(lv))[1]
        for value in weights:
            assert value > 0
    # 越往上 SSR/UR 的份额越接近收敛目标
    assert level.level_weights(1000)[2] > level.level_weights(101)[2]
    assert level.level_weights(1000)[4] > level.level_weights(101)[4]
    assert level.level_weights(1000)[2] < 0.10


def test_apply_level():
    """`applyLevel()` = 把该等级的 5 个权重写进抽卡权重表。"""
    for lv in (1, 50, 100, 101, 233):
        assert level.apply_level({'lv': lv}) == level.level_weights(lv)
        assert level.apply_level(lv) == level.level_weights(lv)


def test_charge_for():
    assert level.LEVEL_CHARGE == [1, 2, 5, 10, 50]
    assert [level.charge_for(tier) for tier in range(5)] == [1, 2, 5, 10, 50]
    assert level.charge_for(5) == 0          # 原版 `LEVEL_CHARGE[tier] ?? 0`
    assert level.charge_for(-1) == 0
    assert level.charge_for('2') == 0


def test_exp_for_cards():
    assert level.exp_for_cards([]) == 0
    assert level.exp_for_cards([0, 0, 0, 0, 0]) == 5
    assert level.exp_for_cards([0, 1, 2, 3, 4]) == 68
    assert level.exp_for_cards([9]) == 0


def test_apply_exp_matches_reference():
    """500 次模拟开包与源码 `gainExp` 逐字段一致（lv / charge / tints / 宝箱数）。"""
    for lv, charge, tiers, want_lv, want_charge, want_tints, want_chests in APPLY_EXP_CASES:
        got = level.apply_exp({'lv': lv, 'charge': charge, 'tints': []}, tiers)
        assert (got['lv'], got['charge'], got['tints'], got['chests']) == \
            (want_lv, want_charge, want_tints, want_chests), (lv, charge, tiers)


def test_apply_exp_keeps_level_state_shape():
    """返回值的前三个键可以直接写回 `save['level']`。"""
    state = {'lv': 7, 'charge': 3, 'tints': [0, 0, 1]}
    got = level.apply_exp(state, [2])
    assert set(got) >= {'lv', 'charge', 'tints'}
    assert got['lv'] == 7 and got['charge'] == 8
    assert got['tints'] == [0, 0, 1, 2, 2, 2, 2, 2]
    assert got['exp'] == 5 and got['levels'] == 0 and got['chests'] == 0
    # 满十格立刻升一级并掉一个宝箱
    got = level.apply_exp({'lv': 7, 'charge': 9, 'tints': [0] * 9}, [0])
    assert (got['lv'], got['charge'], got['tints'], got['chests']) == (8, 0, [], 1)


def test_apply_exp_does_not_mutate_input():
    state = {'lv': 3, 'charge': 2, 'tints': [1, 1]}
    level.apply_exp(state, [4])
    assert state == {'lv': 3, 'charge': 2, 'tints': [1, 1]}


def test_js_pow_matches_v8():
    """搬过来的 V8 `pow` 必须逐位对上浏览器（它是权重逐位一致的前提）。"""
    for x, y, want_bits in POW_CASES:
        assert _bits(level._js_pow(x, y)) == want_bits, (x, y)


def test_level_weights_are_readable_by_rng_weighted():
    """权重是给 `rng.weighted` 用的：正数、可归一化。"""
    for lv in (1, 100, 101, 400):
        weights = level.level_weights(lv)
        assert all(isinstance(value, float) for value in weights)
        assert all(value > 0 for value in weights)


def test_against_reference_harness():
    """可选：现场用 Node 黄金基准复核 lv=1..200（没有 node/harness 就跳过）。"""
    harness = os.path.join(_REPO, 'dev', 'tools', 'misc_ref.mjs')
    if not os.path.exists(harness):
        pytest.skip('缺少 dev/tools/misc_ref.mjs')
    try:
        subprocess.run(['node', '--version'], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('没有 node，跳过原版对照')
    lvs = list(range(1, 201))
    payload = (json.dumps({'cmd': 'levelWeightsBatch', 'args': [lvs]}) + '\n'
               + json.dumps({'cmd': 'originalLevelWeightsBatch', 'args': [lvs]}) + '\n')
    proc = subprocess.run(['node', harness, '--serve'], cwd=os.path.dirname(harness),
                          input=payload, capture_output=True, text=True)
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 2, proc.stderr[-2000:]
    reference = json.loads(lines[0])
    original = json.loads(lines[1])
    for index, lv in enumerate(lvs):
        assert level.level_weights(lv) == reference[index]
        assert level.original_level_weights(lv) == original[index]
