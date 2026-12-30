"""데모 모드: 실제 Odoo 대신 메모리 안의 샘플 데이터(매장 3곳 휴대폰 수리점)로 동작한다.

OdooGateway와 같은 메서드를 제공한다. Odoo에는 아무것도 쓰지 않는다.
"""
import random
import threading
from datetime import date, datetime, timedelta, timezone


class DemoGateway:
    _inst = None
    _lock = threading.Lock()
    TZ = "Australia/Sydney"

    @classmethod
    def instance(cls):
        with cls._lock:
            if cls._inst is None:
                cls._inst = cls()
            return cls._inst

    def __init__(self):
        self.categories = [
            {"id": 1, "complete_name": "All", "parent_path": "1/"},
            {"id": 2, "complete_name": "Repair Parts", "parent_path": "2/"},
            {"id": 3, "complete_name": "Accessories", "parent_path": "3/"},
            {"id": 4, "complete_name": "Repair Parts / Screen Replacement", "parent_path": "2/4/"},
            {"id": 5, "complete_name": "Repair Parts / Battery", "parent_path": "2/5/"},
            {"id": 6, "complete_name": "Accessories / Phone Case", "parent_path": "3/6/"},
            {"id": 7, "complete_name": "Accessories / Charger", "parent_path": "3/7/"},
        ]
        self.warehouses = [
            {"id": 4, "name": "Melbourne", "code": "MEL", "lot_stock_id": [29, "Sales Location/Melbourne"], "in_type_id": [40, "Melbourne: Receipts"]},
            {"id": 5, "name": "Strathfield", "code": "STR", "lot_stock_id": [25, "Sales Location/Strathfield"], "in_type_id": [50, "Strathfield: Receipts"]},
            {"id": 6, "name": "Sydney CBD", "code": "SYD", "lot_stock_id": [21, "Sales Location/Sydney CBD"], "in_type_id": [60, "Sydney CBD: Receipts"]},
        ]
        self.locations = [
            {"id": 43, "complete_name": "Sales Location", "parent_path": "43/"},
            {"id": 29, "complete_name": "Sales Location/Melbourne", "parent_path": "43/29/"},
            {"id": 25, "complete_name": "Sales Location/Strathfield", "parent_path": "43/25/"},
            {"id": 21, "complete_name": "Sales Location/Sydney CBD", "parent_path": "43/21/"},
            {"id": 44, "complete_name": "Hold Stock", "parent_path": "44/"},
            {"id": 45, "complete_name": "Hold Stock/Melbourne", "parent_path": "44/45/"},
            {"id": 71, "complete_name": "Hold Stock/Melbourne/Online Reserved", "parent_path": "44/45/71/"},
            {"id": 46, "complete_name": "Hold Stock/Strathfield", "parent_path": "44/46/"},
            {"id": 47, "complete_name": "Hold Stock/Sydney CBD", "parent_path": "44/47/"},
            {"id": 72, "complete_name": "Hold Stock/Sydney CBD/Online Reserved", "parent_path": "44/47/72/"},
        ]
        self.uoms = {1: {"id": 1, "name": "Units", "factor": 1.0},
                     2: {"id": 2, "name": "Pack of 10", "factor": 10.0}}
        vendors = {10: "Mobile Parts Wholesale", 11: "Accessory Hub AU"}
        # (id, 이름, 코드, 카테고리, 일평균 사용, 공급업체, 구매단위)
        spec = [
            (101, "iPhone 15 Screen (OLED)", "SCR-IP15", 4, 0.8, 10, 1),
            (102, "iPhone 14 Screen (OLED)", "SCR-IP14", 4, 0.6, 10, 1),
            (103, "Galaxy S24 Screen", "SCR-S24", 4, 0.3, 10, 1),
            (104, "iPhone 13 Battery", "BAT-IP13", 5, 1.0, 10, 1),
            (105, "Pixel 8 Battery", "BAT-PX8", 5, 0.2, None, 1),
            (106, "iPhone 15 Clear Case", "CASE-IP15", 6, 2.0, 11, 2),
            (107, "Galaxy S24 Rugged Case", "CASE-S24", 6, 0.5, 11, 1),
            (108, "USB-C 20W Charger", "CHG-20W", 7, 1.2, 11, 1),
        ]
        cname = {c["id"]: c["complete_name"] for c in self.categories}
        self.products, self.sellers, self.moves = {}, {}, []
        self.stock = {}
        rnd = random.Random(7)
        today = date.today()
        shop_locs = {4: (29, 71), 5: (25, 25), 6: (21, 72)}  # (매장판매 위치, 온라인 위치)
        for i, (pid, name, code, cat, avg, vendor, puom) in enumerate(spec):
            sids = []
            if vendor:
                sid = 500 + i
                self.sellers[sid] = {
                    "id": sid, "partner_id": [vendor, vendors[vendor]], "product_id": False,
                    "sequence": 1, "min_qty": 0, "delay": 5, "price": 10.0, "date_start": False,
                    "date_end": False, "company_id": False,
                    "product_uom_id": [puom, self.uoms[puom]["name"]], "product_code": "V-" + code}
                sids = [sid]
            self.products[pid] = {
                "id": pid, "display_name": f"[{code}] {name}", "default_code": code,
                "categ_id": [cat, cname[cat]], "uom_id": [1, "Units"], "seller_ids": sids,
                "is_storable": True}
            for wh_id, (sale_loc, online_loc) in shop_locs.items():
                self.stock[(pid, wh_id)] = float(rnd.randint(0, 15))
                for d in range(0, 60):
                    day = today - timedelta(days=d)
                    for _ in range(3):
                        if rnd.random() < avg / 3:
                            kind = "repair" if cat in (4, 5) and rnd.random() < 0.6 else "sold"
                            loc = online_loc if kind == "sold" and rnd.random() < 0.2 else sale_loc
                            self._add_move(pid, loc, kind, 1.0, day)
                    if rnd.random() < 0.02:
                        self._add_move(pid, sale_loc, "return", 1.0, day)
        self.pos, self.next_po = {}, 1
        self.new_vendors = []

    def _add_move(self, pid, loc, kind, qty, day):
        # 현지 오후 2시 → UTC 문자열 (시드니 UTC+10/11 → 03~04시 UTC)
        utc = datetime(day.year, day.month, day.day, 14) - timedelta(hours=11)
        self.moves.append({"product_id": pid, "location_id": loc, "kind": kind, "qty": qty,
                           "date": utc.strftime("%Y-%m-%d %H:%M:%S")})

    # 읽기 ----------------------------------------------------------------
    def whoami(self):
        return {"version": "데모 데이터", "tz": self.TZ,
                "companies": [{"id": 1, "name": "Demo Phone Repair"}]}

    def get_tz(self):
        return self.TZ

    def get_categories(self):
        return list(self.categories)

    def get_warehouses(self):
        return list(self.warehouses)

    def get_internal_locations(self):
        return list(self.locations)

    def _under(self, loc_id, roots):
        path = next(l["parent_path"] for l in self.locations if l["id"] == loc_id)
        return bool({int(x) for x in path.split("/") if x} & set(roots))

    def get_usage_moves(self, root_location_ids, since_utc, until_utc, categ_ids):
        cats = {int(c) for c in categ_ids}
        out = []
        for m in self.moves:
            p = self.products[m["product_id"]]
            cpath = next(c["parent_path"] for c in self.categories if c["id"] == p["categ_id"][0])
            if not cats & {int(x) for x in cpath.split("/") if x}:
                continue
            if since_utc <= m["date"] < until_utc and self._under(m["location_id"], root_location_ids):
                out.append({k: m[k] for k in ("product_id", "location_id", "kind", "qty")})
        return out

    def get_products(self, product_ids):
        return [dict(self.products[p]) for p in product_ids if p in self.products]

    def get_stock_at(self, product_ids, location_ids):
        wh = next(w["id"] for w in self.warehouses if w["lot_stock_id"][0] in location_ids)
        return {p: self.stock.get((p, wh), 0.0) for p in product_ids}

    def get_sellers(self, seller_ids):
        return [dict(self.sellers[s]) for s in seller_ids if s in self.sellers]

    def get_vendors(self):
        base = [{"id": 11, "name": "Accessory Hub AU", "website": "", "product_count": 4},
                {"id": 10, "name": "Mobile Parts Wholesale", "website": "", "product_count": 4},
                {"id": 12, "name": "Crazyparts", "website": "", "product_count": 0},
                {"id": 13, "name": "Mobile Mall", "website": "", "product_count": 0}]
        return base + list(self.new_vendors)

    def search_partners(self, text):
        return [v for v in self.get_vendors() if text.lower() in v["name"].lower()]

    def create_vendor(self, name, website=""):
        vid = 100 + len(self.new_vendors)
        self.new_vendors.append({"id": vid, "name": name, "website": website, "product_count": 0})
        return vid

    def get_uoms(self, uom_ids):
        return {u: self.uoms[u] for u in uom_ids if u in self.uoms}

    # 쓰기 ----------------------------------------------------------------
    def app_orders(self, since):
        return [(p["name"], p["origin"], set(p["lines"])) for p in self.pos.values() if p["state"] != "cancel"]

    def create_rfq(self, vendor_id, picking_type_id, origin, lines, note=""):
        po = {"id": self.next_po, "name": f"P{self.next_po:05d} (데모)", "vendor_id": vendor_id,
              "picking_type_id": picking_type_id, "origin": origin, "state": "draft",
              "lines": {l["product_id"]: (l["qty"], l["uom_id"]) for l in lines}}
        self.pos[po["id"]] = po
        self.next_po += 1
        return po["id"], po["name"]

    def confirm_po(self, po_id):
        self.pos[po_id]["state"] = "purchase"

    def receive_po(self, po_id):
        self.pos[po_id]["state"] = "received"
        return [f"WH/IN/{po_id:05d} (데모)"], []

    def po_url(self, po_id):
        return ""
