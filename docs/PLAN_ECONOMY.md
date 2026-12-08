# 金币经济 + 卡包商店 + 拍卖行（需求拆解与实现计划）

## 一、需求拆解

| # | 需求 | 落点 |
| --- | --- | --- |
| 1 | 网页去掉「说明」「存档数据」按钮 | `assets/web/index.html` 内联一段 CSS 隐藏这两个入口 |
| 2 | 网页部署在 GitHub Pages | 页面托管改到 Pages；插件只提供 HTTP API + CORS |
| 3 | 插件提供接口给网页 | 现有 `/api/ext/bcards100/*` 扩展：`/shop/*`、`/auction/*`、`/me` |
| 4 | 市场保留：每日免费基础包 + 等级里程碑黄金包 | 现有 `market.py` 逻辑不动（原版规则） |
| 5 | 其余卡包用金币买，价格后台可改 | 新增 `config: shop.prices`；默认按稀有度定价（见下） |
| 6 | 拍卖行：用户拍卖自己的卡 | 新表 + 后台任务结算（默认 1 天、价高者得） |
| 7 | 接入金币系统 | 复用框架 `modules/economy`（`get_balance/add_coins/deduct_coins/transfer`） |

## 二、默认价格表（金币，`config.yaml` 可改）

| 卡包档位 | 举例 | 默认价 |
| --- | --- | --- |
| normal（普通） | 基础包 | **10** |
| normal（国家/时代/主题） | 中国包、远古包、女性包 | 40 |
| blue（稀有） | 稀有包、稀有中国包 | 120 |
| purple（高级） | 超稀有包 | 400 |
| gold（黄金/名人） | 黄金包、名人包 | 1200 |
| mega / superRare | 超大稀有包 | 800 / 400 |
| past / namesake（前世/同名） | — | 60 |

定价规则：`config.shop.prices.<pack_kind> = 价格`，未配置则按所在 `shelf` 档位取默认值。
每日免费基础包（原版 5 分钟 CD + 每天次数）与等级黄金包**保持原版行为，不花金币**。

## 三、拍卖行规则

| 项 | 规则 |
| --- | --- |
| 上架 | `/拍卖 <编号> <起拍价>`，卡片立即从收藏锁定（移入 `auctions.items`，图鉴标记「拍卖中」） |
| 时长 | 默认 86400 秒（`config.auction.hours` 可改，1–168 小时） |
| 出价 | `/出价 <拍卖id> <金额>`，必须 ≥ 起拍价、且 ≥ 当前最高价 + `min_step`（默认 1） |
| 结算 | 后台任务每 60 秒扫一次到期拍卖：最高出价者得卡（卡进其收藏），卖家得金币；流拍则卡退回卖家 |
| 费用 | 成交税默认 0%（`config.auction.fee_rate` 可改，如 0.05 表示抽 5%） |
| 禁令 | 不能拍卖自己已出价的；不能重复出价低于当前价；出价时立即冻结买家金币（余额不足直接拒绝） |

## 四、需要框架侧确认的事项

1. **经济模块的调用方式**：示例里是 `module_manager.get('economy')` + `await eco.get_balance(event.appid, event.user_id)`。
   本插件会在 `game/economy.py` 里做**适配层**：拿不到模块时降级为"插件内自带金币账本"（同样存在 `saves.db`，
   接口签名一致），保证没有经济模块也能玩。
2. **跨站Cookie/HTTPS**：网页部署到 GitHub Pages 是 **https**，而插件接口目前是 **http**。
   浏览器会以「混合内容」直接拦掉 https→http 的请求 —— 需要给插件域名配 HTTPS（nginx + 证书即可）。
   在配好之前，Pages 上的页面**拿不到存档**（这是浏览器限制，不是代码问题）。
3. **CORS**：需要允许 `https://<用户名>.github.io` 带凭据访问（`Access-Control-Allow-Origin` 精确匹配 + `Allow-Credentials: true`），
   cookie 需 `SameSite=None; Secure`。这些都是插件侧配置项，实现里会做成 `config.web.allowed_origins`。

## 五、实现顺序

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| E1 | `game/economy.py` 适配层（模块优先、内置账本兜底）+ `/余额` 之类只读透传 | 有无经济模块都能查到余额 |
| E2 | `game/shop.py` + `/shop` 命令 + `POST /shop/buy`：金币买卡包，价格读配置 | 买一次扣币、包数 +N、余额正确 |
| E3 | `game/auction.py` + `/拍卖` `/出价` `/拍卖行` + 后台结算任务 | 上架→出价→到期→卡与金币正确转移 |
| E4 | 网页：隐藏「说明」「存档数据」按钮；Pages 部署说明 | 页面上这两个入口消失 |
| E5 | CORS + cookie 配置 + HTTPS 部署文档 | Pages 页面能登录并读写存档 |
