"""woff -> otf：原版内嵌两个字体（Archive 400/750）以 woff 形式 base64 存在 HTML 里。

woff 的每张表都是 zlib 压缩的原始 sfnt 表，这里解压后重新组装成 OTF，供 Pillow/FreeType 使用。
"""
import struct, zlib, sys, os
from pathlib import Path

def woff_to_otf(woff: bytes) -> bytes:
    assert woff[:4] == b'wOFF', 'not a woff file'
    flavor, length, num_tables = struct.unpack('>4sIH', woff[4:14])
    tables = []
    off = 44
    for _ in range(num_tables):
        tag, toff, comp_len, orig_len, checksum = struct.unpack('>4sIIII', woff[off:off + 20])
        off += 20
        raw = woff[toff:toff + comp_len]
        data = zlib.decompress(raw) if comp_len < orig_len else raw
        assert len(data) == orig_len, (tag, len(data), orig_len)
        tables.append((tag, checksum, data))
    tables.sort(key=lambda t: t[0])
    num = len(tables)
    # sfnt 头部
    entry_selector = 0
    while (1 << (entry_selector + 1)) <= num:
        entry_selector += 1
    search_range = (1 << entry_selector) * 16
    range_shift = num * 16 - search_range
    header = struct.pack('>4sHHHH', flavor, num, search_range, entry_selector, range_shift)
    dir_size = 16 * num
    offset = 12 + dir_size
    directory = b''
    body = b''
    for tag, checksum, data in tables:
        pad = (-len(data)) % 4
        directory += struct.pack('>4sIII', tag, checksum, offset + len(body), len(data))
        body += data + b'\0' * pad
    return header + directory + body

def main():
    src = Path('/home/dsh/100cards/analysis/fonts')
    out = Path('/home/dsh/100cards/elainabot/plugins/bcards100/assets/fonts')
    out.mkdir(parents=True, exist_ok=True)
    for i, weight in enumerate(['400', '750']):
        woff = (src / f'archive{i}.woff').read_bytes()
        otf = woff_to_otf(woff)
        path = out / f'archive{weight}.otf'
        path.write_bytes(otf)
        print(path, len(otf))

if __name__ == '__main__':
    main()
