# 1000亿分之一 · 部署手册（网页端）

本文只讲**网页侧**怎么上线、上线后看起来是什么样、以及几张"出错时该看到什么"的对照表。
玩法/指令说明见 `docs/FEATURES.md`。

---

## 1. 两种部署形态

| 形态 | 页面地址 | `BCARDS_API_BASE` | 备注 |
| --- | --- | --- | --- |
| **同源部署**（插件自己发页面） | `https://<机器人域名>/bcards/` | 留空字符串 | 最省事，接口按相对路径访问 |
| **跨域部署**（页面放 GitHub Pages） | `https://<用户名>.github.io/<仓库>/` | 插件域名，如 `https://bot.521ht.top` | 必须配 CORS 白名单 + 接口上 HTTPS |

同源部署时，`/bcards/` 返回的是 `assets/web/index.html`（原版页面 + 内联 `bridge.js`），
`/bcards/config.js` 由服务端动态追加一行 `window.BCARDS_QLOGO_APPID = '<web.qlogo_appid>'`。

### 1.1 配置项（`data/config.yaml`）

```yaml
web:
  # 跨域白名单：填页面所在的"源"（协议 + 域名，不带仓库路径、不带结尾斜杠）
  allowed_origins:
    - https://htyyds1000.github.io
  # 网页地址：/登录 回复的链接 = 这个地址 + #token=<令牌>
  site_url: https://htyyds1000.github.io/100bcards-elainabot/
  # 左侧头像用的 QQ 官号 AppID（默认 102000590 = 本机器人）
  qlogo_appid: 102000590
```

### 1.2 把网页部署到 GitHub Pages

```bash
cd /home/dsh/100cards/elainabot/plugins/bcards100
# 1) 用原版 index.html 重新合成（bridge.js 改过会自动就地替换，不必手动删文件）
python3 tools/build_site.py /home/dsh/100cards/original_100bcards/original/index.html
# 2) 推到 gh-pages（脚本自己生成 config.js：接口域名 + 网页地址）
API_BASE="https://bot.521ht.top" ./tools/publish_pages.sh
```

三条前置条件，少一条页面就是白屏 / "连不上服务器"：

1. **接口必须上 HTTPS** —— https 页面请求 http 接口会被浏览器按混合内容直接拦掉；
2. **页面所在的源要进 `web.allowed_origins`** —— 跨域请求必须精确匹配 `Origin`，
   不带结尾斜杠、不带仓库路径；
3. **`web.site_url` 要是玩家手机能打开的 https 地址** —— `/登录` 回复的链接就是它。

nginx 侧建议对 `/bcards/` 开 gzip（原版页面 7.3MB → 约 1.4MB）：

```nginx
gzip on;
gzip_types text/html application/javascript image/svg+xml;
gzip_min_length 1024;
```

---

## 2. 插件关闭时的表现

插件总开关是配置项 `enabled`（`data/config.yaml` 顶层，或 QQ 里改）：

```yaml
enabled: false
```

关掉之后**不会黑屏、也不会报错**，行为是固定的三条：

### 2.1 `/bcards/` 直接回一页静态提示

| 项目 | 值 |
| --- | --- |
| HTTP 状态 | **200**（故意不用 503：浏览器会把 503 当错误页，反而看不到我们的文案） |
| 页面体积 | 约 1.3 KB（**不加载** 7MB 原版页面，也不注入 bridge） |
| 标题 | `1000亿分之一 · 插件已关闭` |
| 正文 | `管理员已关闭本插件，网页端暂不可用。请在 QQ 里联系管理员。` |
| 排查标记 | `<body data-bcards="disabled">`（`curl -s .../bcards/ \| grep -c 'data-bcards="disabled"'`） |
| 缓存 | `Cache-Control: no-store, must-revalidate`（重新开启后刷新立刻生效） |

### 2.2 所有接口一律 503

`/api/ext/bcards100/*` 下的**每一个**接口（登录、轮询、whoami、存档读写、状态、预览）
都返回同样的结构化 JSON：

```json
HTTP/1.1 503 Service Unavailable
{"ok": false, "reason": "disabled", "error": "插件已关闭，网页暂不可用"}
```

* `reason: "disabled"` 是给网页用的机器可读标记 —— `bridge.js` 靠它区分
  "插件被关了"与"网络不通"，所以只会显示「插件已关闭」，不会出现"连不上服务器"这种误导；
* 503 响应**照样带 CORS 头**（命中白名单时），否则托管在 GitHub Pages 的页面读不到这段 JSON；
* `OPTIONS` 预检仍然 204 放行 —— 预检也被 503 的话浏览器只会报 CORS 错误，
  页面就永远看不到"插件已关闭"。

### 2.3 网页侧与存档

* 托管在 GitHub Pages 的页面打开后会先同步读 `/state`，拿到 503 + `reason=disabled` 就
  显示静态提示层「插件已关闭」，**不写 `localStorage`**，本地存档镜像原样保留；
* 玩家正在玩的时候插件被关掉：下一次回写存档收到 503 就会停下同步并显示同一句提示；
* **存档不会丢**：数据一直在服务端 sqlite 里，重新 `enabled: true` 后刷新页面接着玩。

---

## 3. 头像来源与隐私说明

登录成功后，网页**左上角**会显示一个 32×32 的圆形头像（旁边一行 11px 的「已登录」）。

### 3.1 地址规则

```
https://q.qlogo.cn/qqapp/<appid>/<openid>/100?time=<毫秒时间戳>
```

| 片段 | 来源 |
| --- | --- |
| `appid` | 配置 `web.qlogo_appid`，默认 `102000590`（本机器人）。同源部署由 `/bcards/config.js` 下发为 `window.BCARDS_QLOGO_APPID`；GitHub Pages 上那份 config.js 没有这一行时，`bridge.js` 用内置默认值 |
| `openid` | `GET /api/ext/bcards100/login/whoami` 返回的 `user_id`，也就是存档的 user key |
| `?time=` | 前端 `Date.now()`，用来打破 CDN 缓存：玩家换了头像不会一直显示旧图 |

举例（`user_id = test-openid`）：

```
https://q.qlogo.cn/qqapp/102000590/test-openid/100?time=1730000000000
```

### 3.2 隐私边界

* **只发 openid 给腾讯自己的头像域名** `q.qlogo.cn`，不经过任何第三方；
* `img` 带 `referrerpolicy="no-referrer"`：请求头像时**不发送 Referer**，
  网页地址（含仓库名）不会泄露给头像服务；
* 头像**只在前端内存里拼地址**，不写 `localStorage`、不进存档、不落日志；
  `whoami` 里的 `openid` 字段仍是掩码（`test****enid`），完整值只在 `user_id` 字段里回给
  "拿 token 的那个人"本身 —— 那是他自己的身份，不算额外泄露；
* 头像纯粹是装饰：`pointer-events: none` 不挡任何按钮，`onerror` 时整块直接移除，
  头像服务挂掉/被墙都不影响页面，也不显示任何占位破图。

### 3.3 位置与遮挡

* 头像 `position: fixed; left: 10px`，`z-index: 2147482400`（低于全屏提示层 2147483000，
  所以登录/错误提示出现时会被盖住）；
* 顶部通栏提示条 `#bcards-boot-hint` 在 `top: 8px`，会挡住头像，所以：
  **提示条还在时头像下移到 `top: 46px`，提示条被摘掉（0/300/1000/2500ms 四拍内）后回到 `top: 10px`**。
  选这个方案而不是"等提示条消失才显示头像"，是因为提示条是 `build_site.py` 预置的死 HTML，
  万一 `bridge.js` 没跑起来就永远没人摘它 —— 那样头像也永远不出现，排查时更难定位；
* 底部自绘导航 `#bcards-dock` 在底部，与头像没有交集。

---

## 4. 自测清单（每次改完网页都跑一遍）

```bash
cd /home/dsh/100cards/elainabot
PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 plugins/bcards100/tools/web_demo.py --port 8099
```

```bash
# 正常：页面里有内联 bridge
curl -s localhost:8099/bcards/ | head -c 200
curl -s localhost:8099/bcards/ | grep -c 'bcards:inline-bridge'      # ≥1

# 关闭：把 data/config.yaml 的 enabled 改成 false，等 4 秒（配置缓存 3 秒）
curl -s -o /dev/null -w '%{http_code}\n' localhost:8099/bcards/      # 200
curl -s localhost:8099/bcards/ | grep -c 'data-bcards="disabled"'    # ≥1
curl -s -o /dev/null -w '%{http_code}\n' localhost:8099/api/ext/bcards100/state   # 503

# 身份与头像
TOKEN=$(python3 -c "...auth.issue_for('test-openid')...")
curl -s "localhost:8099/api/ext/bcards100/login/whoami?token=$TOKEN"  # 含 "user_id": "test-openid"

# 发布后
curl -s "https://htyyds1000.github.io/100bcards-elainabot/?v=30" | grep -c 'qlogo'   # ≥1
```

改了 `assets/web/bridge.js` **必须**重新 `build_site.py`（页面里是内联副本）+ 重新发布，
否则线上还是旧脚本。
