"""복구 확인 3가지 (요약본 4-8). 셋 다 10초 유지해야 통과, 60초 안에 못 하면 "운영자 판단 필요".

해결 버튼(승인)을 눌렀다고 성공으로 치지 않는다. 숫자로 확인한다.
"""
from __future__ import annotations

from . import config


def passed_ok(ip: str, src_counts: dict, limit_qps, cfg=config) -> bool:
    """그 출발지 쿼리 중 BIND에 닿은 양이 허용 범위인지. 차단이면 0건, 속도 제한이면 초당 LIMIT_QPS×1.2 이하.
    src_counts는 최근 WINDOW_SEC초 동안 센 수."""
    n = src_counts.get(ip, 0)
    if limit_qps is None:
        return n == 0
    return n <= limit_qps * cfg.WINDOW_SEC * cfg.LIMIT_MARGIN


def checks(blocked_ip: str, hits_before: int, hits_now: int, src_counts: dict,
           stats: dict, base_nx: float, probes: list, cfg=config, blocked_rate: float = 0.0,
           limit_qps=None) -> list:
    """이번 순간의 3가지 결과. blocked_rate = 최근 10초 동안 막힌 쿼리의 초당 수.
    limit_qps가 있으면 속도 제한(그 출발지는 초당 limit_qps건까지 BIND에 닿음), 없으면 완전 차단."""
    # ① 대상 출발지의 "폭주"가 BIND 앞에서 떨어지고 있고, BIND에 닿은 양은 허용 범위 (차단 0건 / 속도 제한 초당 N건 이하).
    #    막힌 수가 조금 느는 것만으로는 안 됨: 그 주소의 정상 쿼리(초당 20건)도 같이 막히기 때문.
    #    폭주가 이미 멈췄으면 이 항목은 통과하지 못한다 (대응 효과를 숫자로 보일 수 없음). 12-20 실측에서 찾은 빈틈.
    flood = blocked_rate >= cfg.RECHECK_FLOOD_QPS
    passed = src_counts.get(blocked_ip, 0)
    allow = "0건" if limit_qps is None else "초당 %d건 이하" % round(limit_qps * cfg.LIMIT_MARGIN)
    c1 = {"id": 1, "name": "대상의 폭주가 BIND 앞에서 막힘", "ok": flood and passed_ok(blocked_ip, src_counts, limit_qps, cfg),
          "note": "막힌 수 +%d (초당 %.0f건, 폭주 기준 %d 이상), BIND에 닿은 것 초당 %.0f건 (허용 %s)" % (
              hits_now - hits_before, blocked_rate, cfg.RECHECK_FLOOD_QPS, passed / cfg.WINDOW_SEC, allow)}

    # ② BIND 숫자가 평소 수준: 초당 NXDOMAIN 수와 응답 시간
    #    속도 제한이면 그 출발지가 초당 limit_qps건까지 들어오므로, 그만큼은 NXDOMAIN이 더 있어도 평소로 본다
    nx_limit = max(cfg.NX_RECOVER_FACTOR * (base_nx or 0.0), cfg.NX_RECOVER_FLOOR) + (limit_qps or 0)
    oks = [p for p in probes if p["ok"]]
    avg_ms = sum(p["ms"] for p in oks) / len(oks) if oks else None
    nx_ok = stats is not None and stats["nx_rate"] <= nx_limit
    ms_ok = avg_ms is not None and avg_ms <= cfg.LATENCY_RECOVER_MS
    c2 = {"id": 2, "name": "BIND 숫자가 평소 수준", "ok": nx_ok and ms_ok,
          "note": "NXDOMAIN %.0f/초 (기준 %.0f 이하), 응답 %s" % (
              stats["nx_rate"] if stats else -1, nx_limit,
              ("%.0fms" % avg_ms) if avg_ms is not None else "없음")}

    # ③ 정상 조회 확인(프로브): 내부 도메인(config.PROBE_NAMES)을 직접 조회해 성공한 비율
    rate = len(oks) / len(probes) if probes else 0.0
    c3 = {"id": 3, "name": "정상 조회 확인 (내부 도메인)", "ok": rate >= cfg.PROBE_OK_MIN,
          "note": "%d/%d 성공" % (len(oks), len(probes))}
    return [c1, c2, c3]


class Verifier:
    def __init__(self, started: float, cfg=config):
        self.cfg = cfg
        self.started = started
        self.hold_from = None

    def step(self, now: float, results: list) -> str:
        """'PASS' / 'FAIL' / 'WAIT'"""
        if all(r["ok"] for r in results):
            if self.hold_from is None:
                self.hold_from = now
            if now - self.hold_from >= self.cfg.VERIFY_HOLD_SEC:
                return "PASS"
        else:
            self.hold_from = None   # 하나라도 깨지면 유지 시간을 처음부터
        if now - self.started >= self.cfg.VERIFY_TIMEOUT_SEC:
            return "FAIL"
        return "WAIT"
