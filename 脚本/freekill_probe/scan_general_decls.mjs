// 扫描并统计上游武将声明（只读）: General:new(ext,"id",...) 与 General(ext,"id",...)
// 用法：node 脚本/freekill_probe/scan_general_decls.mjs [根...]
import fs from 'node:fs';
import path from 'node:path';

const roots = process.argv.slice(2);
const targets = roots.length ? roots : [
  'D:/sgs/研究资料/FreeKill/packages',
  'D:/sgs/研究资料/FreeKillCore',
  'D:/sgs/研究资料/FreeKill扩展',
  'D:/sgs/研究资料/工具/deps/utility',
];
const SKIP = new Set(['.git', 'image', 'audio', 'qml']);
function walk(d, out = []) {
  let ents;
  try { ents = fs.readdirSync(d, { withFileTypes: true }); } catch { return out; }
  for (const e of ents) {
    const f = path.join(d, e.name);
    if (e.isDirectory()) { if (!SKIP.has(e.name)) walk(f, out); }
    else if (e.name.endsWith('.lua')) out.push(f);
  }
  return out;
}
const reNew = /\bGeneral:new\s*\(\s*[A-Za-z_][\w.]*\s*,\s*["']([^"']+)["']/g;
const reOld = /\bGeneral\s*\(\s*[A-Za-z_][\w.]*\s*,\s*["']([^"']+)["']/g;
const byId = new Map();
for (const root of targets) {
  for (const f of walk(root)) {
    const t = fs.readFileSync(f, 'utf8');
    for (const re of [reNew, reOld]) {
      for (const m of t.matchAll(re)) {
        const rec = byId.get(m[1]) || { id: m[1], files: [], root };
        rec.files.push(f.replace(/\\/g, '/'));
        byId.set(m[1], rec);
      }
    }
  }
}
const perRoot = {};
for (const rec of byId.values()) {
  const r = targets.find((x) => rec.files[0].replace(/\\/g, '/').startsWith(x)) || 'other';
  perRoot[r] = (perRoot[r] || 0) + 1;
}
console.log('unique general ids:', byId.size);
console.log('per root:', JSON.stringify(perRoot, null, 0));
const pref = {};
for (const id of byId.keys()) {
  const p = id.includes('__') ? id.split('__')[0] + '__' : (id.match(/^[a-z]+_/) ? id.split('_')[0] + '_' : '(plain)');
  pref[p] = (pref[p] || 0) + 1;
}
console.log('id prefixes:', Object.entries(pref).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k}:${v}`).join(', '));
