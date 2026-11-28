// 复核牌库：FreeKill standard_cards+maneuvering 的 160 实体牌 vs 本项目《黄金牌库》160 副本
// 机器可读证据输出：脚本/freekill_probe/out/card_pool_verify.json
//
// 运行：node 脚本/freekill_probe/verify_card_pool.mjs
// 前置：先跑一次 core-only 探针生成 out/ltk_model_manifest.json（FK_SKIP_DUMP!=1）

import fs from 'node:fs';

const MANIFEST = 'D:/sgs/脚本/freekill_probe/out/ltk_model_manifest.json';
const GOLDEN = 'D:/sgs/卡牌数据/golden_2v2.json';
const OUT = 'D:/sgs/脚本/freekill_probe/out/card_pool_verify.json';

const manifest = JSON.parse(fs.readFileSync(MANIFEST, 'utf8'));
const golden = JSON.parse(fs.readFileSync(GOLDEN, 'utf8'));

const SUIT_BY_ID = { 1: 'spade', 2: 'club', 3: 'heart', 4: 'diamond' };
const key = (name, suit, rank) => `${name}|${suit}|${rank}`;

// FreeKill 侧：实体牌副本（160），manifest cards[].{name_i18n,suit,number}
const fkCopies = manifest.cards.map((c) => ({ name: c.name_i18n, suit: SUIT_BY_ID[c.suit] || String(c.suit), rank: c.number }));
// 我方：copies[]（160）printed_name/printed_suit/printed_rank
const ourCopies = golden.copies.map((c) => ({ name: c.printed_name, suit: c.printed_suit, rank: c.printed_rank }));

const agg = (arr) => {
  const m = new Map();
  for (const c of arr) { const k = key(c.name, c.suit, c.rank); m.set(k, (m.get(k) || 0) + 1); }
  return m;
};
const fkAgg = agg(fkCopies);
const ourAgg = agg(ourCopies);
const allKeys = new Set([...fkAgg.keys(), ...ourAgg.keys()]);
const diffs = [];
for (const k of [...allKeys].sort()) {
  const a = fkAgg.get(k) || 0;
  const b = ourAgg.get(k) || 0;
  if (a !== b) diffs.push({ combo: k, freekill: a, golden: b });
}
const nameCount = (aggregate) => {
  const m = {};
  for (const [k, v] of aggregate) { const n = k.split('|')[0]; m[n] = (m[n] || 0) + v; }
  return Object.fromEntries(Object.entries(m).sort((x, y) => x[0].localeCompare(y[0])));
};
const suitCount = (arr) => {
  const m = { spade: 0, club: 0, heart: 0, diamond: 0 };
  for (const c of arr) m[c.suit] = (m[c.suit] || 0) + 1;
  return m;
};

const out = {
  schema_version: 'card-pool-verify/1.0',
  generated_at: new Date().toISOString(),
  sources: {
    freekill_manifest: MANIFEST,
    freekill_source: '研究资料/FreeKillCore standard_cards+maneuvering（经 wasmoon+ltk 运行时导出）',
    golden: GOLDEN,
  },
  totals: { freekill_copies: fkCopies.length, golden_copies: ourCopies.length, distinct_combos: allKeys.size },
  equal: diffs.length === 0,
  diffs,
  distinct_combos: { freekill: fkAgg.size, golden: ourAgg.size, both: allKeys.size },
  suit_totals: { freekill: suitCount(fkCopies), golden: suitCount(ourCopies) },
  name_totals_equal: JSON.stringify(nameCount(fkAgg)) === JSON.stringify(nameCount(ourAgg)),
  name_totals: { freekill: nameCount(fkAgg), golden: nameCount(ourAgg) },
  card_kinds: { freekill: manifest.card_types.length, golden: golden.card_kind_count },
};
fs.writeFileSync(OUT, JSON.stringify(out, null, 1), 'utf8');
console.log(JSON.stringify({
  out: OUT,
  totals: out.totals,
  equal: out.equal,
  diffs: diffs.length,
  suit_totals: out.suit_totals,
  name_totals_equal: out.name_totals_equal,
  card_kinds: out.card_kinds,
}, null, 2));
if (!out.equal) process.exitCode = 1;
