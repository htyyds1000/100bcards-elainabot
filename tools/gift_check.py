#!/usr/bin/env python3
"""礼物码 / 等级 / 存档 三项移植与**原版引擎**的批量比对（需要 node）。

    cd /home/dsh/100cards && python3 dev/tools/gift_check.py            # 全部检查
    python3 dev/tools/gift_check.py gift|level|save                      # 只跑一项
    python3 dev/tools/gift_check.py --emit                               # 顺带打印测试用黄金值

对比对象是 `dev/tools/misc_ref.mjs`（Node 里加载原版 100bcards 引擎，
把 `giftSeal` / `levelWeights` / `gainExp` / `load()` 导出来当真值）。

三项检查：
  gift   3000 个 (id, age, wish) 的 encode 逐字符一致；decode 回环；
         随机改一位后必须被 decode 拒绝；bits/from_bits 互逆且与原版一致。
  level  lv=1..200 的 level_weights 逐个浮点相等（相对误差 0，连 1 ULP 都不许差）；
         500 次模拟开包（1/3/5/10 张、各种稀有度）与 gainExp 逐字段一致。
  save   一批"脏存档"喂给原版 load() 与 Python normalize()，两边输出逐字段一致。
"""

from __future__ import annotations

import base64
import json
import os
import random
import struct
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(REPO, 'dev', 'tools')
ELAINA = os.path.join(REPO, 'elainabot')
if ELAINA not in sys.path:
    sys.path.insert(0, ELAINA)

from plugins.bcards100.game import data, gift, level, save  # noqa: E402


# ---------------------------------------------------------------------------
# 参考 harness 调用
# ---------------------------------------------------------------------------


def ref(calls):
    """一次进程跑一批命令，返回解析后的结果列表。"""
    payload = ''.join(json.dumps({'cmd': cmd, 'args': args}, ensure_ascii=False) + '\n'
                      for cmd, args in calls)
    proc = subprocess.run(['node', 'misc_ref.mjs', '--serve'], cwd=TOOLS,
                          input=payload, capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f'node 失败：\n{proc.stderr[-4000:]}')
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    if len(lines) != len(calls):
        raise SystemExit(f'harness 返回行数不对：{len(lines)} != {len(calls)}\n{proc.stderr[-2000:]}')
    out = []
    for line in lines:
        value = json.loads(line)
        if isinstance(value, dict) and 'error' in value and len(value) == 1:
            raise SystemExit(f'harness 报错：{value["error"]}')
        out.append(value)
    return out


def bits_of(value: float) -> int:
    return struct.unpack('<Q', struct.pack('<d', value))[0]


# ---------------------------------------------------------------------------
# 1. 礼物码
# ---------------------------------------------------------------------------

# 真实存在的卡（含名人、巴菲特特例、边界 id）与随机 id 混着来
_FAMOUS_IDS = [88202537867, 100000000001, 1, 2, 100000000000, 99999999999]


def gift_samples(n=3000):
    rnd = random.Random(20251205)
    out = []
    for i in range(n):
        if i < len(_FAMOUS_IDS) * 4:
            person_id = _FAMOUS_IDS[i % len(_FAMOUS_IDS)]
        elif i % 7 == 0:
            person_id = rnd.randint(1, 1000)
        else:
            person_id = rnd.randint(1, data.TOTAL)
        out.append([person_id, rnd.randint(0, 1463), rnd.randint(0, 8190)])
    return out


def check_gift(verbose=True):
    cases = gift_samples()
    refs = ref([('giftEncodeBatch', [cases])])[0]
    bad_encode = [(c, gift.encode(c), r) for c, r in zip(cases, refs) if gift.encode(c) != r]

    # 改一位：原版 decode 与 Python decode 必须同时拒绝（都必须返回 null）
    rnd = random.Random(7)
    tampered = []
    for code in refs[:600]:
        plain = code.replace('-', '')
        pos = rnd.randrange(25)
        old = plain[pos]
        new = rnd.choice([ch for ch in gift.ALPHA if ch != old])
        broken = plain[:pos] + new + plain[pos + 1:]
        tampered.append('-'.join(broken[i:i + 5] for i in range(0, 25, 5)))
    ref_decodes = ref([('giftDecodeBatch', [refs]), ('giftDecodeBatch', [tampered])])
    bad_decode = [(c, r) for c, r in zip(cases, ref_decodes[0]) if gift.decode(gift.encode(c)) != r]
    # 原版 decode 会校验"id 受支持 + wish 在目录内"，所以随机 wish 有约 20% 会被拒——
    # 回环只在原版认可的那些样本上要求成功。
    round_trip = [(c, r) for c, r in zip(cases, ref_decodes[0])
                  if r is not None and gift.decode(gift.encode(c)) != {'id': c[0], 'age': c[1], 'wish': c[2]}]
    rejected = sum(1 for r in ref_decodes[0] if r is None)
    bad_tamper = [(code, ref_decodes[1][i], gift.decode(code)) for i, code in enumerate(tampered)
                  if ref_decodes[1][i] is not None or gift.decode(code) is not None]

    # bits / from_bits
    ref_bits = ref([('giftBits', [code]) for code in refs[:200]])
    bad_bits = [c for c, r in zip(refs[:200], ref_bits) if gift.bits(c) != r]
    bad_from_bits = [c for c in refs[:200] if gift.from_bits(gift.bits(c)) != c.replace('-', '')]

    # 水印位（144 格）也要能原样拼回码
    bad_watermark = [c for c in refs[:100] if gift.from_bits(gift.watermark_bits(c)[:125]) != c.replace('-', '')]

    if verbose:
        print(f'[gift] encode 一致 {len(cases) - len(bad_encode)}/{len(cases)}'
              f'；decode 回环 {len(cases) - len(round_trip)}/{len(cases)}'
              f'（原版按愿望目录拒绝 {rejected} 个）'
              f'；改一位被拒 {len(tampered) - len(bad_tamper)}/{len(tampered)}'
              f'；bits {len(ref_bits) - len(bad_bits)}/{len(ref_bits)}'
              f'；watermark {100 - len(bad_watermark)}/100')
        for row in (bad_encode[:3] + bad_tamper[:3] + bad_bits[:3]):
            print('  不一致：', row)
    ok = not (bad_encode or round_trip or bad_decode or bad_tamper or bad_bits or bad_from_bits or bad_watermark)
    return ok, {'codes': refs, 'cases': cases, 'tampered': tampered,
                'ref_decodes': ref_decodes[1], 'ref_tamper': ref_decodes[1]}


# ---------------------------------------------------------------------------
# 2. 等级
# ---------------------------------------------------------------------------


def pack_tiers(seed=424242, packs=500):
    """造 500 次开包：张数 1/3/5/10（偶尔名贵包 1 张），稀有度随机但偏向低档。"""
    rnd = random.Random(seed)
    out = []
    for _ in range(packs):
        count = rnd.choice([1, 1, 3, 5, 5, 10])
        tiers = []
        for _ in range(count):
            roll = rnd.random()
            tiers.append(0 if roll < 0.6 else 1 if roll < 0.85 else 2 if roll < 0.96 else 3 if roll < 0.995 else 4)
        out.append(tiers)
    return out


def check_level(verbose=True):
    lvs = list(range(1, 201))
    ref_weights = ref([('levelWeightsBatch', [lvs]), ('originalLevelWeightsBatch', [lvs])])
    bad = []
    for i, lv in enumerate(lvs):
        mine = level.level_weights(lv)
        want = ref_weights[0][i]
        if mine != want:
            bad.append((lv, mine, want))
        if level.original_level_weights(lv) != ref_weights[1][i]:
            bad.append((lv, 'original', mine, ref_weights[1][i]))

    # 500 次开包：每次从 1 级空条开始，以及从随机初始状态开始
    rnd = random.Random(99)
    packs = pack_tiers()
    starts = [(1, 0)] * 0
    plan = []
    for tiers in packs:
        starts.append({'lv': rnd.randint(1, 400), 'charge': rnd.randint(0, 9), 'tints': []})
        plan.append(tiers)
    ref_exp = ref([('applyExpBatch', [[[st['lv'], st['charge'], tiers]
                                      for st, tiers in zip(starts, plan)]])])[0]
    bad_exp = []
    for st, tiers, want in zip(starts, plan, ref_exp):
        got = level.apply_exp({'lv': st['lv'], 'charge': st['charge'], 'tints': []}, tiers)
        if (got['lv'], got['charge'], got['tints'], got['chests']) != (want['lv'], want['charge'], want['tints'], want['chests']):
            bad_exp.append((st, tiers, got, want))
    if verbose:
        print(f'[level] level_weights(lv=1..200) 逐浮点一致 {len(lvs) * 5 - len([b for b in bad if b[1] != "original"])}/{len(lvs) * 5}'
              f'；originalLevelWeights {len(lvs) * 5 - len([b for b in bad if b[1] == "original"])}/{len(lvs) * 5}'
              f'；apply_exp {len(plan) - len(bad_exp)}/{len(plan)}')
        for row in (bad[:3] + bad_exp[:3]):
            print('  不一致：', row)
    return (not bad and not bad_exp), {'weights': ref_weights[0], 'original': ref_weights[1],
                                       'starts': starts, 'packs': plan, 'exp': ref_exp}


# ---------------------------------------------------------------------------
# 3. 存档
# ---------------------------------------------------------------------------

# 名人 id（`validDramaQueue` 只认名人）；用同一个名人键，测试里要内嵌它的 person 快照
HIST_KEY = f'{data.HISTORICAL_ROWS[0][0]}:300'
# 普通卡（person 快照很小，方便内嵌进测试）
GOOD_KEYS = ['1:240', '2:12', '3:12', '4:12', '100000000001:300']


def dirty_saves():
    """一批脏存档（键值/类型/越界/互相矛盾），覆盖原版 load() 的每条纠错规则。"""
    hist0 = GOOD_KEYS[0]
    return [
        # 0 空对象
        {},
        # 1 keys 不是数组
        {'keys': 'not-an-array'},
        # 2 keys 混合合法/重复/坏正则/超龄/退役/越界/非字符串
        {'keys': GOOD_KEYS + ['bad', 12, None, f'{hist0.split(":")[0]}:1464',
                              '90189788103:240', '0:5', f'{data.TOTAL + 2}:5', GOOD_KEYS[0]]},
        # 3 favorites 指向不存在的卡
        {'keys': [hist0], 'favorites': [hist0, hist0, '2:12', 5]},
        # 4 cardWishes 各种坏 id
        {'keys': GOOD_KEYS, 'cardWishes': {hist0: 12, GOOD_KEYS[1]: -3, GOOD_KEYS[2]: 0,
                                           GOOD_KEYS[3]: len(data.WISH_CATALOG) + 5,
                                           GOOD_KEYS[4]: 3.5, 'not-a-key': 7}},
        # 5 wishHistory 混合 + 超长（只留最后 99 条）
        {'keys': GOOD_KEYS, 'wishHistory': [1, 2, -1, 'x', 999999, 3.0] + list(range(1, 101))},
        # 6 drama 全部越界 → 现摇（消耗随机数）
        {'drama': {'left': [0, 99], 'targets': [1, 3], 'queue': ['bad', HIST_KEY, hist0]}},
        # 7 drama 合法
        {'drama': {'left': [2, 5], 'targets': [6, 9], 'queue': [HIST_KEY]}},
        # 8 packs 各种坏计数/坏键 + baseLimited
        {'packs': {'base:1': 0, 'base:5': -2, 'cn:1': 1.5, 'nope:1': 3, 'jp:1:2': 4, 'base:3': 7},
         'baseLimited': True},
        # 9 packs 没有 baseLimited → 强制补 base:1 = 10
        {'packs': {'cn:1': 2}, 'currentPack': 'cn:1'},
        # 10 currentPack 坏 → 取第一个包
        {'packs': {'cn:1': 2, 'base:5': 1}, 'currentPack': 'nope:3'},
        # 11 market 全坏
        {'market': {'offers': ['bad', 'nope:1'], 'claimed': [0, 7, -1, 1.5, 3], 'slot': 'x' * 40}},
        # 12 market 合法 + 老字段 goldClaims
        {'market': {'slot': '2025-12-05-08', 'offers': ['base:1', 'cn:1', 'jp:3', 'base:5', 'kr:10', 'base:1'],
                    'claimed': [0, 5], 'goldClaims': 3, 'baseAt': 1700000000000}},
        # 13 market baseAt/slot/claimed 类型都不对
        {'market': {'slot': 7, 'offers': ['base:1'] * 6, 'claimed': 'x', 'baseAt': 'later'}},
        # 14 trophy 老计数器（负数/字符串/小数/正常）+ kinds 混进非法品类 + 超长 day
        {'trophy': {'market': -5, 'gifts': '3', 'ads': 2.5, 'streak': 8,
                    'seen': {'a': 1, 'b': 25, 'c': -1, 'd': 3000000000, 'e'.rjust(14, 'x'): 2},
                    'kinds': ['base', 'nope', hist0, 'cn'], 'day': '2025-12-05-extra-long'}},
        # 15 trophy 新版 n 计数（不是对象的 trophy.day / 非法计数）
        {'trophy': {'n': {'base': 3, 'cn': -1, 'jp': 5}, 'seen': {}, 'kinds': [], 'day': 5}},
        # 16 level 全坏
        {'level': {'lv': 0, 'charge': 10, 'tints': [9, -3, '2', 1.7, None]}},
        # 17 level 合法但 tints 短于 charge / 元素越界
        {'level': {'lv': 42, 'charge': 4, 'tints': [9, -3, '2']}},
        # 18 level 里 lv 是小数
        {'level': {'lv': 3.5, 'charge': 2.5}},
        # 19 杂项：draws/chests 坏、sound/guideSeen 怪、pity 越界、pitySR 关闭
        {'draws': -1, 'chests': 1.5, 'sound': 0, 'guideSeen': 'yes',
         'pity': {'off': False, 'boost': 9}, 'pitySR': {'off': True, 'boost': 0.2}},
        # 20 有卡但没有 pity 字段 → 保底关掉；wishHistory 缺失 → 用卡上的愿望补齐
        {'keys': GOOD_KEYS},
        # 21 freeUsed / giftDay / pastLives / nameOverrides / gifted
        {'keys': GOOD_KEYS, 'freeUsed': ['ok'] * 25 + ['x' * 30, 5],
         'giftDay': {'day': 'y' * 20, 'count': -4},
         'pastLives': {hist0: '旧名' * 20, '2:12': '不在收藏里', GOOD_KEYS[1]: 7},
         'nameOverrides': {hist0: '新名字' * 10},
         'gifted': [hist0, '2:12', 'bad', hist0]},
        # 22 urPity 越界 → 按"是否已拥有 UR"重算（GOOD_KEYS[4] 就是张 UR）
        {'keys': GOOD_KEYS, 'urPity': 600},
        # 23 pending：cards 不合法（两张卡）
        {'pending': {'cards': [hist0, '2:12'], 'pack': 'base:5'}},
        # 24 pending：结构合法，但戏剧值不够 → 退回队列
        {'pending': {'cards': [HIST_KEY], 'pack': 'base:1', 'queue': [], 'name': 'n' * 30},
         'drama': {'left': [1, 1], 'targets': [7, 9], 'queue': []}},
        # 25 pending：rest 不合法（10 条 / tier 不是整数）
        {'pending': {'cards': [HIST_KEY], 'pack': 'base:5', 'rest': [{'key': HIST_KEY, 'tier': 0}] * 10}},
        # 26 pending：rest/queue/wishId/name 都合法，名贵包不受戏剧值限制
        {'pending': {'cards': [HIST_KEY], 'pack': 'cn:1', 'wishId': 12, 'name': '名字',
                     'queue': [HIST_KEY], 'rest': []}},
        # 27 parked 混合（合法 / 坏键 / 坏 cards / 带 rest）
        {'parked': {'base:1': {'cards': [hist0], 'pack': 'base:1'},
                    'nope:1': {'cards': [hist0]},
                    'cn:5': {'cards': ['bad']},
                    'jp:3': {'cards': [HIST_KEY], 'rest': [{'key': HIST_KEY, 'tier': 2}]}}},
        # 28 全字段都是错类型
        {'keys': 5, 'favorites': {}, 'cardWishes': [], 'wishHistory': 7, 'drama': 3,
         'packs': [], 'currentPack': 1, 'market': 1, 'trophy': 0, 'level': 'lv',
         'freeUsed': {}, 'giftDay': 'x', 'pastLives': 1, 'nameOverrides': [], 'gifted': {},
         'urPity': '5', 'pending': 'p', 'parked': 'k', 'pity': 'p', 'draws': 'd', 'chests': 'c'},
    ]


def save_hooks(cases):
    """把 cases 里出现过的卡键对应的 person / dramaScore 从原版取回来，给 Python 当钩子。"""
    keys = set()
    for raw in cases:
        for key in list(raw.get('keys') or []) if isinstance(raw.get('keys'), list) else []:
            if isinstance(key, str) and save.valid_key(key):
                keys.add(key)
        pending = raw.get('pending')
        if isinstance(pending, dict):
            for key in (pending.get('cards') or []):
                if isinstance(key, str) and save.valid_key(key):
                    keys.add(key)
        parked = raw.get('parked')
        if isinstance(parked, dict):
            for item in parked.values():
                if isinstance(item, dict):
                    for key in (item.get('cards') or []):
                        if isinstance(key, str) and save.valid_key(key):
                            keys.add(key)
    keys = sorted(keys)
    if not keys:
        return {}, {}
    persons, scores = ref([('personOfBatch', [keys]), ('dramaScoreBatch', [keys])])
    by_key = dict(zip(keys, persons))
    score_by_key = dict(zip(keys, scores))

    def load_person(key):
        return by_key.get(key)

    def drama_score(person):
        return score_by_key.get(f"{person['id']}:{person['age']}", 0)

    load_person.persons = by_key
    load_person.scores = score_by_key
    return load_person, drama_score


def check_save(verbose=True):
    cases = dirty_saves()
    load_person, drama_score = save_hooks(cases)
    seed = 12345
    raws = [None if raw is None else json.dumps(raw, ensure_ascii=False) for raw in cases]
    refs = ref([('loadBatch', [raws, seed])])[0]
    bad = []
    for i, (raw, want) in enumerate(zip(cases, refs)):
        got = save.normalize(raw, save.ref_rng(seed), load_person=load_person, drama_score=drama_score)
        if got != want:
            fields = sorted(set(got) | set(want))
            diff = {f: (got.get(f), want.get(f)) for f in fields if got.get(f) != want.get(f)}
            bad.append((i, diff))
    # 新档（raw = null）也要一致
    fresh_ref = ref([('loadBatch', [[None], seed])])[0][0]
    fresh_got = save.fresh_save(save.ref_rng(seed))
    fresh_ok = fresh_got == fresh_ref
    # 导出/互通：export_save() 写出来的 JSON 交给原版 load() 与 Python import_save()，
    # 两边结果必须一样（注意原版本身就不是幂等的，比如 trophy 的老计数器只写不读）。
    export_ok = True
    exported = [save.export_save(save.normalize(raw, save.ref_rng(seed), load_person=load_person,
                                                drama_score=drama_score)) for raw in cases]
    export_refs = ref([('loadBatch', [exported, seed])])[0]
    for raw, text, want in zip(cases, exported, export_refs):
        back = save.import_save(text, save.ref_rng(seed), load_person=load_person, drama_score=drama_score)
        if back != want:
            export_ok = False
            bad.append(('export', text, back, want))
    if verbose:
        print(f'[save] 脏存档逐字段一致 {len(cases) - len([b for b in bad if b[0] != "export"])}/{len(cases)}'
              f'；新档一致 {fresh_ok}；导出再读回一致 {export_ok}')
        for row in bad[:4]:
            print('  不一致：', row)
    return (not bad and fresh_ok and export_ok), {'cases': cases, 'refs': refs, 'fresh': fresh_ref}


# ---------------------------------------------------------------------------
# 黄金值导出（给 tests/ 用）
# ---------------------------------------------------------------------------


def emit_gift():
    ok, info = check_gift(verbose=False)
    picks = info['codes'][:48]
    cases = info['cases'][:48]
    print('GIFT_CASES = [')
    for (person_id, age, wish), code in zip(cases, picks):
        print(f'    ({person_id}, {age}, {wish}, {code!r}),')
    print(']')
    tampered = info['tampered'][:24]
    print('TAMPERED_CODES = [')
    for code in tampered:
        print(f'    {code!r},')
    print(']')
    print(f'# gift ok={ok}')


def emit_level():
    ok, info = check_level(verbose=False)
    packed = b''.join(struct.pack('<5d', *row) for row in info['weights'])
    b64 = base64.b64encode(packed).decode()
    print('LEVEL_WEIGHTS_B64 = (')
    for i in range(0, len(b64), 96):
        print(f'    {b64[i:i + 96]!r}')
    print(')')
    print('APPLY_EXP_CASES = [')
    for st, tiers, want in zip(info['starts'], info['packs'], info['exp']):
        print(f'    ({st["lv"]}, {st["charge"]}, {tiers}, {want["lv"]}, {want["charge"]}, {want["tints"]!r}, {want["chests"]}),')
    print(']')
    print(f'# level ok={ok}')


def emit_save():
    ok, info = check_save(verbose=False)
    load_person, _ = save_hooks(info['cases'])
    print('PERSON_STUBS = {')
    for key, person in load_person.persons.items():
        print(f'    {key!r}:')
        print(f'    {json.dumps(person, ensure_ascii=False)!r},')
    print('}')
    print('DRAMA_SCORES = {')
    for key, score in load_person.scores.items():
        print(f'    {key!r}: {score},')
    print('}')
    print('SAVE_CASES = [')
    for raw, want in zip(info['cases'], info['refs']):
        print(f'    ({json.dumps(raw, ensure_ascii=False)!r},')
        print(f'     {json.dumps(want, ensure_ascii=False)!r}),')
    print(']')
    print(f'# save ok={ok}')


def main(argv):
    if '--emit' in argv:
        what = [a for a in argv if a in ('gift', 'level', 'save')] or ['gift', 'level', 'save']
        for name in what:
            globals()[f'emit_{name}']()
        return 0
    what = [a for a in argv if not a.startswith('-')]
    checks = what or ['gift', 'level', 'save']
    failed = []
    for name in checks:
        ok, _ = globals()[f'check_{name}']()
        if not ok:
            failed.append(name)
        print()
    if failed:
        print('FAILED:', ', '.join(failed))
        return 1
    print('全部一致 ✔')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
