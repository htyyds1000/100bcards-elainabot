# 1000亿分之一 · ElainaBot v2 插件

把「1000 亿分之一」的卡牌收集玩法搬进 QQ：从 **1000 亿人**里抽卡，卡面是 84×44 的像素小场景 +
六维雷达 + 天赋 + 愿望，配 15 分钟市场、图鉴、奖杯、等级、礼物码与分享卡。
玩法数值与卡面画面全部用 **Python + Pillow** 实现：QQ 里就能玩完整套，数值与画面都在本地算、不依赖外部接口。

![卡面](docs/images/card.png)

<table>
<tr>
<td><img src="docs/images/share.png" alt="分享卡" width="300"></td>
<td><img src="docs/images/binder.png" alt="图鉴" width="330"></td>
</tr>
<tr>
<td align="center">分享卡（600×800，含礼物码）</td>
<td align="center">图鉴（按稀有度归档 / 翻页）</td>
</tr>
</table>

![卡包](docs/images/packs.png)

## 功能

**抽卡**
- 89 种卡包（基础 / 大洲 / 国家 / 稀有国家 / 时代 / 主题 / 稀有度 / 前世回忆 / 同名之缘 / 名人），一包 1 / 3 / 5 / 10 张
- 四套保底：R 保底、SR 保底、100 级后的 UR 保底、剧情（drama）保底每 3–6 包与 9–12 包各一档
- 确定性生成：编号 `NO. 人物编号-月龄` 唯一确定一张卡；新号第一张必是 N，新档自带 10 个基础包

**卡面渲染**
- Pillow 逐像素复刻：84×44 像素场景、稀有度卡纸、六维雷达、天赋胶囊、愿望、寿命条、编号与收藏序号
- 卡宽可配（默认 760，高 = 2× 宽），两层图片缓存（内存 LRU + 磁盘，默认 64 MB）
- 分享卡 600×800（原版 giftPicture 版式，含 12×12 位码与 25 位礼物码）、卡包图 312×450
- 分享卡图片可直接发进聊天，机器人解出 12×12 水印里的礼物码领卡（解不出就静默）

**市场 · 商店 · 拍卖**
- 市场：15 分钟货架 6 个报价（按档位权重 30/12/6/2 出包）、5 分钟免费基础包、等级里程碑免费黄金名人包
- 商店：金币买卡包，默认价 10 / 40 / 120 / 400 / 800 / 1200 / 60，可按卡包 key 或档位在 `shop.prices` 改价
- 拍卖行：上架即锁卡、出价即冻结金币、被超价当场退回、后台每 60 秒结算、成交税可配（默认 0）

**金币**
- 账本只有一本：一律走框架 `modules/economy`，插件不自带余额
- 没有经济模块时商店与拍卖整体不可用（不锁卡、不冻钱），市场免费渠道照常
- 不重复实现 `/余额` 等经济指令，只给指路提示

**成长与成就**
- 47 条奖杯轨道（白 / 蓝 / 紫 / 橙 / 彩虹 5 档）、10 格充能升级 + 宝箱、等级实时改变稀有度权重
- 图鉴按稀有度筛选 + 分数 / 收录 / 时间排序；收藏夹 ♥、前世回忆、同名之缘各成体系

**网页端**
- QQ 私聊发 `/登录` 拿 30 天有效的带 token 链接，点开即登录（`#token` 片段，不进访问日志）
- 服务端 sqlite 是唯一存档来源，网页只做镜像：revision 乐观锁，版本冲突回 409 并自动采用服务端存档
- `bridge.js` 自绘手机底部导航与左上角 QQ 头像；插件关闭时整页显示「插件已关闭」

**管理后台**
- 没有独立后台网页：管理动作是 QQ 里的 `/设置`（开关 + 二次确认重置）、`/导出`、`/导入`，默认仅主人可用
- 拍卖结算、图片缓存修剪都是插件内的后台任务，无需人工介入

**存档**
- 按用户存 `data/saves.db`（sqlite），字段名与原版 localStorage 存档一致，可导出文本 / 文件并导入
- `/查卡` 能算任意编号的卡面，但只读写你自己的存档

## 快速开始

```bash
# 1) 只复制插件本体到 ElainaBot 的 plugins/（目录名必须是 bcards100）
git clone https://github.com/htyyds1000/100bcards-elainabot.git /tmp/bcards && cp -r /tmp/bcards/bcards100 <ElainaBot>/plugins/

# 2) 装依赖（只有 Pillow）
pip install -r <ElainaBot>/plugins/bcards100/requirements.txt

# 3) 验证能 import（另外确认处理器数量不是 0，见 docs/DEPLOY.md §4.2）
cd <ElainaBot> && python3 -c "import plugins.bcards100.main as m; print('OK', m.__plugin_meta__['name'])"
```

然后在 `config/bot.yaml` 填好 `appid` / `secret`（管理指令还需要 `owner_ids`），重启机器人，
群里 @机器人 或私聊发 `/帮助` 就能玩。

> 目录名**不能**是 `100bcards-elainabot-main`、`100bcards` 这种带连字符或数字开头的名字——
> 框架把目录名当 Python 包名。三种安装方式见 [docs/DEPLOY.md](docs/DEPLOY.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/DEPLOY.md](docs/DEPLOY.md) | **部署与排错手册**：三种安装方式、框架与事件订阅（含按钮必需的 `INTERACTION_CREATE`）、配置项逐条说明、真机踩坑表（现象→原因→解决）、升级卸载 |
| [docs/FEATURES.md](docs/FEATURES.md) | **功能与玩法**：卡牌编号与稀有度、89 种卡包与权重、四套保底、全部指令与别名、市场/商店价目/拍卖行规则、金币系统、网页端登录、与原版网页的差异清单 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | **技术架构**：模块职责表、`id → person → PNG → Markdown` 数据流、精度验收方法与结果、校验脚本怎么跑、降级设计 |
| [docs/HISTORY/](docs/HISTORY/) | 历史文档（移植计划、移植契约），已过时，仅供追溯 |

## 精度

卡面与数值都是**逐位对齐**验证过的——用 Node 直接加载原版引擎当黄金基准（`tools/ref_harness.mjs`）：

| 项目 | 结果 |
| --- | --- |
| 像素场景 84×44 RGBA | 逐字节相同（870 样本 + 324 动画帧） |
| 身份 / 属性 / 天赋 / 评分 | 580 样本 100%（普通人 + 名人 + 特殊人物） |
| 愿望文本与 id | 11,274 样本 100% |
| 等级权重 | 1~200 级 × 5 档，**0 ULP** |
| 奖杯文案 | 47 条轨道 454/454 |

唯一已知差异：原版用 `sort(() => rng()-0.5)` 洗天赋池，依赖 V8 TimSort 的比较序列，
约 **0.22%** 的卡片天赋**位顺序**可能不同（天赋集合与数值完全相同）。
验收方法、复现命令与更多实测数字见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 自测（不需要 QQ、不需要 Node）

```bash
cd <ElainaBot>
python3 plugins/bcards100/tools/dev_run.py --cmd "/抽卡"   # 假 event 跑一条指令，断言出图 > 20KB
python3 plugins/bcards100/tools/dev_run.py --all           # /帮助 /抽卡 /市场 /图鉴
python3 -m pytest plugins/bcards100/tests -q               # 插件自带测试
```

## 仓库结构

```
bcards100/            插件本体（复制到 <ElainaBot>/plugins/ 的就是它）
  main.py             入口：配置、预热、热重载清理、Web 页面注册
  runtime.py          运行时适配（框架内用 ctx，框架外退化成插件自带 data/）
  game/               玩法引擎（纯函数）：身份、属性、天赋、愿望、抽卡、市场、商店、拍卖、礼物、等级、奖杯、存档
  render/             渲染（Pillow）：像素场景、卡面、分享卡、卡包图、渲染服务与缓存
  handlers/           接入：指令、按钮、按钮回调、Web 页面与登录接口、全部文案
  packdata/           53 份数据表（JSON）
  assets/             字体、预览页与网页桥接脚本
docs/                 部署 / 玩法 / 架构 / 历史文档 + 样例图
tools/                与原版对拍的校验脚本（开发用，Node 基准）
tests/                全量黄金基准测试
install.sh            一键安装脚本
```
