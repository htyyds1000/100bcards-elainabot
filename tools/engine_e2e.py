"""端到端校验：Python 引擎(identity.snapshot) + 像素场景 vs 原版 JS 黄金基准。"""
import json, random, subprocess, sys
from pathlib import Path

PLUGIN = Path('/home/dsh/100cards/elainabot/plugins/bcards100')
sys.path.insert(0, str(PLUGIN))
from game import identity as I          # noqa: E402
from render import px_scene            # noqa: E402

HD = '/home/dsh/100cards/dev/tools'
ROWS = json.load(open(PLUGIN / 'packdata/people.json'))

def ref(reqs):
    payload = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in reqs)
    out = subprocess.run(['node', 'ref_harness.mjs', '--serve'], cwd=HD, input=payload,
                         capture_output=True, text=True)
    if out.returncode not in (0, 2):
        print(out.stderr[-800:])
    return [json.loads(l) for l in out.stdout.strip().splitlines()]

FIELDS = ['name', 'role', 'year', 'age', 'wish', 'wishKind', 'wishId', 'score', 'tier',
          'nation', 'era', 'art', 'female', 'life', 'maxAge', 'place', 'profile']

def cmp_person(a, b):
    bad = []
    for f in FIELDS:
        if a.get(f) != b.get(f):
            bad.append(f'{f}: py={a.get(f)!r} js={b.get(f)!r}')
    for i, (pa, pb) in enumerate(zip(a.get('attributes', []), b.get('attributes', []))):
        for f in ('name', 'rank', 'score', 'tier'):
            if pa.get(f) != pb.get(f):
                bad.append(f'attr[{i}].{f}: py={pa.get(f)!r} js={pb.get(f)!r}')
    ta, tb = a.get('tags', []), b.get('tags', [])
    if len(ta) != len(tb):
        bad.append(f'tags.len: py={len(ta)} js={len(tb)}')
    for i, (pa, pb) in enumerate(zip(ta, tb)):
        for f in ('i', 'rank', 'tier'):
            if pa.get(f) != pb.get(f):
                bad.append(f'tag[{i}].{f}: py={pa.get(f)!r} js={pb.get(f)!r}')
    if abs((a.get('x') or 0) - (b.get('x') or 0)) > 1e-9 * max(1, abs(b.get('x') or 1)):
        bad.append(f"x: py={a.get('x')!r} js={b.get('x')!r}")
    return bad

def samples(count=60, seed=7):
    rnd = random.Random(seed)
    out = []
    for row in ROWS[:0]:
        pass
    famous = [r[0] for r in ROWS]
    rnd.shuffle(famous)
    for pid in famous[:count // 2]:
        ident = I.identity_of(pid)
        k = rnd.choice([0.0, 0.3, 0.5, 0.7, 0.9, 1.0])
        out.append((pid, max(0, int(ident['maxAge'] * k))))
    for _ in range(count - count // 2):
        pid = rnd.choice([rnd.randint(1, 10**8), rnd.randint(10**8, 10**10), rnd.randint(10**10, 10**11)])
        ident = I.identity_of(pid)
        out.append((pid, rnd.randint(0, max(0, ident['maxAge']))))
    return out

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    pairs = samples(n)
    js = ref([{'cmd': 'snapshot', 'args': [p, a]} for p, a in pairs])
    fail = 0
    for (pid, age), golden in zip(pairs, js):
        if 'error' in golden:
            print('JS ERROR', pid, age, golden); continue
        py = I.snapshot(I.identity_of(pid), age)
        bad = cmp_person(py, golden)
        if bad:
            fail += 1
            print(f'✗ {pid}:{age} {golden.get("name")}')
            for line in bad[:6]:
                print('     ', line)
    print(f'\nsnapshot: {len(pairs) - fail}/{len(pairs)} 一致')

    # 像素场景
    sc = ref([{'cmd': 'scene', 'args': [p, a]} for p, a in pairs[:min(len(pairs), 40)]])
    px_fail = 0
    for (pid, age), golden in zip(pairs[:len(sc)], sc):
        if 'sha' not in golden:
            continue
        py = I.snapshot(I.identity_of(pid), age)
        rgba = px_scene.paint(px_scene.build_scene(py), 0.0)
        import hashlib
        sha = hashlib.sha256(bytes(rgba)).hexdigest()
        if sha != golden['sha']:
            px_fail += 1
            print('✗ scene', pid, age, sha[:12], golden['sha'][:12])
    print(f'scene: {len(sc) - px_fail}/{len(sc)} 一致')

if __name__ == '__main__':
    main()
