"""포닛 입고 자동 처리.

매일 정해진 시간(기본 10시)에:
  1. Odoo의 포닛 항목 중 'Receipt Required'(입고 안 됨, 건너뛰기 아님)를 읽는다.
  2. 설명으로 템플릿·옵션(SKU)·배터리를 추천한다 (pawnit_match).
  3. 확실한 것만 Odoo에 저장하고, 설정이 켜져 있으면 Receipt까지 실행한다.
  4. 나머지는 '확인 필요'로 남기고 앱 알림을 띄운다.
"""
import json
import logging
from datetime import date
import subprocess
import sys
import threading

from . import pawnit_match as pm
from . import store
from .odoo_gateway import OdooError

_log = logging.getLogger("pawnit")
_lock = threading.Lock()
MODEL = "pawnit.stock.item"
ITEM_FIELDS = ["name", "site_code", "stock_number", "org_user_initial", "item_description", "product_tmpl_id",
               "product_id", "attribute_value_ids", "battery_health", "is_receipted", "skip_receipt", "note", "hold_ends_on"]
PENDING = [["is_receipted", "=", False], ["skip_receipt", "=", False]]


class Context:
    """한 번 실행하는 동안 쓰는 카탈로그·과거 기록."""

    def __init__(self, gw):
        self.gw = gw
        templates = gw.search_read("product.template", [["tracking", "=", "serial"]], ["name", "categ_id"])
        lines = gw.search_read("product.template.attribute.line",
                               [["product_tmpl_id", "in", [t["id"] for t in templates]]],
                               ["product_tmpl_id", "attribute_id", "value_ids"])
        values = gw.search_read("product.attribute.value", [], ["name", "attribute_id"])
        self.catalog = pm.Catalog(templates, lines, values)
        done = gw.search_read(MODEL, [["product_id", "!=", False]],
                              ["item_description", "product_tmpl_id", "attribute_value_ids"])
        self.history = pm.History(done, self.catalog)

    def find_variant(self, tmpl_id, value_ids):
        """템플릿 + 옵션 값 → 이미 있는 상품(SKU). 없으면 None."""
        ptavs = self.gw.search_read("product.template.attribute.value",
                                    [["product_tmpl_id", "=", tmpl_id],
                                     ["product_attribute_value_id", "in", list(value_ids)]],
                                    ["id", "product_attribute_value_id"])
        if len({p["product_attribute_value_id"][0] for p in ptavs}) != len(set(value_ids)):
            return None
        want = {p["id"] for p in ptavs}
        prods = self.gw.search_read("product.product", [["product_tmpl_id", "=", tmpl_id]],
                                    ["display_name", "product_template_attribute_value_ids"])
        for p in prods:
            if set(p["product_template_attribute_value_ids"]) == want:
                return p
        return None


_cache = {"at": 0, "ctx": None, "busy": False}
_cache_lock = __import__("threading").Lock()


def _store_ctx(ctx):
    import time
    _cache["ctx"], _cache["at"] = ctx, time.time()


def _refresh_bg(gw):
    """오래된 기록은 그대로 쓰면서 뒤에서 새로 읽는다."""
    import threading
    with _cache_lock:
        if _cache["busy"]:
            return
        _cache["busy"] = True

    def work():
        try:
            _store_ctx(Context(gw))
        except Exception as e:   # noqa: BLE001
            _log.warning("포닛 기록 새로 읽기 실패: %s", e)
        finally:
            _cache["busy"] = False
    threading.Thread(target=work, daemon=True).start()


def warm_cache(gw):
    """앱 시작할 때 미리 읽어 둔다 (고치기 화면이 바로 열리도록)."""
    if _cache["ctx"] is None:
        _refresh_bg(gw)


def cached_context(gw, max_age=1800):
    """고치기 화면용 카탈로그·과거 기록. 처음 한 번만 기다리고, 그 뒤로는 오래되면 뒤에서 새로 읽는다."""
    import time
    with _cache_lock:
        if _cache["ctx"] is None:
            _store_ctx(Context(gw))
    if time.time() - _cache["at"] > max_age:
        _refresh_bg(gw)
    _cache["ctx"].gw = gw
    return _cache["ctx"]


def pending_items(gw, sites=None):
    dom = list(PENDING) + ([["site_code", "in", list(sites)]] if sites else [])
    return gw.search_read(MODEL, dom, ITEM_FIELDS, order="site_code, stock_number")


def save_item(gw, item_id, tmpl_id, value_ids, variant_id, battery=None, note=None):
    vals = {"product_tmpl_id": tmpl_id, "attribute_value_ids": [[6, 0, list(value_ids)]],
            "product_id": variant_id}
    if battery:
        vals["battery_health"] = int(battery)
    if note is not None:
        vals["note"] = note
    gw.call(MODEL, "write", ids=[item_id], vals=vals)


def run_receipt(gw, item_ids, action_id):
    """Odoo의 'Receipt' 동작 실행 → 실제로 입고됐는지 다시 읽어서 확인."""
    ctx = {"active_model": MODEL, "active_ids": list(item_ids), "active_id": item_ids[0]}
    gw.call("ir.actions.server", "run", ids=[int(action_id)], context=ctx)
    rows = gw.call(MODEL, "read", ids=list(item_ids), fields=["is_receipted"])
    return {r["id"]: bool(r["is_receipted"]) for r in rows}


def received_location(gw, item_id):
    """Receipt 후 실제로 들어간 위치와 지점별로 정해진 위치(pawnit.stock.location)를 비교.
    반환: (맞음 여부 또는 None(확인 불가), 실제 위치, 정해진 위치)"""
    try:
        it = gw.call(MODEL, "read", ids=[item_id], fields=["site_code", "imei_number", "serial_number"])[0]
        want = gw.search_read("pawnit.stock.location", [["site_code", "=", it["site_code"]]], ["location_id"], limit=1)
        lot = (it.get("imei_number") or it.get("serial_number") or "").strip()
        if not want or not want[0]["location_id"] or not lot:
            return None, "", ""
        ml = gw.search_read("stock.move.line", [["lot_id.name", "=", lot], ["state", "=", "done"]],
                            ["location_dest_id"], limit=1, order="date desc")
        if not ml:
            return None, "", want[0]["location_id"][1]
        got = ml[0]["location_dest_id"]
        return got[0] == want[0]["location_id"][0], got[1], want[0]["location_id"][1]
    except Exception as e:   # noqa: BLE001  확인만 하는 것이라 실패해도 Receipt 결과는 그대로
        _log.warning("입고 위치 확인 실패: %s", e)
        return None, "", ""


def _row(item, res, status, message="", variant=None):
    vals = {k: {"id": v["id"], "name": v["name"], "sure": v["sure"]} for k, v in res["values"].items()}
    return {"item_id": item["id"], "name": item["name"], "site_code": item["site_code"],
            "staff": item.get("org_user_initial") or "", "description": item["item_description"],
            "status": status, "tmpl_id": res["tmpl_id"], "tmpl_name": res["tmpl_name"],
            "variant_id": variant["id"] if variant else None,
            "variant_name": variant["display_name"] if variant else "",
            "vals": json.dumps(vals, ensure_ascii=False), "battery": res["battery"],
            "missing": "|".join(res["missing"]), "checks": "|".join(res["checks"]), "repair": res["repair"],
            "message": message, "note": res.get("note", item.get("note") or "")}


def process(gw, settings, trigger="manual", dry=False):
    """한 번 실행. 실행 번호를 돌려준다. dry=True면 Odoo에 아무것도 쓰지 않는 미리보기."""
    if not _lock.acquire(blocking=False):
        raise OdooError("포닛 입고 처리가 이미 진행 중입니다.")
    receipt = bool(settings.get("pawnit_receipt")) and not dry
    run_id = store.create_pawnit_run("preview" if dry else trigger, receipt)
    try:
        ctx = Context(gw)
        _store_ctx(ctx)
        _cache["ctx"], _cache["at"] = ctx, __import__("time").time()
        items = pending_items(gw, settings.get("pawnit_sites") or None)
        sure_rows = []
        today = date.today().isoformat()
        for it in items:
            res = pm.analyse(it, ctx.catalog, ctx.history)
            if it.get("battery_health") and "배터리" in res["missing"]:      # Odoo에 직접 넣어 둔 배터리
                res["missing"].remove("배터리")
                res["battery"] = it["battery_health"]
                res["sure"] = res["sure"] or (not res["missing"] and not res["checks"] and res["tmpl_id"] and
                                              all(v["sure"] and v["id"] for v in res["values"].values()))
            if it.get("battery_health") and "가배" not in res["codes"] and it["battery_health"] <= 80:
                res["codes"] = pm.repair_codes(it["item_description"], it["battery_health"])
            res["note"] = pm.merge_note(it.get("note"), res["codes"])
            held = bool(it.get("hold_ends_on")) and it["hold_ends_on"] > today
            if it.get("product_id"):
                # 사장님이 이미 SKU를 지정한 항목은 건드리지 않고, Receipt만 대상
                variant = {"id": it["product_id"][0], "display_name": it["product_id"][1]}
                res["tmpl_id"] = it["product_tmpl_id"][0] if it.get("product_tmpl_id") else res["tmpl_id"]
                res["tmpl_name"] = it["product_tmpl_id"][1] if it.get("product_tmpl_id") else res["tmpl_name"]
                res["values"] = {}
                res["checks"] = []
                if res["missing"]:      # 설명이 빠진 항목은 SKU가 있어도 자동 Receipt 하지 않음
                    store.add_pawnit_item(run_id, _row(it, res, "pending", "이미 SKU 지정됨 · 설명 누락 확인 필요", variant))
                    continue
                msg = "이미 SKU 지정됨" + (f" · 홀드 {it['hold_ends_on']}까지" if held else "")
                row_id = store.add_pawnit_item(run_id, _row(it, res, "preview" if dry else "saved", msg, variant))
                if not held:
                    sure_rows.append((row_id, it["id"]))
                continue
            if not res["sure"]:
                store.add_pawnit_item(run_id, _row(it, res, "pending"))
                continue
            ids = [v["id"] for v in res["values"].values()]
            variant = ctx.find_variant(res["tmpl_id"], ids)
            if not variant:
                res["checks"].append("이 조합의 SKU가 없음 (새로 만들어야 함)")
                store.add_pawnit_item(run_id, _row(it, res, "pending"))
                continue
            if dry:
                msg = "저장 예정" + (f" · 홀드 {it['hold_ends_on']}까지 Receipt 대기" if held else " · Receipt 대상")
                store.add_pawnit_item(run_id, _row(it, res, "preview", msg, variant))
                continue
            try:
                bat = pm.save_battery(res["battery"], res["codes"]) if not it.get("battery_health") else None
                note = res["note"] if res["note"] != (it.get("note") or "").strip() else None
                save_item(gw, it["id"], res["tmpl_id"], ids, variant["id"], bat, note)
                msg = "옵션 저장됨" + (f" · 홀드 {it['hold_ends_on']}까지 Receipt 대기" if held else "")
                row_id = store.add_pawnit_item(run_id, _row(it, res, "saved", msg, variant))
                if not held:
                    sure_rows.append((row_id, it["id"]))
            except OdooError as e:
                store.add_pawnit_item(run_id, _row(it, res, "error", str(e)[:300], variant))
        if receipt and sure_rows:
            _receipt_rows(gw, settings, sure_rows)
        store.finish_pawnit_run(run_id)
    except Exception as e:
        _log.exception("pawnit run failed")
        store.finish_pawnit_run(run_id, str(e)[:500])
        store.add_notification("포닛 입고 처리 실패", str(e)[:300], "error", f"/pawnit?run={run_id}")
        _lock.release()
        raise
    _lock.release()
    if not dry:
        _notify(run_id, settings)
    return run_id


def _receipt_rows(gw, settings, rows, manual=False):
    """(앱 행 번호, 포닛 항목 번호) 목록을 하나씩 Receipt (하나가 실패해도 나머지는 진행)."""
    action = settings.get("pawnit_receipt_action") or 1064
    allowed = set(settings.get("pawnit_receipt_sites") or [])
    for row_id, item_id in rows:
        row = store.get_pawnit_item(row_id)
        if allowed and row and row["site_code"] not in allowed and not manual:
            store.update_pawnit_item(row_id, message=f"옵션 저장됨 · Receipt 자동은 {', '.join(sorted(allowed))}만")
            continue
        try:
            ok = run_receipt(gw, [item_id], action).get(item_id)
            if ok:
                good, got, want = received_location(gw, item_id)
                if good is False:
                    msg = f"Receipt 완료 · ⚠ 입고 위치가 {got} (정해진 위치: {want})"
                    store.add_notification(f"{row['name'] if row else item_id} 입고 위치 확인 필요", msg, "warn",
                                           f"/pawnit?run={row['run_id']}" if row else "/pawnit")
                else:
                    msg = "Receipt 완료" + (f" · {got}" if got else "")
                store.update_pawnit_item(row_id, status="receipted", message=msg)
            else:
                store.update_pawnit_item(row_id, message="Receipt 실행했지만 입고 표시가 안 됨 — Odoo에서 확인")
        except OdooError as e:
            store.update_pawnit_item(row_id, status="error", message="Receipt 실패: " + str(e)[:250])


def _notify(run_id, settings):
    run = store.get_pawnit_run(run_id)
    if not run["total"]:
        return
    items = store.get_pawnit_items(run_id)
    rec = sum(1 for i in items if i["status"] == "receipted")
    saved = sum(1 for i in items if i["status"] == "saved")
    pend = sum(1 for i in items if i["status"] == "pending")
    err = sum(1 for i in items if i["status"] == "error")
    miss = sum(1 for i in items if i["missing"])
    parts = []
    if rec:
        parts.append(f"Receipt {rec}건")
    if saved:
        parts.append(f"옵션 저장 {saved}건")
    if pend:
        parts.append(f"확인 필요 {pend}건")
    if err:
        parts.append(f"오류 {err}건")
    body = ", ".join(parts) + (f" · 설명 누락 {miss}건" if miss else "")
    level = "warn" if pend or err else "ok"
    store.add_notification("포닛 입고 처리 결과", body, level, f"/pawnit?run={run_id}")
    if settings.get("pawnit_os_notify", True):
        os_notify("포닛 입고", body)


def os_notify(title, body):
    """컴퓨터 알림 (Mac 알림 센터 / Windows 알림). 실패해도 무시."""
    try:
        if sys.platform == "darwin":
            script = f'display notification {json.dumps(body)} with title {json.dumps(title)} sound name "Glass"'
            subprocess.run(["osascript", "-e", script], timeout=10, capture_output=True)
        elif sys.platform == "win32":
            t, b = title.replace("'", "''"), body.replace("'", "''")
            ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
                  "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                  f"$x.GetElementsByTagName('text')[0].AppendChild($x.CreateTextNode('{t}')) > $null;"
                  f"$x.GetElementsByTagName('text')[1].AppendChild($x.CreateTextNode('{b}')) > $null;"
                  "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('PartsReorder').Show([Windows.UI.Notifications.ToastNotification]::new($x))")
            subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], timeout=15,
                           capture_output=True, creationflags=0x08000000)
    except Exception:
        _log.info("컴퓨터 알림 실패", exc_info=True)


# ----------------------------------------------------------------------
# 화면에서 손으로 고칠 때

def suggest_for(gw, row, tmpl_id=None):
    """확인 필요 항목: 템플릿(바꿨으면 그것)의 옵션 목록과 추천값."""
    ctx = cached_context(gw)
    item = {"item_description": row["description"]}
    res = pm.analyse(item, ctx.catalog, ctx.history)
    tid = int(tmpl_id) if tmpl_id else res["tmpl_id"]
    attrs = []
    if tid:
        chosen = pm.resolve_attrs(row["description"], tid, ctx.catalog, ctx.history)
        for attr, vids in ctx.catalog.lines.get(tid, []):
            vid, ok, note = chosen.get(attr, (None, False, ""))
            attrs.append({"attr": attr, "selected": vid, "sure": ok, "note": note,
                          "options": [(v, ctx.catalog.values[v]["name"]) for v in vids if v in ctx.catalog.values]})
    templates = sorted(((t, x["name"]) for t, x in ctx.catalog.tmpl.items()), key=lambda x: x[1].lower())
    bat = row["battery"] if row["battery"] is not None else res["battery"]
    codes = pm.repair_codes(row["description"], bat)
    note = row.get("note") or pm.merge_note("", codes)
    return {"tmpl_id": tid, "attrs": attrs, "templates": templates, "note": note,
            "battery": pm.save_battery(bat, codes)}


def manual_save(gw, settings, row_id, tmpl_id, value_ids, battery, do_receipt, note=None):
    row = store.get_pawnit_item(row_id)
    ctx = Context.__new__(Context)
    ctx.gw = gw
    variant = ctx.find_variant(int(tmpl_id), value_ids)
    if not variant:
        raise OdooError("이 옵션 조합의 SKU가 Odoo에 없습니다. 템플릿에 옵션 값을 먼저 추가하세요.")
    save_item(gw, row["item_id"], int(tmpl_id), value_ids, variant["id"], battery or None, note)
    tname = gw.call("product.template", "read", ids=[int(tmpl_id)], fields=["name"])[0]["name"]
    store.update_pawnit_item(row_id, status="saved", tmpl_id=int(tmpl_id), tmpl_name=tname,
                             variant_id=variant["id"], variant_name=variant["display_name"],
                             battery=int(battery) if battery else row["battery"], message="직접 저장",
                             note=note if note is not None else row.get("note"))
    if do_receipt:
        _receipt_rows(gw, settings, [(row_id, row["item_id"])], manual=True)
    return store.get_pawnit_item(row_id)
