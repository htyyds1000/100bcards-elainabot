"""礼物码（原版 `giftSeal` 与礼物图片 `giftPicture`/`readGiftPicture` 的 1:1 移植）。

原版源码：`/home/dsh/100cards/analysis/game_original.js` 11748~11858 行。

礼物码是 **25 个 base32 字符 = 125 bit**，内容分两段：

    125 bit = [ 61 bit 证明（t0:29 + t1:32） ][ 61 bit 密文 (hi:32 + lo:32) ][ 3 bit 版本(5) ]
               ↑ 高 61 位                          ↑ 中间 61 位

准确地说原版的位图是：

    all = hi<<93 | lo<<61 | t0<<32 | t1          （共 125 bit）

其中 `(hi,lo)` 是下面这个 64 bit 明文经 16 轮 Feistel 加密后的结果：

    v = (id-1) | age<<37 | wish<<48 | 5<<61

即 `id`(37 bit，存 id-1) + `age`(11 bit) + `wish`(13 bit) + 版本号 3 bit。
`(t0,t1)` 是加密结果的消息认证码（29 bit + 32 bit），加密前会先用它派生的一次密钥
把 `(hi,lo)` 异或掉，所以同一个 125 bit 里既有密文也有证明。

密钥不是常量，而是**运行时用散落的数据算出来的**（见 `_SEED`）：画布尺寸、卡片总数、
天赋/稀有度条目数等。这些值只要有一个不同，所有礼物码就全错，因此下面把每个数字
都注明了来源，并保留原版的 32 位整数语义（`Math.imul` / `>>>` 用 `game.rng` 里的工具）。

图片那一半：`giftPicture` 在卡片图右下角画一个 12×12 的黑白格子作为水印，
`i<125` 取 `bits(code)[i]`，剩下的 19 格用 `i%2` 补成棋盘格；`readGiftPicture`
反过来在图片里找那个"外框一像素格宽"的方块，把 144 格里前 125 格读回来。
"""

from __future__ import annotations

import io
import math
import os
import re

from . import data
from .rng import imul, shl, to_i32, to_u32, ushr

# base32 字母表：去掉了容易看错的 0/1/I/O（解码时会把它们当成 Q/J/J）
ALPHA = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'

# ---- 参与密钥派生的常量（必须与原版完全一致，否则所有礼物码都会变）----
# `PX_W/PX_H` 是像素场景画布尺寸（原版 `PX_W`/`PX_H`，= render/px_scene.py 的 PX_W/PX_H）
_GIFT_PX_W = 84
_GIFT_PX_H = 44
_TOTAL = data.TOTAL                       # 原版 `TOTAL` = 100_000_000_000
_ATTR_COUNT = len(data.ATTRIBUTE_DEFS)    # 原版 `ATTRIBUTES.length` = 6
_RARITY_COUNT = len(data.RARITIES)        # 原版 `RARITIES.length` = 5

MASK32 = 0xFFFFFFFF


# ---------------------------------------------------------------------------
# 32 位整数的原版语义（`mix` / `rot` / `round` / `crypt` / `tag` / `mask`）
# ---------------------------------------------------------------------------


def _mix(x: int, k: int) -> int:
    """原版 `mix(x,k)`：xxhash 风格的 32 位混淆，返回无符号 32 位。

    原文：`x=(x^k)>>>0; x=mul(x^x>>>16,0x85ebca6b)>>>0; x=mul(x^x>>>13,0xc2b2ae35)>>>0;
    return (x^x>>>16)>>>0;`
    """
    x = to_u32(to_i32(x) ^ to_i32(k))
    x = to_u32(imul(x ^ ushr(x, 16), 0x85EBCA6B))
    x = to_u32(imul(x ^ ushr(x, 13), 0xC2B2AE35))
    return to_u32(x ^ ushr(x, 16))


def _rot(x: int, r: int) -> int:
    """原版 `rot=(x,r)=>(x<<r|x>>>32-r)>>>0`：32 位循环左移。"""
    return to_u32(shl(x, r) | ushr(x, 32 - r))


_SEED = [
    # 原版：seed=[0x3c6ef372^PX_W*0x01000193, 0xa54ff53a+PX_H, (TOTAL%4294967291)>>>0,
    #            0x510e527f^ATTRIBUTES.length<<19, 0x9b05688c-RARITIES.length*40503, 0x1f83d9ab]
    to_u32(to_i32(0x3C6EF372) ^ to_i32(_GIFT_PX_W * 0x01000193)),
    to_u32(0xA54FF53A + _GIFT_PX_H),
    to_u32(_TOTAL % 4294967291),
    to_u32(to_i32(0x510E527F) ^ to_i32(_ATTR_COUNT << 19)),
    to_u32(0x9B05688C - _RARITY_COUNT * 40503),
    to_u32(0x1F83D9AB),
]


def _build_keys() -> list[int]:
    """原版：40 个密钥，由 6 个种子交替推出来。"""
    keys = []
    a, b = _SEED[0], _SEED[1]
    for i in range(40):
        # a=mix(a+seed[i%6]>>>0, b^i*0x9e3779b9)
        a = _mix(to_u32(a + _SEED[i % 6]), to_i32(b) ^ to_i32(i * 0x9E3779B9))
        # b=rot(mix(b^seed[(i+3)%6], a), 7)
        b = _rot(_mix(to_i32(b) ^ _SEED[(i + 3) % 6], a), 7)
        keys.append(to_u32(to_i32(a) ^ to_i32(b)))
    return keys


_KEYS = _build_keys()


def _round(x: int, i: int) -> int:
    """原版 `round=(x,i)=>mix(mix(x,keys[i])+rot(x,i%13+3)>>>0,keys[i+16])`。"""
    return _mix(to_u32(_mix(x, _KEYS[i]) + _rot(x, i % 13 + 3)), _KEYS[i + 16])


def _crypt(hi: int, lo: int, back: bool) -> tuple[int, int]:
    """原版 `crypt(hi,lo,back)`：16 轮 Feistel（`back=True` 时是解密方向）。"""
    for n in range(16):
        i = 15 - n if back else n
        if back:
            t = hi
            hi = to_u32(to_i32(lo) ^ to_i32(_round(hi, i)))
            lo = t
        else:
            t = lo
            lo = to_u32(to_i32(hi) ^ to_i32(_round(lo, i)))
            hi = t
    return to_u32(hi), to_u32(lo)


def _tag(hi: int, lo: int) -> tuple[int, int]:
    """原版 `tag(hi,lo)`：61 bit 的证明（29 bit + 32 bit）。"""
    a, b, c = _KEYS[32], _KEYS[33], _KEYS[34]
    for i in range(5):
        a = _mix(to_u32(a + hi), _KEYS[35 + i])
        b = _mix(to_u32(to_i32(b) ^ to_i32(lo)), a)
        c = _mix(to_u32(c + _rot(a, 11)), b)
        hi = to_i32(_rot(hi, 9) ^ c)          # 原文这里是 int32（没有 >>>0）
        lo = to_u32(lo + b)
    return to_u32(to_i32(a) ^ to_i32(c)), to_u32(b)


def _mask(t0: int, t1: int) -> tuple[int, int]:
    """原版 `mask=(t0,t1)=>[mix(t0,keys[20]^t1),mix(t1,keys[21]+t0>>>0)]`。"""
    return _mix(t0, to_i32(_KEYS[20]) ^ to_i32(t1)), _mix(t1, to_u32(_KEYS[21] + t0))


# ---------------------------------------------------------------------------
# 公开 API
# ---------------------------------------------------------------------------


def encode(person_or_tuple) -> str:
    """把 `(id, age, wish)` 编成礼物码（形如 `XXXXX-XXXXX-XXXXX-XXXXX-XXXXX`）。

    `person_or_tuple` 可以是 `(id, age, wish)` 三元组/列表，也可以是一张卡（字典）——
    字典时取 `id`/`age`/`wishId`（原版分享用的是 `save.cardWishes[key]??0`，
    而那张卡的 `wishId` 正是同一个值）。
    """
    person_id, age, wish = _source_of(person_or_tuple)
    value = ((person_id - 1)
             | (age << 37)
             | (wish << 48)
             | (5 << 61))
    hi, lo = _crypt(value >> 32, value & MASK32, False)
    t0, t1 = _tag(hi, lo)
    t0 &= 0x1FFFFFFF
    m0, m1 = _mask(t0, t1)
    hi = to_u32(to_i32(hi) ^ to_i32(m0))
    lo = to_u32(to_i32(lo) ^ to_i32(m1))
    packed = (hi << 93) | (lo << 61) | (t0 << 32) | t1
    out = ''
    for _ in range(25):
        out = ALPHA[packed & 31] + out
        packed >>= 5
    return '-'.join(out[i:i + 5] for i in range(0, 25, 5))


def decode(code) -> dict | None:
    """解礼物码；不是合法码（校验位不对、版本号不对、id/愿望越界）返回 `None`。

    大小写不敏感，`O`→`0`→`Q`，`1`/`I`→`J`，其余非 `0-9A-Z` 字符（含 `-`）直接丢掉。
    """
    if not isinstance(code, str):
        return None
    clean = code.upper().replace('O', '0')
    clean = re.sub(r'[^0-9A-Z]', '', clean).replace('0', 'Q').replace('1', 'J').replace('I', 'J')
    if len(clean) != 25:
        return None
    packed = 0
    for ch in clean:
        k = ALPHA.find(ch)
        if k < 0:
            return None
        packed = (packed << 5) | k
    t1 = packed & MASK32
    t0 = (packed >> 32) & 0x1FFFFFFF
    lo = (packed >> 61) & MASK32
    hi = (packed >> 93) & MASK32
    m0, m1 = _mask(t0, t1)
    hi = to_u32(to_i32(hi) ^ to_i32(m0))
    lo = to_u32(to_i32(lo) ^ to_i32(m1))
    c0, c1 = _tag(hi, lo)
    if (c0 & 0x1FFFFFFF) != t0 or c1 != t1:
        return None
    ph, pl = _crypt(hi, lo, True)
    value = (ph << 32) | pl
    if (value >> 61) != 5:
        return None
    person_id = (value & ((1 << 37) - 1)) + 1
    age = (value >> 37) & 2047
    wish = (value >> 48) & 8191
    if not supported_person_id(person_id) or wish >= wish_count():
        return None
    return {'id': person_id, 'age': age, 'wish': wish}


def bits(code) -> list[int]:
    """把礼物码摊成 125 个 bit（高位在前），就是画水印时用的那串位。"""
    packed = 0
    for ch in str(code).replace('-', ''):
        k = ALPHA.find(ch)
        # 原版这里是 BigInt(-1n) 参与或运算：非法字符会把整段位全置 1
        packed = (packed << 5) | k if k >= 0 else -1
    return [(packed >> i) & 1 for i in range(124, -1, -1)]


def from_bits(bit_list) -> str:
    """`bits()` 的逆：125 个 bit → 25 字符码（不带连字符，和原版一致）。"""
    packed = 0
    for bit in bit_list:
        packed = (packed << 1) | int(bit)
    out = ''
    for _ in range(25):
        out = ALPHA[packed & 31] + out
        packed >>= 5
    return out


def watermark_bits(code) -> list[int]:
    """`giftPicture` 里 12×12=144 格的填法：前 125 格取 code 的位，其余用 `i%2` 补棋盘。"""
    data_bits = bits(code)
    return [data_bits[i] if i < 125 else (i % 2) for i in range(144)]


# ---------------------------------------------------------------------------
# 礼物图片：水印的几何与读取
# ---------------------------------------------------------------------------

GIFT_W = 600
GIFT_H = 800
MARK = {'x': 186, 'y': 470, 'cell': 19, 'n': 12}
# 原版 `readGiftPicture` 依次尝试的缩放上限（像素）
READ_LIMITS = (1400, 2400, 800)


def _source_of(person_or_tuple) -> tuple[int, int, int]:
    """把入参规整成 `(id, age, wish)` 三个整数。"""
    if isinstance(person_or_tuple, dict):
        person_id = person_or_tuple['id']
        age = person_or_tuple['age']
        wish = person_or_tuple.get('wishId') or 0
    else:
        values = tuple(person_or_tuple)
        if len(values) != 3:
            raise ValueError('encode() 需要 (id, age, wish) 三元组')
        person_id, age, wish = values
        wish = wish or 0
    try:
        return int(person_id), int(age), int(wish)
    except (TypeError, ValueError) as exc:  # 原版这里会抛 BigInt(NaN)
        raise ValueError(f'礼物码只接受整数：(id={person_id!r}, age={age!r}, wish={wish!r})') from exc


def supported_person_id(person_id) -> bool:
    """原版 `supportedPersonId`：1…TOTAL 的普通 id，外加巴菲特那张特例卡。"""
    return person_id == data.BUFFETT_ID or (isinstance(person_id, int) and 1 <= person_id <= data.TOTAL)


def wish_count() -> int:
    """原版 `WISH_BY_ID.length`（= 目录条数 + 1，因为下标 0 是 null）。"""
    return len(data.WISH_CATALOG) + 1


def _js_round(value: float) -> int:
    """`Math.round`：.5 一律向上（Python 的 round 是银行家舍入，不能用）。"""
    return int(math.floor(value + 0.5))


def _open_image(image):
    """接受 路径 / bytes / 文件对象 / PIL.Image，统一返回 RGB 的 PIL.Image。"""
    from PIL import Image  # 只有读图片才需要 Pillow

    if isinstance(image, Image.Image):
        return image.convert('RGB')
    if isinstance(image, (bytes, bytearray, memoryview)):
        return Image.open(io.BytesIO(bytes(image))).convert('RGB')
    if isinstance(image, (str, os.PathLike)):
        return Image.open(image).convert('RGB')
    if hasattr(image, 'read'):
        return Image.open(image).convert('RGB')
    raise TypeError('read_gift_picture() 需要路径、bytes 或 PIL.Image')


def read_gift_picture(image) -> str | None:
    """在一张礼物图片里找 12×12 的水印并解出礼物码（找不到返回 `None`）。

    原版 `readGiftPicture`（源码 11815~11855 行）的照抄：
      1. 按 `[1400,2400,800]` 三个上限依次缩放到不超过上限的尺寸（`k=min(1,limit/max)`）；
      2. 亮度 `lum = r*.3+g*.59+b*.11`（原版写进 Uint8Array，所以是截断取整）；
      3. 从左上往右下扫，凡是"没看过且亮度<70"的像素就做一次四连通洪泛，得到外接矩形；
      4. 外接矩形要够宽（≥56）、近似正方（|bw-bh| ≤ bw*6%）、够实心（像素数 ≥ 20%）；
      5. 把它当作"外框一格外加 12×12 格"，用 `cw=bw/14` 采样：
         外框 56 个采样点里至少 52 个是暗的；
      6. 前 125 格按 `<128` 判 0/1，`fromBits` 成码，再 `decode` 验一次，
         通过就返回（否则继续找下一个连通域）。

    注意返回值和原版一样是 `fromBits()` 的结果——**25 个字符、不带连字符**
    （`decode()` 对两种写法都认）。
    """
    img = _open_image(image)
    width0, height0 = img.size
    if not width0 or not height0:
        return None
    done: set[tuple[int, int]] = set()   # 同一尺寸重复尝试没有意义（原版会重跑一遍）
    for limit in READ_LIMITS:
        k = min(1.0, limit / max(width0, height0))
        w = _js_round(width0 * k)
        h = _js_round(height0 * k)
        if (w, h) in done:
            continue
        done.add((w, h))
        if w < 1 or h < 1:
            continue
        # canvas 的 drawImage 是双线性缩放；缩小时用 LANCZOS 更接近"照片级"质量，
        # 对水印这种硬边图案两者都能保住格子结构。
        scaled = img if (w, h) == (width0, height0) else img.resize((w, h), _resample())
        raw = scaled.tobytes()
        total = w * h
        lum = [0] * total
        for i in range(total):
            j = i * 3
            # 原版把结果写进 Uint8Array：截断取整（不是四舍五入）
            lum[i] = int(raw[j] * 0.3 + raw[j + 1] * 0.59 + raw[j + 2] * 0.11)
        seen = bytearray(total)
        code = _scan_dark_components(lum, seen, w, h)
        if code:
            return code
    return None


_RESAMPLE_CACHE: list[int] = []


def _resample() -> int:
    """缩放滤波：优先 LANCZOS（Pillow 版本差异用 try 兜住，且只在读图时才导入）。"""
    if not _RESAMPLE_CACHE:
        from PIL import Image as _PILImage

        _RESAMPLE_CACHE.append(int(getattr(_PILImage, 'LANCZOS', None) or _PILImage.BICUBIC))
    return _RESAMPLE_CACHE[0]


def _scan_dark_components(lum, seen, w: int, h: int) -> str | None:
    """原版洪泛主循环：找一个像水印的暗色连通域，读 125 bit 并验码。"""
    stack = [0] * (w * h)   # 原版是复用一个 Int32Array 当栈
    for start in range(w * h):
        if seen[start] or lum[start] >= 70:
            continue
        top = 0
        x0, x1, y0, y1 = w, 0, h, 0
        count = 0
        stack[top] = start
        top += 1
        seen[start] = 1
        while top:
            top -= 1
            p = stack[top]
            x = p % w
            y = (p - x) // w
            count += 1
            if x < x0:
                x0 = x
            if x > x1:
                x1 = x
            if y < y0:
                y0 = y
            if y > y1:
                y1 = y
            if x > 0 and not seen[p - 1] and lum[p - 1] < 70:
                seen[p - 1] = 1
                stack[top] = p - 1
                top += 1
            if x < w - 1 and not seen[p + 1] and lum[p + 1] < 70:
                seen[p + 1] = 1
                stack[top] = p + 1
                top += 1
            if y > 0 and not seen[p - w] and lum[p - w] < 70:
                seen[p - w] = 1
                stack[top] = p - w
                top += 1
            if y < h - 1 and not seen[p + w] and lum[p + w] < 70:
                seen[p + w] = 1
                stack[top] = p + w
                top += 1
        bw = x1 - x0 + 1
        bh = y1 - y0 + 1
        if bw < 56 or abs(bw - bh) > bw * 0.06 or count < bw * bh * 0.2:
            continue
        found = _read_mark(lum, w, h, x0, y0, x1, y1, bw, bh)
        if found:
            return found
    return None


def _read_mark(lum, w: int, h: int, x0: int, y0: int, x1: int, y1: int, bw: int, bh: int) -> str | None:
    """按"外框一格外加 12×12"读一个候选连通域（原版 `at()` 及其后的判定）。"""
    cw = bw / 14
    ch = bh / 14

    def at(cx: float, cy: float) -> float:
        """在 (cx,cy) 附近取 3×3 的平均亮度（原版用 ±0.18 格的偏移）。"""
        acc = 0.0
        n = 0
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                sx = _js_round(cx + dx * cw * 0.18)
                sy = _js_round(cy + dy * ch * 0.18)
                if 0 <= sx < w and 0 <= sy < h:
                    acc += lum[sy * w + sx]
                    n += 1
        return acc / n if n else 255

    ring = 0
    for i in range(14):
        ring += at(x0 + (i + 0.5) * cw, y0 + ch / 2) < 110
        ring += at(x0 + (i + 0.5) * cw, y1 + 1 - ch / 2) < 110
        ring += at(x0 + cw / 2, y0 + (i + 0.5) * ch) < 110
        ring += at(x1 + 1 - cw / 2, y0 + (i + 0.5) * ch) < 110
    if ring < 52:   # 外框必须是黑的（56 个采样点里至少 52 个）
        return None
    bit_list = [1 if at(x0 + (1.5 + i % 12) * cw, y0 + (1.5 + i // 12) * ch) < 128 else 0
                for i in range(125)]
    code = from_bits(bit_list)
    if decode(code):
        return code
    return None
