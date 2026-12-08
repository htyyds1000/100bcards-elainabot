"""把原版 index.html 与 bridge.js 合成一份「内联版」页面。

用法：
    python3 tools/build_site.py /path/to/original/index.html [--out assets/web/index.html]

做的事：
1. 读 bridge.js
2. 在 </head> 之前插入 <script>…</script>（内联，不产生额外请求）
3. 写出 assets/web/index.html（幂等：已内联过就跳过）

之后 `/bcards/` 直接返回这份文件即可，服务端不再做字符串注入。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = '<!-- bcards:inline-bridge -->'


def build(source: Path, out: Path) -> int:
    html = source.read_text(encoding='utf-8', errors='replace')
    if MARK in html:
        print(f'已经内联过，跳过：{out}')
        return 0
    bridge = (ROOT / 'assets' / 'web' / 'bridge.js').read_text(encoding='utf-8')
    tag = MARK + '\n<script>\n' + bridge.replace('</script', '<\\/script') + '\n</script>\n'
    lower = html.lower()
    for anchor in ('</head>', '</body>'):
        index = lower.find(anchor)
        if index >= 0:
            html = html[:index] + tag + html[index:]
            break
    else:
        html = tag + html
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding='utf-8')
    print(f'已写出 {out}（{out.stat().st_size / 1024 / 1024:.1f} MB，内联 {len(bridge) / 1024:.0f} KB 脚本）')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('source', help='原版 index.html 路径')
    parser.add_argument('--out', default=str(ROOT / 'assets' / 'web' / 'index.html'))
    args = parser.parse_args()
    source = Path(args.source)
    if not source.is_file():
        print(f'找不到 {source}', file=sys.stderr)
        return 1
    return build(source, Path(args.out))


if __name__ == '__main__':
    raise SystemExit(main())
