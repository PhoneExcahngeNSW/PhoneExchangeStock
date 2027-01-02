"""웹 화면 (표준 라이브러리만 사용) + 매일 자동 실행 스케줄러."""
import html
import json
import re
import logging
import os
import secrets
import threading
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, quote, urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

from . import engine, phone, store, updater, vendor_sites
from .version import VERSION

_log = logging.getLogger("reorder")
CSRF = secrets.token_urlsafe(24)
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}

TYPE_LABEL = {"repair": "수리부품", "accessory": "악세사리"}
STATE_LABEL = {"draft": ("발주 대상", "s-draft"), "no_vendor": ("공급업체 없음", "s-warn"),
               "already": ("이미 발주됨", "s-muted"), "ordered": ("발주됨", "s-ok"),
               "skipped": ("발주 불필요", "s-muted"), "excluded": ("제외", "s-muted"),
               "oos": ("품절 대기", "s-warn")}

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif;
background:#f5f6f8;color:#1d2330;font-size:14px}
header{background:#1f2a44;color:#fff;padding:12px 28px;display:flex;align-items:center;gap:10px 28px;flex-wrap:wrap}
header h1,header nav a,.hright{white-space:nowrap}header nav{display:flex;flex-wrap:wrap;gap:6px 18px}
header h1{font-size:17px;margin:0;font-weight:600;display:flex;align-items:center;gap:10px}header h1 img{width:28px;height:28px;border-radius:7px}
.hright{margin-left:auto;display:flex;align-items:center;gap:12px}.ver{color:#8fa0c4;font-size:12px}
.upd{background:#f0b429;color:#1f2a44;border-radius:12px;padding:4px 10px;font-size:12px;font-weight:700;text-decoration:none}
.bell{color:#c9d3ea;text-decoration:none;font-size:16px;position:relative;padding:2px 4px}.bell.on{color:#fff}
.bell b{position:absolute;top:-6px;right:-10px;background:#e5484d;color:#fff;border-radius:9px;font-size:11px;padding:1px 6px}
#nbar{background:#fff8db;border:1px solid #f0d58a;border-radius:10px;padding:10px 16px;margin-bottom:16px;display:flex;gap:12px;align-items:center}
button.quit{background:transparent!important;border:1px solid #4a5878!important;color:#c9d3ea!important}button.quit:hover{background:#2c3a5c!important}header nav a{color:#c9d3ea;text-decoration:none}
header nav a.on,header nav a:hover{color:#fff}.badge{background:#f0b429;color:#1f2a44;border-radius:10px;padding:2px 9px;font-size:12px;font-weight:600}
main{padding:24px 28px;max-width:1500px}.card{background:#fff;border:1px solid #e3e6ec;border-radius:10px;padding:18px 20px;margin-bottom:18px}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.kpis{display:flex;gap:14px;margin-bottom:18px;flex-wrap:wrap}
.kpi{background:#fff;border:1px solid #e3e6ec;border-radius:10px;padding:14px 18px;min-width:140px}
.kpi b{display:block;font-size:22px;margin-top:4px}.kpi span{color:#667085;font-size:12px}
button,.btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:36px;padding:0 14px;
border-radius:8px;border:1px solid #2f5bea;background:#2f5bea;color:#fff;font:600 14px/1 inherit;font-family:inherit;
cursor:pointer;text-decoration:none;white-space:nowrap;transition:background .12s,border-color .12s,box-shadow .12s;vertical-align:middle}
button:hover,.btn:hover{background:#2449c7;border-color:#2449c7}
button:focus-visible,.btn:focus-visible{outline:none;box-shadow:0 0 0 3px rgba(47,91,234,.25)}
button:disabled,.btn.disabled{opacity:.45;cursor:not-allowed;pointer-events:none}
.sec{background:#fff!important;color:#1d2330!important;border-color:#cfd4dc!important}.sec:hover{background:#f3f5f9!important;border-color:#b8bfcb!important}
.sm,button.mini{height:28px;padding:0 10px;font-size:12.5px;border-radius:6px;font-weight:600}
.danger,button.mini{background:#fff!important;color:#c4320a!important;border-color:#f3c7a8!important}.danger:hover,button.mini:hover{background:#fff4ec!important}
.okb{background:#1a7f37!important;border-color:#1a7f37!important;color:#fff!important}.okb:hover{background:#156a2e!important}
.ghost{background:transparent!important;border-color:transparent!important;color:#2f5bea!important}.ghost:hover{background:#eef2ff!important}
.lg{height:42px;padding:0 20px;font-size:15px}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.seg{display:inline-flex;border:1px solid #cfd4dc;border-radius:8px;overflow:hidden;background:#fff}
.seg a{padding:0 12px;height:32px;display:inline-flex;align-items:center;color:#475467;text-decoration:none;font-size:13px;font-weight:600;border-left:1px solid #e3e6ec}
.seg a:first-child{border-left:0}.seg a:hover{background:#f3f5f9}.seg a.on{background:#2f5bea;color:#fff}
table{border-collapse:collapse;width:100%}th,td{padding:7px 8px;border-bottom:1px solid #eef0f3;text-align:right;white-space:nowrap}
th{font-size:12px;color:#667085;font-weight:600;background:#fafbfc}td.l,th.l{text-align:left}
tr.shop td{background:#1f2a44;color:#fff;font-weight:600;text-align:left;font-size:15px}
tr.grp td{background:#f3f5fa;font-weight:600;text-align:left}input[type=number]{width:80px;padding:4px;text-align:right;border:1px solid #cfd4dc;border-radius:5px}
input[type=date]{padding:6px;border:1px solid #cfd4dc;border-radius:6px}
.tag{border-radius:9px;padding:2px 8px;font-size:12px}.s-draft{background:#e6edff;color:#2f5bea}.s-warn{background:#fff1e6;color:#c4320a}
.s-ok{background:#e7f6ec;color:#1a7f37}.s-muted{background:#f0f1f3;color:#8a919c}.t-repair{background:#f3e8ff;color:#7a3ec2}.t-accessory{background:#e0f5f5;color:#0e7c7b}
.flash{padding:12px 16px;border-radius:8px;margin-bottom:16px}.ok{background:#e7f6ec;color:#1a7f37}.err{background:#fdecec;color:#b42318}
label{display:block;font-weight:600;margin:12px 0 4px}.row label{display:inline;margin:0;font-weight:400}.hint{color:#667085;font-size:12px;font-weight:400}
input[type=text],input[type=password],input[type=url],select{width:420px;padding:7px;border:1px solid #cfd4dc;border-radius:6px}
.cats{max-height:260px;overflow:auto;border:1px solid #e3e6ec;border-radius:6px;padding:8px;width:520px}.cats label{font-weight:400;margin:2px 0}
small{color:#667085}.wrap{overflow-x:auto}.s-saved{background:#fff8db;color:#8a6d00;margin-left:4px}
tr.off td{opacity:.55}select.vsel{width:190px;padding:4px;border:1px solid #cfd4dc;border-radius:6px;font-size:13px}
#loading{position:fixed;inset:0;background:rgba(15,23,42,.45);display:none;align-items:center;justify-content:center;z-index:50}
#loading .box{background:#fff;border-radius:12px;padding:26px 34px;text-align:center;box-shadow:0 10px 30px rgba(0,0,0,.2);min-width:300px}
#loading .spin{width:38px;height:38px;border:4px solid #e3e6ec;border-top-color:#2f5bea;border-radius:50%;margin:0 auto 14px;animation:sp 0.9s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}#loading small{display:block;margin-top:6px}
#toast{position:fixed;right:24px;bottom:24px;background:#1a7f37;color:#fff;padding:10px 16px;border-radius:8px;display:none;z-index:60;max-width:420px}
#toast.err{background:#b42318}
tr.shop td,tr.grp td{cursor:pointer;user-select:none}.caret{display:inline-block;width:16px;transition:transform .15s}
tr.closed .caret{transform:rotate(-90deg)}tr.shop td small{font-weight:400}
.shopsel{margin-left:14px;font-weight:400;font-size:13px;color:#c9d3ea}
button.mini{margin-top:4px}button.mini.undo{color:#475467!important;border-color:#cfd4dc!important}.s-wait{background:#fff1e6;color:#c4320a;margin-left:4px}
/* ---- 1.4 대시보드 디자인 ---- */
:root{--bg:#f3f4fa;--card:#fff;--line:#eceef5;--ink:#1b1f3b;--sub:#8a8fa8;--brand:#5b5bf0;--brand2:#4747d6;
 --mint:#e3f7ef;--mintx:#14946a;--peach:#feede6;--peachx:#d9531e;--lav:#efeafe;--lavx:#6d4fd8;--pink:#fde9f0;--pinkx:#c2336b;--sky:#e6f1fe;--skyx:#2a6fd6}
body{background:var(--bg);color:var(--ink);font-size:13.5px;-webkit-font-smoothing:antialiased;display:flex;min-height:100vh}
aside.side{width:220px;flex:0 0 220px;background:#fff;border-right:1px solid var(--line);position:sticky;top:0;height:100vh;
 display:flex;flex-direction:column;padding:18px 14px}
.brand{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink);padding:4px 8px 18px;font-weight:700;font-size:15px}
.brand img{width:34px;height:34px;border-radius:10px}.brand small{display:block;font-weight:500;color:var(--sub);font-size:11px;margin-top:1px}
aside nav{display:flex;flex-direction:column;gap:2px}
aside nav a{display:flex;align-items:center;gap:11px;padding:9px 12px;border-radius:10px;color:#5d6280;text-decoration:none;font-weight:600;font-size:13.5px}
aside nav a:hover{background:#f5f5fd;color:var(--ink)}aside nav a.on{background:var(--lav);color:var(--brand)}
aside nav a i{margin-left:auto;font-style:normal;background:#ef4565;color:#fff;border-radius:9px;font-size:11px;padding:1px 7px}
.sidefoot{margin-top:auto;display:flex;align-items:center;justify-content:space-between;padding:10px 6px 0;border-top:1px solid var(--line)}
.ver{color:var(--sub);font-size:12px}
button.quit{background:#fff!important;border:1px solid var(--line)!important;color:#5d6280!important}button.quit:hover{background:#f5f5fd!important}
.shell{flex:1;min-width:0;display:flex;flex-direction:column}
.topbar{position:sticky;top:0;z-index:30;background:rgba(243,244,250,.92);backdrop-filter:blur(8px);display:flex;align-items:center;
 padding:14px 26px;min-height:62px}
.topbar h2{margin:0;font-size:19px;font-weight:700}
.hright{margin-left:auto;display:flex;align-items:center;gap:12px}
.bell{color:#5d6280;text-decoration:none;position:relative;display:inline-flex;width:36px;height:36px;align-items:center;justify-content:center;
 background:#fff;border-radius:50%;border:1px solid var(--line)}.bell.on{color:var(--brand)}
.bell b{position:absolute;top:-4px;right:-6px;background:#ef4565;color:#fff;border-radius:9px;font-size:10.5px;padding:1px 6px}
.upd{background:#fff4d6;color:#8a5a00;border-radius:12px;padding:5px 11px;font-size:12px;font-weight:700;text-decoration:none}
.badge{background:#fff4d6;color:#8a5a00;border-radius:10px;padding:3px 10px;font-size:12px;font-weight:600}
main{padding:4px 26px 30px;max-width:none}
.card{background:var(--card);border:0;border-radius:16px;padding:18px 20px;margin-bottom:16px;box-shadow:0 1px 2px rgba(27,31,59,.04),0 6px 24px rgba(27,31,59,.04)}
.card h2,.card h3{font-size:15px;margin:0 0 12px;font-weight:700}
.kpis{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap}
.kpi{background:#fff;border:0;border-radius:16px;padding:14px 16px;min-width:130px;flex:1;box-shadow:0 1px 2px rgba(27,31,59,.04),0 6px 24px rgba(27,31,59,.04)}
.kpi b{font-size:22px;display:block;margin-top:4px}.kpi span{font-size:12px;color:var(--sub)}
.kpi:nth-child(5n+2){background:var(--mint)}.kpi:nth-child(5n+3){background:var(--peach)}.kpi:nth-child(5n+4){background:var(--lav)}.kpi:nth-child(5n+5){background:var(--pink)}
button,.btn{height:34px;border-radius:10px;background:var(--brand);border-color:var(--brand);font-size:13.5px}
button:hover,.btn:hover{background:var(--brand2);border-color:var(--brand2)}
button:focus-visible,.btn:focus-visible{box-shadow:0 0 0 3px rgba(91,91,240,.25)}
.sec{border-color:var(--line)!important}.ghost{color:var(--brand)!important}.ghost:hover{background:var(--lav)!important}
.sm,button.mini{height:26px;font-size:12px;border-radius:8px}
.lg{height:40px;border-radius:12px}
.seg{border-color:var(--line);border-radius:10px}.seg a.on{background:var(--brand)}
#ubar{background:#ecebff;border:1px solid #cfcbff;border-radius:14px;padding:10px 16px;margin-bottom:16px;display:flex;gap:12px;align-items:center}
#ubar[hidden],#ubar [hidden]{display:none!important}
.flash{border-radius:12px}#nbar{border-radius:14px;background:#fff8e6;border-color:#f6dfa0}
input[type=text],input[type=password],input[type=url],input[type=date],input[type=number],select{border-color:#dfe2ee;border-radius:9px}
table{font-size:13px}th,td{padding:7px 8px;border-bottom:1px solid var(--line)}
th{position:sticky;top:62px;z-index:5;background:#fafbfe;color:var(--sub);font-size:11.5px;font-weight:600}
tbody tr.item:hover td{background:#fafaff}
tr.shop td{background:var(--lav);color:#2d2470;font-size:14px;border-top:10px solid #fff;border-bottom:0}
tr.shop td small{color:#7a6fb8}label.shopsel{display:inline;margin:0 0 0 14px;color:#4b3fa6;font-size:12.5px;font-weight:500}
tr.grp td{background:#fafbfe;color:#3d4263;font-size:13px}
td.c,th.c{text-align:center}
table.rt{table-layout:fixed}table.rt td{vertical-align:middle}
table.rt td.name{white-space:normal;line-height:1.35}
table.rt td.name .pn{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
table.rt td.name code{font-size:11px;color:#9ba0b8;background:none;padding:0}
table.rt td small{color:var(--sub);font-size:11px}
.dot{display:inline-block;vertical-align:middle;margin:0 6px 0 0;font-size:10.5px;font-weight:700;border-radius:6px;padding:1px 6px}
table.rt td.name .nm{display:flex;align-items:flex-start}table.rt td.name .nm .pn{flex:1;min-width:0}
.t-repair,.dot.t-repair{background:var(--lav);color:var(--lavx)}.t-accessory,.dot.t-accessory{background:var(--mint);color:var(--mintx)}
.tag{border-radius:8px}.s-draft{background:var(--sky);color:var(--skyx)}.s-ok{background:var(--mint);color:var(--mintx)}
.s-warn,.s-wait{background:var(--peach);color:var(--peachx)}
td.qty{white-space:nowrap}td.qty input[type=number]{width:58px;margin-right:4px;padding:4px 6px;height:28px}
select.vsel{width:100%;max-width:180px;height:28px;padding:2px 6px;font-size:12.5px}
td.stc{white-space:normal}td.stc button.mini{margin:0 0 0 4px}
.neg{color:var(--peachx);font-weight:600}
.wrap{overflow-x:visible}
@media (max-width:1100px){table.rt col:nth-child(6){width:150px!important}table.rt col:nth-child(7){width:130px!important}
 aside.side{width:64px;flex-basis:64px;padding:18px 8px}aside nav a span,.brand span,.ver{display:none}aside nav a{justify-content:center;padding:10px}
 aside nav a i{position:absolute;margin-left:22px;margin-top:-18px}.sidefoot{justify-content:center}}
/* 홈 대시보드 */
.dgrid{display:grid;grid-template-columns:2fr 1fr;gap:16px}.dgrid>div{min-width:0}
@media (max-width:1100px){.dgrid{grid-template-columns:1fr}}
.hello{display:flex;align-items:center;gap:14px;margin-bottom:16px;flex-wrap:wrap}.hello h1{font-size:22px;margin:0}
.hello p{margin:2px 0 0;color:var(--sub)}.hello .row{margin-left:auto}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:16px}
@media (max-width:900px){.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}
.tile{border-radius:18px;padding:16px 18px;text-decoration:none;color:var(--ink);display:block;transition:transform .12s}
.tile:hover{transform:translateY(-2px)}.tile b{font-size:28px;display:block;margin:6px 0 2px;letter-spacing:-.5px}
.tile span{font-size:12.5px;font-weight:600}.tile small{color:#6f7491;font-size:11.5px}
.tile.mint{background:var(--mint)}.tile.mint span{color:var(--mintx)}.tile.peach{background:var(--peach)}.tile.peach span{color:var(--peachx)}
.tile.lav{background:var(--lav)}.tile.lav span{color:var(--lavx)}.tile.pink{background:var(--pink)}.tile.pink span{color:var(--pinkx)}
.chart svg{width:100%;height:auto;display:block}.legend{display:flex;gap:14px;font-size:12px;color:var(--sub)}
.legend i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:5px;vertical-align:middle}
.ring{display:flex;align-items:center;gap:18px}.ring svg{flex:0 0 120px}
.list{list-style:none;margin:0;padding:0}.list li{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid var(--line)}
.list li:last-child{border-bottom:0}.list .ic{flex:0 0 32px;height:32px;border-radius:10px;display:flex;align-items:center;justify-content:center;background:var(--lav);color:var(--lavx)}
.list .ic.warn{background:var(--peach);color:var(--peachx)}.list .ic.ok{background:var(--mint);color:var(--mintx)}
.list b{display:block;font-size:13px}.list small{display:block}.list .tm{margin-left:auto;white-space:nowrap;font-size:11px;color:var(--sub)}
.bar{height:7px;background:#f0f1f7;border-radius:5px;overflow:hidden;margin-top:5px}.bar i{display:block;height:100%;border-radius:5px;background:var(--brand)}
.empty{color:var(--sub);text-align:center;padding:24px 0}
""" + phone.CSS


def esc(v):
    return html.escape("" if v is None else str(v))


def fmt(v, digits=1):
    if v is None:
        return ""
    v = float(v)
    return f"{v:,.0f}" if v == int(v) else f"{v:,.{digits}f}"


def _svg(d):
    return ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round">{d}</svg>')


ICONS = {
    "dash": _svg('<rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/>'
                 '<rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/>'),
    "home": _svg('<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>'),
    "pawnit": _svg('<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>'),
    "market": _svg('<path d="M4 10v10h16V10"/><path d="M3 10l2-6h14l2 6a3 3 0 01-6 0 3 3 0 01-6 0 3 3 0 01-6 0z"/><path d="M10 20v-5h4v5"/>'),
    "prefs": _svg('<path d="M4 6h16M4 12h10M4 18h7"/><circle cx="18" cy="16" r="3"/>'),
    "oos": _svg('<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>'),
    "runs": _svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
    "notif": _svg('<path d="M6 8a6 6 0 0112 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10 21a2 2 0 004 0"/>'),
    "settings": _svg('<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1'
                     'M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>'),
    "ok": _svg('<path d="M20 6L9 17l-5-5"/>'),
    "warn": _svg('<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>'),
}
NAV = [("dash", "/", "홈"), ("home", "/usage", "사용량·발주"), ("pawnit", "/pawnit", "포닛 입고"),
       ("market", "/market", "마켓플레이스"),
       ("prefs", "/prefs", "품목 지정"), ("oos", "/oos", "품절 목록"), ("runs", "/runs", "조회·발주 이력"),
       ("notif", "/notifications", "알림"), ("settings", "/settings", "설정")]


def _bar_chart(days):
    """days: [(label, done, pending)] → 묶음 막대 SVG"""
    W, H, P, B = 660, 210, 28, 24
    top = max([d + p for _, d, p in days] + [4])
    step = (W - P - 8) / max(len(days), 1)
    bw = min(16, step / 3)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="포닛 처리 추이">']
    for k in range(5):
        y = 10 + (H - B - 10) * k / 4
        v = round(top * (4 - k) / 4)
        out.append(f'<line x1="{P}" x2="{W}" y1="{y:.1f}" y2="{y:.1f}" stroke="#eceef5"/>'
                   f'<text x="{P - 6}" y="{y + 4:.1f}" font-size="10" fill="#a0a4bd" text-anchor="end">{v}</text>')
    for i, (lab, d, p) in enumerate(days):
        x = P + 8 + i * step + step / 2
        for j, (val, col) in enumerate(((d, "#5b5bf0"), (p, "#ffb38a"))):
            h = (H - B - 10) * val / top
            bx = x - bw - 1 + j * (bw + 2)
            if val:
                out.append(f'<rect x="{bx:.1f}" y="{H - B - h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="4" fill="{col}">'
                           f'<title>{lab} · {"자동 처리" if j == 0 else "확인 필요"} {val}</title></rect>')
        out.append(f'<text x="{x:.1f}" y="{H - 6}" font-size="10" fill="#a0a4bd" text-anchor="middle">{lab}</text>')
    out.append("</svg>")
    return "".join(out)


def _ring(pct, color="#14946a"):
    r, c = 48, 2 * 3.14159 * 48
    return (f'<svg viewBox="0 0 120 120" width="120" height="120"><circle cx="60" cy="60" r="{r}" fill="none" stroke="#eef0f6" stroke-width="12"/>'
            f'<circle cx="60" cy="60" r="{r}" fill="none" stroke="{color}" stroke-width="12" stroke-linecap="round" '
            f'stroke-dasharray="{c * pct / 100:.1f} {c:.1f}" transform="rotate(-90 60 60)"/>'
            f'<text x="60" y="66" text-anchor="middle" font-size="24" font-weight="700" fill="#1b1f3b">{pct}%</text></svg>')


def view_dashboard(q):
    s = store.load_settings()
    now = datetime.now()
    hour = now.hour
    hello = "좋은 아침이에요" if hour < 12 else ("좋은 오후예요" if hour < 18 else "수고 많으셨어요")
    sites = s.get("pawnit_sites") or []

    # 포닛
    prun = store.get_pawnit_run()
    pitems = store.get_pawnit_items(prun["id"]) if prun else []
    if sites:
        pitems = [i for i in pitems if i["site_code"] in sites]
    p_check = sum(1 for i in pitems if i["status"] == "pending")
    p_auto = sum(1 for i in pitems if i["status"] in ("receipted", "saved", "preview"))
    runs = [r for r in store.list_pawnit_runs(200) if r["trigger"] != "preview"]
    today = now.date().isoformat()
    rec_today = sum(r["auto_done"] or 0 for r in runs if (r["started_at"] or "").startswith(today))
    by_day = {}
    for r in reversed(runs):                      # 날짜별 마지막 실행
        by_day[(r["started_at"] or "")[:10]] = r
    days = []
    for k in range(13, -1, -1):
        d = (now.date() - timedelta(days=k)).isoformat()
        r = by_day.get(d)
        days.append((d[5:].replace("-", "/"), (r or {}).get("auto_done") or 0, (r or {}).get("pending") or 0))

    # 발주
    run = store.get_run()
    lines = store.get_lines(run["id"]) if run else []
    draft = sum(1 for l in lines if l["state"] == "draft")
    oos = [r for r in store.list_oos() if r["vendor_id"]]       # 품절 목록 화면과 같은 기준

    # 직원 설명
    st = store.staff_missing_stats(30)
    tot = sum(v["items"] for v in st.values())
    miss = sum(v["missing"] for v in st.values())
    pct = round(100 * (tot - miss) / tot) if tot else 100
    staff = sorted(st.items(), key=lambda kv: -kv[1]["missing"])[:5]
    staff_html = "".join(
        f'<li><div style="flex:1"><b>{esc(k)} <small style="display:inline">· {v["items"]}건 중 {v["missing"]}건 누락</small></b>'
        f'<div class="bar"><i style="width:{round(100 * v["missing"] / v["items"]) if v["items"] else 0}%;background:#ffb38a"></i></div>'
        f'<small>{esc(", ".join(f"{m} {n}" for m, n in sorted(v["kinds"].items(), key=lambda x: -x[1])[:3]))}</small></div></li>'
        for k, v in staff if v["items"]) or '<li class="empty">기록이 아직 없습니다</li>'

    notes = store.list_notifications(6)
    note_html = "".join(
        f'<li><span class="ic {"warn" if n["level"] in ("warn", "error") else "ok"}">'
        f'{ICONS["warn"] if n["level"] in ("warn", "error") else ICONS["ok"]}</span>'
        f'<div><b>{esc(n["title"])}</b><small>{esc((n["body"] or "")[:90])}</small></div>'
        f'<span class="tm">{esc((n["created_at"] or "")[5:16])}</span></li>' for n in notes) or '<li class="empty">알림이 없습니다</li>'

    auto = s.get("pawnit_auto")
    nxt = f'매일 {int(s.get("pawnit_hour") or 10)}:00 자동 실행' if auto else "자동 실행은 컴퓨터에서만" if phone.ON else "자동 실행 꺼짐"
    rsites = ", ".join(s.get("pawnit_receipt_sites") or []) or "전체"
    rec = f"Receipt 자동 ({esc(rsites)})" if s.get("pawnit_receipt") else "Receipt는 직접"
    last = f'마지막 실행 {esc((prun or {}).get("started_at") or "-")[5:16]}' if prun else "아직 실행 기록 없음"

    body = f"""
    <div class="hello"><div><h1>{hello} 👋</h1><p>{now.strftime('%Y년 %m월 %d일')} · {esc(', '.join(sites) or '전체 지점')} 기준</p></div>
      <div class="row"><a class="btn sec" href="/usage?new=1">🔍 사용량 조회</a><a class="btn" href="/pawnit">📦 포닛 입고 열기</a></div></div>
    <div class="tiles">
      <a class="tile lav" href="/pawnit?f=pending"><span>포닛 확인 필요</span><b>{p_check}</b><small>{last}</small></a>
      <a class="tile mint" href="/pawnit"><span>오늘 자동 처리</span><b>{rec_today}</b><small>최근 실행 기준 자동 {p_auto}건</small></a>
      <a class="tile peach" href="/usage"><span>발주 대상</span><b>{draft}</b><small>{esc(run['date_from'] + ' ~ ' + run['date_to']) if run else '조회 기록 없음'}</small></a>
      <a class="tile pink" href="/oos"><span>품절 대기</span><b>{len(oos)}</b><small>공급업체 재고 들어오면 다시 발주</small></a>
    </div>
    <div class="dgrid">
      <div>
        <div class="card chart"><div class="row" style="justify-content:space-between;margin-bottom:6px"><h3 style="margin:0">포닛 입고 처리 · 최근 14일</h3>
          <div class="legend"><span><i style="background:#5b5bf0"></i>자동 처리</span><span><i style="background:#ffb38a"></i>확인 필요</span></div></div>
          {_bar_chart(days)}{'' if any(d or p for _, d, p in days) else '<p class="empty" style="margin:-120px 0 90px">매일 자동 실행이 돌면 여기에 쌓입니다</p>'}</div>
        <div class="card"><h3>최근 알림</h3><ul class="list">{note_html}</ul>
          <div style="text-align:right"><a class="btn ghost sm" href="/notifications">모든 알림 →</a></div></div>
      </div>
      <div>
        <div class="card"><h3>자동 입고 상태</h3>
          <ul class="list">
            <li><span class="ic {'ok' if auto else 'warn'}">{ICONS['runs']}</span><div><b>{nxt}</b><small>{last}</small></div></li>
            <li><span class="ic {'ok' if s.get('pawnit_receipt') else 'warn'}">{ICONS['pawnit']}</span><div><b>{rec}</b><small>확실한 항목만 · 홀드 기다리지 않음</small></div></li>
          </ul><a class="btn sec sm" href="/settings#pawnit">설정 바꾸기</a></div>
        <div class="card"><h3>직원 설명 완성도 · 30일</h3>
          <div class="ring">{_ring(pct)}<div><b style="font-size:15px">{tot - miss} / {tot}건</b><br><small>모델·용량·색상·등급·배터리가<br>빠짐없이 적힌 비율</small></div></div>
          <ul class="list" style="margin-top:8px">{staff_html}</ul></div>
      </div>
    </div>"""
    return page("홈", body, "dash")


def page(title, body, active="", flash=None, flash_err=False):
    s = store.load_settings()
    mode = '<span class="badge">데모 모드</span>' if s.get("demo_mode") else ""
    up = updater.cached()
    if up and up.get("newer"):
        mode += f'<a class="upd" href="/settings#update">⬆ 새 버전 {esc(up["latest"])}</a>'
    unread = store.unread_notifications()
    mode += (f'<a class="bell{" on" if unread else ""}" href="/notifications" title="알림">{ICONS["notif"]}'
             f'{f"<b>{len(unread)}</b>" if unread else ""}</a>')
    quit_btn = (f'<form method="post" action="/quit" style="margin:0" '
                f'onsubmit="return confirm(\'앱을 종료할까요? (자동 실행도 멈춥니다)\')">{csrf_field()}'
                f'<button class="quit sm">⏻ 종료</button></form>')
    nav = "".join(
        f'<a href="{h}" class="{"on" if active == k else ""}">{ICONS[k]}<span>{t}</span>'
        f'{f"<i>{len(unread)}</i>" if k == "notif" and unread else ""}</a>'
        for k, h, t in NAV)
    fl = f'<div class="flash {"err" if flash_err else "ok"}">{esc(flash)}</div>' if flash else ""
    if unread and active != "notif":
        n = unread[0]
        more = f" 외 {len(unread) - 1}건" if len(unread) > 1 else ""
        fl += (f'<div id="nbar">🔔 <b>{esc(n["title"])}</b> {esc(n["body"])}{more}'
               f'<a class="btn sm" href="{esc(n["link"] or "/notifications")}">보기</a>'
               f'<a class="btn ghost sm" href="/notifications">모든 알림</a></div>')
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} · Phone Exchange</title><link rel="icon" href="/icon.png?v={VERSION}"><style>{CSS}</style></head><body>
<aside class="side"><a class="brand" href="/"><img src="/icon.png?v={VERSION}" alt=""><span>Phone Exchange<small>Stock · Pawnit</small></span></a>
<nav>{nav}</nav><div class="sidefoot"><span class="ver">v{VERSION}</span>{quit_btn}</div></aside>
<div class="shell"><div class="topbar"><h2>{esc(title)}</h2><div class="hright">{mode}</div></div>
<main><div id="ubar" hidden>⬆ <b></b><button type="button" class="sm" onclick="installUpdate()">지금 업데이트</button><a class="btn sm" target="_blank">설치 파일 받기 ↗</a>
<button type="button" class="sec sm" onclick="laterUpdate()">나중에</button></div>{fl}{body}</main></div>
<div id="loading"><div class="box"><div class="spin"></div><b id="loading-msg">처리 중입니다…</b>
<small>창을 닫지 말고 잠시 기다려 주세요.</small></div></div><div id="toast"></div>
<script>
// 안드로이드 앱 화면에서는 복사를 앱이 대신 한다
if(window.Phone&&Phone.copy)Object.defineProperty(navigator,'clipboard',{{value:{{writeText:async t=>Phone.copy(String(t))}},configurable:true}});
{{const on=document.querySelector('aside nav a.on');if(on&&innerWidth<=760)on.parentNode.scrollLeft=on.offsetLeft-innerWidth/2+30;}}
if(innerWidth<=760)document.querySelectorAll('main table').forEach(t=>{{const h=[...t.querySelectorAll('thead th')].map(x=>x.textContent.trim());if(h.length<5)return;
  t.classList.add('stack');t.querySelectorAll('tbody tr').forEach(r=>[...r.cells].forEach((c,i)=>{{if(c.colSpan>1)c.classList.add('wide');else if(i&&h[i]&&c.textContent.trim())c.dataset.t=h[i];}}));}});
document.querySelectorAll('form[data-loading]').forEach(f=>f.addEventListener('submit',e=>{{
  const b=e.submitter; const msg=(b&&b.dataset.loading)||f.dataset.loading;
  document.getElementById('loading-msg').textContent=msg; document.getElementById('loading').style.display='flex';
}}));
function showLoading(m){{document.getElementById('loading-msg').textContent=m||'불러오는 중…';document.getElementById('loading').style.display='flex';}}
document.addEventListener('click',e=>{{const a=e.target.closest('a[data-loading]');
  if(a&&!e.metaKey&&!e.ctrlKey&&a.target!=='_blank') showLoading(a.dataset.loading);}});
window.addEventListener('pageshow',()=>{{document.getElementById('loading').style.display='none';}});
function toast(m,err){{const t=document.getElementById('toast');t.textContent=m;t.className=err?'err':'';t.style.display='block';
  clearTimeout(window._tt);window._tt=setTimeout(()=>t.style.display='none',3500);}}
    async function installUpdate(){{
      document.getElementById('loading-msg').textContent='업데이트를 설치하는 중입니다…';
      document.getElementById('loading').style.display='flex';
      const r=await fetch('/update/install',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}"}})}}); const j=await r.json();
      if (!r.ok) {{ document.getElementById('loading').style.display='none'; toast(j.error,true); return; }}
      document.getElementById('loading-msg').textContent=j.message;
      const want=j.version; const t0=Date.now();
      const poll=async()=>{{ try {{ const h=await (await fetch('/health',{{cache:'no-store'}})).json(); if (h.version===want) {{ location.href='/settings?msg='+encodeURIComponent('v'+want+' 으로 업데이트했습니다.'); return; }} }} catch(e){{}}
        if (Date.now()-t0>60000) {{ document.getElementById('loading-msg').textContent='다시 시작이 늦어지고 있습니다. 앱을 직접 다시 열어 주세요.'; return; }} setTimeout(poll,1000); }};
      setTimeout(poll,2500);
    }}
    // 새 버전 안내: 창을 열 때와 30분마다. '나중에'를 누르면 이 창에서는 같은 버전을 다시 알리지 않는다.
    async function askUpdate(){{try{{
      const r=await fetch('/update/notice',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}"}})}}); if(!r.ok)return; const j=await r.json(), u=document.getElementById('ubar');
      if(!j.latest||sessionStorage.getItem('later')===j.latest){{u.hidden=true;return;}}
      u.dataset.v=j.latest; u.querySelector('b').textContent='새 버전 v'+j.latest+'이 있습니다 (지금 v'+j.current+')';
      u.querySelector('button').hidden=!j.can_update; const a=u.querySelector('a'); a.hidden=j.can_update; a.href=j.page; u.hidden=false; }}catch(e){{}}}}
    function laterUpdate(){{const u=document.getElementById('ubar');sessionStorage.setItem('later',u.dataset.v);u.hidden=true;}}
    askUpdate();setInterval(askUpdate,1800000);
</script></body></html>"""


def csrf_field():
    return f'<input type="hidden" name="csrf" value="{CSRF}">'


def _shops_safe(s):
    try:
        return engine.get_shops(engine.make_gateway(s)), ""
    except Exception as e:
        return [], str(e)


# ----------------------------------------------------------------------
# 화면
# ----------------------------------------------------------------------
def query_form(s, shops, run=None):
    today = date.today()
    sel = {int(x) for x in s.get("shop_ids") or []}
    if run:
        d_from = run["date_from"]
    else:
        lasts = [store.last_ordered_to(sh["id"]) for sh in shops if not sel or sh["id"] in sel]
        lasts = [x for x in lasts if x]
        d_from = ((date.fromisoformat(min(lasts)) + timedelta(days=1)).isoformat() if lasts
                  else (today - timedelta(days=7)).isoformat())
    end = s.get("default_end", "yesterday")
    boxes = "".join(
        f'<label><input type="checkbox" name="shop" value="{sh["id"]}" {"checked" if not sel or sh["id"] in sel else ""}> '
        f'{esc(sh["name"])}</label>'
        f'<small style="margin-right:14px">{"마지막 발주: ~" + esc(store.last_ordered_to(sh["id"])) if store.last_ordered_to(sh["id"]) else ""}</small>'
        for sh in shops)
    return f"""<div class="card"><form method="post" action="/lookup" data-loading="사용량을 조회하는 중입니다… (보통 5~30초)">{csrf_field()}
      <div class="row"><b>기간</b>
        <input type="date" name="date_from" value="{d_from}" max="{today.isoformat()}"> 부터
        <label><input type="radio" name="end" value="yesterday" {'checked' if end == 'yesterday' else ''}> 어제({(today - timedelta(days=1)).isoformat()})</label>
        <label><input type="radio" name="end" value="today" {'checked' if end == 'today' else ''}> 오늘({today.isoformat()})</label> 까지</div>
      <div class="row" style="margin-top:10px"><b>매장</b> {boxes or '<small>매장을 불러오지 못했습니다 — 설정을 확인하세요.</small>'}</div>
      <div class="row" style="margin-top:14px"><button class="lg">🔍 사용량 조회</button>
        <small>Odoo에서 읽기만 합니다. 판매(매장·온라인) + 수리 사용 − 반품 = 사용량 → 그만큼 발주</small></div>
    </form></div>"""


def view_home(q):
    s = store.load_settings()
    shops, err = _shops_safe(s)
    # 탭을 옮겼다 와도 마지막 조회 결과가 보이도록: run 번호가 없으면 가장 최근 조회를 연다
    run = store.get_run(int(q["run"])) if q.get("run") else (None if q.get("new") else store.get_run())
    flash, flash_err = q.get("msg"), q.get("err") == "1"
    if err and not flash:
        flash, flash_err = f"Odoo 연결 오류: {err}", True
    body = query_form(s, shops, run)
    if not run:
        return page("사용량·발주", body, "home", flash, flash_err)

    lines = store.get_lines(run["id"])
    vendors = []
    if any(l["state"] in ("draft", "no_vendor", "excluded") for l in lines):
        try:
            vendors = [{"id": v["partner_id"], "name": v["name"]} for v in engine.vendor_choices()]
        except Exception:
            vendors = []
    show_all = q.get("all") == "1"
    hidden = ("skipped", "excluded")
    visible = lines if show_all else [l for l in lines if l["state"] not in hidden]
    cnt = lambda st: sum(1 for l in lines if l["state"] == st)  # noqa: E731

    def vendor_select(l):
        if not vendors or l["state"] not in ("draft", "no_vendor", "excluded"):
            return ""
        cur = None if l["state"] == "excluded" else l["vendor_id"]
        opts = ['<option value="">공급업체 선택…</option>'] if not cur and l["state"] != "excluded" else []
        opts += [f'<option value="{v["id"]}" {"selected" if v["id"] == cur else ""}>{esc(v["name"])}</option>'
                 for v in vendors]
        opts.append(f'<option value="x" {"selected" if l["state"] == "excluded" else ""}>🚫 제외 (앞으로 발주 안 함)</option>')
        if l["pref"]:
            opts.append('<option value="clear">↺ 지정 해제 (Odoo 기본값으로)</option>')
        return (f'<select class="vsel" data-product="{l["product_id"]}" data-line="{l["id"]}">'
                + "".join(opts) + "</select>")

    oos_idx = store.open_oos_index()
    oos_by_line = {r["line_id"]: r["id"] for r in store.list_oos()}
    rows, cur_shop, cur_vendor, gid = [], None, None, 0
    for l in visible:
        sid = l["shop_id"]
        if l["shop_name"] != cur_shop:
            cur_shop, cur_vendor = l["shop_name"], None
            n = sum(1 for x in visible if x["shop_id"] == sid and x["state"] == "draft")
            total = sum(x["qty_to_order"] for x in visible if x["shop_id"] == sid and x["state"] == "draft")
            nov = sum(1 for x in visible if x["shop_id"] == sid and x["state"] == "no_vendor")
            rows.append(f'<tr class="shop" data-shop="{sid}"><td colspan="7"><span class="caret">▼</span> {esc(cur_shop)} '
                        f'<small>· 발주 대상 <span class="tot" data-shop="{sid}">{n}개 품목, {fmt(total)}개</span>'
                        f'{f" · 공급업체 없음 {nov}" if nov else ""}</small>'
                        f'<label class="shopsel" onclick="event.stopPropagation()"><input type="checkbox" class="shopall" data-shop="{sid}" checked> 이 매장 전체 선택 '
                        f'(<span class="selcnt" data-shop="{sid}">{n}개 품목, {fmt(total)}개</span> 선택됨)</label></td></tr>')
        vkey = l["vendor_name"] if l["state"] not in ("no_vendor", "excluded", "skipped") else ""
        if vkey != cur_vendor:
            cur_vendor = vkey
            gid += 1
            cnt_g = sum(1 for x in visible if x["shop_id"] == sid and
                        (x["vendor_name"] if x["state"] not in ("no_vendor", "excluded", "skipped") else "") == vkey)
            cart = (f' <a class="btn sec sm" style="margin-left:12px" onclick="event.stopPropagation()" href="/cart?run={run["id"]}&vendor={l["vendor_id"]}&shop={sid}">🛒 장바구니용</a>'
                    if vkey else "")
            rows.append(f'<tr class="grp" data-shop="{sid}" data-grp="{gid}"><td colspan="7"><span class="caret">▼</span> '
                        f'{esc(vkey or "공급업체 미지정 · 제외 · 발주 불필요")} <small>({cnt_g})</small>{cart}</td></tr>')
        st, cls = STATE_LABEL[l["state"]]
        selectable = l["state"] in ("draft", "no_vendor", "excluded")
        chk = (f'<input type="checkbox" name="line" value="{l["id"]}" data-shop="{sid}" {"checked" if l["state"] == "draft" else ""} '
               f'{"" if l["state"] == "draft" else "disabled"}>') if selectable else ""
        qty = (f'<input type="number" min="0" step="any" name="qty_{l["id"]}" value="{fmt(l["qty_to_order"], 3)}">'
               if selectable else fmt(l["qty_to_order"]))
        pack = ""
        if l["purchase_factor"] and l["purchase_factor"] != 1 and l["qty_to_order"]:
            pack = f'<br><small>= {fmt(l["qty_to_order"] / l["purchase_factor"])} {esc(l["purchase_uom_name"])}</small>'
        po = f'<a href="{esc(l["po_url"])}" target="_blank">{esc(l["po_name"])}</a>' if l["po_url"] else esc(l["po_name"])
        saved = ' <span class="tag s-saved" title="직접 지정한 값이 저장되어 있습니다">저장된 지정</span>' if l["pref"] else ""
        if l["state"] == "draft" and not l["pref"] and not l["odoo_vendor_id"] and l["base_uom_id"]:      # 단위가 없으면 예전 버전의 조회
            saved = ' <span class="tag s-auto s-muted" title="Odoo에 공급업체가 없어 상품코드 모양으로 정했습니다">코드로 지정</span>'
        wait = ""
        if l["state"] != "oos" and (sid, l["product_id"]) in oos_idx and l["id"] not in oos_by_line:
            wait = f' <span class="tag s-wait" title="이전에 품절로 주문 못 한 수량이 품절 목록에 있습니다">품절 대기 {fmt(oos_idx[(sid, l["product_id"])])}개</span>'
        if l["id"] in oos_by_line:
            oosbtn = f'<button type="button" class="mini undo" data-oos="{oos_by_line[l["id"]]}" data-line="{l["id"]}">↺ 품절 취소</button>'
        elif l["state"] in ("draft", "ordered", "no_vendor"):
            oosbtn = f'<button type="button" class="mini" data-line="{l["id"]}" data-qty="{fmt(l["qty_to_order"], 3)}" title="공급업체에 재고가 없을 때 — 품절 목록에 저장하고 이번 발주에서 뺍니다">⚠ 품절</button>'
        else:
            oosbtn = ""
        vcell = vendor_select(l) or esc(l["vendor_name"])
        code, name = "", l["product_name"] or ""
        if name.startswith("[") and "]" in name:
            code, name = name[1:name.index("]")], name[name.index("]") + 1:].strip()
        used = [f"판매 {fmt(l['sold_qty'])}" if l["sold_qty"] else "", f"수리 {fmt(l['repair_qty'])}" if l["repair_qty"] else "",
                f"반품 {fmt(l['return_qty'])}" if l["return_qty"] else ""]
        stock = (f'<span class="{"neg" if (l["shop_stock"] or 0) < 0 else ""}">{fmt(l["shop_stock"])}</span>'
                 if l["shop_stock"] is not None else '<small title="재고관리 안 하는 품목">—</small>')
        rows.append(f"""<tr id="row-{l['id']}" class="item {'off' if l['state'] in hidden else ''}" data-shop="{sid}" data-grp="{gid}"><td class="c">{chk}</td>
          <td class="l name"><div class="nm"><span class="dot t-{l['reorder_type']}">{TYPE_LABEL.get(l['reorder_type'], '')}</span>
            <span class="pn" title="{esc(l['product_name'])}">{esc(name)}{f' <code>{esc(code)}</code>' if code else ''}</span></div>{wait}</td>
          <td><b>{fmt(l['used_qty'])}</b><br><small>{' · '.join(x for x in used if x)}</small></td>
          <td>{stock}</td>
          <td class="qty">{qty}<small>{esc(l['uom_name'])}</small>{pack}</td>
          <td class="l">{vcell}</td>
          <td class="l stc"><span class="tag st {cls}">{st}</span>{saved} {oosbtn}<br>{po}<small class="nt">{esc(l['note'])}</small></td></tr>""")
    table = "".join(rows) or '<tr><td colspan="7" class="l">이 기간에 사용한 수리부품·악세사리가 없습니다.</td></tr>'
    errbox = f'<div class="flash err">이 조회는 실패했습니다: {esc(run["error"])}</div>' if run["error"] else ""
    toggle = (f'<span class="seg"><a href="/usage?run={run["id"]}" class="{"" if show_all else "on"}">발주 대상만</a>'
              f'<a href="/usage?run={run["id"]}&all=1" class="{"on" if show_all else ""}">전체 {len(lines)}개 (제외·사용량 0 포함)</a></span>')
    drafts = [l for l in visible if l["state"] == "draft"]
    summed = f'{len(drafts)}개 품목, {fmt(sum(l["qty_to_order"] for l in drafts))}개'
    grand = (f'<div class="row" id="grand" style="margin-top:14px;font-size:15px"><b>전체 합계</b>'
             f'<span>선택됨 <b class="selcnt">{summed}</b></span><small>발주 대상 <span class="tot">{summed}</span></small></div>' if visible else "")
    vbar = {}
    for l in lines:
        if l["state"] in ("draft", "ordered") and l["vendor_id"]:
            vbar.setdefault((l["vendor_id"], l["vendor_name"]), 0)
            vbar[(l["vendor_id"], l["vendor_name"])] += 1
    carts = " ".join(f'<a class="btn sec sm" href="/cart?run={run["id"]}&vendor={vid}">🛒 {esc(vn)} <small>{n}</small></a>'
                     for (vid, vn), n in sorted(vbar.items(), key=lambda x: -x[1])[:12])
    body += f"""{errbox}
    <div class="kpis"><div class="kpi"><span>조회 기간</span><b style="font-size:16px">{esc(run['date_from'])} ~ {esc(run['date_to'])}</b>
      <small>{esc(run['shop_names'])}</small></div>
      <div class="kpi"><span>사용한 품목</span><b>{len(lines)}</b></div>
      <div class="kpi"><span>발주 대상</span><b id="k-draft">{cnt('draft')}</b></div>
      <div class="kpi"><span>공급업체 없음</span><b id="k-nov">{cnt('no_vendor')}</b></div>
      <div class="kpi"><span>제외</span><b id="k-exc">{cnt('excluded')}</b></div>
      <div class="kpi"><span>이미 발주됨</span><b>{cnt('already') + cnt('ordered')}</b></div></div>
    {f'<div class="card"><b>공급업체별 장바구니</b> <small>전체 매장 합산 · 발주 대상과 발주된 품목</small><div class="row" style="margin-top:10px">{carts}</div></div>' if carts else ''}
    <div class="card"><div class="row" style="justify-content:space-between;margin-bottom:12px">
      <small>조회 {esc(run['started_at'])} · {'데모' if run['demo'] else 'Odoo'} ·
        공급업체를 고르거나 '제외'하면 바로 저장되고, 다음 조회부터 같은 품목에 자동 적용됩니다.</small>
      <div class="toolbar"><button type="button" class="sec sm" onclick="foldAll(false)">▾ 모두 펼치기</button>
        <button type="button" class="sec sm" onclick="foldAll(true)">▸ 모두 접기</button>{toggle}</div></div>
    <form method="post" action="/order" class="wrap" data-loading="Odoo에 발주(RFQ)를 만드는 중입니다…">{csrf_field()}<input type="hidden" name="run" value="{run['id']}">
    <table class="rt"><colgroup><col style="width:34px"><col><col style="width:120px"><col style="width:70px">
      <col style="width:120px"><col style="width:190px"><col style="width:170px"></colgroup>
      <thead><tr><th class="c"></th><th class="l">품목</th><th>사용량</th><th>현재고</th><th>발주수량</th><th class="l">공급업체</th><th class="l">상태</th></tr></thead>
      <tbody>{table}</tbody></table>
    {grand}<div class="row" style="margin-top:14px"><button class="lg">{'📦 선택 항목 발주 + 바로 입고' if store.load_settings().get('auto_receive') else '📝 선택 항목 Odoo 발주(RFQ) 생성'}</button>
      <small>{'매장 × 공급업체별로 발주를 만들어 바로 확정하고, 주문 수량 그대로 각 매장 창고에 입고까지 처리합니다 (설정에서 끌 수 있음).' if store.load_settings().get('auto_receive') else '매장 × 공급업체별로 견적요청 초안이 만들어지고, 각 매장 창고로 입고되도록 설정됩니다.'}
      접힌 매장도 체크된 품목은 함께 발주됩니다 (위 '전체 합계'의 선택됨 확인).</small></div></form></div>
    <script>
    const RUN={run['id']}, CSRF="{CSRF}";
    const LABEL={json.dumps({k: v for k, v in STATE_LABEL.items()}, ensure_ascii=False)};
    document.querySelectorAll('select.vsel').forEach(sel=>{{
      sel.dataset.prev = sel.value;
      sel.addEventListener('change', async ()=>{{
        const v = sel.value; if (v===''){{ return; }}
        const body = new URLSearchParams({{csrf:CSRF, run:RUN, product:sel.dataset.product, vendor:v}});
        sel.disabled = true;
        try {{
          const r = await fetch('/assign', {{method:'POST', body}});
          const j = await r.json();
          if (!r.ok) throw new Error(j.error||'저장 실패');
          j.lines.forEach(applyLine);
          toast(j.message);
        }} catch(e) {{ sel.value = sel.dataset.prev; toast(e.message, true); }}
        sel.disabled = false;
      }});
    }});
    // ---- 접기/펼치기 (조회마다 기억) ----
    const FKEY='fold-'+RUN; let F={{}};
    try {{ F=JSON.parse(localStorage.getItem(FKEY)||'null'); }} catch(e) {{}}
    if (!F) {{ F={{}}; const shops=document.querySelectorAll('tr.shop'); if (shops.length>1) shops.forEach(t=>F['s'+t.dataset.shop]=1); }}
    function render(){{
      document.querySelectorAll('tr.shop').forEach(t=>t.classList.toggle('closed', !!F['s'+t.dataset.shop]));
      document.querySelectorAll('tr.grp').forEach(t=>{{ t.style.display=F['s'+t.dataset.shop]?'none':''; t.classList.toggle('closed', !!F['g'+t.dataset.grp]); }});
      document.querySelectorAll('tr.item').forEach(t=>{{ t.style.display=(F['s'+t.dataset.shop]||F['g'+t.dataset.grp])?'none':''; }});
      localStorage.setItem(FKEY, JSON.stringify(F));
    }}
    document.querySelectorAll('tr.shop').forEach(t=>t.addEventListener('click',()=>{{ const k='s'+t.dataset.shop; F[k]=F[k]?0:1; render(); }}));
    document.querySelectorAll('tr.grp').forEach(t=>t.addEventListener('click',()=>{{ const k='g'+t.dataset.grp; F[k]=F[k]?0:1; render(); }}));
    function foldAll(close){{ document.querySelectorAll('tr.shop').forEach(t=>F['s'+t.dataset.shop]=close?1:0); document.querySelectorAll('tr.grp').forEach(t=>F['g'+t.dataset.grp]=0); render(); }}
    function selCount(){{
      // 발주 대상(.tot)은 체크할 수 있는 품목, 선택됨(.selcnt)은 체크한 품목. data-shop이 없으면 전체 매장
      document.querySelectorAll('.selcnt,.tot').forEach(c=>{{
        const on=[...document.querySelectorAll('input[name=line]')].filter(x=>!x.disabled && (!c.dataset.shop||x.dataset.shop===c.dataset.shop) && (x.checked||c.classList.contains('tot')));
        const sum=on.reduce((a,x)=>a+(parseFloat(document.getElementsByName('qty_'+x.value)[0].value)||0),0);
        c.textContent=on.length+'개 품목, '+(Math.round(sum*1000)/1000).toLocaleString()+'개'; }});
    }}
    document.querySelectorAll('.shopall').forEach(cb=>cb.addEventListener('change',()=>{{
      document.querySelectorAll('input[name=line][data-shop="'+cb.dataset.shop+'"]').forEach(x=>{{ if(!x.disabled) x.checked=cb.checked; }}); selCount();
    }}));
    document.addEventListener('change', e=>{{ if (e.target.name==='line') selCount(); }});
    document.addEventListener('input', e=>{{ if ((e.target.name||'').startsWith('qty_')) selCount(); }});
    render(); selCount();

    // ---- 품절 ----
    document.addEventListener('click', async e=>{{
      const b=e.target.closest('button.mini'); if(!b) return;
      let body;
      if (b.dataset.oos) {{
        body=new URLSearchParams({{csrf:CSRF, oos:b.dataset.oos}});
        var url='/oos/undo';
      }} else {{
        const q=prompt('품절 목록에 넣을 수량 (기본 단위)', b.dataset.qty); if(q===null) return;
        body=new URLSearchParams({{csrf:CSRF, line:b.dataset.line, qty:q}}); var url='/oos/add';
      }}
      b.disabled=true;
      try {{
        const r=await fetch(url,{{method:'POST',body}}); const j=await r.json();
        if(!r.ok) throw new Error(j.error||'실패');
        const tr=document.getElementById('row-'+b.dataset.line);
        if (j.line) {{
          const [txt,cls]=LABEL[j.line.state]; const tag=tr.querySelector('.st'); tag.textContent=txt; tag.className='tag st '+cls;
          const cb=tr.querySelector('input[name=line]'); if(cb){{ cb.checked=j.line.state==='draft'; cb.disabled=j.line.state!=='draft'; }}
          tr.querySelector('.nt').textContent=j.line.note||'';
        }}
        if (j.oos_id) {{ b.dataset.oos=j.oos_id; b.textContent='↺ 품절 취소'; b.classList.add('undo'); }}
        else {{ delete b.dataset.oos; b.textContent='⚠ 품절'; b.classList.remove('undo'); }}
        selCount(); toast(j.message);
      }} catch(err) {{ toast(err.message,true); }}
      b.disabled=false;
    }});
    function applyLine(l){{
      const tr = document.getElementById('row-'+l.id); if (!tr) return;
      const cb = tr.querySelector('input[type=checkbox]'), q = tr.querySelector('input[type=number]');
      const sel = tr.querySelector('select.vsel'), tag = tr.querySelector('.st');
      const [txt, cls] = LABEL[l.state];
      tag.textContent = txt; tag.className = 'tag st ' + cls;
      if (cb) {{ cb.disabled = l.state!=='draft'; cb.checked = l.state==='draft'; }}
      if (q) q.value = l.qty_to_order;
      selCount();
      tr.classList.toggle('off', l.state==='excluded');
      if (sel) {{
        sel.value = l.state==='excluded' ? 'x' : (l.vendor_id||'');
        const ph = sel.querySelector('option[value=""]'); if (ph && sel.value) ph.remove();
        if (!sel.querySelector('option[value=clear]') && l.pref) sel.insertAdjacentHTML('beforeend','<option value="clear">↺ 지정 해제 (Odoo 기본값으로)</option>');
        if (!l.pref) {{ const c = sel.querySelector('option[value=clear]'); if (c) c.remove(); if (!l.vendor_id && l.state!=='excluded' && !sel.querySelector('option[value=""]')) sel.insertAdjacentHTML('afterbegin','<option value="">공급업체 선택…</option>'); sel.value = l.vendor_id||''; }}
        sel.dataset.prev = sel.value;
      }}
      const au = tr.querySelector('.s-auto'); if (au) au.remove();
      let sv = tr.querySelector('.s-saved');
      if (l.pref && !sv) tag.insertAdjacentHTML('afterend',' <span class="tag s-saved">저장된 지정</span>');
      if (!l.pref && sv) sv.remove();
      const n = s => document.querySelectorAll('.st.'+s).length;
      document.getElementById('k-draft').textContent = [...document.querySelectorAll('.st')].filter(t=>t.textContent===LABEL.draft[0]).length;
      document.getElementById('k-nov').textContent = [...document.querySelectorAll('.st')].filter(t=>t.textContent===LABEL.no_vendor[0]).length;
      document.getElementById('k-exc').textContent = [...document.querySelectorAll('.st')].filter(t=>t.textContent===LABEL.excluded[0]).length;
    }}
    </script>"""
    return page("사용량·발주", body, "home", flash, flash_err)


def cart_items(run_id, vendor_id, shop_id=None, oos=False):
    """공급업체 장바구니용 품목 (같은 품목은 매장 합산). 조회 결과의 발주 대상·발주됨, 또는 품절 목록."""
    items = {}
    if oos:
        src = [r for r in store.list_oos() if r["vendor_id"] == vendor_id and (not shop_id or r["shop_id"] == shop_id)]
        for r in src:
            it = items.setdefault(r["product_id"], {
                "product_id": r["product_id"], "sku": r["vendor_sku"] or r["default_code"] or "",
                "name": r["product_name"], "qty": 0.0, "shops": [], "guess": False,
                "unit": r["purchase_uom_name"] or r["uom_name"], "line_ids": [], "oos_ids": []})
            it["qty"] += r["purchase_qty"] or 0
            it["shops"].append(f"{r['shop_name']} {fmt(r['purchase_qty'])}")
            it["oos_ids"].append(r["id"])
        return sorted(items.values(), key=lambda x: x["name"])
    waiting = {r["line_id"] for r in store.list_oos()}
    for l in store.get_lines(run_id):
        if l["vendor_id"] != vendor_id or l["state"] not in ("draft", "ordered") or l["id"] in waiting:
            continue
        if shop_id and l["shop_id"] != shop_id:
            continue
        factor = l["purchase_factor"] or 1.0
        it = items.setdefault(l["product_id"], {
            "product_id": l["product_id"], "sku": l["vendor_sku"] or l["default_code"] or "",
            "name": l["product_name"], "qty": 0.0, "shops": [],
            "guess": not _has_vendor_code(l, vendor_id),
            "unit": l["purchase_uom_name"] if factor != 1 else l["uom_name"], "line_ids": [], "oos_ids": []})
        q = l["qty_to_order"] / factor
        it["qty"] += q
        it["shops"].append(f"{l['shop_name']} {fmt(q)}")
        it["line_ids"].append(l["id"])
    return sorted(items.values(), key=lambda x: x["name"])


def _has_vendor_code(l, vendor_id):
    try:
        return bool(json.loads(l.get("vendor_codes") or "{}").get(str(vendor_id)))
    except ValueError:
        return False


def _search_link(v, it):
    if not v.get("search_url"):
        return ""
    url = (v["search_url"].replace("{sku}", quote(it["sku"] or vendor_sites.clean_name(it["name"])))
           .replace("{name}", quote(vendor_sites.clean_name(it["name"]))))
    return f'<a class="btn sec sm" href="{esc(url)}" target="_blank">🔍 사이트에서 찾기</a>'


def _cart_args(q):
    run_id = int(q.get("run") or 0)
    vendor_id = int(q.get("vendor") or 0)
    shop_id = int(q["shop"]) if q.get("shop") else None
    oos = q.get("oos") == "1"
    return run_id, vendor_id, shop_id, oos


def view_cart(q):
    run_id, vendor_id, shop_id, oos = _cart_args(q)
    run = store.get_run(run_id) if run_id else None
    v = store.get_vendor(vendor_id) or {"name": "", "website": "", "search_url": "", "cart_mode": "list"}
    if not run and not oos:
        return page("장바구니", '<div class="card">조회 결과를 찾을 수 없습니다.</div>', "home")
    items = cart_items(run_id, vendor_id, shop_id, oos)
    if oos:
        src_lines = [r for r in store.list_oos() if r["vendor_id"] == vendor_id]
        name = v["name"] or (src_lines[0]["vendor_name"] if src_lines else "")
        shops = sorted({(r["shop_id"], r["shop_name"]) for r in src_lines}, key=lambda x: x[1])
        base = f"/cart?oos=1&vendor={vendor_id}"
        period = "품절 목록 (재입고 확인용)"
        back = '<a class="btn ghost" href="/oos">← 품절 목록으로</a>'
    else:
        run_lines = store.get_lines(run["id"])
        name = v["name"] or next((l["vendor_name"] for l in run_lines if l["vendor_id"] == vendor_id), "")
        shops = sorted({(l["shop_id"], l["shop_name"]) for l in run_lines
                        if l["vendor_id"] == vendor_id and l["state"] in ("draft", "ordered")}, key=lambda x: x[1])
        base = f"/cart?run={run['id']}&vendor={vendor_id}"
        period = f"조회 {esc(run['date_from'])} ~ {esc(run['date_to'])}"
        back = f'<a class="btn ghost" href="/usage?run={run["id"]}">← 발주 화면으로</a>'
    shop_tabs = '<span class="seg">' + "".join(
        [f'<a href="{base}" class="{"on" if not shop_id else ""}">전체 매장 합산</a>'] +
        [f'<a href="{base}&shop={sid}" class="{"on" if shop_id == sid else ""}">{esc(sn)}</a>' for sid, sn in shops]) + "</span>"
    csv_link = base.replace("/cart?", "/cart.csv?") + (f"&shop={shop_id}" if shop_id else "")
    mode = v["cart_mode"]
    woo = mode == "woo_link" and v.get("website")
    links = store.get_site_products(vendor_id) if woo else {}

    def site_cell(it):
        m = links.get(it["product_id"])
        if not m:
            return '<small>연결 안 됨</small>'
        warn = ""
        if (m.get("score") or 1) < 0.6:
            warn = ' <span class="tag s-warn" title="이름이 완전히 같지 않습니다. 맞는 상품인지 확인하세요">확인 필요</span>'
        if m.get("site_type") not in ("simple", "variation", None):
            warn += ' <span class="tag s-warn" title="옵션(색상 등)을 골라야 하는 상품이라 자동으로 못 담습니다">옵션 선택 필요</span>'
        return f'<a href="{esc(m["site_url"])}" target="_blank">{esc(m["site_name"])}</a>{warn}'

    rows = []
    for it in items:
        extra = ""
        if woo:
            extra = (f'<td class="l">{site_cell(it)}<br><button type="button" class="sec sm" style="margin-top:4px" '
                     f'onclick="relink({it["product_id"]})">↔ 상품 바꾸기</button></td>')
        oosb = ""
        if not oos and it["line_ids"]:
            oosb = (f'<button type="button" class="mini" onclick="toOos(\'{",".join(map(str, it["line_ids"]))}\', this)" '
                    f'title="이 품목(모든 매장)을 품절 목록으로 보냅니다">⚠ 품절</button>')
        rows.append(f"""<tr id="p-{it['product_id']}"><td class="l"><code>{esc(it['sku'])}</code>{' <span class="tag s-warn" title="공급업체 상품코드가 Odoo에 없어 우리 내부코드를 표시합니다">내부코드</span>' if it['guess'] else ''}</td>
        <td class="l">{esc(it['name'])}</td><td><b>{fmt(it['qty'])}</b> <small>{esc(it['unit'])}</small></td>
        <td class="l"><small>{esc(', '.join(it['shops']))}</small></td>{extra}
        <td class="l">{_search_link(v, it)} {oosb}</td></tr>""")
    text = "\n".join(f"{it['sku']}\t{fmt(it['qty'])}" for it in items)

    script = ""
    if mode == "amasty_csv":
        how = f"""<ol><li><a class="btn" href="{csv_link}">⬇ CSV 다운로드</a>
            <a class="btn sec" href="{csv_link}&fmt=xml">⬇ XML 다운로드</a>
            <small>Mobile Mall 템플릿 형식 (sku, qty) — 둘 중 하나만 쓰면 됩니다</small></li>
          <li><a href="https://mobilemall.com.au/fast-order/" target="_blank">Mobile Mall Fast Order 페이지</a>를 열고 (로그인 상태)</li>
          <li><b>Import from file</b>에 받은 파일을 올리고 → <b>Add to Cart</b></li></ol>"""
    elif mode == "crazy_csv":
        nrows = len(_file_rows(items))
        parts = max(1, -(-nrows // CRAZY_MAX_ROWS))
        dl = " ".join(f'<a class="btn{" sec" if i else ""}" href="{csv_link}&part={i + 1}">⬇ CSV 다운로드{f" ({i + 1}/{parts})" if parts > 1 else ""}</a>'
                      for i in range(parts))
        how = f"""<ol><li>{dl} <small>Crazyparts 템플릿 형식 (SKU, UPC, Quantity){' · 500줄이 넘어 파일을 나눴습니다' if parts > 1 else ''}</small></li>
          <li><a href="https://www.crazyparts.com.au/cart" target="_blank">Crazyparts 장바구니 페이지</a>를 열고 (로그인 상태)</li>
          <li><b>Bulk upload</b> → 받은 CSV를 올리면 한 번에 담깁니다.
            <small>코드가 안 맞는 줄은 사이트가 따로 알려줍니다 — 그 품목만 '사이트에서 찾기'로 담으세요.</small></li></ol>"""
    elif woo:
        ready = []
        for it in items:
            m = links.get(it["product_id"])
            if m and m.get("site_type") in ("simple", "variation", None):
                ready.append({"url": vendor_sites.woo_add_url(v["website"], m["site_id"], it["qty"]),
                              "name": it["name"], "qty": fmt(it["qty"])})
        unlinked = sum(1 for it in items if it["product_id"] not in links)
        how = f"""<ol><li>{esc(name)} 사이트에 먼저 로그인 (<a href="{esc(v['website'])}" target="_blank">{esc(v['website'])}</a>)</li>
          <li><button type="button" class="sec" onclick="matchAll()" {'disabled' if not unlinked else ''}>상품 자동 찾기 ({unlinked}개 연결 안 됨)</button>
            <small>이름으로 사이트 상품을 찾아 연결합니다. 한 번 연결하면 기억합니다.</small></li>
          <li><button type="button" class="okb" onclick="startCart()" {'disabled' if not ready else ''}>🛒 자동 담기 시작 ({len(ready)}개)</button>
            <small>새 창에서 품목을 하나씩 장바구니에 담고, 끝나면 장바구니를 엽니다. 결제는 직접 하세요.</small>
            <div id="prog" style="margin-top:8px"></div></li></ol>"""
        script = f"""<script>
        const ADD={json.dumps(ready, ensure_ascii=False)}, CART={json.dumps(vendor_sites._base(v['website']) + '/cart/')};
        let stop=false;
        async function startCart(){{
          const w=window.open('about:blank','vendorcart'); if(!w){{ toast('팝업이 막혔습니다. 이 페이지의 팝업을 허용해 주세요.',true); return; }}
          const p=document.getElementById('prog'); stop=false;
          for(let i=0;i<ADD.length;i++){{
            if(stop) break;
            p.innerHTML='<b>'+(i+1)+' / '+ADD.length+'</b> 담는 중: '+ADD[i].name+' × '+ADD[i].qty+' <button type="button" class="danger sm" onclick="stop=true">■ 멈추기</button>';
            w.location.href=ADD[i].url;
            await new Promise(r=>setTimeout(r,3500));
          }}
          w.location.href=CART;
          p.innerHTML=stop?'멈췄습니다. 장바구니를 확인하세요.':'✅ 다 담았습니다. 열린 창의 장바구니에서 수량을 확인하세요.';
        }}
        async function matchAll(){{
          document.getElementById('loading-msg').textContent='사이트에서 상품을 찾는 중… (품목당 1~2초)';
          document.getElementById('loading').style.display='flex';
          const r=await fetch('/site/match',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}",vendor:{vendor_id},run:{run_id},oos:"{'1' if oos else ''}",shop:"{shop_id or ''}"}})}});
          const j=await r.json(); location.reload();
        }}
        async function relink(pid){{
          const ref=prompt('사이트 상품 페이지 주소(또는 상품 번호)를 붙여넣으세요. 비우면 연결을 지웁니다.'); if(ref===null) return;
          const r=await fetch('/site/map',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}",vendor:{vendor_id},product:pid,ref}})}});
          const j=await r.json(); if(!r.ok){{ toast(j.error,true); return; }} location.reload();
        }}
        </script>"""
    else:
        how = f"""<ol><li>공급업체 사이트에 로그인 {f'(<a href="{esc(v["website"])}" target="_blank">{esc(v["website"])}</a>)' if v.get('website') else ''}</li>
          <li>아래 목록에서 <b>사이트에서 찾기</b>를 눌러 수량만큼 담기</li>
          <li>또는 <b>목록 복사</b>로 SKU·수량을 붙여넣기</li></ol>"""
    script += f"""<script>
    async function toOos(ids, b){{
      if(!confirm('이 품목을 품절 목록으로 보낼까요? (이번 발주 대상에서 빠집니다)')) return;
      b.disabled=true;
      for (const id of ids.split(',')) {{
        const r=await fetch('/oos/add',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}",line:id}})}});
        if(!r.ok){{ const j=await r.json(); toast(j.error,true); b.disabled=false; return; }}
      }}
      b.closest('tr').style.opacity=.4; b.textContent='품절 목록에 저장됨'; toast('품절 목록에 저장했습니다.');
    }}</script>"""
    head = (f'<th class="l">공급업체 SKU</th><th class="l">품목</th><th>수량</th><th class="l">매장별</th>'
            + ('<th class="l">사이트 상품</th>' if woo else '') + '<th></th>')
    body = f"""<div class="card"><h2>🛒 {esc(name)} 장바구니용</h2>
      <div class="toolbar" style="margin:6px 0 12px"><small>{period}</small> {shop_tabs}</div>{how}
      <div class="toolbar" style="margin:14px 0"><button type="button" class="sec" onclick="navigator.clipboard.writeText(document.getElementById('cp').value);toast('복사했습니다 (SKU · 수량)')">📋 목록 복사</button>
        <a class="btn sec" href="{csv_link}">⬇ CSV</a>{back}</div>
      <textarea id="cp" style="display:none">{esc(text)}</textarea>
      <div class="wrap"><table><thead><tr>{head}</tr></thead>
      <tbody>{''.join(rows) or '<tr><td colspan="6" class="l">이 공급업체로 담을 품목이 없습니다.</td></tr>'}</tbody></table></div></div>{script}"""
    return page("장바구니", body, "oos" if oos else "home")


CRAZY_MAX_ROWS = 500   # Crazyparts 템플릿: 파일당 최대 500줄


def _file_rows(items):
    """수량은 정수(0보다 큼), SKU 없는 품목은 뺀다."""
    return [(it["sku"], max(1, int(round(it["qty"])))) for it in items if it["sku"]]


def cart_csv(q, start):
    """공급업체 템플릿 형식대로 파일을 만든다.
    - Crazyparts(crazy_csv): SKU,UPC,Quantity  (500줄씩 나눔: part=1,2,…)
    - Mobile Mall(amasty_csv): sku,qty,option1,option2,option3  또는 fmt=xml 이면 <items><item><sku/><qty/></item></items>
    - 그 밖: sku,qty
    """
    import csv
    import io
    from xml.sax.saxutils import escape as xesc
    run_id, vendor_id, shop_id, oos = _cart_args(q)
    rows = _file_rows(cart_items(run_id, vendor_id, shop_id, oos))
    v = store.get_vendor(vendor_id) or {"name": "vendor", "cart_mode": "list"}
    fname = "".join(ch for ch in v["name"] if ch.isalnum()) or "vendor"
    mode = v.get("cart_mode")
    if mode == "amasty_csv" and q.get("fmt") == "xml":
        body = ('<?xml version="1.0"?>\n<items>\n'
                + "".join(f"    <item>\n        <sku>{xesc(sku)}</sku>\n        <qty>{qty}</qty>\n    </item>\n"
                          for sku, qty in rows) + "</items>\n")
        start("200 OK", [("Content-Type", "application/xml; charset=utf-8"),
                         ("Content-Disposition", f'attachment; filename="{fname}-cart.xml"')])
        return [body.encode("utf-8")]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    if mode == "crazy_csv":
        part = max(1, int(q.get("part") or 1))
        chunk = rows[(part - 1) * CRAZY_MAX_ROWS: part * CRAZY_MAX_ROWS]
        w.writerow(["SKU", "UPC", "Quantity"])
        for sku, qty in chunk:
            w.writerow([sku, "", qty])
        if len(rows) > CRAZY_MAX_ROWS:
            fname += f"-part{part}"
    elif mode == "amasty_csv":
        w.writerow(["sku", "qty", "option1", "option2", "option3"])
        for sku, qty in rows:
            w.writerow([sku, qty, "", "", ""])
    else:
        w.writerow(["sku", "qty"])
        for sku, qty in rows:
            w.writerow([sku, qty])
    start("200 OK", [("Content-Type", "text/csv; charset=utf-8"),
                     ("Content-Disposition", f'attachment; filename="{fname}-cart.csv"')])
    return [buf.getvalue().encode("utf-8")]


OOS_CSS = """<style>
.oosl td.name{white-space:normal;width:60%;min-width:200px;line-height:1.4;overflow-wrap:anywhere}.oosl td.name code{font-size:11.5px;color:#8a8fa8}
.oosl .toolbar{gap:6px;flex-wrap:nowrap}.oosl tbody tr:not(.grp):hover td{background:#fafaff}
@media (max-width:1000px){.oosl .toolbar{flex-wrap:wrap}}
</style>"""
OOS_JS = """<script>
(()=>{const KEY='fold-oos';let F={};try{F=JSON.parse(localStorage.getItem(KEY))||{}}catch(e){}
 const heads=[...document.querySelectorAll('.oosl tr.grp')];
 const render=()=>{heads.forEach(h=>{const shut=!!F[h.dataset.v];h.classList.toggle('closed',shut);
   document.querySelectorAll('.oosl tr[data-of="'+h.dataset.v+'"]').forEach(t=>t.style.display=shut?'none':'');});
   try{localStorage.setItem(KEY,JSON.stringify(F))}catch(e){}};
 heads.forEach(h=>h.addEventListener('click',()=>{F[h.dataset.v]=F[h.dataset.v]?0:1;render();}));
 window.foldOos=shut=>{heads.forEach(h=>F[h.dataset.v]=shut?1:0);render();};render();})();
</script>"""


def view_oos(q):
    """공급업체를 정하지 않은 품목은 숨긴다 (사람이 따로 주문하는 것). ?none=1 이면 그것만 보여 준다."""
    everything, only_none = store.list_oos(), q.get("none") == "1"
    items = [r for r in everything if bool(r["vendor_id"]) != only_none]
    n_none = sum(not r["vendor_id"] for r in everything)
    done = store.list_oos("done")[-50:]
    groups = {}
    for r in items:
        groups.setdefault((r["vendor_id"], r["vendor_name"] or "공급업체 미지정"), []).append(r)
    today = date.today()

    def days(r):
        try:
            return (today - date.fromisoformat(r["created_at"][:10])).days
        except (TypeError, ValueError):
            return ""

    def plain(name):        # 앞의 [코드]는 아래 줄에 따로 보여 준다
        return re.sub(r"^\[[^\]]*\] *", "", name or "")
    blocks = []
    for (vid, vname), rs in sorted(groups.items(), key=lambda x: x[0][1]):
        v = store.get_vendor(vid) or {}
        trs = "".join(f"""<tr data-of="{vid or 0}"><td class="l"><small title="{esc(r['created_at'])}">{esc((r['created_at'] or '')[:10])}<br>{days(r)}일째</small></td>
          <td class="l">{esc(r['shop_name'])}</td>
          <td class="l name">{esc(plain(r['product_name']))}<br><code>{esc(r['vendor_sku'] or r['default_code'])}</code> <small>{esc(r['note'])}</small></td>
          <td><b>{fmt(r['purchase_qty'])}</b> <small>{esc(r['purchase_uom_name'])}</small></td>
          <td class="l">{_search_link(v, {'sku': r['vendor_sku'] or r['default_code'] or '', 'name': r['product_name']})}</td>
          <td class="l"><form method="post" action="/oos/act" class="toolbar">{csrf_field()}<input type="hidden" name="oos" value="{r['id']}">
            <button name="act" value="done" class="okb sm" title="사이트에서 직접 주문했거나 해결됨">✓ 주문 완료</button>
            {'<button name="act" value="back" class="sec sm" title="원래 조회 결과에서 다시 발주 대상으로 돌립니다 (Odoo RFQ 만들 때)">발주 대상으로</button>' if r['note'] == '' or not r['note'].startswith('RFQ') else ''}
            <button name="act" value="delete" class="danger sm" onclick="return confirm('목록에서 지울까요?')">삭제</button></form></td></tr>"""
                      for r in rs)
        cart = f'<a class="btn sec sm" href="/cart?oos=1&vendor={vid}">🛒 장바구니용 (재입고되면 담기)</a>' if vid else ""
        blocks.append(f"""<tr class="grp" data-v="{vid or 0}"><td colspan="6"><span class="caret">▼</span> {esc(vname)} <small>({len(rs)})</small> <span style="margin-left:12px;font-weight:400" onclick="event.stopPropagation()">{cart}</span></td></tr>{trs}""")
    done_rows = "".join(f"""<tr><td class="l"><small>{esc(r['done_at'])}</small></td><td class="l">{esc(r['shop_name'])}</td>
        <td class="l">{esc(r['vendor_name'])}</td><td class="l name">{esc(r['product_name'])}</td><td>{fmt(r['purchase_qty'])}</td>
        <td><form method="post" action="/oos/act">{csrf_field()}<input type="hidden" name="oos" value="{r['id']}">
        <button name="act" value="reopen" class="sec sm">↺ 다시 열기</button></form></td></tr>"""
                        for r in reversed(done))
    other = ('<p class="hint"><a href="/oos">← 품절 목록으로</a></p>' if only_none else
             f'<p class="hint">공급업체를 정하지 않은 {n_none}개는 숨겼습니다. <a href="/oos?none=1">보기</a></p>' if n_none else "")
    fold = ("""<div class="toolbar"><button type="button" class="sec sm" onclick="foldOos(false)">▾ 모두 펼치기</button>
      <button type="button" class="sec sm" onclick="foldOos(true)">▸ 모두 접기</button></div>""" if blocks else "")
    body = f"""{OOS_CSS}<div class="card"><div class="row" style="justify-content:space-between"><h2>{'공급업체를 정하지 않은 품절 품목' if only_none else '품절 목록'}</h2>{fold}</div>
      <p class="hint">공급업체에 재고가 없어 주문하지 못한 품목입니다. 결과 화면이나 장바구니 화면의 <b>품절</b> 버튼으로 저장됩니다.
      재입고되면 공급업체의 '장바구니용'으로 담고 <b>주문 완료</b>를 누르세요. Odoo RFQ로 주문하려면 <b>발주 대상으로</b>를 누른 뒤 원래 조회 화면에서 발주하세요.</p>
      <div class="wrap"><table class="oosl"><thead><tr><th class="l">등록</th><th class="l">매장</th><th class="l">품목</th><th>수량</th><th></th><th class="l"></th></tr></thead>
      <tbody>{''.join(blocks) or '<tr><td colspan="6" class="l">품절 목록이 비어 있습니다.</td></tr>'}</tbody></table></div>{other}</div>
      <details class="card"><summary><b>처리 완료 기록</b> <small>(최근 50건)</small></summary>
      <div class="wrap"><table class="oosl"><tbody>{done_rows or '<tr><td class="l">기록이 없습니다.</td></tr>'}</tbody></table></div></details>{OOS_JS}"""
    return page("품절 목록", body, "oos", q.get("msg"), q.get("err") == "1")


def _icon_bytes():
    import sys
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icon.png"),
              os.path.join(base, "app", "static", "icon.png")):
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read()
    return b""


def update_json(path, form, start):
    def reply(status, data):
        start(status, [("Content-Type", "application/json; charset=utf-8")])
        return [json.dumps(data, ensure_ascii=False).encode("utf-8")]
    try:
        if path == "/update/notice":
            return reply("200 OK", updater.notice())
        if path == "/update/check":
            return reply("200 OK", updater.check(force=True))
        ver = updater.install()
        _shutdown_later(restart=True)
        return reply("200 OK", {"message": f"v{ver} 설치 완료 — 앱을 다시 시작합니다…", "version": ver})
    except Exception as e:
        _log.exception("update failed")
        return reply("400 Bad Request", {"error": str(e)})


def oos_json(path, form, start):
    def reply(status, data):
        start(status, [("Content-Type", "application/json; charset=utf-8")])
        return [json.dumps(data, ensure_ascii=False).encode("utf-8")]
    keep = ("id", "state", "note")
    try:
        if path == "/oos/add":
            line_id = int(form["line"][0])
            l = engine.mark_oos(line_id, form.get("qty", [""])[0])
            o = store.open_oos_by_line(line_id)
            return reply("200 OK", {"message": "품절 목록에 저장했습니다. 이번 발주에서는 빠집니다." if l["state"] == "oos"
                                    else "품절 목록에 저장했습니다. (이미 만든 RFQ는 Odoo에서 직접 수정하세요)",
                                    "line": {k: l.get(k) for k in keep}, "oos_id": o["id"] if o else None})
        if path == "/oos/undo":
            l = engine.undo_oos(int(form["oos"][0]))
            return reply("200 OK", {"message": "품절 목록에서 뺐습니다.", "line": {k: l.get(k) for k in keep} if l else None})
        if path == "/site/match":
            vid = int(form["vendor"][0])
            v = store.get_vendor(vid)
            if not v or not v.get("website"):
                raise ValueError("공급업체 웹사이트가 설정되지 않았습니다.")
            q = {"run": form.get("run", ["0"])[0], "vendor": str(vid), "shop": form.get("shop", [""])[0],
                 "oos": form.get("oos", [""])[0]}
            run_id, vendor_id, shop_id, oos = _cart_args(q)
            have = store.get_site_products(vid)
            found = 0
            for it in cart_items(run_id, vendor_id, shop_id, oos):
                if it["product_id"] in have:
                    continue
                best, _ = vendor_sites.woo_match(v["website"], it["name"], it["sku"])
                if best:
                    store.set_site_product(vid, it["product_id"], best["id"], best["name"], best["url"],
                                           best["type"], best["score"])
                    found += 1
            return reply("200 OK", {"message": f"{found}개 연결했습니다."})
        if path == "/site/map":
            vid, pid = int(form["vendor"][0]), int(form["product"][0])
            ref = form.get("ref", [""])[0].strip()
            if not ref:
                store.delete_site_product(vid, pid)
                return reply("200 OK", {"message": "연결을 지웠습니다."})
            v = store.get_vendor(vid) or {}
            p = vendor_sites.resolve_site_ref(v.get("website", ""), ref)
            if not p:
                raise ValueError("상품을 찾지 못했습니다. 상품 페이지 주소(…/product/…)나 상품 번호를 넣어 주세요.")
            store.set_site_product(vid, pid, p["id"], p["name"], p["url"], p["type"], 1.0)
            return reply("200 OK", {"message": f"연결했습니다: {p['name']}"})
    except Exception as e:
        _log.exception("json action failed")
        return reply("400 Bad Request", {"error": str(e)})
    return None


def view_prefs(q):
    prefs = list(store.get_prefs().values())
    rows = "".join(
        f"""<tr><td class="l">{esc(p['product_name'])}</td>
        <td class="l">{'<span class="tag s-muted">🚫 제외</span>' if p['excluded'] else esc(p['vendor_name'])}</td>
        <td class="l"><small>{esc(p['updated_at'])}</small></td>
        <td><form method="post" action="/prefs/delete" style="display:inline">{csrf_field()}
          <input type="hidden" name="product" value="{p['product_id']}"><button class="sec sm">↺ 지정 해제</button></form></td></tr>"""
        for p in prefs)
    n_exc = sum(1 for p in prefs if p["excluded"])
    return page("품목 지정", f"""<div class="card"><p class="hint">사용량·발주 화면에서 직접 고른 공급업체와 제외 품목입니다.
    모든 매장에 적용되며, Odoo 품목에 등록된 공급업체보다 우선합니다. (공급업체 지정 {len(prefs) - n_exc}개 · 제외 {n_exc}개)</p>
    <p class="hint">둘 다 없는 품목 중 상품코드가 100으로 시작하는 8자리 숫자(예: 10011175)이면 Mobile Mall로 자동 지정합니다.</p>
    <div class="wrap"><table><thead><tr><th class="l">품목</th><th class="l">공급업체 / 제외</th><th class="l">지정 일시</th><th></th></tr></thead>
    <tbody>{rows or '<tr><td colspan="4" class="l">아직 지정한 품목이 없습니다.</td></tr>'}</tbody></table></div></div>""",
                "prefs", q.get("msg"), q.get("err") == "1")


def view_runs(q):
    rows = "".join(
        f"""<tr><td class="l"><a href="/usage?run={r['id']}&all=1">#{r['id']}</a></td><td class="l">{esc(r['started_at'])}</td>
        <td class="l">{esc(r['date_from'])} ~ {esc(r['date_to'])}</td><td class="l">{esc(r['shop_names'])}</td>
        <td class="l">{'자동' if r['trigger'] == 'cron' else '수동'}{' · 데모' if r['demo'] else ''}</td>
        <td>{r['line_count']}</td><td>{r['ordered']}</td>
        <td class="l">{'<span class="tag s-warn">' + esc(r['error'][:80]) + '</span>' if r['error'] else '<span class="tag s-ok">정상</span>'}</td></tr>"""
        for r in store.list_runs())
    return page("조회·발주 이력", f"""<div class="card wrap"><table><thead><tr><th class="l">번호</th><th class="l">조회 일시</th>
    <th class="l">기간</th><th class="l">매장</th><th class="l">방식</th><th>품목</th><th>발주한 품목</th><th class="l">결과</th></tr></thead>
    <tbody>{rows or '<tr><td colspan="8" class="l">이력이 없습니다.</td></tr>'}</tbody></table></div>""", "runs")


def view_settings(q):
    s = store.load_settings()
    cats, shops, err = [], [], ""
    try:
        gw = engine.make_gateway(s)
        cats = gw.get_categories()
        shops = engine.get_shops(gw)
    except Exception as e:
        err = str(e)

    def cat_box(field):
        sel = {int(x) for x in s.get(field) or []}
        if not cats:
            return f'<div class="hint">카테고리를 불러오지 못했습니다. {esc(err)}</div>'
        return f'<input type="hidden" name="cats_shown_{field}" value="1"><div class="cats">' + "".join(
            f'<label><input type="checkbox" name="{field}" value="{c["id"]}" {"checked" if c["id"] in sel else ""}> '
            f'{esc(c["complete_name"])}</label>' for c in cats) + "</div>"

    sel_shops = {int(x) for x in s.get("shop_ids") or []}
    shop_rows = "".join(
        f"""<tr><td><input type="checkbox" name="shop_ids" value="{sh['id']}" {'checked' if not sel_shops or sh['id'] in sel_shops else ''}></td>
        <td class="l"><b>{esc(sh['name'])}</b></td><td class="l">{'<br>'.join(esc(n) + ' (하위 포함)' for n in sh['root_names'])}</td></tr>"""
        for sh in shops)
    shop_box = (f'<input type="hidden" name="shops_shown" value="1"><table style="width:auto"><thead><tr><th></th><th class="l">매장(창고)</th>'
                f'<th class="l">사용량을 집계하는 재고 위치</th></tr></thead><tbody>{shop_rows}</tbody></table>'
                if shops else f'<div class="hint">매장을 불러오지 못했습니다. {esc(err)}</div>')
    key_hint = "저장됨 (바꾸려면 새 키 입력)" if s.get("api_key") else "Odoo → 우측 상단 프로필 → 환경설정 → 계정 보안 → 새 API 키"
    end = s.get("default_end", "yesterday")
    body = f"""<form method="post" action="/settings" data-loading="저장하는 중입니다…">{csrf_field()}
    <div class="card"><h2>1. Odoo 연결</h2>
      <label><input type="checkbox" name="demo_mode" {'checked' if s.get('demo_mode') else ''}> 데모 모드
        <span class="hint">켜져 있으면 샘플 데이터로만 동작하고 Odoo에 접속하지 않습니다.</span></label>
      <label>Odoo 주소</label><input type="url" name="odoo_url" placeholder="https://odoo.phonexchange.com.au" value="{esc(s['odoo_url'])}">
      <label>데이터베이스 이름 <span class="hint">(보통 비워두면 됨. 연결 오류 시 입력)</span></label>
      <input type="text" name="odoo_database" value="{esc(s['odoo_database'])}">
      <label>API 키 <span class="hint">{key_hint} · 최대 3개월마다 갱신 필요</span></label>
      <input type="password" name="api_key" autocomplete="off" placeholder="{'••••••••' if s.get('api_key') else ''}">
      <label>회사 ID <span class="hint">(여러 회사를 쓸 때만)</span></label>
      <input type="text" name="company_id" value="{esc(s.get('company_id') or '')}">
      <div style="margin-top:14px"><button class="sec" formaction="/settings/test" data-loading="Odoo 연결을 확인하는 중입니다…">🔌 저장 후 연결 테스트</button></div>
    </div>
    <div class="card"><h2>2. 매장</h2>
      <p class="hint">기본으로 선택될 매장입니다. 각 매장의 재고 위치(하위 위치 포함)에서 판매·수리로 나간 수량을 그 매장 사용량으로 봅니다.</p>
      {shop_box}
    </div>
    <div class="card"><h2>3. 대상 품목 (제품 카테고리)</h2>
      <p class="hint">선택한 카테고리와 하위 카테고리 품목을 집계합니다 (재고관리 안 하는 소모품 포함).</p>
      <label>수리부품 카테고리</label>{cat_box('repair_categ_ids')}
      <label>악세사리 카테고리</label>{cat_box('accessory_categ_ids')}
    </div>
    <div class="card"><h2>4. 기본값 · 자동 실행</h2>
      <label>기간 끝 기본값</label>
      <div class="row"><label><input type="radio" name="default_end" value="yesterday" {'checked' if end == 'yesterday' else ''}> 어제까지</label>
        <label><input type="radio" name="default_end" value="today" {'checked' if end == 'today' else ''}> 오늘까지</label></div>
      <label><input type="checkbox" name="schedule_enabled" {'checked' if s.get('schedule_enabled') else ''}> 매일 자동 조회</label>
      <div class="row"><span>실행 시각</span><input type="number" min="0" max="23" name="schedule_hour" value="{s['schedule_hour']}" style="width:70px"> 시
        <small>매장마다 '마지막 발주 다음 날 ~ 어제' 사용분을 조회합니다.</small></div>
      <label><input type="checkbox" name="schedule_create_po" {'checked' if s.get('schedule_create_po') else ''}> 자동 조회 시 RFQ(견적요청 초안)까지 생성</label>
      <label><input type="checkbox" name="auto_receive" {'checked' if s.get('auto_receive') else ''}> 발주하면 바로 확정하고 입고까지
        <span class="hint">(주문 수량 그대로 각 매장 창고에 입고 처리. 끄면 아래 설정대로)</span></label>
      <label><input type="checkbox" name="auto_confirm" {'checked' if s.get('auto_confirm') else ''}> 발주서 자동 확정 (입고는 안 함)
        <span class="hint">(끄면 RFQ 초안까지만 만들고 담당자가 확정)</span></label>
      <p class="hint">{"<b>폰에서는 자동 실행을 하지 않습니다.</b> 컴퓨터와 겹치지 않게 직접 누를 때만 처리합니다." if phone.ON else "자동 실행은 이 앱이 켜져 있는 동안만 동작합니다."}</p>
    </div>
    <div class="card" id="pawnit"><h2>5. 포닛 입고</h2>
      <label>처리할 지점 <span class="hint">(선택한 지점만 읽고 처리합니다. 하나도 안 고르면 전체)</span></label>
      {pawnit_sites_box(s)}
      <label><input type="checkbox" name="pawnit_auto" {'checked' if s.get('pawnit_auto') else ''}> 매일 자동 처리</label>
      <div class="row"><span>실행 시각</span><input type="number" min="0" max="23" name="pawnit_hour" value="{s.get('pawnit_hour', 10)}" style="width:70px"> 시
        <small>그 시각에 앱이 꺼져 있었으면, 그날 앱을 켠 뒤 바로 실행합니다.</small></div>
      <label><input type="checkbox" name="pawnit_receipt" {'checked' if s.get('pawnit_receipt') else ''}> 확실한 항목은 Receipt까지 실행
        <span class="hint">(끄면 옵션·SKU 저장까지만. 켜면 홀드 기간과 상관없이 바로 Receipt)</span></label>
      <label>Receipt까지 자동으로 할 지점 <span class="hint">(다른 지점은 옵션·SKU 저장까지만)</span></label>
      {pawnit_sites_box(s, "pawnit_receipt_sites")}
      {autostart_box()}
      <label><input type="checkbox" name="pawnit_os_notify" {'checked' if s.get('pawnit_os_notify', True) else ''}> 컴퓨터 알림도 띄우기</label>
      <label>Receipt 동작 번호 <span class="hint">(Odoo 포닛 목록의 '작업 → Receipt'. 보통 바꿀 필요 없음)</span></label>
      <input type="text" name="pawnit_receipt_action" value="{esc(s.get('pawnit_receipt_action', 1064))}" style="width:120px">
    </div>
    <button>💾 저장</button></form>
    {vendors_section(s, q)}
    {update_section(s)}"""
    return page("설정", body, "settings", q.get("msg"), q.get("err") == "1")


def update_section(s):
    repo = updater.repo_name(s)
    from . import build_info
    return f"""<div class="card" id="update"><h2>7. 앱 정보 · 업데이트</h2>
      <p>현재 버전 <b>v{VERSION}</b> · 데이터 폴더 <code>{esc(store.DATA_DIR)}</code></p>
      <div class="toolbar"><button type="button" class="sec" onclick="checkUpdate()">⟳ 업데이트 확인</button>
        <span id="upd-msg"><small>{'업데이트 저장소: ' + esc(repo) if repo else '업데이트 저장소가 아직 설정되지 않았습니다.'}</small></span></div>
      <div id="upd-box" style="margin-top:12px"></div>
      <form method="post" action="/settings/update" style="margin-top:16px">{csrf_field()}
        <label>GitHub 저장소 <span class="hint">owner/이름 — 비우면 설치 파일에 들어 있는 값({esc(build_info.REPO) or '없음'})</span></label>
        <input type="text" name="update_repo" value="{esc(s.get('update_repo', ''))}" placeholder="{esc(build_info.REPO) or 'my-account/parts-reorder'}">
        <label>GitHub 토큰 <span class="hint">비공개 저장소일 때만 (Contents 읽기 전용 권한). 저장된 값은 다시 보여주지 않습니다.</span></label>
        <input type="password" name="update_token" value="" placeholder="{'저장됨 — 바꿀 때만 입력' if s.get('update_token') else ''}" autocomplete="off">
        <label class="row"><input type="checkbox" name="update_auto_check" {'checked' if s.get('update_auto_check', True) else ''}> 새 버전 자동 확인 (앱 창을 열 때와 12시간마다)</label>
        <div class="toolbar" style="margin-top:10px"><button>💾 업데이트 설정 저장</button></div></form>
    </div>
    <script>
    async function checkUpdate(){{
      const m=document.getElementById('upd-msg'), box=document.getElementById('upd-box'); m.innerHTML='<small>확인 중…</small>';
      const r=await fetch('/update/check',{{method:'POST',body:new URLSearchParams({{csrf:"{CSRF}"}})}}); const j=await r.json();
      if (j.error) {{ m.innerHTML='<small style="color:#b42318">'+j.error+'</small>'; return; }}
      if (!j.newer) {{ m.innerHTML='<small>✅ 최신 버전입니다 (v'+j.current+')</small>'; box.innerHTML=''; return; }}
      m.innerHTML='<b>새 버전 v'+j.latest+'</b> <small>(지금 v'+j.current+')</small> <a class="btn ghost sm" target="_blank" href="'+j.page+'">변경 내용 ↗</a>';
      if (j.can_update) box.innerHTML='<button type="button" class="okb" onclick="installUpdate()">⬇ 지금 업데이트</button> <small>설정과 이력은 그대로 유지됩니다. 몇 초 뒤 자동으로 다시 열립니다.</small>';
      else box.innerHTML='<small>이번 버전은 새 설치 파일이 필요합니다.</small> <a class="btn sm" target="_blank" href="'+j.page+'">설치 파일 받기 ↗</a>';
    }}
    </script>"""


CART_MODES = {"list": "SKU 목록 + 검색 링크", "amasty_csv": "Fast Order CSV 업로드 (Mobile Mall)",
              "crazy_csv": "장바구니 Bulk upload CSV (Crazyparts)",
              "woo_link": "자동 담기 — WooCommerce (Skyline)"}


def vendors_section(s, q):
    try:
        vendors = engine.vendor_choices()
        err = ""
    except Exception as e:
        vendors, err = store.list_vendors(), str(e)
    rows = "".join(f"""<tr><td class="l"><b>{esc(v['name'])}</b></td>
        <td class="l"><input type="url" name="web_{v['partner_id']}" value="{esc(v['website'])}" placeholder="https://" style="width:240px">
          {f'<a class="btn ghost sm" href="{esc(v["website"])}" target="_blank">↗ 열기</a>' if v['website'] else ''}</td>
        <td class="l"><input type="text" name="search_{v['partner_id']}" value="{esc(v['search_url'])}" placeholder="https://…?q={{sku}}" style="width:280px"></td>
        <td class="l"><select name="mode_{v['partner_id']}" style="width:230px">{''.join(f'<option value="{k}" {"selected" if v["cart_mode"] == k else ""}>{t}</option>' for k, t in CART_MODES.items())}</select></td>
        <td><button class="danger sm" name="remove" value="{v['partner_id']}" formaction="/vendors/remove" title="이 앱의 목록에서만 빠집니다">빼기</button></td></tr>"""
                   for v in vendors)
    results = ""
    if q.get("vq"):
        try:
            found = engine.make_gateway(s).search_partners(q["vq"])
        except Exception as e:
            found, results = [], f'<p class="flash err">{esc(e)}</p>'
        have = {v["partner_id"] for v in vendors}
        results += "".join(f"""<div class="row" style="margin:4px 0"><span>{esc(f['name'])}</span>
            {'<small>이미 목록에 있음</small>' if f['id'] in have else f'<form method="post" action="/vendors/add" style="display:inline">{csrf_field()}<input type="hidden" name="partner" value="{f["id"]}"><input type="hidden" name="name" value="{esc(f["name"])}"><button class="sec sm">＋ 추가</button></form>'}</div>"""
                            for f in found) or "<small>검색 결과가 없습니다.</small>"
    return f"""<div class="card" id="vendors"><h2>6. 공급업체</h2>
      <p class="hint">사용량·발주 화면의 공급업체 드롭다운에 나오는 목록입니다. 웹사이트와 검색 링크는 '장바구니용' 화면에서 쓰입니다.
      검색 링크의 <code>{{sku}}</code> 자리에 공급업체 상품코드가 들어갑니다. {esc(err)}</p>
      <form method="post" action="/vendors/save" class="wrap">{csrf_field()}
      <table><thead><tr><th class="l">공급업체</th><th class="l">웹사이트</th><th class="l">상품 검색 링크</th><th class="l">장바구니 방식</th><th></th></tr></thead>
      <tbody>{rows or '<tr><td colspan="5" class="l">공급업체가 없습니다.</td></tr>'}</tbody></table>
      <div class="row" style="margin-top:12px"><button>💾 공급업체 정보 저장</button>
        <button class="sec" formaction="/vendors/import" data-loading="Odoo에서 공급업체를 불러오는 중…">⟳ Odoo에서 빠진 공급업체 불러오기</button></div></form>
      <h3 style="margin-top:22px">공급업체 추가</h3>
      <form method="get" action="/settings" class="row"><input type="text" name="vq" value="{esc(q.get('vq', ''))}" placeholder="Odoo 거래처 이름으로 검색" style="width:300px">
        <button class="sec">🔍 검색</button><small>Odoo에 이미 있는 거래처를 목록에 추가</small></form>
      <div style="margin:8px 0 16px">{results}</div>
      <form method="post" action="/vendors/create" class="row" data-loading="Odoo에 공급업체를 만드는 중…">{csrf_field()}
        <input type="text" name="name" placeholder="새 공급업체 이름" style="width:220px" required>
        <input type="url" name="website" placeholder="웹사이트 https://…" style="width:260px">
        <button class="sec">＋ 새로 만들기</button><small>Odoo에 새 공급업체(거래처)가 만들어집니다.</small></form>
    </div>"""


# ----------------------------------------------------------------------
# 처리
# ----------------------------------------------------------------------
def pawnit_sites_box(s, key="pawnit_sites"):
    sel = set(s.get(key) or [])
    codes = sorted(set(store.pawnit_site_codes()) | sel)
    boxes = "".join(f'<label><input type="checkbox" name="{key}" value="{esc(c)}" {"checked" if c in sel else ""}> '
                    f'{esc(c)}</label>' for c in codes)
    return (f'<input type="hidden" name="{key}_shown" value="1"><div class="row">{boxes}'
            f'<input type="text" name="{key}_extra" placeholder="다른 지점 코드 (예: GX, GI)" style="width:220px"></div>')


def autostart_box():
    from . import autostart
    if not autostart.supported():
        return '<p class="hint">컴퓨터를 켤 때 자동 시작은 설치한 앱에서만 설정할 수 있습니다.</p>'
    on = "checked" if autostart.is_enabled() else ""
    return (f'<input type="hidden" name="autostart_shown" value="1"><label><input type="checkbox" name="autostart" {on}> '
            f'컴퓨터를 켜면 앱 자동 시작 <span class="hint">(창 없이 켜져서 정해진 시간에 처리합니다)</span></label>')


def save_settings_from(form):
    s = store.load_settings()
    s["demo_mode"] = "demo_mode" in form
    s["odoo_url"] = form.get("odoo_url", [""])[0].strip()
    s["odoo_database"] = form.get("odoo_database", [""])[0].strip()
    if form.get("api_key", [""])[0].strip():
        s["api_key"] = form["api_key"][0].strip()
    cid = form.get("company_id", [""])[0].strip()
    s["company_id"] = int(cid) if cid.isdigit() else None
    for f in ("repair_categ_ids", "accessory_categ_ids"):
        if f"cats_shown_{f}" in form:
            s[f] = [int(x) for x in form.get(f, [])]
    if "shops_shown" in form:
        s["shop_ids"] = [int(x) for x in form.get("shop_ids", [])]
    s["default_end"] = form.get("default_end", ["yesterday"])[0]
    try:
        s["schedule_hour"] = min(max(int(form["schedule_hour"][0]), 0), 23)
    except (KeyError, ValueError, IndexError):
        pass
    for f in ("schedule_enabled", "schedule_create_po", "auto_confirm", "auto_receive", "pawnit_auto", "pawnit_receipt", "pawnit_os_notify"):
        s[f] = f in form
    try:
        s["pawnit_hour"] = min(max(int(form["pawnit_hour"][0]), 0), 23)
    except (KeyError, ValueError, IndexError):
        pass
    for key in ("pawnit_sites", "pawnit_receipt_sites"):
        if f"{key}_shown" in form:
            codes = [c.strip().upper() for c in form.get(key, [])]
            codes += [c.strip().upper() for c in re.split(r"[,\s]+", form.get(f"{key}_extra", [""])[0]) if c.strip()]
            s[key] = sorted(set(c for c in codes if c))
    if "autostart_shown" in form:
        from . import autostart
        try:
            autostart.set_enabled("autostart" in form)
        except Exception:
            _log.exception("autostart")
    act = form.get("pawnit_receipt_action", [""])[0].strip()
    if act.isdigit():
        s["pawnit_receipt_action"] = int(act)
    store.save_settings(s)
    return s


def redirect(start, location, **params):
    location, _, frag = location.partition("#")
    if params:
        location += ("&" if "?" in location else "?") + urlencode(params)
    if frag:
        location += "#" + frag
    start("303 See Other", [("Location", location)])
    return [b""]


def assign_json(form, start):
    def reply(status, data):
        start(status, [("Content-Type", "application/json; charset=utf-8")])
        return [json.dumps(data, ensure_ascii=False).encode("utf-8")]
    try:
        run_id = int(form["run"][0])
        product_id = int(form["product"][0])
        v = form.get("vendor", [""])[0]
        if v == "x":
            lines = engine.assign(run_id, product_id, exclude=True)
            msg = "제외했습니다. 앞으로 이 품목은 발주 목록에서 빠집니다."
        elif v == "clear":
            lines = engine.assign(run_id, product_id, clear=True)
            msg = "지정을 해제했습니다. Odoo 기본 공급업체를 사용합니다."
        else:
            lines = engine.assign(run_id, product_id, vendor_id=int(v))
            msg = f"저장했습니다: {lines[0]['vendor_name']} — 다음 조회부터 자동 적용됩니다."
        keep = ("id", "state", "vendor_id", "vendor_name", "qty_to_order", "pref")
        return reply("200 OK", {"message": msg, "lines": [{k: l.get(k) for k in keep} for l in lines]})
    except Exception as e:
        _log.exception("assign failed")
        return reply("400 Bad Request", {"error": str(e)})


def handle_post(path, form, start):
    if path == "/lookup":
        try:
            d_from = date.fromisoformat(form.get("date_from", [""])[0])
        except ValueError:
            return redirect(start, "/usage", msg="시작일을 선택하세요.", err=1)
        d_to = date.today() - timedelta(days=1)
        if form.get("end", ["yesterday"])[0] == "today":
            d_to = date.today()
        shop_ids = [int(x) for x in form.get("shop", [])]
        if not shop_ids:
            return redirect(start, "/usage", msg="매장을 하나 이상 선택하세요.", err=1)
        try:
            run_id = engine.run_lookup(d_from, d_to, shop_ids)
            return redirect(start, f"/usage?run={run_id}", msg="조회했습니다. 수량을 확인하고 발주를 생성하세요.")
        except Exception as e:
            return redirect(start, "/usage", msg=f"조회 실패: {e}", err=1)
    if path == "/order":
        ids = [int(x) for x in form.get("line", [])]
        overrides = {}
        for i in ids:
            try:
                overrides[i] = float(form.get(f"qty_{i}", [""])[0])
            except ValueError:
                pass
        run = form.get("run", [""])[0]
        if not ids:
            return redirect(start, f"/usage?run={run}", msg="선택한 품목이 없습니다.", err=1)
        try:
            s = store.load_settings()
            recv = bool(s.get("auto_receive"))
            res, skipped = engine.create_orders(ids, overrides, auto_confirm=s.get("auto_confirm"), receive=recv)
            head = "Odoo에 발주하고 입고까지 했습니다: " if recv else "Odoo에 RFQ를 만들었습니다: "
            msg = head + ", ".join(f"{n} ({sh} · {v}{' · ' + r if r else ''})" for n, _, v, sh, r in res)
            if not res:
                msg = "만든 발주가 없습니다."
            if skipped:
                msg += " / 확인 필요: " + " · ".join(skipped[:5]) + (f" 외 {len(skipped) - 5}건" if len(skipped) > 5 else "")
            return redirect(start, f"/usage?run={run}", msg=msg, err=0 if res and not skipped else 1)
        except Exception as e:
            return redirect(start, f"/usage?run={run}", msg=f"발주 생성 실패: {e}", err=1)
    if path == "/vendors/save":
        for v in store.list_vendors():
            pid = v["partner_id"]
            store.upsert_vendor(pid, v["name"], website=form.get(f"web_{pid}", [v["website"]])[0].strip(),
                                search_url=form.get(f"search_{pid}", [v["search_url"]])[0].strip(),
                                cart_mode=form.get(f"mode_{pid}", [v["cart_mode"]])[0])
        return redirect(start, "/settings#vendors", msg="공급업체 정보를 저장했습니다.")
    if path == "/vendors/remove":
        store.remove_vendor(int(form.get("remove", ["0"])[0]))
        return redirect(start, "/settings#vendors", msg="목록에서 뺐습니다. (Odoo 거래처는 그대로입니다)")
    if path == "/vendors/add":
        store.upsert_vendor(int(form["partner"][0]), form["name"][0])
        return redirect(start, "/settings#vendors", msg=f"추가했습니다: {form['name'][0]}")
    if path == "/vendors/import":
        try:
            have = {v["partner_id"] for v in store.list_vendors()}
            new = [v for v in engine.make_gateway(store.load_settings()).get_vendors() if v["id"] not in have]
            for v in new:
                store.upsert_vendor(v["id"], v["name"], website=v.get("website") or None)
            return redirect(start, "/settings#vendors", msg=f"{len(new)}개 공급업체를 불러왔습니다.")
        except Exception as e:
            return redirect(start, "/settings#vendors", msg=f"불러오기 실패: {e}", err=1)
    if path == "/vendors/create":
        name = form.get("name", [""])[0].strip()
        web = form.get("website", [""])[0].strip()
        if not name:
            return redirect(start, "/settings#vendors", msg="이름을 입력하세요.", err=1)
        try:
            pid = engine.make_gateway(store.load_settings()).create_vendor(name, web)
            store.upsert_vendor(pid, name, website=web or None)
            return redirect(start, "/settings#vendors", msg=f"Odoo에 새 공급업체를 만들었습니다: {name}")
        except Exception as e:
            return redirect(start, "/settings#vendors", msg=f"만들기 실패: {e}", err=1)
    if path == "/oos/act":
        oid, act = int(form.get("oos", ["0"])[0]), form.get("act", [""])[0]
        if act == "done":
            store.set_oos_status(oid, "done")
            return redirect(start, "/oos", msg="주문 완료로 처리했습니다.")
        if act == "reopen":
            store.set_oos_status(oid, "open")
            return redirect(start, "/oos", msg="품절 목록으로 다시 옮겼습니다.")
        if act == "delete":
            store.delete_oos(oid)
            return redirect(start, "/oos", msg="삭제했습니다.")
        if act == "back":
            item = store.get_oos(oid)
            engine.undo_oos(oid)
            if item and item.get("run_id"):
                return redirect(start, f"/usage?run={item['run_id']}", msg="다시 발주 대상으로 돌렸습니다. 확인 후 RFQ를 만드세요.")
            return redirect(start, "/oos", msg="품절 목록에서 뺐습니다.")
    if path == "/prefs/delete":
        store.delete_pref(int(form.get("product", ["0"])[0]))
        return redirect(start, "/prefs", msg="지정을 해제했습니다. 다음 조회부터 Odoo 기본값이 적용됩니다.")
    if path == "/settings/update":
        st = store.load_settings()
        st["update_repo"] = updater.clean_repo(form.get("update_repo", [""])[0])
        tok = form.get("update_token", [""])[0].strip()
        if tok:
            st["update_token"] = tok
        st["update_auto_check"] = "update_auto_check" in form
        store.save_settings(st)
        return redirect(start, "/settings#update", msg="업데이트 설정을 저장했습니다.")
    if path in ("/settings", "/settings/test"):
        s = save_settings_from(form)
        if path == "/settings":
            return redirect(start, "/settings", msg="저장했습니다.")
        try:
            info = engine.make_gateway(s).whoami()
            comps = ", ".join(f"{c['name']}(ID {c['id']})" for c in info["companies"])
            return redirect(start, "/settings",
                            msg=f"연결 성공 · Odoo {info.get('version') or ''} · 시간대 {info.get('tz')} · 회사: {comps}")
        except Exception as e:
            return redirect(start, "/settings", msg=f"연결 실패: {e}", err=1)
    return None


def app(environ, start):
    host = environ.get("HTTP_HOST", "").split(":")[0]
    if host not in ALLOWED_HOSTS:
        start("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
        return ["localhost로 접속하세요.".encode()]
    if not phone.allowed(environ):
        start("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
        return ["Phone Exchange 앱에서 여세요.".encode()]
    method, path = environ["REQUEST_METHOD"], environ.get("PATH_INFO", "/")
    q = {k: v[0] for k, v in parse_qs(environ.get("QUERY_STRING", "")).items()}
    try:
        if method == "GET":
            if path == "/cart.csv":
                return cart_csv(q, start)
            if path == "/health":
                start("200 OK", [("Content-Type", "application/json"), ("Cache-Control", "no-store")])
                return [json.dumps({"app": "parts-reorder", "version": VERSION, "pid": os.getpid()}).encode()]
            if path in ("/icon.png", "/favicon.ico"):
                data = _icon_bytes()
                if data:
                    start("200 OK", [("Content-Type", "image/png"), ("Cache-Control", "max-age=86400")])
                    return [data]
            if path == "/market/photo":
                return ads_views.photo(q, start)
            if path == "/market/odoo-photo":
                return ads_views.odoo_photo(q, start)
            view = {"/": view_dashboard, "/usage": view_home, "/runs": view_runs, "/settings": view_settings,
                    "/prefs": view_prefs, "/cart": view_cart, "/oos": view_oos}.get(path) or pawnit_views.VIEWS.get(path) or market_views.VIEWS.get(path) or ads_views.VIEWS.get(path)
            if view:
                start("200 OK", [("Content-Type", "text/html; charset=utf-8")])
                return [view(q).encode("utf-8")]
        else:
            size = int(environ.get("CONTENT_LENGTH") or 0)
            form = parse_qs(environ["wsgi.input"].read(size).decode("utf-8"), keep_blank_values=True)
            if form.get("csrf", [""])[0] != CSRF:
                return redirect(start, "/usage", msg="화면이 오래되었습니다. 새로고침 후 다시 시도하세요.", err=1)
            if path == "/assign":
                return assign_json(form, start)
            if path in ("/oos/add", "/oos/undo", "/site/match", "/site/map"):
                return oos_json(path, form, start)
            if path == "/quit":
                _shutdown_later()
                start("200 OK", [("Content-Type", "text/html; charset=utf-8")])
                return [page("종료", '<div class="card"><h2>앱을 종료했습니다.</h2><p>이 창을 닫아도 됩니다. '
                             '다시 쓰려면 앱 아이콘을 누르세요.</p></div>').encode("utf-8")]
            if path in ("/update/check", "/update/install", "/update/notice"):
                return update_json(path, form, start)
            res = pawnit_views.handle_post(path, form, start) if path.startswith("/pawnit") else None
            if path.startswith("/market/ad"):
                res = ads_views.handle_post(path, form, start)
            elif path.startswith("/market"):
                res = market_views.handle_post(path, form, start)
            if res is None:
                res = handle_post(path, form, start)
            if res is not None:
                return res
        start("404 Not Found", [("Content-Type", "text/plain")])
        return [b"not found"]
    except Exception:
        _log.exception("request failed")
        start("500 Internal Server Error", [("Content-Type", "text/plain; charset=utf-8")])
        return ["오류가 발생했습니다. 터미널 로그를 확인하세요.".encode()]


# ----------------------------------------------------------------------
# 스케줄러
# ----------------------------------------------------------------------
def scheduler_loop(stop):
    last_day = None
    pawnit_last = None
    while not stop.wait(60):
        try:
            s = store.load_settings()
            now = datetime.now()
            if (s.get("schedule_enabled") and now.hour == int(s["schedule_hour"])
                    and last_day != date.today()):
                last_day = date.today()
                _log.info("자동 조회 시작")
                engine.scheduled_run(s)
        except Exception:
            _log.exception("scheduled run failed")
        try:
            s = store.load_settings()
            if pawnit_last != date.today() and pawnit_views.due_today(s, datetime.now()):
                pawnit_last = date.today()
                _log.info("포닛 입고 자동 실행")
                pawnit_views.run_auto(s)
        except Exception:
            _log.exception("pawnit schedule failed")


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *a):
        pass


HTTPD = None
RESTART_REQUESTED = threading.Event()


def make_httpd(port=8765):
    import sys
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer

    class Server(ThreadingMixIn, WSGIServer):
        daemon_threads = True
        allow_reuse_address = sys.platform != "win32"   # Windows에서는 두 프로그램이 같은 포트를 못 쓰게

    return make_server("127.0.0.1", port, app, server_class=Server, handler_class=QuietHandler)


def _shutdown_later(restart=False):
    def go():
        import time
        time.sleep(0.8)
        if restart:
            RESTART_REQUESTED.set()
        if HTTPD is not None:
            HTTPD.shutdown()
    threading.Thread(target=go, daemon=True).start()


def serve(port=8765):
    """예전 호출 방식 호환"""
    from . import desktop
    desktop.main(["--no-browser"])


from . import ads_views  # noqa: E402  (광고 초안 화면)
from . import market_views  # noqa: E402  (마켓플레이스 화면)
from . import pawnit_views  # noqa: E402  (포닛 화면: server의 page 등을 씀)
