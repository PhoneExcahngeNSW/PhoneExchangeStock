"""GitHub Releases에서 새 버전을 확인하고 설치한다.

릴리스에 올라가는 파일 (packaging/build.py 가 만든다):
  app-code-<버전>.zip   앱 코드(app/ 폴더). 앱 안에서 바로 업데이트할 때 쓴다.
  app-code-<버전>.json  {"version", "sha256", "launcher_api"} — 무결성·호환 확인용
  PartsReorder-<버전>-mac.zip / -windows-setup.exe / -windows.zip  새로 설치할 때

코드 업데이트는 사용자 폴더(code/<버전>/app)에 풀고 current.json 에 기록한다.
실행기(launcher.py)가 다음 실행 때 이 코드를 먼저 읽는다. 문제가 있으면 설치된 기본 코드로 돌아간다.
"""
import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.parse
import urllib.request
import zipfile

from . import build_info, store
from .version import LAUNCHER_API, VERSION

from . import netssl

netssl.setup()   # 설치한 앱에서도 HTTPS 인증서가 있도록

_log = logging.getLogger(__name__)
API = os.environ.get("REORDER_UPDATE_API", "https://api.github.com")   # 테스트 때만 바꿈
_state = {"checked_at": 0, "result": None, "error": None}
_lock = threading.Lock()
_checking = threading.Lock()
RECHECK = 1800      # 창을 열 때 이보다 오래된 결과면 다시 확인한다 (초)


def parse_version(v):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in (nums + ["0", "0", "0"])[:3])


def clean_repo(v):
    """'owner/name' 만 남긴다. github.com 주소(릴리스 페이지 등)를 붙여 넣어도 된다."""
    v = (v or "").strip()
    m = re.search(r"github\.com[/:]+([\w.-]+)/([\w.-]+)", v)
    if m:
        return m.group(1) + "/" + re.sub(r"\.git$", "", m.group(2))
    parts = [x for x in v.strip("/").split("/") if x]
    return "/".join(parts[:2])


def repo_name(settings=None):
    s = settings or store.load_settings()
    return clean_repo(s.get("update_repo") or build_info.REPO or "")


def code_dir():
    return os.path.join(store.DATA_DIR, "code")


class _StripAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """다운로드가 다른 주소(GitHub 파일 저장소)로 넘어갈 때 토큰을 보내지 않는다."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            for h in ("Authorization", "authorization"):
                new.headers.pop(h, None)
                new.unredirected_hdrs.pop(h, None)
        return new


_opener = urllib.request.build_opener(_StripAuthOnRedirect)


def _request(url, token="", accept="application/vnd.github+json", timeout=30):
    headers = {"Accept": accept, "User-Agent": "PartsReorder/" + VERSION}
    if token:
        headers["Authorization"] = "Bearer " + token
    with _opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read()


def _asset_bytes(asset, token):
    if token:   # 비공개 저장소: API 주소로 받는다
        return _request(asset["url"], token, accept="application/octet-stream", timeout=120)
    return _request(asset["browser_download_url"], accept="application/octet-stream", timeout=120)


def check(settings=None, force=False):
    """최신 릴리스 확인. 반환 dict: current, latest, newer, can_update, needs_reinstall, page, notes, error"""
    s = settings or store.load_settings()
    repo = repo_name(s)
    with _lock:
        if not force and _state["result"] and time.time() - _state["checked_at"] < 3600:
            return _state["result"]
    res = {"current": VERSION, "latest": None, "newer": False, "can_update": False,
           "needs_reinstall": False, "page": "", "notes": "", "error": None, "repo": repo}
    if not repo:
        res["error"] = "업데이트 저장소가 설정되지 않았습니다."
        return res
    try:
        rel = json.loads(_request(f"{API}/repos/{repo}/releases/latest", s.get("update_token", "")))
        latest = rel.get("tag_name", "").lstrip("v")
        res.update(latest=latest, page=rel.get("html_url", ""), notes=(rel.get("body") or "")[:2000],
                   newer=parse_version(latest) > parse_version(VERSION))
        assets = {a["name"]: a for a in rel.get("assets", [])}
        meta_a = assets.get(f"app-code-{latest}.json")
        code_a = assets.get(f"app-code-{latest}.zip")
        if res["newer"] and meta_a and code_a:
            meta = json.loads(_asset_bytes(meta_a, s.get("update_token", "")))
            if int(meta.get("launcher_api", 1)) > LAUNCHER_API:
                res["needs_reinstall"] = True
            else:
                res["can_update"] = True
        elif res["newer"]:
            res["needs_reinstall"] = True
        res["installers"] = {k: v["browser_download_url"] for k, v in assets.items()
                             if k.startswith("PartsReorder-")}
    except urllib.error.HTTPError as e:
        res["error"] = ("저장소나 릴리스를 찾을 수 없습니다 (비공개 저장소면 토큰이 필요합니다)."
                        if e.code == 404 else f"GitHub 응답 오류 {e.code}")
    except Exception as e:   # 네트워크 등
        res["error"] = f"업데이트 확인 실패: {e}"
    with _lock:
        _state.update(checked_at=time.time(), result=res)
    return res


def notice():
    """앱 창을 열었을 때 보여 줄 새 버전 안내. 자동 확인을 껐거나, 최신이거나, 확인에 실패하면 {}."""
    s = store.load_settings()
    if not s.get("update_auto_check", True) or not repo_name(s):
        return {}
    with _checking:         # 켜자마자 뒤에서 도는 확인과 겹치면 그 결과를 기다려 같이 쓴다
        res = _state["result"] if time.time() - _state["checked_at"] < RECHECK else None
        res = res or check(s, force=True)
    if res.get("error") or not res.get("newer"):
        return {}
    return {k: res[k] for k in ("current", "latest", "can_update", "page")}


def cached():
    return _state["result"]


def install(settings=None):
    """새 코드 내려받기 → 무결성 확인 → 사용자 폴더에 설치. 반환: 설치한 버전"""
    s = settings or store.load_settings()
    res = check(s, force=True)
    if not res.get("can_update"):
        raise RuntimeError(res.get("error") or ("새 설치 파일이 필요합니다." if res.get("needs_reinstall")
                                                else "이미 최신 버전입니다."))
    repo, token, ver = res["repo"], s.get("update_token", ""), res["latest"]
    rel = json.loads(_request(f"{API}/repos/{repo}/releases/latest", token))
    assets = {a["name"]: a for a in rel.get("assets", [])}
    meta = json.loads(_asset_bytes(assets[f"app-code-{ver}.json"], token))
    data = _asset_bytes(assets[f"app-code-{ver}.zip"], token)
    if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
        raise RuntimeError("내려받은 파일이 손상되었습니다 (확인값 불일치). 다시 시도하세요.")
    return install_zip(data, ver)


def install_zip(data, ver):
    target = os.path.join(code_dir(), ver)
    tmp = target + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():   # 경로 탈출 방지
            if n.startswith("/") or ".." in n.replace("\\", "/").split("/") or not n.startswith("app/"):
                raise RuntimeError("업데이트 파일 형식이 올바르지 않습니다.")
        z.extractall(tmp)
    with open(os.path.join(tmp, "app", "version.py"), encoding="utf-8") as f:
        if f'"{ver}"' not in f.read():
            raise RuntimeError("업데이트 파일의 버전이 맞지 않습니다.")
    shutil.rmtree(target, ignore_errors=True)
    os.replace(tmp, target)
    with open(os.path.join(code_dir(), "current.json"), "w", encoding="utf-8") as f:
        json.dump({"version": ver, "path": target, "previous": VERSION}, f)
    _cleanup(keep={ver, VERSION})
    _log.info("업데이트 설치: %s → %s", VERSION, ver)
    return ver


def _cleanup(keep):
    try:
        for name in os.listdir(code_dir()):
            p = os.path.join(code_dir(), name)
            if os.path.isdir(p) and name not in keep:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def background_checker(stop):
    """시작할 때와 12시간마다 새 버전 확인 (설정에서 끌 수 있음)."""
    while True:
        try:
            notice()
        except Exception:
            _log.exception("update check failed")
        if stop.wait(12 * 3600):
            return
