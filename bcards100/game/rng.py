"""原版 100bcards 的确定性伪随机数发生器（1:1 移植）。

原版（JS）用 `randomFor(id, salt)` 生成一个人物的全部随机量：同一个 id 在任何
时间、任何设备上都会得到同一条随机序列。移植时所有 32 位整数运算（`|0`、
`>>>`、`Math.imul`）都按 JS 语义逐位复刻，浮点用 Python 的 double（与 JS 一致）。
"""

MASK32 = 0xFFFFFFFF
TWO32 = 4294967296


def to_i32(value: int) -> int:
    """模拟 JS 的 `value | 0`。"""
    value &= MASK32
    return value - TWO32 if value >= 0x80000000 else value


def to_u32(value: int) -> int:
    """模拟 JS 的 `value >>> 0`。"""
    return value & MASK32


def ushr(value: int, bits: int) -> int:
    """模拟 JS 的 `value >>> bits`。"""
    return (value & MASK32) >> bits


def shl(value: int, bits: int) -> int:
    """模拟 JS 的 `value << bits`（结果为 int32）。"""
    return to_i32((value & MASK32) << bits)


def imul(a: int, b: int) -> int:
    """模拟 JS 的 `Math.imul(a, b)`（32 位有符号乘法）。"""
    return to_i32((a & MASK32) * (b & MASK32) & MASK32)


def _mix(seed: int) -> int:
    x = imul(seed ^ ushr(seed, 16), 0x21F0AAAD)
    x = imul(x ^ ushr(x, 15), 0x735A2D97)
    return to_i32(x ^ ushr(x, 15))


def random_for(person_id: int, salt: int = 0):
    """返回与原版 `randomFor(id, salt)` 完全一致的取值函数。"""
    high = person_id // TWO32
    a = _mix(to_i32(person_id) ^ salt)
    b = _mix(high ^ salt ^ 0x85EBCA6B)
    c = _mix(to_i32(person_id) ^ 0x9E3779B9)
    d = _mix(high ^ 0x6D2B79F5)

    def rng() -> float:
        nonlocal a, b, c, d
        value = to_i32(a + b + d)
        d = to_i32(d + 1)
        a = to_i32(b ^ ushr(b, 9))
        b = to_i32(c + shl(c, 3))
        c = to_i32(to_i32(shl(c, 21) | ushr(c, 11)) + value)
        return to_u32(value) / TWO32

    return rng


def pick(items, rng):
    """`const pick = (items, rng) => items[Math.floor(rng()*items.length)]`"""
    return items[int(rng() * len(items))]


def weighted(items, rng):
    """原版 weighted：items 为 [(weight, value), ...]。

    注意原文是 `value = rng()*sum` 后逐个相减，这里保持完全相同的比较顺序。
    """
    value = rng() * sum(item[0] for item in items)
    for weight, item in items:
        value -= weight
        if value < 0:
            return item
    return items[-1][1]
