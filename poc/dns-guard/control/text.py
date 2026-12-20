"""감사 로그 사건을 사람이 읽는 한국어 한 줄로 바꾼다 (화면·시뮬레이터 공용)."""
from __future__ import annotations

KIND_KO = {
    "STATE": "상태", "DETECTED": "탐지", "ANALYZED": "규칙 분석", "SAFETY": "안전 검사",
    "AI_RESULT": "AI 교차 확인", "APPROVED": "사람 승인", "REJECTED": "사람 거부", "BLOCKED": "차단 실행",
    "RECOVERED": "복구 확인 통과", "VERIFY_FAILED": "복구 확인 실패", "RECHECK": "만료 전 재확인",
    "EXTENDED": "차단 연장", "EXPIRED": "차단 만료(자동 해제)", "INCIDENT_CLOSED": "사건 종료",
    "UNBLOCKED": "사람이 해제", "INJECT": "장애 주입", "INJECT_STOP": "장애 중지", "READ_ERROR": "읽기 실패",
    "EXTEND_REJECTED": "연장 거부", "CLOSED_BY_OPERATOR": "사람이 사건 종료", "BLOCK_ERROR": "차단 명령 실패",
    "SAFETY_RECHECK_FAILED": "실행 직전 안전 검사 실패", "UNBLOCK_ERROR": "해제 실패", "SHUTDOWN": "관제 종료",
}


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
        return "%s (그때 AI: %s)" % (d["proposal"], d["ai_at_approval"])
    if k == "BLOCKED":
        return "%s(%s) %d초" % (d["name"], d["ip"], d["ttl"])
    if k in ("RECOVERED", "VERIFY_FAILED"):
        s = " · ".join("%s%s %s" % ("①②③"[c["id"] - 1], "✔" if c["ok"] else "✖", c["note"]) for c in d["checks"])
        if k == "RECOVERED":
            s += " | 감지→복구 %.0f초, 차단→복구 %.0f초" % (d["detect_to_recover_sec"], d["block_to_recover_sec"])
        return s
    if k == "RECHECK":
        return "%s (막힌 질문 초당 %d건, 폭주 기준 %d)" % (d["result"], d["blocked_qps"], d["flood_qps"])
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
    if k == "AI_ASKED":
        return "%s 모델 %s, 질문 문구 %s" % (d["ai"], d["model"], d["prompt_version"])
    return ", ".join("%s=%s" % kv for kv in d.items())
