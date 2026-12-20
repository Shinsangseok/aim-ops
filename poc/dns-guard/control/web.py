"""승인 화면 (Python 기본 http.server).

- GET  /            화면
- GET  /api/state   지금 상태(JSON)
- POST /api/<버튼>  approve / reject / unblock / close / inject / stop_inject
  버튼은 시작할 때 터미널에 찍힌 승인 코드와 운영자 이름이 있어야 동작한다.
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

BUTTONS = {"approve", "reject", "unblock", "close", "inject", "stop_inject"}


def serve(engine, host: str = config.WEB_HOST, port: int = config.WEB_PORT, banner: str = ""):
    token = secrets.token_hex(4)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # 접속 기록은 감사 로그와 섞지 않음
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/":
                self._send(200, PAGE.replace("__BANNER__", banner).encode(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                self._send(200, engine.snapshot())
            else:
                self._send(404, {"ok": False})

        def do_POST(self):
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
            self._send(200, getattr(engine, name)(operator))

    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("승인 화면: http://%s:%d/   승인 코드: %s   (%s)" % (host, port, token, banner or "실제"))
    return srv


PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>dns-guard 관제</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d232b;--mute:#5c6773;--line:#dde2e8;--ok:#1f7a4d;--bad:#b42318;--warn:#a15c00;--acc:#2456c9}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,-apple-system,"Malgun Gothic",sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;gap:12px;align-items:center;padding:12px 20px;background:#1d232b;color:#fff}
header b{font-size:16px}.tag{padding:2px 8px;border-radius:10px;background:#444c57;font-size:12px}
#state{padding:3px 10px;border-radius:12px;font-weight:600}
.NORMAL{background:#dff3e8;color:var(--ok)}.PENDING_APPROVAL,.PENDING_EXTEND{background:#fff1d6;color:var(--warn)}
.VERIFYING{background:#e3ebfb;color:var(--acc)}.RECOVERED{background:#dff3e8;color:var(--ok)}.NEEDS_OPERATOR{background:#fde4e1;color:var(--bad)}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:14px;padding:16px 20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
h2{font-size:13px;margin:0 0 8px;color:var(--mute);font-weight:600}
.big{font-size:26px;font-weight:700}.mute{color:var(--mute)}
table{border-collapse:collapse;width:100%}td{padding:4px 2px;border-bottom:1px solid var(--line);vertical-align:top}
.ok{color:var(--ok);font-weight:600}.bad{color:var(--bad);font-weight:600}.warn{color:var(--warn);font-weight:600}
button{font:inherit;padding:7px 14px;border-radius:8px;border:1px solid var(--line);background:#fff;cursor:pointer;margin:4px 4px 0 0}
button.primary{background:var(--acc);color:#fff;border-color:var(--acc)}button.danger{color:var(--bad)}
button:disabled{opacity:.4;cursor:default}input{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:6px;width:130px}
#events td:first-child{white-space:nowrap;color:var(--mute);width:60px}#msg{margin-top:6px}
</style></head><body>
<header><b>dns-guard 관제</b><span class="tag">__BANNER__</span><span id="state">…</span><span id="clock" class="mute"></span></header>
<main>
<section class="card"><h2>지금 숫자 (10초 평균)</h2>
 <div><span class="big" id="qps">-</span> <span class="mute">질문/초 · 기준 <span id="thr">-</span></span></div>
 <table><tr><td>평소</td><td id="base">-</td></tr><tr><td>없는 이름 비율</td><td id="nx">-</td></tr>
 <tr><td>정상 사용자 조회</td><td id="probe">-</td></tr><tr><td>출발지 비중</td><td id="shares">-</td></tr>
 <tr><td>차단으로 떨어진 수(누적)</td><td id="hits">-</td></tr></table></section>
<section class="card"><h2>분석 · 안전 검사 · AI 교차 확인</h2>
 <div id="summary" class="mute">이상 없음</div><table id="safety"></table><div id="ai" style="margin-top:8px"></div></section>
<section class="card"><h2>사람 승인</h2>
 <div id="need" class="bad"></div><div id="chosen" style="margin:4px 0 8px"></div>
 <div>운영자 <input id="op" placeholder="이름"> 승인 코드 <input id="code" placeholder="터미널에 찍힘"></div>
 <div><button class="primary" id="b-approve" onclick="act('approve')">승인</button><button id="b-reject" onclick="act('reject')">거부</button>
 <button class="danger" id="b-unblock" onclick="act('unblock')">차단 해제</button><button id="b-close" onclick="act('close')">사건 종료</button></div>
 <div style="margin-top:10px" id="injectbox"><span class="mute">미리 정한 장애만:</span> <button id="b-inject" onclick="act('inject')">장애 발생 (server-ci 역할, 최대 120초)</button><button id="b-stop_inject" onclick="act('stop_inject')">장애 중지</button></div>
 <div id="msg" class="mute"></div></section>
<section class="card"><h2>차단 · 복구 확인 (3가지를 10초 유지)</h2><div id="block" class="mute">차단 없음</div><table id="checks"></table></section>
<section class="card" style="grid-column:1/-1"><h2>감사 로그 (최근)</h2><table id="events"></table></section>
</main>
<script>
const $=id=>document.getElementById(id);
$('op').value=localStorage.op||'';$('code').value=sessionStorage.code||'';
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function act(name){
  localStorage.op=$('op').value;sessionStorage.code=$('code').value;
  const r=await fetch('/api/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({operator:$('op').value,code:$('code').value})});
  const j=await r.json();$('msg').textContent=j.ok?'완료: '+name:'안 됨: '+(j.error||r.status);refresh();
}
function row(a,b){return '<tr><td>'+a+'</td><td>'+b+'</td></tr>'}
async function refresh(){
  let s;try{s=await (await fetch('/api/state')).json()}catch(e){$('msg').textContent='관제 프로그램에 연결 안 됨';return}
  $('state').textContent=s.state_ko+(s.learning?' (평소 값 배우는 중)':'');$('state').className=s.state;$('clock').textContent=s.now+'초';
  const L=s.last||{};$('qps').textContent=L.qps??'-';$('thr').textContent=s.threshold_qps;$('base').textContent=(L.base_qps??'-')+' 질문/초';
  $('nx').textContent=L.nx_ratio==null?'-':Math.round(L.nx_ratio*100)+'%';$('probe').textContent=(L.probe_ok||'-')+' · '+(L.probe_ms??'-')+'ms';
  $('shares').innerHTML=Object.entries(L.shares||{}).map(([ip,v])=>esc(ip)+' '+Math.round(v*100)+'%').join('<br>')||'-';$('hits').textContent=L.blocked_hits??'-';
  $('summary').textContent=s.analysis?s.analysis.summary:'이상 없음';
  $('safety').innerHTML=(s.safety||[]).map(r=>row(r.rank+'순위 '+esc(r.label),r.ok?'<span class=ok>✔ 통과</span>':'<span class=bad>✖ '+esc(r.reason)+'</span>')).join('');
  $('ai').innerHTML=s.ai?'<span class="'+(s.ai.status=='MATCH'?'ok':'warn')+'">'+esc(s.ai.text)+'</span> <span class=mute>('+s.ai.elapsed+'초)</span>':(s.analysis?'<span class=mute>AI 교차 확인 중… (25초 한도)</span>':'');
  $('need').textContent=s.need_reason||'';
  $('chosen').innerHTML=s.state=='PENDING_APPROVAL'?'승인할 대응안: <b>'+esc(s.chosen)+'</b>':s.state=='PENDING_EXTEND'?'<b>차단 연장</b> 승인 대기 (최대 15분)':'';
  const B=s.block;$('block').innerHTML=B?'<b>'+esc(B.name)+'('+esc(B.ip)+')</b> 차단 중 · 남은 시간 '+B.left_sec+'초 · 총 기한 '+B.total_sec+'초':'차단 없음';
  $('checks').innerHTML=(s.checks||[]).map(c=>row('①②③'[c.id-1]+' '+esc(c.name),(c.ok?'<span class=ok>✔</span> ':'<span class=bad>✖</span> ')+esc(c.note))).join('');
  $('events').innerHTML=s.events.slice().reverse().map(e=>row(e.t+'초','<b>'+esc(e.kind)+'</b> <span class=mute>'+esc(e.actor)+'</span> '+esc(e.text))).join('');
  const st=s.state;$('b-approve').disabled=!(st=='PENDING_APPROVAL'||st=='PENDING_EXTEND');$('b-reject').disabled=$('b-approve').disabled;
  $('b-unblock').disabled=!B;$('b-close').disabled=st!='NEEDS_OPERATOR';$('injectbox').style.display=s.can_inject?'':'none';$('b-inject').disabled=st!='NORMAL'||s.learning;
}
refresh();setInterval(refresh,1000);
</script></body></html>"""
