// 愿望改写（applyWish/availableWish/rememberWish）参考 harness，用法同 ref_harness.mjs：
// 参考 harness：Node 里加载原版 100bcards 引擎，导出确定性函数，作为 Python 移植的黄金基准。
import fs from 'node:fs';
import vm from 'node:vm';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';
const TARGETS = ['randomFor','identityOf','baseIdentityOf','snapshot','loadPerson','applyWish',
  'availableWish','rememberWish','wishChoice','commonWish','wishFor','pickWish','famousWish',
  'correctedHistoricalWish','WISH_GROUPS','WISH_CATALOG','WISH_BY_ID','RECENT_WISH_LIMIT','HISTORICAL_ROWS'];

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
  info: () => ({ ok: true, missing, runtimeError: runtimeError ? String(runtimeError).split('\n')[0] : null }),
  snapshot: (id, age) => clean(R.snapshot(R.identityOf(id), age)),
  batch: (list) => list.map(([id, age]) => clean(R.snapshot(R.identityOf(id), age))),
  apply: (person, wishId) => clean(R.applyWish(person, wishId)),
  available: (person, seen) => clean(R.availableWish(person, new Set(seen))),
  remember: (history, id) => clean(R.rememberWish(history, id)),
  wishFor: (identity, age, year, attributes) => clean(R.wishFor(identity, age, year, attributes) ?? null),
  pickWish: (identity, age, year, attributes) =>
    clean(R.pickWish(identity, age, year, attributes, R.randomFor(identity.id, 0x51d729a3 ^ Math.imul(age, 0x9e3779b9)))),
  famousWish: (identity, age, year) => clean(R.famousWish(identity, age, year) ?? null),
  corrected: (id, historical, age, year, wish) => clean(R.correctedHistoricalWish(id, historical, age, year, wish) ?? null),
  wishById: (id) => clean(R.WISH_BY_ID[id] ?? null),
  group: (name) => clean(R.WISH_GROUPS.get(name) ?? null),
  dump: (name) => clean(R[name] instanceof Map ? Object.fromEntries(R[name]) : R[name]),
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
  console.log(JSON.stringify(api.info()));
}
