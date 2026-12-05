"""卡包图批量导出 / 对照工具。

三种用法（都在仓库根目录跑，或用绝对路径）::

    python3 dev/tools/pack_image_check.py                # 导出 89 种卡包 + overview.png
    python3 dev/tools/pack_image_check.py --compare      # 与原版逐 op 对照（需要 node）
    python3 dev/tools/pack_image_check.py --timing       # 冷渲染耗时（性能目标 < 120ms）

导出目录：``dev/preview/packs/<key>.png``（正面 312×450）与
``dev/preview/packs/<key>_back.png``（背面），总览图 ``dev/preview/packs/overview.png``。

``--compare`` 的对照方式：``dev/tools/packart_ref.mjs`` 用一个"最小 canvas 2D shim"
在 Node 里跑原版 ``paintLabel``，把每次 fill / stroke / fillRect / fillText / 渐变
按**最终像素坐标**记下来；Python 侧 ``Canvas(record=True)`` 用完全相同的格式记录。
两边把 op 流拆成"图元"（每条子路径一条），按 颜色/透明度/线宽/外接矩形/面积 做
带容差的贪心配对，输出缺失与多余项。文字宽度分两趟交换：先让 Node 记录它
measureText 了哪些 (字号, 文本)，再用 Python 真实 Archive 字体算好宽度喂回去，
这样排版也和原版一致。
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(ROOT, 'elainabot', 'plugins', 'bcards100')
if PLUGIN not in sys.path:
    sys.path.insert(0, PLUGIN)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from elainabot.plugins.bcards100.render import fonts, pack_image  # noqa: E402
from PIL import Image  # noqa: E402

OUT_DIR = os.path.join(ROOT, 'dev', 'preview', 'packs')
REF_SCRIPT = os.path.join(ROOT, 'dev', 'tools', 'packart_ref.mjs')
WIDTH = 312

# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------


def export_all(width=WIDTH, with_back=False):
    os.makedirs(OUT_DIR, exist_ok=True)
    keys = list(pack_image.PACK_KINDS)
    images = []
    started = time.perf_counter()
    for key in keys:
        png = pack_image.render_pack(key, width)
        with open(os.path.join(OUT_DIR, f'{key}.png'), 'wb') as fp:
            fp.write(png)
        if with_back:
            with open(os.path.join(OUT_DIR, f'{key}_back.png'), 'wb') as fp:
                fp.write(pack_image.render_pack(key, width, back=True))
        images.append((key, png))
    elapsed = time.perf_counter() - started
    # 总览图：8 列，每格等比缩到 156×225
    cols = 8
    thumb_w = 156
    thumb_h = int(round(thumb_w * 450 / 312.0))
    pad = 8
    label_h = 16
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new('RGB', (cols * (thumb_w + pad) + pad,
                              rows * (thumb_h + label_h + pad) + pad), (12, 13, 22))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)
    name_font = fonts.font(11, 'bold')
    for index, (key, png) in enumerate(images):
        row, col = divmod(index, cols)
        x = pad + col * (thumb_w + pad)
        y = pad + row * (thumb_h + label_h + pad)
        import io
        thumb = Image.open(io.BytesIO(png)).convert('RGB').resize((thumb_w, thumb_h), Image.LANCZOS)
        sheet.paste(thumb, (x, y))
        label = pack_image.pack_kind(key).get('name') or key
        fonts.draw_text(draw, (x + thumb_w / 2.0, y + thumb_h + label_h * 0.55), label,
                        name_font, (222, 230, 245), 'ma', valign='middle')
    sheet.save(os.path.join(OUT_DIR, 'overview.png'), format='PNG', compress_level=3)
    print(f'导出 {len(images)} 种卡包 → {OUT_DIR}')
    print(f'  总览图 overview.png（{sheet.width}×{sheet.height}）')
    print(f'  合计耗时 {elapsed * 1000:.0f}ms（含首张的地球纹理/球面模板预热）')


# ---------------------------------------------------------------------------
# 与原版逐 op 对照
# ---------------------------------------------------------------------------

_NUM = re.compile(r'-?\d+\.?\d*(?:e-?\d+)?')
_CJK = re.compile(r'[\u2e80-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]')


def _norm_color(value):
    """颜色归一成 (kind, r, g, b, alpha)：跨语言比较用，alpha 只比到两位。"""
    if value is None:
        return None
    text = str(value).replace(' ', '')
    if text.startswith('#'):
        body = text[1:]
        if len(body) == 3:
            body = ''.join(c * 2 for c in body)
        if len(body) == 8:
            return ('rgba', int(body[0:2], 16), int(body[2:4], 16), int(body[4:6], 16),
                    round(int(body[6:8], 16) / 255.0, 2))
        return ('rgba', int(body[0:2], 16), int(body[2:4], 16), int(body[4:6], 16), 1.0)
    if text in ('linear', 'radial'):
        return (text,)
    values = [float(v) for v in _NUM.findall(text)]
    if len(values) >= 3:
        alpha = values[3] if len(values) > 3 else 1.0
        return ('rgba', int(round(values[0])), int(round(values[1])), int(round(values[2])),
                round(alpha, 2))
    return (text,)


def _norm_grad(grad):
    if not grad:
        return None
    stops = tuple((round(float(t), 3), _norm_color(c)) for t, c in grad['stops'])
    if grad['kind'] == 'linear':
        return ('L', tuple(round(v, 1) for v in grad['p0']),
                tuple(round(v, 1) for v in grad['p1']), stops)
    return ('R', tuple(round(v, 1) for v in grad['c1']),
            round(grad['r0'], 1), round(grad['r1'], 1), stops)


def _area(sub):
    total = 0.0
    for i in range(len(sub)):
        x1, y1 = sub[i]
        x2, y2 = sub[(i + 1) % len(sub)]
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _bbox(sub):
    xs = [p[0] for p in sub]
    ys = [p[1] for p in sub]
    return (min(xs), min(ys), max(xs), max(ys))


def _prims(ops):
    """op 流 → 可比较的图元列表：(签名, 外接矩形, 面积)。"""
    out = []
    for op in ops:
        kind = op['op']
        style = _norm_color(op.get('style'))
        grad = _norm_grad(op.get('grad'))
        alpha = round(float(op.get('alpha', 1) or 1), 2)
        if kind in ('fill', 'clip', 'stroke'):
            for sub in op.get('subs') or []:
                if len(sub) < 2:
                    continue
                base = [kind, style, grad, alpha,
                        op.get('rule') if kind != 'stroke' else None]
                if kind == 'stroke':
                    base.append(round(float(op.get('width', 1)), 2))
                out.append((tuple(base), _bbox(sub), _area(sub) if kind != 'stroke' else 0.0))
        elif kind in ('fillRect', 'strokeRect'):
            p = op['pts']
            sub = [p[0], [p[1][0], p[0][1]], p[1], [p[0][0], p[1][1]]]
            base = [kind, style, grad, alpha]
            if kind == 'strokeRect':
                base.append(round(float(op.get('width', 1)), 2))
            out.append((tuple(base), _bbox(sub), _area(sub)))
        elif kind in ('drawImage', 'globe'):
            out.append((('globe',), _bbox([op['pts'][0], op['pts'][0]]), 0.0))
        else:
            out.append((('text', kind, op.get('text'), style, op.get('align'),
                         op.get('baseline')), None, 0.0))
    return out


def _close_box(a, b, tol=2.0):
    if a is None or b is None:
        return a is b
    return len(a) == len(b) and all(abs(p - q) <= tol for p, q in zip(a, b))


def _match(a_items, b_items, tol=2.0):
    used = [False] * len(b_items)
    missing = []
    for prim in a_items:
        found = -1
        for index, other in enumerate(b_items):
            if used[index] or prim[0] != other[0]:
                continue
            if not _close_box(prim[1], other[1], tol):
                continue
            limit = max(3.0, abs(prim[2]) * 0.06)
            if abs(prim[2] - other[2]) > limit:
                continue
            found = index
            break
        if found < 0:
            missing.append(prim)
        else:
            used[found] = True
    extra = [item for index, item in enumerate(b_items) if not used[index]]
    return missing, extra


class RefSession:
    """一条常驻的 node 进程，走 stdin/stdout 的 JSON 行协议。"""

    def __init__(self, script=REF_SCRIPT):
        self.proc = subprocess.Popen(['node', script, '--serve'], cwd=os.path.dirname(script),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def call(self, cmd, *args):
        self.proc.stdin.write(json.dumps({'cmd': cmd, 'args': list(args)}) + '\n')
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('node 参考进程没有响应')
        return json.loads(line)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def _width_table(asks, px_scale):
    """把 Node 侧 measureText 请求过的 (字号, 文本) 换成真实字体宽度。"""
    table = {}
    for key in asks:
        raw_size, _, text = key.partition('|')
        try:
            size = float(raw_size)
        except ValueError:
            continue
        fontset = fonts.font(max(1, int(round(size * px_scale))), 'bold')
        table[key] = fonts.measure(fontset, text) / px_scale
    return table


def compare(keys=None, back=False, verbose=False):
    keys = keys or list(pack_image.PACK_KINDS)
    session = RefSession()
    try:
        # 第 1 趟：拿到 Node 记录里所有 measureText 请求
        for key in keys:
            session.call('record', key, back, WIDTH)
        asks = session.call('asks')
        session.call('widths', _width_table(asks, WIDTH / 104.0))
        bad = 0
        detail = []
        for key in keys:
            ref = session.call('record', key, back, WIDTH)
            canvas = pack_image.Canvas(WIDTH, int(round(WIDTH * 150 / 104.0)), ss=1, record=True)
            pack_image.paint_label(canvas, back, True, key)
            missing, extra = _match(_prims(ref['ops']), _prims(canvas.ops))
            detail.append((key, len(ref['ops']), len(canvas.ops), missing, extra))
            if missing or extra:
                bad += 1
        print(f'对照 {len(keys)} 种卡包（{"背面" if back else "正面"}）：'
              f'{len(keys) - bad} 完全一致，{bad} 有差异')
        for key, ref_ops, py_ops, missing, extra in detail:
            if not missing and not extra:
                continue
            print(f'  {key}: 原版 {ref_ops} op / Python {py_ops} op，'
                  f'缺 {len(missing)} 多 {len(extra)}')
            if verbose:
                for item in missing[:6]:
                    print('    - 缺', item[0][:5], item[1])
                for item in extra[:6]:
                    print('    + 多', item[0][:5], item[1])
        return detail
    finally:
        session.close()


# ---------------------------------------------------------------------------
# 性能
# ---------------------------------------------------------------------------


def timing(rounds=1):
    pack_image._earth_texture()
    pack_image._globe_template(23.9 * WIDTH / 104.0)
    pack_image.render_pack('women')  # 预热各种 LUT
    pack_image.clear_caches()
    rows = []
    for key in pack_image.PACK_KINDS:
        best = None
        for _ in range(rounds):
            pack_image.clear_caches()
            started = time.perf_counter()
            pack_image.render_pack(key, WIDTH)
            cost = (time.perf_counter() - started) * 1000
            best = cost if best is None else min(best, cost)
        rows.append((best, key))
    rows.sort()
    over = [(key, cost) for cost, key in rows if cost > 120]
    print(f'冷渲染 {len(rows)} 种卡包：最快 {rows[0][0]:.0f}ms（{rows[0][1]}），'
          f'最慢 {rows[-1][0]:.0f}ms（{rows[-1][1]}），'
          f'平均 {sum(r[0] for r in rows) / len(rows):.0f}ms')
    print(f'超过 120ms 的有 {len(over)} 种：{[(k, round(v)) for k, v in over]}')
    cached_started = time.perf_counter()
    for key in pack_image.PACK_KINDS:
        pack_image.render_pack(key, WIDTH)
    print(f'命中缓存时 {len(rows)} 张合计 {(time.perf_counter() - cached_started) * 1000:.1f}ms')


def main(argv):
    keys = [a for a in argv if not a.startswith('-')]
    if '--compare' in argv:
        back = '--back' in argv
        detail = compare(keys or None, back, verbose='-v' in argv)
        return 0 if all(not m and not e for _, _, _, m, e in detail) else 1
    if '--timing' in argv:
        timing()
        return 0
    export_all(WIDTH, with_back='--with-back' in argv)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
