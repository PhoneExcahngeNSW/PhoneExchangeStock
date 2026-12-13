#!/usr/bin/env python3
"""소스에서 실행: python3 run.py  → 브라우저에서 http://localhost:8765"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import launcher  # noqa: E402

if __name__ == "__main__":
    launcher.main()
