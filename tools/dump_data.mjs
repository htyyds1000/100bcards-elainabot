// 从原版 JS 运行时导出全部数据表为 JSON（utf8 安全：用 StringDecoder 处理跨 chunk 的多字节字符）
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import { StringDecoder } from 'node:string_decoder';

const proc = spawn(process.execPath, ['ref_harness.mjs', '--serve'], { stdio: ['pipe', 'pipe', 'inherit'] });
const decoder = new StringDecoder('utf8');
let buf = '';
const waiters = [];
proc.stdout.on('data', (chunk) => {
  buf += decoder.write(chunk);
  let i;
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i);
    buf = buf.slice(i + 1);
    const w = waiters.shift();
    if (w) {
      try { w(JSON.parse(line)); } catch (e) { w({ error: String(e) }); }
    }
  }
});
proc.stdout.on('end', () => { buf += decoder.end(); });
const ask = (cmd, args = []) => new Promise((res) => { waiters.push(res); proc.stdin.write(JSON.stringify({ cmd, args }) + '\n'); });

const OUT = new URL('../data_raw/', import.meta.url);
const save = (name, data) => {
  if (data && data.error) { console.error('ERR', name, data.error); return; }
  const text = JSON.stringify(data);
  if (text.includes('\uFFFD')) console.error('!! U+FFFD in', name);
  fs.writeFileSync(new URL(name + '.json', OUT), text);
  console.log(name, Array.isArray(data) ? `arr(${data.length})` : `obj(${Object.keys(data || {}).length})`);
};

save('consts', await ask('consts'));
save('people', await ask('people'));
save('abilities', await ask('abilities'));
save('rarities', await ask('rarities'));
save('attributes', await ask('attributes'));
save('packs', await ask('packs'));
save('birthperiods', await ask('birthperiods'));
for (const [name, key] of [
  ['profiles', 'PROFILES'], ['name_pools', 'NAME_POOLS'], ['nations', 'NATIONS'],
  ['place_nations', 'PLACE_NATIONS'], ['nation_tl', 'NATION_TL'], ['local_timelines', 'LOCAL_TIMELINES'],
  ['regions', 'REGIONS'], ['regional_weights', 'REGIONAL_WEIGHTS'], ['epochs', 'EPOCHS'],
  ['famous_talent_pools', 'FAMOUS_TALENT_POOLS'], ['famous_occupation_pools', 'FAMOUS_OCCUPATION_POOLS'],
  ['occ_names', 'HISTORICAL_OCCUPATION_NAMES'], ['occ_codes', 'HISTORICAL_OCCUPATION_CODES_ALL'],
  ['fame_order', 'HISTORICAL_FAME_ORDER_ALL'], ['chiang_roles', 'CHIANG_ROLES'], ['wu_roles', 'WU_ZETIAN_ROLES'],
  ['px_heads', 'PX_HEADS'], ['px_bodies', 'PX_BODIES'], ['px_hats', 'PX_HATS'], ['px_items', 'PX_ITEMS'],
  ['px_ground', 'PX_GROUND'], ['px_skies', 'PX_SKIES'], ['px_spr', 'PX_SPR'], ['px_bayer', 'PX_BAYER'],
  ['birth_anchors', 'BIRTH_ANCHORS'], ['modern_jobs', 'MODERN_JOBS'], ['settled_jobs', 'SETTLED_JOBS'],
  ['early_modern_jobs', 'EARLY_MODERN_JOBS'], ['profile_jobs', 'PROFILE_JOBS'],
  ['famous_fallback', 'FAMOUS_FALLBACK'], ['famous_craft_names', 'FAMOUS_CRAFT_NAMES'],
  ['historical_editorial_talents', 'HISTORICAL_EDITORIAL_TALENTS'],
  ['historical_profiles', 'HISTORICAL_PROFILES'], ['historical_occupations', 'HISTORICAL_OCCUPATIONS'],
  ['wish_groups', 'WISH_GROUPS'], ['wish_catalog', 'WISH_CATALOG'], ['special_people', 'SPECIAL_PEOPLE'],
]) save(name, await ask('dump', [key]));

proc.stdin.end();
