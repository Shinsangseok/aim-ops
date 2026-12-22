"""시뮬레이터: VM 없이 가짜 숫자로 관제 흐름 전체를 돌려 본다.

  python3 -m control.sim                 # 기본 시나리오, 가상 시계로 즉시 끝남
  python3 -m control.sim all             # 모든 시나리오
  python3 -m control.sim main --web      # 승인 화면을 띄우고 실제 시간으로 (사람이 버튼을 누름)
  python3 -m control.sim main --web --speed 5   # 5배속
  python3 -m control.sim all --no-ai     # AI 없이 (12-21 AI 보류 결정 뒤 기본)
  python3 -m control.sim main --block    # 속도 제한(기본) 대신 완전 차단으로

숫자는 모두 가짜다. 실제 실험 기록은 control.main으로 만든다.
"""
from __future__ import annotations

import argparse
import os
import threading
import time

from . import config
from .ai import FakeAI, NoAI
from .audit import Audit
from .clock import SimClock
from .engine import Engine
from .sources import FakeBlocker, FakeInjector, FakeStandby, FakeTester, FakeWorld
from .text import KIND_KO, describe, kind_ko

CI = config.CI_ROLE
FAKE_STANDBY = "10.10.10.11"   # 시뮬레이터 안에만 있는 가짜 예비 DNS 주소

SCENARIOS = {
    "main": {
        "desc": "기본: server-ci 역할이 랜덤 서브도메인 공격(초당 2,400건, 120초) → 2순위 대응(기본 속도 제한) → 복구 확인 → 기한에 해제",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 12, "end": 420,
    },
    "persist": {
        "desc": "공격이 계속됨 → 만료 1분 전 재확인에서 연장 제안 → 최대 15분 → 사람 판단",
        "attacks": [{"ip": CI, "start": 40, "duration": 2000, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 12, "approve_extend": True, "end": 1000,
    },
    "spread": {
        "desc": "여러 출발지로 흩어진 폭주 → 한 출발지 후보 없음 → 1순위 거부, 실행할 대응안 없음 → 운영자 판단",
        "attacks": [{"ip": "10.10.10.%d" % i, "start": 40, "duration": 120, "qps": 600.0, "nx": 0.98}
                    for i in (21, 22, 23, 24)],
        "approve_after": 12, "end": 120,
    },
    "protected": {
        "desc": "폭주 출처가 VPN 사용자 주소(관리망) → 보호 대상이라 대응 거부 → 운영자 판단",
        "attacks": [{"ip": "10.10.1.77", "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 12, "end": 120,
    },
    "two_sources": {
        "desc": "두 곳에서 폭주(53%/47%) → 큰 쪽만 대응 → 남은 폭주로 복구 확인 실패 → 운영자 판단",
        "attacks": [{"ip": CI, "start": 40, "duration": 300, "qps": 1600.0, "nx": 0.98},
                    {"ip": "10.10.10.21", "start": 40, "duration": 300, "qps": 1400.0, "nx": 0.98}],
        "approve_after": 12, "end": 160,
    },
    "ai_timeout": {
        "desc": "AI가 25초 안에 답하지 않음 → 'AI 응답 없음 → 규칙 판단으로 진행'",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "ai_mode": "timeout", "approve_after": 30, "end": 140,
    },
    "ai_mismatch": {
        "desc": "AI가 다른 후보를 고름 → '불일치 ⚠' 표시, 대응안은 그대로 (사람이 판단)",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "ai_mode": "mismatch", "approve_after": 16, "end": 140,
    },
    "ai_garbage": {
        "desc": "AI가 형식 밖의 글(명령 포함)을 냄 → 받아들이지 않음 → 규칙 판단으로 진행",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "ai_mode": "garbage", "approve_after": 16, "end": 140,
    },
    "late_approve": {
        "desc": "12-20 실측 재현: 승인이 늦어 폭주(120초)가 먼저 멈춤 → 늦은 승인은 거절(멈춘 서버를 막지 않음) → 사람이 '사건 종료' → 사실 표 + 메모",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 145, "close_if_refused": True, "end": 320,
    },
    "ends_at_approval": {
        "desc": "승인하는 순간 폭주가 끝남 (멈춘 지 10초 전) → 대응은 됐지만 효과를 숫자로 확인 못 함 → '대응으로 복구'로 기록하지 않음",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 118, "end": 260,
    },
    "memo_bad": {
        "desc": "기본 흐름 + AI 인계 메모에 기록에 없는 숫자가 섞임 → 초안을 버리고 사실 표만 남김",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "memo_mode": "bad_number", "approve_after": 12, "end": 420,
    },
    "unblock_early": {
        "desc": "복구 확인 직후 사람이 대응을 풂 (폭주는 아직 계속) → 몇 초 뒤 새 사건으로 다시 탐지 → 첫 사건의 사실 표·메모는 그대로 남음",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "approve_after": 12, "max_approvals": 1, "unblock_on_recover": True, "end": 260,
    },
    "reject": {
        "desc": "사람이 대응안을 거부 → 운영자 판단 필요 (아무것도 실행 안 함)",
        "attacks": [{"ip": CI, "start": 40, "duration": 120, "qps": 2400.0, "nx": 0.98}],
        "reject": True, "approve_after": 10, "end": 120,
    },
}

def run_scenario(name: str, out_dir: str, web: bool = False, speed: float = 0.0, quiet: bool = False,
                 no_ai: bool = False, block: bool = False, standby: bool = False, outage_demo: bool = False) -> Engine:
    sc = SCENARIOS[name]
    over = {}
    if block:
        over["RESPONSE"] = "BLOCK_SRC"
    if standby:   # 가짜 예비 DNS를 붙임 (12-21 이중화 계획)
        over["STANDBY_DNS"] = FAKE_STANDBY
        over["PROTECTED_IPS"] = {**config.PROTECTED_IPS, FAKE_STANDBY: "예비 DNS"}
    if outage_demo and standby:   # 화면에 '주 DNS 정지' 단추를 켬 (가짜 숫자)
        over["OUTAGE_DEMO"] = True
    cfg = config.Override(**over) if over else config
    os.makedirs(out_dir, exist_ok=True)
    clock = SimClock(start=0.0, speed=speed)
    world = FakeWorld(clock, {"attacks": [dict(a) for a in sc["attacks"]] if not web else []})
    ai = NoAI() if no_ai else FakeAI(delay=sc.get("ai_delay", 12.0), mode=sc.get("ai_mode", "match"),
                                     memo_mode=sc.get("memo_mode", "good"))
    db = os.path.join(out_dir, "sim-%s.sqlite" % name)
    rec = os.path.join(out_dir, "sim-%s.jsonl" % name)
    for p in (db, rec):
        if os.path.exists(p):
            os.remove(p)
    audit = Audit(db, rec, {"run_id": "sim-%s-%d" % (name, int(time.time())), "mode": "SIMULATION (가짜 숫자)",
                            "scenario": name, "desc": sc["desc"], "ai": "off" if no_ai else "FakeAI(%s)" % ai.mode,
                            "response": cfg.RESPONSE})
    fake_sb = FakeStandby(world) if standby else None
    eng = Engine(clock, world, FakeBlocker(world), ai, audit, injector=FakeInjector(world), cfg=cfg,
                 standby=fake_sb, tester=FakeTester(world, fake_sb) if standby else None)

    if web:
        from . import web as web_mod
        srv = web_mod.serve(eng, host="127.0.0.1", banner="시뮬레이션 (가짜 숫자)")   # 시뮬레이터는 내 PC에서만
        stop = threading.Event()
        try:
            eng.run(stop)
        except KeyboardInterrupt:
            pass
        srv.shutdown()
        return eng

    pending_since = None
    approvals = 0
    while clock.now() < sc["end"]:
        eng.tick()
        st = eng.state
        if st == "RECOVERED" and sc.get("unblock_on_recover"):
            eng.unblock("operator-sim")
            st = eng.state
        if st == "PENDING_APPROVAL" and approvals >= sc.get("max_approvals", 99):
            st = "WAIT"   # 사람이 더 누르지 않음
        if st in ("PENDING_APPROVAL", "PENDING_EXTEND"):
            pending_since = pending_since if pending_since is not None else clock.now()
            wait = sc["approve_after"] if st == "PENDING_APPROVAL" else 5
            if clock.now() - pending_since >= wait:
                if sc.get("reject"):
                    eng.reject("operator-sim")
                elif st == "PENDING_APPROVAL" or sc.get("approve_extend"):
                    r = eng.approve("operator-sim")
                    approvals += 1
                    if not r["ok"] and eng.state == "PENDING_APPROVAL" and sc.get("close_if_refused"):
                        eng.close("operator-sim")
                else:
                    eng.reject("operator-sim")
                pending_since = None
        else:
            pending_since = None
        clock.sleep(config.POLL_SEC)
    audit.close()

    if not quiet:
        print("=" * 78)
        print("[%s] %s" % (name, sc["desc"]))
        print("-" * 78)
        for e in eng.audit.events:
            if e["kind"] in KIND_KO:
                print("%7.1f초  %-12s %s" % (e["t"], kind_ko(e), describe(e)))
        print("마지막 상태: %s | 기록: %s" % (eng.snapshot()["state_ko"], rec))
    return eng


def main():
    ap = argparse.ArgumentParser(description="dns-guard 시뮬레이터 (가짜 숫자)")
    ap.add_argument("scenario", nargs="?", default="main", choices=list(SCENARIOS) + ["all"])
    ap.add_argument("--out", default="sim-out")
    ap.add_argument("--web", action="store_true", help="승인 화면을 띄우고 사람이 직접 '장애 발생'·'승인'을 누름")
    ap.add_argument("--speed", type=float, default=1.0, help="--web일 때 배속")
    ap.add_argument("--no-ai", action="store_true", help="AI 없이 (12-21부터 기본 운영 방식)")
    ap.add_argument("--block", action="store_true", help="속도 제한(기본) 대신 완전 차단으로")
    ap.add_argument("--standby", action="store_true", help="가짜 예비 DNS를 붙임 (주 DNS가 못 받은 사용자 쿼리가 넘어옴)")
    ap.add_argument("--outage-demo", action="store_true", help="--web --standby 와 함께: 화면에 '주 DNS 정지' 단추를 켬")
    a = ap.parse_args()
    if a.web:
        run_scenario("main" if a.scenario == "all" else a.scenario, a.out, web=True, speed=a.speed, no_ai=a.no_ai,
                     block=a.block, standby=a.standby, outage_demo=a.outage_demo)
        return
    for name in (SCENARIOS if a.scenario == "all" else [a.scenario]):
        run_scenario(name, a.out, no_ai=a.no_ai, block=a.block, standby=a.standby)


if __name__ == "__main__":
    main()
