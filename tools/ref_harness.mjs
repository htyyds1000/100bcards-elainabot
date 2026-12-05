// 参考 harness：Node 里加载原版 100bcards 引擎，导出确定性函数，作为 Python 移植的黄金基准。
import fs from 'node:fs';
import vm from 'node:vm';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';
const TARGETS = ['randomFor', 'weighted', 'cardX', 'scoreForX', 'lifespanTier', 'giftTierOf', 'rankAt',
  'baseIdentityOf', 'identityOf', 'snapshot', 'loadPerson', 'drawSnapshot', 'pxBuild', 'pxPaint',
  'pxFigure', 'pxCulture', 'nationOf', 'originOf', 'eraFor', 'packKind', 'rollCardTier', 'wishFor',
  'PACK_KINDS', 'RARITIES', 'ATTRIBUTES', 'ABILITIES', 'HISTORICAL_ROWS', 'SPECIAL_PEOPLE', 'BIRTH_PERIODS',
  'save', 'scoreForRank', 'tierForRank', 'monthOfBirth', 'LEVEL_START', 'tierForX', 'cardScore', 'PROFILES', 'NAME_POOLS', 'NATIONS', 'PLACE_NATIONS',
  'NATION_TL', 'LOCAL_TIMELINES', 'REGIONS', 'REGIONAL_WEIGHTS', 'EPOCHS', 'FAMOUS_TALENT_POOLS',
  'FAMOUS_OCCUPATION_POOLS', 'FAMOUS_FALLBACK', 'FAMOUS_CRAFT_NAMES', 'HISTORICAL_OCCUPATION_NAMES',
  'HISTORICAL_OCCUPATION_CODES_ALL', 'HISTORICAL_FAME_ORDER_ALL', 'CHIANG_ROLES', 'WU_ZETIAN_ROLES',
  'GIFT_BLOCKS', 'PX_SCENES', 'PX_HEADS', 'PX_BODIES', 'PX_HATS', 'PX_ITEMS', 'PX_GROUND', 'PX_SKIES',
  'PX_SPR', 'PX_BAYER', 'HISTORICAL_CATEGORIES', 'TOTAL', 'RECENT_WISH_LIMIT', 'BASE_CARD_WEIGHTS',
  'GIFT_MULT', 'GIFT_OFFSET', 'SCORE_A', 'SCORE_Q', 'N_SCORE_X', 'CARD_SCORE_THRESHOLDS', 'TIER_X',
  'GOMPERTZ_B', 'GOMPERTZ_MODE_SHIFT', 'PRESENT_MONTH', 'HISTORICAL_FAME_ORDER', 'HISTORICAL_EDITORIAL_TALENTS', 'HISTORICAL_PROFILES', 'HISTORICAL_OCCUPATIONS',
  'HISTORICAL_BIOS', 'BIRTH_ANCHORS', 'MODERN_JOBS', 'SETTLED_JOBS', 'EARLY_MODERN_JOBS',
  'PROFILE_JOBS', 'SURNAME_PROFILES', 'WISH_GROUPS', 'WISH_CATALOG', 'WISH_BY_ID', 'HISTORICAL_BIOS',
  'BIOGRAPHIES', 'HISTORICAL_TALENTS', 'HISTORICAL_BONUS', 'PERSON_LOOKS', 'SPECIAL_PEOPLE'];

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
  return ctx;
}
const makeCanvas = () => { const c = { width: 300, height: 150, toDataURL: () => 'data:,' }; c.getContext = () => (c._ctx ??= makeCtx(c)); return c; };
const noop = () => {};
const elStub = () => new Proxy({
  style: {}, dataset: {}, classList: { add: noop, remove: noop, toggle: noop, contains: () => false },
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
  body: elStub(), documentElement: elStub(), fonts: { add() {}, ready: Promise.resolve() },
};
const storage = new Map();
const sandbox = {
  console, document: documentStub,
  navigator: { userAgent: 'node-harness', language: 'zh-CN', languages: ['zh-CN'] },
  location: { href: 'file:///index.html', search: '', hash: '' },
  matchMedia: () => ({ matches: false, addEventListener: noop, addListener: noop }),
  devicePixelRatio: 1, innerWidth: 1280, innerHeight: 900,
  localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)), removeItem: (k) => storage.delete(k) },
  performance: { now: () => 0, timeOrigin: 0 },
  crypto: { getRandomValues: (arr) => { for (let i = 0; i < arr.length; i++) arr[i] = (i * 2654435761 + 12345) % 4294967296; return arr; } },
  requestAnimationFrame: () => 0, cancelAnimationFrame: noop, setTimeout: () => 0, clearTimeout: noop,
  setInterval: () => 0, clearInterval: noop, queueMicrotask: noop,
  IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
  ResizeObserver: class { observe() {} disconnect() {} },
  addEventListener: noop, removeEventListener: noop, dispatchEvent: noop,
  BigInt, Math, Date, JSON, Number, String, Array, Object, Map, Set, WeakMap, Promise, Error, TAU: Math.PI * 2,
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
const missing = TARGETS.filter(n => R[n] === undefined);
const clean = (v) => JSON.parse(JSON.stringify(v, (k, val) => typeof val === 'bigint' ? Number(val) : val));

const api = {
  info: () => ({ ok: true, found: found.length, missing, runtimeError: runtimeError ? String(runtimeError).split('\n')[0] : null,
    packs: Object.keys(R.PACK_KINDS || {}).length, abilities: (R.ABILITIES || []).length, rows: (R.HISTORICAL_ROWS || []).length,
    attrs: (R.ATTRIBUTES || []).map(a => a.name) }),
  people: () => (R.HISTORICAL_ROWS || []).map(r => r),
  identity: (id) => clean(R.identityOf(id)),
  snapshot: (id, age) => clean(R.snapshot(R.identityOf(id), age)),
  scene: (id, age) => {
    const p = R.snapshot(R.identityOf(id), age);
    const scene = R.pxBuild(p);
    const canvas = makeCanvas();
    R.pxPaint(canvas, scene, 0);
    const data = Buffer.from(canvas.getContext('2d')._img.data);
    return { sha: crypto.createHash('sha256').update(data).digest('hex'), hex: data.toString('hex') };
  },
  figure: (id, age) => clean((() => { const p = R.snapshot(R.identityOf(id), age); return R.pxFigure(p); })()),
  culture: (id, age) => (() => { const p = R.snapshot(R.identityOf(id), age); return R.pxCulture(p); })(),
  abilities: () => clean((R.ABILITIES || []).map(a => ({ name: a.name, since: a.since ?? null, until: a.until ?? null, seed: a.seed, description: a.description, examples: a.examples }))),
  rarities: () => clean(R.RARITIES.map(r => ({ key: r.key, threshold: r.threshold, label: r.label, rank: r.rank, short: r.short }))),
  attributes: () => clean(R.ATTRIBUTES.map(a => ({ name: a.name, multiplier: Number(a.multiplier), offset: Number(a.offset) }))),
  packs: () => clean(R.PACK_KINDS),
  birthperiods: () => clean(R.BIRTH_PERIODS),
  batch: (list) => list.map(([id, age]) => clean(R.snapshot(R.identityOf(id), age))),
  rngseq: (id, salt, n) => { const r = R.randomFor(id, salt); return Array.from({ length: n }, () => r()); },
  rngseq2: (id, salt, n) => { const r = R.randomFor(id, salt); return Array.from({ length: n }, () => r()); },
  dump: (name) => clean(R[name] instanceof Map ? Object.fromEntries(R[name]) : R[name]),
  dumpsrc: (name) => (typeof R[name] === 'function' ? String(R[name]) : null),
  consts: () => clean({ TOTAL: R.TOTAL, RECENT_WISH_LIMIT: R.RECENT_WISH_LIMIT, BASE_CARD_WEIGHTS: R.BASE_CARD_WEIGHTS,
    GIFT_BLOCKS: R.GIFT_BLOCKS, SCORE_A: R.SCORE_A, SCORE_Q: R.SCORE_Q, CARD_SCORE_THRESHOLDS: R.CARD_SCORE_THRESHOLDS,
    TIER_X: R.TIER_X, GOMPERTZ_B: R.GOMPERTZ_B, GOMPERTZ_MODE_SHIFT: R.GOMPERTZ_MODE_SHIFT, PRESENT_MONTH: R.PRESENT_MONTH,
    N_SCORE_X: R.N_SCORE_X, HISTORICAL_CATEGORIES: R.HISTORICAL_CATEGORIES, LEVEL_START: R.LEVEL_START }),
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
  const info = api.info();
  console.log(JSON.stringify(info, null, 1));
  if (info.missing.length) process.exitCode = 3;
}
