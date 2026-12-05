# 部署与排错手册

面向**架机器人的人**：怎么把「1000亿分之一」装进 ElainaBot v2、怎么配、出问题怎么查。
只想玩的人看 [FEATURES.md](FEATURES.md)；想改代码的人看 [ARCHITECTURE.md](ARCHITECTURE.md)。

全文命令都可以直接复制执行，`<ElainaBot>` 换成你自己的机器人目录（例如 `/opt/ElainaBot`）。

---

## 1. 环境要求

| 项目 | 要求 | 说明 |
| --- | --- | --- |
| ElainaBot | v2（插件体系 `core.plugin`） | 需要 `core/plugin/decorators.py` 里的 `handler` / `on_load` / `on_unload` 与 `core.plugin.web_pages` |
| Python | **≥ 3.11** | 跟随框架的 `requires-python = ">=3.11"`；本插件不用 3.12 特性，但别指望 3.10 及以下 |
| 必装依赖 | **Pillow ≥ 10** | `plugins/bcards100/requirements.txt` 里唯一必需的第三方库 |
| 可选依赖 | numpy（默认注释掉） | 装了之后渐变渲染走向量化、出图更快；**没装也完全正常**，渲染结果一致（退回 64×64 小图采样再放大） |
| 磁盘 | 约 6 MB 代码/数据 + 运行时 `data/` | `packdata/` 4 MB、`assets/fonts/` 1.5 MB；运行时 `data/saves.db` + `data/cache/`（缓存上限由配置 `render.cache_mb` 控制，默认 64 MB） |
| 网络 | 无需外网 | 抽卡、渲染全在本地算；只有 QQ 平台消息收发走框架 |

字体说明：卡面汉字用插件自带的 `assets/fonts/archive400.otf` / `archive750.otf`（与原版网页同款子集），
提示图另外找系统中文字体（见 §3.4「字体」），**不需要额外装字体也能跑**。

---

## 2. 安装

### 2.0 铁律：目录名必须是 `bcards100`

框架把 `plugins/` 下的**目录名当成 Python 包名**导入，所以目录名必须是合法的 Python 标识符：

- ✅ 合法：`bcards100`、`b_cards`、`bcards2`
- ❌ 非法：`100bcards-elainabot-main`（有连字符）、`100bcards`（数字开头）、带空格或中文的名字

最终路径必须长这样：

```
<ElainaBot>/plugins/bcards100/main.py
<ElainaBot>/plugins/bcards100/runtime.py
<ElainaBot>/plugins/bcards100/game/…
<ElainaBot>/plugins/bcards100/render/…
<ElainaBot>/plugins/bcards100/handlers/…
```

> 名字不对时插件不会「安静地失败」，`main.py` 会主动抛一条中文 `RuntimeError` 告诉你该怎么改名（见 §5.1）。

### 2.1 方式 A：git clone，只复制 `bcards100`（推荐）

```bash
git clone https://github.com/htyyds1000/100bcards-elainabot.git /tmp/bcards
cp -r /tmp/bcards/bcards100 <ElainaBot>/plugins/
rm -rf /tmp/bcards
pip install -r <ElainaBot>/plugins/bcards100/requirements.txt
```

### 2.2 方式 B：下载 zip 后只取内层目录

```bash
cd <ElainaBot>/plugins
unzip ~/Downloads/100bcards-elainabot-main.zip     # 解出 100bcards-elainabot-main/
cp -r 100bcards-elainabot-main/bcards100 .
rm -rf 100bcards-elainabot-main
pip install -r bcards100/requirements.txt
```

### 2.3 方式 C：一键脚本 `install.sh`

仓库根目录的 `install.sh` 会做三件事：删掉旧的 `plugins/bcards100`、复制新的、再用一次 `import` 验证。

```bash
cd /tmp/bcards          # 仓库根目录（含 install.sh 与 bcards100/）
./install.sh <ElainaBot>
# 期望输出：已安装到 <ElainaBot>/plugins/bcards100
#           导入成功: 1000亿分之一
```

脚本内容等价于：

```bash
rm -rf <ElainaBot>/plugins/bcards100
cp -r bcards100 <ElainaBot>/plugins/bcards100
```

`install.sh` 不做 `pip install`，Pillow 仍需自己装（见 §2.4）。

### 2.4 装依赖（三种方式都要做）

```bash
# 装进当前 Python 环境
pip install -r <ElainaBot>/plugins/bcards100/requirements.txt

# 或者只用框架自己的环境（venv）
<ElainaBot>/.venv/bin/pip install -r <ElainaBot>/plugins/bcards100/requirements.txt
```

确认一下：

```bash
python3 -c "import PIL, sys; print(sys.version.split()[0], 'Pillow', PIL.__version__)"
# 期望：3.11.x Pillow 12.x （Pillow ≥ 10 即可）
```

---

## 3. 框架配置

### 3.1 `config/bot.yaml`

插件本身没有机器人凭据，全部沿用框架的机器人配置。最少要填 `appid` / `secret`：

```yaml
bots:
  - enabled: true
    appid: "你的 APPID"
    secret: "你的密钥"
    owner_ids:               # 主人 OpenID 列表，管理指令靠它判定
      - "你的 OpenID"
```

- `owner_ids` **为空时不会报错**，但 `/设置` `/导出` `/导入` 会一律回复「这个指令只有机器人主人可以使用」，
  日志里同时还会有 `bot.yaml 没有配置 owner_ids：管理指令将不可用` 的 warning。
- 关掉「仅主人可管理」：插件配置 `owner_only_admin: false`（见 §4）。

### 3.2 事件订阅（按钮必需）

插件要收到三类事件，缺一个就有一块功能不能用：

| 事件 | 常量 | 少了会怎样 |
| --- | --- | --- |
| 群聊 @ 机器人 | `GROUP_AT_MESSAGE_CREATE` | 群里 @ 机器人发指令完全无反应 |
| 单聊消息 | `C2C_MESSAGE_CREATE` | 私聊发指令无反应 |
| 交互回调 | **`INTERACTION_CREATE`** | 文字指令都正常，但**所有按钮点了没反应**（这是最容易漏的一项） |

框架的 WebSocket 默认 intents 已经包含这三类（`core/network/websocket.py` 的 `_BASE_INTENTS`），
一般不需要额外配置。需要检查的两处：

1. **平台侧**：QQ 开放平台里该机器人要开通群聊/单聊消息能力，并且机器人已被拉进群（沙箱环境同理）。
2. **框架侧**：`config/bot.yaml` 里的 `message.interaction_explicit_only`。
   - 默认 `false`：`INTERACTION_CREATE` 会分发给所有处理器，本插件照常工作。
   - 设为 `true`：只有 `event_types` 显式声明了 `INTERACTION_CREATE` 的处理器才收得到。
     本插件的按钮入口 `handlers/interactions.py` **已经显式声明**，所以设为 `true` 也能用；
     你自己加的处理器则必须声明。

### 3.3 插件配置文件 `data/config.yaml`

首次加载自动生成（带中文注释），路径：

```
<ElainaBot>/plugins/bcards100/data/config.yaml
```

生成结果就是这样（与 `runtime.py` 的 `DEFAULT_CONFIG` 一一对应）：

```yaml
# 1000亿分之一 插件配置（首次加载时自动生成，可直接改；字段说明见 runtime.DEFAULT_CONFIG）
enabled: true  # 插件总开关；false 时所有指令只回复维护提示
# 渲染设置
render:
  card_width: 760  # 卡面渲染宽度（像素），建议 640 / 760 / 900 / 1080
  share_width: 600  # 分享卡宽度（像素），原版 600
  show_collect_index: true  # 卡面是否显示收藏序号（同人同月龄只算一张）
  show_level: false  # 卡面是否显示等级标记
  talent_rows: 0  # 天赋最多显示几行，0 表示不限制
  cache_mb: 64  # 图片缓存上限（MB），同时约束内存与磁盘缓存
# 玩法设置
gameplay:
  base_pack_size: 0  # 一次 /抽卡 连开几个基础包（1~5），0 表示按卡包自带张数
  market_refresh_hint: true  # 市场消息里是否提示下次刷新倒计时
# 礼物设置
gift:
  daily_limit: 3  # 每人每天最多领取几份礼物（原版 3）
owner_only_admin: true  # /设置 /导出 等管理指令是否仅机器人主人可用
```

逐条说明（默认值取自 `runtime.DEFAULT_CONFIG`，注释取自 `runtime.CONFIG_COMMENTS`）：

| 配置项 | 默认 | 作用 | 备注 |
| --- | --- | --- | --- |
| `enabled` | `true` | 插件总开关 | `false` 时所有指令与按钮只回维护提示 |
| `render.card_width` | `760` | 卡面宽度（高度恒为宽度的 2 倍） | 实际会被夹到 **320~1440**；常用 640 / 760 / 900 / 1080 |
| `render.share_width` | `600` | 分享卡宽度 | 原版就是 600（高度 800）；同样夹到 320~1440 |
| `render.show_collect_index` | `true` | 卡面右下角是否画收藏序号 `#0183` | 只影响卡面；存档里的序号永远存在 |
| `render.show_level` | `false` | 卡面是否显示等级标记 | **当前渲染器还没有画等级标记**：这是一个预留开关，改成 `true` 画面不变（详见 §6 注释） |
| `render.talent_rows` | `0` | 天赋最多显示几行，`0` = 不限制 | **当前版本未接入渲染**：卡片天赋永远全部列出，改它不生效 |
| `render.cache_mb` | `64` | 图片缓存上限（MB），同时约束内存与磁盘 | 下调会立刻淘汰旧缓存；`0` 会被当成 1MB |
| `gameplay.base_pack_size` | `0` | 每次 `/抽卡` 连开几张（1/3/5/10） | `0` = 按卡包自带张数；名人包（famous）强制 1 张，不受影响 |
| `gameplay.market_refresh_hint` | `true` | 市场消息里是否显示「下次刷新 x 分 y 秒」 | 关掉只是少一行文字 |
| `gift.daily_limit` | `3` | 每人每天最多领几份礼物 | 原版 3；`0` 表示不限 |
| `owner_only_admin` | `true` | `/设置` `/导出` `/导入` 是否仅机器人主人可用 | 判定依据是 `bot.yaml` 的 `owner_ids` |

改完不用重启：配置有 3 秒缓存，`/设置` 里的按钮改完会立刻 `invalidate` 缓存；
手改 YAML 的话最多等 3 秒生效。

### 3.4 字体（一般不用管）

- **卡面**：固定用插件自带的 `assets/fonts/archive400.otf`、`archive750.otf`，不需要系统字体。
- **提示图**（帮助/市场/奖杯等纯文字图）：按顺序找 `assets/fonts/ui-bold.otf` → `~/.local/share/fonts/`
  下的思源/LXGW/Noto → `/usr/share/fonts/` 下的 Noto CJK / 文泉驿；
  都找不到时会退化成内置 Archive 子集并在日志里 warning
  （`未找到可用的中文界面字体…`），提示图里个别字可能缺字，但不会崩。
- 想指定字体：环境变量 `BCARDS100_UI_FONT=/path/to/font.otf`（绝对路径，或相对插件的资源路径）。

### 3.5 运行时目录

首次启动后 `plugins/bcards100/data/` 下会自己长出来：

| 路径 | 内容 | 能不能删 |
| --- | --- | --- |
| `data/config.yaml` | 插件配置 | 删了会重新生成默认值 |
| `data/saves.db` | 所有玩家存档（sqlite，表单行 `saves(user_id, data, updated_at)` + `meta`） | **删了所有卡都没了** |
| `data/cache/` | 卡面 PNG 磁盘缓存 | 随便删，会自动重建 |
| `data/dev_out/` | 只有跑 `tools/dev_run.py` 时才出现的自测图 | 随便删 |
| `data/export_<uid>.json` | `/导出` 生成的长存档文件（短存档直接发文本，不落盘） | 随便删 |

`data/` 已在 `.gitignore` 里，不会被提交。

---

## 4. 装完验证（4 步）

### 4.1 能 import

```bash
cd <ElainaBot>
python3 -c "import plugins.bcards100.main as m; print('OK', m.__plugin_meta__['name'])"
# 期望：OK 1000亿分之一
```

### 4.2 处理器数量是 15（不是 0）

```bash
cd <ElainaBot>
python3 -c "
import plugins.bcards100.main
from core.plugin.decorators import _pending_handlers as h
print('处理器:', len(h))
print('名单:', '、'.join(sorted({x['name'] for x in h})))
"
# 期望：
# 处理器: 15
# 名单: 分享、卡包、图鉴、奖杯、导入存档、导出存档、市场、帮助、我的、抽卡、按钮回调、查卡、礼物、等级、设置
```

判定标准：**不是 0**，并且名单里有「按钮回调」。上表对应本仓库当前版本；
如果你合并了后续开发的新功能，数量会更多（多出来的指令/回调都算正常）。

框架启动日志里对应的一条是（`…` 是实际数字）：

```
加载完成 (… 个文件, 15 个处理器, 0.xx s)
```

### 4.3 不开 QQ 也能出图

```bash
cd <ElainaBot>
python3 plugins/bcards100/tools/dev_run.py --cmd "/抽卡"
python3 plugins/bcards100/tools/dev_run.py --all        # 一次跑完 /帮助 /抽卡 /市场 /图鉴
python3 plugins/bcards100/tools/dev_run.py --btn "bc:draw"   # 模拟点按钮
```

每条用例会断言「有图片输出且 > 20KB」，失败会打印堆栈，图片落在 `data/dev_out/`。

### 4.4 真机

私聊机器人发 `/帮助`，或群里 @机器人 发 `/帮助`：应当先出一张图 + 一段文字 + 一排按钮；
点按钮（如 🎴 抽卡）应当直接出抽卡结果。

### 4.5 Web 预览页（可选）

插件在框架面板注册了一个预览页与两个接口：

| 用途 | 地址 |
| --- | --- |
| 面板页面 | 机器人 Web 面板里 label 为「1000亿分之一」的一页（`assets/panel.html`） |
| 出图接口 | `GET /api/ext/bcards100/preview?id=0017252811549-0329&width=760`（直接返回 `image/png`） |
| 自检接口 | `GET /api/ext/bcards100/status`（模块就绪状态 / 渲染设置 / 缓存 / 存档统计） |

`/api/ext/...` 需要面板登录态，别指望用 curl 裸调；`preview` 还支持 `format=json`、
`age=…`、`collect=…`、`count=10&seed=42`（批量随机出 10 张卡）。

---

## 5. 排错表

每一条都是**现象 → 原因 → 解决**。日志统一在框架的控制台输出里看（插件用的是框架的 `ctx.log`）。

### 5.1 `ModuleNotFoundError: No module named 'plugins.100bcards-elainabot-main'`

**现象**：启动日志里出现 `No module named 'plugins.xxx'`（xxx 是带连字符/数字开头/中文的目录名），
或者干脆看到插件加载失败、指令无反应。

**原因**：`plugins/` 下的目录名不是合法 Python 标识符。框架把目录名当包名导入，
`100bcards-elainabot-main` 这种名字在 Python 里根本不是标识符，导入必然失败。

**解决**：把目录改名为 `bcards100`（或任何字母开头的下划线/字母/数字组合）：

```bash
cd <ElainaBot>/plugins
mv 100bcards-elainabot-main bcards100     # 推荐；或 cp -r 100bcards-elainabot-main/bcards100 .
python3 -c "import plugins.bcards100.main as m; print('OK', m.__plugin_meta__['name'])"
```

本插件在 `main.py` 里对这种情况做了显式捕获，会直接抛一条中文说明（含正确的 `cp`/`mv` 命令），
所以先看日志里有没有「插件目录名必须是合法的 Python 标识符」这句话，有就照它改。

### 5.2 `ImportError: cannot import name 'commands' from partially initialized module … (unknown location)`

**现象**：加载时报 `cannot import name 'commands'`，括号里带 `(unknown location)`，
上下文里还提到循环导入（circular import）。

**原因**：`plugins/bcards100/handlers/` 目录下缺 `__init__.py`（不是包 → 导入路径全乱），
或者子模块之间出现**顶层循环导入**（A 在模块顶部 `from . import B`，B 又在顶部 `from . import A`，
Python 只能拿到"半初始化"的模块，于是连属性都找不到，报 `unknown location`）。

**解决**：

1. 确认包文件齐全（`__init__.py` 允许是空文件，但不能没有）：

   ```bash
   cd <ElainaBot>/plugins/bcards100
   ls handlers/__init__.py game/__init__.py render/__init__.py   # 三个都必须在
   ```

   缺了就补空文件：

   ```bash
   touch handlers/__init__.py game/__init__.py render/__init__.py
   ```

2. 确认 `handlers/__init__.py` 里的导入顺序是「底层 → 上层」：
   `buttons, texts → commands → share → interactions → web`。
3. 判断是否循环导入：`grep -n "^from \.\|^from \.\." handlers/*.py`。
   本插件的 `handlers/share.py` 用函数内惰性导入（`_cmd()`）来避免和 `handlers/__init__.py` 互锁，
   **不要**把它改回顶层 `from . import commands`，否则这条报错会稳定复现。

### 5.3 `NameError: name 'COPYRIGHT' is not defined`

**现象**：导入插件（或出帮助图）时报 `name 'COPYRIGHT' is not defined`；
一般发生在你自己改过 `handlers/texts.py` 之后。

**原因**：`HELP_FOOTER` 引用了 `COPYRIGHT`，而这个常量必须在**被引用之前**定义。
旧版本里 `COPYRIGHT` 定义位置不合适 / 被删掉了，于是模块级表达式 `HELP_FOOTER = ...COPYRIGHT...` 直接炸。

**解决**：当前仓库版本已修（`handlers/texts.py` 里 `COPYRIGHT = ''` 定义在 `HELP_FOOTER` 上方，
留空则不显示署名）。如果你是从旧版本升上来的：

```bash
cd <ElainaBot>
git -C /tmp/bcards pull   # 或重新执行 §2 的安装步骤，用新版覆盖 plugins/bcards100
python3 -c "import plugins.bcards100.main as m; print('OK')"
```

顺带提醒：这个常量是**刻意留空**的，插件默认不在卡面/提示图上打印任何署名。

### 5.4 插件「加载成功」，但 0 个处理器：指令毫无反应也不报错

**现象**：日志显示插件加载完成，`/帮助`、`/抽卡` 发出去完全没回应，**也没有任何异常**；
换个说法：`加载完成 (… 个文件, 0 个处理器, …)`。

**原因**：热重载 + `sys.modules` 缓存。框架热重载时只按 `plugins.<插件名>.` 前缀清理模块缓存；
如果目录曾经改过名、或上一次加载中途失败，`handlers` 子模块会残留在 `sys.modules` 里，
于是 `from . import handlers` 命中缓存、**不会重新执行 `@handler` 装饰器**，注册表里就是空的。

**解决**：当前版本 `main.py` 开头已经做了两件事（升级到这个版本即可）：
清掉 `sys.modules` 里本插件自己的子模块；再删掉父包上残留的 `handlers / game / render / runtime` 属性。

升级后先**用验证命令确认处理器数量不是 0**（见 §4.2），再重启（或让框架重新热重载）：

```bash
cd <ElainaBot>
python3 -c "
import plugins.bcards100.main
from core.plugin.decorators import _pending_handlers as h
print(len(h))"      # 只要不是 0 就说明注册成功（本版本是 15）
```

如果还是 0：清 `__pycache__` 后重启进程（不是热重载，是**真正重启**）：

```bash
find <ElainaBot>/plugins/bcards100 -name __pycache__ -type d -exec rm -rf {} +
```

### 5.5 按钮不显示 / 按钮点了没反应

**现象 A**：消息只有文字，没有按钮键盘。
**原因**：QQ 客户端键盘上限是 **5 行 × 5 列**，超出的行会被客户端截断甚至整条拒发。
**解决**：本插件的所有 `*_menu()` 都经过 `buttons.fit_keyboard()` 收口：超宽按 5 个折行，
超过 5 行则保留末尾那行（导航/返回）、裁掉中间的行。你自制键盘时也要走这个函数，
或自己保证 ≤5×5：

```python
from plugins.bcards100.handlers import buttons
rows = buttons.fit_keyboard(my_rows)
await event.reply(text, buttons=rows)
```

**现象 B**：按钮显示正常，点下去转圈/无反应。
**原因**：没收到 `INTERACTION_CREATE`（事件订阅问题，见 §3.2），或者点完 2 秒内没有应答。
**解决**：
1. 确认 `INTERACTION_CREATE` 已订阅（框架默认订阅；若开了 `message.interaction_explicit_only`，
   处理器必须显式声明 `event_types`）。
2. 插件侧已经在做动作**之前**先 `event.set_callback_code(0)`（QQ 要求 2 秒内 ACK），
   不要再往前面插耗时逻辑。
3. 按钮 `data` 必须以 `bc:` 开头才会进本插件的分发器；写成别的前缀会走别的处理器。

### 5.6 图片不显示（只看到文字 / 只有「正在加载」的破图）

**现象**：文字消息正常，但卡面图缺失、或图片位置只有一个破图占位。
**原因**与**解决**按顺序排查：

1. **Markdown 模式**。插件优先把图上传成素材、用 Markdown 内联：
   `![卡面 #760px #1520px](qqbot-media://…)` + 正文 + 按钮，**一条消息**发出去（`msg_type=2`）。
   - 平台/机器人没开 Markdown 能力（面板「机器人配置 → 消息处理 → `message.use_markdown`」，
     以及 QQ 开放平台侧对 Markdown 的授权）：Markdown 图不会被渲染。
   - 插件对这种情况有回退：`upload_media_image` 失败 → 回退「富媒体图片 + 文本」两条消息；
     Markdown 发送失败 → 同样回退。所以**正常情况下你至少能收到一条图片消息**。
   - 如果两条都没有，日志里会有 `Markdown 素材上传失败，回退富媒体图片` 或 `Markdown 发送失败，回退富媒体图片`，
     顺着这两句查平台的素材/消息接口报错。
2. **素材额度 100 张**。每个机器人只能存 100 张有效图素材；上传前若已满，框架会自动删掉
   「最早上传的那一张」再上传新的。所以**不要去手动清素材**，也不需要给插件配图床；
   但如果平台侧删素材失败，上传会中止并回退成富媒体图片（功能不受影响）。
3. **图片太大**：`render.card_width` 调到 1080 时卡面是 1080×2160，个别客户端预览吃力，
   建议 760（默认）或 900。
4. **缓存坏了**：极少数情况下 PNG 缓存文件损坏（磁盘写满）。

   ```bash
   rm -rf <ElainaBot>/plugins/bcards100/data/cache
   ```

   缓存随时可删，下次出图自动重建。

### 5.7 `RecursionError: maximum recursion depth exceeded`（出图时）

**现象**：`/抽卡`、`/帮助` 一出图就抛 `maximum recursion depth exceeded`，
环境里 **没有 numpy**。

**原因**：早期版本的渐变实现（`render/draw.py` 的 `linear_gradient`）在无 numpy 分支里用了递归，
图像一大就爆栈。

**解决**：当前版本已改成**无递归**：有 numpy 就向量化，没有就在 64×64 小图上纯 Python 采样再放大，
两条路径出图结果一致。升级即可。想更快可以装 numpy：

```bash
pip install "numpy>=1.24"     # 可选，不装也能正常工作
```

### 5.8 管理指令一律回「只有机器人主人可以使用」

**现象**：`/设置` `/导出` `/导入` 都回 `🔒 这个指令只有机器人主人可以使用。`，日志有
`bot.yaml 没有配置 owner_ids：管理指令将不可用`。

**原因**：`config/bot.yaml` 里该机器人的 `owner_ids` 为空，或者你的 OpenID 不在列表里。

**解决**：

```yaml
bots:
  - appid: "…"
    secret: "…"
    owner_ids:
      - "你的 OpenID"      # 注意：QQ 侧给的是 OpenID，不是 QQ 号
```

不确定自己的 OpenID？先发一条指令，在框架的消息日志里看 `user_id` 字段。
或者干脆把管理指令开放给所有人（不推荐）：

```yaml
owner_only_admin: false
```

### 5.9 提示图里中文变方块 / 缺字

**现象**：卡面正常（自带字体），但帮助图、市场图里的个别汉字是方框或空白。
**原因**：提示图用的是系统中文字体，机器上没有合适的 CJK 字体时退回 Archive 子集（子集不含全部汉字）。
**解决**：装一个中文字体，或用环境变量指定：

```bash
# Debian/Ubuntu
sudo apt install -y fonts-noto-cjk
# 或指定自己的字体文件
export BCARDS100_UI_FONT=/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf
```

日志里的 `提示图字体：<path>` 会告诉你最终用了哪个字体。

### 5.10 第一次抽卡很慢 / 偶发 `⌛ 这次处理超时了`

**现象**：插件刚启动后第一次抽卡要好几秒；极少数情况回「这次处理超时了」。
**原因**：启动时虽然做了数据/字体/首卡暖机，但卡面渲染是纯 CPU 的 Pillow 绘制；
首次渲染还要建字体缓存。单个动作的超时保护是 **120 秒**（框架 handler 总上限 300 秒）。
**解决**：
1. 启动日志里确认暖机成功：`渲染暖机完成：… 字节 / … ms`；失败会有 `渲染暖机失败：…`。
2. 把 `render.card_width` 从 1080 调回 760（像素量按平方增长）。
3. 装 numpy（可选，渐变更快）。
4. 机器 CPU 太弱时，减少同时抽卡的人数——渲染在线程池里跑，CPU 核数决定并发。

### 5.11 存档相关

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| `/导入` 报 `❌ 导入失败：…` | 存档文本不完整/不是本插件的格式 | 用 `/导出` 原样复制，别手动改 JSON |
| `/导出` 发来一个 `.json` 文件而不是文本 | 存档超过 1800 字，改走文件发送 | 正常行为；文件内容是完整存档 |
| 换机器后玩家数据全没了 | `data/saves.db` 没跟着搬 | 只搬 `plugins/bcards100/data/`（尤其 `saves.db`） |
| 存档库损坏打不开 | 异常断电等 | 停机器人 → 备份 `saves.db` → 删掉它让插件重建（数据会丢），或直接把备份文件换回去 |

---

## 6. 升级 / 卸载

### 升级（保留存档）

```bash
cd /tmp && rm -rf bcards && git clone https://github.com/htyyds1000/100bcards-elainabot.git bcards
rm -rf <ElainaBot>/plugins/bcards100.bak
cp -r <ElainaBot>/plugins/bcards100 <ElainaBot>/plugins/bcards100.bak   # 先备份
rm -rf <ElainaBot>/plugins/bcards100
cp -r /tmp/bcards/bcards100 <ElainaBot>/plugins/
cp -r <ElainaBot>/plugins/bcards100.bak/data <ElainaBot>/plugins/bcards100/data   # 把 data/ 搬回来
pip install -r <ElainaBot>/plugins/bcards100/requirements.txt
```

然后按 §4.1 / §4.2 验证，最后重启框架。

### 卸载

```bash
rm -rf <ElainaBot>/plugins/bcards100     # 连存档一起删
```

只想停用但保留数据：`enabled: false`（所有指令回维护提示），或者在框架面板里禁用插件。

---

## 7. 配置/开关的已知边界

这几条不是 bug，是当前实现的真实行为，写在这里免得你反复调配置：

- `render.show_level`：卡面渲染器**尚未绘制等级标记**，此开关目前不改变画面（只影响缓存键）。
- `render.talent_rows`：天赋行数限制**尚未接入渲染**，卡片始终列全部天赋。
- `render.card_width` / `render.share_width`：会被夹到 `320~1440`，超出范围的值按边界处理。
- `gameplay.base_pack_size`：只影响**非名人包**；名人包在原版规则里只能是 1 张，插件强制 `:1`。
- `gift.daily_limit`：按**自然日**（服务器本地时间的 `YYYY-MM-DD`）重置，不按 24 小时滚动。
