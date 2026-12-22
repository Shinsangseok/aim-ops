"""관제 흐름: 탐지 → 분석 → 안전 검사 → 사람 승인 → 대응 → 복구 확인 → 재확인·해제, 모두 감사 로그.

대응은 출발지 하나에 기한을 둔 속도 제한(기본) 또는 차단(--block). 12-21 결정:
영향이 적은 쪽(속도 제한)을 기본으로, 완전 차단은 옵션으로 남김. 격리(서버를 망에서 뺌)는 담당자가 프로그램 밖에서 판단.
아래와 코드의 '차단'(block)은 두 방식을 함께 부르는 이름이다.

상태
  NORMAL            평소. 숫자를 보며 베이스라인(평소 평균)을 고쳐 간다
  PENDING_APPROVAL  대응안이 안전 검사를 통과해 사람 승인 대기
  VERIFYING         차단 후 복구 확인 중 (60초 한도)
  RECOVERED         복구 확인 통과. 차단은 기한까지 유지
  PENDING_EXTEND    만료 1분 전 재확인에서 막힌 쿼리가 계속 → 연장 승인 대기
  NEEDS_OPERATOR    실행할 대응안 없음 / 사람이 거부 / 복구 확인 실패 → 사람이 판단

승인 대기 중 폭주가 10초 넘게 멈추면 승인은 거절하고(멈춘 서버를 막지 않음), 사람이 '사건 종료'로 끝낸다.
전환 시험(12-22): 평소 상태에서 사람이 단추를 누르면, 주 DNS가 관제 안 "시험 사용자"의 질문만 잠깐 버리고
시험 사용자가 예비 DNS로 넘어가 답을 받는지 숫자로 본다. 사건이 아니라서 상태는 NORMAL 그대로다.
사건이 끝나면 기록에서 사실 표를 뽑고, AI가 있으면 인계 메모 초안을 쓰게 한다 (memo.py).
"""
from __future__ import annotations

import threading
from collections import deque

from . import ai as ai_mod
from . import config, safety, verify
from . import memo as memo_mod
from .analyzer import analyze
from .detector import Detector, candidates
from .text import ACT_KO, describe, kind_ko

STATE_KO = {
    "NORMAL": "정상 감시 중",
    "PENDING_APPROVAL": "사람 승인 대기",
    "VERIFYING": "복구 확인 중",
    "RECOVERED": "복구 확인됨 (대응 유지 중)",
    "PENDING_EXTEND": "대응 연장 승인 대기",
    "NEEDS_OPERATOR": "운영자 판단 필요",
}


class Engine:
    def __init__(self, clock, source, blocker, ai, audit, injector=None, cfg=config, standby=None, tester=None):
        """clock·source·blocker·ai·injector는 바꿔 끼울 수 있다: 실제(main.py) 또는 가짜(sim.py, 시험).
        standby: 예비 DNS 읽기(sources.StandbySource / FakeStandby). None이면 예비 없음(한 대 구조).
        tester: 전환 시험의 시험 사용자(sources.FailoverClient / FakeTester). None이면 전환 시험 단추 없음."""
        self.clock, self.source, self.blocker, self.ai = clock, source, blocker, ai
        self.ai_on = getattr(ai, "name", "") != "off"   # --no-ai: AI를 부르지도, 화면·기록에 AI 줄을 남기지도 않음 (12-21 AI 보류 결정)
        self.audit, self.injector, self.cfg = audit, injector, cfg
        self.lock = threading.RLock()
        self.det = Detector(cfg)
        self.state = "NORMAL"
        self.incident = 0
        self._reset_incident()
        self.last = {}                     # 화면용 마지막 숫자
        self.hits_hist = deque(maxlen=64)  # (t, 막힌 수)
        # 예비 DNS (12-21 이중화 계획): 보기만 한다. 탐지·대응 판단에는 쓰지 않는다
        self.standby = standby
        self.sb = None                     # 화면용 예비 DNS 마지막 상태
        self.sb_hist = deque(maxlen=64)    # (t, 관제의 확인 조회를 뺀 누적 쿼리)
        self.sb_serving_since = None       # 예비 DNS에 사용자 쿼리가 들어오기 시작한 시각
        self.probe_each = []               # 화면용: 이름별 마지막 확인 결과 (주 / 예비)
        # 이름 조회가 하나라도 실패한 시간(초). single = 주 DNS만 쓰는 PC, ha = 주·예비를 둘 다 적어 둔 PC
        self.impact = {"single_sec": 0.0, "ha_sec": 0.0}
        self.impact_fresh = True           # 다음 실패가 시작되면 0부터 다시 센다 (사건이 끝났거나 장애를 새로 주입함)
        # 전환 시험 (12-22): 진행 중이거나 마지막으로 끝난 시험 한 건. 탐지·대응 판단에는 쓰지 않는다
        self.tester = tester
        self.ft = None
        # 주 DNS 정지 시연 (12-22): 진행 중이거나 마지막으로 끝난 한 건. cfg.OUTAGE_DEMO가 켜져 있을 때만 쓴다
        self.og = None
        self.last_tick = None
        # 주 DNS가 실제로 멈춤 (12-22): 서버가 꺼지거나 BIND가 멈추면 통계도 못 읽는다. 그래도 조회 확인은 계속해 화면에 보인다
        self.read_error = None             # 주 DNS의 숫자(통계·쿼리 기록)를 못 읽는 이유. 읽히면 None
        self.down_since = None             # 정상 조회가 하나도 안 되기 시작한 시각 (정지 시연 중은 빼고)
        # 사건이 끝난 뒤 사실 표 + AI 인계 메모 초안. 다음 사건이 바로 시작돼도 지우지 않고 끝까지 받는다
        self.memo = None
        self.memo_job = None
        self.memo_facts = None

    def _reset_incident(self):
        """새 사건이 시작될 때 지난 사건의 판단·차단·확인 값을 비운다 (메모는 여기서 안 지움)."""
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
        self.quiet_since = None            # 승인 대기 중 폭주가 멈춘 시각
        self.subsided_logged = False

    # ------------------------------------------------------------------
    def act_ko(self) -> str:
        """지금(또는 설정상) 대응의 한국어 이름: 속도 제한 / 차단. 화면·기록 문구에 쓴다."""
        mode = (self.block or {}).get("mode") or self.cfg.RESPONSE
        return ACT_KO.get(mode, "차단")

    def ev(self, kind: str, data: dict, actor: str = "system", incident=None) -> None:
        """감사 로그에 한 줄. actor = 누른 사람 이름 또는 system. incident를 주면 그 사건 번호로 남긴다."""
        self.audit.event(self.clock.now(), incident or self.incident or None, kind, actor, data)

    def _set(self, state: str, why: str = "") -> None:
        """상태를 바꾸고, 바뀔 때마다 이유와 함께 감사 로그에 남긴다."""
        if state != self.state:
            self.ev("STATE", {"from": self.state, "to": state, "to_ko": STATE_KO[state], "why": why})
            self.state = state

    # ------------------------------------------------------------------
    def tick(self) -> None:
        """2초마다 한 번: 숫자 읽기 → 판정 → 지금 상태에 맞는 일 → 기록. 
        주 DNS의 숫자를 못 읽으면(서버 꺼짐 등) 공격 판정은 쉬고, 두 DNS의 조회 확인만 해서 화면에 보인다."""
        with self.lock:
            now = self.clock.now()
            probes = None
            if self.read_error:        # 지난 회차에 못 읽었으면 조회부터 해 본다 (꺼진 서버의 통계를 매번 기다리지 않게)
                probes = self._probe_primary()
                if not any(p["ok"] for p in probes):
                    self._tick_unreadable(now, probes)
                    return
            try:
                counters = self.source.counters()
                src = self.source.sources(self.cfg.WINDOW_SEC)
                probes = probes or self.source.probe(self.cfg.PROBE_NAMES)
                hits = self.blocker.hits()
            except Exception as exc:   # 숫자를 못 읽음: 공격 판정은 하지 않고 조회 확인만 한다
                if not self.read_error:
                    self.ev("READ_ERROR", {"error": str(exc)[:200]})
                self.read_error = str(exc)[:200] or type(exc).__name__
                self._tick_unreadable(now, probes or self._probe_primary())
                return
            if self.read_error:        # 다시 읽힘: 못 읽은 동안의 빈 구간을 평균에 넣지 않는다 (BIND 누적값도 0부터일 수 있음)
                self.read_error = None
                self.det.hist.clear()
                self.det.reset_streak()
                self.ev("READ_OK", {"primary": config.LAB_DNS})
            self.hits_hist.append((now, hits))
            sb = self._read_standby(now, probes)
            self._watch_primary(now, probes, sb)
            self._count_impact(now, probes, sb)
            self._on_failover(now)
            self._on_outage(now, probes, sb)
            stats = self.det.update(now, counters)
            # 정지 시연 중과 직후에는 주 DNS에 닿는 질문이 0에 가깝다 → 그 값을 평소 값으로 배우지 않는다
            j = self.det.judge(stats, learn=(self.state == "NORMAL" and not self._outage_recent(now)))
            self._poll_ai(now)
            self._poll_memo(now)

            if self.state == "NORMAL" and j["detected"]:
                self._on_detect(now, stats, j, src)
            elif self.state == "PENDING_APPROVAL":
                self._watch_subside(now, stats)
            elif self.state == "VERIFYING":
                self._on_verify(now, stats, src, probes, hits)
            if self.block:
                self._on_block_timer(now)

            self._record(now, stats, src, probes, hits, j, sb)

    # ---- 주 DNS가 실제로 멈춘 경우 (12-22: 서버를 끄자 화면이 끄기 전의 정상 값에 멈춰 있었음) ----
    def _probe_primary(self) -> list:
        """주 DNS에 이름을 묻는다. 묻는 것 자체가 실패해도 "답 없음"으로 본다."""
        try:
            return self.source.probe(self.cfg.PROBE_NAMES)
        except Exception:
            return [{"name": n, "ok": False, "ms": 1000.0} for n in self.cfg.PROBE_NAMES]

    def _tick_unreadable(self, now, probes):
        """주 DNS의 숫자를 못 읽는 회차: 두 DNS의 조회 결과만 새로 적는다. 탐지·승인·복구 판단은 하지 않는다."""
        sb = self._read_standby(now, probes)
        self._watch_primary(now, probes, sb)
        self._count_impact(now, probes, sb)
        self._on_failover(now)
        self._on_outage(now, probes, sb)
        hits = self.hits_hist[-1][1] if self.hits_hist else 0
        self._record(now, None, {"counts": {}}, probes, hits, {"anomalous": False}, sb)

    def _watch_primary(self, now, probes, sb):
        """주 DNS가 이름 전부에 답하지 않기 시작한 때와 다시 전부 답한 때를 기록한다. 정지 시연 중은 시연 기록이 따로 있다."""
        ok = sum(1 for p in probes if p["ok"])
        if self.down_since is None:
            if ok == 0 and not (self.og and self.og["running"]):
                self.down_since = now
                self.impact_fresh = True       # 이름 조회 실패 시간을 이번 장애부터 새로 센다
                self.ev("PRIMARY_DOWN", {"primary": config.LAB_DNS, "probe_ok": "%d/%d" % (ok, len(probes)),
                                         "standby_probe_ok": sb["probe_ok"] if sb else None})
        elif ok == len(probes):
            self.ev("PRIMARY_UP", {"primary": config.LAB_DNS, "down_sec": round(now - self.down_since)})
            self.down_since = None

    # ---- 예비 DNS 보기, 이름 조회 실패 시간 ----
    def _read_standby(self, now, probes):
        """예비 DNS에 같은 확인 조회를 보내고, 통계가 열려 있으면 받은 쿼리 수를 읽는다 (보기만 함).
        예비 쪽 읽기가 실패해도 주 DNS 쪽 판단은 그대로 한다."""
        if not self.standby:
            return None
        ip, names = self.cfg.STANDBY_DNS, self.cfg.PROBE_NAMES
        sent = getattr(self.standby, "sent", 0)        # 지난 회차까지 관제가 보낸 확인 조회 수
        client_qps, err = None, None
        try:
            client = self.standby.counters()["queries"] - sent   # 관제 조회를 뺀 것 = 다른 곳에서 온 쿼리
            self.sb_hist.append((now, client))
            old = [h for h in self.sb_hist if h[0] <= now - self.cfg.WINDOW_SEC]
            t0, c0 = old[-1] if old else self.sb_hist[0]
            if now > t0:
                client_qps = max(0.0, client - c0) / (now - t0)   # 예비 BIND가 다시 켜지면 0부터 → 음수 방지
        except Exception as exc:
            err = str(exc)[:120]
        try:
            res = self.standby.probe(names)
        except Exception:
            res = [{"name": n, "ok": False, "ms": 1000.0} for n in names]
        oks = [p for p in res if p["ok"]]
        prev = self.sb or {}
        cur = {"ip": ip, "name": "예비 DNS", "ok": len(oks) == len(res), "each": [p["ok"] for p in res],
               "probe_ok": "%d/%d" % (len(oks), len(res)),
               "probe_ms": round(sum(p["ms"] for p in oks) / len(oks), 1) if oks else None,
               "client_qps": round(client_qps, 1) if client_qps is not None else None,
               "serving": client_qps is not None and client_qps >= self.cfg.STANDBY_SERVING_QPS,
               "stats_error": err}
        if prev.get("ok", True) and not cur["ok"]:
            self.ev("STANDBY_DOWN", {"ip": ip, "probe_ok": cur["probe_ok"]})
        elif prev and not prev["ok"] and cur["ok"]:
            self.ev("STANDBY_UP", {"ip": ip, "probe_ok": cur["probe_ok"]})
        # 전환 시험 중(끝난 직후 포함)에 들어온 질문은 시험 사용자의 것이라고 기록에 적는다
        test = bool(self.ft and (self.ft["running"] or now - (self.ft["ended"] or 0) < 2 * self.cfg.WINDOW_SEC))
        if cur["serving"] and not prev.get("serving"):
            self.sb_serving_since = now
            self.ev("STANDBY_SERVING", {"ip": ip, "client_qps": cur["client_qps"], "test": test,
                                        "primary_probe_ok": "%d/%d" % (sum(1 for p in probes if p["ok"]), len(probes))})
        elif prev.get("serving") and not cur["serving"]:
            self.ev("STANDBY_IDLE", {"ip": ip, "served_sec": round(now - (self.sb_serving_since or now)), "test": test})
        self.sb = cur
        return cur

    def _count_impact(self, now, probes, sb):
        """이름 조회가 하나라도 실패한 시간을 두 가지로 센다.
        single_sec = 주 DNS만 쓰는 PC가 겪는 시간, ha_sec = 주·예비를 둘 다 적어 둔 PC가 겪는 시간(둘 다 답이 없을 때만).
        관제의 확인 조회(2초마다)로 잰 값이라 2초 단위다. 예비가 없으면 두 값이 같다.
        회차 사이가 길어지면 그 시간만큼 센다 (한도 IMPACT_GAP_MAX_SEC)."""
        dt = min(now - self.last_tick, self.cfg.IMPACT_GAP_MAX_SEC) if self.last_tick is not None else 0.0
        self.last_tick = now
        sb_each = sb["each"] if sb else [False] * len(probes)
        self.probe_each = [{"name": p["name"], "ok": p["ok"], "sb_ok": s if sb else None}
                           for p, s in zip(probes, sb_each)]
        single = any(not p["ok"] for p in probes)
        both = any(not p["ok"] and not s for p, s in zip(probes, sb_each))
        if single and self.impact_fresh:
            self.impact = {"single_sec": 0.0, "ha_sec": 0.0}
            self.impact_fresh = False
        if single:
            self.impact["single_sec"] += dt
        if both:
            self.impact["ha_sec"] += dt

    def _watch_subside(self, now, stats):
        """승인 대기 중 폭주가 멈추면 알린다. 상태는 바꾸지 않음 (판단은 사람이)."""
        if stats is None:
            return
        if stats["qps"] < self.det.threshold_qps():
            if self.quiet_since is None:
                self.quiet_since = now
            if not self.subsided_logged and now - self.quiet_since >= self.cfg.WINDOW_SEC:
                self.subsided_logged = True
                self.ev("ATTACK_SUBSIDED", {"qps": round(stats["qps"]), "quiet_sec": round(now - self.quiet_since)})
        else:
            self.quiet_since = None

    # ---- 탐지 → 분석 → 안전 검사 → (AI 교차 확인 시작) ----
    def _on_detect(self, now, stats, j, src):
        """이상이 2번 연속이면 새 사건: 후보 → 규칙 분석 → 안전 검사 → AI 교차 확인 요청(답은 기다리지 않음)."""
        self._reset_incident()
        self.incident += 1
        self.times["detected"] = now
        self.cands = candidates(src["counts"])
        self.ev("DETECTED", {"reasons": j["reasons"], "qps": round(stats["qps"]),
                             "nx_ratio": round(stats["nx_ratio"], 3),
                             "base_qps": round(self.det.base_qps or 0)})
        self.analysis = analyze(stats, self.det.base_qps, self.det.base_nx, self.cands, src["names"], self.cfg)
        self.ev("ANALYZED", {"summary": self.analysis["summary"],
                             "rule": {k: self.analysis[k] for k in ("attack", "source", "action")},
                             "evidence": self.analysis["evidence"],
                             "proposals": [p["label"] for p in self.analysis["proposals"]]})
        self.chosen, self.safety_results = safety.pick(self.analysis["proposals"], self.cands, self.cfg)
        self.ev("SAFETY", {"results": [{"rank": r["rank"], "label": r["label"], "action": r["action"],
                                        "ok": r["ok"], "reason": r["reason"]} for r in self.safety_results]})
        if self.ai_on:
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
        """AI 답이 왔는지 본다. 답은 형식 검사 후 규칙 판단과 비교만 하고, 대응안은 바꾸지 않는다."""
        if not self.ai_job or self.ai_result:
            return
        r = self.ai_job.poll(now)
        if r is None:
            return
        ans = ai_mod.parse_answer(r["raw"], self.ai_sources) if r["raw"] is not None else None
        rule = {k: self.analysis[k] for k in ("attack", "source", "action")}
        if getattr(self.ai, "name", "") == "off":
            cmp = {"status": "OFF", "text": "AI 끔 (--no-ai) → 규칙 판단으로 진행"}
        else:
            cmp = ai_mod.compare(rule, ans, answered=r["raw"] is not None)
        self.ai_result = {**cmp, "answer": ans, "elapsed": round(r["elapsed"] or 0, 1),
                          "error": r["error"], "raw": (r["raw"] or "")[:500]}
        self.ev("AI_RESULT", self.ai_result)

    # ---- 사람의 버튼 ----
    def approve(self, operator: str) -> dict:
        """승인 버튼: 차단 승인 또는 연장 승인. 폭주가 이미 멈췄으면 거절한다."""
        with self.lock:
            now = self.clock.now()
            if self.state == "PENDING_APPROVAL":
                q = self._quiet_sec(now)
                if q is not None and q >= self.cfg.WINDOW_SEC:
                    # 멈춘 폭주는 막지 않는다: 지금 막으면 그 서버의 정상 쿼리만 막힘 (12-20 실측)
                    reason = "폭주가 %d초째 멈춰 있어 대응하지 않음 (멈춘 서버에 걸 이유 없음)" % q
                    self.ev("APPROVE_REFUSED", {"reason": reason, "quiet_sec": q}, actor=operator)
                    return {"ok": False, "error": reason}
                return self._do_block(now, operator)
            if self.state == "PENDING_EXTEND":
                return self._do_extend(now, operator)
            return {"ok": False, "error": "승인할 것이 없음 (%s)" % STATE_KO[self.state]}

    def reject(self, operator: str) -> dict:
        """거부 버튼: 차단 제안을 거부하면 운영자 판단 필요, 연장을 거부하면 기한에 해제."""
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
        """차단 해제 버튼: 풀기 직전 막히던 양을 함께 남긴다 (폭주 중에 풀었는지 나중에 알 수 있게)."""
        with self.lock:
            if not self.block:
                return {"ok": False, "error": "차단 중인 대상 없음"}
            ip = self.block["ip"]
            act = self.act_ko()
            rate = round(self._hits_rising(self.clock.now()) / self.cfg.WINDOW_SEC)   # 풀기 직전 막히던 쿼리 (초당)
            try:
                self.blocker.unblock(ip)
            except Exception as exc:
                self.ev("UNBLOCK_ERROR", {"ip": ip, "error": str(exc)[:200]}, actor=operator)
                return {"ok": False, "error": "해제 실패"}
            self.ev("UNBLOCKED", {"ip": ip, "name": config.host_name(ip), "blocked_qps": rate,
                                  "flood_qps": self.cfg.RECHECK_FLOOD_QPS, "act_ko": act}, actor=operator)
            self.block = None
            if self.state in ("VERIFYING", "PENDING_EXTEND"):
                self.need_reason = "복구 확인 전에 사람이 %s을 풀었음" % act
                self._set("NEEDS_OPERATOR", self.need_reason)
            elif self.state == "RECOVERED":
                self._close("사람이 %s 해제" % act)
            return {"ok": True}

    def close(self, operator: str) -> dict:
        """운영자 판단 필요 상태, 또는 승인 대기 중 폭주가 스스로 멈춘 사건을 사람이 끝낸다."""
        with self.lock:
            q = self._quiet_sec(self.clock.now())
            if self.state == "PENDING_APPROVAL" and q is not None and q >= self.cfg.WINDOW_SEC:
                self.ev("CLOSED_BY_OPERATOR", {"verified": False, "note": "폭주가 스스로 멈춰 조치 없이 종료",
                                               "quiet_sec": q}, actor=operator)
                self._close("폭주가 스스로 멈춤 → 조치 없이 종료")
                return {"ok": True}
            if self.state != "NEEDS_OPERATOR":
                return {"ok": False, "error": "끝낼 사건 없음"}
            self.ev("CLOSED_BY_OPERATOR", {"verified": False, "note": "복구 확인 없이 사람이 종료"}, actor=operator)
            self._close("사람이 종료 (복구 확인 안 됨)")
            return {"ok": True}

    def inject(self, operator: str) -> dict:
        """미리 정한 장애 하나만: server-ci 역할의 랜덤 서브도메인 공격, 최대 120초."""
        with self.lock:
            if not self.injector:
                return {"ok": False, "error": "장애 주입기 없음"}
            if self.state != "NORMAL" or self.det.learning(self.clock.now()):
                return {"ok": False, "error": "평소 상태에서만 (베이스라인 측정 중이면 잠시 뒤)"}
            if self.og and self.og["running"]:
                return {"ok": False, "error": "주 DNS 정지 시연이 진행 중"}
            # 공격 서버에 보낸 명령이 실패할 수 있다 (앞의 공격이 아직 나가는 중, SSH가 늦음 등).
            # 12-22: 예전에는 그 오류가 그대로 새어 나가 화면 서버가 답을 못 했고, 화면에는 "관제 프로그램에 연결 안 됨"으로 보였다.
            try:
                res = self.injector.start()
            except Exception as exc:
                busy = "이미 실행 중" in str(exc)
                msg = ("공격 질문이 이미 나가는 중 (최대 120초). 끝난 뒤 다시 누르거나 '장애 중지'를 먼저 누르세요" if busy
                       else "공격 서버에 시작 명령 실패 (잠시 뒤 다시)")
                self.ev("INJECT_ERROR", {"error": msg, "detail": str(exc)[:160]}, actor=operator)
                return {"ok": False, "error": msg}
            self.impact = {"single_sec": 0.0, "ha_sec": 0.0}   # 새 시연: 실패 시간을 0부터
            self.impact_fresh = True
            self.ev("INJECT", {"scenario": "%s의 랜덤 서브도메인 공격" % config.host_name(config.CI_ROLE), "max_sec": 120,
                               "target": config.LAB_DNS}, actor=operator)
            return res

    def stop_inject(self, operator: str) -> dict:
        """장애 중지 버튼: 120초가 되기 전에 공격 발생기를 끈다."""
        with self.lock:
            if not self.injector:
                return {"ok": False, "error": "장애 주입기 없음"}
            try:
                res = self.injector.stop()
            except Exception as exc:        # 못 멈췄어도 공격은 최대 120초 뒤 스스로 끝난다
                msg = "공격 서버에 중지 명령 실패 (공격은 최대 120초 뒤 스스로 끝남)"
                self.ev("INJECT_ERROR", {"error": msg, "detail": str(exc)[:160]}, actor=operator)
                return {"ok": False, "error": msg}
            self.ev("INJECT_STOP", {}, actor=operator)
            return res

    # ---- 전환 시험 (예비 DNS로 넘어가는지 실제로 확인) ----
    def failover_test(self, operator: str) -> dict:
        """전환 시험 단추: 주 DNS가 시험 사용자의 질문만 잠깐 버리게 하고, 시험 사용자를 돌린다.
        운영 DNS는 멈추지 않는다. 버리는 대상(관제 주소 + 시험용 출발 포트)은 주 DNS 쪽에 고정돼 있다."""
        with self.lock:
            now = self.clock.now()
            if not self.tester or not self.standby or not hasattr(self.blocker, "cut"):
                return {"ok": False, "error": "전환 시험을 쓸 수 없음 (예비 DNS 없이 켬)"}
            if self.ft and self.ft["running"]:
                return {"ok": False, "error": "전환 시험이 이미 진행 중"}
            if self.og and self.og["running"]:
                return {"ok": False, "error": "주 DNS 정지 시연이 진행 중"}
            if self.state != "NORMAL" or self.det.learning(now):
                return {"ok": False, "error": "평소 상태에서만 (사건 처리 중이거나 평소 값 측정 중이면 잠시 뒤)"}
            if not (self.sb and self.sb["ok"]):
                return {"ok": False, "error": "예비 DNS가 응답하지 않아 시험하지 않음"}
            cut, tail = int(self.cfg.FAILOVER_CUT_SEC), int(self.cfg.FAILOVER_TAIL_SEC)
            try:
                res = self.blocker.cut(cut)
            except Exception as exc:
                self.ev("FAILOVER_ERROR", {"error": "주 DNS에 시험 명령 실패: " + str(exc)[:160]}, actor=operator)
                return {"ok": False, "error": "주 DNS에 시험 명령 실패"}
            self.tester.start(cut + tail)
            self.ft = {"running": True, "started": now, "cut_until": now + cut, "end": now + cut + tail,
                       "cut_sec": cut, "hits0": res.get("packets"), "switched": False, "returned": False,
                       "stats": self.tester.stats(), "ended": None, "dropped": None, "why": None}
            self.ev("FAILOVER_TEST", {"primary": config.LAB_DNS, "standby": self.cfg.STANDBY_DNS, "cut_sec": cut,
                                      "sport": self.cfg.FAILOVER_SPORT,
                                      "timeout_sec": self.cfg.FAILOVER_TIMEOUT_SEC}, actor=operator)
            return {"ok": True}

    def failover_stop(self, operator: str) -> dict:
        """시험 중에 누르는 "주 DNS로 바로 복귀" 단추: 주 DNS의 버림을 바로 풀고 시험을 끝낸다 (예비로 계속 가는 것이 아님)."""
        with self.lock:
            if not (self.ft and self.ft["running"]):
                return {"ok": False, "error": "진행 중인 전환 시험 없음"}
            self._finish_failover(self.clock.now(), "사람이 바로 복귀시킴", actor=operator)
            return {"ok": True}

    def _on_failover(self, now):
        """2초마다: 시험 사용자의 결과를 읽어 넘어감·복귀를 기록하고, 다 됐으면 끝낸다."""
        ft = self.ft
        if not ft or not ft["running"]:
            return
        st = ft["stats"] = self.tester.stats()
        if not ft["switched"] and st["via_standby"] > 0:
            ft["switched"] = True
            self.ev("FAILOVER_SWITCHED", {"standby": self.cfg.STANDBY_DNS, "switch_ms": st["switch_ms"],
                                          "timeout_sec": self.cfg.FAILOVER_TIMEOUT_SEC})
        if not ft["returned"] and st["returned"] > 0:
            ft["returned"] = True
            self.ev("FAILOVER_RETURNED", {"primary": config.LAB_DNS, "after_sec": round(now - ft["started"])})
        if st["returned"] >= 3:
            self._finish_failover(now, "주 DNS로 복귀 확인")
        elif now >= ft["end"] or not st["running"]:
            self._finish_failover(now, "시험 시간 끝")

    def _finish_failover(self, now, why, actor="system"):
        """시험 사용자를 멈추고, 주 DNS의 버림이 남아 있으면 풀고, 결과 한 줄을 남긴다."""
        ft = self.ft
        self.tester.stop()
        st = self.tester.stats()
        dropped = None
        try:
            res = self.blocker.uncut()          # 기한이 지나 이미 풀렸어도 성공으로 답함
            if res.get("packets") is not None and ft["hits0"] is not None:
                dropped = max(0, int(res["packets"]) - int(ft["hits0"]))
        except Exception as exc:
            self.ev("FAILOVER_ERROR", {"error": "주 DNS의 버림 해제 확인 실패 (기한이 지나면 스스로 풀림): " + str(exc)[:120]})
        ft.update(running=False, ended=now, stats=st, dropped=dropped, why=why)
        self.ev("FAILOVER_DONE", {"total": st["total"], "via_standby": st["via_standby"], "via_primary": st["via_primary"],
                                  "failed": st["failed"], "switch_ms": st["switch_ms"], "returned": st["returned"] > 0,
                                  "dropped": dropped, "sec": round(now - ft["started"]), "why": why,
                                  "error": st.get("error")}, actor=actor)

    def _failover_view(self, now):
        """화면용 전환 시험 상태. 시험 사용자가 없으면 None (단추를 숨김)."""
        if not self.tester or not self.standby:
            return None
        ft = self.ft
        view = {"running": False, "cut_sec": int(self.cfg.FAILOVER_CUT_SEC), "sport": self.cfg.FAILOVER_SPORT,
                "timeout_sec": self.cfg.FAILOVER_TIMEOUT_SEC}
        if not ft:
            return view
        st = self.tester.stats() if ft["running"] else ft["stats"]
        left = max(0, round(ft["cut_until"] - now))
        view.update(running=ft["running"], started=ft["started"], ended=ft["ended"],
                    phase=None if not ft["running"] else "cut" if left > 0 and not st["returned"] else "return",
                    left_sec=left if ft["running"] else 0,
                    total=st["total"], via_primary=st["via_primary"], via_standby=st["via_standby"],
                    failed=st["failed"], returned=st["returned"], switch_ms=st["switch_ms"], last=st["last"],
                    error=st.get("error"), dropped=ft["dropped"], why=ft["why"])
        return view

    # ---- 주 DNS 정지 시연 (팀 전체가 예비 DNS로 넘어가는지 실제로 확인) ----
    def outage_test(self, operator: str) -> dict:
        """"주 DNS 정지" 단추: 주 DNS가 모든 DNS 질문을 잠깐 버리게 한다 (BIND는 켜 둠).
        전환 시험과 달리 운영에 영향이 있다. 사람의 승인 단추는 없다: 넘어가는 것은 묻는 쪽(PC, 파드)이 스스로 한다.
        조건: 설정으로 켜져 있음, 평소 상태, 주 DNS와 예비 DNS가 모든 이름에 답하는 중."""
        with self.lock:
            now = self.clock.now()
            if not getattr(self.cfg, "OUTAGE_DEMO", False) or not self.standby or not hasattr(self.blocker, "outage"):
                return {"ok": False, "error": "주 DNS 정지 시연이 켜져 있지 않음"}
            if self.og and self.og["running"]:
                return {"ok": False, "error": "주 DNS 정지 시연이 이미 진행 중"}
            if self.ft and self.ft["running"]:
                return {"ok": False, "error": "전환 시험이 진행 중"}
            if self.state != "NORMAL" or self.det.learning(now):
                return {"ok": False, "error": "평소 상태에서만 (사건 처리 중이거나 평소 값 측정 중이면 잠시 뒤)"}
            if not (self.sb and self.sb["ok"]):
                return {"ok": False, "error": "예비 DNS가 모든 이름에 답하지 않아 정지하지 않음"}
            if not self.probe_each or any(not p["ok"] for p in self.probe_each):
                return {"ok": False, "error": "주 DNS가 지금 정상이 아니라 정지하지 않음"}
            sec, tail = int(self.cfg.OUTAGE_SEC), int(self.cfg.OUTAGE_TAIL_SEC)
            try:
                res = self.blocker.outage(sec)
            except Exception as exc:
                self.ev("OUTAGE_ERROR", {"error": "주 DNS에 정지 명령 실패: " + str(exc)[:160]}, actor=operator)
                return {"ok": False, "error": "주 DNS에 정지 명령 실패 (주 DNS 쪽에서 켜져 있는지 확인)"}
            self.impact = {"single_sec": 0.0, "ha_sec": 0.0}   # 새 시연: 실패 시간을 0부터
            self.impact_fresh = True
            self.og = {"running": True, "started": now, "cut_until": now + sec, "end": now + sec + tail, "cut_sec": sec,
                       "hits0": res.get("packets"), "released": None, "down": False, "down_after": None,
                       "switched": False, "switch_after": None, "sb_max_qps": None, "sb_bad": 0, "back": 0,
                       "recovered": None, "ended": None, "dropped": None, "why": None, "impact": None}
            self.ev("OUTAGE_TEST", {"primary": config.LAB_DNS, "standby": self.cfg.STANDBY_DNS, "cut_sec": sec}, actor=operator)
            return {"ok": True}

    def outage_stop(self, operator: str) -> dict:
        """정지 중에 누르는 "주 DNS 바로 복구" 단추: 버림을 바로 풀고, 주 DNS가 다시 답하는지 확인하는 단계로 넘어간다."""
        with self.lock:
            og = self.og
            if not (og and og["running"]):
                return {"ok": False, "error": "진행 중인 주 DNS 정지 시연 없음"}
            if og["released"] is not None:
                return {"ok": False, "error": "이미 풀렸음 · 주 DNS 복구 확인 중"}
            now = self.clock.now()
            if now >= og["cut_until"]:
                # 기한이 이미 지났다: 주 DNS에서 스스로 풀린 것이므로 사람이 푼 것으로 기록하지 않는다.
                # 12-22 운영 2회차: 기한 직후(31초)에 이 단추가 눌려 결과가 "사람이 바로 복구시킴"으로 남았다.
                # (관제는 2초마다 보므로, 기한이 지난 뒤 다음 회차까지 잠깐 단추가 눌리는 상태로 남는다)
                self._release_outage(now, None)
                return {"ok": False, "error": "정지 시간이 이미 끝남 · 주 DNS 복구 확인 중"}
            self._release_outage(now, "사람이 바로 복구시킴", actor=operator)
            return {"ok": True}

    def _release_outage(self, now, why, actor="system"):
        """주 DNS의 버림을 푼다 (기한이 지나 이미 풀렸어도 한 번 더 보냄). 실패해도 기한이 지나면 주 DNS에서 스스로 풀린다."""
        og = self.og
        try:
            res = self.blocker.unoutage()
            if res.get("packets") is not None and og["hits0"] is not None:
                og["dropped"] = max(0, int(res["packets"]) - int(og["hits0"]))
        except Exception as exc:
            self.ev("OUTAGE_ERROR", {"error": "주 DNS의 정지 해제 확인 실패 (기한이 지나면 스스로 풀림): " + str(exc)[:120]})
        # 기한으로 풀린 경우(why 없음): 실제로 풀린 때는 주 DNS의 기한(cut_until)이다. 관제가 그것을 본 때(now)가 아니다.
        # 12-22 운영: 회차가 늦어 30초 정지를 33초로 기록했다.
        og["released"] = now if why else min(now, og["cut_until"])
        og["cut_until"] = min(og["cut_until"], now)
        og["end"] = now + int(self.cfg.OUTAGE_TAIL_SEC)
        og["why"] = why or og["why"]
        self.ev("OUTAGE_RELEASED", {"primary": config.LAB_DNS, "after_sec": round(og["released"] - og["started"]),
                                    "why": why or "정지 시간 끝"}, actor=actor)

    def _on_outage(self, now, probes, sb):
        """2초마다: 주 DNS가 답하지 않는 것, 예비 DNS로 질문이 넘어오는 것, 풀린 뒤 주 DNS가 다시 답하는 것을 기록한다."""
        og = self.og
        if not og or not og["running"]:
            return
        p_ok, tot = sum(1 for p in probes if p["ok"]), len(probes)
        if og["released"] is None and now < og["cut_until"]:
            if not og["down"] and p_ok == 0:
                og["down"], og["down_after"] = True, round(now - og["started"], 1)
                self.ev("OUTAGE_DOWN", {"primary": config.LAB_DNS, "probe_ok": "%d/%d" % (p_ok, tot),
                                        "standby_probe_ok": sb["probe_ok"] if sb else None})
            if sb and sb["client_qps"] is not None:
                og["sb_max_qps"] = max(og["sb_max_qps"] or 0.0, sb["client_qps"])
            if sb and sb["serving"] and not og["switched"]:
                og["switched"], og["switch_after"] = True, round(now - og["started"], 1)
                self.ev("OUTAGE_SWITCHED", {"standby": self.cfg.STANDBY_DNS, "client_qps": sb["client_qps"],
                                            "after_sec": round(now - og["started"])})
            if sb and not sb["ok"]:        # 안전장치: 예비 DNS까지 답하지 않으면 기다리지 않고 바로 푼다
                og["sb_bad"] += 1
                self._release_outage(now, "예비 DNS가 답하지 않아 바로 복구")
            return
        if og["released"] is None:         # 정지 시간이 끝남: 주 DNS에서 스스로 풀렸고, 여기서 한 번 더 확실히 푼다
            self._release_outage(now, None)
        og["back"] = og["back"] + 1 if p_ok == tot else 0
        if og["back"] >= 2:
            self._finish_outage(now, True)
        elif now >= og["end"]:
            self._finish_outage(now, False)

    def _finish_outage(self, now, recovered):
        """결과 한 줄을 남기고 끝낸다. recovered=False면 주 DNS가 아직 전부 답하지 않는 것: 화면에 빨갛게 남긴다."""
        og = self.og
        why = (og["why"] or "정지 시간 끝") + (" · 주 DNS 복구 확인" if recovered else " · 주 DNS가 아직 전부 답하지 않음")
        og.update(running=False, ended=now, recovered=recovered, why=why,
                  impact={k: round(v, 1) for k, v in self.impact.items()})
        self.ev("OUTAGE_DONE", {"cut_sec": round(og["released"] - og["started"]), "down": og["down"],
                                "switched": og["switched"], "switch_after": og["switch_after"],
                                "sb_max_qps": og["sb_max_qps"], "sb_bad": og["sb_bad"], "dropped": og["dropped"],
                                "impact_single_sec": og["impact"]["single_sec"], "impact_ha_sec": og["impact"]["ha_sec"],
                                "recovered": recovered, "why": why, "sec": round(now - og["started"])})

    def _outage_recent(self, now) -> bool:
        """정지 시연 중이거나 끝난 지 얼마 안 됐는지 (평균 구간 2번만큼)."""
        og = self.og
        return bool(og and (og["running"] or now - (og["ended"] or 0) < 2 * self.cfg.WINDOW_SEC))

    def _outage_view(self, now):
        """화면용 정지 시연 상태. 설정으로 켜지 않았으면 None (단추를 숨김)."""
        if not getattr(self.cfg, "OUTAGE_DEMO", False) or not self.standby or not hasattr(self.blocker, "outage"):
            return None
        og = self.og
        view = {"running": False, "cut_sec": int(self.cfg.OUTAGE_SEC)}
        if not og:
            return view
        cutting = og["running"] and og["released"] is None
        view.update(running=og["running"], started=og["started"], ended=og["ended"],
                    phase="cut" if cutting else "return" if og["running"] else None,
                    left_sec=max(0, round(og["cut_until"] - now)) if cutting else 0,
                    down=og["down"], down_after=og["down_after"], switched=og["switched"], switch_after=og["switch_after"],
                    sb_max_qps=og["sb_max_qps"], sb_bad=og["sb_bad"], back=og["back"], recovered=og["recovered"],
                    dropped=og["dropped"], why=og["why"],
                    cut_took=round(og["released"] - og["started"]) if og["released"] is not None else None,
                    impact=og["impact"] or {k: round(v, 1) for k, v in self.impact.items()})
        return view

    # ---- 차단 ----
    def _do_block(self, now, operator):
        """안전 검사를 한 번 더 하고 차단 → 복구 확인 시작. 승인 버튼을 눌렀다고 성공으로 치지 않는다."""
        p = self.chosen
        again = safety.check(p, self.cands, self.cfg)    # 실행 직전에 한 번 더
        if not again["ok"]:
            self.ev("SAFETY_RECHECK_FAILED", {"reason": again["reason"]}, actor=operator)
            self.need_reason = "실행 직전 안전 검사 실패: " + again["reason"]
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        ip, ttl, lim = p["ip"], int(p["ttl"]), p.get("limit_qps")
        info = {"proposal": p["label"]}
        if self.ai_on:
            info["ai_at_approval"] = self.ai_result["status"] if self.ai_result else "PENDING"
        self.ev("APPROVED", info, actor=operator)
        try:
            hits0 = self.blocker.hits()
        except Exception:                   # 버려진 수를 못 읽어도 승인은 진행한다 (마지막으로 읽은 값에서 이어 셈)
            hits0 = self.hits_hist[-1][1] if self.hits_hist else 0
        try:
            self.blocker.block(ip, ttl, limit_qps=lim if p["action"] == "LIMIT_SRC" else None)
        except Exception as exc:
            self.ev("BLOCK_ERROR", {"ip": ip, "error": str(exc)[:200], "act_ko": ACT_KO.get(p["action"], "차단")})
            self.need_reason = "%s 명령 실패" % ACT_KO.get(p["action"], "차단")
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        self.times["approved"] = now
        self.block = {"ip": ip, "target": p["target"], "first": now, "expires": now + ttl, "hits0": hits0,
                      "mode": p["action"], "limit_qps": lim if p["action"] == "LIMIT_SRC" else None}
        self.ev("BLOCKED", {"ip": ip, "name": config.host_name(ip), "ttl": ttl,
                            "mode": self.block["mode"], "limit_qps": self.block["limit_qps"], "act_ko": self.act_ko()})
        self.verifier = verify.Verifier(now, self.cfg)
        self._set("VERIFYING", "%s 실행 → 숫자로 복구 확인" % self.act_ko())
        return {"ok": True}

    def _do_extend(self, now, operator):
        """연장은 5분씩, 처음 차단부터 합쳐 최대 15분까지. 연장 때도 안전 검사를 다시 한다."""
        b = self.block
        left_total = b["first"] + self.cfg.MAX_BLOCK_TTL_SEC - now
        ttl = int(min(self.cfg.BLOCK_TTL_SEC, left_total))
        p = {"action": b["mode"], "target": b["target"], "ip": b["ip"], "ttl": ttl, "limit_qps": b["limit_qps"]}
        again = safety.check(p, self.cands, self.cfg)
        if not again["ok"] or ttl <= 0:
            self.need_reason = "연장 안전 검사 실패: " + (again["reason"] or "최대 기한 도달")
            self._set("NEEDS_OPERATOR", self.need_reason)
            return {"ok": False, "error": self.need_reason}
        try:
            self.blocker.block(b["ip"], ttl, limit_qps=b["limit_qps"])
        except Exception as exc:
            self.ev("BLOCK_ERROR", {"ip": b["ip"], "error": str(exc)[:200], "act_ko": self.act_ko()})
            return {"ok": False, "error": "연장 명령 실패"}
        b["expires"] = now + ttl
        self.recheck_done = False
        self.ev("EXTENDED", {"ip": b["ip"], "ttl": ttl, "total_sec": round(b["expires"] - b["first"]),
                             "act_ko": self.act_ko()}, actor=operator)
        self._set("RECOVERED", "%s 연장" % self.act_ko())
        return {"ok": True}

    # ---- 복구 확인 ----
    def _on_verify(self, now, stats, src, probes, hits):
        """복구 확인 3가지를 2초마다 본다. 셋 다 10초 유지 → 통과, 60초 안에 못 하면 운영자 판단 필요."""
        b = self.block
        rate = self._hits_rising(now) / self.cfg.WINDOW_SEC
        self.checks = verify.checks(b["ip"], b["hits0"], hits, src["counts"], stats, self.det.base_nx, probes, self.cfg,
                                    blocked_rate=rate, limit_qps=b["limit_qps"])
        r = self.verifier.step(now, self.checks)
        if r == "PASS":
            self.times["recovered"] = now
            self.ev("RECOVERED", {"checks": self.checks,
                                  "detect_to_recover_sec": round(now - self.times["detected"], 1),
                                  "block_to_recover_sec": round(now - self.times["approved"], 1), "act_ko": self.act_ko()})
            self._set("RECOVERED", "복구 확인 3가지 10초 유지")
        elif r == "FAIL":
            self.ev("VERIFY_FAILED", {"checks": self.checks})
            c1, c2, c3 = self.checks
            if not c1["ok"] and c2["ok"] and c3["ok"] and verify.passed_ok(b["ip"], src["counts"], b["limit_qps"], self.cfg):
                act = self.act_ko()
                self.need_reason = ("폭주가 이미 멈춘 것으로 보임: DNS는 정상이지만 %s 효과를 숫자로 확인할 수 없음. "
                                    "'%s으로 복구'로 기록하지 않음" % (act, act))
            else:
                self.need_reason = "복구 확인 실패 (%d초 안에 통과 못 함)" % self.cfg.VERIFY_TIMEOUT_SEC
            self._set("NEEDS_OPERATOR", self.need_reason)

    # ---- 만료 1분 전 재확인, 만료 ----
    def _hits_rising(self, now) -> int:
        """최근 10초 동안 차단·속도 제한으로 떨어진 쿼리 수 (나누기 10 = 초당).
        제한 값이 바뀌면 dnsguard-cmd가 규칙을 새로 써서 카운터가 0부터 다시 셀 수 있다 → 음수는 0으로."""
        old = [h for t, h in self.hits_hist if t <= now - self.cfg.WINDOW_SEC]
        if not old:
            return 0
        return max(0, self.hits_hist[-1][1] - old[-1])

    def _on_block_timer(self, now):
        """차단 기한 관리: 만료 1분 전 재확인(폭주 계속이면 연장 제안), 만료면 해제·사건 종료."""
        b = self.block
        if now >= b["expires"]:
            act = self.act_ko()
            self.ev("EXPIRED", {"ip": b["ip"], "total_sec": round(b["expires"] - b["first"]), "act_ko": act})
            self.block = None
            if self.state in ("RECOVERED", "PENDING_EXTEND"):
                self._close("%s 기한 만료 → 자동 해제" % act)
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
                self.need_reason = "최대 %s 기한 도달, 공격 계속 → 격리 판단 필요 (담당자)" % self.act_ko()
                self._set("NEEDS_OPERATOR", self.need_reason)

    def _quiet_sec(self, now):
        """승인 대기 중 폭주가 멈춘 지 몇 초째인지. 승인 대기가 아니거나 안 멈췄으면 None."""
        if self.state != "PENDING_APPROVAL" or self.quiet_since is None:
            return None
        return round(now - self.quiet_since)

    def _close(self, why: str):
        """사건을 끝내고 평소 상태로. 그다음 사실 표와 메모 초안을 만든다."""
        self.ev("INCIDENT_CLOSED", {"why": why, "verified": "recovered" in self.times,
                                    "probe_ok": self.last.get("probe_ok"), "probe_ms": self.last.get("probe_ms")})
        self._set("NORMAL", why)
        self.impact_fresh = True   # 다음 실패부터는 새로 센다 (지금 값은 화면에 남김)
        self.det.reset_streak()
        self._start_memo()

    # ---- 사건이 끝나면: 사실 표(프로그램) + 인계 메모 초안(AI) ----
    def _start_memo(self):
        """감사 로그에서 사실 표를 뽑고(원본), AI가 켜져 있으면 메모 초안을 부탁한다 (답은 기다리지 않음)."""
        now = self.clock.now()
        facts = memo_mod.build_facts(self.audit.events, self.incident, self.cfg)
        if facts is None:
            return
        self.memo_facts = facts
        self.memo = {"incident": self.incident, "rows": facts["rows"], "status": "WRITING",
                     "text": None, "problems": [], "elapsed": None}
        self.ev("SUMMARY", {"rows": facts["rows"], "data": facts["data"]})
        if not self.ai_on:
            self.memo["status"] = "OFF"
            return
        if hasattr(self.ai, "memo_data"):
            self.ai.memo_data = facts["data"]
        prompt = memo_mod.build_prompt(facts["data"])
        self.memo_job = self.ai.start(prompt, now, kind="memo", timeout=self.cfg.MEMO_TIMEOUT_SEC)
        self.ev("MEMO_ASKED", {"ai": self.ai.name, "model": getattr(self.ai, "model", None),
                               "prompt_version": memo_mod.PROMPT_VERSION, "prompt": prompt})

    def _poll_memo(self, now):
        """메모 초안이 왔는지 본다. 사실 표와 숫자를 대조해 맞지 않으면 버린다 (memo.check)."""
        if not self.memo_job:
            return
        r = self.memo_job.poll(now)
        if r is None:
            return
        self.memo_job = None
        res = memo_mod.read_answer(r["raw"], self.memo_facts)
        self.memo.update(status=res["status"], text=res["text"], problems=res["problems"],
                         elapsed=round(r["elapsed"] or 0, 1))
        self.ev("MEMO_RESULT", {**res, "elapsed": self.memo["elapsed"], "error": r["error"],
                                "raw": (r["raw"] or "")[:1000]}, incident=self.memo["incident"])   # 메모가 늦게 와도 원래 사건에 기록

    # ---- 기록과 화면 ----
    def _record(self, now, stats, src, probes, hits, j, sb=None):
        """화면용 마지막 숫자를 갱신하고, 실행 기록 파일에 한 줄 (발표 화면 재생용)."""
        total = sum(src["counts"].values()) or 1
        shares = {ip: round(n / total, 3) for ip, n in sorted(src["counts"].items(), key=lambda kv: -kv[1])[:4]}
        oks = [p for p in probes if p["ok"]]
        row = {"t": round(now, 1), "state": self.state,
               "qps": round(stats["qps"]) if stats else None,
               "nx_rate": round(stats["nx_rate"]) if stats else None,
               "nx_ratio": round(stats["nx_ratio"], 3) if stats else None,
               "base_qps": round(self.det.base_qps, 1) if self.det.base_qps is not None else None,
               "shares": shares,
               # 출발지별 지금 초당 쿼리 수 (최근 10초 평균, 많은 순 4곳). 승인 화면의 "이 주소의 쿼리 초당 N건"
               "src_qps": {ip: round(n / self.cfg.WINDOW_SEC) for ip, n in
                           sorted(src["counts"].items(), key=lambda kv: -kv[1])[:4]},
               "probe_ok": "%d/%d" % (len(oks), len(probes)),
               "probe_ms": round(sum(p["ms"] for p in oks) / len(oks), 1) if oks else None,
               "blocked_hits": hits, "anomalous": j["anomalous"],
               "impact_single_sec": round(self.impact["single_sec"], 1), "impact_ha_sec": round(self.impact["ha_sec"], 1)}
        if sb:   # 예비 DNS가 있을 때만 (없으면 기록 모양은 예전 그대로)
            row.update(sb_probe_ok=sb["probe_ok"], sb_probe_ms=sb["probe_ms"], sb_client_qps=sb["client_qps"])
        self.last = row
        self.audit.tick(row)

    def snapshot(self) -> dict:
        """화면에 줄 지금 상태 전부 (web.py가 1초마다 읽음)."""
        with self.lock:
            now = self.clock.now()
            block = None
            if self.block:
                block = {"ip": self.block["ip"], "name": config.host_name(self.block["ip"]),
                         "blocked_qps": round(self._hits_rising(now) / self.cfg.WINDOW_SEC),
                         "flood_qps": self.cfg.RECHECK_FLOOD_QPS,
                         "left_sec": max(0, round(self.block["expires"] - now)),
                         "mode": self.block["mode"], "limit_qps": self.block["limit_qps"], "act_ko": self.act_ko(),
                         "total_sec": round(self.block["expires"] - self.block["first"])}
            return {
                "now": round(now, 1), "state": self.state, "state_ko": STATE_KO[self.state],
                "learning": self.det.learning(now), "incident": self.incident,
                "last": self.last, "threshold_qps": round(self.det.threshold_qps()),
                "analysis": self.analysis and {k: self.analysis[k] for k in ("summary", "evidence", "attack_ko")},
                "safety": self.safety_results and [{k: r[k] for k in ("rank", "label", "ok", "reason")}
                                                   for r in self.safety_results],
                "chosen": self.chosen and self.chosen["label"],
                "ai_on": self.ai_on, "ai": self.ai_result, "block": block, "act_ko": self.act_ko(),
                "limit_qps": self.cfg.LIMIT_QPS if self.cfg.RESPONSE == "LIMIT_SRC" else None, "checks": self.checks,
                "need_reason": self.need_reason if self.state == "NEEDS_OPERATOR" else None,
                "events": [{"t": e["t"], "kind": kind_ko(e), "actor": e["actor"],
                            "text": describe(e)} for e in self.audit.events[-25:]
                           if e["kind"] not in ("AI_ASKED", "MEMO_ASKED")],
                "can_inject": self.injector is not None,
                "quiet_sec": self._quiet_sec(now),
                "quiet_min": self.cfg.WINDOW_SEC,
                "memo": self.memo,
                # ---- 지도 화면(/ha)용 (12-21) ----
                "standby": self.sb,                       # 예비 DNS 마지막 상태. 예비가 없으면 None
                "probes": self.probe_each,                # 이름별 확인 결과 (주 / 예비)
                "impact": {k: round(v, 1) for k, v in self.impact.items()},
                "site": {"primary": {"ip": config.LAB_DNS, "name": config.host_name(config.LAB_DNS)},
                         "source": {"ip": config.CI_ROLE, "name": config.host_name(config.CI_ROLE)}},
                "failover": self._failover_view(now),      # 전환 시험 (12-22). 시험 사용자가 없으면 None
                # 주 DNS가 실제로 멈춤 (정지 시연이 아님). 평소에는 둘 다 None
                "primary_down_sec": round(now - self.down_since) if self.down_since is not None else None,
                "read_error": self.read_error,
                "outage": self._outage_view(now),          # 주 DNS 정지 시연 (12-22). 설정으로 켜지 않았으면 None
            }

    def run(self, stop: threading.Event, until: float | None = None) -> None:
        """2초마다 tick. Ctrl+C(stop) 또는 until 시각까지."""
        while not stop.is_set():
            self.tick()
            if until is not None and self.clock.now() >= until:
                break
            self.clock.sleep(self.cfg.POLL_SEC)
