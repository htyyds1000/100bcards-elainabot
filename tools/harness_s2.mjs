// S2 专用参考 harness：在 ref_harness.mjs 基础上暴露属性/天赋引擎的**内部函数**，
// 便于逐段对照（role0 / aptitude / tags / career / attributes / x）。
// 只读取原版引擎，不修改任何共享文件。
import fs from 'node:fs';
import vm from 'node:vm';
import readline from 'node:readline';
import { transform } from './transform.mjs';

const ARGV = process.argv.slice(2).filter(a => !a.startsWith('--'));
const SRC = ARGV[0] || '/home/dsh/100cards/analysis/game_original.js';

const TARGETS = [
  // 基础
  'randomFor', 'weighted', 'clamp', 'TOTAL_BIG', 'ATTRIBUTES', 'ABILITIES', 'RARITIES', 'TOTAL',
  'SCORE_A', 'SCORE_Q', 'SCORE_B', 'TIER_X', 'CARD_SCORE_THRESHOLDS', 'N_SCORE_X', 'GIFT_BLOCKS',
  'GIFT_MULT', 'GIFT_OFFSET', 'PRESENT_MONTH', 'EPOCHS', 'BIRTH_PERIODS', 'BIRTH_ANCHORS',
  'HISTORICAL_ROWS', 'SPECIAL_PEOPLE', 'CHIANG_ID', 'BUFFETT_ID', 'HISTORICAL_CATEGORIES',
  'CHIANG_ROLES', 'WU_ZETIAN_ROLES',
  'GOMPERTZ_B', 'GOMPERTZ_MODE_SHIFT', 'HISTORICAL_EDITORIAL_TALENTS', 'HISTORICAL_PROFILES',
  'HISTORICAL_OCCUPATIONS', 'HISTORICAL_FAME_ORDER', 'LEVEL_START',
  // 身份（只为取输入）
  'identityOf', 'historicalIdentity', 'baseIdentityOf', 'snapshot', 'professionFor',
  // 属性引擎
  'lifeRank', 'cardX', 'scoreForX', 'tierForX', 'cardScore', 'cardTier', 'lifespanTier',
  'naturalRankAt', 'giftSlot', 'giftTierOf', 'giftSlotAt', 'giftCandidates', 'giftBuild', 'giftFor',
  'rankAt', 'scoreForRank', 'rankForScore', 'percentileOfRank', 'rankForPercentile', 'tierForRank',
  'aptitudeInputs', 'aptitudeFor', 'attributePercentile', 'ATTRIBUTE_QUANTILES',
  'attributesFor', 'trainingAdjustment', 'cappedLuck', 'luckCap', 'historicalAttributes',
  'lifespanSurvival', 'lifespanPlacement', 'uniformSumCdf', 'scorePlacement', 'gompertzSurvival',
  'gompertzAge', 'SCORE_HISTOGRAM', 'ORDINARY_POPULATION', 'HISTORICAL_LIFETIMES',
  'HISTORICAL_SCORE_HISTOGRAM', 'UNIFORM_12_COEFFICIENTS',
  // 天赋引擎
  'curatedTalents', 'ABILITY_INDEX_BY_NAME', 'ABILITY_ERAS', 'ABILITY_POOLS', 'abilityRanks',
  'abilities', 'earlyTalent', 'careerTalent', 'CAREER_FIT', 'MODERN_TALENTS',
  'famousPool', 'famousMerit', 'signatureRank', 'famousTalents', 'famousOrder',
  'FAMOUS_TALENT_POOLS', 'FAMOUS_OCCUPATION_POOLS', 'FAMOUS_FALLBACK', 'FAMOUS_CRAFT',
  'FAMOUS_CRAFT_NAMES', 'FAMOUS_MERIT_BY_NAME', 'FAMOUS_ROLE_OCCUPATIONS',
  'traitFloor', 'professionContext', 'fameExposure', 'ordinaryFameRank',
  'historicalSkillIndex', 'legacyHistoricalAbilities', 'historicalAgeBoundaries',
  'historicalCardTarget', 'historicalProfile', 'HISTORICAL_CASES', 'HISTORICAL_SKILLS',
  'HISTORICAL_MIND', 'HISTORICAL_ATTRIBUTE_BASIS', 'HISTORICAL_FAME_UR', 'historicalFame',
  'HISTORICAL_FAME_INDEX',
  'PHYSICAL_TRAITS', 'COGNITIVE_TRAITS', 'PHYSICAL_SKILLS', 'COGNITIVE_SKILLS',
  'PHYSICAL_INNATE', 'COGNITIVE_INNATE', 'PHYSICAL_ABILITY_INDICES', 'MIND_TALENTS', 'BODY_TALENTS',
  'SPORTS_OCCUPATIONS', 'RESEARCH_OCCUPATIONS', 'FAMOUS_WARRIORS',
  'WRITTEN_CULTURES', 'PUBLIC_ROLE', 'LARGE_AUDIENCE', 'AGRARIAN_WORK', 'jobTable',
  'SETTLED_JOBS', 'EARLY_MODERN_JOBS', 'PROFILES', 'REGIONS', 'REGIONAL_WEIGHTS',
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

// 把 Map / Set / RegExp / BigInt / ±Infinity 都转成可 JSON 化的形状
const tag = (v) => Object.prototype.toString.call(v);
const norm = (v) => {
  if (typeof v === 'bigint') return Number(v);
  if (typeof v === 'number') return Number.isFinite(v) ? v : { __num: String(v) };
  if (tag(v) === '[object RegExp]') return { __re: v.source, __flags: v.flags };
  if (tag(v) === '[object Set]') return { __set: [...v].map(norm) };
  if (tag(v) === '[object Map]') return { __map: [...v.entries()].map(([k, val]) => [norm(k), norm(val)]) };
  if (Array.isArray(v)) return v.map(norm);
  if (v && typeof v === 'object') { const o = {}; for (const k of Object.keys(v)) o[k] = norm(v[k]); return o; }
  return v;
};

const yearOf = (identity, age) => identity.birth + Math.floor((identity.month + age) / 12);

// snapshot() 的前半段（identity 之后的部分全部复刻，用于取出中间量）
function probe(id, age) {
  const identity = R.identityOf(id);
  const { birth, month, profile, life } = identity;
  const year = yearOf(identity, age);
  const historical = identity.historical;
  const datedRole = id === R.CHIANG_ID ? R.CHIANG_ROLES?.findLast(([since]) => year >= since)?.[1]
    : historical?.qid === 'Q9738' ? R.WU_ZETIAN_ROLES?.findLast(([since]) => year >= since)?.[1] : null;
  const role0 = datedRole ?? (historical && age >= 216 ? historical.title :
    historical && age >= 168 ? '青少年' : R.professionFor(profile, year, age, R.randomFor(id, 0xc3194a51)));
  const aptitude = historical ? null : R.aptitudeFor(identity);
  const aptitudeInputs = historical ? null : R.aptitudeInputs(identity);
  const tags = historical ? historical.tags : R.abilities(identity, age, year, aptitude);
  let career = R.professionContext(identity, year, age, role0);
  const careerBefore = { ...career };
  const talent = historical ? null : R.careerTalent(tags, year, age);
  let overridden = false;
  if (talent && !talent.fits.test(career.role) && R.randomFor(id, 0x2c1f6b3d)() < .4) { career = { ...career, role: talent.job }; overridden = true; }
  const attributes = R.attributesFor(identity, age, year, career, tags, aptitude);
  const x = attributes.targetX ?? R.cardX(attributes, tags, life, !!historical);
  return {
    identity: norm(identity), year, role0, overridden,
    careerBefore: norm(careerBefore), career: norm(career),
    talent: talent ? { i: talent.i, job: talent.job, tag: norm(talent.tag) } : null,
    aptitude: norm(aptitude), aptitudeInputs: norm(aptitudeInputs),
    tags: norm(tags), attributes: norm(attributes),
    x: norm(x), score: R.scoreForX(x), tier: R.tierForX(x),
    lifeRank: life === null ? null : R.lifeRank(life),
    lifespanTier: R.lifespanTier(life),
  };
}

const api = {
  info: () => ({ ok: true, found: found.length, missing, runtimeError: runtimeError ? String(runtimeError).split('\n')[0] : null }),
  probe: (id, age) => probe(id, age),
  // 只取 snapshot 之前的"输入"（不消耗天赋位状态）
  role0: (id, age) => {
    const identity = R.identityOf(id);
    const year = yearOf(identity, age);
    const historical = identity.historical;
    const datedRole = id === R.CHIANG_ID ? R.CHIANG_ROLES.findLast(([since]) => year >= since)?.[1]
      : historical?.qid === 'Q9738' ? R.WU_ZETIAN_ROLES.findLast(([since]) => year >= since)?.[1] : null;
    const role0 = datedRole ?? (historical && age >= 216 ? historical.title :
      historical && age >= 168 ? '青少年' : R.professionFor(identity.profile, year, age, R.randomFor(id, 0xc3194a51)));
    return { year, role0 };
  },
  probes: (list) => list.map(([id, age]) => probe(id, age)),
  snapshot: (id, age) => norm(R.snapshot(R.identityOf(id), age)),
  snapshots: (list) => list.map(([id, age]) => norm(R.snapshot(R.identityOf(id), age))),
  identity: (id) => norm(R.identityOf(id)),
  identities: (ids) => ids.map((id) => norm(R.identityOf(id))),
  // 名人天赋链（identity 里 historical.tags / attributeTags 的来源）
  famous: (id) => {
    const row = new Map(R.HISTORICAL_ROWS.map(r => [r[0], r])).get(id);
    const identity = R.historicalIdentity(row);
    const [rowId, name, categoryIndex, , birthMonth, , , deathMonth, , , , , , , , talents] = row;
    const birth = Math.floor(birthMonth / 12);
    return norm({
      identity, tags: identity.historical.tags, attributeTags: identity.historical.attributeTags,
      curated: R.curatedTalents(R.HISTORICAL_EDITORIAL_TALENTS[id]).sort((a, b) => a.rank - b.rank),
      pool: R.famousPool(categoryIndex, R.FAMOUS_CRAFT[name] ?? R.HISTORICAL_OCCUPATIONS.get(id)),
      merit: R.famousMerit(id),
      order: R.famousOrder(id),
      signature: [R.signatureRank(id, R.famousOrder(id), 0), R.signatureRank(id, R.famousOrder(id), 1)],
      famous: R.famousTalents(id, birth, categoryIndex, R.FAMOUS_CRAFT[name] ?? R.HISTORICAL_OCCUPATIONS.get(id),
        talents.map(([i, rank, tier]) => ({ i, rank, tier }))),
      skillIndex: identity.historical ? R.historicalSkillIndex(identity.historical) : null,
      boundaries: R.historicalAgeBoundaries(identity),
      cardTarget: R.historicalCardTarget(id, R.famousMerit(id)),
      attrs: norm(R.historicalAttributes(identity, 0)),
    });
  },
  giftFor: (index) => norm(R.giftFor(BigInt(index))),
  // giftBuild 里的两次"随机洗牌"（原版用 V8 的 Array#sort + 随机比较器）
  shuffle: (id, attempt) => {
    const base = R.randomFor(id, 0x91f70000 + attempt);
    let calls = 0;
    const r = () => { calls++; return base(); };
    const candidates = R.giftCandidates();
    const shuffled = candidates.talents.slice().sort(() => r() - 0.5);
    const sixCalls = calls;
    const pool = candidates.attrs.concat(shuffled.slice(0, 6)).sort(() => r() - 0.5);
    return { names: shuffled.map(a => a.name), calls: sixCalls, pool: pool.map(a => a.name), total: calls };
  },
  giftTier: (index) => R.giftTierOf(BigInt(index)),
  rankAt: (index) => norm(R.ATTRIBUTES.map(a => R.rankAt(a, BigInt(index)))),
  dump: (name) => norm(R[name]),
  consts: () => norm({
    TOTAL: R.TOTAL, SCORE_A: R.SCORE_A, SCORE_Q: R.SCORE_Q, TIER_X: R.TIER_X,
    CARD_SCORE_THRESHOLDS: R.CARD_SCORE_THRESHOLDS, N_SCORE_X: R.N_SCORE_X, GIFT_BLOCKS: R.GIFT_BLOCKS,
    PRESENT_MONTH: R.PRESENT_MONTH, ATTRIBUTE_QUANTILES: R.ATTRIBUTE_QUANTILES,
    SCORE_HISTOGRAM: R.SCORE_HISTOGRAM, HISTORICAL_SCORE_HISTOGRAM: R.HISTORICAL_SCORE_HISTOGRAM,
    UNIFORM_12_COEFFICIENTS: R.UNIFORM_12_COEFFICIENTS,
  }),
  lifespan: (months) => ({
    survival: R.lifespanSurvival(months), placement: norm(R.lifespanPlacement(months)),
    rank: R.lifeRank(months), tier: R.lifespanTier(months), cdf: R.uniformSumCdf(months / 12),
  }),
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
