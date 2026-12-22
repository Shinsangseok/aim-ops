"""실제 실험망에서 관제 프로그램 실행 (관제 VM 10.10.10.30). 12-20 실험망에서 5번 실행해 동작 확인.

  dnsguard --no-ai                        # 규칙 분석만. 모델 시험 전에는 이것으로 (바로가기, 아래와 같음)
  sudo python3 -m control.main --no-ai
  sudo python3 -m control.main            # AI 교차 확인 + 인계 메모 초안 포함 (모델 시험 뒤)

끝낼 때 Ctrl+C. 걸어 둔 차단은 기한(최대 15분)이 지나면 실험 DNS에서 스스로 풀린다.
"""
from __future__ import annotations

import argparse
import os
import socket
import threading
import time

from . import ai as ai_mod
from . import config, web
from .audit import Audit
from .clock import RealClock
from .engine import Engine
from .sources import BindSource, FailoverClient, SshBlocker, SshInjector, StandbySource, _is_ipv4


def main():
    """실제 실험망 연결(BIND 통계·전용 열쇠 ssh)로 관제를 켜고, 승인 화면을 띄운다."""
    ap = argparse.ArgumentParser(description="dns-guard 관제 (실제 실험망)")
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--no-inject", action="store_true", help="화면의 '장애 발생' 버튼을 없앰")
    ap.add_argument("--block", action="store_true", help="속도 제한(기본) 대신 완전 차단으로")
    ap.add_argument("--standby", metavar="주소", help="예비 DNS 주소. 정상 조회 확인과 받은 쿼리 수를 함께 봄 (보기만 함). "
                                                    "화면의 '전환 시험' 단추도 이때 켜짐")
    ap.add_argument("--outage-demo", action="store_true",
                    help="화면에 '주 DNS 정지' 단추를 켬. 누르면 주 DNS가 모든 질문을 %d초 버림 (운영에 영향). "
                         "--standby 와 함께, 주 DNS 쪽 허용 파일도 있어야 동작" % config.OUTAGE_SEC)
    a = ap.parse_args()
    over = {}
    if a.block:
        over["RESPONSE"] = "BLOCK_SRC"
    if a.standby:
        if not _is_ipv4(a.standby):
            ap.error("--standby 는 주소(예: 10.10.10.11)로")
        over["STANDBY_DNS"] = a.standby
        over["PROTECTED_IPS"] = {**config.PROTECTED_IPS, a.standby: "예비 DNS"}   # 예비 DNS는 대응 대상이 될 수 없음
    if a.outage_demo:
        if not a.standby:
            ap.error("--outage-demo 는 --standby 와 함께 (예비 DNS 없이 주 DNS를 멈추지 않음)")
        over["OUTAGE_DEMO"] = True
    cfg = config.Override(**over) if over else config

    os.makedirs("/run/dnsguard", mode=0o700, exist_ok=True)   # ssh 연결 재사용 자리
    clock = RealClock()
    aim = ai_mod.NoAI() if a.no_ai else ai_mod.OllamaAI()
    run_id = "real-" + time.strftime("%Y%m%d-%H%M%S")
    audit = Audit(config.DB_PATH, config.RECORD_PATH, {
        "run_id": run_id, "mode": config.SITE_MODE, "host": socket.gethostname(),
        "ai": aim.name, "model": getattr(aim, "model", None), "prompt_version": ai_mod.PROMPT_VERSION,
        "response": cfg.RESPONSE, "limit_qps": cfg.LIMIT_QPS if cfg.RESPONSE == "LIMIT_SRC" else None,
        "standby": a.standby, "outage_demo": bool(a.outage_demo),
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    eng = Engine(clock, BindSource(), SshBlocker(), aim, audit,
                 injector=None if a.no_inject else SshInjector(), cfg=cfg,
                 standby=StandbySource(a.standby) if a.standby else None,
                 tester=FailoverClient(config.LAB_DNS, a.standby) if a.standby else None)
    srv = web.serve(eng, banner=config.SITE_BANNER)
    stop = threading.Event()
    try:
        eng.run(stop)
    except KeyboardInterrupt:
        pass
    finally:
        eng.ev("SHUTDOWN", {"note": "관제 종료. 걸린 차단은 기한에 스스로 풀림"})
        srv.shutdown()
        audit.close()


if __name__ == "__main__":
    main()
