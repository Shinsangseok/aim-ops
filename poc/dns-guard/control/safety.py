"""안전 검사: 대응안이 실행해도 되는지 프로그램이 확인한다 (요약본 6장).

AI 답, 사람 승인과 상관없이 실행 직전에 다시 한 번 돈다.
"""
from __future__ import annotations

import ipaddress

from . import config
from .analyzer import share_pct

# 자동으로 제안해 사람 승인까지 갈 수 있는 조치. 그 밖은 모두 거부.
ALLOWED_ACTIONS = {"BLOCK_SRC", "LIMIT_SRC"}   # 출발지 하나, 기한 있음. 완전 차단 또는 속도 제한


def check(proposal: dict, cands: list, cfg=config) -> dict:
    """결과: {"ok": bool, "checks": [(항목, 통과 여부, 설명)], "reason": 거부 이유}"""
    checks = []

    def add(name, ok, note):
        checks.append({"name": name, "ok": bool(ok), "note": note})
        return ok

    action = proposal.get("action")
    if action == "WATCH":
        add("조치 종류", True, "조치 없음")
        return _result(checks)

    if not add("조치 종류", action in ALLOWED_ACTIONS,
               "출발지 하나·기한 있는 차단/속도 제한만 허용" if action in ALLOWED_ACTIONS
               else "영향 범위가 전체(팀원 VPN·서버 모두)" if action == "LIMIT_ALL"
               else "정해진 목록에 없는 조치"):
        return _result(checks)

    # 대상은 탐지 단계가 찾은 후보 이름표로만 (AI·사람이 주소를 직접 쓰지 못함)
    cand = next((c for c in cands if c["id"] == proposal.get("target")), None)
    if not add("탐지된 후보", cand is not None, "후보 %s" % proposal.get("target")):
        return _result(checks)
    ip = cand["ip"]
    if not add("주소 일치", proposal.get("ip") in (None, ip), "후보 주소와 같음"):
        return _result(checks)

    if not add("후보 비중", cand["share"] >= cfg.SOURCE_SHARE_MIN,
               "쿼리의 %d%% (기준 %.0f%%)" % (share_pct(cand["share"]), cfg.SOURCE_SHARE_MIN * 100)):
        return _result(checks)

    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        add("주소 형식", False, "주소가 아님")
        return _result(checks)
    why = cfg.PROTECTED_IPS.get(ip) or next(
        (label for net, label in cfg.PROTECTED_NETS.items() if addr in net), None)
    if not add("보호 대상 아님", why is None, ("보호 대상: " + why) if why else "보호 목록에 없음"):
        return _result(checks)

    if not add("실험망 안", addr in cfg.LAB_NET, "%s ∈ %s" % (ip, cfg.LAB_NET)):
        return _result(checks)

    if action == "LIMIT_SRC":
        q = proposal.get("limit_qps")
        if not add("제한 값", isinstance(q, int) and 1 <= q <= cfg.QPS_MIN,
                   "초당 %s건 (1~%d)" % (q, cfg.QPS_MIN)):   # 탐지 기준보다 크면 제한이 의미 없음
            return _result(checks)

    ttl = int(proposal.get("ttl", 0))
    add("기한 있음", 0 < ttl <= cfg.MAX_BLOCK_TTL_SEC, "%d초 (최대 %d초)" % (ttl, cfg.MAX_BLOCK_TTL_SEC))
    return _result(checks)


def _result(checks: list) -> dict:
    failed = [c for c in checks if not c["ok"]]
    return {"ok": not failed, "checks": checks,
            "reason": failed[0]["name"] + ": " + failed[0]["note"] if failed else None}


def pick(proposals: list, cands: list, cfg=config) -> tuple:
    """순위대로 검사해서 처음 통과하는 실행 대응안을 고른다. WATCH만 남으면 실행할 것이 없음."""
    results = []
    chosen = None
    for p in proposals:
        r = check(p, cands, cfg)
        results.append({"rank": p["rank"], "label": p["label"], "action": p["action"], **r})
        if r["ok"] and p["action"] != "WATCH" and chosen is None:
            chosen = p
    return chosen, results
