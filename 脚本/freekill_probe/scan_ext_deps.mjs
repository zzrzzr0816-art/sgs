// 扫描扩展包（或任意目录）的 Lua 源码里引用的外部 packages.<pkg> 依赖（只读上游）
// 用法：node 脚本/freekill_probe/scan_ext_deps.mjs [目录，默认 研究资料/FreeKill扩展/gamemode]
import fs from 'node:fs';
import path from 'node:path';

const root = process.argv[2] || '研究资料/FreeKill扩展/gamemode';
function walk(d, out = []) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const f = path.join(d, e.name);
    if (e.isDirectory()) { if (e.name !== '.git') walk(f, out); }
    else if (e.name.endsWith('.lua')) out.push(f);
  }
  return out;
}
const reReq = /require\s*\(?\s*["']packages\.([A-Za-z0-9_]+)/g;
const reDo = /dofile\s*\(?\s*["']packages\/([A-Za-z0-9_]+)/g;
const refs = new Map();
for (const f of walk(root)) {
  const t = fs.readFileSync(f, 'utf8');
  for (const re of [reReq, reDo]) {
    for (const m of t.matchAll(re)) {
      const pkg = m[1];
      if (!refs.has(pkg)) refs.set(pkg, new Set());
      refs.get(pkg).add(f.slice(root.length + 1));
    }
  }
}
const names = [...refs.keys()].sort();
console.log(JSON.stringify({ root, packages: names }, null, 0));
for (const p of names) console.log(p, '->', [...refs.get(p)].slice(0, 6).join('; '));
