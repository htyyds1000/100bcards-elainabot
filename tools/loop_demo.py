"""最小可玩闭环演示：抽卡 → 出卡面 → 图鉴（无 QQ 环境）。

用法：
    cd /home/dsh/100cards/elainabot && python3 /home/dsh/100cards/dev/tools/loop_demo.py
产物：/home/dsh/100cards/dev/preview/loop/*.png + contact_sheet.png
"""
import sys
from pathlib import Path

ROOT = Path('/home/dsh/100cards/elainabot')
sys.path.insert(0, str(ROOT))
from plugins.bcards100.game import api                      # noqa: E402
from plugins.bcards100.render import service                # noqa: E402

OUT = Path('/home/dsh/100cards/dev/preview/loop')
OUT.mkdir(parents=True, exist_ok=True)
USER = 'demo-user'

def main():
    print('=== /抽卡 ===')
    result = api.open_pack(USER)
    print('ok=', result.get('ok'), 'reason=', result.get('reason'), 'degraded=', result.get('degraded'))
    cards = result.get('cards') or []
    if not cards:
        print('!! 没有抽到卡：', result.get('detail'))
        return 1
    images = []
    for i, person in enumerate(cards, 1):
        uid = f"{person['id']}:{person['age']}"
        person['collectIndex'] = next(
            (e.get('collectIndex') for e in (result.get('collect') or []) if isinstance(e, dict)
             and e.get('key') == uid), None)
        png = service.render_card_png(person, width=760)
        path = OUT / f'draw_{i}_{person["id"]}_{person["age"]}.png'
        path.write_bytes(png)
        images.append(path)
        tier = ['N', 'R', 'SR', 'SSR', 'UR'][int(person.get('tier') or 0)]
        print(f"  #{i} {tier:<3} {person.get('score'):>3}  {person.get('name')}"
              f"  {person.get('role')}  {person.get('nation')}·{person.get('era')}  -> {path.name}")
    print(f'渲染 {len(images)} 张卡面')

    print('=== /图鉴 ===')
    binder = api.binder(USER, page=0, size=6)
    print('total=', binder.get('total'), 'pages=', binder.get('pages'),
          'counts=', binder.get('counts'), 'degraded=', binder.get('degraded'))
    for entry in binder.get('entries') or []:
        p = entry['person']
        print(f"  #{entry.get('collectIndex') or 0:04d} {p.get('name')} "
              f"{['N','R','SR','SSR','UR'][int(p.get('tier') or 0)]} {p.get('score')}")

    if images:
        from PIL import Image
        thumbs = [Image.open(p).resize((300, 600), Image.LANCZOS) for p in images]
        sheet = Image.new('RGB', (300 * len(thumbs) + 12 * (len(thumbs) - 1), 600), '#e9ecf2')
        for i, im in enumerate(thumbs):
            sheet.paste(im, (i * 312, 0))
        sheet.save(OUT / 'contact_sheet.png')
        print('contact sheet ->', OUT / 'contact_sheet.png')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
