"""설치 파일 만들기.

  python packaging/build.py            현재 컴퓨터용 앱 (Mac → .app, Windows → .exe + 설치 파일)
  python packaging/build.py --code     앱 안 업데이트용 코드 묶음만 (app-code-<버전>.zip/.json)

결과는 release/ 폴더에 생긴다. GitHub에서는 .github/workflows/release.yml 이 자동으로 실행한다.
필요: pip install pyinstaller (Windows는 tzdata 도)
"""
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REL = os.path.join(ROOT, "release")
NAME = "PartsReorder"
DISPLAY = "수리·악세사리 자동주문"
BUNDLE_ID = "au.com.phonexchange.partsreorder"

# 앱 안 업데이트로 새 코드가 쓸 수 있도록 표준 라이브러리를 넉넉히 넣어 둔다
HIDDEN = ["csv", "xml.etree.ElementTree", "xml.sax.saxutils", "zipfile", "hashlib", "hmac", "shutil",
          "tempfile", "uuid", "decimal", "statistics", "calendar", "email.utils", "http.client",
          "http.cookies", "ssl", "base64", "gzip", "difflib", "textwrap", "dataclasses", "enum",
          "functools", "itertools", "collections", "heapq", "bisect", "string", "unicodedata",
          "zoneinfo", "sqlite3", "concurrent.futures", "queue", "logging.handlers", "plistlib",
          "mimetypes", "html.parser", "urllib.request", "urllib.parse", "wsgiref.simple_server",
          "socketserver", "secrets", "webbrowser", "subprocess", "glob", "fnmatch", "pathlib", "copy",
          "pprint", "traceback", "struct", "io", "codecs", "locale", "platform", "getpass", "ctypes", "ctypes.wintypes"]


def version():
    with open(os.path.join(ROOT, "app", "version.py"), encoding="utf-8") as f:
        t = f.read()
    return (re.search(r'VERSION\s*=\s*"([^"]+)"', t).group(1),
            int(re.search(r"LAUNCHER_API\s*=\s*(\d+)", t).group(1)))


def write_build_info():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if repo:
        with open(os.path.join(ROOT, "app", "build_info.py"), "w", encoding="utf-8") as f:
            f.write('"""빌드할 때 자동으로 채워진다 (GitHub 저장소 이름). 직접 고칠 필요 없음."""\n')
            f.write(f"REPO = {repo!r}\n")


def build_code(ver, api):
    """app/ 폴더를 묶는다 (앱 안 업데이트용)."""
    os.makedirs(REL, exist_ok=True)
    out = os.path.join(REL, f"app-code-{ver}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(os.path.join(ROOT, "app")):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for fn in sorted(files):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(base, fn)
                arc = os.path.relpath(full, ROOT).replace(os.sep, "/")
                info = zipfile.ZipInfo(arc, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as f:
                    z.writestr(info, f.read())
    with open(out, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(REL, f"app-code-{ver}.json"), "w", encoding="utf-8") as f:
        json.dump({"version": ver, "sha256": sha, "launcher_api": api}, f)
    print("코드 묶음:", out)


def pyinstaller(ver):
    sep = ";" if sys.platform == "win32" else ":"
    icon = os.path.join(HERE, "icon.icns" if sys.platform == "darwin" else "icon.ico")
    args = [sys.executable, "-m", "PyInstaller", os.path.join(ROOT, "launcher.py"),
            "--name", NAME, "--noconfirm", "--clean", "--windowed", "--icon", icon,
            "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"),
            "--specpath", os.path.join(ROOT, "build"),
            "--paths", ROOT, "--collect-submodules", "app",
            "--add-data", f"{os.path.join(ROOT, 'app', 'static')}{sep}app/static"]
    for h in HIDDEN:
        args += ["--hidden-import", h]
    if sys.platform == "darwin":
        args += ["--osx-bundle-identifier", BUNDLE_ID]
    try:
        import certifi  # noqa: F401  (HTTPS 인증서 목록 — 없으면 Odoo·GitHub 접속이 실패)
        args += ["--collect-data", "certifi", "--hidden-import", "certifi"]
    except ImportError:
        sys.exit("먼저 'pip install certifi' 를 실행하세요.")
    try:
        import tzdata  # noqa: F401  (Windows에는 시간대 정보가 없어서 함께 넣음)
        args += ["--collect-data", "tzdata", "--hidden-import", "tzdata"]
    except ImportError:
        if sys.platform == "win32":
            sys.exit("Windows에서는 먼저 'pip install tzdata' 를 실행하세요.")
    subprocess.check_call(args, cwd=ROOT)


def package_mac(ver):
    app = os.path.join(ROOT, "dist", f"{NAME}.app")
    plist = os.path.join(app, "Contents", "Info.plist")
    with open(plist, "rb") as f:
        p = plistlib.load(f)
    p.update({"CFBundleDisplayName": DISPLAY, "CFBundleShortVersionString": ver, "CFBundleVersion": ver,
              "LSUIElement": True,               # 화면 창이 없는 앱 (브라우저로 사용) → Dock에 안 남음
              "LSMinimumSystemVersion": "11.0", "NSHumanReadableCopyright": DISPLAY})
    with open(plist, "wb") as f:
        plistlib.dump(p, f)
    subprocess.check_call(["codesign", "--force", "--deep", "--sign", "-", app])   # 수정 후 다시 서명(임시 서명)
    os.makedirs(REL, exist_ok=True)
    out = os.path.join(REL, f"{NAME}-{ver}-mac.zip")
    if os.path.exists(out):
        os.remove(out)
    subprocess.check_call(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", app, out])
    print("Mac 앱:", out)


def package_windows(ver):
    os.makedirs(REL, exist_ok=True)
    folder = os.path.join(ROOT, "dist", NAME)
    zip_base = os.path.join(REL, f"{NAME}-{ver}-windows")
    shutil.make_archive(zip_base, "zip", os.path.join(ROOT, "dist"), NAME)
    print("Windows 압축본:", zip_base + ".zip")
    iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if os.path.exists(iscc) or shutil.which("iscc"):
        subprocess.check_call([iscc, f"/DAppVersion={ver}", f"/DSourceDir={folder}", f"/DOutDir={REL}",
                               os.path.join(HERE, "windows_installer.iss")])
        print("Windows 설치 파일:", os.path.join(REL, f"{NAME}-{ver}-windows-setup.exe"))
    else:
        print("Inno Setup이 없어 설치 파일(setup.exe)은 건너뜀 — 압축본은 만들었습니다.")


def main():
    for stream in (sys.stdout, sys.stderr):   # Windows 콘솔(cp1252)에서 한글 출력 오류 방지
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ver, api = version()
    write_build_info()
    if "--code" in sys.argv:
        build_code(ver, api)
        return
    pyinstaller(ver)
    if sys.platform == "darwin":
        package_mac(ver)
    elif sys.platform == "win32":
        package_windows(ver)


if __name__ == "__main__":
    main()
