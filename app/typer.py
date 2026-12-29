"""사용자가 단축키를 누르면, 앞에 있는 Facebook 창의 입력칸에 단어를 하나씩 '붙여넣기 → Enter' 해 준다.

단축키는 그 세 키가 눌렸는지만 본다. 다른 키 입력은 읽지도 저장하지도 않는다.

글을 게시하거나 다른 칸을 만지지 않는다. 단어마다 맨 앞 창이 Facebook인지 다시 보고, 아니면 바로 멈춘다.
"""
import subprocess
import sys
import threading
import time

SITE_WORD = "facebook"
HOTKEY = "⌃⌥T (Control + Option + T)" if sys.platform == "darwin" else "Ctrl + Alt + T"
ARMED_FOR = 2 * 3600                     # 광고 화면을 연 뒤 단축키가 살아 있는 시간(초)
_busy = threading.Lock()


class TyperError(Exception):
    pass


# ---------------------------------------------------------------- Mac
class _Mac:
    def __init__(self):
        import ctypes as C
        self.C = C
        fw = "/System/Library/Frameworks/{0}.framework/{0}"
        self.ax, self.cf = C.CDLL(fw.format("ApplicationServices")), C.CDLL(fw.format("CoreFoundation"))
        P = C.c_void_p
        for lib, name, res, args in (
                (self.ax, "AXIsProcessTrustedWithOptions", C.c_bool, [P]), (self.ax, "AXUIElementCreateApplication", P, [C.c_int]),
                (self.ax, "AXUIElementCopyAttributeValue", C.c_int, [P, P, C.POINTER(P)]),
                (self.ax, "CGWindowListCopyWindowInfo", P, [C.c_uint32, C.c_uint32]),
                (self.ax, "CGEventSourceKeyState", C.c_bool, [C.c_int32, C.c_uint16]),
                (self.ax, "CGEventSourceFlagsState", C.c_uint64, [C.c_int32]),
                (self.ax, "CGEventCreateKeyboardEvent", P, [P, C.c_uint16, C.c_bool]),
                (self.ax, "CGEventSetFlags", None, [P, C.c_uint64]), (self.ax, "CGEventPost", None, [C.c_uint32, P]),
                (self.cf, "CFStringCreateWithCString", P, [P, C.c_char_p, C.c_uint32]),
                (self.cf, "CFStringGetCString", C.c_bool, [P, C.c_char_p, C.c_long, C.c_uint32]),
                (self.cf, "CFArrayGetCount", C.c_long, [P]), (self.cf, "CFArrayGetValueAtIndex", P, [P, C.c_long]),
                (self.cf, "CFDictionaryGetValue", P, [P, P]), (self.cf, "CFNumberGetValue", C.c_bool, [P, C.c_long, P]),
                (self.cf, "CFDictionaryCreate", P, [P, C.POINTER(P), C.POINTER(P), C.c_long, P, P]),
                (self.cf, "CFRelease", None, [P])):
            f = getattr(lib, name)
            f.restype, f.argtypes = res, args

    def _s(self, text):
        return self.cf.CFStringCreateWithCString(None, text.encode(), 0x08000100)

    def _int(self, d, key):
        k = self._s(key)
        ref, n = self.cf.CFDictionaryGetValue(d, k), self.C.c_int(-1)
        self.cf.CFRelease(k)
        if ref:
            self.cf.CFNumberGetValue(ref, 3, self.C.byref(n))
        return n.value

    def allowed(self, prompt=True):
        """손쉬운 사용 권한이 있는지. 없으면 macOS가 허용 안내 창을 띄운다."""
        P = self.C.c_void_p
        key = self._s("AXTrustedCheckOptionPrompt")
        yes = P.in_dll(self.cf, "kCFBooleanTrue" if prompt else "kCFBooleanFalse")
        kcb = self.C.addressof(self.C.c_char.in_dll(self.cf, "kCFTypeDictionaryKeyCallBacks"))
        vcb = self.C.addressof(self.C.c_char.in_dll(self.cf, "kCFTypeDictionaryValueCallBacks"))
        opts = self.cf.CFDictionaryCreate(None, (P * 1)(key), (P * 1)(yes.value), 1, kcb, vcb)
        ok = self.ax.AXIsProcessTrustedWithOptions(opts)
        self.cf.CFRelease(opts)
        self.cf.CFRelease(key)
        return ok

    def front_pid(self):
        wins = self.ax.CGWindowListCopyWindowInfo(1 | 16, 0)
        if not wins:
            return 0
        try:
            for i in range(self.cf.CFArrayGetCount(wins)):
                d = self.cf.CFArrayGetValueAtIndex(wins, i)
                if self._int(d, "kCGWindowLayer") == 0:
                    return self._int(d, "kCGWindowOwnerPID")
            return 0
        finally:
            self.cf.CFRelease(wins)

    def _attr(self, el, name):
        key, out = self._s(name), self.C.c_void_p()
        err = self.ax.AXUIElementCopyAttributeValue(el, key, self.C.byref(out))
        self.cf.CFRelease(key)
        return out.value if not err else None

    def front_title(self):
        pid = self.front_pid()
        if pid <= 0:
            return ""
        app = self.ax.AXUIElementCreateApplication(pid)
        win = title = None
        try:
            win = self._attr(app, "AXFocusedWindow")
            title = self._attr(win, "AXTitle") if win else None
            buf = self.C.create_string_buffer(2048)
            return buf.value.decode("utf-8", "replace") if title and self.cf.CFStringGetCString(title, buf, 2048, 0x08000100) else ""
        finally:
            for x in (title, win, app):
                if x:
                    self.cf.CFRelease(x)

    def hotkey(self):
        """(단축키가 눌렸는지, 관련 키를 모두 뗐는지)"""
        t, mods = self.ax.CGEventSourceKeyState(1, 17), self.ax.CGEventSourceFlagsState(1) & 0x1E0000   # shift·ctrl·opt·cmd
        return t and mods == 0x0C0000, not t and not mods

    def _key(self, code, flags=0):
        for down in (True, False):
            e = self.ax.CGEventCreateKeyboardEvent(None, code, down)
            self.ax.CGEventSetFlags(e, flags)
            self.ax.CGEventPost(0, e)
            self.cf.CFRelease(e)
            time.sleep(0.03)

    def copy(self, text):
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=5, env={"LC_CTYPE": "UTF-8", "PATH": "/usr/bin:/bin"})

    def paste(self):
        self._key(9, 1 << 20)       # ⌘V: 자판이 한글이어도 그대로 들어간다

    def enter(self):
        self._key(36)


# ---------------------------------------------------------------- Windows
class _Win:
    def __init__(self):
        import ctypes
        self.C, self.u = ctypes, ctypes.WinDLL("user32")
        self.u.GetForegroundWindow.restype = ctypes.c_void_p
        self.u.GetAsyncKeyState.restype = ctypes.c_short
        self.u.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]

    def allowed(self, prompt=True):
        return True

    def front_title(self):
        buf = self.C.create_unicode_buffer(1024)
        self.u.GetWindowTextW(self.u.GetForegroundWindow(), buf, 1024)
        return buf.value

    def hotkey(self):
        ctrl, alt, t = (bool(self.u.GetAsyncKeyState(k) & 0x8000) for k in (0x11, 0x12, 0x54))
        return ctrl and alt and t, not (ctrl or alt or t)

    def _keys(self, *codes):
        for c in codes:
            self.u.keybd_event(c, 0, 0, 0)
        for c in reversed(codes):
            self.u.keybd_event(c, 0, 2, 0)

    def copy(self, text):
        subprocess.run(["clip"], input=text.encode("utf-16"), check=True, timeout=5, creationflags=0x08000000)

    def paste(self):
        self._keys(0x11, 0x56)

    def enter(self):
        self._keys(0x0D)


def _system():
    if sys.platform == "darwin":
        return _Mac()
    if sys.platform == "win32":
        return _Win()
    raise TyperError("이 컴퓨터에서는 자동 입력을 쓸 수 없습니다. '다음 태그 복사'를 쓰세요.")


def type_words(words, system=None, sleep=time.sleep):
    """앞에 온 Facebook 창에 words를 하나씩 넣는다. 넣은 개수를 돌려준다."""
    if not words:
        raise TyperError("넣을 태그가 없습니다.")
    if not _busy.acquire(blocking=False):
        raise TyperError("이미 태그를 넣는 중입니다.")
    try:
        s = system or _system()
        if not s.allowed():
            raise TyperError("Mac의 허용이 필요합니다. 시스템 설정 → 개인정보 보호 및 보안 → 손쉬운 사용에서 PartsReorder를 켜세요. "
                             " 켜기 싫으면 '다음 태그 복사'를 쓰면 됩니다.")
        on_site = lambda: SITE_WORD in s.front_title().lower()  # noqa: E731
        if not on_site():
            raise TyperError("Facebook 창이 앞에 있지 않아 아무것도 넣지 않았습니다.")
        done = 0
        for w in words:
            s.copy(w)
            sleep(0.15)
            if not on_site():
                raise TyperError(f"창이 바뀌어서 멈췄습니다. {len(words)}개 중 {done}개를 넣었습니다.")
            s.paste()
            sleep(0.45)
            if not on_site():
                raise TyperError(f"창이 바뀌어서 멈췄습니다. {len(words)}개 중 {done}개를 넣었습니다.")
            s.enter()
            sleep(0.35)
            done += 1
        return done
    finally:
        _busy.release()


# ---------------------------------------------------------------- 단축키
class Hotkey:
    """마지막으로 연 광고의 태그를 들고 있다가 단축키가 눌리면 넣는다."""

    def __init__(self, make=_system, sleep=time.sleep, clock=time.time):
        self._make, self._sleep, self._clock = make, sleep, clock
        self._lock, self._running, self._until = threading.Lock(), False, 0
        self.ad, self.words, self.note, self.count = 0, [], "", 0

    def arm(self, ad, words):
        with self._lock:
            if ad != self.ad:
                self.note, self.count = "", 0
            self.ad, self.words, self._until = ad, list(words), self._clock() + ARMED_FOR
            if not self._running:
                self._running = True
                threading.Thread(target=self.run, daemon=True).start()

    def disarm(self, ad):
        with self._lock:
            if ad == self.ad:
                self.ad, self.words, self._until = 0, [], 0

    def run(self):
        try:
            s = self._make()
            while True:
                with self._lock:
                    if self._clock() > self._until:
                        self._running = False
                        return
                if s.hotkey()[0]:
                    self._fire(s)
                self._sleep(0.04)
        except Exception as e:      # 키 상태를 못 읽는 컴퓨터
            with self._lock:
                self._running, self.note = False, f"단축키를 쓸 수 없습니다: {e}"

    def _fire(self, s):
        for _ in range(100):        # 손을 뗀 뒤에 넣어야 다른 단축키로 바뀌지 않는다
            if s.hotkey()[1]:
                break
            self._sleep(0.04)
        else:
            return
        try:
            n = type_words(self.words, s, self._sleep)
            self.note, self.count = f"태그 {n}개를 넣었습니다. Facebook에서 확인하세요.", n
        except (TyperError, OSError, subprocess.SubprocessError) as e:
            self.note, self.count = str(e), 0

    def state(self):
        try:
            ok = self._make().allowed(False)
        except TyperError:
            ok = False
        return {"ad": self.ad, "note": self.note, "count": self.count, "allowed": bool(ok)}


HOT = Hotkey()


def ask_permission():
    return bool(_system().allowed(True))
