"""컴퓨터를 켜고 로그인하면 앱이 창 없이 자동으로 시작되게 (매일 자동 실행이 빠지지 않도록).

Mac: ~/Library/LaunchAgents 에 plist / Windows: 현재 사용자 '시작 프로그램' 레지스트리.
설치된 앱(.app / .exe)에서만 동작한다. 소스로 실행 중이면 지원하지 않음.
"""
import os
import plistlib
import sys

LABEL = "au.com.phonexchange.partsreorder"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def supported():
    return bool(getattr(sys, "frozen", False)) and sys.platform in ("darwin", "win32")


def _mac_plist():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")


def is_enabled():
    if not supported():
        return False
    if sys.platform == "darwin":
        return os.path.exists(_mac_plist())
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, "PartsReorder")
            return True
    except OSError:
        return False


def set_enabled(on):
    if not supported():
        return False
    if sys.platform == "darwin":
        path = _mac_plist()
        if on:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump({"Label": LABEL, "ProgramArguments": [sys.executable, "--no-browser"],
                               "RunAtLoad": True, "ProcessType": "Interactive"}, f)
        elif os.path.exists(path):
            os.remove(path)
        return True
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "PartsReorder", 0, winreg.REG_SZ, f'"{sys.executable}" --no-browser')
        else:
            try:
                winreg.DeleteValue(k, "PartsReorder")
            except OSError:
                pass
    return True
