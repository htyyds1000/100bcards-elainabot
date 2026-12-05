// 抽卡/市场的参考 harness：在 ref_harness.mjs 的基础上多导出抽卡与市场相关符号，
// 并支持"可复现随机数"（mulberry32）以便和 Python 侧逐次对比。
// 用法：node pack_ref.mjs --serve   （stdin/stdout JSON 行协议）
import fs from 'node:fs';
import vm from 'node:vm';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';

// 抽卡 / 市场相关符号（含它们依赖的底座）
const TARGETS = [
  // 底座
  'TOTAL', 'RECENT_WISH_LIMIT', 'BASE_CARD_WEIGHTS', 'GIFT_BLOCKS', 'GIFT_MULT', 'GIFT_OFFSET',
  'RARITIES', 'ATTRIBUTES', 'ABILITIES', 'TRAITS', 'HISTORICAL_ROWS', 'SPECIAL_PEOPLE',
  'identityOf', 'snapshot', 'loadPerson', 'drawSnapshot', 'drawPerson', 'personKey', 'nationOf',
  'birthGroup', 'rollBirthGroup', 'acceptsBirthDate', 'BIRTH_GROUPS', 'BIRTH_GROUP_WEIGHTS',
  'BIRTH_GEOGRAPHY_ACCEPT', 'weighted', 'pick', 'careerTalent',
  'availableWish', 'applyWish', 'rememberWish', 'historicalAgeBoundaries',
  // 等级（影响基础包权重与 UR 保底）
  'LEVEL_START', 'LEVEL_REFERENCE', 'LEVEL_CELLS', 'LEVEL_CHARGE', 'levelWeights', 'applyLevel',
  // 卡包
  'PACK_KINDS', 'packKind', 'packCards', 'packTiers', 'validPackKey', 'validKey',
  'rollCardTier', 'inverseRankMultiplier', 'RANK_SOURCES', 'INNATE_RANK_SOURCES',
  'HISTORICAL_TIERS', 'HISTORICAL_TIER_MASS', 'HISTORICAL_BONUS', 'DRAW_WEIGHT', 'FAMOUS_UR_SHARE',
  'LONGEVITY_IDS', 'REGIONAL_RESERVES', 'RETIRED_HISTORICAL_IDS', 'retiredHistoricalIds',
  'famousPackPool', 'drawFamousPack', 'drawTierId', 'drawGifted', 'drawTierCandidate',
  'drawNamedCandidate', 'drawFiltered', 'filterAccepts', 'filterAges',
  'pityWeights', 'urPityWeights', 'drawPityUR', 'pityAfterPack', 'advancePackPity', 'packPityProgress',
  'drawFromPack', 'drawPackRest', 'collectCard', 'readPity', 'readUrPity',
  'ownedHistoricalStages', 'giftId', 'giftSlotAt',
  // 剧情保底
  'DRAMA_WINDOWS', 'DRAMA_RESERVE_LEVELS', 'reserveLevel', 'dramaState', 'requiredDrama',
  'dramaScore', 'dramaRoll', 'validDramaQueue', 'drawDramaticPack', 'advanceDrama',
  'nameDrama', 'serialDrama', 'wishDrama', 'talentDrama', 'normalizeName',
  // 市场
  'SHELF_INTERVAL', 'shelfSlot', 'slotKey', 'SHELF_WEIGHTS', 'SHELF_TIER', 'shelfKinds', 'shelfOf',
  'rollShelf', 'restock', 'marketState', 'readGoldClaimLevel', 'goldNeed', 'goldTaken', 'baseLeft',
  'BASE_GIFT', 'BASE_GIFT_N', 'BASE_CD', 'MARKET_FREE',
  // 存档
  'save', 'load', 'storeSave',
];

function makeCtx(canvas) {
  const ctx = {
    canvas, _img: null, fillStyle: '#000', strokeStyle: '#000', lineWidth: 1, font: '10px sans-serif',
    textAlign: 'left', textBaseline: 'alphabetic', globalAlpha: 1, filter: 'none',
    shadowColor: 'transparent', shadowBlur: 0, shadowOffsetX: 0, shadowOffsetY: 0, imageSmoothingEnabled: true,
    save() {}, restore() {}, beginPath() {}, closePath() {}, moveTo() {}, lineTo() {}, rect() {}, fill() {},
    stroke() {}, clip() {}, ellipse() {}, arc() {}, fillRect() {}, strokeRect() {}, clearRect() {}, drawImage() {},
    fillText() {}, strokeText() {}, measureText() { return { width: 0 }; }, translate() {}, rotate() {}, scale() {},
    createLinearGradient() { return { addColorStop() {} }; }, createRadialGradient() { return { addColorStop() {} }; },
    createPattern() { return null; },
    getImageData(x, y, w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
    createImageData(w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
    putImageData(img) { ctx._img = img; },
  };
  // 缺什么绘图方法都当 no-op（原版 UI 绘制会用到很多）
  return new Proxy(ctx, { get: (t, k) => (k in t ? t[k] : (typeof k === 'string' ? noop : undefined)) });
}
const makeCanvas = () => { const c = { width: 300, height: 150, toDataURL: () => 'data:,' }; c.getContext = () => (c._ctx ??= makeCtx(c)); return c; };
const noop = () => {};
const elStub = () => new Proxy({
  style: { setProperty: noop, removeProperty: noop, getPropertyValue: () => '' }, dataset: {}, classList: { add: noop, remove: noop, toggle: noop, contains: () => false },
  querySelector: () => null, querySelectorAll: () => [], appendChild: noop, addEventListener: noop,
  removeEventListener: noop, remove: noop, setAttribute: noop, getAttribute: () => null,
  getBoundingClientRect: () => ({ width: 0, height: 0, top: 0, left: 0 }), focus: noop, click: noop,
  insertAdjacentHTML: noop, children: [], childNodes: [], parentNode: null, offsetTop: 0, offsetHeight: 0,
  clientHeight: 0, scrollTop: 0, innerHTML: '', textContent: '', value: '', hidden: false, disabled: false,
}, { get: (t, k) => (k in t ? t[k] : noop), set: (t, k, v) => { t[k] = v; return true; } });
const documentStub = {
  hidden: false, addEventListener: noop, removeEventListener: noop,
  createElement: (tag) => (tag === 'canvas' ? makeCanvas() : elStub()),
  getElementById: () => elStub(), querySelector: () => elStub(), querySelectorAll: () => [],
  body: elStub(), documentElement: elStub(), fonts: { add() {}, addEventListener: noop, load: () => Promise.resolve([]), ready: Promise.resolve() },
};
const storage = new Map();

// ---------- 可复现随机数：mulberry32 ----------
// Python 侧 game/packs.py 的 mulberry32 生成完全相同的 uint32 序列；
// 浮点 = uint32 / 2**32（与原版 Math.random 的取值域一致）。
function mulberry32(seed) {
  let a = seed >>> 0;
  return function nextU32() {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return (t ^ (t >>> 14)) >>> 0;
  };
}
let nextU32 = mulberry32(12345);
const seededMath = Object.create(Math);
seededMath.random = () => nextU32() / 4294967296;

const sandbox = {
  console, document: documentStub,
  navigator: { userAgent: 'node-harness', language: 'zh-CN', languages: ['zh-CN'] },
  location: { href: 'file:///index.html', search: '', hash: '' },
  matchMedia: () => ({ matches: false, addEventListener: noop, addListener: noop }),
  devicePixelRatio: 1, innerWidth: 1280, innerHeight: 900,
  localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)), removeItem: (k) => storage.delete(k) },
  performance: { now: () => 0, timeOrigin: 0 },
  // drawSnapshot 用 crypto.getRandomValues 取年龄；这里同样走种子序列
  crypto: { getRandomValues: (arr) => { for (let i = 0; i < arr.length; i++) arr[i] = nextU32(); return arr; } },
  requestAnimationFrame: () => 0, cancelAnimationFrame: noop, setTimeout: () => 0, clearTimeout: noop,
  setInterval: () => 0, clearInterval: noop, queueMicrotask: noop,
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  ResizeObserver: class { observe() {} disconnect() {} },
  addEventListener: noop, removeEventListener: noop, dispatchEvent: noop,
  BigInt, Math: seededMath, Date, JSON, Number, String, Array, Object, Map, Set, WeakMap, Promise, Error, TAU: Math.PI * 2,
};
sandbox.window = sandbox; sandbox.globalThis = sandbox; sandbox.self = sandbox;
sandbox.window.document = documentStub;
// 原版在 IIFE 顶层就绑定真实 DOM 元素（card/packWrap…），对 harness 是未定义标识符；
// 这里给出通用 stub，仅为了让它能继续执行到底、把后面的函数注册出来。
sandbox.card = elStub();
for (const name of ['packWrap','pouch','stage','ctaRow','marketGrid','marketFree','marketButton','binderList','tray','trayWrap','marketView','freeTimer','baseOffer']) sandbox[name] = elStub();
sandbox.__R = {};

const src = fs.readFileSync(SRC, 'utf8');
const { code, found } = transform(src, TARGETS);
const vmCtx = vm.createContext(sandbox);
let runtimeError = null;
try { vm.runInContext(code, vmCtx, { filename: 'game.js' }); }
catch (e) { runtimeError = e && (e.stack || String(e)); }
const R = sandbox.__R;
const missing = TARGETS.filter(n => R[n] === undefined);
const clean = (v) => JSON.parse(JSON.stringify(v, (k, val) => typeof val === 'bigint' ? Number(val) : val));
const save = R.save;

const card = (p) => [R.personKey(p), p.tier, p.score, p.wishId ?? 0];

// 把存档复位成全新玩家（save 是 IIFE 内的对象，只能原地改）
function resetSave() {
  // 注意：原版 load() 无论有没有存档都会先构造一份 fresh（其中 dramaState() 要抽 4 次），
  // 所以必须先清空 localStorage，load() 返回的才是"真·全新存档"。
  storage.clear();
  const fresh = R.load();
  for (const key of Object.keys(save)) delete save[key];
  Object.assign(save, fresh);
  R.applyLevel();
  return { keys: save.keys.length, lv: save.level.lv };
}

// 复刻 createPending + finishPack 的记账（去掉 DOM）
function openPackOnce(packKey) {
  const first = R.drawFromPack(packKey);
  const queue = first.queue;
  const rest = R.drawPackRest(first.person, queue, packKey);
  const progress = R.packPityProgress();
  const got = [first.person];
  R.save.draws++;
  R.collectCard(first.person, save.pending?.queue ?? queue);
  R.advancePackPity(progress, first.person.tier);
  for (const entry of rest) {
    const who = R.applyWish(R.loadPerson(entry.key), entry.wishId);
    R.collectCard(who, entry.queue);
    R.advancePackPity(progress, who.tier);
    got.push(who);
  }
  if (save.packs[packKey]) {
    save.packs[packKey]--;
    if (!save.packs[packKey]) delete save.packs[packKey];
  }
  R.pityAfterPack(got);
  return got.map(card);
}

const api = {
  info: () => ({ ok: true, found: found.length, missing, runtimeError: runtimeError ? String(runtimeError).split('\n').slice(0,8) : null }),
  dump: (name) => clean(R[name] instanceof Map ? Object.fromEntries(R[name]) : R[name]),
  seed: (n) => { nextU32 = mulberry32(n); return n; },
  prng: (n) => { const out = []; for (let i = 0; i < n; i++) out.push(nextU32()); return out; },
  reset: () => resetSave(),
  setlevel: (lv) => { save.level.lv = lv; save.level.charge = 0; R.applyLevel(); return lv; },
  // 单次 drawFromPack（不记账），用于逐步对比随机数消耗
  draw: (key) => {
    const got = R.drawFromPack(key);
    return { card: card(got.person), queue: got.queue, rng: null };
  },
  // 连续单抽（不记账）：用于分布统计 / 逐次对比
  draws: (key, n) => {
    const out = [];
    for (let i = 0; i < n; i++) {
      const got = R.drawFromPack(key);
      out.push(card(got.person));
    }
    return out;
  },
  // 完整开包流程（含 keys/pity/drama 记账）
  open: (key, n = 1) => {
    const packs = [];
    for (let i = 0; i < n; i++) packs.push(openPackOnce(key));
    return { packs, state: { keys: save.keys.length, draws: save.draws, lv: save.level.lv, urPity: save.urPity, pity: save.pity, pitySR: save.pitySR } };
  },
  savestate: () => clean({ keys: save.keys, draws: save.draws, level: save.level, urPity: save.urPity, pity: save.pity, pitySR: save.pitySR, drama: save.drama, wishHistory: save.wishHistory, gifted: save.gifted, packs: save.packs }),
  shelf: (n = 1) => { const out = []; for (let i = 0; i < n; i++) out.push(R.rollShelf()); return out; },
  market: (now) => clean(R.marketState(now)),
  marketInfo: (now) => clean({
    slot: R.slotKey(now), shelfSlot: R.shelfSlot(now), goldNeed: R.goldNeed(R.marketState(now)),
    goldTaken: R.goldTaken(R.marketState(now)), baseLeft: R.baseLeft(R.marketState(now)),
    need10: R.goldNeed({ goldClaimLevel: 9 }), need20: R.goldNeed({ goldClaimLevel: 10 }),
  }),
  // 历史卡池：每档 [span 权重, id, 起始月龄, 跨度]（identity 由 Python 侧 identity_of 还原）
  tiers: () => R.HISTORICAL_TIERS.map(pool => pool.map(([weight, e]) => [weight, e.identity.id, e.start, e.span])),
  goldNeeds: (levels) => levels.map(lv => R.goldNeed({ goldClaimLevel: lv })),
  // 追踪一次 drawFromPack 消耗的随机数序列
  traceDraw: (key) => {
    const log = [];
    const orig = nextU32;
    nextU32 = () => { const v = orig(); log.push(v); return v; };
    try { const got = R.drawFromPack(key); return { card: card(got.person), log }; }
    finally { nextU32 = orig; }
  },
  // 追踪一次完整开包消耗的随机数序列（诊断随机调用顺序用）
  traceOpen: (key, n = 1) => {
    const log = [];
    const orig = nextU32;
    nextU32 = () => { const v = orig(); log.push(v); return v; };
    try {
      const packs = [];
      for (let i = 0; i < n; i++) packs.push(openPackOnce(key));
      return { packs, log };
    } finally { nextU32 = orig; }
  },
  // 直接调内部函数（诊断用）
  call: (name, args = []) => clean(R[name](...args)),
};

if (process.argv.includes('--serve')) {
  const rl = readline.createInterface({ input: process.stdin });
  for await (const line of rl) {
    const t = line.trim(); if (!t) continue;
    let req; try { req = JSON.parse(t); } catch { process.stdout.write(JSON.stringify({ error: 'bad json' }) + '\n'); continue; }
    try {
      const fn = api[req.cmd];
      if (!fn) throw new Error('unknown cmd ' + req.cmd);
      process.stdout.write(JSON.stringify(fn(...(req.args || []))) + '\n');
    } catch (e) {
      process.stdout.write(JSON.stringify({ error: String((e && e.stack) || e) }) + '\n');
    }
  }
} else {
  const info = api.info();
  console.log(JSON.stringify(info, null, 1));
  if (info.missing.length) process.exitCode = 3;
}
