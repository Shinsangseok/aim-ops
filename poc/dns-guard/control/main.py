"""실제 실험망에서 관제 프로그램 실행 (관제 VM 10.10.10.30). [미검증: VM이 생긴 뒤 확인]

  sudo python3 -m control.main            # AI 교차 확인 포함
  sudo python3 -m control.main --no-ai    # 규칙 분석만 (AI가 늦거나 없을 때)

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
from .sources import BindSource, SshBlocker, SshInjector


class NoAI:
    name = "off"

    def start(self, prompt, now, **kw):
        job = ai_mod._Job(now, 0)
        job.done, job.error, job.elapsed = True, "AI 끔 (--no-ai)", 0.0
        return job


def main():
    ap = argparse.ArgumentParser(description="dns-guard 관제 (실제 실험망)")
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--no-inject", action="store_true", help="화면의 '장애 발생' 버튼을 없앰")
    a = ap.parse_args()

    os.makedirs("/run/dnsguard", mode=0o700, exist_ok=True)   # ssh 연결 재사용 자리
    clock = RealClock()
    aim = NoAI() if a.no_ai else ai_mod.OllamaAI()
    run_id = "real-" + time.strftime("%Y%m%d-%H%M%S")
    audit = Audit(config.DB_PATH, config.RECORD_PATH, {
        "run_id": run_id, "mode": "REAL (실험망)", "host": socket.gethostname(),
        "ai": aim.name, "model": getattr(aim, "model", None), "prompt_version": ai_mod.PROMPT_VERSION,
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    eng = Engine(clock, BindSource(), SshBlocker(), aim, audit,
                 injector=None if a.no_inject else SshInjector())
    srv = web.serve(eng, banner="실험망 실제 숫자")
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
