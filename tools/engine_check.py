"""批量对照原版引擎（Node）校验 attributes.py / abilities.py 的数值一致性。

用法（工作目录任意）：

    python3 dev/tools/engine_check.py                # 默认 300+ 样本
    python3 dev/tools/engine_check.py --verbose      # 打印每类样本的统计
    python3 dev/tools/engine_check.py --count 40     # 调整普通人样本数

对每个 (id, age)：
  1. 从原版 harness 取 identity / year / role0（identity.py 的职责，直接取真值当输入）
  2. 用 Python 侧算 aptitude / tags / career / attributes / x / score / tier
  3. 与原版 probe 的中间量逐字段比对，不一致时打印第一个差异字段
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PLUGIN = os.path.join(ROOT, 'elainabot', 'plugins', 'bcards100')
sys.path.insert(0, PLUGIN)

from game import abilities as AB          # noqa: E402
from game import attributes as AT         # noqa: E402
from game import data                     # noqa: E402
from game.rng import random_for           # noqa: E402
from game.attributes import js_floor, RARITIES  # noqa: E402

HARNESS = os.path.join(HERE, 'harness_s2.mjs')
SPECIAL_IDS = (11451419198, 1635859085, 4469487301)


# ---------------------------------------------------------------- 原版参照

class Ref:
    """常驻 Node 进程，按 JSON 行协议询问原版引擎。"""

    def __init__(self):
        self.proc = subprocess.Popen(
            ['node', HARNESS, '--serve'],
            cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )

    def call(self, cmd, *args):
        self.proc.stdin.write(json.dumps({'cmd': cmd, 'args': list(args)}) + '\n')
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('harness died')
        result = json.loads(line)
        if isinstance(result, dict) and 'error' in result:
            raise RuntimeError(f'{cmd}: {result["error"]}')
        return result

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


# ---------------------------------------------------------------- Python 侧计算

def python_probe(identity, age, role0, year):
    """复刻 snapshot() 里属于 S2 的那一段（career/tags/attributes/x/score/tier）。"""
    historical = identity.get('historical')
    aptitude = None if historical else AT.aptitude_for(identity)
    aptitude_inputs = None if historical else AT.aptitude_inputs(identity)
    if historical:
        tags = historical['tags']
    else:
        tags = AB.abilities(identity, age, year, aptitude)
    career = AB.profession_context(identity, year, age, role0)
    talent = None if historical else AB.career_talent(tags, year, age)
    if talent and not talent['fits'].search(career['role'] or '') \
            and random_for(identity['id'], 0x2C1F6B3D)() < 0.4:
        career = {'role': talent['job'], 'urban': career['urban']}
    attributes = AT.attributes_for(identity, age, year, career, tags, aptitude)
    life = identity['life']
    target = getattr(attributes, 'targetX', None)
    x = target if target is not None else AT.card_x(attributes, tags, life, bool(historical))
    return {
        'aptitude': aptitude,
        'aptitudeInputs': aptitude_inputs,
        'tags': tags,
        'career': career,
        'attributes': attributes,
        'x': x,
        'score': AT.score_for_x(x),
        'tier': AT.tier_for_x(x),
    }


def configure_providers(ref):
    """把 giftFor 的递归依赖接上（验证用；正式由 identity.py 的 snapshot 提供）。

    giftFor 内部会对 index+1 这个 id 反复取 snapshot(...).tier —— 而 tier 依赖"当前
    这一轮的覆盖表"，所以这里用 Python 自己的 attributes_for 复算 tier，只把
    identity 与 role0（professionFor 的结果，identity.py 的职责）向原版取。
    """
    roles = {}

    def identity_of(person_id):
        return ref.call('identity', int(person_id))

    def snapshot_tier(identity, age):
        key = (identity['id'], age)
        if key not in roles:
            roles[key] = ref.call('role0', int(identity['id']), int(age))
        basis = roles[key]
        probe = python_probe(identity, age, basis['role0'], basis['year'])
        return probe['tier']

    AT.configure_gift_providers(identity_of, snapshot_tier)


# ---------------------------------------------------------------- 比对

def _norm_attributes(items):
    out = []
    for item in items:
        entry = {'name': item['name'], 'rank': item['rank'], 'score': item['score'],
                 'tier': item['tier']}
        if 'scoreRank' in item:
            entry['scoreRank'] = item['scoreRank']
        out.append(entry)
    return out


def _norm_tags(tags):
    out = []
    for tag in tags:
        entry = {'i': tag['i'], 'rank': tag['rank'], 'tier': tag['tier']}
        if tag.get('early'):
            entry['early'] = True
        out.append(entry)
    return out


def diff_probe(expected, got):
    """返回第一个差异（None = 完全一致）。"""
    for field in ('aptitudeInputs', 'aptitude', 'tags', 'career', 'attributes', 'x', 'score', 'tier'):
        want = expected.get(field)
        have = got.get(field)
        if field == 'attributes':
            want = _norm_attributes(want or [])
            have = _norm_attributes(have or [])
            if getattr(expected, field, None):
                pass
            if want != have:
                for i, (a, b) in enumerate(zip(want, have)):
                    if a != b:
                        return f'attributes[{i}].{_first_diff(a, b)}: {a} != {b}'
                return f'attributes.length: {len(want)} != {len(have)}'
            continue
        if field == 'tags':
            want = _norm_tags(want or [])
            have = _norm_tags(have or [])
            if want != have:
                for i, (a, b) in enumerate(zip(want, have)):
                    if a != b:
                        return f'tags[{i}].{_first_diff(a, b)}: {a} != {b}'
                return f'tags.length: {len(want)} != {len(have)}'
            continue
        if field == 'aptitude' and want is not None:
            keys = ('fitness', 'thinking', 'ranks')
            for key in keys:
                if want[key] != have[key]:
                    return f'aptitude.{key}: {want[key]} != {have[key]}'
            continue
        if field == 'aptitudeInputs' and want is not None:
            for key in ('ranks', 'longevityFloor', 'physical', 'cognitive'):
                if want[key] != have[key]:
                    return f'aptitudeInputs.{key}: {want[key]} != {have[key]}'
            continue
        if want != have:
            return f'{field}: {want!r} != {have!r}'
    return None


def _first_diff(a, b):
    for key in a:
        if a.get(key) != b.get(key):
            return key
    return '?'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--count', type=int, default=40, help='普通人 id 个数')
    parser.add_argument('--famous', type=int, default=40, help='名人 id 个数')
    parser.add_argument('--verbose', action='store_true')
    args = parser.parse_args()

    ref = Ref()
    configure_providers(ref)
    samples = []
    # ---- 普通人：给定 id + 多个 age（age 由 maxAge 决定）
    # 含：天赋位 id、早期普通人、以及"现代"普通人（id 接近 1e11，出生在 1900 年后）
    base_ids = [1, 2, 3, 5, 42, 12345, 987654321, 5_000_000_000, 10_000_000_000,
                77, 999, 1000, 1_000_000, 42_424_242, 314_159_265,
                96_000_000_000, 98_000_000_000, 99_000_000_000, 99_900_000_000,
                99_999_900_000]
    extra = []
    seed = 20240501
    while len(base_ids) + len(extra) < args.count:
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        candidate = 1 + seed % 99_000_000_000
        if AT.gift_tier_of(candidate - 1):
            extra.append(candidate)          # 特意混入"天赋位"样本
        else:
            extra.append(candidate)
    ordinary_ids = base_ids + extra
    for person_id in ordinary_ids:
        identity = ref.call('identity', person_id)
        max_age = identity['maxAge']
        ages = sorted({0, max(0, int(max_age * 0.3)), max(0, int(max_age * 0.5)),
                       max(0, int(max_age * 0.7)), max(0, int(max_age * 0.9))})
        for age in ages:
            samples.append(('ordinary', person_id, age))

    # ---- 名人：people.json 里取若干（跨时代/类别），age 取 0.3/0.5/0.7/0.9 与 0
    rows = data.HISTORICAL_ROWS
    step = max(1, len(rows) // args.famous)
    famous_rows = rows[::step][:args.famous]
    for row in famous_rows:
        person_id = row[0]
        identity = ref.call('identity', person_id)
        max_age = identity['maxAge']
        for fraction in (0.3, 0.5, 0.7, 0.9):
            samples.append(('famous', person_id, int(max_age * fraction)))
        samples.append(('famous', person_id, 0))

    # ---- 特殊人物
    for person_id in SPECIAL_IDS:
        identity = ref.call('identity', person_id)
        samples.append(('special', person_id, 0))
        samples.append(('special', person_id, int(identity['maxAge'] * 0.5)))

    failures = []
    stats = {}
    for kind, person_id, age in samples:
        expected = ref.call('probe', person_id, age)
        identity = expected['identity']
        got = python_probe(identity, age, expected['role0'], expected['year'])
        problem = diff_probe(expected, got)
        bucket = stats.setdefault(kind, [0, 0])
        bucket[0] += 1
        if problem:
            bucket[1] += 1
            failures.append((kind, person_id, age, problem))
        elif args.verbose:
            print(f'ok   {kind:8} id={person_id} age={age}')

    # ---- 特殊人物：复核最终 snapshot（specialSnapshot 的覆盖规则）
    specials = ref.call('dump', 'SPECIAL_PEOPLE')
    for person_id in SPECIAL_IDS:
        spec = specials.get(str(person_id))
        if not spec:
            continue
        age = spec['age']
        want = ref.call('snapshot', person_id, age)
        identity = ref.call('identity', person_id)
        basis = ref.call('role0', person_id, age)
        base = python_probe(identity, age, basis['role0'], basis['year'])
        merged = dict(base)
        merged['attributes'] = [
            {'name': item['name'], 'rank': AT.rank_for_score(spec['attr'][i]),
             'score': spec['attr'][i], 'scoreRank': AT.rank_for_score(spec['attr'][i]),
             'tier': AT.tier_for_rank(AT.rank_for_score(spec['attr'][i]))}
            for i, item in enumerate(base['attributes'])
        ]
        merged['tags'] = [
            {'i': AB.ABILITY_INDEX_BY_NAME[name],
             'rank': max(1, js_floor(RARITIES[tier]['threshold'] * (0.3 - k * 0.02))),
             'tier': tier}
            for k, (name, tier) in enumerate(spec['tags'])
        ]
        merged['x'] = AT.TIER_X[4] * 0.4
        merged['score'] = AT.score_for_x(merged['x'])
        merged['tier'] = 4
        problem = diff_probe({'attributes': merged['attributes'], 'tags': merged['tags'],
                              'x': merged['x'], 'score': merged['score'],
                              'tier': merged['tier']},
                             {'attributes': want['attributes'], 'tags': want['tags'],
                              'x': want['x'], 'score': want['score'], 'tier': want['tier']})
        bucket = stats.setdefault('special-snapshot', [0, 0])
        bucket[0] += 1
        if problem:
            bucket[1] += 1
            failures.append(('special-snapshot', person_id, age, problem))

    # ---- 名人天赋链（identity.py 会用到的 historical.tags / attributeTags）
    talent_bad = 0
    for row in famous_rows:
        person_id = row[0]
        want = ref.call('famous', person_id)
        identity = want['identity']
        got = AB.historical_talents(identity)
        if _norm_tags(got['tags']) != _norm_tags(want['tags']):
            talent_bad += 1
            failures.append(('famous-tags', person_id, None,
                             f"tags {_norm_tags(want['tags'])[:4]} != {_norm_tags(got['tags'])[:4]}"))
        want_attr = want.get('attributeTags')
        if (got['attributeTags'] is None) != (want_attr is None):
            talent_bad += 1
            failures.append(('famous-attrTags', person_id, None, 'None 性不一致'))
        elif want_attr is not None and got['attributeTags'] != [
                {'i': t['i'], 'rank': t['rank'], 'tier': t['tier']} for t in want_attr]:
            talent_bad += 1
            failures.append(('famous-attrTags', person_id, None, 'attributeTags 不一致'))

    ref.close()

    total = len(samples)
    bad = sum(bucket[1] for bucket in stats.values())
    print(f'样本 {total} 个（另加 {len(famous_rows)} 位名人的天赋链）')
    for kind, (count, failed) in stats.items():
        print(f'  {kind:9} {count - failed}/{count} 一致')
    print(f'天赋链：{len(famous_rows) - talent_bad}/{len(famous_rows)} 一致')
    if failures:
        print(f'\n不一致 {len(failures)} 处，前 12 条：')
        for kind, person_id, age, problem in failures[:12]:
            print(f'  [{kind}] id={person_id} age={age}: {problem}')
        return 1
    print('\n全部一致 ✓')
    return 0


if __name__ == '__main__':
    sys.exit(main())
