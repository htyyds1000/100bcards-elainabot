# 双端方案（修订版）：原版网页不动 + 登录绑定 + 机器人抽卡 + 统一用我们的渲染

## 一、目标（按你的要求）

| 要求 | 落地口径 |
| --- | --- |
| 网页端和原来一样 | 原版 `index.html` 的**玩法、UI、渲染、动画一律不改**；只是把"浏览器本地存档"换成"服务端托管存档"，并加一个登录浮窗 |
| 就加个绑定可以登录 | 网页点「登录」→ 出 6 位绑定码 → QQ 里发 `/绑定 123456` → 网页拿到 token，此后按 QQ 身份读写同一份存档 |
| 机器人可以抽卡 | 插件本来就能抽；重点是**与网页共用同一份存档** |
| 卡面用现在的渲染 | 机器人出图走 Pillow（`render/card_image.py`）；网页仍用原版 canvas —— 像素场景层是**逐字节一致**的，所以同一张卡两边观感相同 |

一句话：**一份存档，两个客户端，各自用原本的渲染**。

### 数据只有一份：服务端

- 存档的**唯一权威来源 = 服务端的 sqlite**（`plugins/bcards100/data/saves.db`），按 QQ 身份分表
- 网页端的 `localStorage` **只是运行时镜像**：每次打开页面都必须先向服务端取存档，
  取不到就停在登录页；页面内原版代码写 `localStorage` 时被 bridge 截获并回写服务端，
  **本地永远不会成为第二个数据源**（换设备/清浏览器缓存都不丢档）
- 机器人端直接读写同一份存档 → 两端看到的是同一个东西，不存在"两份要对账"的问题

## 二、核心机制：存档托管（不改原版代码）

原版所有进度都存在 `localStorage['human-archive-pixel-2']`（JSON）。
我们的 `game/save.py` 就是原版 `load()/storeSave()` 的 1:1 移植，**键名与校验规则完全一致**，所以可以这样桥接：

```
页面打开
  └─ bridge.js: GET /api/ext/bcards100/state (带 token)
        └─ 把返回的存档 JSON 写进 localStorage['human-archive-pixel-2']
              └─ 原版脚本照常启动，读到"自己的"存档 → 玩法完全不变

原版每次 storeSave() 写 localStorage
  └─ bridge.js 监听 storage 事件（同页面写入用 setItem 拦截）→ 防抖 500ms
        └─ POST /api/ext/bcards100/state {save, revision}
```

- **零侵入**：不需要改原版一行 JS，只在 `</body>` 前注入一个 `<script src="/bcards/bridge.js">`（由服务端在返回 HTML 时插入，用户的原版文件保持原样）
- **机器人抽卡**：写同一份存档（`store` 表按绑定用户区分）→ 网页刷新即见
- **网页抽卡**：原版逻辑照常，500ms 内同步回服务端 → 机器人的 `/图鉴` 立刻能看到

### 冲突与并发
- 同一账号可在多端同时登录，但都读写**同一份服务端存档**（这是唯一数据源）
- 存档带 `revision` 单调递增；`POST /state` 必须带上次读到的 revision
- 冲突（两端同时改）→ 服务端返回 `409` + 最新存档；bridge 弹一句「网页与机器人同时操作，已采用较新的一份」（保留 `parked` 字段，卡片不会真的丢）
- 抽卡的 `pity/drama/urPity` 天然在同一份存档里，不会出现"两边各自保底"

## 三、绑定与登录

```
网页：[登录] → POST /api/ext/bcards100/login/new   → {code: "A7K2Q9", expires_in: 300}
QQ ：/绑定 A7K2Q9                                  → 写入 bindings(openid ↔ 网页会话)
网页：轮询 POST /api/ext/bcards100/login/poll {code} → {token}   （token=随机 32 字节，存 httpOnly cookie）
```

- token 存 `bindings(token, openid, created_at, last_seen)`，默认 30 天有效
- **必须登录才能玩**：未登录时网页显示登录浮层，原版脚本不启动（下载到本地存档都不会跑），登录成功后才加载游戏
- 登录态失效（token 过期）→ 自动回到登录浮层，不会静默丢进度

## 四、接口（都在 `/api/ext/bcards100/` 下）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/login/new` | 生成 6 位绑定码（5 分钟有效） |
| POST | `/login/poll` | 轮询换 token |
| GET | `/login/whoami` | 当前 token 对应 QQ 昵称/等级（网页显示"已登录为 xxx"） |
| GET | `/state` | 取存档（原版格式）+ revision |
| POST | `/state` | 提交存档（带 revision，冲突返回 409） |
| GET | `/preview` | **已有**：按 `id/age/width` 出 PNG（机器人同款渲染） |
| POST | `/draw` | （可选）网页调用后端抽卡；默认不用，网页自己的原版逻辑抽 |

所有写接口：`auth=True` + token 校验 + 简单限频（每用户 60s 内 ≤20 次写）。

## 五、机器人侧改动

1. `/绑定 <码>` 新指令（`handlers/bind.py`）：校验绑定码 → 写 `bindings` 表 → 回复「网页已登录，你的存档将与我共享」
2. 抽卡/市场/图鉴等**不用改**：已经读写 `store.get_save(user_id)`；只要网页请求解析出的 user 与 QQ 的 `user_id` 一致，存档天然共享
3. 卡面渲染继续走 `render/service.render_card_png`（Pillow），不变
4. 新增 `/主页` 指令：回一个网页链接（带一次性登录链接参数，点开自动登录）

## 六、网页资源怎么提供

- 插件不内置原版 7.3MB 的 `index.html`（版权 + 体积），改为**用户自己放**：
  `plugins/bcards100/assets/web/index.html`（把原版 `original/index.html` 复制进去即可）
- 路由 `GET /bcards/` 返回该文件，并在 `</body>` 前注入 `bridge.js`（服务端字符串插入，不改磁盘上的文件）
- 文件不存在时，`/bcards/` 返回一页说明："请把原版 index.html 放到 assets/web/ 下"
- `bridge.js` 约 150 行：登录浮窗 + 存档拉取/回写 + 状态提示

## 七、阶段与验收

| 阶段 | 内容 | 工作量 | 验收 |
| --- | --- | --- | --- |
| P1 | 绑定链路：`bindings` 表、`/login/new|poll|whoami`、QQ `/绑定` 指令 | 0.5 天 | 网页拿到 token，QQ 回「已绑定」 |
| P2 | 存档托管：`/state` GET/POST + revision 冲突处理 | 0.5 天 | 两端改存档互见；冲突返回 409 |
| P3 | `bridge.js` + `/bcards/` 路由（HTML 注入） | 1 天 | 打开网页自动登录、抽卡后机器人 `/图鉴` 立刻可见 |
| P4 | `/主页` 链接 + 已登录状态提示 + 限频 | 0.3 天 | 点链接直达已登录网页 |

**P1+P2 完成即可用**（网页抽卡 → 机器人看得到）；P3 是体验闭环。

## 七点五、首次登录的本地进度

既然数据只有一份，就没有"合并"这回事。只处理一个边界：

- 用户**未登录时网页不允许玩**（所以正常情况下本地没有进度）
- 若用户之前用旧版网页留下过 `localStorage` 存档，首次登录时弹一次询问：
  「导入本地进度到你的账号」/「忽略并清空」；导入 = 用服务端 `save.normalize()` 校验后
  **一次性写入**，随后清掉本地副本，此后永远以服务端为准

## 八、风险

- **存档体积**：原版存档含 `trophy.seen` 等，通常 10–50 KB，`/state` 全量读写没问题；卡片多时（>2000 张）约 200 KB，仍可接受
- **写冲突**：revision 乐观锁 + 409 兜底；极端情况（两端同时抽）会丢一次抽卡结果，但不会丢卡（`keys` 是追加，服务端做并集合并而不是覆盖）
- **安全**：绑定码 5 分钟 + 一次性；token httpOnly；写接口限频；`/bcards/` 只服务静态页
- **不改原版文件**：注入在响应里做，用户随时可换成原版新版 HTML 而不丢失桥接能力
