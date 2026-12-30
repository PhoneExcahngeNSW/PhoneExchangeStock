"""데모 데이터와 가짜 Odoo로 전체 흐름을 검사한다. 실행: python3 -m unittest discover -s tests"""
import json
import os
import sqlite3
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
    # 파일을 지우지 않고 비운다 (Windows는 열려 있는 파일을 지울 수 없다)
    c = sqlite3.connect(os.path.join(store.DATA_DIR, "reorder_v2.db"))
    names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for n in names:
        c.execute(f"DELETE FROM {n}" if n.startswith("sqlite_") else f"DROP TABLE {n}")
    c.commit()
    c.close()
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

    def test_update_notice(self):
        from unittest import mock
        from app import updater
        calls, new = [], {"error": None, "newer": True, "current": "1.0.0", "latest": "1.0.1", "can_update": True, "page": "p"}

        def check(s, force=False):
            calls.append(1)
            updater._state.update(checked_at=updater.time.time(), result=self.res)
            return self.res
        s = store.load_settings()
        s.update(update_repo="A/B", update_auto_check=True)
        store.save_settings(s)
        with mock.patch.object(updater, "check", check), mock.patch.dict(updater._state, {"checked_at": 0, "result": None}):
            self.res = new
            self.assertEqual([updater.notice()["latest"], updater.notice()["latest"], len(calls)], ["1.0.1", "1.0.1", 1])   # 방금 확인했으면 다시 묻지 않는다
            updater._state["checked_at"] -= updater.RECHECK + 1
            self.res = {**new, "newer": False}
            self.assertEqual((updater.notice(), len(calls)), ({}, 2))
            updater._state["checked_at"] = 0
            self.res = {**new, "error": "끊김"}
            self.assertEqual(updater.notice(), {})
            store.save_settings({**s, "update_auto_check": False})
            self.assertEqual((updater.notice(), len(calls)), ({}, 3))
        store.save_settings(dict(store.DEFAULT_SETTINGS))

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


class AdsTests(unittest.TestCase):
    @staticmethod
    def html():
        def v(i, size, color, grade, price):
            return {"id": i, "pricelistFixedPrice": price, "attributes": [
                {"attribute": "storage", "displayValue": size}, {"attribute": "color", "displayValue": color},
                {"attribute": "condition", "displayValue": grade}]}
        data = {"iPhone 13 Mini": [v(1, "128GB", "Starlight", "D", 419), v(2, "128GB", "Pink", "C", 449), v(3, "128GB", "Pink", "F", 0)],
                "Galaxy S26": [v(4, "256GB", "Black", "D", 929), v(5, "256GB", "White", "S", 1089), v(6, "256GB", "Black", "F", 0)]}
        data["iPhone 13 Mini"][1]["attributes"][0] = "$6:props:data:iPhone 13 Mini:0:attributes:0"     # 앞의 값을 가리키는 것
        text = '6:["$","$L10",null,{"data":' + json.dumps(data) + "}]"
        return ('<script>self.__next_f.push([1,"x SellingProductsContainer "])</script><script>self.__next_f.push([1,'
                + json.dumps(text) + "])</script>")

    def setUp(self):
        from unittest import mock
        from app import ads
        fresh()
        self.A = ads
        pages = {"/sell/5/25": self.html(), "/api/stock/25": json.dumps({"availableMap": {"1": 1, "2": 3, "3": 2, "5": 1, "6": 1, "99": 4}})}
        p = mock.patch.object(ads, "_get", pages.__getitem__)
        p.start()
        self.addCleanup(p.stop)
        ads.refresh()

    def photo(self, n):
        import base64
        return base64.b64encode(b"\xff\xd8\xff" + bytes([n]) * 50).decode()

    def test_stock_order_and_price(self):
        got = [(g["model"], g["qty"], g["items"][0]["price"], g["items"][0]["grade"]) for g in self.A.snapshot()["models"]]
        # 품절인 D등급 929가 아니라 재고가 있는 S등급 1089
        self.assertEqual(got, [("iPhone 13 Mini", 4, 419, "D"), ("Galaxy S26", 1, 1089, "S")])

    def test_save_photos(self):
        from unittest import mock
        A, home = self.A, tempfile.mkdtemp()
        ad = A.create_ad("iPhone 13 Mini")
        with mock.patch.object(A, "downloads_dir", lambda: home):
            with self.assertRaises(ValueError):
                A.save_photos(ad)
            A.add_photo(ad, self.photo(1), "0" * 64)
            second = A.add_photo(ad, self.photo(2), "f" * 64)
            path, n = A.save_photos(ad)
            self.assertEqual((n, sorted(os.listdir(path))), (2, ["photo-1.jpg", "photo-2.jpg"]))
            open(os.path.join(path, "mine.jpg"), "w").close()
            A.remove_photo(second)                              # 뺀 사진은 저장 폴더에서도 사라지고, 다른 파일은 그대로
            A.save_photos(ad)
            self.assertEqual(sorted(os.listdir(path)), ["mine.jpg", "photo-1.jpg"])

    def test_phone_without_price(self):
        A = self.A
        cat = A.parse_catalog(self.html())
        cat["2"]["price"] = 0
        g = A.group_stock(cat, {"1": 1, "2": 9, "3": 1})[0]
        self.assertEqual((g["qty"], [i["price"] for i in g["items"]]), (10, [419, 0]))     # 수량에는 넣고, 가격 있는 것을 먼저
        self.assertNotIn("$0", A.write_ad(g)["body"])
        g = A.group_stock(cat, {"2": 9})[0]
        self.assertIn(A.NO_PRICE, A.write_ad(g)["body"])
        self.assertEqual(A.price_text(0), "직접 입력")

    def test_ad_text(self):
        a = self.A.write_ad(self.A.snapshot()["models"][0])
        g = self.A.snapshot()["models"][0]
        for style in range(400):                                  # 어떤 글이 나와도 물건·가격·등급이 맞고 규정 확인을 통과
            a = self.A.write_ad(g, style=style)
            for word in ("Apple iPhone 13 Mini 128GB", "Starlight", "Fair"):
                self.assertIn(word, a["title"])
                self.assertIn(word, a["body"])
            self.assertIn("$419", a["body"])
            self.assertIn("Strathfield", a["body"])
            self.assertNotRegex(a["title"] + a["body"], r"[{}]|None|\(\)|  |\n\n\n")
            self.assertEqual(self.A.check_ad(a["title"], a["body"], a["price"], "D"), [])
        self.assertTrue(self.A.write_ad(g, "My footer")["body"].endswith("My footer"))
        for bad in ("see www.example.com", "call 0412 345 678", "100% guaranteed", "replica"):
            self.assertTrue(self.A.check_ad("t", bad, 5), bad)
        self.assertTrue(self.A.check_ad("t", "ok", 1))

    def test_bodies_differ(self):
        from app.ad_text import overlap
        A = self.A
        ids = [A.create_ad("iPhone 13 Mini") for _ in range(10)]       # 가장 불리한 경우: 같은 물건
        bodies = [A.get_ad(i)["body"] for i in ids]
        worst = max(overlap(a, b) for i, a in enumerate(bodies) for b in bodies[:i])
        self.assertLess(worst, 0.75)
        A.save_ad(ids[0], "t", "내가 쓴 글", 400, None, "x")
        A.rewrite(ids[0])
        ad = A.get_ad(ids[0])
        self.assertIn("$400", ad["body"])                              # 직접 넣은 가격과 태그는 그대로
        self.assertEqual((ad["price"], ad["tags"]), (400, "x"))
        with A._db() as c:
            c.execute("UPDATE fb_ads SET posted_at='x' WHERE id=?", (ids[1],))
        old = A.get_ad(ids[1])["body"]
        self.assertEqual(A.rewrite_all(), (9, 0))
        self.assertEqual(A.get_ad(ids[1])["body"], old)
        with self.assertRaises(ValueError):
            A.rewrite(ids[1])

    class Odoo:
        """기기 셋: 하나는 예약됨, 하나는 F등급."""
        def search_read(self, model, domain, fields, order=None, limit=None):
            if model == "stock.quant":
                return [{"product_id": [i, n], "lot_id": [lot, f"35000000{lot}"], "reserved_quantity": r} for i, n, lot, r in (
                    (1, "[A] iPhone 13 Mini (128GB, Starlight, D)", 1001, 0), (7, "[B] Apple Watch Ultra 3 (Black, B)", 1002, 0),
                    (2, "[C] iPhone 13 Mini (128GB, Pink, C)", 1003, 1), (3, "[D] iPhone 13 Mini (128GB, Pink, F)", 1004, 0))]
            if model == "ir.attachment":
                return [{"id": 50 + i, "res_id": 1001 + i // 2} for i in range(8)]
            return [{"product_id": [i, ""], "fixed_price": p} for i, p in ((1, 419), (7, 1289), (2, 449), (3, 0))]

    def test_generate(self):
        A = self.A
        A.refresh(self.Odoo())
        self.assertEqual([d["lot"] for d in A.snapshot()["devices"]], [1001, 1002])
        self.assertEqual(A.list_ads(), [])                        # 누르기 전에는 만들지 않는다
        self.assertEqual([len(A.generate(1)), len(A.generate(5)), len(A.generate(1))], [1, 3, 0])
        self.assertEqual(sum(a["model"] == "Apple Watch Ultra 3" for a in A.list_ads()), 1)
        ads = list(reversed(A.list_ads()))
        self.assertEqual([(a["model"], a["lot"]) for a in ads],
                         [("iPhone 13 Mini", 1001), ("Galaxy S26", None), ("iPhone 13 Mini", None), ("Apple Watch Ultra 3", 1002)])
        self.assertEqual((ads[0]["todo"], ads[0]["tail"], ads[1]["stock"], ads[1]["price"]), ([50, 51], "1001", 1, 1089))
        self.assertNotIn("350000001001", ads[0]["title"] + ads[0]["body"])   # 광고에 IMEI를 적지 않는다
        for a in ads:
            self.assertEqual(A.check_ad(a["title"], a["body"], a["price"], a["grade"]), [])
        A.todo_done(ads[0]["id"], 50)
        self.assertEqual(A.get_ad(ads[0]["id"])["todo"], [51])

    def test_most_stock_first_even_without_photos(self):
        A = self.A
        snap = A.snapshot()
        snap["devices"] = [{"lot": 9, "tail": "0009", "id": "5", "model": "Galaxy S26", "storage": "256GB", "color": "White", "grade": "S",
                            "price": 1089, "qty": 1, "photos": [1]}]
        with open(A._snap(), "w", encoding="utf-8") as f:
            json.dump(snap, f)
        A.generate(2)
        self.assertEqual([(a["model"], a["lot"]) for a in reversed(A.list_ads())], [("iPhone 13 Mini", None), ("Galaxy S26", 9)])
        self.assertNotIn("actual device", A.get_ad(1)["body"])      # 사진이 없으면 실물 사진이라고 쓰지 않는다
        self.assertIn("actual device", A.get_ad(2)["body"])

    def test_one_in_batch_is_not_a_phone(self):
        A = self.A
        self.assertEqual(A.split_name("[X] Macbook Air (2025) 13.6-inch (M4: 8-core, 16GB, 512GB, Starlight, S)"),
                         ("MacBook Air (2025) 13.6-inch", "512GB", "M4: 8-core 16GB RAM Starlight", "S"))
        self.assertEqual(A.split_name("[X] Galaxy Watch7 (40mm, Green, LTE (eSIM), A)"), ("Galaxy Watch7", "", "40mm Green LTE (eSIM)", "A"))
        snap = A.snapshot()

        def dev(lot, model, price):
            return {"lot": lot, "tail": str(lot), "id": str(lot), "model": model, "storage": "256GB", "color": "Silver", "grade": "B",
                    "price": price, "qty": 1, "photos": []}
        snap["models"] = [{"model": f"iPhone {n}", "qty": 30 - n, "skipped": 0, "items": [
            {"id": str(n * 100 + k), "model": f"iPhone {n}", "storage": "", "color": "", "grade": "C", "price": 100, "qty": 1} for k in range(3)]}
            for n in range(11, 17)]
        snap["others"] = [dev(1, "Apple Watch Ultra 2", 969), dev(2, "iPad Air", 529), dev(3, "MacBook Neo", 0)]
        snap["lots"] = [1, 2, 3]
        with open(A._snap(), "w", encoding="utf-8") as f:
            json.dump(snap, f)
        accs = [A.market.save_account(None, f"계정{i}", "", "", "") for i in range(4)]
        self.assertEqual([len(A.generate(4)), len(A.generate(4)), len(A.generate(2))], [4, 4, 2])
        ads = list(reversed(A.list_ads()))
        self.assertEqual([[a["model"] for a in ads[i:j] if A.kind_of(a["model"])] for i, j in ((0, 4), (4, 8), (8, 10))],
                         [["MacBook Neo"], ["iPad Air"], []])
        self.assertEqual([a["account_id"] for a in ads[:4]], accs)
        mac = ads[3]
        self.assertIn(A.NO_PRICE, mac["body"])
        self.assertNotIn("actual device", mac["body"])
        with self.assertRaises(ValueError):                        # 가격 없이는 올렸다고 표시할 수 없다
            A.mark_posted(mac["id"])
        A.save_ad(mac["id"], mac["title"], mac["body"], 899, accs[3])
        mac = A.get_ad(mac["id"])
        self.assertIn("$899", mac["body"])
        self.assertEqual(mac["photos"], [])                         # 사진이 없어도 올렸다고 표시할 수 있다
        A.mark_posted(mac["id"])
        self.assertTrue(A.get_ad(mac["id"])["posted_at"])
        self.assertNotIn(A.NO_PRICE, mac["title"] + mac["body"])
        self.assertEqual((mac["stock"], mac["now"]), (1, 899))

    def test_tags(self):
        A = self.A
        self.assertEqual(A.make_tags("iPhone 14 Pro", "128GB", "Space Black", "B"),
                         ["iPhone 14 Pro", "iPhone 14 Pro 128GB", "iPhone", "Apple", "Mobile Phone", "Used Mobile Phone", "128GB", "Space Black",
                          "Strathfield", "Sydney"])
        self.assertNotIn("Mobile Phone", A.make_tags("Apple Watch Ultra 3", "", "Black", "B"))
        self.assertEqual(A.clean_tags("a, #b,, A\nc"), ["a", "b", "c"])

    def test_type_words(self):
        from app import typer

        class Fake:
            def __init__(self, titles, ok=True):
                self.titles, self.ok, self.log = titles, ok, []

            def allowed(self):
                return self.ok

            def front_title(self):
                return self.titles.pop(0) if len(self.titles) > 1 else self.titles[0]

            def copy(self, t):
                self.log.append(t)

            def paste(self):
                self.log.append("paste")

            def enter(self):
                self.log.append("enter")
        go = lambda f: typer.type_words(["a", "b"], f, lambda s: None)  # noqa: E731
        f = Fake(["Marketplace | Facebook"])
        self.assertEqual((go(f), f.log), (2, ["a", "paste", "enter", "b", "paste", "enter"]))
        # 단축키: 손을 뗀 뒤 한 번만 넣고, 시간이 지나면 끝난다
        f = Fake(["Facebook"])
        keys, now = [(False, True), (True, False), (True, False), (False, False), (False, True)], [0]
        f.hotkey = lambda: keys.pop(0) if len(keys) > 1 else keys[0]

        def tick(s):
            now[0] += 600
        h = typer.Hotkey(lambda: f, tick, lambda: now[0])
        h.ad, h.words, h._until = 7, ["a"], typer.ARMED_FOR
        h.run()
        self.assertEqual((f.log, h.count), (["a", "paste", "enter"], 1))
        for f, log in ((Fake(["Phone Exchange"]), []), (Fake(["Facebook"], ok=False), []),
                       (Fake(["Facebook", "Facebook", "Facebook", "메모"]), ["a", "paste", "enter", "b"])):   # 창이 바뀌면 멈춤
            with self.assertRaises(typer.TyperError):
                go(f)
            self.assertEqual(f.log, log)

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "Mac/Windows만")
    def test_typer_reads_front_window(self):
        from app import typer
        s = typer._system()
        self.assertIsInstance(s.front_title(), str)
        self.assertEqual([type(x) for x in s.hotkey()], [bool, bool])
        self.assertIsInstance(s.allowed(False) if sys.platform == "darwin" else s.allowed(), bool)

    def test_wording_changes(self):
        g = self.A.snapshot()["models"][0]
        self.assertEqual(len({self.A.write_ad(g, style=i)["body"] for i in range(16)}), 16)

    def test_note_in_odoo(self):
        from unittest import mock
        A, posts = self.A, []

        class Odoo(self.Odoo):
            down = False

            def search_read(self, model, domain, fields, order=None, limit=None):
                if model == "ir.attachment" and fields == ["name"]:
                    return [{"name": f"p{i}.jpg"} for i in domain[0][2]]
                return super().search_read(model, domain, fields, order, limit)

            def call(self, model, method, **kw):
                if self.down:
                    raise OSError("끊김")
                posts.append((model, method, kw["ids"], kw["body"]))
        gw = Odoo()
        A.refresh(gw)
        acc = A.market.save_account(None, "x", "", "", "")
        own, ad = A.create_ad("iPhone 13 Mini"), A.create_device_ad(1001)
        for i in (own, ad):
            A.save_ad(i, "t", "b", 419, acc)
        A.add_photo(own, self.photo(1), "0" * 64)                   # 직접 넣은 사진
        A.add_photo(ad, self.photo(2), "f" * 64, 50)                # Odoo 사진
        with mock.patch.object(A, "gateway", lambda: gw):
            self.assertFalse(A.note_odoo(ad))                       # 올리기 전에는 적지 않는다
            A.mark_posted(own)
            self.assertFalse(A.note_odoo(own))
            A.mark_posted(ad)
            gw.down = True
            with self.assertRaises(OSError):
                A.note_odoo(ad)
            self.assertEqual(A.get_ad(ad)["noted_at"], "")
            gw.down = False
            self.assertEqual([A.note_odoo(ad), A.note_odoo(ad)], [True, False])      # 두 번 적지 않는다
            self.assertEqual(posts[0][:3], ("stock.lot", "message_post", [1001]))
            self.assertRegex(posts[0][3], r"^Facebook에 사용함 \(\d{4}-\d\d-\d\d\): 사진 1장 - p50\.jpg$")
            A.mark_posted(ad, False)
            self.assertTrue(A.note_odoo(ad))
            self.assertIn("취소", posts[1][3])
            self.assertEqual(len(posts), 2)

    def test_photos_not_reused(self):
        A = self.A
        a, b = A.create_ad("iPhone 13 Mini"), A.create_ad("Galaxy S26")
        A.add_photo(a, self.photo(1), "0" * 64)
        with self.assertRaises(ValueError):                       # 거의 같은 사진
            A.add_photo(b, self.photo(2), "0" * 62 + "ff")
        A.add_photo(b, self.photo(3), "f" * 64)
        with self.assertRaises(ValueError):                       # 계정을 안 골랐음
            A.mark_posted(a)
        acc = A.market.save_account(None, "x", "", "", "")
        A.save_ad(a, "t", "b", 419, acc)
        A.mark_posted(a)
        dup = A.create_ad("iPhone 13 Mini")
        A.add_photo(dup, self.photo(4), "0f" * 32)
        A.save_ad(dup, "t", "b", 419, acc)
        with self.assertRaises(ValueError):                       # 한 대뿐인 물건을 두 번
            A.mark_posted(dup)
        A.delete_ad(a)
        with self.assertRaises(ValueError):                       # 지운 뒤에도 막음
            A.add_photo(b, self.photo(1), "0" * 64)
        self.assertFalse(os.path.exists(A.photo_dir(a)))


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

    def test_login_code(self):
        from app import totp
        M, key = self.M, "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"               # RFC 6238의 공개 시험 키
        self.assertEqual([totp.code(key, t)[0] for t in (59, 1111111109, 1234567890, 20000000000)], ["287082", "081804", "005924", "353130"])
        self.assertEqual(totp.code(key, 59)[1], 1)
        self.assertEqual(totp.clean_key("gezd gnbv gy3t qojq gezd gnbv gy3t qojq"), key)
        self.assertEqual(totp.clean_key(f"otpauth://totp/Facebook:x?secret={key}&issuer=Facebook"), key)
        for bad in ("123456", "1234 5678", "hello", "GEZDGNBVGY3TQOJ1"):
            with self.assertRaises(ValueError):
                totp.clean_key(bad)
        a = M.save_account(None, "A", "", "pw", "", "", key)
        self.assertRegex(M.login_code(a)[0], r"^\d{6}$")
        M.save_account(a, "A2", "", "", "")                                 # 비워 두면 그대로
        self.assertRegex(M.login_code(a)[0], r"^\d{6}$")
        with open(os.path.join(store.DATA_DIR, "reorder_v2.db"), "rb") as f:
            self.assertNotIn(key.encode(), f.read())
        M.save_account(a, "A2", "", "", "", clear_key=True)
        with self.assertRaises(ValueError):
            M.login_code(a)
        self.assertEqual(list(self.box.values()), ["pw"])
        M.save_account(a, "A2", "", "", "", "", key)
        M.delete_account(a)
        self.assertEqual(self.box, {})

    def test_chrome_profile(self):
        from unittest import mock
        M = self.M
        home = tempfile.mkdtemp()
        with open(os.path.join(home, "Local State"), "w", encoding="utf-8") as f:
            json.dump({"profile": {"info_cache": {"Profile 2": {"name": "b", "user_name": "b@example.com"}, "Default": {"name": "A"}}}}, f)
        exe = os.path.join(home, "Google Chrome")
        open(exe, "w").close()
        with mock.patch.object(M, "_chrome_data", lambda: home):
            self.assertEqual(M.chrome_profiles(), {"Default": "A", "Profile 2": "b (b@example.com)"})
            a = M.get_account(M.save_account(None, "x", "", "", "", "Profile 2"))
            self.assertEqual(M.browser_args(a, "u", [exe]), [exe, "--profile-directory=Profile 2", "u"])
            b = M.get_account(M.save_account(None, "y", "", "", ""))
            self.assertIn("--user-data-dir=" + M.profile_dir(b["id"]), M.browser_args(b, "u", [exe]))
            with self.assertRaises(ValueError):
                M.save_account(None, "z", "", "", "", "Profile 9")

    def test_old_database_upgrade(self):
        with store._db() as c:
            c.execute("CREATE TABLE fb_accounts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, secret TEXT DEFAULT '', "
                      "memo TEXT DEFAULT '', health TEXT DEFAULT 'unknown', ads TEXT DEFAULT 'unknown', issue TEXT DEFAULT '', "
                      "checked_at TEXT, created_at TEXT)")
            c.execute("INSERT INTO fb_accounts(name) VALUES ('old')")
        self.assertEqual([(a["name"], a["chrome"]) for a in self.M.list_accounts()], [("old", "")])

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
