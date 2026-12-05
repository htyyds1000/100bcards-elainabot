// 杂项参考 harness：礼物码（giftSeal）/ 等级（levelWeights/gainExp）/ 存档（load）的黄金基准。
// 用法与 ref_harness.mjs 相同（stdin/stdout JSON 行协议）：
//   cd /home/dsh/100cards/dev/tools
//   printf '%s\n' '{"cmd":"info"}' '{"cmd":"levelWeights","args":[101]}' | node misc_ref.mjs --serve
//
// 与原版 ref_harness 的差别（为了能跑到 11750 行之后的 giftSeal）：
//   1. document.fonts 补了 addEventListener（原版 harness 缺它，会在 10702 行抛错，
//      导致 11750 行之后的声明全都注册不上）；
//   2. sandbox 里的 Math 是一个原型克隆，可以替换 Math.random 成可复现的 LCG，
//      这样 load() 里 dramaState 的随机补值也能逐位对比；
//   3. localStorage 的初值可注入（cmd=load），用来把"脏存档"喂给原版 load()。
import fs from 'node:fs';
import vm from 'node:vm';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';
const TARGETS = [
  'load', 'save', 'validKey', 'validPackKey', 'validPack', 'validDramaQueue', 'dramaState',
  'requiredDrama', 'readPity', 'readUrPity', 'readGoldClaimLevel', 'packCards', 'packKind',
  'supportedPersonId', 'retiredHistoricalIds', 'historicalById', 'PACK_KINDS', 'WISH_BY_ID',
  'RECENT_WISH_LIMIT', 'BASE_CARD_WEIGHTS', 'BASE_START',
  'giftSeal',
  'LEVEL_START', 'LEVEL_FULL', 'LEVEL_REFERENCE', 'LEVEL_CELLS', 'LEVEL_CHARGE',
  'LEVEL_REFERENCE_SHARES', 'LEVEL_NEXT_SHARES', 'HIGH_LEVEL_CURVES',
  'originalLevelWeights', 'weightShares', 'levelWeights', 'applyLevel', 'gainExp',
  'dramaScore', 'applyWish', 'availableWish', 'loadPerson', 'snapshot', 'identityOf',
  'rememberWish', 'randomFor',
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
  // 其余 canvas 方法（setTransform / transform / roundRect …）一律当空操作，
  // 免得原版里随便一处绘图调用就把脚本打断，让后面的声明注册不上。
  return new Proxy(ctx, {
    get: (t, k) => (k in t ? t[k] : noop),
    set: (t, k, v) => { t[k] = v; return true; },
  });
}
const makeCanvas = () => { const c = { width: 300, height: 150, toDataURL: () => 'data:,' }; c.getContext = () => (c._ctx ??= makeCtx(c)); return c; };
const noop = () => {};
const styleStub = () => new Proxy({}, { get: (t, k) => (k in t ? t[k] : noop), set: (t, k, v) => { t[k] = v; return true; } });
const elStub = () => new Proxy({
  style: styleStub(), dataset: styleStub(), classList: { add: noop, remove: noop, toggle: noop, contains: () => false },
  querySelector: () => elStub(), querySelectorAll: () => [], closest: () => null, appendChild: noop, addEventListener: noop,
  removeEventListener: noop, remove: noop, setAttribute: noop, getAttribute: () => null,
  getBoundingClientRect: () => ({ width: 0, height: 0, top: 0, left: 0 }), focus: noop, click: noop,
  insertAdjacentHTML: noop, children: [], childNodes: [], parentNode: null, offsetTop: 0, offsetHeight: 0,
  clientHeight: 0, scrollTop: 0, innerHTML: '', textContent: '', value: '', hidden: false, disabled: false,
}, { get: (t, k) => (k in t ? t[k] : noop), set: (t, k, v) => { t[k] = v; return true; } });
const documentStub = {
  hidden: false, addEventListener: noop, removeEventListener: noop, dispatchEvent: () => true,
  createElement: (tag) => (tag === 'canvas' ? makeCanvas() : elStub()),
  getElementById: () => elStub(), querySelector: () => elStub(), querySelectorAll: () => [],
  body: elStub(), documentElement: elStub(),
  createTreeWalker: () => ({ currentNode: elStub(), nextNode: () => null, parentNode: () => null }),
  createTextNode: () => elStub(), fonts: { add() {}, ready: Promise.resolve(), addEventListener: noop, load: () => Promise.resolve([]) },
};

// 可复现的 Math.random：LCG，与 gift_check.py 里的 ref_rng 完全一致
const lcg = { state: 12345 };
const seededRandom = () => {
  lcg.state = (Math.imul(1664525, lcg.state) + 1013904223) >>> 0;
  return lcg.state / 4294967296;
};
const sandboxMath = Object.create(Math);
sandboxMath.random = seededRandom;

// localStorage 的内容由 cmd 注入
let STORAGE_VALUE = null;
const storage = new Map();
const localStorageStub = {
  getItem: (k) => (k === 'human-archive-pixel-2' ? STORAGE_VALUE : (storage.has(k) ? storage.get(k) : null)),
  setItem: (k, v) => storage.set(k, String(v)),
  removeItem: (k) => storage.delete(k),
};

const sandbox = {
  console, document: documentStub,
  navigator: { userAgent: 'node-harness', language: 'zh-CN', languages: ['zh-CN'] },
  location: { href: 'file:///index.html', search: '', hash: '' },
  matchMedia: () => ({ matches: false, addEventListener: noop, addListener: noop }),
  devicePixelRatio: 1, innerWidth: 1280, innerHeight: 900,
  localStorage: localStorageStub,
  performance: { now: () => 0, timeOrigin: 0 },
  crypto: { getRandomValues: (arr) => { for (let i = 0; i < arr.length; i++) arr[i] = (i * 2654435761 + 12345) % 4294967296; return arr; } },
  requestAnimationFrame: () => 0, cancelAnimationFrame: noop, setTimeout: () => 0, clearTimeout: noop,
  setInterval: () => 0, clearInterval: noop, queueMicrotask: noop,
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  ResizeObserver: class { observe() {} disconnect() {} },
  addEventListener: noop, removeEventListener: noop, dispatchEvent: noop,
  NodeFilter: { SHOW_ELEMENT: 1, SHOW_TEXT: 4, SHOW_COMMENT: 128, FILTER_ACCEPT: 1, FILTER_REJECT: 2, FILTER_SKIP: 3 },
  Event: class { constructor(type, opts) { this.type = type; Object.assign(this, opts); } },
  CustomEvent: class { constructor(type, opts) { this.type = type; Object.assign(this, opts); } },
  BigInt, Math: sandboxMath, Date, JSON, Number, String, Array, Object, Map, Set, WeakMap, Promise, Error, TAU: Math.PI * 2,
};
sandbox.window = sandbox; sandbox.globalThis = sandbox; sandbox.self = sandbox;
sandbox.window.document = documentStub;
sandbox.__R = {};

const src = fs.readFileSync(SRC, 'utf8');
const { code, found } = transform(src, TARGETS);
const vmCtx = vm.createContext(sandbox);
let runtimeError = null;
try { vm.runInContext(code, vmCtx, { filename: 'game.js' }); }
catch (e) { runtimeError = e && (e.stack || String(e)); }
const R = sandbox.__R;
if(process.env.DBG) console.error("RUNTIME:", runtimeError);
const missing = TARGETS.filter(n => R[n] === undefined);
const clean = (v) => JSON.parse(JSON.stringify(v, (k, val) => typeof val === 'bigint' ? Number(val) : val));

const api = {
  info: () => ({
    ok: true, found: found.length, missing,
    runtimeError: runtimeError ? String(runtimeError).split('\n')[0] : null,
    giftSeal: typeof R.giftSeal, load: typeof R.load,
  }),
  // ---- 礼物码 ----
  giftEncode: (id, age, wish) => R.giftSeal.encode(id, age, wish),
  giftEncodeBatch: (list) => list.map(([id, age, wish]) => R.giftSeal.encode(id, age, wish)),
  giftDecode: (code) => clean(R.giftSeal.decode(code) ?? null),
  giftDecodeBatch: (list) => list.map(c => clean(R.giftSeal.decode(c) ?? null)),
  giftBits: (code) => clean(R.giftSeal.bits(code)),
  giftFromBits: (list) => R.giftSeal.fromBits(list),
  // ---- 等级 ----
  levelConsts: () => clean({
    LEVEL_START: R.LEVEL_START, LEVEL_FULL: R.LEVEL_FULL, LEVEL_REFERENCE: R.LEVEL_REFERENCE,
    LEVEL_CELLS: R.LEVEL_CELLS, LEVEL_CHARGE: R.LEVEL_CHARGE,
    LEVEL_REFERENCE_SHARES: R.LEVEL_REFERENCE_SHARES, LEVEL_NEXT_SHARES: R.LEVEL_NEXT_SHARES,
    HIGH_LEVEL_CURVES: R.HIGH_LEVEL_CURVES,
  }),
  originalLevelWeights: (lv) => clean(R.originalLevelWeights(lv)),
  originalLevelWeightsBatch: (list) => list.map(lv => clean(R.originalLevelWeights(lv))),
  levelWeights: (lv) => clean(R.levelWeights(lv)),
  levelWeightsBatch: (list) => list.map(lv => clean(R.levelWeights(lv))),
  weightShares: (weights) => clean(R.weightShares(weights)),
  // 原版 gainExp(tier) 的参考实现：重置 save.level / save.chests 后按顺序喂 tiers
  applyExp: (lv, charge, tiers) => {
    R.save.level = { lv, charge, tints: Array.isArray(charge) ? [] : [] };
    R.save.chests = 0;
    const before = { lv, charge };
    for (const tier of tiers) R.gainExp(tier);
    return clean({ lv: R.save.level.lv, charge: R.save.level.charge, tints: R.save.level.tints, chests: R.save.chests, before });
  },
  applyExpBatch: (list) => list.map(([lv, charge, tiers]) => {
    R.save.level = { lv, charge, tints: [] };
    R.save.chests = 0;
    for (const tier of tiers) R.gainExp(tier);
    return clean({ lv: R.save.level.lv, charge: R.save.level.charge, tints: R.save.level.tints, chests: R.save.chests });
  }),
  // ---- 存档 load() ----
  // 注入 raw JSON 文本（null = 空存档）后调用原版 load()；随机源先按 seed 重置
  load: (rawText, seed = 12345) => {
    STORAGE_VALUE = rawText === null ? null : rawText;
    lcg.state = seed >>> 0;
    const out = R.load();
    return clean(out);
  },
  loadBatch: (list, seed = 12345) => list.map((rawText) => {
    STORAGE_VALUE = rawText === null ? null : rawText;
    lcg.state = seed >>> 0;
    return clean(R.load());
  }),
  // ---- 存档归一化用到的"人物"信息（Python 侧以 hook 形式注入） ----
  personOf: (key) => clean(R.loadPerson(key)),
  personOfBatch: (keys) => keys.map(key => clean(R.loadPerson(key))),
  dramaScoreOf: (key) => R.dramaScore(R.loadPerson(key)),
  dramaScoreBatch: (keys) => keys.map(key => R.dramaScore(R.loadPerson(key))),
  applyWishOf: (key, wishId) => clean(R.applyWish(R.loadPerson(key), wishId)),
  availableWishOf: (key, seen) => clean(R.availableWish(R.loadPerson(key), new Set(seen))),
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
    } catch (e) { process.stdout.write(JSON.stringify({ error: String((e && e.message) || e) }) + '\n'); }
  }
} else {
  console.log(JSON.stringify(api.info(), null, 1));
  if (missing.length) process.exitCode = 3;
}
