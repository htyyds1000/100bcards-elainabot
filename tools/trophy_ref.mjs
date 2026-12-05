// 奖杯（成就）参考 harness：导出原版 TROPHY_TRACKS / trophyStats / trophyStates 的黄金基准。
// 用法与 ref_harness.mjs 相同（stdin/stdout JSON 行协议）：
//   cd /home/dsh/100cards/dev/tools
//   printf '%s\n' '{"cmd":"info"}' '{"cmd":"tracks"}' | node trophy_ref.mjs --serve
//
// 与 ref_harness.mjs 的差别（都是为了能跑到 12430 行之后的奖杯代码）：
//   1. document.fonts 补了 addEventListener（原版 harness 缺它，会在 10702 行抛错，
//      导致 12430 行之后的声明全都注册不上）；
//   2. 存档走"注入 localStorage 文本 → 原版 load() → 就地覆盖活的 `save` 对象"，
//      这样 trophyStates() 闭包里的 `save` 就是被检档；`levelShown`（等级轨道的取值源）
//      也一并同步，否则它仍停在新档的 1 级；
//   3. 值一律 JSON 化（函数字段自动丢失），state 里额外补出 `goal` 与 `id/name`。
import fs from 'node:fs';
import vm from 'node:vm';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';
const TARGETS = [
  'save', 'load', 'loadPerson', 'snapshot', 'identityOf',
  'levelShown',
  'TROPHY_GRADES', 'TROPHY_ERAS', 'TROPHY_TRACKS', 'stepGoal', 'stepGrade',
  'trophyStats', 'trophyStates', 'tn',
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

// 可复现的 Math.random（LCG），load() 里 dramaState 补值时会用到
const lcg = { state: 12345 };
const seededRandom = () => {
  lcg.state = (Math.imul(1664525, lcg.state) + 1013904223) >>> 0;
  return lcg.state / 4294967296;
};
const sandboxMath = Object.create(Math);
sandboxMath.random = seededRandom;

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
if (process.env.DBG) console.error('RUNTIME:', runtimeError);
const missing = TARGETS.filter(n => R[n] === undefined);
const clean = (v) => JSON.parse(JSON.stringify(v, (k, val) => typeof val === 'bigint' ? Number(val) : val));

// 把检档喂给活的 `save`（原版 save 只赋值一次，所以就地改字段即可）
function adopt(rawSave) {
  STORAGE_VALUE = rawSave === null ? null : JSON.stringify(rawSave);
  lcg.state = 12345;
  const loaded = R.load();
  const live = R.save;
  for (const k of Object.keys(live)) delete live[k];
  Object.assign(live, loaded);
  // 原版 12437 行：进奖杯系统之前先把 trophy 补成 {seen,n,kinds,day}
  // （老档的计数器在 legacy 里，`n` 缺省时用它）
  const oldTrophy = live.trophy ?? {};
  live.trophy = {
    seen: oldTrophy.seen ?? {}, n: oldTrophy.n ?? oldTrophy.legacy ?? {},
    kinds: oldTrophy.kinds ?? [], day: oldTrophy.day ?? '',
  };
  const level = live.level || { lv: 1, charge: 0, tints: [] };
  if (R.levelShown) {
    R.levelShown.lv = level.lv;
    R.levelShown.charge = level.charge || 0;
    R.levelShown.tints = Array.isArray(level.tints) ? level.tints.slice() : [];
  }
  return live;
}

const stateOut = (s) => s ? {
  id: s.track.id, name: s.track.name, retired: !!s.track.retired,
  value: s.value, reached: s.reached, done: !!s.done, level: s.level, target: s.target, ratio: s.ratio,
  goal: s.track.goal(s.target),
  steps: s.track.steps.map(([n, g]) => [n, g]),
} : null;

const api = {
  info: () => ({
    ok: true, found: found.length, missing,
    runtimeError: runtimeError ? String(runtimeError).split('\n')[0] : null,
    tracks: (R.TROPHY_TRACKS || []).length,
    trophyStates: typeof R.trophyStates, trophyStats: typeof R.trophyStats,
  }),
  // 原版 47 条轨道的静态数据（goal 是函数，这里给出若干 n 的渲染结果）
  tracks: () => clean((R.TROPHY_TRACKS || []).map(t => ({
    id: t.id, name: t.name, retired: !!t.retired,
    steps: t.steps.map(([n, g]) => [n, g]),
    goalAt: [1, 777].map(n => t.goal(n)),
  }))),
  grades: () => clean({ grades: R.TROPHY_GRADES, eras: R.TROPHY_ERAS }),
  stepGrade: (id, k) => R.stepGrade(R.TROPHY_TRACKS.find(t => t.id === id), k),
  // 任意轨道的 goal 文案（Python 侧校验 goal_template）
  goalOf: (id, n) => R.TROPHY_TRACKS.find(t => t.id === id).goal(n),
  goalOfBatch: (list) => list.map(([id, n]) => R.TROPHY_TRACKS.find(t => t.id === id).goal(n)),
  // 原版 tn()：读存档里的计数器（校验 Python 的 trophy_counters）
  tnBatch: (keys) => keys.map(k => R.tn(k)),
  // 检档
  states: (rawSave) => {
    const live = adopt(rawSave);
    return clean({ stats: R.trophyStats(), states: R.trophyStates().map(stateOut), save: live });
  },
  statesBatch: (list) => list.map((rawSave) => {
    const live = adopt(rawSave);
    return clean({ stats: R.trophyStats(), states: R.trophyStates().map(stateOut), save: live });
  }),
  personOfBatch: (keys) => keys.map(key => clean(R.loadPerson(key))),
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
