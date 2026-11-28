// 解析 probe_requests.lua 输出的 captured_json（避免 PowerShell 引号转义问题）
import fs from 'node:fs';
const file = process.argv[2] || 'D:/sgs/脚本/freekill_probe/out/probe_req2.console.log';
const buf = fs.readFileSync(file);
const txt = buf[0] === 0xff && buf[1] === 0xfe ? buf.slice(2).toString('utf16le') : buf.toString('utf8');
const line = txt.split('\n').find((l) => l.includes('captured_json='));
if (!line) { console.error('no captured_json'); process.exit(1); }
const json = line.slice(line.indexOf('captured_json=') + 'captured_json='.length);
const arr = JSON.parse(json);
for (const r of arr) {
  console.log(`#${r.seq} cmd=${r.command} seat=${r.seat} decoded=${r.decoded_ok} raw_len=${r.raw_len}`);
  console.log(JSON.stringify(r.data ?? r.data_str).slice(0, 700));
}
