"""Facebook 마켓플레이스 계정 장부: 계정 · 점검 기록 · 판매글 클릭수.

앱이 Facebook에 대신 로그인하거나 화면을 자동으로 긁지 않는다. 계정별 크롬 창을 열어 주고,
사람이 본 화면의 글자를 붙여넣으면 클릭수를 읽어 기록한다.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

from . import phone, secretbox, store, totp

HEALTH = {"unknown": "미확인", "ok": "문제 없음", "warn": "경고·제한", "blocked": "로그인 불가·정지"}
ADS = {"unknown": "미확인", "yes": "가능", "no": "불가"}
LINKS = {"selling": ("내 판매글", "https://www.facebook.com/marketplace/you/selling"),
         "inbox": ("메시지", "https://www.facebook.com/marketplace/inbox"),
         "quality": ("광고 가능 여부", "https://www.facebook.com/accountquality"),
         "support": ("문제 알림함", "https://www.facebook.com/support"),
         "create": ("글쓰기", "https://www.facebook.com/marketplace/create/item")}


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _db():
    c = store._db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS fb_accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, email TEXT, secret TEXT DEFAULT '', memo TEXT DEFAULT '',
        health TEXT DEFAULT 'unknown', ads TEXT DEFAULT 'unknown', issue TEXT DEFAULT '', checked_at TEXT, created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS fb_checks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER, checked_at TEXT, health TEXT, ads TEXT, issue TEXT,
        clicks INTEGER
    );
    CREATE INDEX IF NOT EXISTS fb_checks_acc ON fb_checks(account_id);
    CREATE TABLE IF NOT EXISTS fb_listings (
        id INTEGER PRIMARY KEY AUTOINCREMENT, check_id INTEGER, title TEXT, price TEXT, clicks INTEGER
    );
    CREATE INDEX IF NOT EXISTS fb_listings_chk ON fb_listings(check_id);
    """)
    have = [r[1] for r in c.execute("PRAGMA table_info(fb_accounts)")]
    for col in ("chrome", "totp"):          # 예전 버전에서 올라온 경우
        if col not in have:
            c.execute(f"ALTER TABLE fb_accounts ADD COLUMN {col} TEXT DEFAULT ''")
    return c


# ----------------------------------------------------------------------
# 붙여넣은 글자에서 클릭수 읽기

_NUM = r"(\d[\d,]*(?:\.\d+)?\s?[KkMm]?)"
_CLICK = re.compile(rf"{_NUM}\s*clicks?\s+on\s+(?:your\s+)?listings?|clicks?\s+on\s+(?:your\s+)?listings?\s*[:·]?\s*{_NUM}?"
                    rf"|(?:판매글|리스팅|상품)\s*클릭\s*(?:수)?\s*[:·]?\s*{_NUM}", re.I)
_PRICE = re.compile(r"^(?:(?:AU|A|US|NZ)?\$\s?[\d,]+(?:\.\d+)?|free|무료)", re.I)
_NOISE = re.compile(r"^(?:mark as|boost|share|edit|delete|renew|relist|see |view |active|sold|pending|draft|listed|tip|"
                    r"your listings|marketplace|needs attention|more|manage|in stock|out of stock|·|판매 완료|홍보|공유)", re.I)


def _num(s):
    s = s.replace(",", "").replace(" ", "").upper()
    mul = {"K": 1000, "M": 1000000}.get(s[-1], 1)
    return int(round(float(s.rstrip("KM")) * mul))


def _title(block):
    """클릭수 줄 앞의 줄들에서 (제목, 가격). 가격 바로 앞줄이 제목."""
    for i in range(len(block) - 1, -1, -1):
        if _PRICE.match(block[i]):
            for near in (block[i - 1] if i else "", block[i + 1] if i + 1 < len(block) else ""):
                if near and not _NOISE.match(near) and not _PRICE.match(near):
                    return near, block[i]
            return "(제목 못 읽음)", block[i]
    names = [b for b in block if not _NOISE.match(b)]
    return (names[-1] if names else "(제목 못 읽음)"), ""


def parse_listings(text):
    """'내 판매글' 화면에서 복사한 글자 → [{title, price, clicks}]"""
    lines = [re.sub(r"\s+", " ", x).strip() for x in (text or "").splitlines()]
    lines = [x for x in lines if x]
    out, start, i = [], 0, 0
    while i < len(lines):
        m = _CLICK.search(lines[i])
        if m:
            n, end = next((g for g in m.groups() if g), None), i
            if n is None:       # 'Clicks on listing'과 숫자가 다른 줄
                if i + 1 < len(lines) and re.fullmatch(_NUM, lines[i + 1]):
                    n, end = lines[i + 1], i + 1
                elif i > start and re.fullmatch(_NUM, lines[i - 1]):
                    n = lines[i - 1]
            if n is not None:
                title, price = _title(lines[start:i])
                out.append({"title": title[:200], "price": price[:40], "clicks": _num(n)})
                start = end + 1
                i = end
        i += 1
    return out


# ----------------------------------------------------------------------
# 계정

def list_accounts():
    with _db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM fb_accounts ORDER BY name COLLATE NOCASE, id")]
        for r in rows:
            two = c.execute("SELECT clicks FROM fb_checks WHERE account_id=? AND clicks IS NOT NULL ORDER BY id DESC LIMIT 2",
                            (r["id"],)).fetchall()
            r["clicks"] = two[0][0] if two else None
            r["delta"] = two[0][0] - two[1][0] if len(two) == 2 else None
    return rows


def get_account(acc_id):
    return next((a for a in list_accounts() if a["id"] == int(acc_id)), None)


def save_account(acc_id, name, email, password, memo, chrome="", key="", clear_key=False):
    """password와 key(2단계 인증 키)가 비어 있으면 저장된 것을 그대로 둔다."""
    if not name:
        raise ValueError("계정 이름을 입력하세요.")
    if chrome and chrome not in chrome_profiles():
        raise ValueError("그 크롬 프로필을 찾을 수 없습니다. 다시 고르세요.")
    old = get_account(acc_id) if acc_id else None
    if acc_id and not old:
        raise ValueError("계정을 찾을 수 없습니다.")
    key = totp.clean_key(key) if key.strip() else ""
    ref, kref = (old["secret"], old["totp"]) if old else ("", "")
    if password:
        ref = secretbox.save(password, ref)
    if key:
        kref = secretbox.save(key, kref)
    elif clear_key and kref:
        secretbox.delete(kref)
        kref = ""
    with store._lock, _db() as c:
        if old:
            c.execute("UPDATE fb_accounts SET name=?, email=?, secret=?, memo=?, chrome=?, totp=? WHERE id=?",
                      (name, email, ref, memo, chrome, kref, old["id"]))
            return old["id"]
        return c.execute("INSERT INTO fb_accounts(name, email, secret, memo, created_at, chrome, totp) VALUES (?,?,?,?,?,?,?)",
                         (name, email, ref, memo, _now(), chrome, kref)).lastrowid


def delete_account(acc_id):
    a = get_account(acc_id)
    if not a:
        return
    secretbox.delete(a["secret"])
    if a["totp"]:
        secretbox.delete(a["totp"])
    with store._lock, _db() as c:
        c.execute("DELETE FROM fb_listings WHERE check_id IN (SELECT id FROM fb_checks WHERE account_id=?)", (a["id"],))
        c.execute("DELETE FROM fb_checks WHERE account_id=?", (a["id"],))
        c.execute("DELETE FROM fb_accounts WHERE id=?", (a["id"],))
    shutil.rmtree(profile_dir(a["id"]), ignore_errors=True)


def login_code(acc_id):
    """지금 쓸 6자리 인증 코드와 남은 초. 키 자체는 화면으로 보내지 않는다."""
    a = get_account(acc_id)
    if not a or not a["totp"]:
        raise ValueError("2단계 인증 키가 저장되어 있지 않습니다. 계정 정보에서 먼저 넣으세요.")
    return totp.code(secretbox.load(a["totp"]))


def password(acc_id):
    a = get_account(acc_id)
    return secretbox.load(a["secret"]) if a else ""


# ----------------------------------------------------------------------
# 점검 기록

def add_check(acc_id, health, ads, issue, clicks=None, listings=()):
    if health not in HEALTH or ads not in ADS:
        raise ValueError("상태 값을 다시 고르세요.")
    if not get_account(acc_id):
        raise ValueError("계정을 찾을 수 없습니다.")
    if listings:
        clicks = sum(x["clicks"] for x in listings)
    now = _now()
    with store._lock, _db() as c:
        cid = c.execute("INSERT INTO fb_checks(account_id, checked_at, health, ads, issue, clicks) VALUES (?,?,?,?,?,?)",
                        (acc_id, now, health, ads, issue, clicks)).lastrowid
        c.executemany("INSERT INTO fb_listings(check_id, title, price, clicks) VALUES (?,?,?,?)",
                      [(cid, x["title"], x["price"], x["clicks"]) for x in listings])
        c.execute("UPDATE fb_accounts SET health=?, ads=?, issue=?, checked_at=? WHERE id=?", (health, ads, issue, now, acc_id))
    return cid


def list_checks(acc_id, limit=30):
    with _db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM fb_checks WHERE account_id=? ORDER BY id DESC LIMIT ?", (acc_id, limit))]


def latest_listings(acc_id):
    """마지막으로 붙여넣은 판매글 목록 + 그 전 점검과의 차이. (점검 시각, 목록)"""
    with _db() as c:
        ids = c.execute("SELECT DISTINCT k.id, k.checked_at FROM fb_checks k JOIN fb_listings l ON l.check_id=k.id "
                        "WHERE k.account_id=? ORDER BY k.id DESC LIMIT 2", (acc_id,)).fetchall()
        if not ids:
            return None, []
        get = lambda cid: [dict(r) for r in c.execute("SELECT * FROM fb_listings WHERE check_id=? ORDER BY clicks DESC, id", (cid,))]  # noqa: E731
        rows, prev = get(ids[0][0]), {}
        for r in (get(ids[1][0]) if len(ids) > 1 else []):
            prev.setdefault((r["title"], r["price"]), []).append(r["clicks"])
        for r in rows:
            same = prev.get((r["title"], r["price"]))
            r["delta"] = r["clicks"] - same.pop(0) if same else None
        return ids[0][1], rows


# ----------------------------------------------------------------------
# 크롬 창 열기: 이미 로그인된 크롬 프로필, 없으면 계정별 전용 창

def _chrome_data():
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Google/Chrome")
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data")
    return os.path.expanduser("~/.config/google-chrome")


def chrome_profiles():
    """이 컴퓨터 크롬의 프로필 {폴더: 이름 (구글 이메일)}. 이름만 읽고 쿠키나 비밀번호는 보지 않는다."""
    try:
        with open(os.path.join(_chrome_data(), "Local State"), encoding="utf-8") as f:
            info = json.load(f)["profile"]["info_cache"]
        rows = {k: v.get("name", k) + (f" ({v['user_name']})" if v.get("user_name") else "") for k, v in info.items()}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}
    return dict(sorted(rows.items(), key=lambda x: x[1].lower()))


def profile_dir(acc_id):
    return os.path.join(store.DATA_DIR, "fb-profiles", str(int(acc_id)))


def browser_args(account, url, candidates):
    exes = [e for e in candidates if os.path.isfile(e)]
    if account["chrome"]:
        exe = next((e for e in exes if os.path.basename(e).lower() in ("google chrome", "chrome.exe", "google-chrome")), None)
        if not exe:
            raise ValueError("Google Chrome을 찾지 못했습니다.")
        if account["chrome"] not in chrome_profiles():
            raise ValueError("연결한 크롬 프로필이 없어졌습니다. 계정 정보에서 다시 고르세요.")
        return [exe, f"--profile-directory={account['chrome']}", url]
    if not exes:
        raise ValueError("Chrome이나 Edge를 찾지 못했습니다. Chrome을 설치하세요.")
    path = profile_dir(account["id"])
    os.makedirs(path, mode=0o700, exist_ok=True)
    return [exes[0], f"--user-data-dir={path}", "--no-first-run", "--no-default-browser-check", url]


def open_browser(acc_id, key):
    if phone.ON:            # 폰의 Facebook 앱(없으면 브라우저). 어느 계정인지는 그 앱에 로그인된 대로
        return phone.bridge.openUrl(LINKS[key][1])
    from .desktop import _browser_candidates
    args = browser_args(get_account(acc_id), LINKS[key][1], _browser_candidates())
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, **kw)
