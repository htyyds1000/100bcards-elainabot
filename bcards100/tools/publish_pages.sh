#!/usr/bin/env bash
# 把网页（原版页面 + 内联 bridge）发布到 gh-pages 分支。
# 用法：./tools/publish_pages.sh [原版 index.html 路径]
#       登录方式：玩家在 QQ 私聊里发 /登录，点机器人回复的带 token 链接进来。
#       API_BASE = 插件接口域名；SITE_URL = 本网页地址（/登录 回复的链接用它）。
set -euo pipefail
PLUGIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_URL="${REPO_URL:-git@github.com:htyyds1000/100bcards-elainabot.git}"
API_BASE="${API_BASE:-https://bot.521ht.top}"
#: 网页自己的地址（= 插件配置 web.site_url，/登录 回复的链接就用它）
SITE_URL="${SITE_URL:-https://htyyds1000.github.io/100bcards-elainabot/}"
SRC="${1:-}"
TMP="$(mktemp -d)"

if [ -n "$SRC" ]; then
  python3 "$PLUGIN_DIR/tools/build_site.py" "$SRC"
fi

cd "$TMP"
git init -q -b gh-pages
# 原版页面（含内联 bridge）+ 桥接脚本 + 金币商店/拍卖行独立页（相对引用同目录的 config.js）
cp "$PLUGIN_DIR/assets/web/index.html" "$PLUGIN_DIR/assets/web/bridge.js" \
   "$PLUGIN_DIR/assets/web/shop.html" .
cat > config.js <<JS
/** 插件接口地址（HTTPS，不带结尾斜杠）。同源部署时留空字符串。 */
window.BCARDS_API_BASE = '${API_BASE}';
/** 本网页自己的地址（只用于"没有登录/链接失效"提示里告诉用户去哪拿链接）。 */
window.BCARDS_SITE_URL = '${SITE_URL}';
JS
touch .nojekyll
git add -A
git -c user.name="bcards" -c user.email="noreply@example.com" commit -q -m "publish pages $(date +%Y-%m-%d\ %H:%M)"
git remote add origin "$REPO_URL"
git push -f origin gh-pages
echo "已发布到 gh-pages（接口地址：${API_BASE}）"
echo "网页地址：${SITE_URL}"
echo "金币商店 / 拍卖行：${SITE_URL}shop.html（游戏页底部导航第 5 个「商店」直达）"
echo "登录方式：QQ 私聊机器人发 /登录，点它回复的带 token 链接（一次一条，30 天有效）。"
rm -rf "$TMP"
