// 全量将池覆盖映射（只读上游）：
// FreeKill(Core/主仓/10 个扩展包/工具目录依赖) 的 general id -> 中文名 -> 包 -> 我方 template_id
// 匹配规则（由强到弱）：
//   1 exact           中文名完全一致（规范化空白/间隔号后）
//   2 series_prefix   我方名带系列前缀 P（界/极/志/谋/神/星/SP/…），FK 名以 P 开头且去前缀后同名
//   3 id_hint         系列前缀与 FK id 前缀对应（如 我方 SP 系列 ↔ sp__ 前缀），且基名一致
//   4 plain_base      我方无系列前缀，FK 名去前缀后与基名一致
//   5 alias           已知异名/异体字/组合名顺序差异（见 ALIAS）
//   6 suffix_probable 仅提示，不计入覆盖（避免把 神关羽 误配成 关羽）
// 输出：脚本/freekill_probe/out/general_pool_mapping.json
//
// 运行：node 脚本/freekill_probe/map_general_pool.mjs

import fs from 'node:fs';
import path from 'node:path';

const OUT = 'D:/sgs/脚本/freekill_probe/out/general_pool_mapping.json';
const OUR_INDEX = 'D:/sgs/武将建模/角色索引.json';
const SOURCES = [
  { root: 'D:/sgs/研究资料/FreeKill/packages', repo: 'FreeKill', kind: 'core' },
  { root: 'D:/sgs/研究资料/FreeKillCore', repo: 'FreeKillCore', kind: 'core' },
  { root: 'D:/sgs/研究资料/FreeKill扩展', repo: 'FreeKill扩展', kind: 'extension' },
  { root: 'D:/sgs/研究资料/工具/deps/utility', repo: 'utility(dep)', kind: 'dependency' },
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
const norm = (s) => String(s || '').replace(/\s+/g, '').replace(/[·•・]/g, '');

// 系列前缀（长前缀优先）。FK 侧命名与 id 前缀对应关系见 SERIES_ID_HINT
const SERIES = ['十周年', '新服界', '界限', '万象', '神话', '一将', '限定', '标准', 'SP', 'sp', '界', '星', '极', '志', '谋', '神', '族', '势', '威', '闪', 'OL'];
const SERIES_ID_HINT = {
  SP: ['sp__', 'jsp__', 'starsp__', 'ol_sp__', 'm_sp__', 'ty_sp__'],
  极: ['miniex__', 'miniex'],
  志: ['miniamb__', 'miniamb'],
  谋: ['mou__', 'olmou__', 'tymou__', 'tymou2__', 'mini_mou__', 'm_ex__'],
  界: ['ex__', 'ol_ex__', 'ty_ex__', 'm_ex__', 'mini_ex__', 'std__'],
  星: ['tystar__', 'mxing__', 'mini_star__', 'starsp__'],
  神: ['god'],
  闪: ['ol_js__'],
  族: ['ol_fd__'],
  势: ['m_shi__'],
  威: ['ty_wei__'],
  OL: ['ol__', 'ol_ex__', 'ol_sp__', 'olmou__', 'ol_le__', 'ol_js__', 'ol_fd__', 'olz__'],
};
// 已知异名/异体字/组合名顺序（我方基名 -> FK 基名候选）
const ALIAS = {
  郭图逢纪: ['郭图逄纪'],
  卧龙诸葛: ['卧龙诸葛亮', '卧龙'],
  蒯越蒯良: ['蒯良蒯越', '蒯越', '蒯良'],
  麹义: ['麴义'],
};
const ALIAS_REV = {};
for (const [a, list] of Object.entries(ALIAS)) {
  for (const b of list) { (ALIAS_REV[b] = ALIAS_REV[b] || []).push(a); (ALIAS_REV[a] = ALIAS_REV[a] || []).push(b); }
}
function variants(name) {
  const out = new Set([norm(name)]);
  let cur = norm(name);
  let changed = true;
  while (changed) {
    changed = false;
    for (const p of SERIES) {
      if (cur.startsWith(p) && cur.length > p.length) { cur = cur.slice(p.length); out.add(cur); changed = true; break; }
    }
  }
  for (const v of [...out]) for (const cand of (ALIAS_REV[v] || [])) out.add(cand);
  return [...out];
}
function seriesOf(name) {
  const n = norm(name);
  for (const p of SERIES) if (n.startsWith(p) && n.length > p.length) return p;
  return null;
}

// ---------- 1) 我方 351 将 ----------
const our = JSON.parse(fs.readFileSync(OUR_INDEX, 'utf8'));
const ourChars = our.characters.map((c) => ({
  template_id: c.template_id, name: c.name, series: c.template_id.split('/')[0],
  execution_status: c.execution_status,
}));
const ourByBase = new Map(); // 基名 -> [{char, base, fkSeriesHint}]
for (const c of ourChars) {
  for (const base of variants(c.name)) {
    if (!ourByBase.has(base)) ourByBase.set(base, []);
    ourByBase.get(base).push({ char: c, base });
  }
}

// ---------- 2) 扫描 FreeKill 武将声明 + 中文名/技能 ----------
const fkGenerals = new Map();
const translations = new Map();
const allFiles = [];
for (const src of SOURCES) for (const f of walk(src.root)) allFiles.push({ file: f, src });
const reNew = /\bGeneral:new\s*\(\s*[A-Za-z_][\w.]*\s*,\s*["']([^"']+)["'][^)]*\)([^\n]*)/g;
const reOld = /\bGeneral\s*\(\s*[A-Za-z_][\w.]*\s*,\s*["']([^"']+)["'][^)]*\)([^\n]*)/g;
for (const { file, src } of allFiles) {
  const t = fs.readFileSync(file, 'utf8');
  for (const re of [reNew, reOld]) {
    for (const m of t.matchAll(re)) {
      const id = m[1];
      if (fkGenerals.has(id)) continue;
      const rel = file.replace(/\\/g, '/').replace(src.root.replace(/\\/g, '/') + '/', '');
      const parts = rel.split('/');
      const pkg = src.kind === 'extension' ? `${parts[0]}/${parts[1] || 'init'}` : (parts[0] || 'root');
      const addSkills = (m[2].match(/:addSkills\s*{([^}]*)}/) || [])[1] || '';
      fkGenerals.set(id, {
        id, package: pkg, repo: src.repo, source_file: rel.replace(/\/init\.lua$/, ''),
        add_skills: addSkills.split(',').map((s) => s.trim().replace(/["'\s]/g, '')).filter(Boolean),
      });
    }
  }
  for (const m of t.matchAll(/\[["']([^"']+)["']\]\s*=\s*["']([^"']*[\u4e00-\u9fff][^"']*)["']/g)) {
    if (!translations.has(m[1])) translations.set(m[1], m[2]);
  }
}

// ---------- 3) 反向匹配：每个我方 template 找最合适的 FK ----------
const fkNamed = [...fkGenerals.values()].filter((r) => translations.has(r.id)).map((r) => ({
  ...r, fk_name: translations.get(r.id), fk_base_variants: variants(translations.get(r.id)),
}));
const fkByBase = new Map();
for (const rec of fkNamed) {
  for (const b of rec.fk_base_variants) {
    if (!fkByBase.has(b)) fkByBase.set(b, []);
    fkByBase.get(b).push(rec);
  }
}
const ourMatched = new Map(); // template_id -> {rec, match_type, our_base}
const fkAssigned = new Set();
function pickForOur(c) {
  const series = seriesOf(c.name);
  const myBase = variants(c.name);
  const hints = series ? (SERIES_ID_HINT[series] || []) : [];
  let best = null;
  for (const base of myBase) {
    const cands = fkByBase.get(base) || [];
    for (const rec of cands) {
      const fkSeries = seriesOf(rec.fk_name);
      let type = null;
      let rank = 0;
      if (norm(rec.fk_name) === norm(c.name)) { type = 'exact'; rank = 50; }
      else if (series && fkSeries === series) { type = 'series_prefix'; rank = 40; }
      else if (series && hints.some((h) => rec.id.startsWith(h))) { type = 'id_hint'; rank = 35; }
      else if (!series) { type = 'plain_base'; rank = fkSeries ? 20 : 30; }
      else if (ALIAS_REV[base]) { type = 'alias'; rank = 25; }
      if (!type) continue;
      if (!best || rank > best.rank) best = { rec, match_type: type, our_base: base, rank };
    }
  }
  if (!best) {
    // 后缀近似（仅提示，不计入覆盖）
    for (const [base, list] of fkByBase) {
      for (const rec of list) {
        for (const myBase of variants(c.name)) {
          if (rec.fk_name.length > myBase.length && rec.fk_name.endsWith(myBase) && rec.fk_name.length - myBase.length <= 4) {
            best = { rec, match_type: 'suffix_probable', our_base: myBase, rank: 1 };
          }
        }
      }
      if (best) break;
    }
  }
  return best;
}
for (const c of ourChars) {
  const best = pickForOur(c);
  if (!best) continue;
  ourMatched.set(c.template_id, best);
  if (best.rank >= 2) fkAssigned.add(best.rec.id);
}
const covered = ourChars.filter((c) => {
  const m = ourMatched.get(c.template_id);
  return m && m.rank >= 2;
});
// 未匹配的：若基名在 FreeKill 存在（只是没有同系列修订版），标为 base_only
const fkAllBases = new Set();
for (const rec of fkNamed) for (const b of rec.fk_base_variants) fkAllBases.add(b);
const baseOnly = [];
const missing = [];
for (const c of ourChars) {
  if (covered.includes(c)) continue;
  const bases = variants(c.name);
  const hitBase = bases.find((b) => fkAllBases.has(b));
  if (hitBase) baseOnly.push({ ...c, base_name: hitBase, reason: 'FreeKill 有同名基将但无同系列修订版' });
  else missing.push(c);
}
// 仅后缀近似、且基名不存在 → 仅作提示
const probableOnly = ourChars.filter((c) => {
  if (covered.includes(c) || baseOnly.some((b) => b.template_id === c.template_id)) return false;
  const m = ourMatched.get(c.template_id);
  return m && m.rank === 1;
});
const matchTypes = {};
for (const [, m] of ourMatched) matchTypes[m.match_type] = (matchTypes[m.match_type] || 0) + 1;

// 逐系列覆盖
const coveredIds = new Set(covered.map((c) => c.template_id));
const baseOnlyIds = new Set(baseOnly.map((c) => c.template_id));
const bySeries = {};
for (const c of ourChars) {
  const s = (bySeries[c.series] = bySeries[c.series] || { total: 0, covered: 0, base_only: [], missing: [] });
  s.total += 1;
  if (coveredIds.has(c.template_id)) s.covered += 1;
  else if (baseOnlyIds.has(c.template_id)) s.base_only.push(c.name);
  else s.missing.push(c.name);
}
// 极/志逐条
const detail = {};
for (const series of ['极', '志']) {
  detail[series] = ourChars.filter((c) => c.series.startsWith(series)).map((c) => {
    const m = ourMatched.get(c.template_id);
    return {
      template_id: c.template_id, name: c.name,
      covered: Boolean(m && m.rank >= 2),
      fk_id: m ? m.rec.id : null, fk_name: m ? m.rec.fk_name : null,
      fk_package: m ? m.rec.package : null, match_type: m ? m.match_type : null,
    };
  });
}
// v22__ 2v2 专用将池
const v22 = [...fkGenerals.values()].filter((r) => r.id.startsWith('v22__')).map((r) => ({
  id: r.id, name: translations.get(r.id) || '', package: r.package,
  skills: r.add_skills.map((s) => ({ id: s, name: translations.get(s) || '', description: translations.get(':' + s) || '' })),
}));
// 全部 FK 将池映射
const oursByTemplate = new Map(ourChars.map((c) => [c.template_id, c]));
const fkPool = [...fkGenerals.values()].sort((a, b) => a.id.localeCompare(b.id)).map((r) => {
  const paired = [...ourMatched.entries()].filter(([, m]) => m.rec.id === r.id).map(([tid]) => tid);
  const first = paired[0];
  return {
    fk_id: r.id, fk_name: translations.get(r.id) || '', fk_package: r.package, repo: r.repo,
    our_template_id: first || null,
    our_name: first ? (oursByTemplate.get(first)?.name || null) : null,
    match_type: first ? ourMatched.get(first).match_type : null,
    all_our_templates: paired,
  };
});
const fkUnmatched = fkPool.filter((g) => !g.our_template_id);

const out = {
  schema_version: 'general-pool-mapping/2.0',
  generated_at: new Date().toISOString(),
  sources: SOURCES.map((s) => s.root),
  notes: [
    'our_templates 覆盖判定：exact / series_prefix / id_hint / plain_base / alias 计入覆盖；suffix_probable 仅提示不计入。',
    'fk_pool 的 our_template_id 只表示“名字层面能对上”，不表示技能/修订版一致；规则差异必须按项目 rule_conflict 流程核对。',
    'FreeKill 侧通过 General:new(ext,"id",...) / General(ext,"id",...) 声明 + i18n Fk:loadTranslationTable 的中文名扫描得到，未运行全部扩展（运行时只加载了 core + gamemode + utility）。',
  ],
  our: {
    total: ourChars.length,
    covered: covered.length,
    covered_including_base_only: covered.length + baseOnly.length,
    base_only_count: baseOnly.length,
    missing_count: missing.length,
    series: bySeries,
    base_only: baseOnly.map((c) => ({ template_id: c.template_id, name: c.name, series: c.series, base_name: c.base_name, reason: c.reason })),
    missing: missing.map((c) => ({ template_id: c.template_id, name: c.name, series: c.series, execution_status: c.execution_status })),
    suffix_probable_only: probableOnly.map((c) => {
      const m = ourMatched.get(c.template_id);
      return { template_id: c.template_id, name: c.name, fk_id: m.rec.id, fk_name: m.rec.fk_name };
    }),
  },
  freekill: {
    declared_generals: fkGenerals.size,
    named_generals: fkNamed.length,
    matched_to_our: fkAssigned.size,
    unmatched: fkUnmatched.length,
    matched_by_match_type: matchTypes,
  },
  our_series_detail: detail,
  v22_2v2_pool: v22,
  fk_pool: fkPool,
  fk_unmatched_sample: fkUnmatched.slice(0, 300),
};
fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(OUT, JSON.stringify(out, null, 1), 'utf8');
console.log(JSON.stringify({
  out: OUT,
  our_total: ourChars.length,
  our_covered: covered.length,
  our_base_only: baseOnly.length,
  our_missing: missing.length,
  suffix_probable_only: probableOnly.length,
  fk_declared: fkGenerals.size,
  fk_named: fkNamed.length,
  fk_matched_to_our: fkAssigned.size,
  match_types: matchTypes,
  series: Object.fromEntries(Object.entries(bySeries).map(([k, v]) => [k, `${v.covered}/${v.total}`])),
  v22: v22.map((g) => `${g.id}:${g.name}:${g.skills.map((s) => s.id).join('+')}`),
  missing_list: missing.map((c) => `${c.template_id}|${c.name}`),
}, null, 2));
