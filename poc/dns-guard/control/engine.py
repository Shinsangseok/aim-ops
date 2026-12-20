"""관제 흐름: 탐지 → 분석 → 안전 검사 → 사람 승인 → 차단 → 복구 확인 → 재확인·해제, 모두 감사 로그.

상태
  NORMAL            평소. 숫자를 보며 평소 값을 배운다
  PENDING_APPROVAL  대응안이 안전 검사를 통과해 사람 승인 대기
  VERIFYING         차단 후 복구 확인 중 (60초 한도)
  RECOVERED         복구 확인 통과. 차단은 기한까지 유지
  PENDING_EXTEND    만료 1분 전 재확인에서 막힌 질문이 계속 → 연장 승인 대기
  NEEDS_OPERATOR    실행할 대응안 없음 / 사람이 거부 / 복구 확인 실패 → 사람이 판단
"""
from __future__ import annotations

import threading
from collections import deque

from . import ai as ai_mod
from . import config, safety, verify
from .analyzer import analyze
from .detector import Detector, candidates
from .text import KIND_KO, describe

STATE_KO = {
    "NORMAL": "정상 감시 중",
    "PENDING_APPROVAL": "사람 승인 대기",
    "VERIFYING": "복구 확인 중",
    "RECOVERED": "복구 확인됨 (차단 유지 중)",
    "PENDING_EXTEND": "차단 연장 승인 대기",
    "NEEDS_OPERATOR": "운영자 판단 필요",
}


class Engine:
    def __init__(self, clock, source, blocker, ai, audit, injector=None, cfg=config):
        self.clock, self.source, self.blocker, self.ai = clock, source, blocker, ai
        self.audit, self.injector, self.cfg = audit, injector, cfg
        self.lock = threading.RLock()
        self.det = Detector(cfg)
        self.state = "NORMAL"
        self.incident = 0
        self._reset_incident()
        self.last = {}                     # 화면용 마지막 숫자
        self.hits_hist = deque(maxlen=64)  # (t, 막힌 수)

    def _reset_incident(self):
        self.cands = []
        self.analysis = None
        self.safety_results = None
        self.chosen = None
        self.ai_job = None
        self.ai_sources = None
        self.ai_result = None
        self.block = None
        self.verifier = None
        self.checks = None
        self.recheck_done = False
        self.times = {}
        self.need_reason = None

    # ------------------------------------------------------------------
    def ev(self, kind: str, data: dict, actor: str = "system") -> None:
        self.audit.event(self.clock.now(), self.incident or None, kind, actor, data)

    def _set(self, state: str, why: str = "") -> None:
        if state != self.state:
            self.ev("STATE", {"from": self.state, "to": state, "to_ko": STATE_KO[state], "why": why})
            self.state = state

    # ------------------------------------------------------------------
    def tick(self) -> None:
        with self.lock:
            now = self.clock.now()
            try:
                counters = self.source.counters()
                src = self.source.sources(self.cfg.WINDOW_SEC)
                probes = self.source.probe(self.cfg.PROBE_NAMES)
                hits = self.blocker.hits()
            except Exception as exc:   # 읽기 실패: 이번 회차는 판단하지 않는다
                self.ev("READ_ERROR", {"error": str(exc)[:200]})
                return
            self.hits_hist.append((now, hits))
            stats = self.det.update(now, counters)
            j = self.det.judge(stats, learn=(self.state == "NORMAL"))
            self._poll_ai(now)

            if self.state == "NORMAL" and j["detected"]:
                self._on_detect(now, stats, j, src)
            elif self.state == "VERIFYING":
                self._on_verify(now, stats, src, probes, hits)
            if self.block:
                self._on_block_timer(now)

            self._record(now, stats, src, probes, hits, j)

    # ---- 탐지 → 분석 → 안전 검사 → (AI 교차 확인 시작) ----
    def _on_detect(self, now, stats, j, src):
        self._reset_incident()
        self.incident += 1
        self.times["detected"] = now
        self.cands = candidates(src["counts"])
        self.ev("DETECTED", {"reasons": j["reasons"], "qps": round(stats["qps"]),
                             "nx_ratio": round(stats["nx_ratio"], 3),
                             "base_qps": round(self.det.base_qps or 0)})
        self.analysis = analyze(stats, self.det.base_qps, self.det.base_nx, self.cands, src["names"])
        self.ev("ANALYZED", {"summary": self.analysis["summary"],
                             "rule": {k: self.analysis[k] for k in ("attack", "source", "action")},
                             "evidence": self.analysis["evidence"],
                             "proposals": [p["label"] for p in self.analysis["proposals"]]})
        self.chosen, self.safety_results = safety.pick(self.analysis["proposals"], self.cands, self.cfg)
        self.ev("SAFETY", {"results": [{"rank": r["rank"], "label": r["label"], "ok": r["ok"],
                                        "reason": r["reason"]} for r in self.safety_results]})
        prompt, self.ai_sources = ai_mod.build_prompt(self.analysis)
        if hasattr(self.ai, "rule"):
            self.ai.rule = {k: self.analysis[k] for k in ("attack", "source", "action")}
        self.ai_job = self.ai.start(prompt, now)
        self.ev("AI_ASKED", {"ai": self.ai.name, "model": getattr(self.ai, "model", None),
                             "prompt_version": ai_mod.PROMPT_VERSION, "prompt": prompt})
        if self.chosen:
            self._set("PENDING_APPROVAL", "안전 검사 통과: " + self.chosen["label"])
        else:
            self.need_reason = "안전 검사를 통과한 실행 대응안 없음"
            self._set("NEEDS_OPERATOR", self.need_reason)

    def _poll_ai(self, now):
        if not self.ai_job or self.ai_result:
            return
        r = self.ai_job.poll(now)
        if r is None:
            return
        ans = ai_mod.parse_answer(r["raw"], self.ai_sources) if r["raw"] is not None else None
        rule = {k: self.analysis[k] for k in ("attack", "source", "action")}
        cmp = ai_mod.compare(rule, ans, answered=r["raw"] is not None)
        self.ai_result = {**cmp, "answer": ans, "elapsed": round(r["elapsed"] or 0, 1),
                          "error": r["error"], "raw": (r["raw"] or "")[:500]}
        self.ev("AI_RESULT", self.ai_result)

    # ---- 사람의 버튼 ----
    def approve(self, operator: str) -> dict:
        with self.lock:
            now = self.clock.now()
            if self.state == "PENDING_APPROVAL":
                return self._do_block(now, operator)
            if self.state == "PENDING_EXTEND":
                return self._do_extend(now, operator)
            return {"ok": False, "error": "승인할 것이 없음 (%s)" % STATE_KO[self.state]}

    def reject(self, operator: str) -> dict:
        with self.lock:
            if self.state == "PENDING_APPROVAL":
                self.ev("REJECTED", {"proposal": self.chosen["label"]}, actor=operator)
                self.need_reason = "사람이 대응안을 거부함"
                self._set("NEEDS_OPERATOR", self.need_reason)
                return {"ok": True}
            if self.state == "PENDING_EXTEND":
                self.ev("EXTEND_REJECTED", {}, actor=operator)
                self._set("RECOVERED", "연장 거부 → 기한에 해제")
                return {"ok": True}
            return {"ok": False, "error": "거부할 것이 없음"}

    def unblock(self, operator: str) -> dict:
        with self.lock:
            if not self.block:
                return {"ok": False, "error": "차단 중인 대상 없음"}
            ip = self.block["ip"]
            try:
                self.blocker.unblock(ip)
            except Exception as exc:
                self.ev("UNBLOCK_ERROR", {"ip": ip, "error": str(exc)[:200]}, actor=operator)
                return {"ok": False, "error": "해제 실패"}
            self.ev("UNBLOCKED", {"ip": ip, "name": config.host_name(ip)}, actor=operator)
            self.block = None
            if self.state in ("VERIFYING", "PENDING_EXTEND"):
                self.need_reason = "복구 확인 전에 사람이 차단을 풀었음"
                self._set("NEEDS_OPERATOR", self.need_reason)
            elif self.state == "RECOVERED":
                self._close("사람이 차단 해제")
            return {"ok": True}

    def close(self, operator: str) -> dict:
        """운영자 판단 필요 상태를 사람이 끝낸다. 복구 확인이 안 됐으면 '확인 안 됨'으로 남긴다."""
        with self.lock:
            if self.state != "NEEDS_OPERATOR":
                return {"ok": False, "error": "끝낼 사건 없음"}
            self.ev("CLOSED_BY_OPERATOR", {"verified": False, "note": "복구 확인 없이 사람이 종료"}, actor=operator)
            self._close("사람이 종료 (복구 확인 안 됨)")
            return {"ok": True}

    def inject(self, operator: str) -> dict:
        """미리 정한 장애 하나만: server-ci 역할의 무작위 이름 폭주, 최대 120초."""
        with self.lock:
            if not self.injector:
                return {"ok": False, "error": "장애 주입기 없음"}
            if self.state != "NORMAL" or self.det.learning(self.clock.now()):
                return {"ok": False, "error": "평소 상태에서만 (평소 값 배우는 중이면 잠시 뒤)"}
            res = self.injector.start()
            self.ev("INJECT", {"scenario": "server-ci 역할 무작위 이름 폭주", "max_sec": 120,
                               "target": config.LAB_DNS}, actor=operator)
            return res

    def stop_inject(self, operator: str) -> dict:
        with self.lock:
            if not self.injector:
                return {"ok": False, "error": "장애 주입기 없음"}
            res = self.injector.stop()
            self.ev("INJECT_STOP", {}, actor=operator)
            return res

    # ---- 차단 ----
    def _do_block(self, now, operator):
        p = self.chosen
        again = safety.check(p, self.cands, self.cfg)    # 실행 직전에 한 번 더
        if not again["ok"]:
            self.ev("SAFETY_RECHECK_FAILED", {"reason": again["reason"]}, actor=operator)
            self.need_reason = "실행 직전 안전 검사 실패: " + again["reason"]
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        ip, ttl = p["ip"], int(p["ttl"])
        ai_status = self.ai_result["status"] if self.ai_result else "PENDING"
        self.ev("APPROVED", {"proposal": p["label"], "ai_at_approval": ai_status}, actor=operator)
        hits0 = self.blocker.hits()
        try:
            self.blocker.block(ip, ttl)
        except Exception as exc:
            self.ev("BLOCK_ERROR", {"ip": ip, "error": str(exc)[:200]})
            self.need_reason = "차단 명령 실패"
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        self.times["approved"] = now
        self.block = {"ip": ip, "target": p["target"], "first": now, "expires": now + ttl, "hits0": hits0}
        self.ev("BLOCKED", {"ip": ip, "name": config.host_name(ip), "ttl": ttl})
        self.verifier = verify.Verifier(now, self.cfg)
        self._set("VERIFYING", "차단 실행 → 숫자로 복구 확인")
        return {"ok": True}

    def _do_extend(self, now, operator):
        b = self.block
        left_total = b["first"] + self.cfg.MAX_BLOCK_TTL_SEC - now
        ttl = int(min(self.cfg.BLOCK_TTL_SEC, left_total))
        p = {"action": "BLOCK_SRC", "target": b["target"], "ip": b["ip"], "ttl": ttl}
        again = safety.check(p, self.cands, self.cfg)
        if not again["ok"] or ttl <= 0:
            self.need_reason = "연장 안전 검사 실패: " + (again["reason"] or "최대 기한 도달")
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        try:
            self.blocker.block(b["ip"], ttl)
        except Exception as exc:
            self.ev("BLOCK_ERROR", {"ip": b["ip"], "error": str(exc)[:200]})
            return {"ok": False, "error": "연장 명령 실패"}
        b["expires"] = now + ttl
        self.recheck_done = False
        self.ev("EXTENDED", {"ip": b["ip"], "ttl": ttl,
                             "total_sec": round(b["expires"] - b["first"])}, actor=operator)
        self._set("RECOVERED", "차단 연장")
        return {"ok": True}

    # ---- 복구 확인 ----
    def _on_verify(self, now, stats, src, probes, hits):
        b = self.block
        self.checks = verify.checks(b["ip"], b["hits0"], hits, src["counts"], stats, self.det.base_nx, probes, self.cfg)
        r = self.verifier.step(now, self.checks)
        if r == "PASS":
            self.times["recovered"] = now
            self.ev("RECOVERED", {"checks": self.checks,
                                  "detect_to_recover_sec": round(now - self.times["detected"], 1),
                                  "block_to_recover_sec": round(now - self.times["approved"], 1)})
            self._set("RECOVERED", "복구 확인 3가지 10초 유지")
        elif r == "FAIL":
            self.ev("VERIFY_FAILED", {"checks": self.checks})
            self.need_reason = "복구 확인 실패 (%d초 안에 통과 못 함)" % self.cfg.VERIFY_TIMEOUT_SEC
            self._set("NEEDS_OPERATOR", self.need_reason)

    # ---- 만료 1분 전 재확인, 만료 ----
    def _hits_rising(self, now) -> int:
        old = [h for t, h in self.hits_hist if t <= now - self.cfg.WINDOW_SEC]
        if not old:
            return 0
        return self.hits_hist[-1][1] - old[-1]

    def _on_block_timer(self, now):
        b = self.block
        if now >= b["expires"]:
            self.ev("EXPIRED", {"ip": b["ip"], "total_sec": round(b["expires"] - b["first"])})
            self.block = None
            if self.state in ("RECOVERED", "PENDING_EXTEND"):
                self._close("차단 기한 만료 → 자동 해제")
            return
        if self.state == "RECOVERED" and not self.recheck_done and now >= b["expires"] - self.cfg.RECHECK_BEFORE_SEC:
            self.recheck_done = True
            rate = self._hits_rising(now) / self.cfg.WINDOW_SEC
            can_extend = (b["expires"] - b["first"]) < self.cfg.MAX_BLOCK_TTL_SEC
            info = {"blocked_qps": round(rate), "flood_qps": self.cfg.RECHECK_FLOOD_QPS}
            if rate < self.cfg.RECHECK_FLOOD_QPS:
                self.ev("RECHECK", {**info, "result": "폭주 멈춤 → 예정대로 해제"})
            elif can_extend:
                self.ev("RECHECK", {**info, "result": "막힌 폭주 계속 → 연장 제안"})
                self._set("PENDING_EXTEND", "막힌 폭주가 계속 들어옴")
            else:
                self.ev("RECHECK", {**info, "result": "최대 15분 도달 → 사람 판단"})
                self.need_reason = "최대 차단 기한 도달, 공격 계속 → 격리 필요"
                self._set("NEEDS_OPERATOR", self.need_reason)

    def _close(self, why: str):
        self.ev("INCIDENT_CLOSED", {"why": why, "verified": "recovered" in self.times})
        self._set("NORMAL", why)
        self.det.reset_streak()

    # ---- 기록과 화면 ----
    def _record(self, now, stats, src, probes, hits, j):
        total = sum(src["counts"].values()) or 1
        shares = {ip: round(n / total, 3) for ip, n in sorted(src["counts"].items(), key=lambda kv: -kv[1])[:4]}
        oks = [p for p in probes if p["ok"]]
        row = {"t": round(now, 1), "state": self.state,
               "qps": round(stats["qps"]) if stats else None,
               "nx_rate": round(stats["nx_rate"]) if stats else None,
               "nx_ratio": round(stats["nx_ratio"], 3) if stats else None,
               "base_qps": round(self.det.base_qps, 1) if self.det.base_qps is not None else None,
               "shares": shares,
               "probe_ok": "%d/%d" % (len(oks), len(probes)),
               "probe_ms": round(sum(p["ms"] for p in oks) / len(oks), 1) if oks else None,
               "blocked_hits": hits, "anomalous": j["anomalous"]}
        self.last = row
        self.audit.tick(row)

    def snapshot(self) -> dict:
        with self.lock:
            now = self.clock.now()
            block = None
            if self.block:
                block = {"ip": self.block["ip"], "name": config.host_name(self.block["ip"]),
                         "left_sec": max(0, round(self.block["expires"] - now)),
                         "total_sec": round(self.block["expires"] - self.block["first"])}
            return {
                "now": round(now, 1), "state": self.state, "state_ko": STATE_KO[self.state],
                "learning": self.det.learning(now), "incident": self.incident,
                "last": self.last, "threshold_qps": round(self.det.threshold_qps()),
                "analysis": self.analysis and {k: self.analysis[k] for k in ("summary", "evidence")},
                "safety": self.safety_results and [{k: r[k] for k in ("rank", "label", "ok", "reason")}
                                                   for r in self.safety_results],
                "chosen": self.chosen and self.chosen["label"],
                "ai": self.ai_result, "block": block, "checks": self.checks,
                "need_reason": self.need_reason if self.state == "NEEDS_OPERATOR" else None,
                "events": [{"t": e["t"], "kind": KIND_KO.get(e["kind"], e["kind"]), "actor": e["actor"],
                            "text": describe(e)} for e in self.audit.events[-25:] if e["kind"] != "AI_ASKED"],
                "can_inject": self.injector is not None,
            }

    def run(self, stop: threading.Event, until: float | None = None) -> None:
        while not stop.is_set():
            self.tick()
            if until is not None and self.clock.now() >= until:
                break
            self.clock.sleep(self.cfg.POLL_SEC)
