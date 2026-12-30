"""비밀번호 보관: Mac은 키체인, Windows는 사용자 계정으로 암호화(DPAPI).

앱 데이터 파일에는 비밀번호를 그대로 적지 않는다. 저장할 때 돌려주는 '표'(ref)만 DB에 둔다.
"""
import base64
import subprocess
import sys
import uuid

from . import phone

SERVICE = "PhoneExchange Facebook"


class SecretError(Exception):
    pass


def _security(args, stdin=None):
    try:
        return subprocess.run(["/usr/bin/security", *args], input=stdin, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise SecretError("Mac 키체인을 쓸 수 없습니다.") from None


def _dpapi(data, protect):
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        raise SecretError("이 앱 버전에서는 암호화를 쓸 수 없습니다. 새 설치 파일로 다시 설치하세요.") from None

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):   # 0x1 = 창 띄우지 않음
        raise SecretError("Windows 암호화에 실패했습니다.")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.data, ctypes.c_void_p))


def save(secret, ref=""):
    """비밀번호를 보관하고 DB에 둘 ref를 돌려준다. (ref를 주면 그 항목을 바꿈)"""
    if phone.ON:
        return phone.encrypt(secret)
    b64 = base64.b64encode(secret.encode("utf-8")).decode("ascii")
    if sys.platform == "darwin":
        key = ref[4:] if ref.startswith("mac:") else uuid.uuid4().hex
        # 명령줄 인자로 넘기면 다른 프로그램에 보일 수 있어 표준 입력으로 넘긴다
        _security(["-i"], f'add-generic-password -U -s "{SERVICE}" -a {key} -w {b64}\n')
        ref = "mac:" + key
        if load(ref) != secret:
            raise SecretError("키체인에 저장하지 못했습니다.")
        return ref
    if sys.platform == "win32":
        return "win:" + base64.b64encode(_dpapi(secret.encode("utf-8"), True)).decode("ascii")
    raise SecretError("이 컴퓨터에서는 비밀번호 보관을 지원하지 않습니다 (Mac·Windows만).")


def load(ref):
    if not ref:
        return ""
    if ref.startswith("and:") and phone.ON:
        try:
            return phone.decrypt(ref)
        except Exception:
            raise SecretError("폰에 보관한 비밀번호를 풀지 못했습니다. 다시 입력해 주세요.") from None
    if ref.startswith("mac:") and sys.platform == "darwin":
        r = _security(["find-generic-password", "-s", SERVICE, "-a", ref[4:], "-w"])
        if r.returncode:
            raise SecretError("키체인에서 비밀번호를 찾지 못했습니다. 다시 입력해 주세요.")
        return base64.b64decode(r.stdout.strip()).decode("utf-8")
    if ref.startswith("win:") and sys.platform == "win32":
        return _dpapi(base64.b64decode(ref[4:]), False).decode("utf-8")
    raise SecretError("다른 컴퓨터에서 저장한 비밀번호입니다. 다시 입력해 주세요.")


def delete(ref):
    if ref.startswith("mac:") and sys.platform == "darwin":
        _security(["delete-generic-password", "-s", SERVICE, "-a", ref[4:]])
