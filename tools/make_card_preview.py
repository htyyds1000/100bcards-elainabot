"""渲染游戏内卡牌面板样图（数据与位图取自原版 JS 黄金基准）。"""
import json, subprocess, sys
from pathlib import Path
from PIL import Image

PLUGIN = Path('/home/dsh/100cards/elainabot/plugins/bcards100')
sys.path.insert(0, str(PLUGIN))
from render import card_image  # noqa: E402

ROWS = json.load(open(PLUGIN / 'packdata/people.json'))
HD = '/home/dsh/100cards/dev/tools'

def ref_many(reqs):
    payload = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in reqs)
    out = subprocess.run(['node', 'ref_harness.mjs', '--serve'], cwd=HD, input=payload,
                         capture_output=True, text=True).stdout
    return [json.loads(l) for l in out.strip().splitlines()]

want = sys.argv[1:] or ['famous', 'ordinary']
ids = []
if 'famous' in want:
    ids += [ROWS[0][0], ROWS[300][0], ROWS[700][0]]
if 'ordinary' in want:
    ids += [1, 8934512, 51234567890]
probe = ref_many([{'cmd': 'snapshot', 'args': [i, 0]} for i in ids])
reqs = []
for pid, p in zip(ids, probe):
    age = max(1, int(p['maxAge'] * 0.55))
    reqs += [{'cmd': 'snapshot', 'args': [pid, age]}, {'cmd': 'scene', 'args': [pid, age]}]
res = ref_many(reqs)
OUT = Path('/home/dsh/100cards/dev/preview'); OUT.mkdir(exist_ok=True)
cards = []
for i, pid in enumerate(ids):
    person, scene = res[i * 2], res[i * 2 + 1]
    img = card_image.render(person, bytes.fromhex(scene['hex']), width=760)
    img.save(OUT / f'card_{pid}.png')
    cards.append(img)
    print(f"{person['name']} tier={person['tier']} score={person['score']} {person['role']}")
sheet = Image.new('RGB', (760 * len(cards) + 20 * (len(cards) - 1), 1520), '#e9ecf2')
for i, img in enumerate(cards):
    sheet.paste(img, (i * 780, 0))
sheet.save(OUT / 'card_sheet.png')
print('saved', OUT / 'card_sheet.png')
