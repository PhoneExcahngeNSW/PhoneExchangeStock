"""데모 데이터와 가짜 Odoo로 전체 흐름을 검사한다. 실행: python3 -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["REORDER_DATA_DIR"] = tempfile.mkdtemp()

from app import engine, store  # noqa: E402
from app.demo_gateway import DemoGateway  # noqa: E402
from app.odoo_gateway import OdooGateway  # noqa: E402

TODAY = date.today()
YDAY = TODAY - timedelta(days=1)


def fresh():
    DemoGateway._inst = None
    for f in ("reorder_v2.db",):
        p = os.path.join(store.DATA_DIR, f)
        if os.path.exists(p):
            os.remove(p)
    store.save_settings(dict(store.DEFAULT_SETTINGS))


class TestHelpers(unittest.TestCase):
    def test_round_to_pack(self):
        self.assertEqual(engine.round_to_pack(7, 1), 7)
        self.assertEqual(engine.round_to_pack(7, 10), 10)
        self.assertEqual(engine.round_to_pack(-2, 1), 0)

    def test_local_range_sydney(self):
        since, until = engine.local_range_to_utc(date(2026, 12, 1), date(2026, 12, 1), "Australia/Sydney")
        self.assertEqual((since, until), ("2026-11-30 13:00:00", "2026-12-01 13:00:00"))  # AEDT UTC+11

    def test_shops_include_hold_stock(self):
        gw = DemoGateway()
        mel = next(s for s in engine.get_shops(gw) if s["name"] == "Melbourne")
        self.assertEqual(set(mel["roots"]), {29, 45})
        loc_shop = engine._location_to_shop(gw.get_internal_locations(), engine.get_shops(gw))
        self.assertEqual(loc_shop[71], 4)  # Hold Stock/Melbourne/Online Reserved → Melbourne


class TestDemoFlow(unittest.TestCase):
    def setUp(self):
        fresh()

    def expected_usage(self, gw, shop_id, pid, d_from, d_to):
        since, until = engine.local_range_to_utc(d_from, d_to, gw.TZ)
        shop = next(s for s in engine.get_shops(gw) if s["id"] == shop_id)
        sign = {"sold": 1, "repair": 1, "return": -1}
        return sum(sign[m["kind"]] * m["qty"] for m in gw.moves
                   if m["product_id"] == pid and since <= m["date"] < until
                   and gw._under(m["location_id"], shop["roots"]))

    def test_usage_per_shop_and_order(self):
        gw = DemoGateway.instance()
        d_from = TODAY - timedelta(days=14)
        run_id = engine.run_lookup(d_from, YDAY)
        lines = store.get_lines(run_id)
        self.assertEqual({l["shop_name"] for l in lines}, {"Melbourne", "Strathfield", "Sydney CBD"})
        for l in lines:
            self.assertAlmostEqual(l["used_qty"], self.expected_usage(gw, l["shop_id"], l["product_id"], d_from, YDAY))
            self.assertAlmostEqual(l["used_qty"], l["sold_qty"] + l["repair_qty"] - l["return_qty"])
            if l["state"] == "draft":
                self.assertGreaterEqual(l["qty_to_order"], l["used_qty"])
        px8 = [l for l in lines if l["default_code"] == "BAT-PX8" and l["used_qty"] > 0]
        self.assertTrue(all(l["state"] == "no_vendor" for l in px8))

        drafts = [l for l in lines if l["state"] == "draft"]
        res, skipped = engine.create_orders([l["id"] for l in drafts], {})
        self.assertFalse(skipped)
        # RFQ는 매장 × 공급업체별, 각 매장 입고 유형으로
        keys = {(l["shop_id"], l["vendor_id"]) for l in drafts}
        self.assertEqual(len(gw.pos), len(keys))
        mel_po = [p for p in gw.pos.values() if p["picking_type_id"] == 40]
        self.assertTrue(mel_po and all("Melbourne" in p["origin"] for p in mel_po))
        # 케이스(10개 묶음)는 구매단위로 발주
        case = next((l for l in drafts if l["default_code"] == "CASE-IP15"), None)
        if case:
            po = next(p for p in gw.pos.values() if 106 in p["lines"] and p["picking_type_id"] ==
                      {4: 40, 5: 50, 6: 60}[case["shop_id"]])
            self.assertEqual(po["lines"][106], (case["qty_to_order"] / 10, 2))

        # 겹치는 기간을 다시 조회하면 '이미 발주됨'
        run2 = engine.run_lookup(YDAY - timedelta(days=3), YDAY)
        again = [l for l in store.get_lines(run2) if l["state"] == "draft"]
        ordered_keys = {(l["shop_id"], l["product_id"]) for l in drafts}
        self.assertFalse([l for l in again if (l["shop_id"], l["product_id"]) in ordered_keys])

    def test_shop_filter_and_override(self):
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY, [5])
        lines = store.get_lines(run_id)
        self.assertEqual({l["shop_name"] for l in lines}, {"Strathfield"})
        l = next(x for x in lines if x["state"] == "draft")
        engine.create_orders([l["id"]], {l["id"]: 3 * (l["purchase_factor"] or 1)})
        po = next(iter(DemoGateway.instance().pos.values()))
        self.assertEqual(po["lines"][l["product_id"]][0], 3)
        self.assertEqual(store.last_ordered_to(5), TODAY.isoformat())

    def test_assign_vendor_is_remembered(self):
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY, [4])
        l = next(x for x in store.get_lines(run_id) if x["state"] == "no_vendor")
        out = engine.assign(run_id, l["product_id"], vendor_id=12)
        self.assertTrue(all(x["state"] == "draft" and x["vendor_name"] == "Crazyparts" for x in out))
        res, _ = engine.create_orders([l["id"]], {})
        self.assertEqual(res[0][2], "Crazyparts")
        # 다른 기간·매장 조회에도 자동 적용
        run2 = engine.run_lookup(TODAY - timedelta(days=60), TODAY - timedelta(days=31), [5, 6])
        same = [x for x in store.get_lines(run2) if x["product_id"] == l["product_id"] and x["used_qty"] > 0]
        self.assertTrue(same)
        self.assertTrue(all(x["vendor_name"] == "Crazyparts" and x["state"] == "draft" and x["pref"] for x in same))

    def test_exclude_and_clear(self):
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY)
        l = next(x for x in store.get_lines(run_id) if x["state"] == "draft" and x["default_code"] == "CASE-IP15")
        engine.assign(run_id, l["product_id"], exclude=True)
        self.assertTrue(all(x["state"] == "excluded" for x in store.get_run_lines_for_product(run_id, l["product_id"])))
        res, _ = engine.create_orders([l["id"]], {})
        self.assertEqual(res, [])  # 제외된 품목은 발주 안 됨
        run2 = engine.run_lookup(TODAY - timedelta(days=10), TODAY)
        self.assertTrue(all(x["state"] == "excluded" for x in store.get_lines(run2) if x["product_id"] == l["product_id"]))
        engine.assign(run2, l["product_id"], clear=True)
        back = store.get_run_lines_for_product(run2, l["product_id"])
        self.assertTrue(all(x["state"] == "draft" and x["vendor_name"] == "Accessory Hub AU" for x in back))
        self.assertTrue(all(x["purchase_factor"] == 10 for x in back))  # Odoo 구매단위 복원

    def test_override_vendor_uses_base_unit(self):
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY, [6])
        l = next(x for x in store.get_lines(run_id) if x["default_code"] == "CASE-IP15" and x["state"] == "draft")
        out = engine.assign(run_id, l["product_id"], vendor_id=12)[0]
        self.assertEqual(out["purchase_factor"], 1.0)
        self.assertEqual(out["qty_to_order"], l["used_qty"])  # 묶음 올림 없이 사용량 그대로

    def test_vendor_list_and_sku(self):
        vendors = engine.vendor_choices()
        names = {v["name"]: v for v in vendors}
        self.assertIn("Mobile Mall", names)
        self.assertEqual(names["Mobile Mall"]["cart_mode"], "amasty_csv")      # 이름으로 사이트 기본값
        self.assertIn("{sku}", names["Crazyparts"]["search_url"])
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY, [4])
        l = next(x for x in store.get_lines(run_id) if x["state"] == "draft")
        self.assertEqual(l["vendor_sku"], "V-" + l["default_code"])          # 공급업체 가격표 코드
        out = engine.assign(run_id, l["product_id"], vendor_id=13)[0]
        self.assertEqual(out["vendor_sku"], l["default_code"])                # 코드 없으면 내부코드

    def test_cart_csv(self):
        from app import server
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY)
        l = next(x for x in store.get_lines(run_id) if x["default_code"] == "CASE-IP15" and x["state"] == "draft")
        items = server.cart_items(run_id, l["vendor_id"])
        case = next(i for i in items if i["sku"] == "V-CASE-IP15")
        total = sum(x["qty_to_order"] for x in store.get_lines(run_id)
                    if x["product_id"] == l["product_id"] and x["state"] == "draft") / 10
        self.assertEqual(case["qty"], total)                                   # 매장 합산, 10개 묶음 단위
        got = {}
        body = server.cart_csv({"run": str(run_id), "vendor": str(l["vendor_id"])},
                               lambda st, h: got.update(status=st, headers=dict(h)))[0].decode()
        self.assertTrue(body.startswith("sku,qty"))
        self.assertIn(f"V-CASE-IP15,{int(total)}", body)

    def test_out_of_stock_list(self):
        from app import server
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY)
        l = next(x for x in store.get_lines(run_id) if x["state"] == "draft")
        engine.mark_oos(l["id"])
        got = store.get_lines_by_ids([l["id"]])[0]
        self.assertEqual(got["state"], "oos")                          # 이번 발주에서 빠짐
        o = store.open_oos_by_line(l["id"])
        self.assertAlmostEqual(o["qty"], l["qty_to_order"])
        res, _ = engine.create_orders([l["id"]], {})
        self.assertEqual(res, [])                                       # 품절은 RFQ에 안 들어감
        self.assertNotIn(l["product_id"], [i["product_id"] for i in server.cart_items(run_id, l["vendor_id"], l["shop_id"])])
        oos_items = server.cart_items(0, l["vendor_id"], oos=True)
        self.assertEqual(oos_items[0]["product_id"], l["product_id"])  # 품절 목록 장바구니
        self.assertIn("품절 목록", server.view_oos({}))
        with self.assertRaises(Exception):
            engine.mark_oos(l["id"])                                    # 중복 방지
        engine.undo_oos(o["id"])
        self.assertEqual(store.get_lines_by_ids([l["id"]])[0]["state"], "draft")
        self.assertEqual(store.list_oos(), [])

    def test_views_render(self):
        from app import server
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY)
        html_ = server.view_home({"run": str(run_id)})
        self.assertIn('class="shop"', html_)
        self.assertIn("모두 접기", html_)
        for v in engine.vendor_choices():
            store.upsert_vendor(v["partner_id"], v["name"], website="https://example.test/", cart_mode="woo_link")
        l = next(x for x in store.get_lines(run_id) if x["state"] == "draft")
        store.set_site_product(l["vendor_id"], l["product_id"], 55, "Site item", "https://example.test/product/x", "simple", 0.9)
        page_ = server.view_cart({"run": str(run_id), "vendor": str(l["vendor_id"])})
        self.assertIn("add-to-cart=55", page_)
        self.assertIn("자동 담기 시작", page_)

    def test_site_matching(self):
        from app import vendor_sites
        orig = vendor_sites.woo_search
        vendor_sites.woo_search = lambda site, q, per_page=6: [
            {"id": 1, "name": "Budi DC197T20H 2m USB-A to C cable", "url": "u1", "type": "simple", "in_stock": True, "sku": ""},
            {"id": 2, "name": "Some other cable", "url": "u2", "type": "simple", "in_stock": True, "sku": ""}]
        try:
            best, cands = vendor_sites.woo_match("https://x.test", "[l14ss029] Budi DC197T20H 2m USB-A to C cable")
        finally:
            vendor_sites.woo_search = orig
        self.assertEqual(best["id"], 1)
        self.assertEqual(vendor_sites.woo_add_url("https://x.test/shop", 1, 2.0), "https://x.test/?add-to-cart=1&quantity=2")

    def test_vendor_template_files(self):
        from app import server
        run_id = engine.run_lookup(TODAY - timedelta(days=30), TODAY)
        l = next(x for x in store.get_lines(run_id) if x["state"] == "draft")
        vid = l["vendor_id"]
        q = {"run": str(run_id), "vendor": str(vid)}
        call = lambda qq: server.cart_csv(qq, lambda st, h: None)[0].decode()  # noqa: E731
        store.upsert_vendor(vid, "Crazyparts", cart_mode="crazy_csv")
        crazy = call(q).splitlines()
        self.assertEqual(crazy[0], "SKU,UPC,Quantity")
        sku, upc, qty = crazy[1].split(",")
        self.assertEqual(upc, "")
        self.assertTrue(qty.isdigit() and int(qty) > 0)                 # 정수, 0보다 큼
        store.upsert_vendor(vid, "Mobile Mall", cart_mode="amasty_csv")
        self.assertEqual(call(q).splitlines()[0], "sku,qty,option1,option2,option3")
        x = call({**q, "fmt": "xml"})
        self.assertTrue(x.startswith('<?xml version="1.0"?>\n<items>'))
        self.assertIn("<item>\n        <sku>", x)
        import xml.etree.ElementTree as ET
        items = ET.fromstring(x).findall("item")
        self.assertEqual(len(items), len(crazy) - 1)
        # 마지막 조회 결과 유지
        self.assertIn(f'const RUN={run_id}', server.view_home({}))

    def test_updater_install_and_launcher(self):
        import io
        import json as _json
        import zipfile
        from app import updater
        import launcher
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("app/__init__.py", "")
            z.writestr("app/version.py", 'VERSION = "99.0.0"\nLAUNCHER_API = 1\n')
        updater.install_zip(buf.getvalue(), "99.0.0")
        cur = _json.load(open(os.path.join(store.DATA_DIR, "code", "current.json")))
        self.assertEqual(cur["version"], "99.0.0")
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../evil.py", "x")
        with self.assertRaises(RuntimeError):
            updater.install_zip(bad.getvalue(), "99.0.1")          # 경로 탈출 막기
        import sys as _sys
        saved_path, saved_mods = list(_sys.path), {k: v for k, v in _sys.modules.items() if k == "app" or k.startswith("app.")}
        try:
            path = launcher._pick_updated_code()                    # 더 새 코드 → 그 폴더를 먼저 읽음
            self.assertTrue(path and path.endswith("99.0.0"))
            from app import version as v2
            self.assertEqual(v2.VERSION, "99.0.0")
        finally:
            _sys.path[:] = saved_path
            launcher._purge_app_modules()
            _sys.modules.update(saved_mods)
        launcher._mark_failed("boom")
        self.assertIsNone(launcher._pick_updated_code())           # 실패 표시된 업데이트는 건너뜀
        self.assertGreater(updater.parse_version("1.10.0"), updater.parse_version("1.9.9"))

    def test_scheduled_run_from_last_order(self):
        s = store.load_settings()
        s.update(schedule_create_po=True, repair_categ_ids=[2], accessory_categ_ids=[3])
        store.save_settings(s)
        engine.scheduled_run(s)
        self.assertEqual({store.last_ordered_to(i) for i in (4, 5, 6)} - {None}, {YDAY.isoformat()})
        n = len(DemoGateway.instance().pos)
        engine.scheduled_run(s)  # 같은 날 다시 → 새 발주 없음
        self.assertEqual(len(DemoGateway.instance().pos), n)


class RecordingGateway(OdooGateway):
    def __init__(self, responses):
        super().__init__("https://x.example.com/odoo", "KEY")
        self.calls, self.responses = [], responses

    def call(self, model, method, **params):
        json.dumps(params)
        self.calls.append((model, method, params))
        r = self.responses.get((model, method), [])
        return r(params) if callable(r) else r


class TestGatewayRequests(unittest.TestCase):
    def test_create_rfq_payload(self):
        gw = RecordingGateway({("purchase.order", "create"): [77],
                               ("purchase.order", "search_read"): [{"id": 77, "name": "P00077"}]})
        self.assertEqual(gw.base, "https://x.example.com")
        po_id, name = gw.create_rfq(5, 40, "AUTO-REORDER Melbourne 2026-12-01~2026-12-12",
                                    [{"product_id": 1, "qty": 2, "uom_id": 1}])
        self.assertEqual((po_id, name), (77, "P00077"))
        vals = next(c for c in gw.calls if c[1] == "create")[2]["vals_list"][0]
        self.assertEqual(vals["picking_type_id"], 40)
        self.assertEqual(vals["order_line"], [[0, 0, {"product_id": 1, "product_qty": 2, "product_uom_id": 1}]])

    def test_usage_query_domains(self):
        gw = RecordingGateway({("stock.move", "search_read"): []})
        gw.get_usage_moves([29, 45], "2026-12-01 00:00:00", "2026-12-02 00:00:00", {15, 17})
        domains = [c[2]["domain"] for c in gw.calls]
        self.assertEqual(len(domains), 4)  # 판매, 판매반품, 수리, 수리반품
        self.assertIn(("location_id", "child_of", [29, 45]), domains[0])
        self.assertIn(("location_dest_id.usage", "=", "customer"), domains[0])
        self.assertIn(("location_dest_id", "child_of", [29, 45]), domains[1])


class TestPawnitMatch(unittest.TestCase):
    """포닛 설명 → SKU 추천 (작은 가짜 카탈로그로)."""

    def setUp(self):
        from app import pawnit_match as pm
        self.pm = pm
        vals = [{"id": 1, "name": "256GB", "attribute_id": [9, "storage"]},
                {"id": 2, "name": "128GB", "attribute_id": [9, "storage"]},
                {"id": 3, "name": "Silver", "attribute_id": [1, "color"]},
                {"id": 4, "name": "Cosmic Orange", "attribute_id": [1, "color"]},
                {"id": 5, "name": "Onyx Black", "attribute_id": [1, "color"]},
                {"id": 6, "name": "S", "attribute_id": [10, "condition"]},
                {"id": 7, "name": "A", "attribute_id": [10, "condition"]}]
        tm = [{"id": 10, "name": "iPhone 17 Pro Max"}, {"id": 11, "name": "iPhone 17 Pro"},
              {"id": 12, "name": "Galaxy S25"}]
        lines = [{"product_tmpl_id": [10, ""], "attribute_id": [9, "storage"], "value_ids": [1, 2]},
                 {"product_tmpl_id": [10, ""], "attribute_id": [1, "color"], "value_ids": [3, 4]},
                 {"product_tmpl_id": [10, ""], "attribute_id": [10, "condition"], "value_ids": [6, 7]},
                 {"product_tmpl_id": [11, ""], "attribute_id": [9, "storage"], "value_ids": [1, 2]},
                 {"product_tmpl_id": [11, ""], "attribute_id": [1, "color"], "value_ids": [3, 4]},
                 {"product_tmpl_id": [11, ""], "attribute_id": [10, "condition"], "value_ids": [6, 7]},
                 {"product_tmpl_id": [12, ""], "attribute_id": [9, "storage"], "value_ids": [1, 2]},
                 {"product_tmpl_id": [12, ""], "attribute_id": [1, "color"], "value_ids": [3, 5]},
                 {"product_tmpl_id": [12, ""], "attribute_id": [10, "condition"], "value_ids": [6, 7]}]
        self.cat = pm.Catalog(tm, lines, vals)
        hist = []
        for n in range(4):   # 사장님이 17 Pro Max WHITE를 Silver로 고른 기록
            hist.append({"item_description": f"APPLE IPHONE 17 PRO MAX 256GB WHITE IMEI:35{n}1234567890 S / 100% TESTED",
                         "product_tmpl_id": [10, ""], "attribute_value_ids": [1, 3, 6]})
            hist.append({"item_description": f"APPLE 256GB ORANGE IPHONE 17PRO IMEI:35{n}9876543210 A / 90% TESTED",
                         "product_tmpl_id": [11, ""], "attribute_value_ids": [1, 4, 7]})
            hist.append({"item_description": f"SAMSUNG GALAXY S25 MOBILE PHONE 256GB SILVER IMEI:35{n}555 A/100 TESTED",
                         "product_tmpl_id": [12, ""], "attribute_value_ids": [1, 3, 7]})
        self.hist = pm.History(hist, self.cat)

    def test_parsers(self):
        pm = self.pm
        self.assertEqual(pm.find_battery("A / 89% TESTED")[0], 89)
        self.assertEqual(pm.find_battery("GRAPHITE A/100 TESTED")[0], 100)
        self.assertEqual(pm.find_battery("MAC:XX 90/B 256GB")[0], 90)
        self.assertIsNone(pm.find_battery("IMEI:356642150404035 MAC:10A2D3C5E637 85 TESTED")[0])
        self.assertEqual(pm.find_grades("WHITE S / 100% TESTED"), ["S"])
        self.assertEqual(pm.find_grades("S/N:ABC123 B/ 85%"), ["B"])
        self.assertEqual(pm.find_storages("MACBOOK 256G / 8G"), ["256GB", "8GB"])
        self.assertIn("CAMERA GLASS", pm.repair_notes("B/ 85%/ CAMERA GLASS NEED TO BE CHANGED TESTED"))

    def test_learned_color_and_sure(self):
        r = self.pm.analyse({"item_description": "APPLE IPHONE 17 PRO MAX 256GB WHITE IMEI:359999 S / 100% TESTED"},
                            self.cat, self.hist)
        self.assertEqual(r["tmpl_id"], 10)
        self.assertEqual(r["values"]["color"]["name"], "Silver")      # WHITE → Silver (기록에서 배움)
        self.assertTrue(r["sure"])

    def test_black_to_onyx_black(self):
        r = self.pm.analyse({"item_description": "SAMSUNG GALAXY S25 MOBILE PHONE 128GB BLACK IMEI:351 A/95 TESTED"},
                            self.cat, self.hist)
        self.assertEqual(r["values"]["color"]["name"], "Onyx Black")
        self.assertTrue(r["sure"])

    def test_missing_battery_is_not_sure(self):
        r = self.pm.analyse({"item_description": "APPLE IPHONE 17 PRO MAX 256GB WHITE IMEI:359999 S TESTED"},
                            self.cat, self.hist)
        self.assertIn("배터리", r["missing"])
        self.assertFalse(r["sure"])

    def test_samsung_battery_optional(self):
        r = self.pm.analyse({"item_description": "SAMSUNG GALAXY S25 MOBILE PHONE 256GB SILVER IMEI:351 A TESTED"},
                            self.cat, self.hist)
        self.assertNotIn("배터리", r["missing"])
        self.assertTrue(r["sure"])

    def test_receipt_defaults(self):
        fresh()
        s = store.load_settings()
        self.assertTrue(s["pawnit_auto"] and s["pawnit_receipt"])
        self.assertEqual(s["pawnit_receipt_sites"], ["PE"])
        s["pawnit_receipt"] = False
        store.save_settings(s)
        self.assertFalse(store.load_settings()["pawnit_receipt"])     # 한 번 끄면 계속 꺼짐

    def test_repo_url_cleanup(self):
        from app import updater
        for v in ("https://github.com/A/B/releases/tag/v1.0.1", "A/B", "github.com/A/B.git", " https://github.com/A/B/ "):
            self.assertEqual(updater.clean_repo(v), "A/B")

    def test_repair_codes(self):
        rc = self.pm.repair_codes
        self.assertEqual(rc("IPHONE 12 B 72% BATTERY NEEDS TO BE REPLACED TESTED", 72), ["가배"])
        self.assertEqual(rc("IPHONE 12 B 90% TESTED", 80), ["가배"])            # 80% 이하
        self.assertEqual(rc("IPHONE 12 B 81% TESTED", 81), [])
        self.assertEqual(rc("C / 89% / BACK NEED TO BE CHANGE TESTED", 89), ["가백"])
        self.assertEqual(rc("B NEED NEW BATTERY AND SCREEN TESTED", None), ["가액", "가배"])
        self.assertEqual(rc("C 86% CAMERA AND SCREEN NEED TO BE REPLACED / 70% BATTERY", 70), ["가액", "가배", "가카"])
        self.assertEqual(rc("IMEI:351234567 MAC:BACK12 A 100% TESTED", 100), [])   # IMEI·MAC 안의 글자는 무시
        self.assertEqual(self.pm.find_battery("GALAXY TAB S6 LITE BLACK S / 64GB / WIFI TESTED")[0], None)
        self.assertEqual(self.pm.find_battery("IPHONE 13 A/100 TESTED")[0], 100)
        self.assertEqual(self.pm.save_battery(72, ["가배"]), 100)
        self.assertEqual(self.pm.save_battery(92, ["가액"]), 92)
        self.assertEqual(self.pm.merge_note("No. 백", ["가배"]), "No. 백, 가배")
        self.assertEqual(self.pm.merge_note("가베", ["가배"]), "가베")

    def test_pro_vs_pro_max(self):
        r = self.pm.analyse({"item_description": "APPLE 128GB ORANGE IPHONE 17PRO IMEI:3512 A / 91% TESTED"},
                            self.cat, self.hist)
        self.assertEqual(r["tmpl_id"], 11)
        self.assertEqual(r["values"]["storage"]["name"], "128GB")

    def test_pawnit_page_and_notifications(self):
        fresh()
        from app import server
        run = store.create_pawnit_run("preview", False)
        store.add_pawnit_item(run, {"item_id": 1, "name": "PE-1", "site_code": "PE", "staff": "JC",
                                    "description": "X", "status": "pending", "vals": "{}", "missing": "배터리",
                                    "checks": "", "repair": ""})
        store.finish_pawnit_run(run)
        store.add_notification("포닛 입고 처리 결과", "확인 필요 1건", "warn", "/pawnit")
        html = server.pawnit_views.view_pawnit({})
        self.assertIn("PE-1", html)
        self.assertIn("누락: 배터리", html)
        self.assertIn("확인 필요 1건", html)          # 알림 막대
        server.pawnit_views.view_notifications({})
        self.assertEqual(store.unread_notifications(), [])
        self.assertEqual(store.staff_missing_stats()["JC"]["missing"], 1)


class MarketTests(unittest.TestCase):
    PASTE = """Your listings
iPhone 15 Pro 128GB
AU$899
Active · Listed on 12/12
1,204 clicks on listing
Mark as sold
Boost listing
Share
Galaxy S24 256GB
$650
Active
1 click on listing
Mark as sold
iPad Air
$400
Clicks on listing
2.5K
"""

    def setUp(self):
        from unittest import mock
        from app import market, secretbox
        fresh()
        self.M, box = market, {}

        def save(v, ref=""):
            ref = ref or f"t{len(box)}"
            box[ref] = v
            return ref
        self.box = box
        for name, fn in (("save", save), ("load", lambda r: box.get(r, "")), ("delete", lambda r: box.pop(r, None))):
            p = mock.patch.object(secretbox, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def test_parse(self):
        got = [(x["title"], x["price"], x["clicks"]) for x in self.M.parse_listings(self.PASTE)]
        self.assertEqual(got, [("iPhone 15 Pro 128GB", "AU$899", 1204), ("Galaxy S24 256GB", "$650", 1), ("iPad Air", "$400", 2500)])
        self.assertEqual(self.M.parse_listings("hello\n$5"), [])

    def test_account_flow(self):
        M = self.M
        a = M.save_account(None, "A", "a@example.com", "pw-1", "")
        with open(os.path.join(store.DATA_DIR, "reorder_v2.db"), "rb") as f:
            self.assertNotIn(b"pw-1", f.read())
        M.save_account(a, "A2", "a@example.com", "", "")          # 비워 두면 비밀번호 유지
        self.assertEqual(M.password(a), "pw-1")
        M.add_check(a, "ok", "yes", "", listings=M.parse_listings(self.PASTE))
        M.add_check(a, "warn", "no", "제한", listings=M.parse_listings(self.PASTE.replace("1,204", "1,214")))
        acc = M.get_account(a)
        self.assertEqual((acc["health"], acc["ads"], acc["clicks"], acc["delta"]), ("warn", "no", 3715, 10))
        self.assertEqual(M.latest_listings(a)[1][1]["delta"], 10)
        M.delete_account(a)
        self.assertEqual((M.list_accounts(), self.box), ([], {}))


class SecretBoxTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows 암호화 시험")
    def test_windows_roundtrip(self):
        from app import secretbox
        ref = secretbox.save('p"w 한글')
        self.assertTrue(ref.startswith("win:"))
        self.assertEqual(secretbox.load(ref), 'p"w 한글')


if __name__ == "__main__":
    unittest.main()


class ModelTokenTests(unittest.TestCase):
    def test_s_prefix_and_percent(self):
        from app import pawnit_match as pm
        self.assertIn("S24", pm.tokens("SAMSUNG S24 MOBILE PHONE 256GB BLACK N OPEN"))
        self.assertNotIn("%", pm.tokens("APPLE IPHONE 17 256GB LAVENDER A/ 97% TESTED"))
        self.assertFalse(pm._brand_ok("APPLE IPAD A16 128GB PINK", "Galaxy A16"))
        self.assertTrue(pm._brand_ok("APPLE IPHONE 17 256GB", "iPhone 17"))



class ReceiveTests(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_order_and_receive_demo(self):
        self.assertTrue(store.DEFAULT_SETTINGS["auto_receive"])
        gw = DemoGateway.instance()
        run_id = engine.run_lookup(TODAY - timedelta(days=14), YDAY)
        drafts = [l for l in store.get_lines(run_id) if l["state"] == "draft"]
        res, skipped = engine.create_orders([l["id"] for l in drafts[:2]], {}, receive=True)
        self.assertTrue(res)
        self.assertFalse(skipped)
        self.assertTrue(all(r[4].startswith("입고 완료") for r in res))
        self.assertTrue(all(p["state"] == "received" for p in gw.pos.values()))
