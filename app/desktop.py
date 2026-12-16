"""데스크톱 앱 실행: 서버 시작 → 앱 창 열기. 이미 켜져 있으면 창만 연다.

앱 창 = Chrome(없으면 Edge)의 '앱 모드' 창 (주소창·탭 없는 별도 창).
평소 쓰는 브라우저 프로필을 그대로 쓰므로 공급업체 사이트 로그인이 유지된다.
둘 다 없으면 기본 브라우저로 연다.
"""
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from . import server, store, updater
from .version import VERSION

_log = logging.getLogger(__name__)
PORT = int(os.environ.get("PORT", "8765"))
URL = f"http://localhost:{PORT}"


def _setup_logging():
    os.makedirs(store.DATA_DIR, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(os.path.join(store.DATA_DIR, "app.log"),
                                                     maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers, force=True)


def _browser_candidates():
    env = os.environ
    if sys.platform == "darwin":
        apps = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"]
        roots = ["/Applications", os.path.expanduser("~/Applications")]
        return [os.path.join(r, f"{a}.app", "Contents", "MacOS", a) for a in apps for r in roots]
    if sys.platform == "win32":
        bases = [env.get("PROGRAMFILES", r"C:\Program Files"), env.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                 env.get("LOCALAPPDATA", "")]
        rels = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        return [os.path.join(b, r) for r in rels for b in bases if b]
    return ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/microsoft-edge"]


def open_window(url=None):
    """주소창 없는 앱 창으로 연다. Chrome/Edge가 없으면 기본 브라우저."""
    url = url or URL
    if os.environ.get("REORDER_PLAIN_BROWSER") != "1":
        for exe in _browser_candidates():
            if not os.path.isfile(exe):
                continue
            try:
                kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
                if sys.platform == "win32":
                    kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                else:
                    kw["start_new_session"] = True
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,860"], **kw)
                _log.info("앱 창 열기: %s", exe)
                return
            except Exception as e:
                _log.warning("앱 창 실패 (%s): %s", exe, e)
    webbrowser.open(url)


def running_instance():
    try:
        with urllib.request.urlopen(URL + "/health", timeout=2) as r:
            d = json.loads(r.read().decode())
            return d if d.get("app") == "parts-reorder" else None
    except Exception:
        return None


def restart_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--restarted"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [sys.executable, os.path.join(root, "run.py"), "--restarted"]


def spawn_restart():
    kw = {}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen(restart_command(), close_fds=True, **kw)


def _warm_pawnit():
    """포닛 고치기 화면이 바로 열리도록 Odoo 기록을 미리 읽어 둔다 (실패해도 무시)."""
    try:
        from . import engine, pawnit, store
        s = store.load_settings()
        if s.get("api_key") and not s.get("demo_mode"):
            pawnit.warm_cache(engine.make_gateway(s))
    except Exception:   # noqa: BLE001
        pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _setup_logging()
    restarted = "--restarted" in argv
    other = running_instance()
    if other and not restarted:
        _log.info("이미 실행 중 (v%s)", other.get("version"))
        if "--no-browser" not in argv:
            open_window()
        return
    httpd = None
    for _ in range(60):    # 재시작이면 이전 프로세스가 포트를 놓을 때까지 기다림
        try:
            httpd = server.make_httpd(PORT)
            break
        except OSError:
            time.sleep(0.5)
    if httpd is None:
        _log.error("포트 %s 를 열 수 없습니다", PORT)
        open_window()
        return
    stop = threading.Event()
    threading.Thread(target=_warm_pawnit, daemon=True).start()
    if os.environ.get("REORDER_NO_SCHEDULE") != "1":     # 테스트용: 자동 실행 끄기
        threading.Thread(target=server.scheduler_loop, args=(stop,), daemon=True).start()
    threading.Thread(target=updater.background_checker, args=(stop,), daemon=True).start()
    if "--no-browser" not in argv and not restarted:
        threading.Timer(0.6, open_window).start()
    _log.info("수리·악세사리 자동주문 v%s 실행 중 → %s (데이터: %s)", VERSION, URL, store.DATA_DIR)
    print(f"\n  수리·악세사리 자동주문 v{VERSION} 실행 중 → {URL}\n  (끄려면 Ctrl+C 또는 화면의 '종료')\n", flush=True)
    server.HTTPD = httpd
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
    if server.RESTART_REQUESTED.is_set():
        spawn_restart()
