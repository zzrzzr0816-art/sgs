// 最小 wasmoon 冒烟 v3：先净化 process.env 中的非 ASCII 值（emscripten environ_get 断言 charCode<256），
// 再创建 Lua 5.4 VM，验证 host 文件读取 / load() / JS->Lua 函数。
import { createRequire } from 'node:module';
import fs from 'node:fs';

for (const k of Object.keys(process.env)) {
  const v = process.env[k];
  if (typeof v === 'string' && /[^\x00-\x7F]/.test(v)) delete process.env[k];
}
process.env.LANG = 'en_US.UTF-8';

const require = createRequire('D:/sgs/研究资料/工具/wasmoon/package.json');
const { LuaFactory } = require('wasmoon');

const lua = await new LuaFactory().createEngine({ openStandardLibs: true });

lua.global.set('__readFile', (p) => {
  try { return fs.readFileSync(p, 'utf8'); } catch { return undefined; }
});
lua.global.set('__listDir', (p) => {
  try { return fs.readdirSync(p); } catch { return []; }
});
lua.global.set('__now', () => Date.now());

const out = await lua.doString(`
  print("LUA", _VERSION)
  local src = __readFile("D:/sgs/研究资料/FreeKillCore/ltk/init.lua")
  print("readFile bytes", src and #src or -1)
  local f, err = load(src, "@ltk/init.lua")
  print("load ok", f ~= nil, err)
  local t = __listDir("D:/sgs/研究资料/FreeKillCore")
  print("listDir type", type(t), t[1], #t, t[2])
  print("now", __now() > 0, type(__now()))
  local ok, e = pcall(load("error('boom')", "@x"))
  print("pcall-error", ok, e)
  print("os", type(os), type(os.time), type(os.getenv), os.getenv("LANG"))
  print("io", type(io), type(string.format))
  return "done"
`);
console.log('RESULT', out);
await lua.close();
