"""감사 로그 사건을 사람이 읽는 한국어 한 줄로 바꾼다 (화면·시뮬레이터 공용)."""
from __future__ import annotations

KIND_KO = {
    "STATE": "상태", "DETECTED": "탐지", "ANALYZED": "규칙 분석", "SAFETY": "안전 검사",
    "AI_RESULT": "AI 교차 확인", "APPROVED": "사람 승인", "REJECTED": "사람 거부", "BLOCKED": "차단 실행",
    "RECOVERED": "복구 확인 통과", "VERIFY_FAILED": "복구 확인 실패", "RECHECK": "만료 전 재확인",
    "EXTENDED": "차단 연장", "EXPIRED": "차단 만료(자동 해제)", "INCIDENT_CLOSED": "사건 종료",
    "UNBLOCKED": "사람이 해제", "INJECT": "장애 주입", "INJECT_STOP": "장애 중지", "READ_ERROR": "읽기 실패",
    "EXTEND_REJECTED": "연장 거부", "CLOSED_BY_OPERATOR": "사람이 사건 종료", "BLOCK_ERROR": "차단 명령 실패",
    "SAFETY_RECHECK_FAILED": "실행 직전 안전 검사 실패", "UNBLOCK_ERROR": "해제 실패", "SHUTDOWN": "관제 종료", "ATTACK_SUBSIDED": "승인 대기 중 폭주 멈춤",
    "APPROVE_REFUSED": "늦은 승인 거절",
    "STANDBY_SERVING": "예비 DNS가 대신 응답", "STANDBY_IDLE": "예비 DNS 대기로 복귀",
    "STANDBY_DOWN": "예비 DNS 응답 없음", "STANDBY_UP": "예비 DNS 응답 회복", "SUMMARY": "사건 사실 표", "MEMO_RESULT": "AI 인계 메모 초안",
}

ACT_KO = {"BLOCK_SRC": "차단", "LIMIT_SRC": "속도 제한"}   # 대응 이름 (화면·기록·사실 표 공용)
LIMIT_KINDS = ("BLOCKED", "EXTENDED", "EXPIRED", "BLOCK_ERROR")   # 이름에 '차단'이 들어간 사건


def kind_ko(e: dict) -> str:
    """사건 이름. 속도 제한으로 실행한 사건이면 '차단' 대신 '속도 제한'으로 보인다 (12-21 결정: 속도 제한 기본)."""
    k = e["kind"]
    s = KIND_KO.get(k, k)
    act = (e.get("data") or {}).get("act_ko")
    if act and k in LIMIT_KINDS:
        s = s.replace("차단", act)
    return s


MEMO_KO = {"OK": "숫자 대조 통과 (뜻은 사람이 확인)", "REJECTED": "버림 (기록과 안 맞음)", "BAD_FORMAT": "형식 오류로 버림",
           "NO_ANSWER": "답 없음"}


def describe(e: dict) -> str:
    d, k = e["data"], e["kind"]
    if k == "STATE":
        return "%s → %s (%s)" % (d["from"], d["to_ko"], d["why"])
    if k == "DETECTED":
        return " / ".join(d["reasons"])
    if k == "ANALYZED":
        return d["summary"] + " | 대응안: " + " · ".join("%d순위 %s" % (i + 1, p) for i, p in enumerate(d["proposals"]))
    if k == "SAFETY":
        return " · ".join("%d순위 %s %s" % (r["rank"], "✔" if r["ok"] else "✖", r["reason"] or "통과")
                          for r in d["results"])
    if k == "AI_RESULT":
        return "%s (%.1f초)" % (d["text"], d["elapsed"])
    if k == "APPROVED":
        return "%s (그때 AI: %s)" % (d["proposal"], d["ai_at_approval"]) if "ai_at_approval" in d else d["proposal"]
    if k == "BLOCKED":
        s = "%s(%s) %d초" % (d["name"], d["ip"], d["ttl"])
        if d.get("limit_qps"):
            s += ", 초당 %d건 넘는 쿼리만 버림" % d["limit_qps"]
        return s
    if k in ("RECOVERED", "VERIFY_FAILED"):
        s = " · ".join("%s%s %s" % ("①②③"[c["id"] - 1], "✔" if c["ok"] else "✖", c["note"]) for c in d["checks"])
        if k == "RECOVERED":
            s += " | 감지→복구 %.0f초, %s→복구 %.0f초" % (d["detect_to_recover_sec"], d.get("act_ko", "차단"),
                                                    d["block_to_recover_sec"])
        return s
    if k == "RECHECK":
        return "%s (막힌 쿼리 초당 %d건, 폭주 기준 %d)" % (d["result"], d["blocked_qps"], d["flood_qps"])
    if k == "EXTENDED":
        return "+%d초 (총 %d초)" % (d["ttl"], d["total_sec"])
    if k == "INJECT":
        return "%s, 최대 %d초, 대상 %s 고정" % (d["scenario"], d["max_sec"], d["target"])
    if k == "REJECTED":
        return d["proposal"]
    if k == "EXPIRED":
        return "%s 총 %d초" % (d["ip"], d["total_sec"])
    if k == "INCIDENT_CLOSED":
        return "%s, 복구 확인 %s" % (d["why"], "됨" if d["verified"] else "안 됨")
    if k == "ATTACK_SUBSIDED":
        return "쿼리 수가 %d/초로 내려와 %d초째 기준 아래. 대응할 이유가 남았는지 사람이 다시 판단" % (d["qps"], d["quiet_sec"])
    if k == "UNBLOCKED":
        s = "%s(%s)" % (d["name"], d["ip"])
        if d.get("blocked_qps") is not None:
            s += ", 풀기 직전 막히던 쿼리 초당 %d건" % d["blocked_qps"]
            if d["blocked_qps"] >= d.get("flood_qps", 200):
                s += " (폭주가 아직 계속됨 → 다시 탐지될 수 있음)"
        return s
    if k == "STANDBY_SERVING":
        return "예비 DNS(%s)에 사용자 쿼리가 초당 %.1f건 들어옴 (그때 주 DNS 정상 조회 %s)" % (d["ip"], d["client_qps"], d["primary_probe_ok"])
    if k == "STANDBY_IDLE":
        return "예비 DNS(%s)에 들어오던 사용자 쿼리가 멈춤 (약 %d초 동안 대신 응답)" % (d["ip"], d["served_sec"])
    if k in ("STANDBY_DOWN", "STANDBY_UP"):
        return "예비 DNS(%s) 정상 조회 확인 %s" % (d["ip"], d["probe_ok"])
    if k == "CLOSED_BY_OPERATOR":
        return d["note"]
    if k == "APPROVE_REFUSED":
        return d["reason"]
    if k == "SUMMARY":
        return " | ".join("%s: %s" % (r[0], r[1]) for r in d["rows"])
    if k == "MEMO_RESULT":
        s = "%s (%.1f초)" % (MEMO_KO.get(d["status"], d["status"]), d["elapsed"])
        if d["problems"]:
            s += ": " + ", ".join(d["problems"])
        if d["text"]:
            s += " | " + d["text"]
        return s
    if k == "MEMO_ASKED":
        return "%s 모델 %s, 메모 문구 %s" % (d["ai"], d["model"], d["prompt_version"])
    if k == "AI_ASKED":
        return "%s 모델 %s, 교차 확인 문구 %s" % (d["ai"], d["model"], d["prompt_version"])
    return ", ".join("%s=%s" % kv for kv in d.items())
