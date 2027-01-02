"""Facebook 마켓플레이스 계정 관리 화면."""
import json

from . import market as M
from . import phone
from . import secretbox
from . import server as S

HC = {"ok": "s-ok", "warn": "s-warn", "blocked": "s-warn", "unknown": "s-draft"}
AC = {"yes": "s-ok", "no": "s-warn", "unknown": "s-draft"}
CSS = """<style>
.mk th{position:static}.mk td{vertical-align:middle}.mk .pw{font-family:ui-monospace,Menlo,monospace;user-select:all}
.mk .iss{white-space:normal;max-width:240px;font-size:12.5px}.up{color:#067647;font-weight:600}.down{color:#b42318;font-weight:600}
.mform{display:grid;grid-template-columns:130px minmax(0,1fr);gap:10px 14px;align-items:center;max-width:680px}
.mform input,.mform textarea,.mform select{width:100%;box-sizing:border-box}.mform textarea{min-height:110px;font:inherit}
.mk .clk{white-space:nowrap}.mk .clk form{display:inline-flex;gap:6px;align-items:center}.mk .clk input{width:96px}
.mk .grow{white-space:nowrap}
.mk .acts{display:flex;gap:6px;flex-wrap:wrap}
</style>"""


def _script():
    return f"""<script>
async function pw(id){{const r=await fetch('/market/secret',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id}})}});
  const j=await r.json(); if(j.error){{toast(j.error,1);return null;}} return j.password;}}
async function showPw(b,id){{const s=b.closest('td,div').querySelector('.pw');
  if(b.dataset.on){{s.textContent='••••••••';b.textContent='보기';delete b.dataset.on;return;}}
  const p=await pw(id); if(p===null)return; s.textContent=p;b.textContent='숨기기';b.dataset.on=1;
  setTimeout(()=>{{if(b.dataset.on)showPw(b,id)}},20000);}}
async function copyPw(id){{const p=await pw(id); if(p===null)return; await navigator.clipboard.writeText(p); toast('비밀번호를 복사했습니다');}}
async function loginCode(b,id){{if(b._t)return copyCode(b);
  const tick=async()=>{{if(!b._n){{const r=await fetch('/market/code',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id}})}});const j=await r.json();
      if(j.error){{clearInterval(b._t);b._t=0;toast(j.error,1);return false;}} b._c=j.code;b._n=j.left;}}
    b.textContent=b._c.slice(0,3)+' '+b._c.slice(3)+' · '+b._n+'초';b._n--;return true;}};
  b._n=0;if(!await tick())return;copyCode(b);b._t=setInterval(tick,1000);
  setTimeout(()=>{{clearInterval(b._t);b._t=0;b.textContent='인증 코드';}},90000);}}
async function copyCode(b){{try{{await navigator.clipboard.writeText(b._c);toast('인증 코드를 복사했습니다. Code 칸에 붙여넣으세요');}}catch(e){{toast('화면의 코드를 직접 입력하세요',1);}}}}
async function copyTx(b){{await navigator.clipboard.writeText(b.dataset.t); toast('복사했습니다');}}
function editClicks(b,id,v){{const c=b.closest('td'),old=[...c.childNodes],f=document.createElement('form');
  f.method='post';f.action='/market/clicks';f.innerHTML=`<input type="hidden" name="csrf" value="{S.CSRF}"><input type="hidden" name="id" value="${{id}}">
    <input type="number" name="clicks" min="0" max="999999999" required aria-label="클릭수" value="${{v}}"><button class="sm">저장</button><button type="button" class="sec sm">취소</button>`;
  const undo=()=>c.replaceChildren(...old);f.lastElementChild.onclick=undo;f.onkeydown=e=>{{if(e.key==='Escape')undo();}};
  c.replaceChildren(f);f.clicks.focus();f.clicks.select();}}
async function openFb(id,k){{const r=await fetch('/market/open',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id,k}})}});
  const j=await r.json(); toast(j.error||'이 계정의 크롬 창을 열었습니다',!!j.error);}}
</script>"""


def _delta(d):
    if d is None:
        return ""
    return f'<small class="{"up" if d > 0 else "down" if d < 0 else ""}">{d:+,}</small>' if d else "<small>±0</small>"


def _unit_tabs():
    """일·일주일·월 전환. 고른 단위는 이 기기에 기억한다."""
    return '<span class="seg units">' + "".join(
        f'<a href="#" data-unit="{u}" onclick="setUnit(\'{u}\');return false">{t}</a>' for u, (t, _) in M.UNITS.items()) + "</span>"


UNIT_CSS = "<style>" + "".join(f'body:not([data-unit="{u}"]) [data-u="{u}"]{{display:none!important}}' for u in M.UNITS) + "</style>"
UNIT_JS = """<script>
function setUnit(u){document.body.dataset.unit=u;document.querySelectorAll('.units a').forEach(a=>a.classList.toggle('on',a.dataset.unit===u));
  try{localStorage.setItem('clickUnit',u)}catch(e){}}
(()=>{let u='';try{u=localStorage.getItem('clickUnit')}catch(e){} setUnit(['day','week','month'].includes(u)?u:'day');})();
</script>"""


def _grow(g):
    """단위별 증가량과, 실제로 어느 날짜부터 센 것인지."""
    return "".join(f'<span data-u="{u}">{_delta(v[0])} <small>{v[1]:%m-%d}부터 {f"{v[2]}일간" if v[2] else "당일"}</small></span>'
                   if v else f'<span data-u="{u}"><small>비교할 기록 없음</small></span>' for u, v in g.items())


def _total(accs, u):
    got = [a["grow"][u][0] for a in accs if a["grow"][u]]
    return f' <span data-u="{u}">{_delta(sum(got))}</span>' if got else ""


def _pill(cls, text):
    return f'<span class="tag {cls}">{S.esc(text)}</span>'


def _pw_cell(a):
    if not a["secret"]:
        return "<small>저장 안 됨</small>"
    return (f'<span class="pw">••••••••</span> <button type="button" class="sec sm" onclick="showPw(this,{a["id"]})">보기</button> '
            f'<button type="button" class="sec sm" onclick="copyPw({a["id"]})">복사</button>')


def _code_cell(a):
    if not a["totp"]:
        return ""
    return f'<button type="button" class="sec sm" onclick="loginCode(this,{a["id"]})">인증 코드</button>'


def _open_buttons(a, keys):
    return "".join(f'<button type="button" class="sec sm" onclick="openFb({a["id"]},\'{k}\')">{M.LINKS[k][0]} ↗</button>' for k in keys)


def view_list(q):
    accs = M.list_accounts()
    bad = sum(a["health"] in ("warn", "blocked") for a in accs)
    kp = "".join(f'<div class="kpi"><span>{t}</span><b>{n:,}</b></div>' for t, n in [
        ("계정", len(accs)), ("문제 있음", bad), ("유료 광고 가능", sum(a["ads"] == "yes" for a in accs)),
        ("총 클릭", sum(a["clicks"] or 0 for a in accs))])
    kp = kp[:-len("</b></div>")] + "".join(_total(accs, u) for u in M.UNITS) + "</b></div>"
    rows = ""
    for a in accs:
        mail = (f'{S.esc(a["email"])} <button type="button" class="sec sm" data-t="{S.esc(a["email"])}" onclick="copyTx(this)">복사</button>'
                if a["email"] else "<small>없음</small>")
        clicks = f'<b>{a["clicks"]:,}</b>' if a["clicks"] is not None else "—"
        clicks += (f' <button type="button" class="sec sm" aria-label="{S.esc(a["name"])} 클릭수 수정" '
                   f'onclick="editClicks(this,{a["id"]},\'{"" if a["clicks"] is None else a["clicks"]}\')">수정</button>')
        rows += f"""<tr><td class="l"><a href="/market/account?id={a['id']}"><b>{S.esc(a['name'])}</b></a></td>
          <td class="l">{mail}</td><td class="l">{_pw_cell(a)} {_code_cell(a)}</td><td class="clk">{clicks}</td><td class="l grow">{_grow(a['grow']) if a['clicks'] is not None else '—'}</td>
          <td class="l">{_pill(AC[a['ads']], M.ADS[a['ads']])}</td>
          <td class="l iss">{_pill(HC[a['health']], M.HEALTH[a['health']])}<br><small>{S.esc(a['issue'])}</small></td>
          <td class="l"><small>{S.esc(a['checked_at'] or '점검 전')}</small></td>
          <td class="l"><div class="acts">{_open_buttons(a, ['inbox', 'selling', 'create'])}<a class="btn sm" href="/market/account?id={a['id']}#check">점검</a></div></td></tr>"""
    table = (f"""<div class="card mk"><div class="row" style="margin-bottom:8px"><b>클릭 증가량</b>{_unit_tabs()}</div><div style="overflow-x:auto"><table><thead><tr><th class="l">계정</th><th class="l">이메일</th>
      <th class="l">비밀번호</th><th>클릭</th><th class="l">증가량</th><th class="l">유료 광고</th><th class="l">문제</th><th class="l">마지막 점검</th><th></th></tr></thead>
      <tbody>{rows}</tbody></table></div></div>""" if accs else
             '<div class="card">등록한 계정이 없습니다. 아래에서 첫 계정을 추가하세요.</div>')
    form = f"""<div class="card"><h2>계정 추가</h2>{_account_form(None)}</div>"""
    form = """<div class="card"><details><summary><b>Facebook 메시지 알림 켜기</b></summary>
      <p><b>폰:</b> Messenger 앱에 판매 계정으로 로그인하고, 폰 설정 → 알림에서 Messenger와 Facebook을 켜세요. 계정이 여러 개면 Messenger의 계정 전환에 모두 추가하고 계정마다 알림을 확인하세요.</p>
      <p><b>Mac·Windows:</b> 위 계정의 <b>메시지</b> 버튼으로 창을 열고, Facebook 설정 → 알림 → 브라우저에서 알림을 켠 뒤 Chrome이 물으면 허용을 누르세요. 컴퓨터 설정의 알림에서도 Chrome이 켜져 있어야 합니다.
        그 계정의 Chrome이 켜져 있을 때만 알림이 옵니다.</p>
      <p class="hint">이 앱은 메시지를 읽지 않습니다. 알림은 Facebook이 직접 보냅니다. 답장을 놓치지 않으려면 폰 알림을 기본으로 쓰세요.</p></details></div>""" + form
    return S.page("마켓플레이스", f'{CSS}{UNIT_CSS}<div class="kpis">{kp}</div><p><a class="btn" href="/market/ads">📝 재고로 광고 만들기</a></p>{table}{form}{_script()}{UNIT_JS}', "market", q.get("msg"), q.get("err") == "1")


def _account_form(a):
    v = a or {"id": "", "name": "", "email": "", "memo": "", "secret": "", "chrome": "", "totp": ""}
    ph = "저장됨 — 바꿀 때만 입력" if v["secret"] else ""
    where, tip = "이 컴퓨터의 암호 저장소(Mac 키체인 / Windows 암호화)", "Facebook에 이미 로그인해 둔 크롬 프로필을 고르면 로그인 없이 바로 열립니다."
    chrome = "<label>크롬 프로필</label>" + _select("chrome", {"": "앱 전용 창 (처음 한 번 로그인)", **M.chrome_profiles()}, v["chrome"])
    if phone.ON:
        where, tip, chrome = "이 폰의 암호 저장소", "Facebook 앱에 지금 로그인된 계정으로 열립니다. 올리기 전에 계정이 맞는지 확인하세요.", ""
    return f"""<form method="post" action="/market/save" autocomplete="off">{S.csrf_field()}<input type="hidden" name="id" value="{v['id']}">
      <div class="mform"><label>계정 이름</label><input type="text" name="name" required value="{S.esc(v['name'])}" placeholder="예: Strathfield 계정">
      <label>이메일(아이디)</label><input type="text" name="email" value="{S.esc(v['email'])}" autocomplete="off">
      <label>비밀번호</label><input type="password" name="password" autocomplete="new-password" placeholder="{ph}">
      <label>2단계 인증 키</label><div><input type="password" name="key" autocomplete="off" placeholder="{'저장됨 — 바꿀 때만 입력' if v['totp'] else '인증 앱 설정 때 나오는 긴 키 (6자리 코드 아님)'}">
        {'<label style="font-weight:400"><input type="checkbox" name="clear_key" value="1" style="width:auto"> 저장된 키 지우기</label>' if v['totp'] else ''}</div>
      {chrome}
      <label>메모</label><input type="text" name="memo" value="{S.esc(v['memo'])}"></div>
      <p class="hint">비밀번호와 인증 키는 앱 파일이 아니라 {where}에 보관합니다.</p>
      <p class="hint">{tip}</p>
      <button>{'저장' if a else '계정 추가'}</button></form>"""


def _select(name, opts, cur):
    return f'<select name="{name}">' + "".join(
        f'<option value="{S.esc(k)}"{" selected" if k == cur else ""}>{S.esc(t)}</option>' for k, t in opts.items()) + "</select>"


def view_account(q):
    a = M.get_account(q["id"]) if q.get("id", "").isdigit() else None
    if not a:
        return S.page("마켓플레이스", '<div class="card">계정을 찾을 수 없습니다. <a href="/market">목록으로</a></div>', "market")
    when, items = M.latest_listings(a["id"])
    li = "".join(f'<tr><td class="l" style="white-space:normal">{S.esc(x["title"])}</td><td>{S.esc(x["price"])}</td>'
                 f'<td><b>{x["clicks"]:,}</b></td><td>{_delta(x["delta"])}</td></tr>' for x in items)
    listings = (f"""<div class="card"><h2>판매글 클릭수 <small>{S.esc(when)} 기준</small></h2><table><thead><tr><th class="l">판매글</th>
      <th>가격</th><th>클릭</th><th>지난번보다</th></tr></thead><tbody>{li}</tbody></table></div>""" if items else "")
    hist = "".join(f'<tr><td class="l">{S.esc(k["checked_at"])}</td><td class="l">{_pill(HC[k["health"]], M.HEALTH[k["health"]])}</td>'
                   f'<td class="l">{_pill(AC[k["ads"]], M.ADS[k["ads"]])}</td><td>{"—" if k["clicks"] is None else format(k["clicks"], ",")}</td>'
                   f'<td class="l" style="white-space:normal">{S.esc(k["issue"])}</td></tr>' for k in M.list_checks(a["id"]))
    history = (f"""<div class="card"><h2>점검 기록</h2><table><thead><tr><th class="l">시각</th><th class="l">문제</th><th class="l">유료 광고</th>
      <th>클릭</th><th class="l">내용</th></tr></thead><tbody>{hist}</tbody></table></div>""" if hist else "")
    hrows = "".join(f'<tr data-u="{u}"><td class="l">{t}</td><td><b>{n:,}</b></td><td>{_delta(d) or "—"}</td>'
                    f'<td class="l"><small>{f"{since} 기록과 비교" if since else "첫 기록"}</small></td></tr>'
                    for u, rows in M.click_history(a["id"]).items() for t, n, d, since in rows)
    growth = (f"""<div class="card"><h2>클릭 증가량</h2><div style="margin-bottom:8px">{_unit_tabs()}</div><table><thead><tr><th class="l">기간</th>
      <th>클릭</th><th>증가량</th><th class="l">기준</th></tr></thead><tbody>{hrows}</tbody></table></div>""" if hrows else "")
    body = f"""{CSS}{UNIT_CSS}<p><a href="/market">← 계정 목록</a></p>
    <div class="card mk" id="check"><h2>{S.esc(a['name'])} 점검</h2>
      <p>1. 이 계정의 크롬 창을 엽니다. 로그인해 둔 크롬 프로필을 아래 계정 정보에서 연결하면 바로 열립니다.</p>
      <div class="acts">{_open_buttons(a, M.LINKS)}</div>
      <div style="margin:10px 0">비밀번호: {_pw_cell(a)} {_code_cell(a)}</div>
      <p>2. 본 내용을 기록합니다.</p>
      <form method="post" action="/market/check">{S.csrf_field()}<input type="hidden" name="id" value="{a['id']}">
      <div class="mform"><label>문제</label>{_select('health', M.HEALTH, a['health'])}
      <label>유료 광고</label>{_select('ads', M.ADS, a['ads'])}
      <label>문제 내용</label><input type="text" name="issue" value="{S.esc(a['issue'])}" placeholder="예: 본인 확인 요청, 판매 제한 7일">
      <label>내 판매글 화면</label><textarea name="paste" placeholder="'내 판매글' 화면을 끝까지 내린 뒤 전체 선택 → 복사해서 여기에 붙여넣기. 판매글별 클릭수를 읽습니다."></textarea>
      <label>또는 총 클릭수</label><input type="number" min="0" name="clicks" placeholder="붙여넣지 않을 때만"></div>
      <p><button>점검 저장</button></p></form></div>
    {growth}{listings}{history}
    <div class="card"><h2>계정 정보</h2>{_account_form(a)}
      <form method="post" action="/market/delete" style="margin-top:14px"
        onsubmit="return confirm('이 계정의 비밀번호, 점검 기록, 전용 창 로그인을 앱에서 지웁니다. 되돌릴 수 없습니다. (Facebook 계정은 그대로입니다)')">
        {S.csrf_field()}<input type="hidden" name="id" value="{a['id']}"><button class="sec sm">앱에서 계정 삭제</button></form></div>{_script()}{UNIT_JS}"""
    return S.page("마켓플레이스", body, "market", q.get("msg"), q.get("err") == "1")


def _json(start, data):
    start("200 OK", [("Content-Type", "application/json; charset=utf-8"), ("Cache-Control", "no-store")])
    return [json.dumps(data, ensure_ascii=False).encode("utf-8")]


def handle_post(path, form, start):
    def g(k):
        return form.get(k, [""])[0].strip()
    acc = int(g("id")) if g("id").isdigit() else None
    back = f"/market/account?id={acc}" if acc else "/market"
    try:
        if path == "/market/secret":
            return _json(start, {"password": M.password(acc)})
        if path == "/market/code":
            code, left = M.login_code(acc or 0)
            return _json(start, {"code": code, "left": left})
        if path == "/market/open":
            if not M.get_account(acc or 0) or g("k") not in M.LINKS:
                return _json(start, {"error": "계정을 찾을 수 없습니다."})
            M.open_browser(acc, g("k"))
            return _json(start, {"ok": True})
        if path == "/market/save":
            new = M.save_account(acc, g("name"), g("email"), form.get("password", [""])[0], g("memo"), g("chrome"),
                                 form.get("key", [""])[0], bool(g("clear_key")))
            return S.redirect(start, f"/market/account?id={new}", msg="저장했습니다.")
        if path == "/market/delete" and acc:
            M.delete_account(acc)
            return S.redirect(start, "/market", msg="앱에서 계정을 지웠습니다.")
        if path == "/market/clicks" and acc:
            back = "/market"
            if not (g("clicks").isascii() and g("clicks").isdigit()):
                raise ValueError("클릭수는 숫자로 적어 주세요.")
            M.fix_clicks(acc, int(g("clicks")))
            return S.redirect(start, back, msg="클릭수를 고쳤습니다.")
        if path == "/market/check" and acc:
            items = M.parse_listings(g("paste"))
            if g("paste") and not items:
                return S.redirect(start, back, err=1, msg="붙여넣은 글자에서 'clicks on listing'을 찾지 못해 저장하지 않았습니다. "
                                                          "내 판매글 화면을 다시 복사하거나 총 클릭수를 직접 적어 주세요.")
            M.add_check(acc, g("health"), g("ads"), g("issue"), int(g("clicks")) if g("clicks").isdigit() else None, items)
            return S.redirect(start, back, msg="점검을 저장했습니다." + (f" 판매글 {len(items)}개의 클릭수를 읽었습니다." if items else ""))
    except (secretbox.SecretError, ValueError, OSError) as e:
        if path in ("/market/secret", "/market/open", "/market/code"):
            return _json(start, {"error": str(e)})
        return S.redirect(start, back, msg=f"실패: {e}", err=1)
    return None


VIEWS = {"/market": view_list, "/market/account": view_account}
