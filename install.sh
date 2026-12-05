#!/usr/bin/env bash
# 用法：./install.sh /path/to/ElainaBot_v2
set -euo pipefail
TARGET="${1:?用法: ./install.sh <ElainaBot 目录>}"
PLUGINS="$TARGET/plugins"
[ -d "$PLUGINS" ] || { echo "找不到 $PLUGINS"; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rm -rf "$PLUGINS/bcards100"
cp -r "$HERE/bcards100" "$PLUGINS/bcards100"
echo "已安装到 $PLUGINS/bcards100"
python3 - "$TARGET" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import plugins.bcards100.main as m
print('导入成功:', m.__plugin_meta__['name'])
PY
