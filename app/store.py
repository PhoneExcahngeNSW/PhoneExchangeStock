"""설정(config.json)과 조회·발주 이력(SQLite) 저장."""
import json
import os
import shutil
import sqlite3
import sys
import threading
from datetime import datetime

APP_DIR_NAME = "PartsReorder"


def user_data_dir():
    """설정·이력 저장 위치. 앱을 업데이트·재설치해도 지워지지 않는 사용자 폴더."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, APP_DIR_NAME)


# 예전 버전은 앱 폴더 안 data/ 에 저장했다 → 처음 한 번 사용자 폴더로 복사
LEGACY_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DATA_DIR = os.environ.get("REORDER_DATA_DIR") or user_data_dir()


def _migrate_legacy():
    if os.environ.get("REORDER_DATA_DIR") or os.path.exists(os.path.join(DATA_DIR, "config.json")):
        return
    old_cfg = os.path.join(LEGACY_DIR, "config.json")
    if not os.path.exists(old_cfg):
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    old_db = os.path.join(LEGACY_DIR, "reorder_v2.db")
    if os.path.exists(old_db):
        src, dst = sqlite3.connect(old_db), sqlite3.connect(os.path.join(DATA_DIR, "reorder_v2.db"))
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
    shutil.copy2(old_cfg, os.path.join(DATA_DIR, "config.json"))
    try:
        os.chmod(os.path.join(DATA_DIR, "config.json"), 0o600)
    except OSError:
        pass


_migrate_legacy()

DEFAULT_SETTINGS = {
    "demo_mode": True,
    "odoo_url": "",
    "odoo_database": "",
    "api_key": "",
    "company_id": None,
    "repair_categ_ids": [],
    "accessory_categ_ids": [],
    "shop_ids": [],                 # 대상 매장(창고) ID. 비면 전체
    "default_end": "yesterday",     # yesterday | today
    "schedule_enabled": False,
    "schedule_hour": 6,
    "schedule_create_po": False,
    "auto_confirm": False,
    "update_repo": "",              # GitHub 저장소 (owner/name). 비면 빌드할 때 들어간 값
    "update_token": "",             # 비공개 저장소일 때만: 읽기 전용 GitHub 토큰
    "update_auto_check": True,
}
OBSOLETE = ("lookback_days", "recent_ratio", "trend_weight", "safety_days", "review_days",
            "default_lead_days")

_lock = threading.RLock()


def _path(name):
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, name)


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(_path("config.json"), encoding="utf-8") as f:
            s.update(json.load(f))
    except FileNotFoundError:
        pass
    for k in OBSOLETE:
        s.pop(k, None)
    if os.environ.get("ODOO_API_KEY"):
        s["api_key"] = os.environ["ODOO_API_KEY"]
    return s


def save_settings(settings):
    with _lock:
        path = _path("config.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
        os.chmod(tmp, 0o600)  # API 키가 들어 있으므로 본인만 읽기
        os.replace(tmp, path)


LINE_COLS = ["shop_id", "shop_name", "picking_type_id", "product_id", "product_name",
             "default_code", "reorder_type", "vendor_id", "vendor_name", "uom_name",
             "purchase_uom_id", "purchase_uom_name", "purchase_factor", "sold_qty", "repair_qty",
             "return_qty", "used_qty", "shop_stock", "qty_to_order", "state", "note",
             "base_uom_id", "odoo_vendor_id", "odoo_vendor_name", "odoo_puom_id", "odoo_pfactor",
             "pref", "vendor_sku", "vendor_codes"]
EXTRA_COLS = {"base_uom_id": "INTEGER", "odoo_vendor_id": "INTEGER", "odoo_vendor_name": "TEXT",
              "odoo_puom_id": "INTEGER", "odoo_pfactor": "REAL", "pref": "TEXT",
              "vendor_sku": "TEXT", "vendor_codes": "TEXT"}


def _db():
    conn = sqlite3.connect(_path("reorder_v2.db"), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT, trigger TEXT, demo INTEGER,
        date_from TEXT, date_to TEXT, shop_names TEXT,
        line_count INTEGER DEFAULT 0, error TEXT
    );
    CREATE TABLE IF NOT EXISTS lines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER REFERENCES runs(id) ON DELETE CASCADE,
        shop_id INTEGER, shop_name TEXT, picking_type_id INTEGER,
        product_id INTEGER, product_name TEXT, default_code TEXT, reorder_type TEXT,
        vendor_id INTEGER, vendor_name TEXT, uom_name TEXT,
        purchase_uom_id INTEGER, purchase_uom_name TEXT, purchase_factor REAL,
        sold_qty REAL, repair_qty REAL, return_qty REAL, used_qty REAL, shop_stock REAL,
        qty_to_order REAL, state TEXT, note TEXT,
        po_id INTEGER, po_name TEXT, po_url TEXT, ordered_at TEXT
    );
    CREATE INDEX IF NOT EXISTS lines_dup ON lines(shop_id, product_id, state);
    CREATE TABLE IF NOT EXISTS vendors (
        partner_id INTEGER PRIMARY KEY, name TEXT, website TEXT, search_url TEXT,
        cart_mode TEXT DEFAULT 'list', updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS oos_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, status TEXT DEFAULT 'open', done_at TEXT,
        run_id INTEGER, line_id INTEGER, shop_id INTEGER, shop_name TEXT,
        product_id INTEGER, product_name TEXT, default_code TEXT, vendor_id INTEGER, vendor_name TEXT,
        vendor_sku TEXT, qty REAL, uom_name TEXT, purchase_qty REAL, purchase_uom_name TEXT, note TEXT
    );
    CREATE TABLE IF NOT EXISTS site_products (
        vendor_id INTEGER, product_id INTEGER, site_id INTEGER, site_name TEXT, site_url TEXT,
        site_type TEXT, updated_at TEXT, score REAL, PRIMARY KEY (vendor_id, product_id)
    );
    CREATE TABLE IF NOT EXISTS product_prefs (
        product_id INTEGER PRIMARY KEY, product_name TEXT,
        vendor_id INTEGER, vendor_name TEXT, excluded INTEGER DEFAULT 0, updated_at TEXT
    );
    """)
    have = {r[1] for r in conn.execute("PRAGMA table_info(lines)")}
    for col, typ in EXTRA_COLS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE lines ADD COLUMN {col} {typ}")
    if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
        # v2: Crazyparts·Skyline 장바구니 방식을 새 방식으로
        for key, vals in SITE_PRESETS:
            conn.execute("UPDATE vendors SET cart_mode=? WHERE cart_mode='list' AND lower(name) LIKE ?",
                         (vals["cart_mode"], f"%{key}%"))
        conn.execute("PRAGMA user_version=2")
        conn.commit()
    return conn


def create_run(trigger, demo, date_from, date_to, shop_names):
    with _lock, _db() as c:
        cur = c.execute(
            "INSERT INTO runs(started_at, trigger, demo, date_from, date_to, shop_names) VALUES (?,?,?,?,?,?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M"), trigger, int(bool(demo)),
             date_from, date_to, shop_names))
        return cur.lastrowid


def finish_run(run_id, lines, error=None):
    with _lock, _db() as c:
        c.executemany(
            f"INSERT INTO lines(run_id, {', '.join(LINE_COLS)}) VALUES (?, {', '.join('?' * len(LINE_COLS))})",
            [(run_id, *[l.get(k) for k in LINE_COLS]) for l in lines])
        c.execute("UPDATE runs SET line_count=?, error=? WHERE id=?", (len(lines), error, run_id))


def get_run(run_id=None):
    with _db() as c:
        if run_id is None:
            row = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return dict(row) if row else None


def list_runs(limit=100):
    with _db() as c:
        return [dict(r) for r in c.execute(
            "SELECT r.*, (SELECT COUNT(*) FROM lines l WHERE l.run_id=r.id AND l.state='ordered') AS ordered "
            "FROM runs r ORDER BY id DESC LIMIT ?", (limit,))]


def get_lines(run_id):
    order = ("shop_name, CASE state WHEN 'draft' THEN 0 WHEN 'no_vendor' THEN 1 WHEN 'already' THEN 2 "
             "WHEN 'ordered' THEN 3 ELSE 4 END, vendor_name, product_name")
    with _db() as c:
        return [dict(r) for r in c.execute(
            f"SELECT * FROM lines WHERE run_id=? ORDER BY {order}", (run_id,))]


def get_lines_by_ids(ids):
    if not ids:
        return []
    with _db() as c:
        q = (f"SELECT l.*, r.date_from, r.date_to FROM lines l JOIN runs r ON r.id=l.run_id "
             f"WHERE l.id IN ({','.join('?' * len(ids))})")
        return [dict(r) for r in c.execute(q, list(ids))]


def find_ordered_overlap(shop_id, product_id, date_from, date_to, exclude_run=None):
    """같은 매장·품목이 겹치는 기간으로 이미 발주됐으면 그 발주 정보를 돌려준다."""
    with _db() as c:
        row = c.execute(
            "SELECT l.po_name, r.date_from, r.date_to FROM lines l JOIN runs r ON r.id=l.run_id "
            "WHERE l.state='ordered' AND l.shop_id=? AND l.product_id=? "
            "AND r.date_from<=? AND r.date_to>=? AND r.id IS NOT ? LIMIT 1",
            (shop_id, product_id, date_to, date_from, exclude_run)).fetchone()
        return dict(row) if row else None


def last_ordered_to(shop_id):
    """매장의 마지막 발주 기간 끝 날짜 (YYYY-MM-DD) 또는 None."""
    with _db() as c:
        row = c.execute(
            "SELECT MAX(r.date_to) FROM lines l JOIN runs r ON r.id=l.run_id "
            "WHERE l.state='ordered' AND l.shop_id=?", (shop_id,)).fetchone()
        return row[0] if row else None


def mark_ordered(line_id, qty, po_id, po_name, po_url):
    with _lock, _db() as c:
        c.execute("UPDATE lines SET state='ordered', qty_to_order=?, po_id=?, po_name=?, po_url=?, "
                  "ordered_at=? WHERE id=?",
                  (qty, po_id, po_name, po_url, datetime.now().strftime("%Y-%m-%d %H:%M"), line_id))


def mark_already(line_id, note):
    with _lock, _db() as c:
        c.execute("UPDATE lines SET state='already', note=? WHERE id=?", (note, line_id))


# ----------------------------------------------------------------------
# 품목별 직접 지정 (공급업체 / 제외) — 한번 지정하면 다음 조회부터 자동 적용
# ----------------------------------------------------------------------
def get_prefs(product_ids=None):
    with _db() as c:
        if product_ids is None:
            rows = c.execute("SELECT * FROM product_prefs ORDER BY excluded, vendor_name, product_name")
        else:
            ids = list(product_ids)
            if not ids:
                return {}
            rows = c.execute(f"SELECT * FROM product_prefs WHERE product_id IN ({','.join('?' * len(ids))})", ids)
        return {r["product_id"]: dict(r) for r in rows}


def set_pref(product_id, product_name, vendor_id=None, vendor_name=None, excluded=False):
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO product_prefs(product_id, product_name, vendor_id, vendor_name, "
                  "excluded, updated_at) VALUES (?,?,?,?,?,?)",
                  (product_id, product_name, vendor_id, vendor_name, int(bool(excluded)),
                   datetime.now().strftime("%Y-%m-%d %H:%M")))


def delete_pref(product_id):
    with _lock, _db() as c:
        c.execute("DELETE FROM product_prefs WHERE product_id=?", (product_id,))


def get_run_lines_for_product(run_id, product_id):
    with _db() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM lines WHERE run_id=? AND product_id=?", (run_id, product_id))]


def update_line(line_id, **vals):
    if not vals:
        return
    with _lock, _db() as c:
        c.execute(f"UPDATE lines SET {', '.join(k + '=?' for k in vals)} WHERE id=?",
                  (*vals.values(), line_id))


# ----------------------------------------------------------------------
# 공급업체 목록 (앱에서 쓰는 공급업체 + 웹사이트 + 장바구니 방식)
# ----------------------------------------------------------------------
# 이름으로 알아보는 주요 공급업체 웹사이트 기본값
SITE_PRESETS = [
    ("crazy", {"website": "https://www.crazyparts.com.au/",
               "search_url": "https://www.crazyparts.com.au/search?q={sku}", "cart_mode": "crazy_csv"}),
    ("mobile mall", {"website": "https://mobilemall.com.au/",
                     "search_url": "https://mobilemall.com.au/catalogsearch/result/?q={sku}",
                     "cart_mode": "amasty_csv"}),
    ("skyline", {"website": "https://skylinemobile.com.au/",
                 "search_url": "https://skylinemobile.com.au/?s={name}&post_type=product", "cart_mode": "woo_link"}),
]


def preset_for(name):
    n = (name or "").lower()
    for key, vals in SITE_PRESETS:
        if key in n:
            return dict(vals)
    return {}


def list_vendors():
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM vendors ORDER BY name COLLATE NOCASE")]


def get_vendor(partner_id):
    with _db() as c:
        r = c.execute("SELECT * FROM vendors WHERE partner_id=?", (partner_id,)).fetchone()
        return dict(r) if r else None


def upsert_vendor(partner_id, name, website=None, search_url=None, cart_mode=None):
    cur = get_vendor(partner_id) or {}
    preset = preset_for(name)
    vals = {
        "website": website if website is not None else (cur.get("website") or preset.get("website") or ""),
        "search_url": search_url if search_url is not None else (cur.get("search_url") or preset.get("search_url") or ""),
        "cart_mode": cart_mode or cur.get("cart_mode") or preset.get("cart_mode") or "list",
    }
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO vendors(partner_id, name, website, search_url, cart_mode, updated_at) "
                  "VALUES (?,?,?,?,?,?)", (partner_id, name, vals["website"], vals["search_url"],
                                           vals["cart_mode"], datetime.now().strftime("%Y-%m-%d %H:%M")))


def remove_vendor(partner_id):
    with _lock, _db() as c:
        c.execute("DELETE FROM vendors WHERE partner_id=?", (partner_id,))


# ----------------------------------------------------------------------
# 품절 목록 (공급업체에 재고가 없어 이번에 주문 못 한 품목)
# ----------------------------------------------------------------------
OOS_COLS = ["run_id", "line_id", "shop_id", "shop_name", "product_id", "product_name", "default_code",
            "vendor_id", "vendor_name", "vendor_sku", "qty", "uom_name", "purchase_qty",
            "purchase_uom_name", "note"]


def add_oos(item):
    with _lock, _db() as c:
        cur = c.execute(f"INSERT INTO oos_items(created_at, {', '.join(OOS_COLS)}) "
                        f"VALUES (?, {', '.join('?' * len(OOS_COLS))})",
                        (datetime.now().strftime("%Y-%m-%d %H:%M"), *[item.get(k) for k in OOS_COLS]))
        return cur.lastrowid


def list_oos(status="open"):
    with _db() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM oos_items WHERE status=? ORDER BY vendor_name, product_name, shop_name",
            (status,))]


def get_oos(oos_id):
    with _db() as c:
        r = c.execute("SELECT * FROM oos_items WHERE id=?", (oos_id,)).fetchone()
        return dict(r) if r else None


def open_oos_by_line(line_id):
    with _db() as c:
        r = c.execute("SELECT * FROM oos_items WHERE line_id=? AND status='open'", (line_id,)).fetchone()
        return dict(r) if r else None


def open_oos_index():
    """{(shop_id, product_id): 합계 수량} — 조회 결과에 '품절 대기' 표시용"""
    out = {}
    for r in list_oos():
        k = (r["shop_id"], r["product_id"])
        out[k] = out.get(k, 0) + (r["qty"] or 0)
    return out


def set_oos_status(oos_id, status):
    with _lock, _db() as c:
        c.execute("UPDATE oos_items SET status=?, done_at=? WHERE id=?",
                  (status, datetime.now().strftime("%Y-%m-%d %H:%M") if status != "open" else None, oos_id))


def update_oos(oos_id, **vals):
    with _lock, _db() as c:
        c.execute(f"UPDATE oos_items SET {', '.join(k + '=?' for k in vals)} WHERE id=?",
                  (*vals.values(), oos_id))


def delete_oos(oos_id):
    with _lock, _db() as c:
        c.execute("DELETE FROM oos_items WHERE id=?", (oos_id,))


# ----------------------------------------------------------------------
# 공급업체 사이트 상품 연결 (Skyline 등 WooCommerce 자동 담기용)
# ----------------------------------------------------------------------
def get_site_products(vendor_id):
    with _db() as c:
        return {r["product_id"]: dict(r) for r in c.execute(
            "SELECT * FROM site_products WHERE vendor_id=?", (vendor_id,))}


def set_site_product(vendor_id, product_id, site_id, site_name, site_url, site_type="simple", score=1.0):
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO site_products(vendor_id, product_id, site_id, site_name, site_url, "
                  "site_type, updated_at, score) VALUES (?,?,?,?,?,?,?,?)",
                  (vendor_id, product_id, site_id, site_name, site_url, site_type,
                   datetime.now().strftime("%Y-%m-%d %H:%M"), score))


def delete_site_product(vendor_id, product_id):
    with _lock, _db() as c:
        c.execute("DELETE FROM site_products WHERE vendor_id=? AND product_id=?", (vendor_id, product_id))
