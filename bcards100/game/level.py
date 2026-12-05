"""等级系统（原版 `LEVEL_*` / `originalLevelWeights` / `levelWeights` / `gainExp` 的 1:1 移植）。

原版源码：`/home/dsh/100cards/analysis/game_original.js`
  - 8189~8215 行：等级常量和抽卡权重曲线（`originalLevelWeights` / `weightShares` /
    `HIGH_LEVEL_CURVES` / `levelWeights` / `applyLevel`）
  - 12019~12025 行：`gainExp(tier)`——开出的卡按稀有度给"充能格"，满 10 格升一级

规则回顾：

* 每张卡按稀有度贡献 `LEVEL_CHARGE = [1,2,5,10,50]` 格充能（N/R/SR/SSR/UR）。
* 充能条 10 格（`LEVEL_CELLS`），满格就升一级并掉一个宝箱（`save.chests + 1`）。
* 等级只影响**普通卡包**的稀有度权重 `levelWeights(lv)`：
  1~100 级走 `originalLevelWeights`（= 在 `LEVEL_START` 和 `LEVEL_FULL` 之间做指数插值）；
  100 级以上把 SSR/UR 之外的份额按三条曲线（SSR 收敛到 10%、UR 1%、
    比 UR 更稀的那档 0.1%）往回压，稀有的两档（`rare` = R）保持 100 级时的份额。

`save.level` 的形状与原版存档一致：`{'lv': int, 'charge': int, 'tints': list[int]}`，
`tints` 是当前这十格里每一格是被哪一档填的（给 UI 上色用）。
"""

from __future__ import annotations

import math
import struct

from . import data

# 原版 8189 行：`const LEVEL_START=[40000,10000,400,20,1],LEVEL_FULL=BASE_CARD_WEIGHTS.slice(),
#              LEVEL_REFERENCE=100,LEVEL_CELLS=10,LEVEL_CHARGE=[1,2,5,10,50]`
LEVEL_START: list[int] = list(data.LEVEL_START)        # 1 级时 5 档的权重
# `LEVEL_FULL` 是**原版 7533 行**的 `const BASE_CARD_WEIGHTS=[1000,500,100,10,1]`的副本。
# 注意别用 `packdata/consts.json` 里的 `BASE_CARD_WEIGHTS`：那个值是运行时被 `applyLevel()`
# 就地改写过的（= 1 级权重 [40000,10000,400,20,1]），拿它当 100 级的完整权重会全错。
LEVEL_FULL: list[int] = [1000, 500, 100, 10, 1]        # 100 级（参考等级）时 5 档的权重
LEVEL_REFERENCE = 100
LEVEL_CELLS = 10
LEVEL_CHARGE = [1, 2, 5, 10, 50]

# 100 级以后 SSR / UR / 更稀有那一档各自要收敛到的"份额"（原版 HIGH_LEVEL_CURVES 的 target）
_HIGH_TARGETS = (0.10, 0.01, 0.001)


# ---------------------------------------------------------------------------
# 与浏览器逐位一致的 Math.pow
#
# 权重公式里有 `a**(1-t) * b**t`，而 JS 的 `**` 走 V8 的 `ieee754::pow`——那是 fdlibm
# e_pow.c 的移植，"几乎正确舍入但不是正确舍入"。本机的 glibc pow 是正确舍入的，
# 两边会在最后 1~2 个 ULP 上分歧：`level_weights(lv)` 1~200 级 1000 个数里有 77 个
# 不一致（相对误差 ~1e-16）。为了让权重与浏览器**逐个浮点相等**，这里把 V8 的
# `pow`（`src/base/ieee754.cc`，12.4 分支）原样搬过来，只在 `original_level_weights`
# 里使用；`tests/test_level.py` 用 1~200 级逐一比对守着这一点。
# ---------------------------------------------------------------------------

def _i32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def _words(x: float) -> tuple[int, int]:
    """`EXTRACT_WORDS(hx,lx,x)`：高 32 位（有符号）+ 低 32 位（无符号）。"""
    bits = struct.unpack('<Q', struct.pack('<d', x))[0]
    return _i32(bits >> 32), bits & 0xFFFFFFFF


def _from_words(hi: int, lo: int) -> float:
    bits = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
    return struct.unpack('<d', struct.pack('<Q', bits))[0]


def _set_high(x: float, hi: int) -> float:
    """`SET_HIGH_WORD(x,hi)`。"""
    return _from_words(hi, _words(x)[1])


def _set_low(x: float, lo: int) -> float:
    """`SET_LOW_WORD(x,lo)`。"""
    return _from_words(_words(x)[0], lo)


def _js_exp(x: float) -> float:
    """V8 `ieee754::exp`（fdlibm `e_exp.c`）的逐位移植，= JS 的 `Math.exp`。"""
    one = 1.0
    halF = (0.5, -0.5)
    o_threshold = 7.09782712893383973096e+02
    u_threshold = -7.45133219101941108420e+02
    ln2HI = (6.93147180369123816490e-01, -6.93147180369123816490e-01)
    ln2LO = (1.90821492927058770002e-10, -1.90821492927058770002e-10)
    invln2 = 1.44269504088896338700e+00
    P1 = 1.66666666666666019037e-01
    P2 = -2.77777777770155933842e-03
    P3 = 6.61375632143793436117e-05
    P4 = -1.65339022054652515390e-06
    P5 = 4.13813679705723846039e-08
    E = 2.718281828459045
    huge = 1.0e+300
    twom1000 = 9.33263618503218878990e-302
    two1023 = 8.988465674311579539e307

    hx, lx = _words(x)
    xsb = (hx >> 31) & 1
    hx &= 0x7FFFFFFF
    hi = lo = 0.0
    k = 0
    if hx >= 0x40862E42:                 # |x| >= 709.78…
        if hx >= 0x7FF00000:
            if ((hx & 0xFFFFF) | lx) != 0:
                return x + x               # NaN
            return x if xsb == 0 else 0.0  # exp(±inf)
        if x > o_threshold:
            return huge * huge
        if x < u_threshold:
            return twom1000 * twom1000
    if hx > 0x3FD62E42:                  # |x| > 0.5 ln2
        if hx < 0x3FF0A2B2:              # 且 |x| < 1.5 ln2
            if x == 1.0:
                return E
            hi = x - ln2HI[xsb]
            lo = ln2LO[xsb]
            k = 1 - xsb - xsb
        else:
            k = int(invln2 * x + halF[xsb])   # C 的 (int) 是向零截断
            t = float(k)
            hi = x - t * ln2HI[0]
            lo = t * ln2LO[0]
        x = hi - lo
    elif hx < 0x3E300000:                # |x| < 2**-28
        if huge + x > one:
            return one + x
    else:
        k = 0
    t = x * x
    if k >= -1021:
        twopk = _from_words(0x3FF00000 + _i32((k << 20) & 0xFFFFFFFF), 0)
    else:
        twopk = _from_words(0x3FF00000 + _i32(((k + 1000) << 20) & 0xFFFFFFFF), 0)
    c = x - t * (P1 + t * (P2 + t * (P3 + t * (P4 + t * P5))))
    if k == 0:
        return one - ((x * c) / (c - 2.0) - x)
    y = one - ((lo - (x * c) / (2.0 - c)) - hi)
    if k >= -1021:
        if k == 1024:
            return y * 2.0 * two1023
        return y * twopk
    return y * twopk * twom1000


def _js_expm1(x: float) -> float:
    """V8 `ieee754::expm1`（fdlibm `s_expm1.c`）的逐位移植，= JS 的 `Math.expm1`。"""
    one = 1.0
    tiny = 1.0e-300
    o_threshold = 7.09782712893383973096e+02
    ln2_hi = 6.93147180369123816490e-01
    ln2_lo = 1.90821492927058770002e-10
    invln2 = 1.44269504088896338700e+00
    Q1 = -3.33333333333331316428e-02
    Q2 = 1.58730158725481460165e-03
    Q3 = -7.93650757867487942473e-05
    Q4 = 4.00821782732936239552e-06
    Q5 = -2.01099218183624371326e-07
    huge = 1.0e+300
    two1023 = 8.98846567431158e+307

    hx, low = _words(x)
    xsb = hx & _i32(0x80000000)
    hx &= 0x7FFFFFFF
    hi = lo = c = 0.0
    k = 0
    if hx >= 0x4043687A:                      # |x| >= 56*ln2
        if hx >= 0x40862E42:                  # |x| >= 709.78…
            if hx >= 0x7FF00000:
                if ((hx & 0xFFFFF) | low) != 0:
                    return x + x
                return x if xsb == 0 else -1.0
            if x > o_threshold:
                return huge * huge
        if xsb != 0:
            if x + tiny < 0.0:
                return tiny - one
    if hx > 0x3FD62E42:                       # |x| > 0.5 ln2
        if hx < 0x3FF0A2B2:                   # 且 |x| < 1.5 ln2
            if xsb == 0:
                hi = x - ln2_hi
                lo = ln2_lo
                k = 1
            else:
                hi = x + ln2_hi
                lo = -ln2_lo
                k = -1
        else:
            k = int(invln2 * x + (0.5 if xsb == 0 else -0.5))
            t = float(k)
            hi = x - t * ln2_hi
            lo = t * ln2_lo
        x = hi - lo
        c = (hi - x) - lo
    elif hx < 0x3C900000:                     # |x| < 2**-54
        t = huge + x
        return x - (t - (huge + x))
    else:
        k = 0
    hfx = 0.5 * x
    hxs = x * hfx
    r1 = one + hxs * (Q1 + hxs * (Q2 + hxs * (Q3 + hxs * (Q4 + hxs * Q5))))
    t = 3.0 - r1 * hfx
    e = hxs * ((r1 - t) / (6.0 - x * t))
    if k == 0:
        return x - (x * e - hxs)
    twopk = _from_words(0x3FF00000 + _i32((k << 20) & 0xFFFFFFFF), 0)
    e = (x * (e - c) - c)
    e -= hxs
    if k == -1:
        return 0.5 * (x - e) - 0.5
    if k == 1:
        if x < -0.25:
            return -2.0 * (e - (x + 0.5))
        return one + 2.0 * (x - e)
    if k <= -2 or k > 56:
        y = one - (e - x)
        if k == 1024:
            y = y * 2.0 * two1023
        else:
            y = y * twopk
        return y - one
    t = one
    if k < 20:
        t = _set_high(t, 0x3FF00000 - (0x200000 >> k))
        y = t - (e - x)
        y = y * twopk
    else:
        t = _set_high(t, (0x3FF - k) << 20)
        y = x - (e + t)
        y += one
        y = y * twopk
    return y


def _js_pow(x: float, y: float) -> float:
    """V8 `ieee754::pow`（fdlibm `e_pow.c`）的逐位移植，= JS 的 `x ** y`。"""
    bp = (1.0, 1.5)
    dp_h = (0.0, 5.84962487220764160156e-01)
    dp_l = (0.0, 1.35003920212974897128e-08)
    zero, one, two = 0.0, 1.0, 2.0
    two53 = 9007199254740992.0
    huge, tiny = 1.0e300, 1.0e-300
    # (3/2)*(log(x)-2s-2/3*s**3) 的多项式系数
    L1 = 5.99999999999994648725e-01
    L2 = 4.28571428578550184252e-01
    L3 = 3.33333329818377432918e-01
    L4 = 2.72728123808534006489e-01
    L5 = 2.30660745775561754067e-01
    L6 = 2.06975017800338417784e-01
    P1 = 1.66666666666666019037e-01
    P2 = -2.77777777770155933842e-03
    P3 = 6.61375632143793436117e-05
    P4 = -1.65339022054652515390e-06
    P5 = 4.13813679705723846039e-08
    lg2 = 6.93147180559945286227e-01
    lg2_h = 6.93147182464599609375e-01
    lg2_l = -1.90465429995776804525e-09
    ovt = 8.0085662595372944372e-0017
    cp = 9.61796693925975554329e-01
    cp_h = 9.61796700954437255859e-01
    cp_l = -7.02846165095275826516e-09
    ivln2 = 1.44269504088896338700e+00
    ivln2_h = 1.44269502162933349609e+00
    ivln2_l = 1.92596299112661746887e-08

    hx, lx = _words(x)
    hy, ly = _words(y)
    ix = hx & 0x7FFFFFFF
    iy = hy & 0x7FFFFFFF

    if (iy | ly) == 0:                      # y==0：x**0 = 1
        return one
    if (ix > 0x7FF00000 or (ix == 0x7FF00000 and lx != 0)
            or iy > 0x7FF00000 or (iy == 0x7FF00000 and ly != 0)):
        return x + y                        # NaN

    # x<0 时判断 y 是不是奇整数：0=不是整数 1=奇 2=偶
    yisint = 0
    if hx < 0:
        if iy >= 0x43400000:
            yisint = 2
        elif iy >= 0x3FF00000:
            k = (iy >> 20) - 0x3FF
            if k > 20:
                j = ly >> (52 - k)
                if ((j << (52 - k)) & 0xFFFFFFFF) == ly:
                    yisint = 2 - (j & 1)
            elif ly == 0:
                j = iy >> (20 - k)
                if ((j << (20 - k)) & 0xFFFFFFFF) == (iy & 0xFFFFFFFF):
                    yisint = 2 - (j & 1)

    if ly == 0:                             # y 的特殊值
        if iy == 0x7FF00000:
            if ((ix - 0x3FF00000) | lx) == 0:
                return y - y
            if ix >= 0x3FF00000:
                return y if hy >= 0 else zero
            return -y if hy < 0 else zero
        if iy == 0x3FF00000:
            return one / x if hy < 0 else x
        if hy == 0x40000000:
            return x * x
        if hy == 0x3FE00000:
            if hx >= 0:
                return math.sqrt(x)

    ax = abs(x)
    if lx == 0:                             # x 的特殊值（±0 / ±inf / ±1）
        if ix == 0x7FF00000 or ix == 0 or ix == 0x3FF00000:
            z = ax
            if hy < 0:
                z = one / z
            if hx < 0:
                if ((ix - 0x3FF00000) | yisint) == 0:
                    return _from_words(0x7FF80000, 0)
                if yisint == 1:
                    z = -z
            return z

    n = (hx >> 31) + 1
    if (n | yisint) == 0:                   # (x<0)**(非整数) = NaN
        return _from_words(0x7FF80000, 0)

    s = one
    if (n | (yisint - 1)) == 0:
        s = -one

    if iy > 0x41E00000:                     # |y| 很大
        if iy > 0x43F00000:                 # |y| > 2**64：必然上/下溢
            if ix <= 0x3FEFFFFF:
                return huge * huge if hy < 0 else tiny * tiny
            if ix >= 0x3FF00000:
                return huge * huge if hy > 0 else tiny * tiny
        if ix < 0x3FEFFFFF:
            return s * huge * huge if hy < 0 else s * tiny * tiny
        if ix > 0x3FF00000:
            return s * huge * huge if hy > 0 else s * tiny * tiny
        # |1-x| <= 2**-20：log(x) 用 x-x^2/2+x^3/3-x^4/4 就够
        t = ax - one
        w = (t * t) * (0.5 - t * (0.3333333333333333333333 - t * 0.25))
        u = ivln2_h * t
        v = t * ivln2_l - w * ivln2
        t1 = u + v
        t1 = _set_low(t1, 0)
        t2 = v - (t1 - u)
    else:
        n = 0
        if ix < 0x00100000:                 # 次正规数
            ax *= two53
            n -= 53
            ix = _words(ax)[0]
        n += (ix >> 20) - 0x3FF
        j = ix & 0x000FFFFF
        ix = j | 0x3FF00000                 # 规格化
        if j <= 0x3988E:
            k = 0                           # |x| < sqrt(3/2)
        elif j < 0xBB67A:
            k = 1                           # |x| < sqrt(3)
        else:
            k = 0
            n += 1
            ix -= 0x00100000
        ax = _set_high(ax, ix)
        # ss = s_h+s_l = (x-1)/(x+1) 或 (x-1.5)/(x+1.5)
        u = ax - bp[k]
        v = one / (ax + bp[k])
        ss = u * v
        s_h = _set_low(ss, 0)
        t_h = _set_high(zero, ((ix >> 1) | 0x20000000) + 0x00080000 + (k << 18))
        t_l = ax - (t_h - bp[k])
        s_l = v * ((u - s_h * t_h) - s_h * t_l)
        # log(ax)
        s2 = ss * ss
        r = s2 * s2 * (L1 + s2 * (L2 + s2 * (L3 + s2 * (L4 + s2 * (L5 + s2 * L6)))))
        r += s_l * (s_h + ss)
        s2 = s_h * s_h
        t_h = 3.0 + s2 + r
        t_h = _set_low(t_h, 0)
        t_l = r - ((t_h - 3.0) - s2)
        # u+v = ss*(1+...)
        u = s_h * t_h
        v = s_l * t_h + t_l * ss
        # 2/(3log2)*(ss+...)
        p_h = u + v
        p_h = _set_low(p_h, 0)
        p_l = v - (p_h - u)
        z_h = cp_h * p_h
        z_l = cp_l * p_h + p_l * cp + dp_l[k]
        # log2(ax) = n + dp_h + z_h + z_l
        t = float(n)
        t1 = ((z_h + z_l) + dp_h[k]) + t
        t1 = _set_low(t1, 0)
        t2 = z_l - (((t1 - t) - dp_h[k]) - z_h)

    # 把 y 拆成 y1+y2，算 (y1+y2)*(t1+t2)
    y1 = _set_low(y, 0)
    p_l = (y - y1) * t1 + y * t2
    p_h = y1 * t1
    z = p_l + p_h
    j, i = _words(z)
    if j >= 0x40900000:                              # z >= 1024
        if ((j - 0x40900000) | i) != 0:
            return s * huge * huge
        if p_l + ovt > z - p_h:
            return s * huge * huge
    elif (j & 0x7FFFFFFF) >= 0x4090CC00:             # z <= -1075
        if ((j - _i32(0xC090CC00)) | i) != 0:
            return s * tiny * tiny
        if p_l <= z - p_h:
            return s * tiny * tiny

    # 算 2**(p_h+p_l)
    i = j & 0x7FFFFFFF
    k = (i >> 20) - 0x3FF
    n = 0
    if i > 0x3FE00000:                               # |z| > 0.5：取 n = [z+0.5]
        n = j + (0x00100000 >> (k + 1))
        k = ((n & 0x7FFFFFFF) >> 20) - 0x3FF
        t = _set_high(zero, n & (~(0x000FFFFF >> k) & 0xFFFFFFFF))
        n = ((n & 0x000FFFFF) | 0x00100000) >> (20 - k)
        if j < 0:
            n = -n
        p_h -= t
    t = _set_low(p_l + p_h, 0)
    u = t * lg2_h
    v = (p_l - (t - p_h)) * lg2 + t * lg2_l
    z = u + v
    w = v - (z - u)
    t = z * z
    t1 = z - t * (P1 + t * (P2 + t * (P3 + t * (P4 + t * P5))))
    r = (z * t1) / ((t1 - two) - (w + z * w))
    z = one - (r - z)
    shift = _i32((n << 20) & 0xFFFFFFFF)             # C：把 (uint32)n<<20 当 int32 用
    j = _words(z)[0] + shift
    if (j >> 20) <= 0:
        z = math.ldexp(z, n)                         # 次正规输出（scalbn 等价）
    else:
        z = _set_high(z, j)
    return s * z


def original_level_weights(lv: int) -> list[float]:
    """原版 `originalLevelWeights(lv)`：`LEVEL_START` 与 `LEVEL_FULL` 的指数插值。

    `k=.045`、`t=(1-exp(-k*(lv-1)))/(1-exp(-k*(REFERENCE-1)))`，
    每档权重 = `start**(1-t) * full**t`。注意 1 级时 t=0（取 start），
    参考等级时 t=1（取 full）——原版这两个表在数值上相同，所以这一支实际是常数。
    """
    k = 0.045
    t = (1 - _js_exp(-k * (lv - 1))) / (1 - _js_exp(-k * (LEVEL_REFERENCE - 1)))
    return [_js_pow(a, 1 - t) * _js_pow(b, t) for a, b in zip(LEVEL_START, LEVEL_FULL)]


def weight_shares(weights) -> list[float]:
    """原版 `weightShares`：权重归一化成份额（总和为 1）。"""
    total = sum(weights)
    return [w / total for w in weights]


LEVEL_REFERENCE_SHARES = weight_shares(LEVEL_FULL)
LEVEL_NEXT_SHARES = weight_shares(original_level_weights(LEVEL_REFERENCE + 1))


def _build_high_level_curves() -> list[dict]:
    """原版 `HIGH_LEVEL_CURVES`：从 100 级份额出发、以 101 级的斜率收敛到 target。"""
    curves = []
    for i, target in enumerate(_HIGH_TARGETS):
        tier = i + 2
        start = LEVEL_REFERENCE_SHARES[tier]
        gap = target - start
        # 保持 100→101 的原始第一步，然后按指数逼近 target
        rate = math.log1p(-(LEVEL_NEXT_SHARES[tier] - start) / gap)
        curves.append({'start': start, 'gap': gap, 'rate': rate})
    return curves


HIGH_LEVEL_CURVES = _build_high_level_curves()


def level_weights(lv: int) -> list[float]:
    """原版 `levelWeights(lv)`：该等级下 5 档稀有度的抽取权重（N/R/SR/SSR/UR）。

    1~100 级直接用 `original_level_weights`；101 级以上把 N 的份额让给 SSR/SSR+/UR
    三条收敛曲线（R 的份额固定不动）。
    """
    weights = original_level_weights(lv)
    extra = lv - LEVEL_REFERENCE
    if extra <= 0:
        return weights
    rare = weight_shares(weights)[1]
    high = [curve['start'] - curve['gap'] * _js_expm1(curve['rate'] * extra)
            for curve in HIGH_LEVEL_CURVES]
    return [1 - rare - sum(high), rare, *high]


def apply_level(level_or_lv) -> list[float]:
    """原版 `applyLevel()` 的纯函数版：返回该等级下应当写进 `BASE_CARD_WEIGHTS` 的 5 个权重。

    原版是 `BASE_CARD_WEIGHTS.splice(0,5,...levelWeights(save.level.lv))`（就地改写全局
    权重表）；本移植不碰全局状态，直接把新权重交回去，由调用方/抽卡模块自己保存。
    """
    lv = level_or_lv['lv'] if isinstance(level_or_lv, dict) else level_or_lv
    return level_weights(int(lv))


def charge_for(tier) -> int:
    """原版 `LEVEL_CHARGE[tier] ?? 0`：该稀有度一张卡贡献的充能格数。"""
    if isinstance(tier, bool) or not isinstance(tier, int):
        return 0
    return LEVEL_CHARGE[tier] if 0 <= tier < len(LEVEL_CHARGE) else 0


def exp_for_cards(tiers) -> int:
    """开出一批卡获得的"经验"（= 充能格数之和，原版规则：N/R/SR/SSR/UR = 1/2/5/10/50）。"""
    return sum(charge_for(tier) for tier in tiers)


def apply_exp(level_state: dict, tiers) -> dict:
    """推进经验/充能，返回新的等级状态与升级信息。

    `level_state` 形如 `{'lv': int, 'charge': int, 'tints': list[int]}`（与原版存档一致）。

    逐字复刻原版 `gainExp(tier)`：

        const up=()=>{L.charge=0;L.lv++;L.tints=[];save.chests++;};
        for(let n=LEVEL_CHARGE[tier]??0;n>0;n--){if(L.charge>=LEVEL_CELLS)up();L.charge++;L.tints.push(tier);}
        if(L.charge>=LEVEL_CELLS)up();

    返回 `{'lv','charge','tints','chests','levels','exp'}`：
    前三个键就是新的 `save.level`，`chests` 是这次新掉的宝箱数，`levels` 是升了几级，
    `exp` 是这批卡带来的充能格数（= `exp_for_cards(tiers)`）。
    """
    lv = int(level_state['lv'])
    charge = int(level_state['charge'])
    tints = list(level_state.get('tints') or [])
    chests = 0

    def up() -> None:
        nonlocal lv, charge, tints, chests
        charge = 0
        lv += 1
        tints = []
        chests += 1       # 每升一级掉一个宝箱

    for tier in tiers:
        for _ in range(charge_for(tier)):
            if charge >= LEVEL_CELLS:
                up()
            charge += 1
            tints.append(tier)
    if charge >= LEVEL_CELLS:
        up()
    return {
        'lv': lv,
        'charge': charge,
        'tints': tints,
        'chests': chests,
        'levels': chests,
        'exp': exp_for_cards(tiers),
    }
