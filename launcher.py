"""앱 시작점 (설치된 앱과 run.py 모두 여기서 시작).

앱 안에서 받은 업데이트(사용자 폴더 code/<버전>/app)가 설치된 기본 코드보다 새로우면 그 코드를 쓴다.
업데이트 코드가 시작에 실패하면 기록해 두고 기본 코드로 실행한다.
"""
import json
import os
import re
import sys


def _data_dir():
    if os.environ.get("REORDER_DATA_DIR"):
        return os.environ["REORDER_DATA_DIR"]
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "PartsReorder")


def _ver(text, name):
    m = re.search(name + r'\s*=\s*["\']?([0-9.]+)', text)
    return m.group(1) if m else "0"


def _tuple(v):
    return tuple(int(x) for x in (re.findall(r"\d+", v) + ["0", "0", "0"])[:3])


def _purge_app_modules():
    for k in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
        del sys.modules[k]


def _current_file():
    return os.path.join(_data_dir(), "code", "current.json")


def _pick_updated_code():
    try:
        with open(_current_file(), encoding="utf-8") as f:
            cur = json.load(f)
    except (OSError, ValueError):
        return None
    path = cur.get("path") or ""
    if cur.get("failed") or not os.path.isfile(os.path.join(path, "app", "version.py")):
        return None
    with open(os.path.join(path, "app", "version.py"), encoding="utf-8") as f:
        text = f.read()
    from app import version as bundled
    if _tuple(_ver(text, "VERSION")) <= _tuple(bundled.VERSION):
        return None                       # 설치된 앱이 같거나 더 새로움
    if int(_ver(text, "LAUNCHER_API")) > bundled.LAUNCHER_API:
        return None                       # 새 설치 파일이 필요한 업데이트
    _purge_app_modules()
    sys.path.insert(0, path)
    return path


def _mark_failed(err):
    try:
        with open(_current_file(), encoding="utf-8") as f:
            cur = json.load(f)
        cur["failed"] = str(err)[:500]
        with open(_current_file(), "w", encoding="utf-8") as f:
            json.dump(cur, f)
    except (OSError, ValueError):
        pass


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.append(here)
    path = None
    try:
        path = _pick_updated_code()
        from app import desktop, server  # noqa: F401  (업데이트 코드가 정상인지 미리 읽어 봄)
    except Exception as e:           # 업데이트 코드에 문제 → 기본 코드로
        if path:
            _mark_failed(e)
            if path in sys.path:
                sys.path.remove(path)
            _purge_app_modules()
        from app import desktop
    desktop.main()


if __name__ == "__main__":
    main()
