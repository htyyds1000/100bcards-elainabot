"""把原版 index.html 与 bridge.js 合成一份「内联版」页面。

用法：
    python3 tools/build_site.py /path/to/original/index.html [--out assets/web/index.html]

做的事（两段，各自幂等）：
1. 在 </head> 之前插入 ``<script src="config.js"></script>``（**外链、不内联**：
   它是唯一需要按部署环境改的文件，改它不该逼你重新合成 7MB 页面）；
2. 在 </head> 之前插入 bridge.js 的内容（``<script>…</script>``，内联，不产生额外请求）。

两段的顺序固定为 config.js 在前、bridge 在后（bridge 靠 ``window.BCARDS_API_BASE``
判断自己是同源部署还是 GitHub Pages 那种跨域部署）。

**幂等但不僵化**：已经合成过的话，会拿页面里那段内联脚本跟当前 ``bridge.js``
比对——内容一样才跳过，改动过就**就地替换**（否则改了 bridge.js 却以为没生效，
是最难查的一种坑）。替换时不动原版页面的其它任何一个字节。

之后 ``/bcards/`` 直接返回这份文件即可，服务端不再做字符串注入。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: 内联桥接脚本的标记（也是"已经合成过"的判断依据）
MARK = '<!-- bcards:inline-bridge -->'
#: 外链 config.js 的标记（单独判断，便于只补 config.js 而不重建 bridge）
CONFIG_MARK = '<!-- bcards:config-js -->'
CONFIG_TAG = '<script src="config.js"></script>'


def _insert_before_head(html: str, block: str) -> str:
    """把 block 插到 ``</head>`` 之前；没有 head 时退到 ``</body>``，再没有就放最前面。"""
    # 纯 HTML 的"正在连接"提示：内联脚本万一整段没跑起来，用户也能看到文字而不是一片黑。
    # 正常情况下 bridge.js 会在 body 解析出来后把它摘掉（见 dropBootHint）。
    hint = ('<div id="bcards-boot-hint" style="position:fixed;left:8px;right:8px;top:8px;'
            'z-index:2147482000;pointer-events:none;background:rgba(27,27,43,.92);color:#ecebf5;'
            'font:12px/1.5 -apple-system,system-ui,sans-serif;padding:8px 10px;border-radius:8px">'
            '正在读取存档…若一直停在这里：请回 QQ 私聊机器人发一条 /登录，'
            '点它回复的那条链接进来（直接打开网页是进不去的）。</div>')
    body_index = html.lower().find('<body')
    if body_index >= 0:
        close = html.find('>', body_index)
        if close >= 0:
            html = html[:close + 1] + hint + html[close + 1:]

    lower = html.lower()
    for anchor in ('</head>', '</body>'):
        index = lower.find(anchor)
        if index >= 0:
            return html[:index] + block + html[index:]
    return block + html


def _escaped_bridge() -> str:
    """当前 ``bridge.js`` 的内联形态（``</script`` 必须转义，否则会提前结束内联脚本）。"""
    bridge = (ROOT / 'assets' / 'web' / 'bridge.js').read_text(encoding='utf-8')
    return bridge.replace('</script', '<\\/script')


def _inline_span(html: str):
    """已合成的页面里，内联 bridge 段落的 ``(内容起点, 内容终点)``；找不到返回 ``None``。"""
    at = html.find(MARK)
    if at < 0:
        return None
    open_at = html.find('<script>', at)
    if open_at < 0:
        return None
    start = open_at + len('<script>')
    # bridge.js 里的 ``</script`` 都已被转义，所以这里遇到的第一个就是段落结尾
    end = html.find('</script>', start)
    if end < 0:
        return None
    return start, end


def _replace_inline_bridge(html: str, script: str):
    """把旧的内联 bridge 内容换成新的；结构异常返回 ``None``。"""
    span = _inline_span(html)
    if span is None:
        return None
    start, end = span
    return html[:start] + '\n' + script + '\n' + html[end:]


def build(source: Path, out: Path) -> int:
    html = source.read_text(encoding='utf-8', errors='replace')
    script = _escaped_bridge()
    has_base = CONFIG_MARK in html or CONFIG_TAG in html
    has_bridge = MARK in html
    if has_bridge:
        # 已经合成过：**内容没变才跳过**。bridge.js 改过就必须就地替换，
        # 否则"改了没生效"（7MB 页面里躺着的还是旧脚本，怎么刷新都没用）。
        span = _inline_span(html)
        if span is not None and html[span[0]:span[1]].strip() == script.strip():
            print(f'已经内联过且 bridge.js 没变化，跳过：{out}')
            return 0
        replaced = _replace_inline_bridge(html, script)
        if replaced is None:
            print(f'{out} 里的内联 bridge 段落结构异常（找不到 {MARK} 或它的 <script> 块），'
                  f'无法就地更新：请删掉它再从原版 index.html 重新合成', file=sys.stderr)
            return 1
        if not has_base:   # 极端情况：有内联 bridge 但少了 config.js，补在最前面
            replaced = replaced.replace(MARK, CONFIG_MARK + '\n' + CONFIG_TAG + '\n' + MARK, 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(replaced.encode('utf-8'))
        print(f'已更新内联 bridge.js（{len(script) / 1024:.0f} KB）：{out}')
        print(f'输出文件大小：{out.stat().st_size / 1024 / 1024:.1f} MB')
        return 0

    bridge_block = MARK + '\n<script>\n' + script + '\n</script>\n'
    if has_base:
        # 只差 bridge：直接插在 </head> 之前（config.js 早已在它前面）
        html = _insert_before_head(html, bridge_block)
        print(f'已补内联 bridge.js：{out}')
    else:
        block = CONFIG_MARK + '\n' + CONFIG_TAG + '\n' + bridge_block
        html = _insert_before_head(html, block)
        print(f'已合成 {out}（内联 {len(bridge_block) / 1024:.0f} KB 脚本 + 外链 config.js）')

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(html.encode('utf-8'))
    print(f'输出文件大小：{out.stat().st_size / 1024 / 1024:.1f} MB')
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
