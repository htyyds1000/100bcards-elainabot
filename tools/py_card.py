"""纯 Python 出图：不经过原版 JS，直接用 game.identity + render 渲染卡面。"""
import sys
from pathlib import Path
PLUGIN = Path('/home/dsh/100cards/elainabot/plugins/bcards100'); sys.path.insert(0, str(PLUGIN))
from game import identity as I               # noqa: E402
from render import px_scene, card_image, share_card  # noqa: E402

OUT = Path('/home/dsh/100cards/dev/preview'); OUT.mkdir(exist_ok=True)
# 挑几张有代表性的卡：SSR 名人 / UR 名人 / N 普通人 / 婴儿
cases = [(58646355836, 269), (17252811549, 329), (1, 240), (8934512, 13)]
cards, shares = [], []
for pid, age in cases:
    person = I.snapshot(I.identity_of(pid), age)
    rgba = px_scene.paint(px_scene.build_scene(person), 0.0)
    img = card_image.render(person, bytes(rgba), width=760)
    img.save(OUT / f'py_card_{pid}.png')
    share = share_card.render(person, bytes(rgba), code=__import__('game.gift', fromlist=['x']).encode(person) if hasattr(__import__('game', fromlist=['gift']), 'gift') else None)
    shares.append(share)
    cards.append(img)
    print(f"{person['name']} {['N','R','SR','SSR','UR'][person['tier']]} score={person['score']} "
          f"uid={card_image.card_uid(person)} {person['role']} {person['nation']}·{person['era']}")
print('saved', len(cards), 'cards +', len(shares), 'share cards')
