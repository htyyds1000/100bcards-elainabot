#!/usr/bin/env python3
"""批量对比 Python 版愿望系统（`game/wishes.py`）与原版引擎（Node harness）。

用法（在 dev/tools 下运行）：

    python3 wish_check.py                  # 黄金基准：snapshot 的 wish/wishKind/wishId
    python3 wish_check.py --dense          # 加大样本（名人/普通人各 120 个 id）
    python3 wish_check.py --rewrite        # 额外校验 applyWish / availableWish / rememberWish

原理：原版 `snapshot()` 里的 `wish/wishKind/wishId` 就是 `wishFor(identity, age, year, attributes)`
的返回值，而 `attributes` 也由 `snapshot` 一并给出。所以只要拿原版的 identity + attributes
喂给 Python 侧，就能逐条对齐愿望本身，不受 attributes/abilities 模块进度影响。
`availableWish` / `applyWish` 不在 snapshot 链路上，由 `wish_ref.mjs` 单独导出后对比。

注意：`snapshot` 的 age 单位是**月**。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / 'elainabot'))

from plugins.bcards100.game import data  # noqa: E402
from plugins.bcards100.game.wishes import (  # noqa: E402
    FAMOUS_OWN_WISHES,
    FAMOUS_WISH_SPECIAL,
    HISTORICAL_WISH_FIXES,
    WISH_GROUPS,
    ZHANG_QIAN_ID,
    DAVID_RICARDO_ID,
    apply_wish,
    available_wish,
    remember_wish,
    wish_by_id,
    wish_for,
)

HARNESS = HERE / 'ref_harness.mjs'
HARNESS_RW = HERE / 'wish_ref.mjs'


class Harness:
    """一次 node 进程跑多轮请求，避免反复加载 5MB 引擎。"""

    def __init__(self, script: Path = HARNESS):
        self.proc = subprocess.Popen(
            ['node', str(script), '--serve'],
            cwd=str(HERE),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
        )

    def ask(self, cmd: str, *args):
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({'cmd': cmd, 'args': list(args)}, ensure_ascii=False) + '\n')
        self.proc.stdin.flush()
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ''
            raise RuntimeError(f'harness 退出：{err[:800]}')
        return json.loads(line)

    def close(self):
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=60)


def _lcg(seed: int):
    state = seed & 0x7FFFFFFF

    def nxt() -> int:
        nonlocal state
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        return state

    return nxt


def _wu_zetian_id() -> int | None:
    for row in data.HISTORICAL_ROWS:
        if len(row) > 14 and row[14] == 'Q9738':
            return row[0]
    return None


def special_ids() -> list[int]:
    """覆盖所有"特殊愿望分支"的 id：档案型名人、专属愿望、转折人生、纠正规则。"""
    ids = [int(x) for x in HISTORICAL_WISH_FIXES]
    ids += [int(x) for x in FAMOUS_OWN_WISHES]
    ids += [int(x) for x in FAMOUS_WISH_SPECIAL]
    ids += [int(x) for x in data.HISTORICAL_PROFILES]
    ids += [data.CHIANG_ID, ZHANG_QIAN_ID, DAVID_RICARDO_ID]
    wu = _wu_zetian_id()
    if wu:
        ids.append(wu)
    seen = set()
    out = []
    for pid in ids:
        if pid not in seen:
            seen.add(pid)
            out.append(pid)
    return out


def build_ids(ordinary: int, famous: int) -> list[int]:
    """名人与普通人混样的 id 列表（确定性，便于复现）。"""
    hist = [row[0] for row in data.HISTORICAL_ROWS]
    stride = max(1, len(hist) // famous)
    picked = hist[::stride][:famous]
    rnd = _lcg(20261205)
    plain = [1 + rnd() % 99_000_000_000 for _ in range(ordinary)]
    return special_ids() + picked + plain


def build_ages(max_age: int, index: int, dense: bool = False) -> list[int]:
    """每个 id 取若干月龄：中段、后段、末月，外加儿童/老年/6 岁分界。"""
    ages = [max(0, int(max_age * 0.35)), max(0, int(max_age * 0.75)), max_age]
    if index % 7 == 0:
        ages.append(min(max_age, 71))       # age<72 恒无愿望
    if index % 11 == 0:
        ages.append(min(max_age, 72))
    if index % 5 == 0:
        ages.append(min(max_age, 168))      # child 分界（14 岁）
    if index % 13 == 0:
        ages.append(min(max_age, 720))      # elder 分界（60 岁）
    if dense:
        for ratio in (0.02, 0.10, 0.20, 0.45, 0.60, 0.85, 0.97):
            ages.append(max(0, int(max_age * ratio)))
        for month in (167, 180, 216, 360, 400, 659, 660, 719):
            ages.append(min(max_age, month))
    return ages


def run_wish_targets(args) -> int:
    h = Harness()
    try:
        info = h.ask('info')
        missing = info.get('missing') or []
        if 'snapshot' in missing or 'identityOf' in missing:
            print('harness 无法提供 snapshot/identityOf：', missing, file=sys.stderr)
            return 2

        ids = build_ids(args.ordinary, args.famous)
        identities = [h.ask('identity', pid) for pid in ids]

        samples: list[tuple[dict, int]] = []
        for index, ident in enumerate(identities):
            for age in build_ages(ident['maxAge'], index, args.dense):
                samples.append((ident, age))
        if args.limit:
            samples = samples[: args.limit]

        # 一次 batch 拿全部 snapshot（每条的 attributes 就是原版喂给 wishFor 的那一份）
        persons = h.ask('batch', [[ident['id'], age] for ident, age in samples])
    finally:
        h.close()

    ok = 0
    bad: list[dict] = []
    results = []
    for (ident, age), person in zip(samples, persons):
        year = ident['birth'] + (ident['month'] + age) // 12
        wish = wish_for(ident, age, year, person['attributes'])
        mine = (wish['text'] if wish else None, wish['kind'] if wish else None, wish['id'] if wish else 0)
        # 原版对未满 6 岁的人返回 null，JSON 序列化后 wish/wishKind 两个键会整个消失
        truth = (person.get('wish'), person.get('wishKind'), person.get('wishId', 0))
        results.append({
            'id': ident['id'],
            'age': age,
            'year': year,
            'historical': bool(ident.get('historical')),
            'truth': truth,
            'mine': mine,
        })
        if mine == truth:
            ok += 1
        else:
            bad.append(results[-1])

    total = len(samples)
    rate = ok / total * 100 if total else 0.0
    print(f'[wishFor] 样本 {total}：一致 {ok}，不一致 {len(bad)}，一致率 {rate:.2f}%')
    _report(bad)
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
        print('明细已写入', args.json)
    return 0 if not bad else 1


def _report(bad: list[dict], limit: int = 15) -> None:
    for item in bad[:limit]:
        extra = f" sample={item['sample']}" if 'sample' in item else ''
        print(f"  ✗ id={item['id']} age={item.get('age')} year={item.get('year')}{extra}")
        print(f"    原版 {item['truth']}")
        print(f"    移植 {item['mine']}")


def run_rewrite(args) -> int:
    """对比 applyWish / availableWish / rememberWish（这三条不在 snapshot 链路上）。"""
    h_ref = Harness()
    h_rw = Harness(HARNESS_RW)
    rnd = _lcg(99881122)
    # 只用普通人（名人 wishKind 恒为 famous，availableWish 直接原样返回）
    ids = [1 + rnd() % 99_000_000_000 for _ in range(args.rewrite * 3)]
    try:
        identities = [h_ref.ask('identity', pid) for pid in ids]
        pairs = [(ident, max(0, ident['maxAge'] // 2)) for ident in identities]
        pairs += [(ident, ident['maxAge']) for ident in identities]
        persons = h_ref.ask('batch', [[ident['id'], age] for ident, age in pairs])
    finally:
        h_ref.close()

    # 只要凑够 rewrite 张"有非名人愿望"的卡
    usable = [(pair, person) for pair, person in zip(pairs, persons) if person.get('wishId') and person.get('wishKind') != 'famous'][: args.rewrite]

    ok = 0
    bad: list[dict] = []
    total = 0
    try:
        for (ident, age), person in usable:
            pool = WISH_GROUPS['variant-' + person['wishKind']]
            goal_siblings = [w['id'] for w in pool if w['goal'] == _goal_of(person['wishId'])][:3]
            seen_variants = [
                [],
                [person['wishId']],
                goal_siblings,
                [person['wishId'], *goal_siblings],
                [rnd() % 6532 + 1 for _ in range(99)],
                [w['id'] for w in pool[:60]],
            ]
            for seen in seen_variants:
                total += 1
                truth_raw = h_rw.ask('available', person, seen)
                truth = (truth_raw.get('wish'), truth_raw.get('wishKind'), truth_raw.get('wishId', 0))
                got = available_wish(person, set(seen))
                mine = (got.get('wish'), got.get('wishKind'), got.get('wishId', 0))
                if mine == truth:
                    ok += 1
                else:
                    bad.append({'id': ident['id'], 'age': age, 'year': person.get('year'), 'sample': f'available seen={len(seen)}', 'truth': truth, 'mine': mine})

            # applyWish：同 kind 的随机愿望 + 本卡自己的愿望 + 0
            candidate_ids = [person['wishId'], 0, *(w["id"] for w in pool[:3])]
            candidate_ids += [rnd() % 6532 + 1 for _ in range(3)]
            for wish_id in candidate_ids:
                total += 1
                truth_raw = h_rw.ask('apply', person, wish_id)
                truth = (truth_raw.get('wish'), truth_raw.get('wishKind'), truth_raw.get('wishId', 0))
                got = apply_wish(person, wish_id)
                mine = (got.get('wish'), got.get('wishKind'), got.get('wishId', 0))
                if mine == truth:
                    ok += 1
                else:
                    bad.append({'id': ident['id'], 'age': age, 'year': person.get('year'), 'sample': f'apply {wish_id}', 'truth': truth, 'mine': mine})

            # rememberWish
            history = [person['wishId'], person['wishId'] + 1] * 60
            for wish_id in (person['wishId'], 0, None):
                total += 1
                truth = h_rw.ask('remember', history, wish_id)
                mine = remember_wish(history, wish_id)
                if mine == truth:
                    ok += 1
                else:
                    bad.append({'id': ident['id'], 'sample': f'remember {wish_id}', 'truth': truth, 'mine': mine})
    finally:
        h_rw.close()

    print(f'[rewrite] 样本 {total}：一致 {ok}，不一致 {len(bad)}，一致率 {(ok / total * 100) if total else 0:.2f}%')
    _report(bad)
    return 0 if not bad else 1


def _goal_of(wish_id: int) -> str | None:
    item = wish_by_id(wish_id)
    return item['goal'] if item else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--ordinary', type=int, default=70, help='普通人样本 id 数')
    ap.add_argument('--famous', type=int, default=60, help='名人样本 id 数')
    ap.add_argument('--dense', action='store_true', help='每个 id 取更密的月龄（更慢）')
    ap.add_argument('--limit', type=int, default=0, help='只跑前 N 个样本（调试用）')
    ap.add_argument('--rewrite', type=int, default=0, metavar='N', help='额外校验 applyWish/availableWish，N=参与的人卡数')
    ap.add_argument('--json', default='', help='把样本结果落盘到该路径')
    args = ap.parse_args()

    code = run_wish_targets(args)
    if args.rewrite:
        code |= run_rewrite(args)
    return code


if __name__ == '__main__':
    os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
    raise SystemExit(main())
