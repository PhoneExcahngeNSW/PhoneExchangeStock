"""공급업체 웹사이트 도우미 (읽기 전용 상품 검색).

- WooCommerce 사이트(Skyline 등): 공개 Store API로 상품을 검색해 우리 품목과 연결한다.
  장바구니 담기는 사용자의 브라우저(로그인 상태)에서 `?add-to-cart=<id>&quantity=<n>` 링크로 한다.
- 결제·로그인·비밀번호는 다루지 않는다.
"""
import json
import re
import urllib.parse
import urllib.request

from . import netssl

netssl.setup()   # 설치한 앱에서도 HTTPS 인증서가 있도록

UA = "Mozilla/5.0 (parts-reorder-app)"
_CODE = re.compile(r"^\[[^\]]*\]\s*")


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _base(website):
    u = urllib.parse.urlparse(website if "://" in website else "https://" + website)
    return f"{u.scheme}://{u.netloc}"


def clean_name(name):
    """'[l14ss029] Budi DC197T20H 2m cable' → 'Budi DC197T20H 2m cable'"""
    return _CODE.sub("", name or "").strip()


def _tokens(text):
    return {t for t in re.split(r"[^0-9a-z]+", (text or "").lower()) if len(t) >= 2}


def _model_codes(name):
    """이름 안의 모델 코드 후보 (문자+숫자가 섞인 5자 이상)"""
    out = []
    for t in re.split(r"[\s/(),]+", clean_name(name)):
        t = t.strip("-.")
        if len(t) >= 5 and re.search(r"\d", t) and re.search(r"[A-Za-z]", t):
            out.append(t)
    return sorted(out, key=len, reverse=True)


def woo_search(website, text, per_page=6):
    url = (f"{_base(website)}/wp-json/wc/store/v1/products?"
           + urllib.parse.urlencode({"search": text, "per_page": per_page}))
    out = []
    for p in _get(url):
        out.append({
            "id": p["id"], "name": _html_unescape(p.get("name", "")), "url": p.get("permalink", ""),
            "type": p.get("type", "simple"), "in_stock": bool(p.get("is_in_stock", True)),
            "sku": p.get("sku", ""),
        })
    return out


def woo_product(website, site_id):
    p = _get(f"{_base(website)}/wp-json/wc/store/v1/products/{int(site_id)}")
    return {"id": p["id"], "name": _html_unescape(p.get("name", "")), "url": p.get("permalink", ""),
            "type": p.get("type", "simple"), "in_stock": bool(p.get("is_in_stock", True)), "sku": p.get("sku", "")}


def woo_by_slug(website, slug):
    res = _get(f"{_base(website)}/wp-json/wc/store/v1/products?" + urllib.parse.urlencode({"slug": slug}))
    return woo_product(website, res[0]["id"]) if res else None


def resolve_site_ref(website, ref):
    """사용자가 붙여넣은 상품 번호 또는 상품 페이지 주소 → 사이트 상품"""
    ref = (ref or "").strip()
    if ref.isdigit():
        return woo_product(website, ref)
    m = re.search(r"/product/([^/?#]+)", ref)
    if m:
        return woo_by_slug(website, m.group(1))
    return None


def woo_match(website, product_name, sku=""):
    """우리 품목 이름으로 사이트 상품 후보를 찾는다. 반환: (최선 후보 또는 None, 후보 목록)"""
    queries = []
    for c in _model_codes(product_name)[:2]:
        queries.append(c)
    queries.append(clean_name(product_name))
    if sku:
        queries.append(sku)
    want = _tokens(clean_name(product_name))
    seen, cands = set(), []
    for q in queries:
        try:
            res = woo_search(website, q)
        except Exception:
            continue
        for r in res:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            got = _tokens(r["name"])
            r["score"] = len(want & got) / max(1, len(want | got))
            cands.append(r)
        if cands and max(c["score"] for c in cands) >= 0.6:
            break
    cands.sort(key=lambda c: -c["score"])
    best = cands[0] if cands and cands[0]["score"] >= 0.35 else None
    return best, cands[:6]


def woo_add_url(website, site_id, qty):
    return f"{_base(website)}/?add-to-cart={int(site_id)}&quantity={max(1, int(round(qty)))}"


def _html_unescape(s):
    import html
    return html.unescape(s)
