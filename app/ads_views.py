"""마켓플레이스 광고 초안 화면."""
import json
import subprocess
import urllib.error
from datetime import date

from . import ads as A
from . import phone
from . import typer
from .odoo_gateway import OdooError
from . import market as M
from . import market_views as MV
from . import server as S

CSS = """<style>.ph{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}.ph figure{margin:0;width:120px}
.ph img{width:120px;height:120px;object-fit:cover;border-radius:10px;border:1px solid var(--line,#e5e7ef)}
.warnlist{margin:8px 0;padding-left:20px;color:#b42318}.okline{color:#067647;font-weight:600}
.mform textarea.big{min-height:300px}.mk td.l{white-space:normal}.gen select{width:90px!important;min-width:0!important}#allow[hidden]{display:none!important}.tgh{margin:18px 0 8px}
.shops button{border:0;border-radius:0;background:#fff;color:#475467;padding:0 18px;height:40px;margin:0}.shops button.on{background:var(--brand);color:#fff}</style>"""


def _csrf():
    return S.csrf_field()


def _state(a):
    if a["price"] <= 0:
        return MV._pill("s-warn", "가격 필요")
    if a["posted_at"]:
        if not a["stock"]:
            return MV._pill("s-warn", "재고 없음 · 글을 내리세요")
        if a["now"] != a["price"]:
            return MV._pill("s-warn", f"가격 바뀜 {A._money(a['now'])}")
        if a["moved"]:
            return MV._pill("s-warn", "바뀜: " + ", ".join(a["moved"]))
        return MV._pill("s-ok", "올림")
    return MV._pill("s-draft", "초안" if a["photos"] else "열면 Odoo 사진을 넣음" if a["todo"] else "사진 필요")


def view_ads(q):
    shop = A.current_shop()
    name, snap, ads, only = A.SHOPS[shop][0], A.snapshot(shop), A.list_ads(), q.get("k") == "other"
    shops = f"""<form method="post" action="/market/ads/shop" class="seg shops" style="margin:0 0 14px" onsubmit="showLoading('재고를 불러오는 중…')">{_csrf()}""" + "".join(
        f'<button name="shop" value="{n}" class="{"on" if n == shop else ""}">{S.esc(v[0])}</button>' for n, v in A.SHOPS.items()) + "</form>"
    def btn(path, field, value, label):
        return f"""<form method="post" action="/market/ads/{path}" style="margin:0">{_csrf()}<input type="hidden" name="{field}" value="{S.esc(value)}"><button class="sm">{label}</button></form>"""
    rows = "".join(f"""<tr><td class="l"><b>{n}. {S.esc(x['model'])}</b></td><td><b>{x['qty']}</b></td><td>{A._money(x['price']) if x['price'] else '없음'}</td>
      <td class="l"><div class="acts">{btn('new', 'model', x['model'], '단일 광고')}{btn('multi', 'series', x['series'], '여러 품목 광고') if x['series'] else ''}</div></td></tr>"""
                   for n, x in enumerate(A.top_stock(snap, only), 1))
    stock = (f"""<table class="top"><thead><tr><th class="l">모델</th><th>재고</th><th>최저가</th><th></th></tr></thead><tbody>{rows}</tbody></table>""" if rows
             else "<p>아직 불러온 재고가 없습니다. 위 버튼을 누르세요.</p>" if not snap["at"] else "<p>해당하는 재고가 없습니다.</p>")
    today = date.today().isoformat()
    make = f"""<div class="card"><h2>광고 생성 <small>{S.esc(name)}</small></h2>
      <p>누를 때만 만들고, 계정도 하나씩 나눠 줍니다.</p>
      <form method="post" action="/market/ads/generate" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"
        id="gen" onsubmit="if(askMac(this))return false;const b=this.querySelector('button');b.disabled=true;b.textContent='재고를 읽고 만드는 중…'">{_csrf()}
      <input type="hidden" name="mac"><div style="flex:1 1 100%"><label style="display:block;margin:4px 0"><input type="radio" name="kind" value="one" checked> <b>단일 품목</b>
        <small>예: 14 Pro Max 하나. 재고 많은 폰부터</small></label>
      <label style="display:block;margin:4px 0"><input type="radio" name="kind" value="multi"> <b>여러 품목</b>
        <small>예: 14, 14 Plus, 14 Pro, 14 Pro Max를 한 글에. 재고 많은 시리즈부터</small></label></div>
      <div class="gen">{MV._select('count', {str(i): f'{i}개' for i in range(1, A.MAX_BATCH + 1)}, str(max(1, min(A.MAX_BATCH, len(M.list_accounts())))))}</div><button>광고 생성</button></form>
      <p class="hint">맥북·아이패드·워치는 단일 광고로 나갑니다. 1개면 핸드폰만, 2~{A.MIX_FROM - 1}개면 넣을지 물어보고, {A.MIX_FROM}개 이상이면 하나를 꼭 넣습니다.</p></div>
      <dialog id="macask" style="border:0;border-radius:16px;padding:24px;max-width:360px;box-shadow:0 20px 60px #0004"><h2 style="margin-top:0">맥북·아이패드·워치도 넣을까요?</h2>
      <p id="macn"></p><div style="display:flex;gap:8px;flex-wrap:wrap"><button type="button" onclick="goMac('1')">하나 넣기</button>
      <button type="button" class="sec" onclick="goMac('0')">핸드폰만</button><button type="button" class="sec" onclick="macask.close()">취소</button></div></dialog>
      <script>const macask=document.getElementById('macask'),gen=document.getElementById('gen');
      function askMac(f){{const n=+f.count.value;if(n<2||n>={A.MIX_FROM}||f.mac.value)return false;
        document.getElementById('macn').textContent=`${{n}}개 중 하나를 맥북·아이패드·워치 광고로 만들 수 있습니다.`;macask.showModal();return true;}}
      function goMac(v){{gen.mac.value=v;macask.close();gen.requestSubmit();}}
      addEventListener('pageshow',()=>{{gen.mac.value='';}});</script>"""
    mine = "".join(f"""<tr><td class="l">{MV._pill('s-ok', '오늘') + ' ' if a['day'] == today else ''}<a href="/market/ad?id={a['id']}"><b>{S.esc(a['title'])}</b></a></td><td>{A._money(a['price']) if a['price'] else "—"}</td>
      <td>{len(a['photos'])}</td><td class="l">{S.esc(A.SHOPS[a['shop']][0])}</td><td class="l">{S.esc(a['account'] or '—')}</td><td class="l">{_state(a)}</td></tr>""" for a in ads)
    drafts = sum(not a["posted_at"] for a in ads)
    redo = f"""<form method="post" action="/market/ads/rewrite" onsubmit="return confirm('아직 안 올린 광고 {drafts}개의 제목과 내용을 새로 씁니다. 직접 고친 글도 바뀝니다. 가격, 사진, 계정은 그대로입니다.')">
      {_csrf()}<button class="sec sm">안 올린 광고 글 모두 새로 쓰기</button></form>""" if drafts else ""
    mine = f"""<div class="card mk"><h2>내 광고</h2>{redo}<table><thead><tr><th class="l">제목</th><th>가격</th><th>사진</th><th class="l">지점</th><th class="l">계정</th>
      <th class="l">상태</th></tr></thead><tbody>{mine}</tbody></table></div>""" if ads else ""
    seg = "".join(f'<a href="/market/ads{u}" class="{"on" if on else ""}">{t}</a>' for u, on, t in (("", not only, "전체"), ("?k=other", only, "맥북·아이패드·워치")))
    noted = f" 메모에 사진을 이미 사용했다고 나온 {len(snap['noted'])}대의 사진은 쓰지 않습니다." if snap["noted"] else ""
    body = f"""{MV.CSS}{CSS}<p><a href="/market">← 계정 목록</a></p>{shops}{make}{mine}
    <div class="card mk"><h2>{S.esc(name)} 재고 많은 순 10개 <small>{S.esc(snap['at'] + ' 기준') if snap['at'] else ''}</small></h2>
      <div class="row" style="margin-bottom:8px"><div class="seg">{seg}</div>
      <form method="post" action="/market/ads/refresh" style="margin:0" onsubmit="this.querySelector('button').textContent='불러오는 중…'">{_csrf()}<button class="sec sm">새로 불러오기</button></form></div>
      {stock}<p class="hint">F등급은 뺐습니다. 최저가가 없으면 광고에서 직접 넣으세요.{noted}</p></div>
    <details class="card"><summary>광고 끝에 넣을 {S.esc(name)} 매장 안내 문구</summary><form method="post" action="/market/ads/footer">{_csrf()}<input type="hidden" name="shop" value="{shop}">
      <div class="mform"><label>매장 안내</label><textarea name="footer">{S.esc(A.footer(shop))}</textarea></div>
      <p class="hint">보증 기간처럼 실제로 지키는 조건만 적으세요. 새로 만드는 광고부터 들어갑니다.</p><button class="sec">저장</button></form></details>"""
    return S.page("광고 만들기", body, "market", q.get("msg"), q.get("err") == "1")


def view_ad(q):
    a = A.get_ad(q["id"]) if q.get("id", "").isdigit() else None
    if not a:
        return S.page("광고 만들기", '<div class="card">광고를 찾을 수 없습니다. <a href="/market/ads">목록으로</a></div>', "market")
    hid = f'{_csrf()}<input type="hidden" name="id" value="{a["id"]}">'
    accs = {"": "고르세요", **{str(x["id"]): x["name"] for x in M.list_accounts()}}
    warn = A.check_ad(a["title"], a["body"], a["price"], a["grade"])
    if not a["photos"]:
        warn.append("사진이 없습니다.")
    warn = ('<ul class="warnlist">' + "".join(f"<li>{S.esc(w)}</li>" for w in warn) + "</ul>" if warn else
            '<p class="okline">앱이 확인하는 항목은 모두 통과했습니다. (Facebook 승인을 보장하지는 않습니다)</p>')
    pics = "".join(f"""<figure><a href="/market/photo?id={p['id']}" target="_blank" title="크게 보기"><img src="/market/photo?id={p['id']}" alt="크게 보기"></a>""" + ("" if a["posted_at"] else
                   f"""<form method="post" action="/market/ad/unphoto">{hid}<input type="hidden" name="photo" value="{p['id']}"><button class="sec sm">빼기</button></form>""")
                   + "</figure>" for p in a["photos"])
    opener = (f"""<button type="button" class="sec sm" onclick="openFb({a['account_id']},'create')">Facebook 글쓰기 창 ↗</button>"""
              if a["account"] else "<small>계정을 고르고 저장하면 글쓰기 창을 열 수 있습니다.</small>")
    copy = lambda label, text: f'<button type="button" class="sec sm" data-t="{S.esc(text)}" onclick="copyTx(this)">{label} 복사</button>'  # noqa: E731
    tags = A.clean_tags(a["tags"])
    if a["posted_at"]:
        typer.HOT.disarm(a["id"])
    elif not phone.ON:
        typer.HOT.arm(a["id"], tags)
    how = """<p>Facebook의 태그 칸에서 한 단어씩 붙여넣고 Enter를 누르세요. 누를 때마다 다음 단어를 복사합니다.</p>
      <p><button type="button" class="sec" onclick="nextTag(this)">다음 태그 복사</button></p>""" if phone.ON else f"""<p>Facebook <b>태그 칸을 클릭</b>한 다음 <b>{typer.HOTKEY}</b>를 누르고 손을 떼세요. 단어마다 Enter까지 넣습니다.</p>
      <p id="hot" class="hint"></p>
      <p style="display:flex;gap:8px;flex-wrap:wrap"><button type="button" id="allow" hidden onclick="tagState(1)">Mac 허용하기 (처음 한 번)</button>
      <button type="button" class="sec" onclick="nextTag(this)">다음 태그 복사</button></p>
      <p class="hint">끝날 때까지 키보드와 마우스를 만지지 마세요. 다른 창으로 가면 멈춥니다. 마지막으로 연 광고의 태그가 들어갑니다.</p>"""
    save_btn = f'<p><button type="button" onclick="savePics()">⬇ 사진 {len(a["photos"])}장 모두 저장</button></p>'
    price = f"{a['price']:g}"
    if a["moved"]:
        warn = f'<p class="warnlist" style="padding:0">글을 쓴 뒤에 바뀐 것: {S.esc(", ".join(a["moved"]))}. {"Facebook 글의 가격표를 고치세요." if a["posted_at"] else "아래 다른 글로 새로 쓰기를 누르면 맞춰집니다."}</p>' + warn
    gone = [d for d in A.snapshot(a["shop"])["noted"] if d["lot"] == a["lot"]] if a["lot"] else []
    skipped = '<p class="hint">이 기기의 Odoo 사진은 메모에 이미 사용했다고 나와서 가져오지 않았습니다. 새로 찍은 사진을 넣으세요.</p>' if gone and not a["posted_at"] else ""
    which = f" 이 기기의 IMEI/시리얼 끝 4자리는 <b>{S.esc(a['tail'])}</b>입니다." if a["lot"] else ""
    on, used = bool(a["posted_at"]), len(A.odoo_photos_used(a))
    note = ""
    if on and a["noted_at"]:
        note = f'<p class="okline">Odoo 기기 메모에 "Facebook에 사용함"이라고 적었습니다. ({S.esc(a["noted_at"])})</p>'
    elif (on and used) or a["noted_at"] or a["noted_lots"]:
        note = f"""<form method="post" action="/market/ad/note">{hid}<button class="sec sm">{'Odoo에 "Facebook에 사용함" 적기' if on else 'Odoo에 사용 취소 적기'}</button></form>"""
    elif used:
        note = '<p class="hint">누르면 Odoo의 기기 메모에도 "Facebook에 사용함"이라고 적습니다.</p>'
    done = (f"""<p>{S.esc(a['posted_at'])}에 올린 것으로 표시했습니다. {_state(a)}</p>
      <form method="post" action="/market/ad/unpost">{hid}<button class="sec sm">올림 표시 취소</button></form>""" if a["posted_at"] else
            f"""<form method="post" action="/market/ad/post">{hid}<button>올렸음으로 표시</button></form>""")
    redo = "" if a["posted_at"] else f"""<form method="post" action="/market/ad/rewrite" onsubmit="return confirm('제목과 내용을 다른 글로 바꿉니다. 직접 고친 글도 바뀝니다.')">{hid}<button class="sec sm">다른 글로 새로 쓰기</button></form>"""
    body = f"""{MV.CSS}{CSS}<p><a href="/market/ads">← 광고 목록</a></p>
    <div class="card"><h2>1. 사진 {len(a['photos'])}장</h2>
      <p>파는 물건을 매장에서 직접 찍은 사진을 넣으세요. 다른 광고에 쓴 사진과 같거나 거의 같으면 막습니다. 촬영 위치 정보는 지우고 저장합니다.
</p>
      <p class="warnlist" style="padding:0"><b>사진을 눌러 크게 보고, IMEI 라벨이나 고객 정보가 보이면 빼세요.</b> 바코드가 보이는 사진은 자동으로 빼지만 놓칠 수 있습니다.</p><p id="odoo" class="hint"></p>{skipped}
      <div class="ph">{pics}</div>{save_btn if a['photos'] else ''}{'' if a['posted_at'] else '<input type="file" id="pics" accept="image/*" multiple onchange="addPics(this)">'}</div>
    <div class="card"><h2>2. 제목 · 내용 · 가격</h2>{warn}
      <form method="post" action="/market/ad/save">{hid}<div class="mform">
      <label>제목</label><input type="text" name="title" value="{S.esc(a['title'])}">
      <label>가격 (AUD)</label><input type="number" min="0" step="any" name="price" value="{price}">
      <label>내용</label><textarea class="big" name="body">{S.esc(a['body'])}</textarea>
      <label>태그 (쉼표로 구분)</label><input type="text" name="tags" value="{S.esc(a['tags'])}">
      <label>올릴 계정</label>{MV._select('account', accs, str(a['account_id'] or ''))}</div><p><button>저장하고 다시 확인</button></p></form>{redo}</div>
    <div class="card"><h2>3. 직접 올리기</h2><div class="mk"><div class="acts">{copy('제목', a['title'])}{copy('가격', price)}{copy('내용', a['body'])}
      <button type="button" class="sec sm" onclick="savePics()">사진 모두 저장</button>{opener}</div></div>
      <h3 class="tgh">태그 {len(tags)}개</h3>
      <div class="acts" style="display:flex;gap:6px;flex-wrap:wrap">{''.join(f'<span class="tag s-draft tg">{S.esc(t)}</span>' for t in tags)}</div>
      {how}
      <p>Facebook의 상태(Condition) 칸은 <b>{A.FB_COND.get(a['grade'], '')}</b>로, 위치는 <b>{S.esc(A.SHOPS[a['shop']][1])}</b>로 고르세요. 지금 이 {'시리즈' if a['multi'] else '물건'} 재고: <b>{a['stock']}</b>.{which}</p>{done}{note}</div>
    <div class="card"><form method="post" action="/market/ad/delete" onsubmit="return confirm('이 광고 초안과 넣은 사진을 앱에서 지웁니다. 되돌릴 수 없습니다. (Facebook 글은 그대로입니다)')">
      {hid}<button class="sec sm">앱에서 광고 삭제</button></form></div>{MV._script()}
    <script>
    const TAGS={json.dumps(tags, ensure_ascii=False).replace('<', chr(92) + 'u003c')};let ti=0;
    const mark=n=>document.querySelectorAll('.tg').forEach((e,i)=>e.classList.toggle('s-ok',i<n));
    async function nextTag(b){{if(!TAGS.length)return;if(ti>=TAGS.length)ti=0;await navigator.clipboard.writeText(TAGS[ti++]);mark(ti);
      b.textContent=ti<TAGS.length?`다음 태그 복사 (${{ti}}/${{TAGS.length}})`:'처음부터 다시 복사';toast(TAGS[ti-1]+' 복사함. 붙여넣고 Enter');}}
    async function tagState(ask){{const h=document.getElementById('hot');
      try{{const r=await fetch('/market/ad/tags',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id:{a['id']},ask:ask?1:''}})}});const j=await r.json();
        document.getElementById('allow').hidden=j.allowed!==false;
        if(j.count)mark(j.count);
        h.textContent=j.error||(!j.allowed?'아직 단축키를 쓸 수 없습니다. 아래 버튼을 누르고 손쉬운 사용에서 PartsReorder를 켜세요.':
          j.ad!=={a['id']}?'지금은 다른 광고의 태그가 준비되어 있습니다. 이 화면을 새로고침하세요.':j.note||'단축키 준비됨');}}catch(e){{h.textContent='앱과 연결이 끊겼습니다.';}}}}
    {'' if a['posted_at'] or phone.ON else 'tagState();setInterval(()=>tagState(),2500);'}
    async function savePics(){{const r=await fetch('/market/ad/folder',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id:{a['id']}}})}});
      const j=await r.json(); if(j.error)alert(j.error);else toast('사진 '+j.n+'장을 {'갤러리의 PhoneExchange 앨범' if phone.ON else '다운로드 폴더'}에 저장했습니다. IMEI 라벨이 없는지 확인하세요.');}}
    function look(img){{const c=document.createElement('canvas');c.width=17;c.height=16;const x=c.getContext('2d',{{willReadFrequently:true}});
      x.imageSmoothingQuality='high';x.drawImage(img,0,0,17,16);const d=x.getImageData(0,0,17,16).data;let h='';
      for(let y=0;y<16;y++)for(let k=0;k<16;k+=4){{let n=0;for(let i=0;i<4;i++){{const p=(y*17+k+i)*4,g=o=>d[o]*3+d[o+1]*6+d[o+2];n=n*2+(g(p)>g(p+4)?1:0);}}h+=n.toString(16);}}
      return h;}}
    const post=async d=>(await fetch('/market/ad/photo',{{method:'POST',body:new URLSearchParams({{csrf:"{S.CSRF}",id:{a['id']},...d}})}})).json();
    // Mac의 Chrome에만 있는 기능. 없으면(Windows) 사람이 확인한다.
    async function barcode(b){{try{{return 'BarcodeDetector' in window&&(await new BarcodeDetector().detect(b)).length>0;}}catch(e){{return false;}}}}
    async function addOne(f,name,src){{let b;try{{b=await createImageBitmap(f);}}catch(e){{return name+': 열 수 없는 사진입니다. JPG나 PNG로 바꿔 주세요.';}}
      if(await barcode(b)){{if(src)await post({{src,skip:1}});return name+': 바코드(IMEI 라벨)가 보여서 뺐습니다.';}}
      const s=Math.min(1,2048/Math.max(b.width,b.height)),c=document.createElement('canvas');c.width=Math.round(b.width*s);c.height=Math.round(b.height*s);
      const x=c.getContext('2d');x.fillStyle='#fff';x.fillRect(0,0,c.width,c.height);x.drawImage(b,0,0,c.width,c.height);
      const j=await post({{src,look:look(c),data:c.toDataURL('image/jpeg',.9).split(',')[1]}});return j.error?name+': '+j.error:'';}}
    async function addPics(el){{let ok=0;const bad=[];
      for(const f of el.files){{const m=await addOne(f,f.name,'');if(m)bad.push(m);else ok++;}}
      if(bad.length)alert(bad.join('\\n')); if(ok)location.reload(); else el.value='';}}
    (async()=>{{const todo={json.dumps([] if a['posted_at'] else a['todo'])},o=document.getElementById('odoo');if(!todo.length)return;let ok=0;const bad=[];
      for(const i of todo){{o.textContent=`Odoo 사진을 넣는 중… ${{ok+bad.length+1}}/${{todo.length}}`;
        try{{const r=await fetch('/market/odoo-photo?ad={a['id']}&id='+i);if(r.status==409){{await post({{src:i,skip:1}});bad.push('Odoo 사진 '+i+': 메모에 이미 사용했다고 나와서 뺐습니다.');continue;}}if(!r.ok)throw 0;const m=await addOne(await r.blob(),'Odoo 사진 '+i,i);if(m)bad.push(m);else ok++;}}
        catch(e){{bad.push('Odoo 사진 '+i+': 받지 못했습니다.');}}}}
      if(bad.length)alert(bad.join('\\n'));if(ok)location.reload();else o.textContent=bad.join(' / ');}})();
    </script>"""
    return S.page("광고 만들기", body, "market", q.get("msg"), q.get("err") == "1")


def photo(q, start):
    data = A.photo_bytes(int(q["id"])) if q.get("id", "").isdigit() else b""
    start("200 OK" if data else "404 Not Found", [("Content-Type", "image/jpeg"), ("Cache-Control", "no-store"),
                                                  ("X-Content-Type-Options", "nosniff")])
    return [data]


def odoo_photo(q, start):
    data, bad = b"", "404 Not Found"
    if q.get("ad", "").isdigit() and q.get("id", "").isdigit():
        try:
            data = A.odoo_photo(int(q["ad"]), int(q["id"]))
        except A.PhotoUsed:
            bad = "409 Conflict"
        except (OdooError, OSError):
            S._log.exception("Odoo 사진 받기 실패")
    start("200 OK" if data else bad, [("Content-Type", "application/octet-stream"), ("Cache-Control", "no-store"),
                                                  ("X-Content-Type-Options", "nosniff")])
    return [data]


def _note(ad, start, back, msg):
    """Odoo에 적는 것이 실패해도 앱의 올림 표시는 그대로 두고, 다시 적는 버튼을 보여 준다."""
    try:
        if A.note_odoo(ad):
            msg += " Odoo 기기 메모에도 적었습니다."
    except (OdooError, OSError) as e:
        return S.redirect(start, back, msg=f"{msg} Odoo에는 적지 못했습니다: {e}".strip(), err=1)
    return S.redirect(start, back, msg=msg.strip() or "Odoo에 적을 것이 없습니다.")


def handle_post(path, form, start):
    def g(k):
        return form.get(k, [""])[0].strip()
    ad = int(g("id")) if g("id").isdigit() else 0
    back = f"/market/ad?id={ad}" if ad else "/market/ads"
    as_json = path in ("/market/ad/photo", "/market/ad/folder", "/market/ad/tags")
    shop = A.current_shop()
    try:
        if path == "/market/ads/shop":
            A.set_shop(int(g("shop") or 0))
            shop = A.current_shop()
            A.refresh(A.gateway(), shop)
            return S.redirect(start, back, msg=f"{A.SHOPS[shop][0]} 지점으로 바꿨습니다.")
        if path == "/market/ads/refresh":
            snap = A.refresh(A.gateway(), shop)
            return S.redirect(start, back, msg=f"{A.SHOPS[shop][0]} 재고를 불러왔습니다. 모델 {len(snap['models'])}개, 실물 사진 있는 기기 {len(snap['devices'])}대")
        if path == "/market/ads/generate":
            A.refresh(A.gateway(), shop)
            made = (A.generate_multi if g("kind") == "multi" else A.generate)(int(g("count") or 1), shop, g("mac") == "1")
            if not made:
                raise ValueError("새로 광고할 물건이 없습니다. 매장에서 사진을 찍어 Odoo 기기에 올려 주세요.")
            return S.redirect(start, f"/market/ad?id={made[0]}" if len(made) == 1 else back, msg=f"광고 초안 {len(made)}개를 만들었습니다.")
        if path == "/market/ads/rewrite":
            done, bad = A.rewrite_all()
            return S.redirect(start, back, msg=f"광고 {done}개의 글을 새로 썼습니다." + (f" {bad}개는 재고에 없어 그대로 두었습니다." if bad else ""))
        if path == "/market/ad/tags":
            if g("ask"):
                typer.ask_permission()
            return MV._json(start, typer.HOT.state())
        if path == "/market/ads/device":
            return S.redirect(start, f"/market/ad?id={A.create_device_ad(int(g('lot')), shop)}", msg="초안을 만들었습니다. Odoo 사진을 넣는 동안 잠시 기다리세요.")
        if path == "/market/ads/footer":
            A.save_footer(g("footer"), int(g("shop")) if g("shop").isdigit() and int(g("shop")) in A.SHOPS else shop)
            return S.redirect(start, back, msg="저장했습니다.")
        if path == "/market/ads/multi":
            return S.redirect(start, f"/market/ad?id={A.create_multi(g('series'), shop=shop)}", msg="여러 품목 초안을 만들었습니다. 가격표와 사진을 확인하세요.")
        if path == "/market/ads/new":
            return S.redirect(start, f"/market/ad?id={A.create_best(g('model'), shop)}", msg="초안을 만들었습니다. 사진을 넣고 내용을 확인하세요.")
        if not A.get_ad(ad):
            raise ValueError("광고를 찾을 수 없습니다.")
        if path == "/market/ad/photo":
            try:
                if g("skip"):
                    return MV._json(start, {"ok": True})
                A.add_photo(ad, g("data"), g("look"), int(g("src")) if g("src").isdigit() else 0)
            finally:
                if g("src").isdigit():
                    A.todo_done(ad, int(g("src")))
            return MV._json(start, {"ok": True})
        if path == "/market/ad/folder":
            path, n = A.save_photos(ad)
            A.open_folder(path)
            return MV._json(start, {"ok": True, "n": n})
        if path == "/market/ad/unphoto" and g("photo").isdigit():
            A.remove_photo(int(g("photo")))
            return S.redirect(start, back, msg="사진을 뺐습니다.")
        if path == "/market/ad/rewrite":
            A.rewrite(ad)
            return S.redirect(start, back, msg="다른 글로 새로 썼습니다.")
        if path == "/market/ad/save":
            acc = int(g("account")) if g("account").isdigit() else None
            A.save_ad(ad, g("title"), g("body").replace("\r\n", "\n"), float(g("price") or 0), acc, g("tags"))
            return S.redirect(start, back, msg="저장했습니다.")
        if path in ("/market/ad/post", "/market/ad/unpost"):
            A.mark_posted(ad, path.endswith("/post"))
            return _note(ad, start, back, "표시를 바꿨습니다.")
        if path == "/market/ad/note":
            return _note(ad, start, back, "")
        if path == "/market/ad/delete":
            A.delete_ad(ad)
            typer.HOT.disarm(ad)
            return S.redirect(start, "/market/ads", msg="앱에서 광고를 지웠습니다.")
    except (ValueError, KeyError, OSError, OdooError, typer.TyperError, urllib.error.URLError, subprocess.SubprocessError) as e:
        if as_json:
            return MV._json(start, {"error": str(e)})
        return S.redirect(start, back, msg=f"실패: {e}", err=1)
    return None


VIEWS = {"/market/ads": view_ads, "/market/ad": view_ad}
