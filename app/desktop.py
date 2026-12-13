"""데스크톱 앱 실행: 서버 시작 → 브라우저 열기. 이미 켜져 있으면 브라우저만 연다."""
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


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _setup_logging()
    restarted = "--restarted" in argv
    other = running_instance()
    if other and not restarted:
        _log.info("이미 실행 중 (v%s) → 브라우저만 엽니다", other.get("version"))
        webbrowser.open(URL)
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
        webbrowser.open(URL)
        return
    stop = threading.Event()
    threading.Thread(target=server.scheduler_loop, args=(stop,), daemon=True).start()
    threading.Thread(target=updater.background_checker, args=(stop,), daemon=True).start()
    if "--no-browser" not in argv and not restarted:
        threading.Timer(0.6, webbrowser.open, args=(URL,)).start()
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
