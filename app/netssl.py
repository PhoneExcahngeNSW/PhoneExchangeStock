"""HTTPS 인증서 목록 준비.

설치한 앱(PyInstaller)에는 파이썬이 쓰는 인증서 목록이 없어서 Odoo·GitHub 접속이
CERTIFICATE_VERIFY_FAILED 로 실패할 수 있다. 순서대로 시도한다:
  1) certifi (빌드에 포함)  2) Mac 시스템 인증서(키체인)  3) 파이썬 기본값
Windows는 파이썬이 윈도우 인증서 저장소를 자동으로 읽으므로 기본값으로 충분하다.
"""
import logging
import os
import ssl
import subprocess
import sys

_log = logging.getLogger(__name__)
_done = False


def _mac_bundle():
    if sys.platform != "darwin":
        return None
    try:
        from . import store
        path = os.path.join(store.DATA_DIR, "system-certs.pem")
    except Exception:   # noqa: BLE001
        path = os.path.join(os.path.expanduser("~"), ".partsreorder-certs.pem")
    try:
        pem = subprocess.run(["/usr/bin/security", "find-certificate", "-a", "-p",
                              "/System/Library/Keychains/SystemRootCertificates.keychain"],
                             capture_output=True, timeout=20).stdout
        if b"BEGIN CERTIFICATE" not in pem:
            return None
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(pem)
        return path
    except Exception as e:   # noqa: BLE001
        _log.warning("Mac 시스템 인증서를 읽지 못함: %s", e)
        return None


def _default_works():
    ctx = ssl.create_default_context()
    return bool(ctx.get_ca_certs()) or bool(ssl.get_default_verify_paths().cafile and
                                             os.path.exists(ssl.get_default_verify_paths().cafile))


def setup():
    """한 번만: 모든 urllib HTTPS 접속이 쓸 인증서 목록을 정한다."""
    global _done
    if _done:
        return
    _done = True
    cafile = None
    try:
        import certifi
        cafile = certifi.where()
    except Exception:   # noqa: BLE001
        if not _default_works():
            cafile = _mac_bundle()
    if cafile:
        ssl._create_default_https_context = lambda *a, **k: ssl.create_default_context(cafile=cafile)  # noqa: SLF001
        _log.info("HTTPS 인증서: %s", cafile)
