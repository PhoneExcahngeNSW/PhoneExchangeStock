"""Odoo 19 외부 API(JSON-2) 연동.

POST {url}/json/2/{model}/{method}
Authorization: bearer <API key>, 인자는 모두 이름(named)으로 보냄.
"""
import json
import urllib.error
import urllib.request

from . import netssl

netssl.setup()   # 설치한 앱에서도 HTTPS 인증서가 있도록

PO_ORIGIN = "AUTO-REORDER"
PAGE = 2000


class OdooError(Exception):
    pass


class OdooGateway:
    def __init__(self, url, api_key, database="", company_id=None, timeout=90):
        if not url or not api_key:
            raise OdooError("Odoo 주소와 API 키를 설정에서 입력하세요.")
        self.base = url.rstrip("/")
        for suffix in ("/odoo", "/web"):
            if self.base.endswith(suffix):
                self.base = self.base[: -len(suffix)]
        self.api_key = api_key
        self.database = database
        self.company_id = int(company_id) if company_id else None
        self.timeout = timeout

    # ------------------------------------------------------------------
    def call(self, model, method, **params):
        if self.company_id:
            ctx = dict(params.pop("context", {}) or {})
            ctx.setdefault("allowed_company_ids", [self.company_id])
            params["context"] = ctx
        body = json.dumps(params).encode("utf-8")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": "bearer " + self.api_key,
            "User-Agent": "parts-reorder-app/2.0",
        }
        if self.database:
            headers["X-Odoo-Database"] = self.database
        req = urllib.request.Request(
            f"{self.base}/json/2/{model}/{method}", data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("message") or detail
            except ValueError:
                pass
            if e.code == 401:
                raise OdooError("API 키가 틀렸거나 만료되었습니다 (키는 최대 3개월). 새 키를 발급해 설정에 넣으세요.")
            if e.code == 403:
                raise OdooError(f"권한 없음: {model}.{method} — API 키 사용자에게 재고·구매 권한이 필요합니다. ({detail})")
            raise OdooError(f"Odoo 오류 {e.code} ({model}.{method}): {str(detail)[:300]}")
        except urllib.error.URLError as e:
            raise OdooError(f"Odoo 서버에 연결할 수 없습니다: {e.reason}")

    def search_read(self, model, domain, fields, order=None, page=PAGE, limit=None, context=None):
        base = {"domain": domain, "fields": fields}
        if order:
            base["order"] = order
        if context:
            base["context"] = context
        if limit:  # 몇 건만 필요할 때: 한 번만 요청
            return self.call(model, "search_read", limit=limit, **base)
        out, offset = [], 0
        while True:
            rows = self.call(model, "search_read", limit=page, offset=offset, **base)
            out.extend(rows)
            if len(rows) < page:
                return out
            offset += page

    # ------------------------------------------------------------------
    # 읽기
    # ------------------------------------------------------------------
    def whoami(self):
        ctx = self.call("res.users", "context_get")
        version = None
        try:
            req = urllib.request.Request(
                self.base + "/web/webclient/version_info", data=b'{"jsonrpc":"2.0","params":{}}',
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                version = json.loads(resp.read())["result"]["server_version"]
        except Exception:  # 버전 표시는 부가 정보
            pass
        companies = self.search_read("res.company", [], ["name"])
        return {"tz": ctx.get("tz"), "version": version, "companies": companies}

    def get_tz(self):
        return self.call("res.users", "context_get").get("tz") or "UTC"

    def get_categories(self):
        return self.search_read("product.category", [], ["complete_name", "parent_path"],
                                order="complete_name")

    def get_warehouses(self):
        dom = [("company_id", "=", self.company_id)] if self.company_id else []
        return self.search_read("stock.warehouse", dom, ["name", "code", "lot_stock_id", "in_type_id"])

    def get_internal_locations(self):
        return self.search_read("stock.location", [("usage", "=", "internal")],
                                ["complete_name", "parent_path"])

    def get_usage_moves(self, root_location_ids, since_utc, until_utc, categ_ids):
        """매장 로케이션에서 나간 사용분과 반품.

        반환: [{'product_id', 'location_id'(매장 쪽 로케이션), 'kind': sold|repair|return, 'qty'}]
        - sold  : 매장 → 고객(매장판매 Offline Sold, 온라인 Partners/Customers)
        - repair: 매장 → 생산(수리 부품 소모)
        - return: 고객/생산 → 매장 (반품·취소, 차감)
        """
        roots = list(root_location_ids)
        base = [("state", "=", "done"), ("date", ">=", since_utc), ("date", "<", until_utc),
                ("product_id.categ_id", "child_of", list(categ_ids))]
        fields = ["product_id", "location_id", "location_dest_id", "product_qty"]
        out = []
        for usage, kind in (("customer", "sold"), ("production", "repair")):
            for m in self.search_read("stock.move", base + [
                    ("location_id", "child_of", roots), ("location_dest_id.usage", "=", usage)], fields):
                out.append({"product_id": m["product_id"][0], "location_id": m["location_id"][0],
                            "kind": kind, "qty": m["product_qty"]})
            for m in self.search_read("stock.move", base + [
                    ("location_id.usage", "=", usage), ("location_dest_id", "child_of", roots)], fields):
                out.append({"product_id": m["product_id"][0], "location_id": m["location_dest_id"][0],
                            "kind": "return", "qty": m["product_qty"]})
        return out

    def get_products(self, product_ids):
        if not product_ids:
            return []
        return self.search_read("product.product", [("id", "in", list(product_ids))], [
            "display_name", "default_code", "categ_id", "uom_id", "seller_ids", "is_storable"],
            context={"active_test": False})

    def get_stock_at(self, product_ids, location_ids):
        """로케이션 묶음(매장)의 현재고. {product_id: qty}"""
        if not product_ids:
            return {}
        rows = self.search_read("product.product", [("id", "in", list(product_ids))],
                                ["qty_available"],
                                context={"location": list(location_ids), "active_test": False})
        return {r["id"]: r["qty_available"] for r in rows}

    def get_sellers(self, seller_ids):
        if not seller_ids:
            return []
        return self.search_read("product.supplierinfo", [("id", "in", list(seller_ids))], [
            "partner_id", "product_id", "sequence", "min_qty", "delay",
            "price", "date_start", "date_end", "company_id", "product_uom_id", "product_code"])

    def get_vendors(self):
        """공급업체 후보: Odoo에서 공급업체로 표시됐거나, 품목 공급업체 가격표에 등록된 거래처."""
        groups = self.call("product.supplierinfo", "read_group", domain=[], fields=["partner_id"],
                           groupby=["partner_id"], lazy=False)
        counts = {g["partner_id"][0]: g["__count"] for g in groups if g.get("partner_id")}
        rows = self.search_read("res.partner", ["|", ("supplier_rank", ">", 0), ("id", "in", list(counts))],
                                ["name", "website"], order="name", context={"active_test": False})
        for r in rows:
            r["product_count"] = counts.get(r["id"], 0)
        return rows

    def search_partners(self, text):
        return self.search_read("res.partner", [("name", "ilike", text), ("parent_id", "=", False)],
                                ["name", "website", "supplier_rank"], order="name", limit=20)

    def create_vendor(self, name, website=""):
        vals = {"name": name, "is_company": True, "supplier_rank": 1}
        if website:
            vals["website"] = website
        return self.call("res.partner", "create", vals_list=[vals])[0]

    def get_uoms(self, uom_ids):
        if not uom_ids:
            return {}
        rows = self.search_read("uom.uom", [("id", "in", list(uom_ids))], ["name", "factor"])
        return {r["id"]: r for r in rows}

    def app_orders(self, since):
        """since(YYYY-MM-DD) 뒤에 이 앱(어느 컴퓨터·폰이든)이 만든 발주. 취소한 것은 뺀다. → [(발주 번호, origin, {제품 id})]"""
        pos = self.search_read("purchase.order", [("origin", "=like", PO_ORIGIN + " %"), ("state", "!=", "cancel"),
                                                  ("create_date", ">=", since)], ["name", "origin"])
        out = {p["id"]: (p["name"], p["origin"], set()) for p in pos}
        for l in self.search_read("purchase.order.line", [("order_id", "in", list(out)), ("product_id", "!=", False)],
                                  ["order_id", "product_id"]) if out else []:
            out[l["order_id"][0]][2].add(l["product_id"][0])
        return list(out.values())

    # ------------------------------------------------------------------
    # 쓰기 (발주)
    # ------------------------------------------------------------------
    def create_rfq(self, vendor_id, picking_type_id, origin, lines, note=""):
        """lines: [{'product_id', 'qty', 'uom_id'}] → 새 RFQ 초안. (po_id, po_name) 반환."""
        vals = {"partner_id": vendor_id, "origin": origin, "order_line": [
            [0, 0, {"product_id": l["product_id"], "product_qty": l["qty"],
                    "product_uom_id": l["uom_id"]}] for l in lines]}
        if picking_type_id:
            vals["picking_type_id"] = picking_type_id  # 해당 매장 창고로 입고
        if self.company_id:
            vals["company_id"] = self.company_id
        po_id = self.call("purchase.order", "create", vals_list=[vals])[0]
        if note:
            try:
                self.call("purchase.order", "message_post", ids=[po_id], body=note)
            except OdooError:
                pass  # 메모는 실패해도 발주에는 영향 없음
        name = self.search_read("purchase.order", [("id", "=", po_id)], ["name"], limit=1)[0]["name"]
        return po_id, name

    def confirm_po(self, po_id):
        self.call("purchase.order", "button_confirm", ids=[po_id])

    def receive_po(self, po_id):
        """확정된 발주의 입고(Receipt)를 주문 수량 그대로 바로 완료. 반환: (완료된 입고 이름들, 문제 메시지들)"""
        po = self.call("purchase.order", "read", ids=[po_id], fields=["picking_ids"])[0]
        pickings = self.search_read("stock.picking", [("id", "in", po["picking_ids"]), ("state", "not in", ["done", "cancel"])],
                                    ["name", "state", "move_ids"])
        done, problems = [], []
        for pk in pickings:
            try:
                if pk["state"] == "draft":
                    self.call("stock.picking", "action_confirm", ids=[pk["id"]])
                moves = self.search_read("stock.move", [("id", "in", pk["move_ids"]), ("state", "not in", ["done", "cancel"])],
                                         ["product_id", "product_uom_qty", "has_tracking"])
                tracked = [m["product_id"][1] for m in moves if m.get("has_tracking") not in (False, None, "none")]
                if tracked:
                    problems.append(f"{pk['name']}: 일련번호·로트가 필요한 품목이 있어 입고는 Odoo에서 직접 ({', '.join(tracked[:3])})")
                    continue
                for m in moves:
                    self.call("stock.move", "write", ids=[m["id"]], vals={"quantity": m["product_uom_qty"], "picked": True})
                ctx = {"skip_backorder": True, "picking_ids_not_to_backorder": [pk["id"]], "skip_sms": True}
                self.call("stock.picking", "button_validate", ids=[pk["id"]], context=ctx)
                st = self.call("stock.picking", "read", ids=[pk["id"]], fields=["state"])[0]["state"]
                if st == "done":
                    done.append(pk["name"])
                else:
                    problems.append(f"{pk['name']}: 입고 확인이 끝나지 않음 (상태 {st}) — Odoo에서 확인")
            except OdooError as e:
                problems.append(f"{pk['name']}: 입고 실패 — {str(e)[:200]}")
        if not pickings:
            problems.append("입고 문서가 없음 (발주 확정 상태 확인)")
        return done, problems

    def po_url(self, po_id):
        return f"{self.base}/web#model=purchase.order&id={po_id}&view_type=form"
