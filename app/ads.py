"""마켓플레이스 광고 초안: 매장 재고(많은 순) → 제목·내용·가격 → 사진 중복 확인.

올리는 일은 사람이 직접 한다. 사진은 매장에서 찍은 것만 넣고, 한 번 쓴 사진은 다시 쓰지 못하게 막는다.
가격은 실제 재고가 있는 것 중 가장 낮은 값만 쓴다 (품절 등급의 가격으로 광고하지 않도록).
"""
import base64
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime

from . import ad_text, engine, market, netssl, phone, store

netssl.setup()

SITE = "https://soh.phonexchange.com.au"
# 지점: 번호는 Odoo의 판매 위치이면서 웹사이트의 지점 번호 → (글에 쓰는 이름, 주까지 쓴 이름, 태그)
SHOPS = {25: ("Strathfield", "Strathfield NSW", ("Strathfield", "Sydney")), 21: ("Sydney CBD", "Sydney CBD NSW", ("Sydney CBD", "Sydney")),
         29: ("Melbourne", "Melbourne VIC", ("Melbourne",))}
SHOP_ID = 25            # 처음 고른 지점이 없을 때
GRADES = {"N": "Brand New", "S": "Premium", "A": "Like New", "B": "Excellent", "C": "Good", "D": "Fair"}   # 웹사이트 표기
FB_COND = {"N": "New", "S": "Used - Like New", "A": "Used - Like New", "B": "Used - Good", "C": "Used - Good", "D": "Used - Fair"}
SAME_PHOTO = 34         # 256칸 중 이만큼까지 달라도 같은 사진으로 본다 (매장 사진 167장: 다른 사진은 42 이상, 줄인 사진은 34 이하)
MAX_TAGS = 20
MAX_BATCH = 10
MIX_FROM = 4            # 한 번에 이만큼 이상 만들면 하나는 폰이 아닌 제품으로
KINDS = [("맥북", re.compile("MacBook", re.I)), ("태블릿", re.compile("iPad|Galaxy Tab", re.I)), ("워치", re.compile("Watch", re.I))]
NO_PRICE = "$?"  # Odoo에 가격이 없는 물건. 가격을 저장하면 바뀐다
MAX_PHOTO = 8 * 1024 * 1024


# ----------------------------------------------------------------------
# 재고와 가격

def parse_catalog(html):
    """제품 화면에 들어 있는 자료 → {variant id: {model, storage, color, grade, price}}"""
    text = "".join(json.loads('"' + x + '"') for x in
                   re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', html))
    at = text.find('"data":{', max(text.find("SellingProductsContainer"), 0))
    if at < 0:
        raise ValueError("웹사이트에서 제품 목록을 읽지 못했습니다. 사이트 모양이 바뀌었을 수 있습니다.")
    data, _ = json.JSONDecoder().raw_decode(text[at + 7:])
    def attrs(p):
        """옵션 {storage, color, condition}. 같은 값은 '$6:…:data:모델:번호:attributes:번호'로 앞의 것을 가리킨다."""
        got = {}
        for x in p.get("attributes") or []:
            for _ in range(5):
                if not isinstance(x, str):
                    break
                m = re.search(r":data:(.+):(\d+):attributes:(\d+)$", x)
                try:
                    x = data[m[1]][int(m[2])]["attributes"][int(m[3])] if m else None
                except (KeyError, IndexError, TypeError):
                    x = None
            if isinstance(x, dict):
                got[x.get("attribute")] = x.get("displayValue") or ""
        return got

    out = {}
    for model, items in data.items():
        for p in items:
            at, price = attrs(p), p.get("pricelistFixedPrice")
            out[str(p["id"])] = {"model": model, "grade": at.get("condition", ""), "storage": at.get("storage", ""), "color": at.get("color", ""),
                                 "price": price if isinstance(price, (int, float)) else 0}
    return out


def group_stock(catalog, qty):
    """재고 있는 것만 모델별로 묶어 많은 순. F(기능 이상)는 뺀다. 가격 없는 것은 사람이 가격을 넣는다."""
    models = {}
    for vid, n in qty.items():
        v = catalog.get(str(vid))
        if not v or n <= 0:
            continue
        g = models.setdefault(v["model"], {"model": v["model"], "qty": 0, "skipped": 0, "items": []})
        if v["grade"] in GRADES:
            g["qty"] += n
            g["items"].append({**v, "id": str(vid), "qty": n})
        else:
            g["skipped"] += n
    for g in models.values():
        g["items"].sort(key=lambda x: (not x["price"], x["price"], -x["qty"], x["id"]))
    return sorted((g for g in models.values() if g["items"]), key=lambda g: (-g["qty"], g["model"]))


def _get(path):
    req = urllib.request.Request(SITE + path, headers={"User-Agent": "parts-reorder-app/2.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def kind_of(model):
    """맥북·태블릿·워치. 폰이나 그 밖의 것은 ''."""
    return next((k for k, rx in KINDS if rx.search(model)), "")


def split_name(display):
    """'[코드] iPhone 17 (256GB, Sage, S)' → (모델, 저장공간, 나머지 옵션, 등급)"""
    name = re.sub(r"^\[[^\]]*\]\s*", "", display or "").strip()
    name = re.sub(r"\bMacbook\b", "MacBook", name)
    m = re.search(r"\s*\(((?:[^()]|\([^()]*\))*)\)$", name)
    parts = [x.strip() for x in m.group(1).split(",")] if m else []
    if not parts or parts[-1] not in GRADES:
        return name, "", "", ""
    amount = lambda x: int(re.match(r"\d+", x)[0]) * (1024 if "TB" in x else 1)  # noqa: E731
    sizes = sorted((x for x in parts if re.fullmatch(r"\d+\s?[GT]B", x)), key=amount)
    size = sizes[-1] if sizes else ""           # 맥북은 메모리도 GB라서 큰 쪽이 저장공간
    rest = [f"{x} RAM" if x in sizes else x for x in parts[:-1] if x != size]
    return name[:m.start()], size, " ".join(rest), parts[-1]


def says_used(text):
    """메모 한 건이 사진을 광고에 썼다는 말인지. True / False(취소함) / None(상관없는 메모).
    '카메라 부품 사용' 같은 수리 메모와 헷갈리지 않게 Facebook이나 사진이라는 말이 같은 줄에 있어야 한다."""
    out = None
    for line in re.sub(r"<(?:br|/p|/div|/li)[^>]*>", "\n", text or "", flags=re.I).split("\n"):
        line = re.sub(r"<[^>]+>|&nbsp;", " ", line)
        if not re.search(r"facebook|\bfb\b|marketplace|페이스북|페북|마켓플레이스|사진|photo", line, re.I) or not re.search(r"사용|썼|씀|\bused\b", line, re.I):
            continue
        out = not re.search(r"취소|미사용|안\s*(?:함|했|씀|썼)|사용\s*(?:전|안)|사용하지|not used|unused", line, re.I)
    return out


def noted_lots(gw, lots):
    """메모(설명 칸이나 메모 기록)에 사진을 이미 썼다고 나온 기기들. 메모 기록은 가장 나중 것을 따른다."""
    lots, state = list(lots), {}
    if not lots:
        return set()
    for x in gw.search_read("stock.lot", [("id", "in", lots), ("note", "!=", False)], ["note"]):
        state[x["id"]] = says_used(x["note"])
    words = ["사용", "썼", "씀", "used"]
    for m in gw.search_read("mail.message", [("model", "=", "stock.lot"), ("res_id", "in", lots)] + ["|"] * (len(words) - 1)
                            + [("body", "ilike", x) for x in words], ["res_id", "body"], order="id"):
        said = says_used(m["body"])
        if said is not None:
            state[m["res_id"]] = said
    return {k for k, v in state.items() if v}


def load_devices(gw, shop=SHOP_ID):
    """매장에 있는 기기(IMEI별). 읽기만 한다.
    → (쓸 수 있는 실물 사진이 있는 기기, 맥북·태블릿·워치 전부, 매장에 있는 lot id들, 사진을 이미 쓴 기기)"""
    quants = gw.search_read("stock.quant", [("location_id", "child_of", shop), ("quantity", ">", 0), ("lot_id", "!=", False)],
                            ["product_id", "lot_id", "reserved_quantity"])
    lots = {q["lot_id"][0]: q for q in quants}
    photos = {}
    for a in gw.search_read("ir.attachment", [("res_model", "=", "stock.lot"), ("res_id", "in", list(lots)),
                                              ("mimetype", "in", ["image/jpeg", "image/png", "image/webp"])], ["res_id"], order="id"):
        photos.setdefault(a["res_id"], []).append(a["id"])
    want = sorted({x for x in lots if x in photos or kind_of(lots[x]["product_id"][1])})
    pids = sorted({lots[x]["product_id"][0] for x in want})
    prices = {p["product_id"][0]: p["fixed_price"] for p in gw.search_read(
        "product.pricelist.item", [("pricelist_id", "=", 1), ("compute_price", "=", "fixed"), ("product_id", "in", pids)],
        ["product_id", "fixed_price"]) if p["product_id"]}
    devices, others, noted, done = [], [], [], noted_lots(gw, photos)
    for lot in want:
        q, ids = lots[lot], photos.get(lot, [])
        model, storage, color, grade = split_name(q["product_id"][1])
        if not grade or q["reserved_quantity"]:
            continue
        d = {"lot": lot, "tail": str(q["lot_id"][1])[-4:], "id": str(q["product_id"][0]), "model": model, "storage": storage,
             "color": color, "grade": grade, "price": prices.get(q["product_id"][0]) or 0, "qty": 1, "photos": [] if lot in done else ids[:10]}
        if lot in done:
            noted.append(d)
        elif ids:
            devices.append(d)
        if kind_of(model):
            others.append(d)
    return devices, others, sorted(lots), noted


SERIES = re.compile(r"iPhone \d+|Galaxy S\d+|Galaxy Z (?:Flip|Fold)|(?:Google )?Pixel \d+")


def series_list(snap):
    """여러 품목 광고로 묶을 수 있는 시리즈. 재고 많은 순. 가격 있는 모델이 둘 이상일 때만.
    → [{"series", "qty", "items": [모델마다 가장 싼 재고]}]. items의 첫 번째가 광고 가격이 된다:
    시리즈 이름과 같은 기본 모델(iPhone 14)이 있으면 그것, 없으면 가장 싼 것. 나머지는 싼 순."""
    out = {}
    for g in snap["models"]:
        m = SERIES.match(g["model"])
        best = next((i for i in g["items"] if i["price"]), None)
        if m and best:
            s = out.setdefault(m[0], {"series": m[0], "qty": 0, "items": []})
            s["qty"] += sum(i["qty"] for i in g["items"] if i["price"])
            s["items"].append(best)
    for s in out.values():
        s["items"].sort(key=lambda i: (i["model"] != s["series"], i["price"], i["model"]))
    return sorted((s for s in out.values() if len(s["items"]) > 1), key=lambda s: (-s["qty"], s["series"]))


def gateway():
    s = store.load_settings()
    return None if s.get("demo_mode") else engine.make_gateway(s)


def current_shop():
    """광고 화면에서 고른 지점."""
    n = store.load_settings().get("ads_shop")
    return n if n in SHOPS else SHOP_ID


def set_shop(shop):
    if shop not in SHOPS:
        raise ValueError("없는 지점입니다.")
    s = store.load_settings()
    s["ads_shop"] = shop
    store.save_settings(s)


def _snap(shop=SHOP_ID):
    return os.path.join(store.DATA_DIR, "ads_stock.json" if shop == SHOP_ID else f"ads_stock_{int(shop)}.json")


def refresh(gw=None, shop=SHOP_ID):
    catalog = parse_catalog(_get(f"/sell/5/{shop}"))
    qty = json.loads(_get(f"/api/stock/{shop}"))["availableMap"]
    snap = {"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "models": group_stock(catalog, qty), "devices": [], "others": [], "lots": [], "noted": []}
    if not snap["models"]:
        raise ValueError("팔 수 있는 재고를 하나도 읽지 못해 예전 목록을 그대로 두었습니다.")
    if gw:
        snap["devices"], snap["others"], snap["lots"], snap["noted"] = load_devices(gw, shop)
    tmp = _snap(shop) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    os.replace(tmp, _snap(shop))
    return snap


def snapshot(shop=SHOP_ID):
    try:
        with open(_snap(shop), encoding="utf-8") as f:
            return {"devices": [], "others": [], "lots": [], "noted": [], **json.load(f)}
    except (OSError, ValueError):
        return {"at": None, "models": [], "devices": [], "others": [], "lots": [], "noted": []}


# ----------------------------------------------------------------------
# 제목 · 내용

def _brand(model):
    for key, brand in (("iPhone", "Apple"), ("iPad", "Apple"), ("MacBook", "Apple"), ("Galaxy", "Samsung"), ("Pixel", "Google")):
        if model.startswith(key):
            return f"{brand} {model}"
    return model


def price_text(p):
    return _money(p) if p else "직접 입력"


def _money(p):
    return f"${p:,.0f}" if p == int(p) else f"${p:,.2f}"


# 광고마다 글이 똑같지 않게 돌려 쓰는 문구. 모두 사실만 적는다.
def write_ad(group, footer=None, item=None, style=0, before=(), shop=SHOP_ID):
    """물건 하나를 파는 글 (item이 없으면 가장 싼 재고). 제목·가격·상태가 모두 그 물건과 맞는다.
    before(최근 글들)가 있으면 여러 벌을 써 보고 그 글들과 가장 덜 겹치는 것을 고른다."""
    v = item or group["items"][0]
    model = v.get("model") or group["model"]
    others = {}
    for x in (group or {"items": []})["items"]:
        if x["id"] != v["id"] and x["price"]:
            others.setdefault((x["price"], x["storage"], x["grade"]), []).append(x["color"])
    others = [(st, g, GRADES[g], _money(p), ", ".join(dict.fromkeys(c for c in cs if c))) for (p, st, g), cs in sorted(others.items())]
    best = None
    for n in range(80 if before else 1):
        title, body = ad_text.compose(
            random.Random(style * 1000 + n), " ".join(x for x in (_brand(model), v["storage"]) if x), model, SHOPS[shop][0],
            _money(v["price"]) if v["price"] else NO_PRICE, (v["grade"], GRADES[v["grade"]]), v["color"], not kind_of(model), v["storage"],
            others, bool(v.get("photos")), footer, SHOPS[shop][1])
        score = max((ad_text.overlap(body, b) for b in before), default=0)
        if best is None or score < best[0]:
            best = score, title, body
    return {"title": best[1], "body": best[2], "price": v["price"], "variant": v["id"], "grade": v["grade"]}


def write_multi(s, footer=None, style=0, before=(), real=False, shop=SHOP_ID):
    """여러 품목을 한 번에 파는 글. 제목에는 모델들, 가격은 첫 번째 물건, 내용에는 모델마다 다른 가격."""
    base, best = s["items"][0], None
    rows = [(i["model"], i["storage"], i["grade"], GRADES[i["grade"]], _money(i["price"])) for i in s["items"]]
    for n in range(80 if before else 1):
        title, body = ad_text.compose_multi(random.Random(style * 1000 + n), _brand(s["series"]), s["series"], rows, SHOPS[shop][0], real, footer, SHOPS[shop][1])
        score = max((ad_text.overlap(body, b) for b in before), default=0)
        if best is None or score < best[0]:
            best = score, title, body
    return {"title": best[1], "body": best[2], "price": base["price"], "variant": base["id"], "grade": base["grade"]}


def multi_tags(s, shop=SHOP_ID):
    base = s["items"][0]
    return clean_tags(",".join([i["model"] for i in s["items"]] + make_tags(base["model"], "", "", base["grade"], shop)))


def make_tags(model, storage="", color="", grade="", shop=SHOP_ID):
    """이 물건과 실제로 관계있는 검색어만 (관계없는 태그는 규정 위반)."""
    brand = _brand(model)
    kind = next((k for w, k in (("Watch", "Smart Watch"), ("iPad", "Tablet"), ("Tab", "Tablet"), ("MacBook", "Laptop"), ("Pencil", ""))
                 if w in model), "Mobile Phone")
    short = re.sub(r"\s*\([^)]*\)|\s+\d+(?:st|nd|rd|th) Gen\b|\s+[\d.]+-inch", "", model)
    family = next((w for w in ("iPhone", "iPad", "MacBook Air", "MacBook Pro", "MacBook", "Apple Watch", "Galaxy Watch", "Galaxy Tab", "Galaxy Z", "Galaxy S", "Galaxy A", "Pixel", "Galaxy")
                   if w in model), "")
    maker = next((m for m in ("Apple", "Samsung", "Google") if brand.startswith(m)), "")
    if model.startswith("Galaxy"):
        maker = "Samsung"
    used = f"Used {kind}" if kind and grade and grade != "N" else ""
    raw = [short, f"{short} {storage}".strip(), family, maker, kind, used, storage, color if len(color) <= 25 else "", *SHOPS[shop][2]]
    out = []
    for t in raw:
        if t and t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out[:MAX_TAGS]


def clean_tags(text):
    out = []
    for t in re.split(r"[,\n\r#]+", text or ""):
        t = re.sub(r"\s+", " ", t).strip()[:50]
        if t and t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out[:MAX_TAGS]


_RULES = [
    (r"https?://|www\.|\b[\w-]+\.(?:com|net|org|au|shop)\b", "링크가 있습니다. 외부 사이트로 보내는 글은 막힐 수 있어 빼는 것이 안전합니다."),
    (r"(?<!\d)(?:\+?61|0)[\s-]?\d(?:[\s-]?\d){7,8}(?!\d)|whats\s?app|telegram|wechat|카톡", "전화번호나 다른 메신저가 있습니다. 대화는 Facebook 메시지로 받는 것이 안전합니다."),
    (r"replica|clone|knock\s?-?off|1:1 copy|counterfeit|stolen|icloud\s?(?:locked|bypass)|blacklist|imei\s?(?:repair|change)",
     "위조품·잠금 해제·도난품으로 보일 수 있는 말이 있습니다. 이런 물건은 판매 금지입니다."),
    (r"cheapest|best price|guaranteed|100%|risk[- ]free|act now|last chance|limited time", "과장이나 재촉으로 보이는 말이 있습니다. 증명할 수 있는 사실만 적으세요."),
]


def check_ad(title, body, price, grade=None):
    """올리기 전에 고칠 점. 통과해도 Facebook 승인이 보장되는 것은 아니다."""
    text, out = f"{title}\n{body}", []
    if not title.strip():
        out.append("제목이 비어 있습니다.")
    if len(title) > 100:
        out.append("제목이 100자를 넘습니다.")
    if not price or price <= 1:
        out.append("가격이 실제 판매가가 아닙니다. $0이나 $1 가격은 허위 가격으로 봅니다.")
    elif _money(price) not in body and re.search(r"\$\s?\d", body):
        out.append(f"내용에 판매가 {_money(price)}이 없습니다. 제목·가격·내용이 서로 맞아야 합니다.")
    out += [msg for rx, msg in _RULES if re.search(rx, text, re.I)]
    if len(re.findall(r"\b[A-Z]{4,}\b", title)) >= 2 or re.search(r"[!?]{2,}", text):
        out.append("대문자나 느낌표를 너무 많이 썼습니다.")
    if len(re.findall("[\U0001F300-\U0001FAFF\u2600-\u27BF]", text)) > 3:
        out.append("이모지가 많습니다.")
    if grade and grade != "N" and re.search(r"brand new|\bsealed\b", title, re.I):
        out.append("중고인데 새 제품이라고 적혀 있습니다.")
    return out


# ----------------------------------------------------------------------
# 광고 보관

def _db():
    c = market._db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS fb_ads (
        id INTEGER PRIMARY KEY AUTOINCREMENT, model TEXT, variant TEXT, grade TEXT, price REAL, title TEXT, body TEXT,
        account_id INTEGER, posted_at TEXT, created_at TEXT,
        lot INTEGER, tail TEXT DEFAULT '', day TEXT DEFAULT '', todo TEXT DEFAULT '[]', tags TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS fb_photos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ad_id INTEGER, label TEXT, sha TEXT, look TEXT, file TEXT, added_at TEXT
    );
    """)
    for table, col in (("fb_photos", "src INTEGER"), ("fb_ads", "noted_at TEXT DEFAULT ''"),
                       ("fb_ads", f"shop INTEGER DEFAULT {SHOP_ID}"), ("fb_ads", "multi TEXT DEFAULT ''"), ("fb_ads", "lots TEXT DEFAULT '[]'"), ("fb_ads", "noted_lots TEXT DEFAULT '[]'")):       # 1.7.2까지의 표에는 없다
        if col.split()[0] not in [x[1] for x in c.execute(f"PRAGMA table_info({table})")]:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
    return c


def _recent(c, but=0):
    return [r[0] for r in c.execute("SELECT body FROM fb_ads WHERE id<>? ORDER BY id DESC LIMIT 30", (but,))]


def rewrite(ad_id):
    """아직 안 올린 초안의 제목과 내용을 다른 글로 바꾼다. 물건, 가격, 계정, 사진, 태그는 그대로."""
    a = get_ad(ad_id)
    if not a or a["posted_at"]:
        raise ValueError("이미 올린 광고의 글은 바꾸지 않습니다.")
    shop = a["shop"]
    snap, foot = snapshot(shop), _foot(shop)
    if a["multi"]:
        s = next((s for s in series_list(snap) if s["series"] == a["multi"]["series"]), None)
        if not s:
            raise ValueError("지금은 이 시리즈의 재고가 두 모델이 안 됩니다. 재고를 새로 불러오거나 이 광고를 지우세요.")
        if s["items"][0]["id"] == a["variant"] and a["price"]:          # 직접 고친 가격은 그대로
            s = {**s, "items": [{**s["items"][0], "price": a["price"]}] + s["items"][1:]}
        with store._lock, _db() as c:
            new = write_multi(s, foot, random.randrange(10 ** 6), _recent(c, a["id"]) + [a["body"]], bool(a["lots"]), shop)
            c.execute("UPDATE fb_ads SET title=?, body=?, price=?, variant=?, grade=?, multi=? WHERE id=?",
                      (new["title"], new["body"], new["price"], new["variant"], new["grade"], _multi_json(s), a["id"]))
        return
    g = next((g for g in snap["models"] if g["model"] == a["model"]), None)
    pool = [d for d in snap["devices"] + snap["others"] + snap["noted"] if d["lot"] == a["lot"]] if a["lot"] else [i for i in (g or {"items": []})["items"] if i["id"] == a["variant"]]
    if not pool:
        raise ValueError("지금 재고에 없는 물건입니다. 재고를 새로 불러오거나 이 광고를 지우세요.")
    item = {**pool[0], "model": a["model"], "price": a["price"] or pool[0]["price"], "photos": pool[0].get("photos") if a["lot"] else []}
    with store._lock, _db() as c:
        new = write_ad(g, foot, item, random.randrange(10 ** 6), _recent(c, a["id"]) + [a["body"]], shop)
        c.execute("UPDATE fb_ads SET title=?, body=?, price=? WHERE id=?", (new["title"], new["body"], new["price"], a["id"]))


def rewrite_all():
    done = bad = 0
    for a in list_ads():
        if not a["posted_at"]:
            try:
                rewrite(a["id"])
                done += 1
            except ValueError:
                bad += 1
    return done, bad


def _insert(model, group, item=None, day="", account=None, shop=SHOP_ID):
    with store._lock, _db() as c:
        style = c.execute("SELECT COALESCE(MAX(id), 0) FROM fb_ads").fetchone()[0]
        a = write_ad(group, _foot(shop), item, style, _recent(c), shop)
        dev = item if item and item.get("lot") else {}
        v = item or group["items"][0]
        return c.execute("INSERT INTO fb_ads(model, variant, grade, price, title, body, created_at, lot, tail, day, todo, tags, account_id, shop) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (model, a["variant"], a["grade"], a["price"], a["title"], a["body"], market._now(),
                          dev.get("lot"), dev.get("tail", ""), day, json.dumps(dev.get("photos", [])),
                          ", ".join(make_tags(model, v["storage"], v["color"], v["grade"], shop)), account, shop)).lastrowid


def _multi_json(s):
    return json.dumps({"series": s["series"], "prices": {i["model"]: i["price"] for i in s["items"]}}, ensure_ascii=False)


def create_multi(series, day="", account=None, shop=SHOP_ID):
    """여러 품목 초안. 실물 사진은 모델마다 기기 한 대씩, 아직 어느 광고에도 안 쓴 것에서 가져온다."""
    snap = snapshot(shop)
    s = next((s for s in series_list(snap) if s["series"] == series), None)
    if not s:
        raise ValueError("이 시리즈는 지금 가격 있는 재고가 두 모델이 안 됩니다. 재고를 새로 불러오세요.")
    used, picked = {x for a in list_ads() for x in ad_lots(a)}, []
    for i in s["items"]:
        free = [d for d in snap["devices"] if d["model"] == i["model"] and d["lot"] not in used]
        if free:
            picked.append(min(free, key=lambda d: (d["id"] != i["id"], not d["price"], d["price"], d["lot"])))
    each = max(1, 10 // max(1, len(picked)))            # Facebook에 넣기 좋게 모두 합쳐 10장까지
    todo = [p for d in picked for p in d["photos"][:each]][:10]
    with store._lock, _db() as c:
        style = c.execute("SELECT COALESCE(MAX(id), 0) FROM fb_ads").fetchone()[0]
        a = write_multi(s, _foot(shop), style, _recent(c), bool(picked), shop)
        return c.execute("INSERT INTO fb_ads(model, variant, grade, price, title, body, created_at, day, todo, tags, account_id, multi, lots, shop) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (f"{s['series']} 여러 품목", a["variant"], a["grade"], a["price"], a["title"], a["body"], market._now(), day, json.dumps(todo),
                          ", ".join(multi_tags(s, shop)), account, _multi_json(s), json.dumps([d["lot"] for d in picked]), shop)).lastrowid


def _accounts():
    return [a["id"] for a in market.list_accounts() if a["health"] != "blocked"]


def _other_at(count, ads, mac=False):
    """이번 묶음에서 맥북·태블릿·워치를 넣을 자리. 늘 같은 계정이 맡지 않게 돌아간다. 안 넣으면 -1.
    1개면 늘 폰, MIX_FROM개 이상이면 늘 하나, 그 사이면 사람이 고른 대로(mac)."""
    return count - 1 - sum(bool(kind_of(a["model"])) for a in ads) % count if count >= MIX_FROM or (mac and count > 1) else -1


def generate_multi(count, shop=SHOP_ID, mac=False):
    """여러 품목 초안을 count개. 한 번에 같은 시리즈를 두 번 만들지 않는다. 덜 광고한 시리즈 먼저, 그중 재고 많은 순.
    하나는 맥북·태블릿·워치 단일 광고로 넣을 수 있다 (_other_at. 기종마다 사양이 달라 묶지 않는다)."""
    count, today, accounts = max(1, min(MAX_BATCH, count)), datetime.now().strftime("%Y-%m-%d"), _accounts()
    ads = [a for a in list_ads() if a["shop"] == shop]
    done = [a["multi"]["series"] for a in ads if a["multi"]]
    plan = [s["series"] for s in sorted(series_list(snapshot(shop)), key=lambda s: done.count(s["series"]))]
    at, other = _other_at(count, ads, mac), _next_other(shop)
    if at >= 0 and other:
        plan.insert(min(at, len(plan)), None)
    made = []
    for i, series in enumerate(plan[:count]):
        acc = accounts[i % len(accounts)] if accounts else None
        made.append(create_multi(series, today, acc, shop) if series else _insert(*other, today, acc, shop))
    return made


def top_stock(snap, others=False, limit=10):
    """재고 많은 순 모델 → [{"model", "qty", "price", "series"}]. others=True면 맥북·태블릿·워치만."""
    rows = {} if others else {g["model"]: {"model": g["model"], "qty": g["qty"], "price": g["items"][0]["price"]} for g in snap["models"]}
    for d in snap["others"]:
        if d["model"] in rows and "own" not in rows[d["model"]]:
            continue                                    # 웹사이트 재고에 이미 센 모델
        x = rows.setdefault(d["model"], {"model": d["model"], "qty": 0, "price": 0, "own": 1})
        x["qty"] += 1
        x["price"] = min(p for p in (x["price"], d["price"]) if p) if x["price"] or d["price"] else 0
    series = {i["model"]: s["series"] for s in series_list(snap) for i in s["items"]}
    return [{**x, "series": series.get(x["model"], "")} for x in sorted(rows.values(), key=lambda x: (-x["qty"], x["model"]))[:limit]]


def create_best(model, shop=SHOP_ID):
    """이 모델의 단일 광고. 아직 광고하지 않은 실물 사진 있는 기기 먼저, 없으면 가장 싼 재고."""
    snap, used = snapshot(shop), {x for a in list_ads() for x in ad_lots(a)}
    g = next((x for x in snap["models"] if x["model"] == model), None)
    free = {d["lot"]: d for d in snap["devices"] + ([] if g else snap["others"]) if d["model"] == model and d["lot"] not in used}
    if free:
        return _insert(model, g, min(free.values(), key=lambda d: (not d["photos"], not d["price"], d["price"], d["lot"])), shop=shop)
    if not g and any(d["model"] == model for d in snap["others"]):
        raise ValueError("이 모델은 재고에 있는 기기마다 광고가 이미 있습니다.")
    return create_ad(model, shop)


def create_ad(model, shop=SHOP_ID):
    g = next((x for x in snapshot(shop)["models"] if x["model"] == model), None)
    if not g:
        raise ValueError("지금 재고 목록에 없는 모델입니다. 재고를 새로 불러오세요.")
    return _insert(model, g, shop=shop)


def create_device_ad(lot, shop=SHOP_ID):
    snap = snapshot(shop)
    d = next((x for x in snap["devices"] if x["lot"] == int(lot)), None)
    if not d:
        raise ValueError("지금 매장 재고에 없는 기기입니다. 재고를 새로 불러오세요.")
    if any(d["lot"] in ad_lots(a) for a in list_ads()):
        raise ValueError("이 기기의 광고가 이미 있습니다.")
    return _insert(d["model"], next((g for g in snap["models"] if g["model"] == d["model"]), None), d, shop=shop)


def _next_other(shop=SHOP_ID):
    """다음에 광고할 맥북·태블릿·워치. 덜 광고한 종류 먼저(맥북 → 태블릿 → 워치), 그 안에서 가격 있는 것, 재고 많은 순."""
    ads, others = list_ads(), snapshot(shop)["others"]
    used, order = {x for a in ads for x in ad_lots(a)}, [k for k, _ in KINDS]
    ads = [a for a in ads if a["shop"] == shop]
    kinds, models, qty = [kind_of(a["model"]) for a in ads], [a["model"] for a in ads], [d["model"] for d in others]
    free = [d for d in others if d["lot"] not in used]
    if not free:
        return None
    d = min(free, key=lambda d: (kinds.count(kind_of(d["model"])), order.index(kind_of(d["model"])), not d["price"], models.count(d["model"]),
                                 -qty.count(d["model"]), not d["photos"], d["price"], d["lot"]))
    return d["model"], None, d


def _next_phone(shop=SHOP_ID):
    """다음에 광고할 (모델, 묶음, 물건). 광고를 덜 만든 모델 먼저, 그중 재고 많은 순. 사진이 없어도 순서는 그대로."""
    ads, snap = list_ads(), snapshot(shop)
    used = {x for a in ads for x in ad_lots(a)}
    ads = [a for a in ads if a["shop"] == shop]
    groups, count, devices = {g["model"]: g for g in snap["models"]}, {}, {}
    for a in ads:
        count[a["model"]] = count.get(a["model"], 0) + 1
    seen = {a["variant"] for a in ads if not a["multi"]}
    for d in snap["devices"]:
        if kind_of(d["model"]):
            continue
        devices.setdefault(d["model"], []).append(d)
    qty = lambda m: groups[m]["qty"] if m in groups else len(devices[m])  # noqa: E731
    for m in sorted({*groups, *devices}, key=lambda m: (count.get(m, 0), -qty(m), m)):
        # 같은 모델 안에서는 실물 사진이 있는 기기, 없으면 가장 싼 것
        free = [d for d in sorted(devices.get(m, []), key=lambda d: (not d["price"], d["price"], d["lot"])) if d["lot"] not in used]
        free += [i for i in groups.get(m, {"items": []})["items"] if i["id"] not in seen]
        if free:
            return m, groups.get(m), free[0]
    return None


def generate(count, shop=SHOP_ID, mac=False):
    """초안을 count개 만들고 계정을 하나씩 나눠 준다. 맥북·태블릿·워치를 넣는 규칙은 _other_at. 물건이 모자라면 있는 만큼만."""
    count, today, made, accounts = max(1, min(MAX_BATCH, count)), datetime.now().strftime("%Y-%m-%d"), [], _accounts()
    other_at = _other_at(count, [a for a in list_ads() if a["shop"] == shop], mac)
    for i in range(count):
        first, second = (_next_other, _next_phone) if i == other_at else (_next_phone, _next_other)
        nxt = first(shop) or (second(shop) if other_at >= 0 else None)      # 폰만 만들 때는 폰이 모자라도 맥북으로 채우지 않는다
        if not nxt:
            break
        made.append(_insert(*nxt, today, accounts[i % len(accounts)] if accounts else None, shop))
    return made


def ad_lots(a):
    """이 광고에 사진을 쓰는 Odoo 기기들."""
    return [a["lot"]] if a["lot"] else a["lots"]


def list_ads():
    """광고 + 사진 + 지금 재고와의 차이(stock: 남은 수량, now: 지금 가격)."""
    names, stock = {a["id"]: a["name"] for a in market.list_accounts()}, {n: _live(snapshot(n)) for n in SHOPS}
    with _db() as c:
        ads = [dict(r) for r in c.execute("SELECT * FROM fb_ads ORDER BY id DESC")]
        for a in ads:
            live, lots, dev, series, now = stock.get(a["shop"]) or stock[SHOP_ID]
            a["photos"] = [dict(r) for r in c.execute("SELECT id, file, src FROM fb_photos WHERE ad_id=? ORDER BY id", (a["id"],))]
            a["todo"] = json.loads(a["todo"] or "[]")
            a["multi"], a["lots"], a["moved"] = json.loads(a["multi"] or "null"), json.loads(a["lots"] or "[]"), []
            a["noted_lots"] = json.loads(a["noted_lots"] or "[]")
            v = live.get(a["variant"])
            if a["multi"]:
                old = a["multi"]["prices"]
                a["stock"] = series.get(a["multi"]["series"], {"qty": 0})["qty"]
                a["now"] = a["price"]
                a["moved"] = [f"{m} {_money(now[m]) if now.get(m) else '품절'}" for m in old if now.get(m, 0) != old[m]]
            elif a["lot"]:
                a["stock"], a["now"] = (1, dev.get(a["lot"], a["price"])) if a["lot"] in lots else (0, None)
            else:
                a["stock"], a["now"] = (v["qty"], v["price"] or a["price"]) if v else (0, None)
            a["account"] = names.get(a["account_id"], "")
    return ads


def _live(snap):
    live = {i["id"]: i for g in snap["models"] for i in g["items"]}
    lots, dev = set(snap["lots"]), {d["lot"]: d["price"] for d in snap["devices"] + snap["others"] + snap["noted"] if d["price"]}
    now = {g["model"]: next((i["price"] for i in g["items"] if i["price"]), 0) for g in snap["models"]}
    return live, lots, dev, {s["series"]: s for s in series_list(snap)}, now


def get_ad(ad_id):
    return next((a for a in list_ads() if a["id"] == int(ad_id)), None)


def save_ad(ad_id, title, body, price, account_id, tags=""):
    if price > 0:
        body = body.replace(NO_PRICE, _money(price))
        title = title.replace(NO_PRICE, _money(price))
    with store._lock, _db() as c:
        c.execute("UPDATE fb_ads SET title=?, body=?, price=?, account_id=?, tags=? WHERE id=?",
                  (title, body, price, account_id, ", ".join(clean_tags(tags)), ad_id))


def mark_posted(ad_id, on=True):
    a = get_ad(ad_id)
    if on:
        if a["price"] <= 1:
            raise ValueError("가격이 없습니다. 실제 판매가를 넣고 저장하세요.")
        if not a["account"]:
            raise ValueError("어느 계정에 올렸는지 고르고 저장하세요.")
        same = [x for x in list_ads() if x["id"] != a["id"] and x["posted_at"] and x["variant"] == a["variant"] and x["shop"] == a["shop"] and not x["multi"] and not a["multi"]]
        if a["lot"]:        # 기기 하나를 정한 광고는 그 기기로만 비교
            same = [x for x in same if x["lot"] == a["lot"]]
        twin = same[0] if same and (a["lot"] or a["stock"] < 2) else None
        if twin:
            raise ValueError(f"한 대뿐인 물건인데 이미 '{twin['account'] or '다른 계정'}'에 올렸습니다. 같은 물건을 두 번 올리면 중복 게시물입니다.")
    with store._lock, _db() as c:
        c.execute("UPDATE fb_ads SET posted_at=? WHERE id=?", (market._now() if on else None, ad_id))


def odoo_photos_used(a):
    """이 광고에 쓴 Odoo 사진 번호들. 출처를 기록하기 전(1.7.2까지)에 넣은 사진은 None."""
    return [p["src"] for p in a["photos"] if p["src"] != 0] if ad_lots(a) else []


def note_odoo(ad_id):
    """Odoo 기기(시리얼)의 메모 기록에 사진을 Facebook에 썼다고, 또는 취소했다고 한 줄 남긴다.
    지금 상태와 이미 맞으면 아무것도 하지 않는다. → 새로 적었으면 True"""
    a = get_ad(ad_id)
    used, on = odoo_photos_used(a), bool(a["posted_at"])
    if (on and (a["noted_at"] or not used)) or (not on and not (a["noted_at"] or a["noted_lots"])):
        return False
    gw = gateway()
    if not gw:
        return False
    if on:
        ids = [x for x in used if x]
        rows = gw.search_read("ir.attachment", [("id", "in", ids)], ["name", "res_id"], order="id", limit=50) if ids else []
        texts = {}
        for lot in [a["lot"]] if a["lot"] else [x for x in a["lots"] if any(r["res_id"] == x for r in rows)]:
            names = [r["name"] for r in rows if a["lot"] or r["res_id"] == lot]
            n = len(used) if a["lot"] else len(names)
            texts[lot] = f"Facebook에 사용함 ({a['posted_at'][:10]}): 사진 {n}장" + (f" - {', '.join(names)}" if names else "")
    else:
        texts = dict.fromkeys(a["noted_lots"] or ad_lots(a), f"Facebook 사용 표시 취소함 ({market._now()[:10]})")
    state = set(a["noted_lots"]) if on else set(texts)
    for lot, text in texts.items():         # 기기 여럿에 적다가 끊기면 다음에 남은 것만 적는다
        if (lot in state) == on:
            continue
        gw.call("stock.lot", "message_post", ids=[lot], body=text)
        state ^= {lot}
        with store._lock, _db() as c:
            c.execute("UPDATE fb_ads SET noted_lots=? WHERE id=?", (json.dumps(sorted(state)), ad_id))
    with store._lock, _db() as c:
        c.execute("UPDATE fb_ads SET noted_at=? WHERE id=?", (market._now() if on else "", ad_id))
    return True


def delete_ad(ad_id):
    """올렸던 광고의 사진 지문은 남긴다 (지운 뒤에도 같은 사진을 다시 못 쓰게)."""
    a = get_ad(ad_id)
    if not a:
        return
    with store._lock, _db() as c:
        if a["posted_at"]:
            c.execute("UPDATE fb_photos SET ad_id=0, file='' WHERE ad_id=?", (a["id"],))
        else:
            c.execute("DELETE FROM fb_photos WHERE ad_id=?", (a["id"],))
        c.execute("DELETE FROM fb_ads WHERE id=?", (a["id"],))
    shutil.rmtree(photo_dir(a["id"]), ignore_errors=True)


def _footer_key(shop):
    return "ads_footer" if shop == SHOP_ID else f"ads_footer_{shop}"


def default_footer(shop=SHOP_ID):
    return ad_text.FOOTERS[0].format(p=SHOPS[shop][1])


def footer(shop=SHOP_ID):
    return store.load_settings().get(_footer_key(shop), default_footer(shop))


def _foot(shop):
    """글을 쓸 때 넣을 문구. 고치지 않았으면 None (기본 문구 여러 가지를 돌려 쓴다)."""
    f = footer(shop)
    return None if f.strip() == default_footer(shop) else f


def save_footer(text, shop=SHOP_ID):
    s = store.load_settings()
    s[_footer_key(shop)] = text
    store.save_settings(s)


# ----------------------------------------------------------------------
# 사진

def photo_dir(ad_id):
    return os.path.join(store.DATA_DIR, "ads-photos", str(int(ad_id)))


def add_photo(ad_id, data_b64, look, src=0):
    """src: Odoo 사진이면 그 번호, 직접 넣은 사진이면 0. look: 화면에서 계산한 사진 모양 지문(64자리 16진수). 크기를 바꾸거나 다시 저장한 사진도 잡는다."""
    ad = get_ad(ad_id)
    if not ad:
        raise ValueError("광고를 찾을 수 없습니다.")
    try:
        data = base64.b64decode(data_b64, validate=True)
    except ValueError:
        data = b""
    if data[:3] != b"\xff\xd8\xff" or len(data) > MAX_PHOTO or not re.fullmatch("[0-9a-f]{64}", look):
        raise ValueError("사진을 읽지 못했습니다. JPG나 PNG로 넣어 주세요.")
    sha, bits = hashlib.sha256(data).hexdigest(), int(look, 16)
    with store._lock, _db() as c:
        for r in c.execute("SELECT * FROM fb_photos"):
            if r["sha"] == sha or bin(int(r["look"], 16) ^ bits).count("1") <= SAME_PHOTO:
                raise ValueError(f"이미 쓴 사진과 같거나 거의 같습니다 ({r['label']}, {r['added_at']}). 새로 찍은 사진을 넣으세요.")
        pid = c.execute("INSERT INTO fb_photos(ad_id, label, sha, look, file, added_at, src) VALUES (?,?,?,?,'',?,?)",
                        (ad["id"], f"광고 {ad['id']} {ad['model']}", sha, look, market._now(), src)).lastrowid
        os.makedirs(photo_dir(ad["id"]), exist_ok=True)
        path = os.path.join(photo_dir(ad["id"]), f"{pid}.jpg")
        with open(path, "wb") as f:
            f.write(data)
        c.execute("UPDATE fb_photos SET file=? WHERE id=?", (path, pid))
    return pid


class PhotoUsed(Exception):
    """메모에 이미 광고에 썼다고 나온 기기의 사진."""


def odoo_photo(ad_id, att_id):
    """이 광고 기기의 Odoo 사진 한 장 (아직 안 넣은 것만). 초안을 만든 뒤에 다른 사람이 썼을 수 있어 메모를 다시 본다."""
    a = get_ad(ad_id)
    gw = gateway()
    if not a or not gw or int(att_id) not in a["todo"]:
        return b""
    rows = gw.search_read("ir.attachment", [("id", "=", int(att_id)), ("res_model", "=", "stock.lot"), ("res_id", "in", ad_lots(a))], ["datas", "res_id"], limit=1)
    if rows and noted_lots(gw, [rows[0]["res_id"]]):
        raise PhotoUsed()
    return base64.b64decode(rows[0]["datas"]) if rows and rows[0]["datas"] else b""


def todo_done(ad_id, att_id):
    a = get_ad(ad_id)
    if a and int(att_id) in a["todo"]:
        with store._lock, _db() as c:
            c.execute("UPDATE fb_ads SET todo=? WHERE id=?", (json.dumps([x for x in a["todo"] if x != int(att_id)]), a["id"]))


def remove_photo(photo_id):
    with store._lock, _db() as c:
        r = c.execute("SELECT p.*, a.posted_at FROM fb_photos p JOIN fb_ads a ON a.id=p.ad_id WHERE p.id=?", (photo_id,)).fetchone()
        if not r:
            return None
        if r["posted_at"]:
            raise ValueError("이미 올린 광고의 사진은 뺄 수 없습니다.")
        c.execute("DELETE FROM fb_photos WHERE id=?", (photo_id,))
    if os.path.isfile(r["file"]):
        os.remove(r["file"])
    return r["ad_id"]


def photo_bytes(photo_id):
    with _db() as c:
        r = c.execute("SELECT file FROM fb_photos WHERE id=?", (photo_id,)).fetchone()
    if not r or not os.path.isfile(r["file"]):
        return b""
    with open(r["file"], "rb") as f:
        return f.read()


def downloads_dir():
    return os.path.join(os.path.expanduser("~"), "Downloads")


def save_photos(ad_id):
    """광고 사진을 모두 다운로드 폴더의 광고별 폴더에 저장한다. → (폴더, 장수)"""
    a = get_ad(ad_id)
    data = [d for d in (photo_bytes(p["id"]) for p in a["photos"]) if d]
    if not data:
        raise ValueError("저장할 사진이 없습니다.")
    if phone.ON:
        phone.save_images(f"ad{a['id']}-", data)
        return "", len(data)
    name = re.sub(r"[^\w .()+-]", "", a["model"]).strip(" .")
    path = os.path.join(downloads_dir(), "PhoneExchange 광고", f"{a['id']} {name}")
    try:
        os.makedirs(path, exist_ok=True)
        for old in os.listdir(path):        # 광고에서 뺀 사진(IMEI 라벨 등)이 남아 있지 않게
            if re.fullmatch(r"photo-\d+\.jpg", old):
                os.remove(os.path.join(path, old))
        for i, d in enumerate(data, 1):
            with open(os.path.join(path, f"photo-{i}.jpg"), "wb") as f:
                f.write(d)
    except PermissionError:
        raise ValueError("다운로드 폴더에 저장할 권한이 없습니다. Mac이면 시스템 설정 → 개인정보 보호 및 보안 → 파일 및 폴더에서 "
                         "PartsReorder의 다운로드 폴더를 켜세요.")
    return path, len(data)


def open_folder(path):
    if phone.ON:
        return
    if sys.platform == "win32":
        os.startfile(path)      # noqa
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
