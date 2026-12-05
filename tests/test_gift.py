"""礼物码（`game/gift.py`）的黄金基准测试。

黄金值全部来自原版引擎：`dev/tools/misc_ref.mjs` 在 Node 里加载 `game_original.js`
并把 `giftSeal` 导出来。重新生成：

    cd /home/dsh/100cards && python3 dev/tools/gift_check.py --emit gift

所以**跑测试不需要 Node**；需要跟原版批量对撞（3000 个组合 / 改码 600 次）时用

    python3 dev/tools/gift_check.py gift

`GIFT_CASES`：`(id, age, wish, 25 字符码)`。注意原版 `decode` 会校验
"id 受支持 + wish 在愿望目录内"，所以随机的 wish 有约 20% 本来就解不回来。
`TAMPERED_CODES`：把合法码随机改一位得到的坏码，`decode` 必须全部拒绝。
"""

from __future__ import annotations

import io
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ELAINABOT = os.path.dirname(_HERE)
_REPO = os.path.dirname(_ELAINABOT)
if _ELAINABOT not in sys.path:
    sys.path.insert(0, _ELAINABOT)

from plugins.bcards100.game import data, gift  # noqa: E402

import json  # noqa: E402  （只给可选的 Node 对照用）

GIFT_CASES = [
    (88202537867, 269, 4240, 'XTLNC-LNCP9-TL9D3-MKA7Z-NQ9DJ'),
    (100000000001, 930, 2412, 'TN4WT-GYXJK-UZADP-DNW25-TC8RZ'),
    (1, 742, 1672, 'QZL8C-9ATWJ-3RBGS-PSE2M-GFF3F'),
    (2, 74, 7836, 'S34Y2-P86YU-NTRB7-KCZ8T-5P9ZF'),
    (100000000000, 115, 893, '4GTTX-2NDZP-NFKV7-WR7ZA-GDPQQ'),
    (99999999999, 572, 3132, '2CQLP-F87US-Z7B34-L9BSC-7DKY4'),
    (88202537867, 501, 477, '2FKWU-6F832-ZUEMJ-ZWY5Q-8VRHL'),
    (100000000001, 1129, 1733, 'B59WE-VM2A8-LKKW2-JHTB9-FZRXQ'),
    (1, 10, 1007, 'Z6AFA-KTVBS-J9FNR-YK932-H3TUH'),
    (2, 45, 1813, 'BABRP-EYFJP-YAWTJ-9CB2C-MV4Y2'),
    (100000000000, 260, 5451, '5UEEP-V347X-HZSPM-YBEGC-T9U3E'),
    (99999999999, 363, 17, 'E7FJS-RSQ8P-HY9KJ-JRBZL-ZBFJD'),
    (88202537867, 1155, 7151, 'U3QC7-H8ADJ-MWZ98-WTPXX-T3KP9'),
    (100000000001, 1008, 5090, 'NPPNA-9852F-UDPFM-A3LSZ-UFJPD'),
    (1, 1255, 2699, '3JS3W-XLJ7J-KAJPB-2RQF2-3D3CH'),
    (2, 1332, 2878, 'KJ82N-R6PKQ-DKPG2-GBS7V-WY8RA'),
    (100000000000, 68, 3621, 'ACXSG-WCL4P-E45UA-ANL8Q-5BE7N'),
    (99999999999, 917, 2098, 'KKPJE-FYJDN-7XH8P-B5UXP-D9RYU'),
    (88202537867, 346, 2835, 'L9ENX-D2GGK-Q44GZ-Y3KEV-TNVXK'),
    (100000000001, 4, 6602, '7SDPA-RGM84-DU5P4-Z8R64-PRQQC'),
    (1, 830, 1720, 'QMXZS-TJLR6-C29V6-S4DYT-G8UKM'),
    (2, 843, 2273, '8B2JL-7HM5D-FXCT2-GS9AK-XE2GG'),
    (100000000000, 1339, 6911, 'ZNKCB-XMSVK-AYADM-BT85G-MFF8H'),
    (99999999999, 943, 6092, '8RRQP-GMXNQ-544FB-W2FVP-2Q8UU'),
    (11711784571, 1002, 5721, 'YGWN9-B9M3V-Q3RL3-BF486-P452M'),
    (97822755556, 1336, 1074, 'GNHW9-PLRRT-7VECV-26L4P-Y4DXX'),
    (73346526310, 240, 5047, 'S6CBW-G94ZV-CGN84-MLEE3-S4SXT'),
    (20439700551, 764, 6801, 'U9CAE-MG3L9-VR3VG-3WHJZ-42YUW'),
    (895, 1323, 7618, '3F388-TJJHJ-XLCFN-8QSJM-3GL2J'),
    (29160112645, 18, 6597, 'B2LRE-MSM67-TUDX2-ZG9HV-VGEDU'),
    (86665790280, 136, 7501, 'QLW7M-9WKV3-GRZBL-M3ZGT-6GM2U'),
    (2775521228, 364, 5450, 'W2KB5-EP3JX-G6YJ9-38SA9-TGNCC'),
    (74610551958, 923, 484, 'TZLS4-NPSL9-REKNR-LYQUJ-EH7ZD'),
    (81210359578, 809, 145, 'XGP3A-4XB95-GLGD6-NVS7Q-C3PQL'),
    (84221676828, 1211, 4720, 'JZ7MA-UBEMR-ERFRB-NF2XQ-HBX7M'),
    (549, 1197, 3678, 'R8EFF-QV79Z-UX5B6-JRJCU-XACWW'),
    (84226234238, 1153, 1716, 'JKX85-A3E8J-9JTK4-DR7KG-GCFBG'),
    (3672032224, 199, 6679, 'EBNTR-MKTVQ-DN4BU-RAXU2-PJVXF'),
    (32356240105, 435, 1304, 'C6849-DXABG-KQU2C-D99V5-65RJY'),
    (98619334244, 1176, 2159, 'ZCY8H-WCPK3-FU87V-M5B7H-5JJAY'),
    (99767308615, 1205, 124, 'TVMRW-E4E46-Q6XME-SV8FZ-SV2CT'),
    (13345234869, 287, 3625, 'M4LWP-GVEJV-EJ38B-CRZX2-SW589'),
    (34, 1177, 7240, 'H9VA6-GAR24-28JEP-LP7C9-H8AG9'),
    (6373766164, 974, 4864, '8RZYX-WAP85-GKYZD-AFHRE-MTX7L'),
    (99196821780, 1147, 3878, '9QC2R-9DMWY-8M4BT-VW3GR-YLUH7'),
    (58180693718, 1395, 7358, 'F7DUS-5JC8C-4JFT7-XS6XA-RU5T5'),
    (94486594439, 215, 2564, 'Z5GZL-5VVG8-PLD6H-QPG2Z-JCS65'),
    (56009945398, 1151, 5977, '5Z4RN-A7B7B-DXB44-7GFFV-CWPXT'),
]
TAMPERED_CODES = [
    'XTLNC-LNCP9-ZL9D3-MKA7Z-NQ9DJ',
    'TN4WE-GYXJK-UZADP-DNW25-TC8RZ',
    'QZL8C-9ATWJ-3RBGS-PSE2M-3FF3F',
    'S3VY2-P86YU-NTRB7-KCZ8T-5P9ZF',
    '4GTTX-2NDZP-NFKV7-WR5ZA-GDPQQ',
    '2CQLP-F87US-ZMB34-L9BSC-7DKY4',
    '2YKWU-6F832-ZUEMJ-ZWY5Q-8VRHL',
    'B59WE-VM2A8-LKKW2-J8TB9-FZRXQ',
    'Z4AFA-KTVBS-J9FNR-YK932-H3TUH',
    'BABRP-EYFJP-YAWFJ-9CB2C-MV4Y2',
    '5U9EP-V347X-HZSPM-YBEGC-T9U3E',
    'E7LJS-RSQ8P-HY9KJ-JRBZL-ZBFJD',
    'U3QC7-H8ADJ-MWZ38-WTPXX-T3KP9',
    'NPPNA-9852F-UDPFM-A3L5Z-UFJPD',
    '3JS3W-XLP7J-KAJPB-2RQF2-3D3CH',
    'KJ82N-R6PKQ-DKPG2-GBS7V-LY8RA',
    'AMXSG-WCL4P-E45UA-ANL8Q-5BE7N',
    'KKPJE-FYJDN-7XH8P-B5UEP-D9RYU',
    'LAENX-D2GGK-Q44GZ-Y3KEV-TNVXK',
    '7KDPA-RGM84-DU5P4-Z8R64-PRQQC',
    'QMXZB-TJLR6-C29V6-S4DYT-G8UKM',
    '8B2JL-7HM5D-FXC62-GS9AK-XE2GG',
    'ZNKCB-XMSVK-AYADM-BT55G-MFF8H',
    '8RRQP-GMXNQ-544FB-W2FBP-2Q8UU',
]


def test_alpha_alphabet():
    """25 个字符的 base32 字母表，没有 0/1/I/O。"""
    assert gift.ALPHA == '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'
    assert len(gift.ALPHA) == 32
    assert not set('01IO') & set(gift.ALPHA)


def test_seal_key_material_uses_same_constants():
    """密钥派生用的常量必须与原版一致（画布尺寸/属性数/稀有度数）。"""
    assert gift._GIFT_PX_W == 84 and gift._GIFT_PX_H == 44
    assert gift._ATTR_COUNT == len(data.ATTRIBUTE_DEFS) == 6
    assert gift._RARITY_COUNT == len(data.RARITIES) == 5
    try:
        from plugins.bcards100.render.px_scene import PX_H, PX_W
    except Exception:      # 渲染层的同事可能还没合进来
        return
    assert (gift._GIFT_PX_W, gift._GIFT_PX_H) == (PX_W, PX_H)


def test_encode_matches_reference():
    """48 个样本的 encode 必须逐字符相等。"""
    for person_id, age, wish, code in GIFT_CASES:
        assert gift.encode((person_id, age, wish)) == code, (person_id, age, wish)


def test_encode_accepts_person_dict_and_list():
    """字典（卡）与列表两种入参形状。"""
    person_id, age, wish, code = GIFT_CASES[0]
    person = {'id': person_id, 'age': age, 'wishId': wish}
    assert gift.encode(person) == code
    assert gift.encode([person_id, age, wish]) == code


def test_encode_rejects_non_integer():
    with pytest.raises(ValueError):
        gift.encode(('x', 1, 2))
    with pytest.raises(ValueError):
        gift.encode((1, 2))


def test_decode_round_trip():
    for person_id, age, wish, code in GIFT_CASES:
        decoded = gift.decode(code)
        if wish >= gift.wish_count():
            assert decoded is None       # 原版也会拒绝目录外的愿望
        else:
            assert decoded == {'id': person_id, 'age': age, 'wish': wish}


def test_decode_accepts_sloppy_input():
    """去连字符、小写、空格、把 0/1/I/O 混进去都要能解。"""
    person_id, age, wish, code = GIFT_CASES[2]
    assert gift.decode(code.replace('-', '')) is not None
    assert gift.decode(code.lower()) is not None
    assert gift.decode('  ' + code + '\n') is not None
    # O→0→Q、1/I→J 的容错：手抄时最常见的四个错字符
    sloppy = code.replace('-', '').replace('Q', 'O').replace('J', 'I')
    assert gift.decode(sloppy) == {'id': person_id, 'age': age, 'wish': wish}


def test_decode_rejects_tampered_codes():
    """随机改一位 → 校验位对不上，必须返回 None。"""
    for code in TAMPERED_CODES:
        assert gift.decode(code) is None, code


def test_decode_rejects_bad_shapes():
    for value in (None, 123, '', 'ABCDE-ABCDE', GIFT_CASES[0][3][:-1], GIFT_CASES[0][3] + 'X'):
        assert gift.decode(value) is None


def test_bits_round_trip():
    """`bits()` 是 125 个 bit（高位在前），`from_bits()` 是它的逆。"""
    for _, _, _, code in GIFT_CASES:
        bit_list = gift.bits(code)
        assert len(bit_list) == 125
        assert set(bit_list) <= {0, 1}
        assert gift.from_bits(bit_list) == code.replace('-', '')


def test_watermark_bits_grid():
    """12×12=144 格：前 125 格是码的位，其余 19 格用 `i%2` 补棋盘。"""
    code = GIFT_CASES[0][3]
    marks = gift.watermark_bits(code)
    assert len(marks) == 144
    assert marks[:125] == gift.bits(code)
    assert marks[125:] == [i % 2 for i in range(125, 144)]


def test_code_shape():
    """25 个字符 + 每 5 个一组，共 4 个连字符。"""
    for _, _, _, code in GIFT_CASES:
        assert len(code) == 29
        assert code.count('-') == 4
        assert [len(part) for part in code.split('-')] == [5, 5, 5, 5, 5]
        assert set(code.replace('-', '')) <= set(gift.ALPHA)


# ---------------------------------------------------------------------------
# 礼物图片：水印（12×12 + 外框一格）与 readGiftPicture 的读取算法
# ---------------------------------------------------------------------------


def _paint_gift_picture(code, size=(600, 800), origin=None, background=(250, 250, 252)):
    """照原版 `giftPicture` 的几何合成一张礼物图（只画水印和几块干扰用的深色块）。"""
    from PIL import Image, ImageDraw

    image = Image.new('RGB', size, background)
    draw = ImageDraw.Draw(image)
    width, height = image.size
    x, y = origin if origin else (gift.MARK['x'], gift.MARK['y'])
    cell, n = gift.MARK['cell'], gift.MARK['n']
    side = cell * n
    # 原版上下各有一条深色装饰条，标题/分数也是深色的：这些连通域不能被误判成水印
    draw.rectangle([0, 0, width - 1, 13], fill=(35, 28, 58))
    draw.rectangle([0, height - 14, width - 1, height - 1], fill=(35, 28, 58))
    for i in range(6):
        draw.rectangle([60 + i * 80, 300, 100 + i * 80, 330], fill=(20, 20, 20))
    # 水印：白底 → 一格外框 → 白内框 → 黑格
    draw.rectangle([x - 2 * cell, y - 2 * cell, x + side + 2 * cell, y + side + 2 * cell], fill=(255, 255, 255))
    draw.rectangle([x - cell, y - cell, x + side + cell, y + side + cell], fill=(0, 0, 0))
    draw.rectangle([x, y, x + side, y + side], fill=(255, 255, 255))
    for i, bit in enumerate(gift.watermark_bits(code)):
        if bit:
            left, top = x + (i % n) * cell, y + (i // n) * cell
            draw.rectangle([left, top, left + cell - 1, top + cell - 1], fill=(0, 0, 0))
    return image


def test_read_gift_picture_exact():
    code = gift.encode((12345, 240, 7))
    got = gift.read_gift_picture(_paint_gift_picture(code))
    assert got == code.replace('-', '')      # 原版读出来是不带连字符的 25 字符


def test_read_gift_picture_accepts_bytes_paths_and_images(tmp_path):
    code = gift.encode((777, 12, 0))
    image = _paint_gift_picture(code)
    assert gift.read_gift_picture(image) == code.replace('-', '')
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    assert gift.read_gift_picture(buffer.getvalue()) == code.replace('-', '')
    path = tmp_path / 'gift.png'
    image.save(path)
    assert gift.read_gift_picture(str(path)) == code.replace('-', '')


def test_read_gift_picture_survives_recompression_and_scaling():
    """截图/压缩/缩放之后还要能读出来（readGiftPicture 的三档缩放）。"""
    code = gift.encode((1, 240, 3))
    image = _paint_gift_picture(code)
    buffer = io.BytesIO()
    image.save(buffer, 'JPEG', quality=55)
    assert gift.read_gift_picture(buffer.getvalue()) == code.replace('-', '')
    assert gift.read_gift_picture(image.resize((300, 400))) == code.replace('-', '')
    assert gift.read_gift_picture(image.resize((1200, 1600))) == code.replace('-', '')


def test_read_gift_picture_finds_a_moved_mark():
    code = gift.encode((42, 600, 12))
    image = _paint_gift_picture(code, origin=(90, 60))
    assert gift.read_gift_picture(image) == code.replace('-', '')


def test_read_gift_picture_returns_none_without_a_mark():
    from PIL import Image

    assert gift.read_gift_picture(Image.new('RGB', (600, 800), (255, 255, 255))) is None
    assert gift.read_gift_picture(Image.new('RGB', (64, 64), (0, 0, 0))) is None


def test_against_reference_harness():
    """可选：现场用 Node 黄金基准复核 encode/decode（没有 node/harness 就跳过）。"""
    harness = os.path.join(_REPO, 'dev', 'tools', 'misc_ref.mjs')
    if not os.path.exists(harness):
        pytest.skip('缺少 dev/tools/misc_ref.mjs')
    try:
        subprocess.run(['node', '--version'], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('没有 node，跳过原版对照')
    cases = [[person_id, age, wish] for person_id, age, wish, _ in GIFT_CASES]
    payload = (json.dumps({'cmd': 'giftEncodeBatch', 'args': [cases]}, ensure_ascii=False) + '\n'
               + json.dumps({'cmd': 'giftDecodeBatch', 'args': [[c[3] for c in GIFT_CASES]]}) + '\n')
    proc = subprocess.run(['node', harness, '--serve'], cwd=os.path.dirname(harness),
                          input=payload, capture_output=True, text=True)
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 2, proc.stderr[-2000:]
    codes = json.loads(lines[0])
    decodes = json.loads(lines[1])
    for (person_id, age, wish, _), code, decoded in zip(GIFT_CASES, codes, decodes):
        assert gift.encode((person_id, age, wish)) == code
        assert gift.decode(code) == decoded
