// ltk 2v2 离线规则裁判服务（Node + wasmoon Lua 5.4）
// - 加载 FreeKill 主仓 v0.5.25 树 + gamemode + utility（固定依赖见 README）
// - 通过 stdin/stdout 行分隔 JSON 协议提供服务（见 protocol.md）
// - 上游只读；本文件只写 ltk引擎 内产物（日志/报告由 Python 侧写）
//
// 启动（推荐）：node ltk引擎/server/ltk_service.mjs
// 注意：必须直接执行（不要用 node -e 包一层也可以），但脚本路径含中文时需保证
//       emscripten 的 `_` 环境变量为 ASCII：本文件内部在创建 VM 前会净化 process.env。

import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { createRequire } from 'node:module';

import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(process.env.FK_ROOT || 'D:/sgs/研究资料/FreeKill').replace(/\\/g, '/');
const EXT_ROOT = path.resolve(process.env.FK_EXT_ROOT || 'D:/sgs/研究资料/FreeKill扩展').replace(/\\/g, '/');
const DEPS_ROOT = path.resolve(process.env.FK_DEPS_ROOT || 'D:/sgs/研究资料/工具/deps').replace(/\\/g, '/');
const PROBE_PREAMBLE = process.env.FK_PREAMBLE || 'D:/sgs/脚本/freekill_probe/preamble.lua';
const SERVICE_LUA = process.env.FK_SERVICE_LUA || path.join(HERE, 'service.lua');
const WASMOON_PKG = process.env.FK_WASMOON || 'D:/sgs/研究资料/工具/wasmoon/package.json';
const EXTRA_PACKAGES = (process.env.FK_PACKAGES || 'gamemode,utility,shzl').split(',').map((s) => s.trim()).filter(Boolean);

const startedAt = Date.now();
const exists = (p) => { try { return fs.existsSync(p); } catch { return false; } };
const isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch { return false; } };
const listDir = (p) => { try { return fs.readdirSync(p); } catch { return []; } };

// ---- 包映射（与 脚本/freekill_probe/run_ltk.mjs 同规则）----
const corePkgRoot = exists(path.join(ROOT, 'packages')) ? path.join(ROOT, 'packages') : ROOT;
const pkgMap = {};
for (const ent of listDir(corePkgRoot)) {
  const dir = path.join(corePkgRoot, ent);
  if (isDir(dir) && exists(path.join(dir, 'init.lua'))) pkgMap[ent] = dir.replace(/\\/g, '/');
}
for (const name of EXTRA_PACKAGES) {
  const dir = path.join(EXT_ROOT, name);
  if (isDir(dir) && exists(path.join(dir, 'init.lua'))) pkgMap[name] = dir.replace(/\\/g, '/');
  else if (isDir(path.join(DEPS_ROOT, name)) && exists(path.join(DEPS_ROOT, name, 'init.lua'))) {
    pkgMap[name] = path.join(DEPS_ROOT, name).replace(/\\/g, '/');
  }
}
for (const ent of listDir(DEPS_ROOT)) {
  const dir = path.join(DEPS_ROOT, ent);
  if (!isDir(dir) || !exists(path.join(dir, 'init.lua'))) continue;
  if (!pkgMap[ent]) pkgMap[ent] = dir.replace(/\\/g, '/');
}
const packageNames = [...Object.keys(pkgMap)].sort();

const PACKAGES_SENTINEL = '!#packages';
function mapHostPath(abs) {
  abs = String(abs).replace(/\\/g, '/');
  const pkgRoot = ROOT + '/packages';
  if (abs === pkgRoot) return PACKAGES_SENTINEL;
  if (abs.startsWith(pkgRoot + '/')) {
    const rest = abs.slice(pkgRoot.length + 1);
    const seg = rest.split('/')[0];
    const dir = pkgMap[seg];
    if (dir) return dir + (rest.length > seg.length ? rest.slice(seg.length) : '');
    return abs;
  }
  return abs;
}
function resolveModule(name) {
  const cands = [];
  const addUnder = (base, rest) => {
    const rel = rest.replace(/\./g, '/');
    cands.push(path.join(base, rel + '.lua'));
    cands.push(path.join(base, rel, 'init.lua'));
  };
  if (name.includes('/')) {
    let rel = name;
    if (rel.startsWith('packages/freekill-core/')) rel = rel.slice('packages/freekill-core/'.length);
    else if (rel.startsWith('packages/')) rel = rel.slice('packages/'.length);
    const seg = rel.split('/')[0];
    const base = pkgMap[seg] || (rel.length > seg.length ? path.join(ROOT, rel.slice(seg.length + 1)) : ROOT);
    cands.push(base + (rel.length > seg.length ? rel.slice(seg.length) : '') + '.lua');
    cands.push(path.join(ROOT, rel + '.lua'));
  } else if (name === 'packages' || name.startsWith('packages.')) {
    let rest = name === 'packages' ? '' : name.slice('packages.'.length);
    if (rest === 'freekill-core') {
      cands.push(path.join(ROOT, 'lua', 'freekill.lua'));
      cands.push(path.join(ROOT, 'init.lua'));
    } else if (rest.startsWith('freekill-core.')) {
      addUnder(ROOT, rest.slice('freekill-core.'.length));
    } else {
      const seg = rest.split('.')[0];
      const dir = pkgMap[seg];
      if (dir) addUnder(dir, rest.length > seg.length ? rest.slice(seg.length + 1) : '');
    }
  } else {
    addUnder(ROOT, name);
    cands.push(path.join(ROOT, 'lua', 'lib', name.replace(/\./g, '/') + '.lua'));
    cands.push(path.join(ROOT, 'lua', name.replace(/\./g, '/') + '.lua'));
    cands.push(path.join(ROOT, 'lua', name.replace(/\./g, '/'), 'init.lua'));
  }
  for (const c of cands) if (exists(c)) return c.replace(/\\/g, '/');
  return undefined;
}

// ---- 创建 VM ----
// 先读取配置（路径含中文），再净化 env（emscripten environ_get 只接受 <256 字节）
const require = createRequire(WASMOON_PKG);
const { LuaFactory } = require('wasmoon');
for (const k of Object.keys(process.env)) {
  const v = process.env[k];
  if (typeof v === 'string' && /[^\x00-\x7F]/.test(v)) delete process.env[k];
}

const lua = await new LuaFactory().createEngine({ openStandardLibs: true, enableProxy: false });
const luaLines = [];
lua.global.set('print', (...args) => {
  const s = args.map((a) => (a === undefined ? 'nil' : String(a))).join('\t');
  luaLines.push(s);
  process.stderr.write('[lua] ' + s + '\n');
});
lua.global.set('__FK_ROOT', ROOT);
lua.global.set('__readHostFile', (p) => { try { return fs.readFileSync(p, 'utf8'); } catch { return undefined; } });
lua.global.set('__existsHost', (p) => exists(p));
lua.global.set('__isDirHost', (p) => isDir(p));
lua.global.set('__listDirHost', (p) => listDir(p).join('\n'));
lua.global.set('__listPackagesHost', () => packageNames.join('\n'));
lua.global.set('__mapHostPath', mapHostPath);
lua.global.set('__resolveModule', resolveModule);
lua.global.set('__nowMs', () => Date.now());

// wasmoon 1.16.0 的 LuaEngine.doString 有栈泄漏缺陷：callByteCode 把返回值 lua_xmove 到主栈后
// 只 getValue 读取、不弹栈（finally 仅 remove 新建的 thread），因此每次 doString 在主栈上
// 多留 1 个值。实测同一引擎连续调用到第 47 次左右，wasm 层抛 "memory access out of bounds"
// （用裸 wasmoon + `doString("return 1")` 循环可稳定复现，与请求内容/体积无关）。
// 本服务每次调用都是独立的 JSON 往返，主栈上不需要任何跨调用残留，故每次调用后把主栈归零。
// 根因在依赖方 wasmoon，不在 FreeKill/ltk 的 Lua 代码；此处为不修改上游依赖的定点规避。
const LUA_STACK_BASELINE = 0;
async function luaDo(code) {
  try {
    return await lua.doString(code);
  } finally {
    try { lua.global.setTop(LUA_STACK_BASELINE); } catch (e) { /* 栈已损坏时下一次调用会重新报错 */ }
  }
}
const preamble = fs.readFileSync(PROBE_PREAMBLE, 'utf8');
await luaDo(preamble);
// 加载核心 + scheduler
let boot = await luaDo(`
  local ok, err = __probe_run(function()
    dofile "lua/freekill.lua"
    dofile "lua/server/scheduler.lua"
  end)
  if not ok then return "FAIL\\n" .. tostring(err) end
  return "OK"
`);
if (!String(boot).startsWith('OK')) {
  process.stderr.write('core boot failed: ' + String(boot) + '\n');
  process.exit(2);
}
await luaDo(fs.readFileSync(SERVICE_LUA, 'utf8'));

const readyMs = Date.now() - startedAt;
process.stderr.write(`[svc] boot ok in ${readyMs}ms, m_2v2=${await luaDo('return tostring(Fk.game_modes["m_2v2_mode"] ~= nil)')}\n`);

// ---- JSON 行协议 ----
const rl = readline.createInterface({ input: process.stdin });
const write = (obj) => process.stdout.write(JSON.stringify(obj) + '\n');
write({ event: 'ready', startup_ms: readyMs, root: ROOT, packages: packageNames });

for await (const line of rl) {
  const text = line.trim();
  if (!text) continue;
  let msg;
  try { msg = JSON.parse(text); } catch (e) { write({ id: null, ok: false, error: 'bad_json' }); continue; }
  const t0 = process.hrtime.bigint();
  try {
    // 通过全局 JSON 字符串传参，Lua 端 __svc_dispatch 解码
    lua.global.set('__SVC_IN', JSON.stringify(msg));
    const raw = await luaDo('return __svc_dispatch()');
    let result;
    try { result = JSON.parse(raw); } catch { result = { ok: false, error: 'bad_lua_result', raw: String(raw).slice(0, 2000) }; }
    const t1 = process.hrtime.bigint();
    write({ id: msg.id ?? null, ok: result.ok !== false, result, meta: { elapsed_ms: Number(t1 - t0) / 1e6 } });
  } catch (e) {
    const t1 = process.hrtime.bigint();
    // 保留完整 JS 栈到 stderr：wasm 越界通常只表现为一句 message，栈能定位到 wasmoon 调用点
    process.stderr.write('[svc] call failed: ' + (e && e.stack ? e.stack : String(e)) + '\n');
    write({ id: msg.id ?? null, ok: false, error: e && e.message ? e.message : String(e), meta: { elapsed_ms: Number(t1 - t0) / 1e6 } });
  }
}
