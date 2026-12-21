"""규칙 분석: 근거를 모아 판단하고, 미리 정한 대응 목록에서 효과가 큰 순서로 대응안을 낸다 (요약본 4-7)."""
from __future__ import annotations

from . import config

# 미리 정한 대응 목록. 이 밖의 조치는 만들 수 없다.
ACTIONS = {
    "LIMIT_ALL": "모든 출발지의 쿼리 제한",
    "BLOCK_SRC": "출발지 하나만 기한 차단",
    "LIMIT_SRC": "출발지 하나만 기한 속도 제한",
    "WATCH": "지켜보기 (조치 없음)",
}


def share_pct(share: float) -> int:
    """비중을 % 정수로. 진짜 전부가 아니면 100%로 올려 쓰지 않는다 (99.9%를 "100%"로 보이면 틀린 말이 됨)."""
    p = round(share * 100)
    return 99 if p >= 100 and share < 1 else p


def analyze(stats: dict, base_qps: float, base_nx: float, cands: list, names: list, cfg=config) -> dict:
    """규칙 판단 + 대응안(순위). 결과는 화면·AI 교차 확인·감사 로그에 그대로 쓴다."""
    src1 = cands[0] if cands else None
    concentrated = bool(src1 and src1["share"] >= cfg.SOURCE_SHARE_MIN)

    if stats["nx_ratio"] >= cfg.NX_RATIO_MIN:
        attack = "RANDOM_SUBDOMAIN"
        attack_ko = "랜덤 서브도메인 공격 의심"   # 없는 도메인을 마구 물어 DNS를 지치게 함 (Water Torture)
    else:
        attack = "VOLUME"
        attack_ko = "대량 쿼리 공격 의심"        # 있는 도메인이라도 양으로 밀어붙임

    proposals = [{"rank": 1, "action": "LIMIT_ALL", "target": "ALL", "ttl": cfg.BLOCK_TTL_SEC,
                  "label": ACTIONS["LIMIT_ALL"]}]
    if concentrated:
        mins = cfg.BLOCK_TTL_SEC // 60
        if cfg.RESPONSE == "LIMIT_SRC":
            label = "%s(%s)만 %d분 속도 제한 (초당 %d건 넘는 쿼리만 버림)" % (src1["id"], src1["name"], mins, cfg.LIMIT_QPS)
        else:
            label = "%s(%s)만 %d분 차단" % (src1["id"], src1["name"], mins)
        proposals.append({"rank": 2, "action": cfg.RESPONSE, "target": src1["id"], "ip": src1["ip"],
                          "ttl": cfg.BLOCK_TTL_SEC, "limit_qps": cfg.LIMIT_QPS if cfg.RESPONSE == "LIMIT_SRC" else None,
                          "label": label})
    proposals.append({"rank": len(proposals) + 1, "action": "WATCH", "target": None, "ttl": 0,
                      "label": ACTIONS["WATCH"]})

    return {
        "attack": attack,
        "attack_ko": attack_ko,
        "source": src1["id"] if concentrated else "NONE",
        "action": "BLOCK" if concentrated else "WATCH",
        "summary": _summary(attack_ko, src1, concentrated),
        "evidence": {
            "qps": round(stats["qps"]), "base_qps": round(base_qps or 0),
            "nx_ratio": round(stats["nx_ratio"], 3), "nx_rate": round(stats["nx_rate"]),
            "base_nx": round(base_nx or 0, 1),
            "candidates": [{k: c[k] for k in ("id", "ip", "name", "count")} | {"share": round(c["share"], 3)}
                           for c in cands],
            "example_names": names[:5],
        },
        "proposals": proposals,
    }


def _summary(attack_ko: str, src1, concentrated: bool) -> str:
    # 한국어 문장은 프로그램이 틀에 채운다 (AI가 쓰지 않음, llm-choice.md 4-2)
    if concentrated:
        return "%s, 출처 후보 %s = %s(쿼리의 %d%%)" % (attack_ko, src1["id"], src1["name"], share_pct(src1["share"]))
    if src1:
        return "%s, 한 출발지에 몰리지 않음 (가장 많은 %s도 %d%%)" % (attack_ko, src1["id"], share_pct(src1["share"]))
    return attack_ko
