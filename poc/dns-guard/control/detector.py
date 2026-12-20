"""탐지: 2초마다 숫자를 받아 10초 평균을 내고, 기준을 2번 연속 넘으면 이상으로 본다 (요약본 4-6)."""
from __future__ import annotations

from collections import deque

from . import config


class Detector:
    def __init__(self, cfg=config):
        self.cfg = cfg
        self.hist = deque()          # (t, 누적 질문, 누적 없는 이름)
        self.start_t = None
        self.base_qps = None         # 평소 초당 질문 수
        self.base_nx = None          # 평소 초당 "없는 이름" 수
        self.streak = 0

    # ---- 10초 평균 ----
    def update(self, t: float, counters: dict):
        if self.start_t is None:
            self.start_t = t
        self.hist.append((t, counters["queries"], counters["nx"]))
        # 10초 구간 바로 앞 점 하나는 남겨 둔다 (차이를 구하려고)
        while len(self.hist) > 2 and self.hist[1][0] <= t - self.cfg.WINDOW_SEC:
            self.hist.popleft()
        if len(self.hist) < 2:
            return None
        t0, q0, n0 = self.hist[0]
        dt = t - t0
        if dt <= 0:
            return None
        dq = max(0, counters["queries"] - q0)   # BIND가 다시 켜지면 숫자가 0부터 → 음수 방지
        dn = max(0, counters["nx"] - n0)
        return {"t": t, "qps": dq / dt, "nx_rate": dn / dt,
                "nx_ratio": (dn / dq) if dq > 0 else 0.0}

    def learning(self, t: float) -> bool:
        return self.start_t is None or t - self.start_t < self.cfg.BASELINE_LEARN_SEC

    def threshold_qps(self) -> float:
        base = self.base_qps or 0.0
        return max(self.cfg.QPS_FACTOR * base, self.cfg.QPS_MIN)

    # ---- 판정 ----
    def judge(self, stats, learn: bool = True) -> dict:
        """결과: {"anomalous": 이번 판정, "detected": 연속 기준 충족, "reasons": [...]}"""
        if stats is None:
            return {"anomalous": False, "detected": False, "reasons": []}
        if self.learning(stats["t"]):
            self._learn(stats, alpha=None)
            return {"anomalous": False, "detected": False, "reasons": ["평소 값 배우는 중"]}
        reasons = []
        hi_qps = stats["qps"] >= self.threshold_qps()
        hi_nx = stats["nx_ratio"] >= self.cfg.NX_RATIO_MIN
        if hi_qps:
            reasons.append("질문 수 %.0f/초 ≥ 기준 %.0f/초" % (stats["qps"], self.threshold_qps()))
        if hi_nx:
            reasons.append("없는 이름 비율 %.0f%% ≥ %.0f%%" % (stats["nx_ratio"] * 100, self.cfg.NX_RATIO_MIN * 100))
        anomalous = hi_qps and hi_nx
        self.streak = self.streak + 1 if anomalous else 0
        if not anomalous and not hi_qps and not hi_nx and learn:   # 폭주가 막 시작될 때(평균이 아직 기준 아래)도 배우지 않음
            self._learn(stats, alpha=0.05)
        return {"anomalous": anomalous, "detected": self.streak >= self.cfg.CONSECUTIVE, "reasons": reasons}

    def _learn(self, stats, alpha) -> None:
        if self.base_qps is None:
            self.base_qps, self.base_nx = stats["qps"], stats["nx_rate"]
            return
        a = 0.3 if alpha is None else alpha   # 배우는 동안은 빨리, 그 뒤로는 천천히
        self.base_qps = (1 - a) * self.base_qps + a * stats["qps"]
        self.base_nx = (1 - a) * self.base_nx + a * stats["nx_rate"]

    def reset_streak(self) -> None:
        self.streak = 0


def candidates(counts: dict, top: int = 3) -> list:
    """출발지별 질문 수 → 후보 SRC_1, SRC_2 ... (많은 순). AI는 이 이름표로만 고른다."""
    total = sum(counts.values())
    if total <= 0:
        return []
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:top]
    return [{"id": "SRC_%d" % (i + 1), "ip": ip, "count": n, "share": n / total,
             "name": config.host_name(ip)} for i, (ip, n) in enumerate(ranked)]
