"""포닛 입고 화면 · 알림 화면."""
import json
import threading
from datetime import date

from . import engine, pawnit, store
from . import server as S

STATUS = {"receipted": ("Receipt 완료", "s-ok"), "saved": ("옵션 저장", "s-draft"), "preview": ("자동 처리 예정", "s-saved"),
          "pending": ("확인 필요", "s-warn"), "error": ("오류", "s-warn")}
EXTRA_CSS = """
.miss{background:#fdecec;color:#b42318;border-radius:9px;padding:2px 8px;font-size:12px;margin:2px 4px 0 0;display:inline-block}
.chk{background:#fff1e6;color:#c4320a;border-radius:9px;padding:2px 8px;font-size:12px;margin:2px 4px 0 0;display:inline-block}
.rep{background:#f3e8ff;color:#7a3ec2;border-radius:9px;padding:2px 8px;font-size:12px;margin:2px 4px 0 0;display:inline-block}
td.desc{white-space:normal;min-width:220px;font-size:12.5px}td.sug{white-space:normal;min-width:170px;font-size:12.5px}
.vchip{display:inline-block;border:1px solid #e3e6ec;border-radius:9px;padding:1px 7px;margin:2px 3px 0 0;font-size:12px}
.vchip.unsure{border-color:#f3c7a8;background:#fff8f2}
.fixgrid{display:grid;grid-template-columns:160px 1fr;gap:10px 14px;align-items:center;max-width:760px}
.fixgrid select,.fixgrid input{width:100%}
"""


def _odoo_link(item_id):
    s = store.load_settings()
    base = (s.get("odoo_url") or "").rstrip("/")
    for suf in ("/odoo", "/web"):
        if base.endswith(suf):
            base = base[: -len(suf)]
    return f"{base}/odoo/action-1076/{item_id}" if base and item_id else ""


def view_pawnit(q):
    run = store.get_pawnit_run(int(q["run"])) if q.get("run") else store.get_pawnit_run()
    s = store.load_settings()
    flt = q.get("f", "all")
    rec_on = s.get("pawnit_receipt")
    auto = (f"매일 <b>{int(s.get('pawnit_hour', 10))}시</b> 자동 실행" if s.get("pawnit_auto") else "자동 실행 <b>꺼짐</b>")
    rsites = s.get("pawnit_receipt_sites") or []
    rec = (f"확실한 항목은 <b>Receipt까지</b>{' (' + ', '.join(S.esc(c) for c in rsites) + ')' if rsites else ''}" if rec_on else
           "확실한 항목은 <b>옵션 저장까지만</b> (Receipt는 설정에서 켜기)")
    sites = s.get("pawnit_sites") or []
    site_txt = ("처리 지점 <b>" + ", ".join(S.esc(c) for c in sites) + "</b>") if sites else "처리 지점 <b>전체</b>"
    top = f"""<div class="card"><div class="row" style="justify-content:space-between">
      <div><h2 style="margin:0 0 6px">포닛 입고</h2><small>{site_txt} <a href="/settings#pawnit">바꾸기</a> · {auto} · {rec} ·
      홀드 기간이 안 끝난 항목은 Receipt 하지 않음</small></div>
      <form method="post" action="/pawnit/run" data-loading="포닛 항목을 읽고 처리하는 중… (1분 정도)" class="toolbar">{S.csrf_field()}
        <button name="dry" value="1" class="sec lg" title="Odoo에 아무것도 저장하지 않고 결과만 봅니다">👀 미리보기</button>
        <button class="lg" onclick="return confirm('확실한 항목을 Odoo에 저장합니다{' (Receipt 포함)' if rec_on else ''}. 계속할까요?')">▶ 지금 실행</button></form></div></div>"""
    if not run:
        return S.page("포닛 입고", top + '<div class="card">아직 실행한 기록이 없습니다. <b>지금 실행</b>을 누르세요.</div>',
                      "pawnit", q.get("msg"), q.get("err") == "1")
    all_items = store.get_pawnit_items(run["id"])
    codes = sorted({i["site_code"] for i in all_items if i["site_code"]})
    site = q.get("site") or (sites[0] if len(sites) == 1 and sites[0] in codes else "")
    site = "" if site == "all" else site
    items = [i for i in all_items if not site or i["site_code"] == site]
    cnt = {k: sum(1 for i in items if i["status"] == k) for k in STATUS}
    miss_n = sum(1 for i in items if i["missing"])
    kp = "".join(f'<div class="kpi"><span>{t}</span><b>{n}</b></div>' for t, n in [
        ("Receipt 완료", cnt["receipted"]), ("옵션 저장" if run["trigger"] != "preview" else "자동 처리 예정",
                                             cnt["saved"] + cnt["preview"]), ("확인 필요", cnt["pending"]),
        ("설명 누락", miss_n), ("오류", cnt["error"])])
    site_seg = "".join(
        f'<a href="/pawnit?run={run["id"]}&f={flt}&site={c or "all"}" class="{"on" if site == c else ""}">'
        f'{S.esc(c or "전체 지점")} <small>{sum(1 for i in all_items if not c or i["site_code"] == c)}</small></a>'
        for c in [""] + codes)
    seg = "".join(f'<a href="/pawnit?run={run["id"]}&f={k}&site={site or "all"}" class="{"on" if flt == k else ""}">{t}</a>' for k, t in [
        ("all", "전체"), ("pending", "확인 필요"), ("missing", "설명 누락"), ("done", "처리됨")])

    def keep(i):
        return (flt == "all" or (flt == "pending" and i["status"] in ("pending", "error"))
                or (flt == "missing" and i["missing"]) or (flt == "done" and i["status"] in ("saved", "receipted", "preview")))
    rows, cur = [], None
    for i in [x for x in items if keep(x)]:
        if i["site_code"] != cur:
            cur = i["site_code"]
            n = sum(1 for x in items if x["site_code"] == cur and keep(x))
            rows.append(f'<tr class="grp"><td colspan="7">{S.esc(cur)} <small>({n})</small></td></tr>')
        lab, cls = STATUS.get(i["status"], (i["status"], "s-muted"))
        vals = json.loads(i["vals"] or "{}")
        chips = "".join(f'<span class="vchip {"" if v.get("sure") else "unsure"}">{S.esc(v.get("name") or "?")}</span>'
                        for v in vals.values())
        sug = (f'<b>{S.esc(i["tmpl_name"] or "?")}</b><br>{chips}'
               + (f'<br><small>{S.esc(i["variant_name"])}</small>' if i["variant_name"] else ""))
        flags = "".join(f'<span class="miss">누락: {S.esc(m.replace(" 누락", ""))}</span>'
                        for m in (i["missing"] or "").split("|") if m)
        flags += "".join(f'<span class="chk">{S.esc(m)}</span>' for m in (i["checks"] or "").split("|") if m)
        if i.get("note"):
            flags += f'<span class="rep" style="background:#efeafe;color:#6d4fd8">노트: {S.esc(i["note"][:40])}</span>'
        if i["repair"]:
            flags += f'<span class="rep">수리: {S.esc(i["repair"][:80])}</span>'
        link = _odoo_link(i["item_id"])
        act = ""
        if i["status"] in ("pending", "error"):
            act = f'<a class="btn sm" data-loading="Odoo에서 옵션을 불러오는 중…" href="/pawnit/fix?row={i["id"]}">고치기</a>'
        elif i["status"] == "saved" and not rec_on:
            act = ""
        act += f' <a class="btn ghost sm" target="_blank" href="{S.esc(link)}">Odoo ↗</a>' if link else ""
        rows.append(f"""<tr><td class="l"><b>{S.esc(i['name'])}</b><br><small>직원 {S.esc(i['staff'])}</small></td>
          <td class="l desc">{S.esc(i['description'])}<br>{flags}</td><td class="l sug">{sug}</td>
          <td>{S.esc(i['battery'] if i['battery'] is not None else '—')}{'%' if i['battery'] is not None else ''}</td>
          <td class="l"><span class="tag {cls}">{lab}</span><br><small>{S.esc(i['message'] or '')}</small></td>
          <td class="l">{act}</td></tr>""")
    hist = "".join(f'<a href="/pawnit?run={r["id"]}" class="{"on" if r["id"] == run["id"] else ""}">'
                   f'{S.esc(r["started_at"][5:])}</a>' for r in store.list_pawnit_runs(8))
    stats = store.staff_missing_stats()
    st_rows = "".join(f"""<tr><td class="l"><b>{S.esc(k)}</b></td><td>{v['items']}</td><td>{v['missing']}</td>
        <td>{round(100 * v['missing'] / v['items']) if v['items'] else 0}%</td>
        <td class="l">{', '.join(f'{S.esc(m)} {n}' for m, n in sorted(v['kinds'].items(), key=lambda x: -x[1]))}</td></tr>"""
                      for k, v in sorted(stats.items(), key=lambda x: -x[1]["missing"]))
    err = f'<div class="flash err">실행 오류: {S.esc(run["error"])}</div>' if run.get("error") else ""
    body = f"""{top}{err}<div class="kpis">{kp}</div>
      <div class="card"><div class="row" style="justify-content:space-between;margin-bottom:10px">
        <div class="row"><div class="seg">{site_seg}</div><div class="seg">{seg}</div></div><div class="row"><small>실행 기록</small><div class="seg">{hist}</div></div></div>
        <p class="hint" style="margin-top:0">실행: {S.esc(run['started_at'])} ({ {'auto': '자동', 'preview': '미리보기 — Odoo에 저장 안 함'}.get(run['trigger'], '직접') }) ·
        추천 옵션 중 <span class="vchip unsure">주황 테두리</span>는 확실하지 않은 값입니다.</p>
        <div class="wrap"><table><thead><tr><th class="l">항목</th><th class="l">포닛 설명</th><th class="l">추천 SKU</th>
        <th>배터리</th><th class="l">상태</th><th class="l"></th></tr></thead>
        <tbody>{''.join(rows) or '<tr><td colspan="7" class="l">해당 항목이 없습니다.</td></tr>'}</tbody></table></div></div>
      <details class="card"{' open' if flt == 'missing' else ''}><summary><b>직원별 설명 누락</b> <small>(최근 30일)</small></summary>
        <div class="wrap"><table><thead><tr><th class="l">직원</th><th>항목</th><th>누락 있음</th><th>비율</th><th class="l">빠진 것</th></tr></thead>
        <tbody>{st_rows or '<tr><td class="l" colspan="5">기록이 없습니다.</td></tr>'}</tbody></table></div></details>"""
    page = S.page("포닛 입고", body, "pawnit", q.get("msg"), q.get("err") == "1")
    return page.replace("</style>", EXTRA_CSS + "</style>", 1)


def view_fix(q):
    row = store.get_pawnit_item(int(q.get("row", 0)))
    if not row:
        return S.page("포닛 입고", '<div class="card">항목을 찾을 수 없습니다.</div>', "pawnit")
    gw = engine.make_gateway(store.load_settings())
    sug = pawnit.suggest_for(gw, row, q.get("tmpl"))
    tsel = "".join(f'<option value="{t}"{" selected" if t == sug["tmpl_id"] else ""}>{S.esc(n)}</option>'
                   for t, n in sug["templates"])
    attrs = ""
    for a in sug["attrs"]:
        opts = '<option value="">— 선택 —</option>' + "".join(
            f'<option value="{v}"{" selected" if v == a["selected"] else ""}>{S.esc(n)}</option>' for v, n in a["options"])
        note = f'<small class="chk">{S.esc(a["note"])}</small>' if a["note"] else ""
        attrs += f'<label>{S.esc(a["attr"])}</label><div><select name="val" required>{opts}</select> {note}</div>'
    bat = sug["battery"] if sug["battery"] is not None else ""
    flags = "".join(f'<span class="miss">누락: {S.esc(m.replace(" 누락", ""))}</span>'
                    for m in (row["missing"] or "").split("|") if m)
    rec_on = store.load_settings().get("pawnit_receipt")
    confirm = "" if rec_on else ' onclick="return confirm(\'Odoo의 Receipt 동작을 실행합니다. 계속할까요?\')"'
    rec_btn = f'<button name="receipt" value="1" class="okb"{confirm}>저장 + Receipt</button>'
    body = f"""<div class="card"><a href="/pawnit?run={row['run_id']}">← 포닛 입고</a>
      <h2>{S.esc(row['name'])} <small>직원 {S.esc(row['staff'])}</small></h2>
      <p style="font-size:15px">{S.esc(row['description'])}</p><p>{flags}</p>
      <form method="get" action="/pawnit/fix" class="row"><input type="hidden" name="row" value="{row['id']}">
        <label>템플릿(기종)</label><select name="tmpl" style="width:420px" onchange="showLoading('옵션 목록을 불러오는 중…');this.form.submit()">{tsel}</select>
        <small>바꾸면 옵션 목록이 바뀝니다</small></form>
      <form method="post" action="/pawnit/save" data-loading="Odoo에 저장하는 중…">{S.csrf_field()}
        <input type="hidden" name="row" value="{row['id']}"><input type="hidden" name="tmpl" value="{sug['tmpl_id'] or ''}">
        <div class="fixgrid" style="margin-top:14px">{attrs}
          <label>배터리 %</label><div><input type="number" name="battery" min="0" max="100" value="{S.esc(bat)}" style="width:100px"></div>
          <label>노트</label><div><input type="text" name="note" value="{S.esc(sug['note'])}" style="width:320px" placeholder="예: 가액, 가배"
              oninput="if(/가[배베]/.test(this.value)) this.form.battery.value=100">
            <small>배터리 80% 이하 → 가배 (배터리는 100으로 저장) · 수리 필요 부품 → 가액 / 가백 / 가카</small></div>
        </div>
        <div class="toolbar" style="margin-top:18px"><button>저장</button>
          {rec_btn}
        </div></form></div>"""
    page = S.page("포닛 고치기", body, "pawnit", q.get("msg"), q.get("err") == "1")
    return page.replace("</style>", EXTRA_CSS + "</style>", 1)


def view_notifications(q):
    items = store.list_notifications(100)
    store.mark_notifications_read()
    icon = {"ok": "✅", "warn": "⚠️", "error": "⛔", "info": "🔔"}
    rows = "".join(f"""<tr class="{'' if n['is_read'] else 'new'}"><td class="l"><small>{S.esc(n['created_at'])}</small></td>
        <td class="l">{icon.get(n['level'], '🔔')} <b>{S.esc(n['title'])}</b><br>{S.esc(n['body'])}</td>
        <td class="l">{f'<a class="btn sec sm" href="{S.esc(n["link"])}">보기</a>' if n['link'] else ''}</td></tr>"""
                   for n in items)
    body = f"""<div class="card"><h2>알림</h2><table><tbody>
      {rows or '<tr><td class="l">알림이 없습니다.</td></tr>'}</tbody></table></div>"""
    return S.page("알림", body, "notif").replace("</style>", "tr.new td{background:#fffbea}</style>", 1)


def handle_post(path, form, start):
    s = store.load_settings()
    if path == "/pawnit/run":
        if s.get("demo_mode"):
            return S.redirect(start, "/pawnit", msg="데모 모드에서는 포닛 입고를 쓸 수 없습니다. 설정에서 Odoo를 연결하세요.", err=1)
        try:
            dry = form.get("dry", [""])[0] == "1"
            run_id = pawnit.process(engine.make_gateway(s), s, "manual", dry=dry)
            return S.redirect(start, f"/pawnit?run={run_id}",
                              msg="미리보기입니다. Odoo에는 아무것도 저장하지 않았습니다." if dry else "처리했습니다.")
        except Exception as e:
            return S.redirect(start, "/pawnit", msg=f"실패: {e}", err=1)
    if path == "/pawnit/save":
        row_id = int(form.get("row", ["0"])[0])
        try:
            vals = [int(v) for v in form.get("val", []) if v]
            tmpl = int(form.get("tmpl", ["0"])[0])
            bat = form.get("battery", [""])[0].strip()
            row = pawnit.manual_save(engine.make_gateway(s), s, row_id, tmpl, vals, int(bat) if bat else None,
                                     form.get("receipt", [""])[0] == "1", form.get("note", [""])[0].strip())
            lab = STATUS.get(row["status"], ("",))[0]
            return S.redirect(start, f"/pawnit?run={row['run_id']}&f=pending", msg=f"{row['name']}: {lab} — {row['message']}")
        except Exception as e:
            return S.redirect(start, f"/pawnit/fix?row={row_id}", msg=f"저장 실패: {e}", err=1)
    return None


VIEWS = {"/pawnit": view_pawnit, "/pawnit/fix": view_fix, "/notifications": view_notifications}


# ----------------------------------------------------------------------
# 자동 실행 (매일 정해진 시간, 놓쳤으면 그 뒤 첫 기회에)

def due_today(s, now):
    if not s.get("pawnit_auto") or s.get("demo_mode") or now.hour < int(s.get("pawnit_hour", 10)):
        return False
    for r in store.list_pawnit_runs(20):
        if r["trigger"] == "auto" and r["started_at"][:10] == date.today().isoformat():
            return False
    return True


def run_auto(s):
    threading.Thread(target=_auto, args=(s,), daemon=True).start()


def _auto(s):
    try:
        pawnit.process(engine.make_gateway(s), s, "auto")
    except Exception:
        S._log.exception("포닛 자동 실행 실패")
