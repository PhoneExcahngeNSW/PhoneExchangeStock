"""포닛 설명 → SKU(템플릿 + 옵션) 추천.

Odoo 없이 동작하는 순수 함수만 둔다 (테스트하기 쉽게).
입력: catalog (템플릿·옵션 줄·옵션 값), history (이미 처리된 포닛 항목), 설명 한 줄.
출력: 템플릿, 옵션 값, 배터리, 누락 항목, 확실한지 여부와 이유.
"""
import math
import re
from collections import Counter, defaultdict

GRADES = ["N", "S", "A", "B", "C", "D", "F"]
NOISE = {"ONLY", "TESTED", "MOBILE", "PHONE", "SMART", "TABLET", "COUNT", "OPEN", "TO", "CHECK", "AND", "WITH",
         "THE", "OF", "IN", "INCH", "BOX", "NEW", "USED", "ONLY", "UNIT", "DEVICE", "RAM", "CPU", "GPU"}
REPAIR_WORDS = re.compile(r"\b(NEED|NEEDS|CHANGE|CHANGED|REPLACE|BROKEN|BROKE|CRACK|CRACKED|DAMAGE|DAMAGED|"
                          r"FAULT|FAULTY|NOT WORKING|ISSUE|SCRATCH|SCRATCHES|DENT|LOCKED|BLACKLIST)\b")
ID_PATTERNS = [r"IMEI\s*[:：]?\s*\S+", r"MAC\s*[:：]?\s*\S+", r"S\s*/\s*N\s*[:：]?\s*\S+", r"SN\s*[:：]\s*\S+"]


def strip_ids(desc):
    d = " " + (desc or "").upper() + " "
    for p in ID_PATTERNS:
        d = re.sub(p, " ", d)
    return d


def norm(desc):
    d = strip_ids(desc)
    d = d.replace("+", " PLUS ")
    d = re.sub(r"[/,;|()\[\]]", " ", d)
    d = re.sub(r"\bE\s*-?\s*SIM\b", " ESIM ", d)
    d = d.replace("-", " ")
    d = re.sub(r"PROMAX", "PRO MAX", d)
    d = re.sub(r"\bZ(FLIP|FOLD)", r"Z \1", d)
    d = re.sub(r"(\d)(ULTRA|PLUS|FE|PRO|MAX|MINI)", r"\1 \2", d)
    d = re.sub(r"(\d)(PRO|MAX|PLUS|MINI|ULTRA|FE|E)\b", r"\1 \2", d)     # 16PRO → 16 PRO
    d = re.sub(r"\b(IPHONE|Z|TAB|WATCH|FOLD|FLIP|PIXEL|NOTE)(\d)", r"\1 \2", d)  # IPHONE16 → IPHONE 16 (S24는 붙여 둠: S가 등급으로 지워지지 않게)
    return re.sub(r"\s+", " ", d).strip()


def tokens(desc):
    out = []
    d = re.sub(r"(?<![A-Z0-9])[NSABCDF]\s*/\s*\d{2,3}(?!\d)", " ", (desc or "").upper())   # A/100 (등급/배터리)
    d = re.sub(r"(?<!\d)\d{2,3}\s*/\s*[NSABCDF](?![A-Z0-9])", " ", d)                     # 90/B
    for t in norm(d).split():
        if not re.search(r"[A-Z0-9]", t) or t in NOISE or re.fullmatch(r"\d+\s?%", t) or re.fullmatch(r"[A-Z0-9]{9,}", t) and re.search(r"\d", t):
            continue
        out.append(t)
    return out


def edit1(a, b):
    """편집 거리 1 이하 (오타 허용: MAZ↔MAX, UTRA↔ULTRA)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]


def has_token(toks, word):
    if word in toks:
        return True
    if len(word) >= 4 and not word.isdigit():
        return any(len(t) >= 3 and not t.isdigit() and edit1(t, word) for t in toks)
    return False


# ----------------------------------------------------------------------
# 설명에서 값 읽기

def find_battery(desc):
    """배터리 % → (값, 근거) 또는 (None, None)."""
    d = strip_ids(desc)
    m = re.search(r"(?<!\d)(\d{2,3})\s?%", d)
    if m and 40 <= int(m.group(1)) <= 100:
        return int(m.group(1)), "%"
    m = re.search(r"\bBAT(?:TERY|T)?\s*(?:HEALTH)?\s*[:=]?\s*(\d{2,3})\b", d)
    if m and 40 <= int(m.group(1)) <= 100:
        return int(m.group(1)), "battery"
    m = re.search(r"(?<![A-Z0-9])[NSABCDF]\s*/\s*(\d{2,3})(?![\d.]|\s*(?:GB|TB|G\b|MM|INCH))", d)  # A/100 (S / 64GB 제외)
    if m and 40 <= int(m.group(1)) <= 100:
        return int(m.group(1)), "등급/숫자"
    m = re.search(r"(?<!\d)(\d{2,3})\s*/\s*[NSABCDF](?![A-Z0-9])", d)        # 90/B
    if m and 40 <= int(m.group(1)) <= 100:
        return int(m.group(1)), "숫자/등급"
    return None, None


def find_grades(desc):
    d = re.sub(r"[/,;|()]", " ", strip_ids(desc))
    found = [g for g in re.findall(r"(?<![A-Z0-9\-'])([NSABCDF])(?![A-Z0-9\-'])", d)]
    return list(dict.fromkeys(found))


def find_storages(desc):
    d = strip_ids(desc)
    out = []
    for n, u in re.findall(r"(?<![\d.])(\d{1,4})\s?(GB|TB|G|T)\b", d):
        out.append(f"{n}{'TB' if u.startswith('T') else 'GB'}")
    return list(dict.fromkeys(out))


def repair_notes(desc):
    d = strip_ids(desc)
    parts = [re.sub(r"\s*\bTESTED\b\s*$", "", p.strip()) for p in re.split(r"/", d) if REPAIR_WORDS.search(p)]
    return " / ".join(parts)


# ----------------------------------------------------------------------
# 카탈로그·과거 기록

class Catalog:
    def __init__(self, templates, lines, values):
        self.tmpl = {t["id"]: t for t in templates}
        self.values = {v["id"]: {"name": v["name"], "attr": v["attribute_id"][1] if v["attribute_id"] else ""}
                       for v in values}
        self.lines = defaultdict(list)          # tmpl → [(attr name, [value ids])]
        for ln in lines:
            if ln["product_tmpl_id"]:
                self.lines[ln["product_tmpl_id"][0]].append((ln["attribute_id"][1], list(ln["value_ids"])))
        self.name_toks = {tid: tokens(t["name"]) for tid, t in self.tmpl.items()}
        self.color_words = set()
        for v in self.values.values():
            if v["attr"].lower() == "color":
                self.color_words.update(w for w in v["name"].upper().split() if len(w) > 2)
        self.color_words.update({"BLACK", "WHITE", "SILVER", "GOLD", "BLUE", "GREEN", "RED", "PINK", "PURPLE",
                                 "YELLOW", "GREY", "GRAY", "ORANGE", "BURGUNDY", "NATURAL", "TITANIUM"})
        self.color_words -= {"PRO", "MAX", "PLUS", "MINI", "ULTRA", "FE", "EDGE", "CLASSIC", "AIR", "5G", "SIM", "LITE"}


class History:
    """이미 처리된 항목 = 사장님이 고른 답."""

    def __init__(self, items, catalog):
        self.rows = []
        self.df = Counter()
        self.color = defaultdict(Counter)       # (tmpl, 색 글자) → 값 id
        self.attr = defaultdict(Counter)        # (tmpl, 옵션 이름) → 값 id
        for it in items:
            if not it.get("product_tmpl_id") or not it.get("attribute_value_ids"):
                continue
            tid = it["product_tmpl_id"][0]
            if tid not in catalog.tmpl:
                continue
            toks = set(model_tokens(it["item_description"], catalog))
            if not toks:
                continue
            self.rows.append((toks, tid))
            self.df.update(toks)
            cw = color_phrase(it["item_description"], catalog)
            for vid in it["attribute_value_ids"]:
                v = catalog.values.get(vid)
                if not v:
                    continue
                self.attr[(tid, v["attr"])][vid] += 1
                if v["attr"].lower() == "color" and cw:
                    self.color[(tid, cw)][vid] += 1
        self.n = max(1, len(self.rows))

    def idf(self, t):
        return math.log((self.n + 1) / (self.df.get(t, 0) + 1)) + 1


def model_tokens(desc, catalog):
    """기종을 가리는 글자만 (색·등급·용량 빼고)."""
    out = []
    for t in tokens(desc):
        if t in catalog.color_words or t in GRADES or (re.fullmatch(r"\d+(GB|TB|G|T)", t) and t not in ("4G", "5G")):
            continue
        out.append(t)
    return out


def color_phrase(desc, catalog):
    toks = [t for t in norm(desc).split() if t in catalog.color_words]
    return " ".join(toks)


# ----------------------------------------------------------------------
# 추천

def match_template(desc, catalog, history):
    q = set(model_tokens(desc, catalog))
    if not q:
        return None, 0.0, "설명에서 기종을 못 읽음"
    votes = Counter()
    best_sim = defaultdict(float)
    for toks, tid in history.rows:
        inter = q & toks
        if not inter:
            continue
        w_i = sum(history.idf(t) for t in inter)
        w_u = sum(history.idf(t) for t in (q | toks))
        sim = w_i / w_u
        if sim > best_sim[tid]:
            best_sim[tid] = sim
    # 이름 일치 (과거 기록이 없는 새 기종도 잡기)
    name_score = {}
    for tid, nt in catalog.name_toks.items():
        core = [t for t in nt if t not in ("APPLE", "SAMSUNG", "GALAXY", "GOOGLE")]
        if not core:
            continue
        hit = sum(1 for t in core if has_token(q, t))
        if hit == len(core):
            # 이름에 없는 기종 글자가 설명에 있으면 감점 (15 PRO vs 15 PRO MAX)
            extra = [t for t in q if t in ("PRO", "MAX", "PLUS", "MINI", "ULTRA", "FE", "E", "AIR", "EDGE", "CLASSIC")
                     and not any(edit1(t, c) for c in core)]
            name_score[tid] = len(core) - 0.9 * len(extra)
    for tid, s in best_sim.items():
        votes[tid] = s
    top_name = max(name_score.values()) if name_score else 0
    named = [tid for tid, s in name_score.items() if s == top_name and s > 0]
    for tid in named:
        votes[tid] += 0.5
    if not votes:
        return None, 0.0, "맞는 기종 없음"
    ranked = votes.most_common(2)
    tid, score = ranked[0]
    margin = score - (ranked[1][1] if len(ranked) > 1 else 0)
    sim = best_sim.get(tid, 0)
    if named:
        # 이름이 딱 맞는 기종이 하나이고, 과거 기록 1위와 같으면 확실
        sure = len(named) == 1 and named[0] == tid and sim >= SIM_NAMED and _brand_ok(desc, catalog.tmpl[tid]["name"])
    else:
        sure = sim >= 0.85 and margin >= 0.2
    if sure and _bigger_sibling(tid, q, catalog):
        sure = False
    return tid, score, "" if sure else "기종 확인 필요"


SIM_NAMED = 0.25   # 이름이 딱 맞는 기종 하나일 때 과거 기록 유사도 하한 (2000건 시험: 정확도 98.2% 유지)
_APPLE_W = ("APPLE", "IPHONE", "IPAD", "MACBOOK", "AIRPODS")
_OTHER_W = ("SAMSUNG", "GALAXY", "GOOGLE", "PIXEL")


def _brand_ok(desc, tmpl_name):
    """설명의 회사와 기종 이름의 회사가 다르면 False (예: 'IPAD A16'인데 Galaxy A16)."""
    d = set(tokens(desc))
    n = tmpl_name.upper()
    apple_desc = any(w in d for w in _APPLE_W)
    other_desc = any(w in d for w in _OTHER_W)
    apple_name = n.startswith(("IPHONE", "IPAD", "APPLE", "MACBOOK", "AIRPODS", "IMAC"))
    other_name = n.startswith(("GALAXY", "PIXEL", "GOOGLE", "SAMSUNG"))
    if apple_desc and not other_desc and other_name:
        return False
    if other_desc and not apple_desc and apple_name:
        return False
    return True


def _bigger_sibling(tid, q, catalog):
    """설명에 있는 글자(ULTRA, 5G, E SIM …)를 더 가진 비슷한 기종이 있으면 True.
    예: 'FOLD 8 ULTRA'인데 Fold8을 골랐고 Fold8 Ultra도 있으면 헷갈리는 것으로 봄."""
    base = set(catalog.name_toks.get(tid, []))
    extra_q = {t for t in q if not any(edit1(t, b) for b in base)}
    if not extra_q:
        return False
    for t2, toks in catalog.name_toks.items():
        if t2 == tid:
            continue
        s2 = set(toks)
        if base <= s2 and any(any(edit1(e, x) for x in s2 - base) for e in extra_q):
            return True
    return False


def resolve_attrs(desc, tid, catalog, history):
    """템플릿의 옵션 줄마다 값 고르기 → {옵션: (값 id 또는 None, 확실?, 메모)}."""
    out = {}
    d_up = " " + norm(desc) + " "
    for attr, vids in catalog.lines.get(tid, []):
        a = attr.lower()
        names = {vid: catalog.values[vid]["name"] for vid in vids if vid in catalog.values}
        if len(names) == 1:
            vid = next(iter(names))
            out[attr] = (vid, True, "")
            continue
        if a == "storage":
            found = [s for s in find_storages(desc)]
            cand = [vid for vid, n in names.items() if n.upper().replace(" ", "") in found]
            if len(cand) == 1:
                out[attr] = (cand[0], True, "")
            else:
                out[attr] = (_history_guess(history, tid, attr), False, "용량 누락" if not cand else "용량 여러 개")
            continue
        if a == "condition":
            g = find_grades(desc)
            cand = [vid for vid, n in names.items() if n.upper() in g]
            if len(g) == 1 and len(cand) == 1:
                out[attr] = (cand[0], True, "")
            else:
                out[attr] = (cand[0] if len(cand) == 1 else None, False, "등급 누락" if not g else "등급 여러 개")
            continue
        if a == "color":
            out[attr] = _resolve_color(desc, d_up, tid, names, catalog, history)
            continue
        # 기타 옵션 (연결, 크기, 램, 칩 …): 설명에 이름이 그대로 있으면
        cand = [vid for vid, n in names.items() if _contains(d_up, n)]
        if len(cand) > 1:       # 'Wifi'와 'Wifi + Cellular'가 둘 다 맞으면 긴 쪽
            longest = max(len(names[v]) for v in cand)
            top = [v for v in cand if len(names[v]) == longest]
            cand = top if all(_contains(" " + names[t].upper() + " ", names[v]) or v in top
                              for t in top for v in cand) else cand
        if len(cand) == 1:
            out[attr] = (cand[0], True, "")
        else:
            out[attr] = (_history_guess(history, tid, attr), False, f"{attr} 확인 필요")
    return out


def _contains(d_up, name):
    n = re.sub(r"\s+", " ", re.sub(r"[/,;|()]", " ", name.upper().replace("+", " PLUS ").replace("-", " "))).strip()
    return bool(n) and f" {n} " in d_up


def _resolve_color(desc, d_up, tid, names, catalog, history):
    # 1) 색 이름이 그대로 있으면 (가장 긴 것)
    full = sorted([vid for vid, n in names.items() if _contains(d_up, n)], key=lambda v: -len(names[v]))
    if full:
        top = [v for v in full if len(names[v]) == len(names[full[0]])]
        if len(top) == 1:
            return (top[0], True, "")
    phrase = color_phrase(desc, catalog)
    if not phrase:
        return (None, False, "색상 누락")
    # 2) 과거에 같은 기종·같은 표기로 고른 색
    c = history.color.get((tid, phrase))
    if c:
        (vid, n), = c.most_common(1)
        if vid in names and n / sum(c.values()) >= 0.8:
            return (vid, True, "")
    # 3) 표기 글자를 품은 색이 하나뿐이면 (BLACK → Onyx Black)
    words = phrase.split()
    cand = [vid for vid, n in names.items() if all(w in n.upper().split() for w in words)]
    if len(cand) == 1:
        if c and c.most_common(1)[0][0] != cand[0]:      # 과거에는 다른 색을 고른 적이 있으면 확인
            return (cand[0], False, "색상 확인 필요")
        return (cand[0], True, "")
    if c:
        vid = c.most_common(1)[0][0]
        return (vid if vid in names else None, False, "색상 확인 필요")
    return (cand[0] if cand else None, False, "색상 확인 필요")


def _history_guess(history, tid, attr):
    c = history.attr.get((tid, attr))
    return c.most_common(1)[0][0] if c else None


def battery_optional(desc, tmpl_name=""):
    """삼성 기기는 배터리 %가 없어도 됨 (있으면 저장)."""
    d = (desc or "").upper()
    return ("SAMSUNG" in d or "SMAUSNG" in d or "GALAXY" in d
            or (tmpl_name or "").upper().startswith("GALAXY"))


# ---- 노트용 수리 표시 (가액·가배·가백·가카) ----
_FIX = (r"(NEED|NEEDS|NEEDED|CHANGE|CHANGED|CHNAGE|REPLACE|REPLACED|REPALCED|REPLACEMENT|NEW|AFTERMARKET|AFTER MARKET|"
        r"FAKE|COPY|THIRD|3RD|NOT ORIGINAL|NON ORIGINAL|NOT GENUINE|UNKNOWN PART")
_FIX_ONLY = _FIX + r")"
_FIX_OR_BROKEN = _FIX + r"|CRACK|CRACKED|BROKEN|BROKE|DAMAGE|DAMAGED)"
REPAIR_PARTS = [  # (노트 표시, 부품 단어, 깨짐만 적혀도 표시?)
    ("가액", r"SCREEN|SCREN|LCD|DISPLAY|OLED|FRONT GLASS", True),
    ("가배", r"BATTERY|BTTERY|BATERY|BATTERIES|BATT", False),
    ("가백", r"BACK ?GLASS|BACK|HOUSING|REAR GLASS", True),
    ("가카", r"CAMERA|CAMEARA|CAMENRA|CAMRA", True),
]
REPAIR_DIRECT = [("가액", r"GA ?(AEK|EG|EGG)|가액"), ("가배", r"GA ?BAE|가배|가베"), ("가백", r"GA ?BAEK|가백"), ("가카", r"GA ?KA|가카")]
REPAIR_ORDER = ("가액", "가배", "가백", "가카")


def repair_codes(desc, battery=None, limit=80):
    """설명 → 노트에 적을 수리 표시. 배터리가 limit% 이하이면 가배."""
    d = " " + strip_ids(desc) + " "
    out = set()
    for code, pat in REPAIR_DIRECT:
        if re.search(r"(?<![A-Z])(" + pat + r")(?![A-Z])", d):
            out.add(code)
    for clause in re.split(r"[/,;|]", d):
        for code, part, broken_ok in REPAIR_PARTS:
            if (re.search(r"\b(" + part + r")", clause)
                    and re.search(r"\b" + (_FIX_OR_BROKEN if broken_ok else _FIX_ONLY) + r"\b", clause)):
                out.add(code)
    if battery is not None and battery <= limit:
        out.add("가배")
    return [c for c in REPAIR_ORDER if c in out]


NEW_BATTERY = 100      # 가배(배터리 교체) 항목은 배터리 상태를 100으로 저장


def save_battery(battery, codes):
    return NEW_BATTERY if "가배" in codes else battery


def merge_note(note, codes):
    """기존 노트는 그대로 두고 빠진 수리 표시만 붙인다 (가베는 가배로 본다)."""
    note = (note or "").strip()
    have = note.replace("가베", "가배")
    add = [c for c in codes if c not in have]
    if not add:
        return note
    return (note + ", " if note else "") + ", ".join(add)


def analyse(item, catalog, history):
    """포닛 항목 하나 → 추천 결과 dict."""
    desc = item.get("item_description") or ""
    res = {"tmpl_id": None, "tmpl_name": "", "values": {}, "battery": None, "missing": [], "checks": [],
           "repair": repair_notes(desc), "sure": False}
    tid, score, why = match_template(desc, catalog, history)
    if why:
        res["checks"].append(why)
    if tid:
        res["tmpl_id"], res["tmpl_name"] = tid, catalog.tmpl[tid]["name"]
        for attr, (vid, ok, note) in resolve_attrs(desc, tid, catalog, history).items():
            res["values"][attr] = {"id": vid, "name": catalog.values[vid]["name"] if vid else "", "sure": ok}
            if note:
                (res["missing"] if "누락" in note else res["checks"]).append(note)
    else:
        res["missing"].append("기종")
    bat, _src = find_battery(desc)
    res["battery"] = bat
    if bat is None and not battery_optional(desc, res["tmpl_name"]):
        res["missing"].append("배터리")
    res["codes"] = repair_codes(desc, bat)
    if "가배" in res["codes"] and "배터리" in res["missing"]:     # 배터리 교체 예정이면 % 없어도 됨
        res["missing"].remove("배터리")
    res["sure"] = (tid is not None and not why and not res["missing"] and not res["checks"]
                   and all(v["sure"] and v["id"] for v in res["values"].values()))
    return res
