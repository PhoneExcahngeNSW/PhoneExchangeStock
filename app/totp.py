"""2단계 인증 6자리 코드 (RFC 6238: SHA1, 30초). 인터넷을 쓰지 않고 이 컴퓨터의 시계로 계산한다."""
import base64
import hashlib
import hmac
import re
import struct
import time
from urllib.parse import parse_qs, urlsplit


def clean_key(text):
    """설정 키나 otpauth:// 주소 → 정리한 키. 틀리면 ValueError."""
    text = (text or "").strip()
    if text.lower().startswith("otpauth://"):
        q = {k.lower(): v[0] for k, v in parse_qs(urlsplit(text).query).items()}
        if q.get("digits", "6") != "6" or q.get("period", "30") != "30" or q.get("algorithm", "SHA1").upper() != "SHA1":
            raise ValueError("이 앱이 지원하지 않는 방식의 인증 키입니다.")
        text = q.get("secret", "")
    key = re.sub(r"[\s-]", "", text).upper().rstrip("=")
    if re.fullmatch(r"\d{6}|\d{8}", key):
        raise ValueError("이것은 한 번 쓰는 코드입니다. 여기에는 Facebook이 인증 앱을 설정할 때 보여 주는 긴 키(영문과 숫자, 보통 32자)를 넣으세요.")
    if not re.fullmatch(r"[A-Z2-7]{16,128}", key):
        raise ValueError("인증 키가 올바르지 않습니다. 영문 A~Z와 숫자 2~7로 된 16자 이상의 키입니다.")
    _bytes(key)
    return key


def _bytes(key):
    try:
        return base64.b32decode(key + "=" * (-len(key) % 8))
    except ValueError:
        raise ValueError("인증 키가 올바르지 않습니다. 빠진 글자가 없는지 확인하세요.")


def code(key, now=None):
    """(6자리 코드, 바뀔 때까지 남은 초)"""
    now = int(time.time() if now is None else now)
    h = hmac.new(_bytes(key), struct.pack(">Q", now // 30), hashlib.sha1).digest()
    at = h[-1] & 15
    return f"{(struct.unpack('>I', h[at:at + 4])[0] & 0x7FFFFFFF) % 1000000:06d}", 30 - now % 30
