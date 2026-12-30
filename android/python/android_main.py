"""안드로이드 앱의 파이썬 시작점. 설치 파일(APK)에 들어가며, 앱 안 업데이트로는 바뀌지 않는다.

켤 때마다: 받아 둔 새 코드 고르기 → 더 새 버전이 있으면 받기 → 켜기.
새 코드가 시작에 실패하면 기록하고 설치 파일에 든 코드로 켠다.
"""
import json
import os
import threading

WAIT = 20       # 새 버전 확인과 내려받기를 이만큼만 기다린다(초). 넘으면 지금 버전으로 켠다


def _pick():
    import launcher
    launcher._purge_app_modules()
    return launcher._pick_updated_code()


def _failed_version():
    """전에 시작하지 못한 버전. 같은 것을 다시 받지 않는다."""
    import launcher
    try:
        with open(launcher._current_file(), encoding="utf-8") as f:
            cur = json.load(f)
        return cur.get("version") if cur.get("failed") else None
    except (OSError, ValueError):
        return None


def _update():
    """새 버전이 있으면 설치한다. → 설치했으면 True. 인터넷이 없거나 느리면 그냥 넘어간다."""
    done = []

    def go():
        try:
            from app import updater
            new = updater.notice()
            if new.get("can_update") and new["latest"] != _failed_version():
                updater.install()
                done.append(1)
        except Exception as e:      # 업데이트 때문에 앱이 안 켜지면 안 된다
            print("업데이트 건너뜀:", e)
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(WAIT)
    return bool(done) and not t.is_alive()


def start(files_dir, bridge):
    import sys

    import launcher
    os.environ["REORDER_DATA_DIR"] = os.path.join(files_dir, "data")
    os.environ["REORDER_PHONE"] = "1"
    os.makedirs(os.environ["REORDER_DATA_DIR"], exist_ok=True)
    path = _pick()
    if _update():
        if path in sys.path:
            sys.path.remove(path)
        path = _pick()
    try:
        from app import phone
        port, cookie = phone.start(bridge)
    except Exception as e:
        if not path:
            raise
        launcher._mark_failed(e)
        sys.path.remove(path)
        launcher._purge_app_modules()
        from app import phone
        port, cookie = phone.start(bridge)
    return [port, cookie]
