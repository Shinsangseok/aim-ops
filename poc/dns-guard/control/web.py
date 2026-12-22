"""승인 화면 (Python 기본 http.server).

- GET  /            지도 화면 (기본): 주 DNS·예비 DNS·출발지 사이로 쿼리가 움직이는 그림. 같은 상태와 버튼을 씀
- GET  /ha          지도 화면 (옛 주소, 같은 화면)
- GET  /panel       글자 화면 (표 위주)
- GET  /api/state   지금 상태(JSON)
- GET  /dash/...    팀 통합 대시보드 파일 (config.DASH_DIR 폴더를 그대로 내줌). demo.aim.internal 로 부르면 이것이 첫 화면
- POST /api/<버튼>  approve / reject / unblock / close / inject / stop_inject / failover_test / failover_stop
                    / outage_test / outage_stop (주 DNS 정지 시연. 관제를 --outage-demo 로 켰을 때만 동작)
  버튼은 시작할 때 터미널에 찍힌 승인 코드와 운영자 이름이 있어야 동작한다.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

BUTTONS = {"approve", "reject", "unblock", "close", "inject", "stop_inject", "failover_test", "failover_stop",
           "outage_test", "outage_stop"}
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # poc/dns-guard


def ha_page():
    """지도 화면 파일을 읽는다. 켤 때 한 번이 아니라 열 때마다 읽어서, 파일을 바꾸면 새로 고침만 하면 된다. 없으면 None."""
    for rel in config.HA_PAGE_PATHS:
        path = os.path.join(_BASE, rel)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                return f.read()
    return None


DASH_TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
              ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
              ".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif", ".ico": "image/x-icon", ".webp": "image/webp"}


def dash_file(rel: str):
    """통합 대시보드 폴더의 파일 하나를 읽는다. (내용, 종류) 또는 None.
    폴더 밖은 읽지 않는다: 경로 조각에 .. 이나 숨김 이름이 있으면 거절, 정해진 종류의 파일만, 실제 위치가 폴더 안인지 다시 확인."""
    rel = rel.split("?")[0].split("#")[0].lstrip("/") or "index.html"
    if rel.endswith("/"):
        rel += "index.html"
    parts = rel.split("/")
    if any(p in ("", "..") or p.startswith(".") or "\\" in p or "\0" in p for p in parts):
        return None
    ctype = DASH_TYPES.get(os.path.splitext(rel)[1].lower())
    if ctype is None:
        return None
    root = os.path.realpath(config.DASH_DIR)
    path = os.path.realpath(os.path.join(root, *parts))
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read(), ctype


def serve(engine, host: str = config.WEB_HOST, port: int = config.WEB_PORT, banner: str = ""):
    """화면 서버를 백그라운드로 켠다. 승인 코드는 켤 때마다 새로 만든다. 터미널에 찍고, 화면에도 자동으로 채워 준다 (시연 편의)."""
    token = secrets.token_hex(4)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # 접속 기록은 감사 로그와 섞지 않음
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            """JSON(또는 화면 HTML)을 보낸다. 브라우저가 옛 숫자를 보여 주지 않게 캐시 끔."""
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            """화면은 1초마다 /api/state를 읽어 다시 그린다 (아래 PAGE의 refresh)."""
            # 통합 대시보드: demo.aim.internal 로 부르면 /api/ 를 뺀 모든 주소가 대시보드 파일, 다른 이름에서는 /dash/ 아래
            dash_host = self.headers.get("Host", "").lower().startswith(config.DASH_HOSTS)
            rel = None
            if self.path.split("?")[0] == "/dash":
                self.send_response(301); self.send_header("Location", "/dash/"); self.send_header("Content-Length", "0")
                return self.end_headers()
            if self.path.startswith("/dash/"):
                rel = self.path[len("/dash/"):]
            elif dash_host and not self.path.startswith("/api/"):
                rel = self.path
            if rel is not None:
                found = dash_file(rel)
                if found is None:
                    return self._send(404, "대시보드 파일이 없습니다.".encode(), "text/plain; charset=utf-8")
                return self._send(200, found[0], found[1])
            if self.path == "/" or self.path.split("?")[0] == "/ha":
                # 지도 화면을 기본(/)으로. /ha 주소도 그대로 둬서 옛 링크가 깨지지 않게 함.
                page = ha_page()
                if page is None and self.path == "/":      # 지도 파일이 없는 곳에서는 예전처럼 글자 화면을 보여 줌
                    return self._send(200, PAGE.replace("__BANNER__", banner).encode(), "text/html; charset=utf-8")
                if page is None:
                    return self._send(404, ("지도 화면 파일이 없습니다. docs/dns-security/demo-ha.html을 "
                                            "poc/dns-guard/control/ha.html로 복사하세요.").encode(), "text/plain; charset=utf-8")
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/panel":
                self._send(200, PAGE.replace("__BANNER__", banner).encode(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                # approve_code: 발표 편의로 승인 코드를 화면에 자동 입력(내부 VPN 전용 화면). 콘솔 접근 확인이라는 뜻은 그만큼 약해진다.
                self._send(200, {**engine.snapshot(), "banner": banner, "approve_code": token})
            else:
                self._send(404, {"ok": False})

        def do_POST(self):
            """버튼: 승인 코드가 맞고 운영자 이름이 있어야 engine의 같은 이름 함수를 부른다. 누가 눌렀는지 감사 로그에 남는다."""
            name = self.path.rsplit("/", 1)[-1]
            if not self.path.startswith("/api/") or name not in BUTTONS:
                return self._send(404, {"ok": False})
            try:
                n = min(int(self.headers.get("Content-Length", "0")), 4096)
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"ok": False, "error": "형식 오류"})
            if not hmac.compare_digest(str(body.get("code", "")), token):
                return self._send(403, {"ok": False, "error": "승인 코드가 틀림"})
            operator = "".join(ch for ch in str(body.get("operator", "")) if ch.isalnum() or ch in "-_.")[:32]
            if not operator:
                return self._send(400, {"ok": False, "error": "운영자 이름을 적어 주세요"})
            # 단추가 부른 일이 오류로 끝나도 반드시 답을 보낸다.
            # 12-22: 답 없이 연결이 끊기면 화면은 "관제 프로그램에 연결 안 됨"이라고 잘못 보여 준다 (실제로는 연결돼 있음).
            try:
                res = getattr(engine, name)(operator)
            except Exception as exc:
                traceback.print_exc()       # 서비스 기록(journal)에 남김
                return self._send(500, {"ok": False, "error": "관제 안에서 오류: " + str(exc)[:120]})
            self._send(200, res)

    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://%s" % host if port == 80 else "http://%s:%d" % (host, port)
    print("지도 화면: %s/   승인 코드: %s   (%s)" % (base, token, banner or "실제"))
    print("글자 화면: %s/panel  (같은 승인 코드)" % base)
    return srv


PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>dns-guard 관제</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f4f5f7;--card:#fff;--ink:#1d232b;--mute:#69737f;--line:#dde2e8;--ok:#1f7a4d;--okbg:#e3f4ea;--bad:#b42318;--badbg:#fde7e4;--warn:#9a5800;--warnbg:#fff2d9;--acc:#2456c9;--accbg:#e6edfb}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,"Malgun Gothic",sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;gap:10px;align-items:center;padding:10px 24px;background:#1d232b;color:#fff;font-size:14px}
header b{font-size:16px}.tag{padding:1px 8px;border-radius:10px;background:#444c57;font-size:12px}#clock{margin-left:auto;color:#aab2bd}
.wrap{max-width:1100px;margin:0 auto;padding:18px 24px}
#banner{border-radius:12px;padding:18px 22px;margin-bottom:14px}
#headline{font-size:24px;font-weight:700}#sub{margin-top:4px;font-size:15px;white-space:pre-line}
.g{background:var(--okbg);color:var(--ok)}.o{background:var(--warnbg);color:var(--warn)}.r{background:var(--badbg);color:var(--bad)}.b{background:var(--accbg);color:var(--acc)}.n{background:#eceef1;color:var(--mute)}
#steps{display:flex;gap:6px;margin-bottom:14px}
.step{flex:1;text-align:center;padding:7px 4px;border-radius:8px;background:#e9ecf0;color:#8a939e;font-size:13px;font-weight:600}
.step.done{background:var(--okbg);color:var(--ok)}.step.now{background:var(--acc);color:#fff}.step.fail{background:var(--bad);color:#fff}
#tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:14px}
.tile{background:var(--card);border:2px solid var(--line);border-radius:12px;padding:14px 18px}
.tile .k{color:var(--mute);font-size:14px;font-weight:600}.tile .v{font-size:38px;font-weight:700;line-height:1.2}.tile .s{color:var(--mute);font-size:13px}
.tile.bad{border-color:var(--bad)}.tile.bad .v{color:var(--bad)}.tile.warn{border-color:#e0a44a}.tile.warn .v{color:var(--warn)}
#checks{display:flex;gap:10px;margin-bottom:14px}#checks .c{flex:1;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:9px 12px;font-weight:600}
.row{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 18px}
button{font:inherit;font-weight:600;padding:9px 18px;border-radius:9px;border:1px solid var(--line);background:#fff;cursor:pointer;margin:0 6px 6px 0}
button.primary{background:var(--acc);color:#fff;border-color:var(--acc)}button.danger{color:var(--bad);border-color:#f0b4ab}
input{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:6px;width:120px}
.mute{color:var(--mute)}#msg{margin-top:4px;font-size:13px}
#log div{font-size:13px;color:var(--mute);padding:2px 0}#log b{color:var(--ink);font-weight:600}
#memo .card{margin-bottom:14px}.mh{font-weight:700;margin-bottom:6px}
#memo table{border-collapse:collapse;width:100%}#memo th{text-align:left;color:var(--mute);font-weight:600;width:84px;padding:3px 10px 3px 0;vertical-align:top;font-size:14px}#memo td{padding:3px 0;font-size:14px}
#flow{display:flex;align-items:stretch;gap:8px;margin:0 0 12px;font-size:14px}#flow:empty{display:none}
.fb{flex:1;background:#fff;border:1px solid #e3e7ee;border-radius:10px;padding:10px 12px}.fb b{display:block;font-size:20px;margin-top:2px}
.fb.wall{flex:0 0 auto;background:#fff4f2;border-color:#f3c4bc;text-align:center}.fb.hot{border-color:#e5484d;color:#b4232a}.fa{align-self:center;color:#8a94a6;font-size:20px}
.dh{display:inline-block;border-radius:6px;padding:2px 9px;font-size:13px;font-weight:600;margin-top:10px}
.dt{margin-top:6px;padding:10px 14px;border-left:3px solid var(--acc);background:#f7f9fc;border-radius:0 8px 8px 0}
</style></head><body>
<header><b>dns-guard 관제</b><span class="tag">__BANNER__</span><a href="/ha" style="color:#aab2bd">지도 화면 →</a><span id="clock"></span></header>
<div class="wrap">
<div id="banner" class="n"><div id="headline">연결 중…</div><div id="sub"></div></div>
<div id="steps"></div>
<div id="flow"></div>
<div id="tiles">
 <div class="tile" id="t1"><div class="k">BIND에 도착한 쿼리 (QPS)</div><div class="v" id="v1">-</div><div class="s" id="s1"></div></div>
 <div class="tile" id="t2"><div class="k">NXDOMAIN 비율</div><div class="v" id="v2">-</div><div class="s" id="s2">없는 도메인 응답 · 공격 의심 50% 이상</div></div>
 <div class="tile" id="t3"><div class="k">정상 조회 확인</div><div class="v" id="v3">-</div><div class="s">내부 도메인 직접 조회 · 기준 전부 성공, 100ms 이하</div></div>
</div>
<div id="checks"></div>
<div id="memo"></div>
<div class="row">
 <div class="card" style="flex:1 1 420px"><div id="buttons"></div>
  <div class="mute" style="font-size:13px">운영자 <input id="op" placeholder="영문 이름"> 승인 코드 <input id="code" placeholder="터미널 첫 줄"></div>
  <div id="msg" class="mute"></div></div>
 <div class="card" style="flex:1 1 300px"><div class="mute" style="font-size:13px;font-weight:600;margin-bottom:4px">최근 기록</div><div id="log"></div></div>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
$('op').value=localStorage.op||'';$('code').value=sessionStorage.code||'';
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const AI={MATCH:'AI도 같은 판단 ✔',MISMATCH:'AI는 다른 판단 ⚠ (참고만)',NO_ANSWER:'AI 답 없음 (규칙 판단으로 진행)',BAD_FORMAT:'AI 답 형식 오류 (받지 않음)',OFF:'AI 끔'};
const STEPS=['감시','탐지·출처 찾기','안전 검사','사람 승인','차단','복구 확인'];
const BTN={approve:['승인','primary'],reject:['거부',''],unblock:['차단 해제','danger'],close:['사건 종료',''],inject:['장애 발생 (최대 120초)','primary'],stop_inject:['장애 중지','']};
async function act(name){
  localStorage.op=$('op').value;sessionStorage.code=$('code').value;
  const r=await fetch('/api/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({operator:$('op').value,code:$('code').value})});
  const j=await r.json();$('msg').textContent=j.ok?'완료':'안 됨: '+(j.error||r.status);refresh();
}
function mmss(n){return Math.floor(n/60)+'분 '+(n%60)+'초'}
// 1초마다 상태를 읽어 배너·단계·타일·버튼을 다시 그린다. 판단은 하지 않고 engine이 준 값을 보여 주기만 한다.
async function refresh(){
  let s;try{s=await (await fetch('/api/state')).json()}catch(e){$('headline').textContent='관제 프로그램에 연결 안 됨';$('banner').className='n';$('sub').textContent='lab-control에서 dnsguard가 켜져 있는지 확인';return}
  $('clock').textContent='켠 뒤 '+Math.round(s.now)+'초';
  if(s.approve_code){const c=$('code');if(c.value!==s.approve_code)c.value=s.approve_code;c.readOnly=true;}

  const st=s.state,B=s.block,L=s.last||{},ai=s.ai?AI[s.ai.status]||s.ai.text:'';
  const A=s.act_ko||'차단',LQ=B?B.limit_qps:s.limit_qps;   // 대응 이름(속도 제한/차단)과 제한 값. 12-21: 운영 시험은 속도 제한이 기본
  const rej=(s.safety||[]).find(r=>!r.ok);
  const pass=(s.checks||[]).filter(c=>c.ok).length;
  let cls='g',h='정상 — 이상 없음',sub='2초마다 DNS 숫자를 읽고 직접 조회해 보는 중',cur=0,fail=false,btn=[];
  if(s.learning){cls='n';h='베이스라인 측정 중';sub='';}
  if(st=='NORMAL'&&s.can_inject&&!s.learning)btn=['inject','stop_inject'];
  const E=(s.analysis||{}).evidence||{},C=(E.candidates||[])[0];
  if(st=='PENDING_APPROVAL'){cls='o';cur=3;btn=['approve','reject'];
    h=((s.analysis||{}).attack_ko||'폭주 탐지')+' — 승인 대기';
    // 출처는 비율 대신 지금 초당 건수로 보인다 (비율은 반올림하면 99.9%가 100%로 보임, 12-20 실측). 비율 기준(50%)은 안전 검사 기록에 남음
    // 탐지 순간 값은 폭주가 막 시작된 구간이 섞여 낮으므로, 옆 '쿼리 수' 칸과 같은 지금 값(최근 10초)을 쓴다
    const sq=(L.src_qps||{})[C&&C.ip];
    sub=(C?'출처 후보: '+C.ip+' ('+C.name+')'+(sq!=null?' · 이 주소의 쿼리 지금 초당 '+sq.toLocaleString()+'건':''):'출처 후보 없음')+
        '\n조치안: 이 출발지만 5분 '+A+(LQ?' — 초당 '+LQ+'건 넘는 쿼리만 버림':'')+' (승인하면 실행)'+(rej?' · 안전 검사 탈락: '+rej.label+' — '+rej.reason.split(': ').pop():'')+(s.ai_on?' · '+(ai||'AI 확인 중…'):'');
    if(s.quiet_sec!=null&&s.quiet_sec>=s.quiet_min){h='폭주가 '+s.quiet_sec+'초째 멈춤 — 조치하지 않아도 됨';sub='멈춘 서버를 막으면 정상 쿼리만 막혀서 승인은 잠금 · \'사건 종료\'를 누르면 조치 없이 끝남 (다시 폭주하면 새로 탐지)';btn=['close'];}}
  if(st=='PENDING_EXTEND'){cls='o';h='폭주 계속 — '+A+' 연장 승인 대기';sub=A+'에 걸린 쿼리가 계속 들어옴 · 연장은 5분씩, 처음 '+A+'부터 최대 15분';cur=3;btn=['approve','reject','unblock'];}
  if(st=='VERIFYING'){cls='b';h=A+' 중 — 복구 확인 중 ('+pass+'/3)';sub='3가지를 10초 동안 유지해야 통과';cur=5;btn=['unblock'];}
  if(st=='RECOVERED'){cls='g';h='복구 확인됨';sub=B?B.name+'('+B.ip+') '+A+' 유지 · 남은 '+mmss(B.left_sec):'';cur=6;btn=B?['unblock']:[];
    if(B&&B.blocked_qps>=B.flood_qps)sub+='\n공격 계속 들어오는 중 ('+A+'에 걸린 쿼리 초당 '+B.blocked_qps.toLocaleString()+'건) · 해제하면 다시 유입';
    else if(B)sub+='\n공격 멈춤 ('+A+'에 걸린 쿼리 초당 '+B.blocked_qps.toLocaleString()+'건, '+(LQ?'정상 쿼리는 그대로 통과':'평소 수준')+') · 해제 가능';}
  if(st=='NEEDS_OPERATOR'){cls='r';h='사람 판단 필요';sub=s.need_reason||'';fail=true;cur=s.checks?5:s.chosen?3:2;btn=B?['unblock','close']:['close'];}
  if(B&&st=='VERIFYING')sub+=' · 남은 '+mmss(B.left_sec);
  const M=s.memo;
  if(M&&st=='NORMAL'&&!s.learning)sub='2초마다 DNS 숫자를 읽는 중 · 지난 사건 #'+M.incident+' 요약은 아래';
  if(M&&st=='NORMAL'){const ms={WRITING:['b','AI가 쓰는 중… (최대 90초)'],OK:['o','AI 작성 · 숫자는 기록에 있는 값만 씀 (뜻이 맞는지는 확인 못 함) · 원본은 위 표, 사람이 읽고 고쳐 씀'],
      REJECTED:['r','AI 초안 버림 ('+(M.problems||[]).join(', ')+') → 위 표를 쓰세요'],BAD_FORMAT:['r','AI 답 형식 오류 → 위 표를 쓰세요'],
      NO_ANSWER:['n','AI 답 없음 → 위 표를 쓰세요'],OFF:['n','AI 끔 → 위 표만']}[M.status]||['n',M.status];
    $('memo').innerHTML='<div class="card"><div class="mh">사건 #'+M.incident+' 요약 <span class="mute" style="font-weight:400;font-size:13px">· 기록에서 프로그램이 뽑음</span></div><table>'+
      M.rows.map(r=>'<tr><th>'+esc(r[0])+'</th><td>'+esc(r[1])+'</td></tr>').join('')+'</table>'+
      (s.ai_on?'<div class="dh '+ms[0]+'">인계 메모 초안 — '+esc(ms[1])+'</div>'+(M.text?'<div class="dt">'+esc(M.text)+'</div>':''):'')+'</div>';   // AI 끔: 사실 표만
  }else $('memo').innerHTML='';
  $('banner').className=cls;$('headline').textContent=h;$('sub').textContent=sub;
  $('steps').innerHTML=STEPS.map(n=>n=='차단'?A:n).map((n,i)=>'<div class="step '+(i<cur?'done':i==cur?(fail?'fail':(st=='NORMAL'?'done':'now')):'')+'">'+n+'</div>').join('');
  const thr=s.threshold_qps;
  $('v1').textContent=L.qps==null?'-':L.qps.toLocaleString()+'/초';$('s1').textContent='베이스라인 '+(L.base_qps??'-')+' · 기준 '+thr;
  $('t1').className='tile'+(L.qps>=thr?' bad':'');   // 빨강: 탐지 기준(베이스라인×3, 최소 200) 이상
  // 속도 제한 중에는 통과한 초당 N건이 대부분 없는 도메인이라 비율이 높게 남는다 → 빨강 대신 주황, 복구 판단은 ②(초당 수)로 한다고 적음
  const LIM=B&&LQ,nx=L.nx_ratio==null?null:Math.round(L.nx_ratio*100);$('v2').textContent=nx==null?'-':nx+'%';$('t2').className='tile'+(nx>=50?(LIM?' warn':' bad'):'');   // 빨강: config NX_RATIO_MIN 50%
  const ex=(E.example_names||[]).slice(0,2);$('s2').textContent=LIM&&nx>=50?'속도 제한으로 통과한 쿼리(초당 '+LQ+'건까지)가 대부분 없는 도메인이라 높게 보임 · 복구 판단은 ②':
    ex.length&&st!='NORMAL'?'탐지 때 쿼리 예: '+ex.join(', '):'없는 도메인 응답 · 공격 의심 50% 이상';
  const [ok,tot]=(L.probe_ok||'0/0').split('/').map(Number),ms=L.probe_ms;
  $('v3').innerHTML=(L.probe_ok||'-')+' <span style="font-size:22px">· '+(ms??'-')+'ms</span>';
  $('t3').className='tile'+(ok<tot||ms>100?' bad':ms>20?' warn':'');   // 빨강: 하나라도 실패 또는 100ms 초과(복구 기준) · 주황: 20ms 초과(느려지기 시작, [제안값])
  // 대응 중에만: 막힌 쿼리(방화벽 문 앞)와 BIND에 도착한 쿼리(문 안)를 한 줄로 나눠 보인다. 타일 숫자만 보면 공격이 끝난 것처럼 보이기 때문
  // 속도 제한이면 그 출발지 쿼리 중 초당 N건은 통과한다: 보낸 양 = 막힌 양 + BIND 쿼리 기록에서 센 그 주소의 양
  const PQ=B?((L.src_qps||{})[B.ip]||0):0;
  $('flow').innerHTML=B?'<div class="fb'+(B.blocked_qps>=B.flood_qps?' hot':'')+'">'+esc(B.name)+'('+esc(B.ip)+')가 보낸 쿼리<b>초당 '+(B.blocked_qps+(LQ?PQ:0)).toLocaleString()+'건</b></div><div class="fa">→</div>'+
    (LQ?'<div class="fb wall">🚦 방화벽<b>초당 '+LQ+'건까지만 통과</b><span class="mute" style="font-size:12px">넘는 '+B.blocked_qps.toLocaleString()+'건 버림</span></div>'
       :'<div class="fb wall">🧱 방화벽<b>전부 차단</b></div>')+'<div class="fa">→</div>'+
    '<div class="fb">BIND에 도착한 쿼리<b>초당 '+(L.qps==null?'-':L.qps.toLocaleString())+'건</b><span class="mute" style="font-size:12px">'+
    (LQ?esc(B.name)+' 쿼리 '+PQ.toLocaleString()+'건 포함':'차단 안 된 다른 출발지')+'</span></div>':'';
  $('checks').innerHTML=(st=='NORMAL'?[]:(s.checks||[])).map(c=>'<div class="c '+(c.ok?'g':'r')+'">'+(c.ok?'✔ ':'✖ ')+'①②③'[c.id-1]+' '+esc(c.name)+'</div>').join('');
  $('buttons').innerHTML=btn.map(b=>'<button class="'+BTN[b][1]+'" onclick="act(\''+b+'\')">'+(b=='unblock'?A+' 해제':BTN[b][0])+'</button>').join('');
  $('log').innerHTML=s.events.filter(e=>e.kind!='상태').slice(-6).reverse().map(e=>'<div>'+Math.round(e.t)+'초 · <b>'+esc(e.kind)+'</b>'+(e.actor!='system'?' ('+esc(e.actor)+')':'')+'</div>').join('')||'<div>없음</div>';
}
refresh();setInterval(refresh,1000);
</script></body></html>"""
