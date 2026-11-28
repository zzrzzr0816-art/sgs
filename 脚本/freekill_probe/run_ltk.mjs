// 新月杀 ltk headless 探针驱动（node + wasmoon）
// 目的：在本机无 lua 可执行、无 Qt/C++ 的条件下，用 Lua 5.4 wasm VM + shim 加载 ltk 世界模型，
//       并（可选）加载 FreeKill 扩展包（如 gamemode 的 m_2v2_mode）实际跑一局。
//
// 运行方式（必须用 node -e 启动，避免脚本中文路径进入 emscripten 的 `_` 环境变量导致断言）：
//   node -e "import('file:///D:/sgs/脚本/freekill_probe/run_ltk.mjs')"
//
// 可用环境变量：
//   FK_ROOT       核心 lua/ltk 根（默认 D:/sgs/研究资料/FreeKillCore；2v2 用 D:/sgs/研究资料/FreeKill）
//   FK_EXT_ROOT   扩展包根（默认 D:/sgs/研究资料/FreeKill扩展）
//   FK_PACKAGES   额外加载的扩展包，逗号分隔（如 gamemode）
//   FK_SKIP_IDENTITY=1  跳过身份局 spike
//   FK_SKIP_DUMP=1      跳过 JSON 清单导出
//   FK_TAG        日志名标签（默认 ltker）
//
// 上游只读：不写 研究资料/FreeKill*；产物写本目录 out/。

import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

// 0) 先读取驱动配置（注意：路径本身可能含中文），再净化 process.env ——
//    emscripten environ_get 断言每个环境变量字节 < 256，Windows 中文环境变量会触发 WASM abort。
const PROBE_DIR = path.resolve(process.env.FK_PROBE_DIR || 'D:/sgs/脚本/freekill_probe');
const ROOT = path.resolve(process.env.FK_ROOT || 'D:/sgs/研究资料/FreeKillCore').replace(/\\/g, '/');
const EXT_ROOT = path.resolve(process.env.FK_EXT_ROOT || 'D:/sgs/研究资料/FreeKill扩展').replace(/\\/g, '/');
// 额外依赖包（如 gamemode 依赖的 utility）：放在工具目录，仅作模块解析/可选安装，不污染上游
const DEPS_ROOT = path.resolve(process.env.FK_DEPS_ROOT || 'D:/sgs/研究资料/工具/deps').replace(/\\/g, '/');
const EXTRA_PACKAGES = (process.env.FK_PACKAGES || '').split(',').map((s) => s.trim()).filter(Boolean);
const SKIP_IDENTITY = process.env.FK_SKIP_IDENTITY === '1';
const SKIP_DUMP = process.env.FK_SKIP_DUMP === '1';
const TAG = process.env.FK_TAG || 'ltker';
const TWO_V_TWO_SCRIPT = process.env.FK_2V2_SCRIPT || '';
const WASMOON_PKG = process.env.FK_WASMOON || 'D:/sgs/研究资料/工具/wasmoon/package.json';
const OUT_DIR = path.join(PROBE_DIR, 'out');
const PACKAGES_SENTINEL = '!#packages';

for (const k of Object.keys(process.env)) {
  const v = process.env[k];
  if (typeof v === 'string' && /[^\x00-\x7F]/.test(v)) delete process.env[k];
}

const require = createRequire(WASMOON_PKG);
const { LuaFactory } = require('wasmoon');

fs.mkdirSync(OUT_DIR, { recursive: true });

const exists = (p) => { try { return fs.existsSync(p); } catch { return false; } };
const isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch { return false; } };
const readFile = (p) => { try { return fs.readFileSync(p, 'utf8'); } catch { return undefined; } };
const listDir = (p) => { try { return fs.readdirSync(p); } catch { return []; } };

// ============ 包表：core 的 4 个内容包 + 指定扩展包 ============
// core 布局有两种：FreeKillCore 解包根（standard/ 直接在根）或 FreeKill 主仓（packages/standard）。
const corePkgRoot = exists(path.join(ROOT, 'packages')) ? path.join(ROOT, 'packages') : ROOT;
const pkgMap = {}; // 逻辑包名 -> 宿主目录
const corePkgNames = [];
for (const ent of listDir(corePkgRoot)) {
  const dir = path.join(corePkgRoot, ent);
  if (isDir(dir) && exists(path.join(dir, 'init.lua'))) {
    pkgMap[ent] = dir.replace(/\\/g, '/');
    corePkgNames.push(ent);
  }
}
for (const name of EXTRA_PACKAGES) {
  const dir = path.join(EXT_ROOT, name);
  if (isDir(dir) && exists(path.join(dir, 'init.lua'))) pkgMap[name] = dir.replace(/\\/g, '/');
  else if (isDir(path.join(DEPS_ROOT, name)) && exists(path.join(DEPS_ROOT, name, 'init.lua'))) {
    pkgMap[name] = path.join(DEPS_ROOT, name).replace(/\\/g, '/');
  }
}
// 依赖包目录内容也可被 require 解析（如 gamemode -> packages.utility.utility），但不自动安装
for (const ent of listDir(DEPS_ROOT)) {
  const dir = path.join(DEPS_ROOT, ent);
  if (!isDir(dir) || !exists(path.join(dir, 'init.lua'))) continue;
  if (!pkgMap[ent]) pkgMap[ent] = dir.replace(/\\/g, '/');
}
// mod_manager 会加载 packages 下除 core 4 个之外的所有包；只把我们允许的扩展包放进 ls 结果
const packageNames = [...corePkgNames, ...EXTRA_PACKAGES].filter((n, i, a) => a.indexOf(n) === i).sort();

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
    // 路径式 require/dofile：packages/<pkg>/... 或 packages/freekill-core/...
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
      if (dir) {
        const tail = rest.length > seg.length ? rest.slice(seg.length + 1) : '';
        addUnder(dir, tail);
      }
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

// ============ 建立 Lua VM ============
const lines = [];
function log(...args) {
  const s = args.map(String).join(' ');
  lines.push(s);
  console.log(s);
}

const lua = await new LuaFactory().createEngine({ openStandardLibs: true, enableProxy: false });
lua.global.set('print', (...args) => {
  const s = args.map((a) => (a === undefined ? 'nil' : String(a))).join('\t');
  lines.push(s);
  console.log(s);
});

lua.global.set('__FK_ROOT', ROOT);
lua.global.set('__readHostFile', (p) => readFile(p));
lua.global.set('__existsHost', (p) => exists(p));
lua.global.set('__isDirHost', (p) => isDir(p));
lua.global.set('__listDirHost', (p) => listDir(p).join('\n'));
lua.global.set('__listPackagesHost', () => packageNames.join('\n'));
lua.global.set('__mapHostPath', mapHostPath);
lua.global.set('__resolveModule', resolveModule);
lua.global.set('__nowMs', () => Date.now());
lua.global.set('__FK_PROBE_2V2_BP', process.env.FK_2V2_BP === '1');
lua.global.set('__FK_PROBE_2V2_DUEL', process.env.FK_2V2_DUEL === '1');
lua.global.set('__writeHostFile', (p, content) => {
  try {
    const abs = path.isAbsolute(p) ? p : path.join('D:/sgs', p);
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content, 'utf8');
    return true;
  } catch { return false; }
});

async function runStage(label, code) {
  log(`\n===== STAGE: ${label} =====`);
  try {
    const ret = await lua.doString(code);
    if (ret !== undefined && ret !== null) log(String(ret));
    return ret;
  } catch (e) {
    log(`[stage-error] ${label}: ${e && e.message ? e.message : String(e)}`);
    return null;
  }
}

// 0. 冒烟
await runStage('smoke', 'print("[lua] " .. _VERSION .. " wasm vm up")');

// 1. preamble
const preamble = fs.readFileSync(path.join(PROBE_DIR, 'preamble.lua'), 'utf8');
await runStage('preamble', preamble);

// 2. 加载 lua/freekill.lua（官方 C++ 进程里由 Lua::dofile 调用的入口）
const r2 = await runStage('freekill.lua', `
  local ok, err = __probe_run(function() dofile "lua/freekill.lua" end)
  if not ok then return "FAIL\\n" .. tostring(err) end
  return "OK"
`);
log('\n--- freekill.lua result ---');
log(String(r2).split('\n')[0]);

if (!String(r2).startsWith('OK')) {
  log('\n[fatal] core failed to load, aborting');
  fs.writeFileSync(path.join(OUT_DIR, `${TAG}.log`), lines.join('\n'), 'utf8');
  process.exitCode = 1;
} else {
  // 3. 世界模型摘要 + 模式列表
  const r3 = await runStage('summary', `
    local ok, err = __probe_run(function()
      local function cnt(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end
      print(string.format("[summary] root=%s packages=%d package_names=%d generals=%d skills=%d skill_skels=%d card_types=%d cards=%d modes=%d",
        tostring(__FK_ROOT), cnt(Fk.packages), #Fk.package_names, cnt(Fk.generals), cnt(Fk.skills),
        cnt(Fk.skill_skels), cnt(Fk.all_card_types), #(Fk.cards or {}), cnt(Fk.game_modes)))
      print("[summary] extensions: " .. table.concat(Fk.extension_names, ","))
      local modes = {}
      for k in pairs(Fk.game_modes) do modes[#modes + 1] = k end
      table.sort(modes)
      print("[summary] game_modes: " .. table.concat(modes, ","))
      local m = Fk.game_modes["m_2v2_mode"]
      print("[summary] m_2v2_mode=" .. tostring(m) .. " playerNums=" .. (m and m.playerNums and table.concat(m.playerNums, "/") or "nil"))
      if m then
        print("[summary] m_2v2_mode.rule=" .. tostring(m.rule) .. " main_mode=" .. tostring(m.main_mode))
      end
      print("[summary] mini_games: " .. table.concat((function() local t={} for k in pairs(Fk.mini_games) do t[#t+1]=k end table.sort(t) return t end)(), ","))
      local g = Fk.generals["v22__leitong"]
      if g then print("[summary] v22__leitong name=" .. tostring(Fk:translate("v22__leitong")) .. " hp=" .. tostring(g.hp)) end
    end)
    if not ok then return "FAIL\\n" .. tostring(err) end
    return "OK"
  `);
  log('\n--- summary result ---');
  log(String(r3).split('\n')[0]);

  // 4. 加载服务端 scheduler（注册 ServerPlayer/GameLogic/Request 全局 + SmartAI）
  const r4a = await runStage('server-scheduler', `
    local ok, err = __probe_run(function() dofile "lua/server/scheduler.lua" end)
    if not ok then return "FAIL\\n" .. tostring(err) end
    print("[scheduler] ServerPlayer=" .. tostring(ServerPlayer) .. " GameLogic=" .. tostring(GameLogic)
      .. " SmartAI=" .. tostring(SmartAI) .. " Request=" .. tostring(Request))
    return "OK"
  `);
  log('\n--- server-scheduler result ---');
  log(String(r4a).split('\n')[0]);

  // 5. 身份局 spike（可跳过）
  if (!SKIP_IDENTITY) {
    const roomRun = fs.readFileSync(path.join(PROBE_DIR, 'spike_room_run.lua'), 'utf8');
    await runStage('room-run(identity)', roomRun);
  }

  // 6. 2v2 spike（扩展包 gamemode 提供 m_2v2_mode 时）
  const has2v2 = String(r3).startsWith('OK') && lines.some((l) => l.includes('game_modes:') && l.includes('m_2v2_mode'));
  if (has2v2) {
    const spikeName = TWO_V_TWO_SCRIPT || 'spike_2v2_run.lua';
    const spikePath = path.isAbsolute(spikeName) ? spikeName : path.join(PROBE_DIR, spikeName);
    const spike2v2 = fs.readFileSync(spikePath, 'utf8');
    await runStage('room-run(2v2)', spike2v2);
  } else {
    log('[2v2] m_2v2_mode not available, skip');
  }

  // 7. JSON 清单导出（可跳过）
  if (!SKIP_DUMP) {
    const dump = fs.readFileSync(path.join(PROBE_DIR, 'dump_ltk_model.lua'), 'utf8');
    await runStage('dump-model', dump);
  }
}

const stamp = new Date().toISOString().replace(/[:.]/g, '-');
fs.writeFileSync(path.join(OUT_DIR, `${TAG}.log`), lines.join('\n'), 'utf8');
fs.writeFileSync(path.join(OUT_DIR, `${TAG}_${stamp}.log`), lines.join('\n'), 'utf8');
log(`\n[log saved] ${path.join(OUT_DIR, TAG + '.log')}`);
