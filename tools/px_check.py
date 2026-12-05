#!/usr/bin/env python3
"""像素场景全量抽样校验：Python 移植 vs 原版（Node 黄金基准）。

用法（在任意目录都可跑）：

    cd /home/dsh/100cards/dev/tools && python3 px_check.py
    python3 px_check.py --count 600 --verbose      # 更多样本 / 打印每个失败样本
    python3 px_check.py --figures                  # 同时校验 pxFigure / pxCulture 返回值

做的事：
1. 组装样本 (id, age)：特殊 id + 每个文化键的定点样本 + 名人（people.json 行首 id）
   配合 maxAge 的 0.3/0.5/0.7/0.9 + 随机普通 id；
2. 用 `ref_harness.mjs --serve` 取每个样本的 snapshot 与 scene（sha/hex）；
3. 用 `render/px_scene.py` 算出 `paint(build_scene(person), 0)` 的 sha256 比对；
4. 打印按文化键统计的一致率；不一致时打印第一个样本的 id/age 与差异像素坐标。

退出码：全部一致 0，否则 1。
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))          # /home/dsh/100cards
PLUGIN = os.path.join(ROOT, 'elainabot', 'plugins', 'bcards100')
PACKDATA = os.path.join(PLUGIN, 'packdata')
HARNESS = os.path.join(HERE, 'ref_harness.mjs')

sys.path.insert(0, os.path.join(ROOT, 'elainabot'))
from plugins.bcards100.render import px_scene  # noqa: E402

CHIANG_ID = 88202537867
BUFFETT_ID = 100_000_000_001
Q9458_ID = 56415250727      # 穆罕默德：原版故意不画人物（absent 分支）
Q8581_ID = 68021060431      # 萨拉丁：持扇子

# 文化键 → 定点样本：保证 27 种场景（含 republic / andes / oceania / modernRural）都被覆盖
COVERAGE = {
    'stone': [(1, 240), (203905759, 300), (97356746, 402)],
    'china': [(45571033941, 98), (39411709888, 135), (7, 120)],
    'qing': [(80760037447, 307), (88198835236, 19)],
    'republic': [(86016541883, 1080), (CHIANG_ID, 516), (86307028254, 816)],
    'korea': [(76677766974, 668), (42568096637, 162), (89474159962, 216)],
    'japan': [(60636256057, 188), (62410232677, 124), (86329594932, 984)],
    'india': [(56397074188, 29), (53317658727, 966)],
    'seasia': [(56306707768, 37), (69708672814, 204)],
    'mesopotamia': [(18735270799, 975), (27616988692, 3)],
    'persia': [(49262887489, 952), (65633830633, 409)],
    'arab': [(54584306206, 18), (68245545582, 983)],
    'ottoman': [(86738780502, 250), (85312384834, 963)],
    'swahili': [(76523983747, 448), (78751268469, 738)],
    'eastafrica': [(67513126874, 623), (65011698125, 137)],
    'westafrica': [(83783438868, 912), (65580185120, 246)],
    'egypt': [(22334993752, 384), (23549495232, 824)],
    'classical': [(37258451187, 22), (44169791659, 62)],
    'medieval': [(71058997037, 454), (76287197082, 37)],
    'renaissance': [(76732778829, 1037), (76735996775, 144)],
    'georgian': [(82853711930, 28), (81164081616, 659)],
    'victorian': [(83221372689, 756), (87439002340, 85)],
    'interwar': [(87099687615, 632), (89930130070, 113)],
    'modern': [(99808198908, 1021), (92878498329, 606)],
    'modernRural': [(93801984563, 1085), (94671037641, 578)],
    'mesoamerica': [(74483555152, 196), (53802016980, 471)],
    'andes': [(47235995027, 242), (61008751313, 80)],
    'oceania': [(71731827462, 392), (81707890347, 1010)],
}

SPECIAL = [(1, 240), (2, 100), (3, 400), (12345, 300), (987654321, 200),
           (5_000_000_000, 120), (42_424_242, 500), (99_999_999_999, 700),
           (CHIANG_ID, 600), (BUFFETT_ID, 480), (Q9458_ID, 300), (Q8581_ID, 400)]


def query(cmds: list[tuple[str, tuple]]) -> list[dict]:
    """一次 Node 进程跑多条命令（比一条一进程快一个数量级）。"""
    payload = '\n'.join(json.dumps({'cmd': c, 'args': list(a)}, ensure_ascii=False)
                        for c, a in cmds) + '\n'
    proc = subprocess.run(['node', HARNESS, '--serve'], cwd=HERE, input=payload,
                          capture_output=True, text=True)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    if len(lines) != len(cmds):
        raise SystemExit(f'harness 输出行数不符（{len(lines)}/{len(cmds)}）：{proc.stderr[-2000:]}')
    return [json.loads(ln) for ln in lines]


def build_samples(count: int, seed: int = 20261205) -> list[tuple[int, int]]:
    """组装样本：定点覆盖 + 特殊 id + 名人 + 随机普通人。"""
    samples: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()

    def add(pid: int, age: int) -> None:
        key = (pid, int(age))
        if key not in seen:
            seen.add(key)
            samples.append(key)

    for pairs in COVERAGE.values():
        for pid, age in pairs:
            add(pid, age)
    for pid, age in SPECIAL:
        add(pid, age)

    people = json.load(open(os.path.join(PACKDATA, 'people.json'), encoding='utf-8'))
    ids = [row[0] for row in people]
    rnd = random.Random(seed)
    # 名人：先拿 maxAge，再按比例取年龄
    stride = max(1, len(ids) // max(1, count // 4))
    picks = ids[::stride][:max(1, count // 4)]
    for pid, sn in zip(picks, query([('snapshot', (p, 0)) for p in picks])):
        if 'error' in sn:
            continue
        maxAge = sn['maxAge']
        for k in (.3, .5, .7, .9):
            add(pid, int(maxAge * k))
    # 普通人
    while len(samples) < count:
        pid = rnd.choice([rnd.randint(1, 10 ** 9), rnd.randint(1, 10 ** 11)])
        age = rnd.choice([rnd.randint(0, 200), rnd.randint(50, 800), rnd.randint(400, 1200)])
        add(pid, age)
    return samples


def diff_pixels(mine: bytes, ref: bytes) -> list[tuple[int, int, tuple, tuple]]:
    out = []
    for i in range(0, len(ref), 4):
        if mine[i:i + 4] != ref[i:i + 4]:
            px = i // 4
            out.append((px % px_scene.PX_W, px // px_scene.PX_W,
                        tuple(mine[i:i + 4]), tuple(ref[i:i + 4])))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description='像素场景全量抽样校验（Python vs 原版）')
    ap.add_argument('--count', type=int, default=400, help='样本总数（默认 400）')
    ap.add_argument('--batch', type=int, default=100, help='每批喂给 harness 的样本数')
    ap.add_argument('--seed', type=int, default=20261205, help='随机普通人抽样种子')
    ap.add_argument('--figures', action='store_true', help='同时校验 pxFigure / pxCulture')
    ap.add_argument('--verbose', action='store_true', help='打印每个失败样本')
    args = ap.parse_args()

    samples = build_samples(args.count, args.seed)
    ok = 0
    fails: list[tuple] = []
    cult_ok: collections.Counter = collections.Counter()
    cult_n: collections.Counter = collections.Counter()
    fig_fail = 0
    cult_fail = 0
    for start in range(0, len(samples), args.batch):
        chunk = samples[start:start + args.batch]
        cmds: list[tuple[str, tuple]] = []
        for pid, age in chunk:
            cmds.append(('snapshot', (pid, age)))
            cmds.append(('scene', (pid, age)))
            if args.figures:
                cmds.append(('figure', (pid, age)))
                cmds.append(('culture', (pid, age)))
        res = query(cmds)
        step = 4 if args.figures else 2
        for i, (pid, age) in enumerate(chunk):
            person = res[i * step]
            ref = res[i * step + 1]
            if 'error' in person or 'error' in ref:
                fails.append((pid, age, 'ERROR', str(person)[:120], str(ref)[:120]))
                continue
            cult = px_scene.culture(person)
            cult_n[cult] += 1
            scene = px_scene.build_scene(person)
            data = px_scene.paint(scene, 0)
            sha = hashlib.sha256(bytes(data)).hexdigest()
            if sha == ref['sha']:
                ok += 1
                cult_ok[cult] += 1
            else:
                diffs = diff_pixels(bytes(data), bytes.fromhex(ref['hex']))
                fails.append((pid, age, cult, person.get('profile'), person.get('year'),
                              len(diffs), diffs[:8]))
            if args.figures:
                mine_fig = px_scene.figure(person)
                if json.loads(json.dumps(mine_fig, ensure_ascii=False)) != res[i * step + 2]:
                    fig_fail += 1
                    fails.append((pid, age, 'FIGURE', '', '', 0, []))
                if cult != res[i * step + 3]:
                    cult_fail += 1
                    fails.append((pid, age, 'CULTURE', cult, res[i * step + 3], 0, []))

    print(f'样本 {len(samples)}：位图一致 {ok}/{len(samples)} = {ok / len(samples) * 100:.2f}%')
    print('按文化键：')
    for cult in sorted(cult_n):
        flag = '' if cult_ok[cult] == cult_n[cult] else '   <-- 有失败'
        print(f'  {cult:14s} {cult_ok[cult]:3d}/{cult_n[cult]:3d}{flag}')
    if args.figures:
        print(f'pxFigure 不一致 {fig_fail}，pxCulture 不一致 {cult_fail}')
    if fails:
        print(f'\n失败样本 {len(fails)} 个，前 10 条：')
        for f in fails[:10 if not args.verbose else len(fails)]:
            print('  ', f)
        return 1
    print('\n全部一致 ✔')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
