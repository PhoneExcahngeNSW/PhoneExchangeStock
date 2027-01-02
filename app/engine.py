"""매장별 기간 사용량 조회 → 사용한 만큼 발주(RFQ) 생성."""
import json
import logging
import math
import re
import threading
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

from . import store
from .odoo_gateway import PO_ORIGIN, OdooError, OdooGateway

_log = logging.getLogger("reorder")
_run_lock = threading.Lock()


def make_gateway(settings):
    if settings.get("demo_mode"):
        from .demo_gateway import DemoGateway
        return DemoGateway.instance()
    return OdooGateway(settings["odoo_url"], settings["api_key"],
                       settings.get("odoo_database", ""), settings.get("company_id"))


# ----------------------------------------------------------------------
# 매장 = 창고. 창고 재고 위치(Sales Location/X) + 같은 이름의 Hold Stock/X 하위 전체
# ----------------------------------------------------------------------
def get_shops(gw, internal_locations=None):
    locs = internal_locations if internal_locations is not None else gw.get_internal_locations()
    by_name = {l["complete_name"].strip().lower(): l for l in locs}
    shops = []
    for wh in gw.get_warehouses():
        roots = [wh["lot_stock_id"][0]] if wh.get("lot_stock_id") else []
        hold = by_name.get(f"hold stock/{wh['name']}".strip().lower())
        if hold:
            roots.append(hold["id"])
        root_names = [l["complete_name"] for l in locs if l["id"] in roots]
        shops.append({"id": wh["id"], "name": wh["name"], "code": wh.get("code") or "",
                      "in_type_id": wh["in_type_id"][0] if wh.get("in_type_id") else None,
                      "roots": roots, "root_names": root_names})
    return shops


def _location_to_shop(locs, shops):
    """내부 로케이션 id → 매장 id (parent_path로 하위 포함)."""
    root_shop = {r: s["id"] for s in shops for r in s["roots"]}
    out = {}
    for l in locs:
        path = [int(x) for x in (l.get("parent_path") or "").split("/") if x] or [l["id"]]
        for pid in reversed(path):  # 가장 가까운 루트 우선
            if pid in root_shop:
                out[l["id"]] = root_shop[pid]
                break
    return out


def local_range_to_utc(date_from, date_to, tz_name):
    """현지 날짜 [from, to] (to 포함) → UTC 'YYYY-MM-DD HH:MM:SS' [since, until)."""
    tz = timezone.utc
    if ZoneInfo and tz_name:
        try:
            tz = ZoneInfo(tz_name)
        except Exception:
            pass
    start = datetime.combine(date_from, time.min, tz).astimezone(timezone.utc)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tz).astimezone(timezone.utc)
    fmt = "%Y-%m-%d %H:%M:%S"
    return start.strftime(fmt), end.strftime(fmt)


def _classify(category, repair_ids, accessory_ids):
    path_ids = {int(x) for x in (category.get("parent_path") or "").split("/") if x}
    path_ids.add(category["id"])
    if path_ids & repair_ids:
        return "repair"
    if path_ids & accessory_ids:
        return "accessory"
    return None


def _pick_seller(sellers, product_id, company_id, today):
    ok = []
    for s in sellers:
        if s.get("product_id") and s["product_id"][0] != product_id:
            continue
        if company_id and s.get("company_id") and s["company_id"][0] != int(company_id):
            continue
        if s.get("date_start") and s["date_start"] > today.isoformat():
            continue
        if s.get("date_end") and s["date_end"] < today.isoformat():
            continue
        ok.append(s)
    ok.sort(key=lambda s: (s.get("sequence") or 0, s.get("min_qty") or 0, s.get("price") or 0))
    return ok[0] if ok else None


def round_to_pack(qty, pack):
    """사용 수량을 구매단위(박스 등)에 맞게 올림."""
    if qty <= 0:
        return 0.0
    if pack and pack > 1:
        return float(math.ceil(round(qty / pack, 6)) * pack)
    return float(math.ceil(round(qty, 6)))


CODE_VENDORS = [(re.compile(r"100\d{5}"), "mobile mall")]       # 내부코드 모양 → 공급업체 이름 (예: 10011175)


def code_vendor(line):
    """내부코드 모양으로 아는 공급업체 (id, 이름). 모르면 (None, '')."""
    for rx, name in CODE_VENDORS:
        if rx.fullmatch((line.get("default_code") or "").strip()):
            return next(((v["partner_id"], v["name"]) for v in vendor_choices() if name in v["name"].lower()), (None, ""))
    return None, ""


def resolve(line, pref):
    """직접 지정(pref) > Odoo 공급업체 > 내부코드 모양 순으로 공급업체·구매단위·발주수량·상태를 정한다."""
    used = line["used_qty"]
    if pref and pref.get("excluded"):
        return {"vendor_id": None, "vendor_name": "", "purchase_uom_id": line["base_uom_id"],
                "purchase_factor": 1.0, "qty_to_order": round_to_pack(used, 1), "state": "excluded",
                "pref": "excluded"}
    if pref and pref.get("vendor_id") and pref["vendor_id"] != line.get("odoo_vendor_id"):
        vendor_id, vendor_name, puom, factor, src = (
            pref["vendor_id"], pref["vendor_name"], line["base_uom_id"], 1.0, "vendor")
    else:
        vendor_id, vendor_name = line.get("odoo_vendor_id"), line.get("odoo_vendor_name") or ""
        puom, factor = line["odoo_puom_id"], line["odoo_pfactor"] or 1.0
        src = "vendor" if pref and pref.get("vendor_id") else None
        if not vendor_id:
            vendor_id, vendor_name = code_vendor(line)
    qty = round_to_pack(used, factor)
    state = "skipped" if qty <= 0 else ("draft" if vendor_id else "no_vendor")
    return {"vendor_id": vendor_id, "vendor_name": vendor_name, "purchase_uom_id": puom,
            "purchase_factor": factor, "qty_to_order": qty, "state": state, "pref": src,
            "vendor_sku": vendor_sku(line, vendor_id)}


def vendor_sku(line, vendor_id):
    """공급업체 상품코드. 가격표에 코드가 없으면 우리 내부코드(default_code)를 쓴다."""
    try:
        codes = json.loads(line.get("vendor_codes") or "{}")
    except ValueError:
        codes = {}
    return (codes.get(str(vendor_id)) if vendor_id else "") or line.get("default_code") or ""


def vendor_choices(gw=None):
    """앱에서 쓰는 공급업체 목록. 처음엔 Odoo 공급업체(가격표에 등록된 거래처)로 채운다."""
    vendors = store.list_vendors()
    if not vendors:
        gw = gw or make_gateway(store.load_settings())
        for v in gw.get_vendors():
            store.upsert_vendor(v["id"], v["name"], website=v.get("website") or None)
        vendors = store.list_vendors()
    return vendors


def assign(run_id, product_id, vendor_id=None, exclude=False, clear=False):
    """화면에서 품목의 공급업체를 고르거나 제외. 저장하고, 이 조회 결과(모든 매장)에도 바로 반영한다."""
    lines = store.get_run_lines_for_product(run_id, product_id)
    if not lines:
        raise OdooError("해당 품목을 찾을 수 없습니다.")
    if lines[0].get("base_uom_id") is None or lines[0].get("vendor_codes") is None:
        raise OdooError("이전 버전에서 조회한 결과입니다. '사용량 조회'를 다시 눌러 주세요.")
    name = lines[0]["product_name"]
    if clear:
        store.delete_pref(product_id)
        pref = None
    elif exclude:
        store.set_pref(product_id, name, excluded=True)
        pref = {"excluded": 1}
    else:
        vendors = {v["partner_id"]: v["name"] for v in vendor_choices()}
        if vendor_id not in vendors:
            raise OdooError("공급업체를 찾을 수 없습니다.")
        store.set_pref(product_id, name, vendor_id, vendors[vendor_id])
        pref = {"vendor_id": vendor_id, "vendor_name": vendors[vendor_id], "excluded": 0}
    out = []
    for l in lines:
        if l["state"] in ("ordered", "already", "oos"):
            out.append(l)
            continue
        vals = resolve(l, pref)
        vals["note"] = ""
        store.update_line(l["id"], **vals)
        l.update(vals)
        out.append(l)
    return out


# ----------------------------------------------------------------------
def lookup(gw, settings, date_from, date_to, shop_ids=None, run_id=None):
    """기간 내 매장별 사용량을 읽어 발주 라인(dict 목록)을 만든다. Odoo에 쓰지 않는다."""
    repair_ids = {int(x) for x in settings.get("repair_categ_ids") or []}
    accessory_ids = {int(x) for x in settings.get("accessory_categ_ids") or []}
    if not repair_ids and not accessory_ids:
        raise OdooError("설정에서 수리부품/악세사리 제품 카테고리를 하나 이상 선택하세요.")

    locs = gw.get_internal_locations()
    shops = [s for s in get_shops(gw, locs) if not shop_ids or s["id"] in shop_ids]
    if not shops:
        raise OdooError("선택한 매장이 없습니다.")
    loc_shop = _location_to_shop(locs, shops)
    shop_by_id = {s["id"]: s for s in shops}

    since, until = local_range_to_utc(date_from, date_to, gw.get_tz())
    moves = gw.get_usage_moves([r for s in shops for r in s["roots"]], since, until,
                               repair_ids | accessory_ids)
    usage = defaultdict(lambda: {"sold": 0.0, "repair": 0.0, "return": 0.0})
    for m in moves:
        shop_id = loc_shop.get(m["location_id"])
        if shop_id:
            usage[(shop_id, m["product_id"])][m["kind"]] += m["qty"]
    if not usage:
        return []

    product_ids = {pid for _, pid in usage}
    products = {p["id"]: p for p in gw.get_products(product_ids)}
    categories = {c["id"]: c for c in gw.get_categories()}
    sellers = {s["id"]: s for s in gw.get_sellers(
        {sid for p in products.values() for sid in p.get("seller_ids") or []})}
    today = date.today()
    seller_of = {pid: _pick_seller([sellers[i] for i in p.get("seller_ids") or [] if i in sellers],
                                   pid, settings.get("company_id"), today)
                 for pid, p in products.items()}
    uoms = gw.get_uoms({p["uom_id"][0] for p in products.values()} | {
        s["product_uom_id"][0] for s in seller_of.values() if s and s.get("product_uom_id")})

    prefs = store.get_prefs(product_ids)
    stock = {}
    for s in shops:
        pids = [pid for (sid, pid) in usage if sid == s["id"]]
        stock[s["id"]] = gw.get_stock_at(pids, s["roots"]) if pids else {}

    lines, elsewhere = [], None
    for (shop_id, pid), u in usage.items():
        p = products.get(pid)
        if not p:
            continue
        categ = categories.get(p["categ_id"][0], {"id": p["categ_id"][0]})
        rtype = _classify(categ, repair_ids, accessory_ids)
        if not rtype:
            continue
        shop = shop_by_id[shop_id]
        seller = seller_of.get(pid)
        uom_id = p["uom_id"][0]
        puom_id = seller["product_uom_id"][0] if seller and seller.get("product_uom_id") else uom_id
        f_base = (uoms.get(uom_id) or {}).get("factor") or 1.0
        f_buy = (uoms.get(puom_id) or {}).get("factor") or f_base
        line = {
            "shop_id": shop_id, "shop_name": shop["name"], "picking_type_id": shop["in_type_id"],
            "product_id": pid, "product_name": p["display_name"],
            "default_code": p.get("default_code") or "", "reorder_type": rtype,
            "uom_name": p["uom_id"][1], "base_uom_id": uom_id,
            "odoo_vendor_id": seller["partner_id"][0] if seller else None,
            "odoo_vendor_name": seller["partner_id"][1] if seller else "",
            "odoo_puom_id": puom_id,
            # 공급업체별 상품코드(SKU) — 공급업체 웹사이트 장바구니에 사용
            "vendor_codes": json.dumps({str(sl["partner_id"][0]): sl.get("product_code") or ""
                                        for sl in (sellers.get(i) for i in p.get("seller_ids") or [])
                                        if sl and (not sl.get("product_id") or sl["product_id"][0] == pid)}),
            "odoo_pfactor": f_buy / f_base,  # 구매단위 1개 = 기본단위 몇 개
            "purchase_uom_name": (uoms.get(puom_id) or {}).get("name") or p["uom_id"][1],
            "sold_qty": u["sold"], "repair_qty": u["repair"], "return_qty": u["return"],
            "used_qty": u["sold"] + u["repair"] - u["return"],
            # 재고관리 안 하는 소모품(is_storable=False)은 현재고 없음
            "shop_stock": stock[shop_id].get(pid, 0.0) if p.get("is_storable", True) else None,
            "note": "",
        }
        line.update(resolve(line, prefs.get(pid)))
        if line["state"] == "draft":
            dup = store.find_ordered_overlap(shop_id, pid, date_from.isoformat(),
                                             date_to.isoformat(), exclude_run=run_id)
            elsewhere = elsewhere or _elsewhere(gw, date_from.isoformat())
            note = (f"{dup['po_name']} ({dup['date_from']}~{dup['date_to']})에서 이미 발주" if dup
                    else elsewhere(shop["name"], pid, date_from.isoformat(), date_to.isoformat()))
            if note:
                line["state"], line["note"] = "already", note
        lines.append(line)
    return lines


def run_lookup(date_from, date_to, shop_ids=None, trigger="manual"):
    if date_from > date_to:
        raise OdooError("시작일이 종료일보다 늦습니다.")
    if not _run_lock.acquire(blocking=False):
        raise OdooError("이미 조회가 실행 중입니다. 잠시 후 다시 시도하세요.")
    try:
        settings = store.load_settings()
        if settings.get("demo_mode") and not (settings["repair_categ_ids"] or settings["accessory_categ_ids"]):
            settings.update(repair_categ_ids=[2], accessory_categ_ids=[3])  # 데모 기본 카테고리
        gw = make_gateway(settings)
        shop_ids = shop_ids or [int(x) for x in settings.get("shop_ids") or []]
        names = ", ".join(s["name"] for s in get_shops(gw) if not shop_ids or s["id"] in shop_ids)
        run_id = store.create_run(trigger, settings.get("demo_mode"), date_from.isoformat(),
                                  date_to.isoformat(), names)
        try:
            lines = lookup(gw, settings, date_from, date_to, shop_ids, run_id=run_id)
        except Exception as e:
            _log.exception("lookup failed")
            store.finish_run(run_id, [], error=str(e))
            raise
        store.finish_run(run_id, lines)
        return run_id
    finally:
        _run_lock.release()


def mark_oos(line_id, qty=None, note=""):
    """공급업체 재고가 없는 품목을 품절 목록으로 보낸다. 발주 대상이면 이번 발주에서 빠진다."""
    rows = store.get_lines_by_ids([line_id])
    if not rows:
        raise OdooError("품목을 찾을 수 없습니다.")
    l = rows[0]
    if store.open_oos_by_line(line_id):
        raise OdooError("이미 품절 목록에 있습니다.")
    if l["state"] not in ("draft", "ordered", "no_vendor"):
        raise OdooError("발주 대상이나 발주된 품목만 품절 목록에 넣을 수 있습니다.")
    qty = float(qty) if qty not in (None, "") else float(l["qty_to_order"] or 0)
    factor = l["purchase_factor"] or 1.0
    store.add_oos({**l, "line_id": l["id"], "qty": qty, "purchase_qty": qty / factor,
                   "purchase_uom_name": l["purchase_uom_name"] if factor != 1 else l["uom_name"],
                   "note": note or (f"RFQ {l['po_name']} 에 포함됨" if l["state"] == "ordered" else "")})
    if l["state"] in ("draft", "no_vendor"):
        store.update_line(line_id, state="oos", note="품절 목록으로 보냄")
        l["state"], l["note"] = "oos", "품절 목록으로 보냄"
    return l


def undo_oos(oos_id):
    """품절 목록에서 빼고, 원래 조회 결과의 품목을 다시 발주 대상으로 돌린다."""
    item = store.get_oos(oos_id)
    if not item:
        return None
    store.delete_oos(oos_id)
    rows = store.get_lines_by_ids([item["line_id"]]) if item.get("line_id") else []
    if rows and rows[0]["state"] == "oos":
        l = rows[0]
        st = "draft" if l["vendor_id"] else "no_vendor"
        store.update_line(l["id"], state=st, note="")
        l["state"], l["note"] = st, ""
        return l
    return rows[0] if rows else None


def _elsewhere(gw, date_from):
    """다른 컴퓨터나 폰의 이 앱이 이미 발주한 것을 Odoo에서 찾는다.
    → 함수(매장, 제품, 시작, 끝): 겹치는 발주의 설명 또는 ''"""
    rows = []
    since = (date.fromisoformat(date_from) - timedelta(days=2)).isoformat()      # Odoo의 만든 날은 세계 표준시
    for name, origin, products in gw.app_orders(since):
        m = re.fullmatch(re.escape(PO_ORIGIN) + r" (.+) (\d{4}-\d\d-\d\d)~(\d{4}-\d\d-\d\d)", origin or "")
        if m:
            rows.append((name, *m.groups(), products))

    def find(shop, product, start, end):
        return next((f"{n} ({a}~{b})에서 이미 발주" for n, s, a, b, p in rows if s == shop and product in p and a <= end and b >= start), "")
    return find


def create_orders(line_ids, qty_overrides, auto_confirm=False, receive=False):
    """선택한 라인을 (매장, 공급업체)별 새 RFQ로 만든다. receive=True면 바로 확정하고 입고까지.
    반환: ([(po_name, url, vendor, shop, 입고 결과)], [건너뛴 사유·문제])"""
    settings = store.load_settings()
    gw = make_gateway(settings)
    groups, skipped = defaultdict(list), []
    lines = store.get_lines_by_ids(line_ids)
    # Odoo에서 확인하지 못하면 여기서 오류로 멈춘다 (모르고 두 번 발주하는 것보다 낫다)
    elsewhere = _elsewhere(gw, min(l["date_from"] for l in lines)) if lines else None
    for l in lines:
        if l["state"] != "draft" or not l["vendor_id"]:
            continue
        dup = store.find_ordered_overlap(l["shop_id"], l["product_id"], l["date_from"], l["date_to"])
        note = (f"{dup['po_name']} ({dup['date_from']}~{dup['date_to']})에서 이미 발주" if dup
                else elsewhere(l["shop_name"], l["product_id"], l["date_from"], l["date_to"]))
        if note:
            store.mark_already(l["id"], note)
            skipped.append(f"{l['shop_name']} {l['product_name']}: {note}")
            continue
        qty = float(qty_overrides.get(l["id"], l["qty_to_order"]) or 0)
        if qty > 0:
            groups[(l["shop_id"], l["vendor_id"])].append((l, qty))

    results = []
    for (_shop_id, vendor_id), items in groups.items():
        first = items[0][0]
        payload = [{"product_id": l["product_id"], "uom_id": l["purchase_uom_id"],
                    "qty": round(qty / (l["purchase_factor"] or 1.0), 4)} for l, qty in items]
        origin = f"{PO_ORIGIN} {first['shop_name']} {first['date_from']}~{first['date_to']}"
        po_id, po_name = gw.create_rfq(
            vendor_id, first["picking_type_id"], origin, payload,
            note=f"자동주문 앱: {first['shop_name']} {first['date_from']}~{first['date_to']} "
                 f"사용분 {len(payload)}개 품목")
        recv = ""
        if auto_confirm or receive:
            gw.confirm_po(po_id)
        if receive:
            try:
                done, problems = gw.receive_po(po_id)
            except OdooError as e:
                done, problems = [], [f"입고 실패 — {str(e)[:200]}"]
            recv = "입고 완료 " + ", ".join(done) if done and not problems else ""
            skipped.extend(f"{po_name} {first['shop_name']}: {p}" for p in problems)
        url = gw.po_url(po_id)
        for l, qty in items:
            store.mark_ordered(l["id"], qty, po_id, po_name, url)
        results.append((po_name, url, first["vendor_name"], first["shop_name"], recv))
    return results, skipped


def scheduled_run(settings):
    """매일 자동: 매장별로 '마지막 발주 다음날 ~ 어제' 사용분을 조회(선택 시 RFQ 생성)."""
    gw = make_gateway(settings)
    yesterday = date.today() - timedelta(days=1)
    shop_ids = [int(x) for x in settings.get("shop_ids") or []]
    for shop in get_shops(gw):
        if shop_ids and shop["id"] not in shop_ids:
            continue
        last = store.last_ordered_to(shop["id"])
        start = date.fromisoformat(last) + timedelta(days=1) if last else yesterday
        if start > yesterday:
            continue
        run_id = run_lookup(start, yesterday, [shop["id"]], trigger="cron")
        if settings.get("schedule_create_po"):
            ids = [l["id"] for l in store.get_lines(run_id) if l["state"] == "draft"]
            if ids:
                create_orders(ids, {}, auto_confirm=settings.get("auto_confirm"), receive=settings.get("auto_receive"))
