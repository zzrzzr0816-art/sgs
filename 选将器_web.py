# -*- coding: utf-8 -*-
"""本地选将网页：python 选将器_web.py，然后打开 http://127.0.0.1:8765

零依赖（标准库 http.server），只在本机监听。
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from 决策核心 import evaluate_box

DEFAULT_NAMES = '极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 极刘备 华佗 界黄盖 界张角'

PAGE = '''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>选将器</title>
<style>
:root { color-scheme: dark; }
body { margin:0; background:#111417; color:#e8e8e8;
       font:15px/1.6 "Microsoft YaHei",system-ui,sans-serif; }
.wrap { max-width: 980px; margin: 0 auto; padding: 28px 20px 60px; }
h1 { font-size: 22px; margin: 0 0 4px; }
.sub { color:#8b949e; margin-bottom: 18px; }
textarea { width:100%; box-sizing:border-box; min-height:96px; padding:12px;
  border-radius:10px; border:1px solid #30363d; background:#0d1117; color:#e8e8e8;
  font:15px/1.5 inherit; resize:vertical; }
button { margin-top:10px; padding:10px 22px; border:0; border-radius:9px;
  background:#2f81f7; color:#fff; font-size:15px; cursor:pointer; }
button:hover { background:#4c94ff; }
.row { display:flex; gap:12px; flex-wrap:wrap; margin-top:18px; }
.card { flex:1 1 300px; background:#161b22; border:1px solid #30363d;
  border-radius:12px; padding:14px 16px; }
.big { font-size:20px; font-weight:700; color:#7ee787; }
.muted { color:#8b949e; }
.warn { color:#f2cc60; }
.bad { color:#ff7b72; }
table { width:100%; border-collapse:collapse; margin-top:10px; }
th,td { text-align:left; padding:7px 8px; border-bottom:1px solid #21262d; }
th { color:#8b949e; font-weight:500; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
.pill { display:inline-block; padding:1px 8px; border-radius:99px;
  background:#21262d; color:#8b949e; font-size:12px; }
pre { background:#0d1117; border:1px solid #21262d; padding:10px;
  border-radius:8px; overflow:auto; }
</style></head><body><div class="wrap">
<h1>选将器 v1.0.0</h1>
<div class="sub">粘贴 10 个（或 2–10 个）武将名，空格/逗号/顿号/换行都行。框内相对评估，不看梯队；T 标签仅供参考。</div>
<form method="post">
<textarea name="names" autofocus>{{NAMES}}</textarea>
<button type="submit">选将</button>
</form>
{{BODY}}
</div></body></html>'''


def _rows_table(result):
    rows = sorted(result.get('generals') or [], key=lambda row: -row['score'])
    if not rows:
        return ''
    out = ['<table><tr><th>武将</th><th class="num">计算分</th>'
           '<th class="num">进</th><th class="num">干</th><th class="num">辅</th>'
           '<th class="num">座位适配</th><th>关键牌</th></tr>']
    for row in rows:
        comp = row['components']
        cards = '/'.join(card['card'] for card in row['key_cards']) or '-'
        out.append(
            f"<tr><td>{html.escape(row['general'])} <span class='pill'>T{row['tier']}</span></td>"
            f"<td class='num'>{row['score']:.2f}</td>"
            f"<td class='num'>{comp['offense']:.2f}</td>"
            f"<td class='num'>{comp['control']:.2f}</td>"
            f"<td class='num'>{comp['support']:.2f}</td>"
            f"<td class='num'>{row.get('seat_fit', 0):.2f}</td>"
            f"<td>{html.escape(cards)}</td></tr>")
    out.append('</table>')
    return ''.join(out)


def render(result):
    parts = []
    details = result.get('missing_detail') or []
    if result.get('duplicates'):
        parts.append(f"<p class='muted'>重复已去重：{html.escape('、'.join(result['duplicates']))}</p>")
    if details:
        items = []
        for item in details:
            hint = ('；候选：' + '、'.join(item['suggestions'])) if item.get('suggestions') else ''
            items.append(f"<li>{html.escape(item['input'])}{html.escape(hint)}</li>")
        parts.append("<div class='card warn'><b>缺 IR / 未识别（未评分）</b><ul>"
                     + ''.join(items) + '</ul></div>')
    best = result.get('best')
    if not best:
        parts.append(f"<div class='card bad'>{html.escape(result.get('error') or '没有可比较的组合')}</div>")
        parts.append(_rows_table(result))
        return ''.join(parts)

    combo = ''
    if best.get('combo_reasons'):
        combo = '；'.join(best['combo_reasons'])
    parts.append(
        "<div class='card'>"
        f"<div class='big'>{html.escape(best['a'])}（{best['seats'][0]}号位） + "
        f"{html.escape(best['b'])}（{best['seats'][1]}号位）</div>"
        f"<div class='muted'>强度 {best['strength']} = 个人分和 + 连招{best['combo_bonus']:+.2f} "
        f"+ 覆盖{best['coverage_bonus']:+.2f} + 座位{best['seat_fit']:+.2f} "
        f"- 依赖{best['dependency_penalty']:.2f}</div>"
        + (f"<div>连招：{html.escape(combo)}</div>" if combo else '')
        + f"<div class='muted'>覆盖：{html.escape(best.get('coverage_reason') or '-')}</div>"
        + "</div>")
    alt = result.get('alternatives') or []
    if alt:
        out = ['<div class="card"><b>备选</b><table><tr><th>组合</th>'
               '<th class="num">强度</th><th class="num">连招</th></tr>']
        for row in alt:
            out.append(f"<tr><td>{html.escape(row['a'])} + {html.escape(row['b'])}</td>"
                       f"<td class='num'>{row['strength']}</td>"
                       f"<td class='num'>{row.get('combo_bonus', 0):.2f}</td></tr>")
        out.append('</table></div>')
        parts.append(''.join(out))
    parts.append("<div class='card'><b>框内武将</b>" + _rows_table(result) + '</div>')
    return ''.join(parts)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body, status=200, content_type='text/html; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == '/api':
            names = (parse_qs(parsed.query).get('names') or [''])[0]
            result = evaluate_box(names)
            self._send(json.dumps(result, ensure_ascii=False, default=str),
                       content_type='application/json; charset=utf-8')
            return
        names = (parse_qs(parsed.query).get('names') or [DEFAULT_NAMES])[0]
        body = render(evaluate_box(names)) if names.strip() else ''
        self._send(PAGE.replace('{{NAMES}}', html.escape(names)).replace('{{BODY}}', body))

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(length).decode('utf-8', 'replace')
        names = (parse_qs(raw).get('names') or [''])[0]
        body = render(evaluate_box(names)) if names.strip() else ''
        self._send(PAGE.replace('{{NAMES}}', html.escape(names)).replace('{{BODY}}', body))


def main(argv=None):
    parser = argparse.ArgumentParser(description='本地选将网页')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    url = f'http://127.0.0.1:{args.port}/'
    print(f'选将器已启动：{url}  （Ctrl+C 退出）')
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
