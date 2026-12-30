#!/usr/bin/env python3
"""안드로이드 빌드 준비: 앱 코드를 안드로이드 프로젝트 안에 복사하고 업데이트 저장소 이름을 넣는다."""
import os
import re
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "android", "app", "src", "main", "python")

repo = os.environ.get("GITHUB_REPOSITORY") or ""
if not repo:
    url = subprocess.run(["git", "-C", ROOT, "remote", "get-url", "origin"], capture_output=True, text=True).stdout
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", url)
    repo = m.group(1) if m else ""
shutil.rmtree(OUT, ignore_errors=True)
shutil.copytree(os.path.join(ROOT, "app"), os.path.join(OUT, "app"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
shutil.copy2(os.path.join(ROOT, "launcher.py"), OUT)
shutil.copy2(os.path.join(ROOT, "android", "python", "android_main.py"), OUT)
with open(os.path.join(OUT, "app", "build_info.py"), "w", encoding="utf-8") as f:
    f.write(f'"""빌드할 때 자동으로 채워진다."""\nREPO = {repo!r}\n')
print("안드로이드 코드 준비 완료. 업데이트 저장소:", repo or "없음")
