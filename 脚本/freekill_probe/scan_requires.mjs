// 扫描 Lua 源码中的“路径式 require/dofile”与 i18n 加载方式（只读上游）
import fs from 'node:fs';
const root = process.env.FK_ROOT || 'D:/sgs/研究资料/FreeKillCore';
function walk(d, out = []) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const f = d + '/' + e.name;
    if (e.isDirectory()) { if (e.name !== '.git') walk(f, out); }
    else if (e.name.endsWith('.lua')) out.push(f);
  }
  return out;
}
const re = /(?:require|dofile)\s*\(?\s*["'][^"']*\/[^"']*["']/;
for (const f of walk(root)) {
  const lines = fs.readFileSync(f, 'utf8').split('\n');
  lines.forEach((ln, i) => {
    if (re.test(ln)) console.log(f.slice(root.length + 1) + ':' + (i + 1) + ': ' + ln.trim());
  });
}
