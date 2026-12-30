"""안드로이드에서 달라지는 것들. 컴퓨터에서는 ON이 False라 아무 일도 하지 않는다.

앱 화면은 폰 안에서만 열리는 주소(127.0.0.1)로 보여 준다. 폰의 다른 앱이 그 주소를 열어도 볼 수 없게
켤 때마다 새로 만드는 열쇠(TOKEN)가 쿠키에 있어야 응답한다.
bridge: 안드로이드 쪽 기능 (비밀번호 암호화, 갤러리 저장, 다른 앱 열기, 다시 시작).
"""
import base64
import hmac
import logging
import os
import secrets
import threading

ON = os.environ.get("REORDER_PHONE") == "1"
TOKEN = secrets.token_urlsafe(32)
COOKIE = "pe_key"
ALBUM = "PhoneExchange"
bridge = None

CSS = """
@media (max-width:760px){
 body{display:block;font-size:14.5px;overflow-x:hidden}
 aside.side{position:fixed;left:0;right:0;bottom:0;top:auto;width:auto;height:auto;padding:4px 6px;border:0;border-top:1px solid var(--line);z-index:40;display:block}
 aside .brand,aside .sidefoot{display:none}
 aside nav{flex-direction:row;overflow-x:auto;gap:2px;scrollbar-width:none}aside nav::-webkit-scrollbar{display:none}
 aside nav a{flex:0 0 auto;flex-direction:column;gap:2px;min-width:62px;padding:6px 6px;font-size:10.5px;position:relative;white-space:nowrap}
 aside nav a span{display:block}aside nav a i{position:absolute;margin:0;right:8px;top:2px}
 .topbar{padding:10px 14px;min-height:52px}.topbar h2{font-size:18px}
 main{padding:4px 12px 90px}
 .card{padding:14px;border-radius:14px;overflow-x:auto}
 .wrap{overflow-x:auto}th{position:static}
 .tiles{gap:10px}.tile{padding:13px 14px}.kpi{min-width:44%}
 .hello .row{margin-left:0;width:100%}.hello .row .btn{flex:1}
 #ubar,#nbar{flex-wrap:wrap}
 button,.btn{min-height:42px}.sm,button.mini{min-height:36px;padding:0 12px;font-size:13px}.seg{max-width:100%;overflow-x:auto}.seg a{height:40px;flex:0 0 auto}
 input,select,textarea{max-width:100%}
 input[type=text],input[type=password],input[type=url],input[type=date],input[type=number],select,textarea{font-size:16px!important;min-height:42px}
 input[type=text],input[type=password],input[type=url]{width:100%}td input[type=number]{min-height:36px}
 .cats{width:100%}
 #toast{left:14px;right:14px;bottom:84px;max-width:none}#loading .box{min-width:0;width:82%}
 .mform{display:block!important}.mform>*{width:100%!important;max-width:none!important}.mform textarea{width:100%!important}
 /* 다섯 칸이 넘는 표는 한 줄씩 카드로 (칸 이름은 화면이 뜰 때 data-t에 넣는다) */
 table.stack,table.stack tbody{display:block;width:100%;min-width:0}table.stack thead,table.stack colgroup{display:none}
 table.stack tr{display:flex;flex-wrap:wrap;align-items:center;gap:4px 14px;padding:12px 0;border-bottom:1px solid var(--line)}
 table.stack td{display:block;border:0!important;padding:0!important;text-align:left!important;white-space:normal!important;width:auto!important;max-width:100%!important}
 table.stack td:first-child,table.stack td.wide{flex:1 1 100%}table.stack td:empty{display:none}
 table.stack td[data-t]::before{content:attr(data-t) " ";color:var(--sub);font-size:12px}
 table.stack tr.shop td,table.stack tr.grp td{padding:8px 10px!important;border-radius:10px}table.stack tr.shop,table.stack tr.grp{padding:6px 0;border:0}
 table.stack select{width:100%!important;max-width:100%!important}
}
"""


def allowed(environ):
    """폰에서는 앱 화면(웹뷰)에만 넣어 준 쿠키가 있어야 한다."""
    if not ON:
        return True
    for part in environ.get("HTTP_COOKIE", "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE and hmac.compare_digest(v.encode(), TOKEN.encode()):
            return True
    return False


def encrypt(text):
    return "and:" + base64.b64encode(bytes(bridge.encrypt(text.encode("utf-8")))).decode("ascii")


def decrypt(ref):
    return bytes(bridge.decrypt(base64.b64decode(ref[4:]))).decode("utf-8")


def save_images(prefix, images):
    """갤러리의 PhoneExchange 앨범에 넣는다. 같은 광고로 전에 넣은 사진은 먼저 지운다."""
    bridge.clearImages(prefix)
    for i, data in enumerate(images, 1):
        bridge.saveImage(f"{prefix}{i}.jpg", data)


def start(br):
    """안드로이드가 켤 때 부른다. → (포트, 쿠키)"""
    global bridge
    bridge = br
    from . import desktop, server, updater
    desktop._setup_logging()
    httpd = server.make_httpd(0)
    server.HTTPD = httpd

    def run():
        try:
            httpd.serve_forever()
        finally:
            httpd.server_close()
        (bridge.restart if server.RESTART_REQUESTED.is_set() else bridge.quit)()
    threading.Thread(target=run, daemon=True).start()
    threading.Thread(target=updater.background_checker, args=(threading.Event(),), daemon=True).start()
    logging.getLogger(__name__).info("폰에서 시작: 포트 %s", httpd.server_port)
    return httpd.server_port, f"{COOKIE}={TOKEN}"
