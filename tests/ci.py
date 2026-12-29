"""CI용: 고른 테스트를 돌리고, 실패하면 내용을 GitHub 화면에 표시한다. 예: python tests/ci.py AdsTests SecretBoxTests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

suite = unittest.defaultTestLoader.loadTestsFromNames([f"tests.test_app.{n}" for n in sys.argv[1:]])
res = unittest.TextTestRunner(verbosity=2).run(suite)
for test, text in (res.errors + res.failures)[:8]:
    msg = f"{test.id()}\n{text[-1500:]}".replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title=test::{msg}")
sys.exit(not res.wasSuccessful())
