"""관제 프로그램 설정. 값은 모두 [제안값]이며 리허설에서 조정한다 (요약본 0-3, 4-6, 4-8)."""
from __future__ import annotations

import ipaddress

# ---- 실험망 주소 (요약본 4-5, 고정 주소 제안) ----
LAB_NET = ipaddress.ip_network("10.10.10.0/24")
LAB_DNS = "10.10.10.10"      # 실험 DNS (server-dns 역할)
CI_ROLE = "10.10.10.20"      # server-ci 역할 (감염)
CONTROL = "10.10.10.30"      # 관제 + AI (이 프로그램이 도는 곳)

# 주소 -> 화면에 보일 이름. 모르는 주소는 주소 그대로 보인다.
HOST_NAMES = {
    LAB_DNS: "실험 DNS",
    CI_ROLE: "server-ci 역할",
    CONTROL: "관제 VM",
}

# ---- 보호 목록: 어떤 경우에도 차단하지 않는다 (요약본 6장) ----
PROTECTED_IPS = {
    LAB_DNS: "실험 DNS 자신",
    CONTROL: "관제 VM",
    "10.10.10.1": "실험 서브넷 게이트웨이",
    "10.10.1.77": "server-vpn (VPN 사용자 NAT 주소)",
}
PROTECTED_NETS = {
    ipaddress.ip_network("10.10.1.0/24"): "관리망 (Service-public: VPN·Bastion)",
}

# ---- 시간 (요약본 0-3) ----
POLL_SEC = 2                 # 숫자 읽기 주기
WINDOW_SEC = 10              # 평균 내는 구간
CONSECUTIVE = 2              # 이상 판정 연속 횟수
BLOCK_TTL_SEC = 300          # 차단 기한 5분
MAX_BLOCK_TTL_SEC = 900      # 연장 포함 최대 15분
RECHECK_BEFORE_SEC = 60      # 만료 1분 전 재확인
RECHECK_FLOOD_QPS = 200.0    # 재확인 때 막힌 쿼리가 초당 이만큼 이상이면 "폭주 계속" (차단된 서버의 정상 쿼리 초당 20건은 무시)
VERIFY_HOLD_SEC = 10         # 복구 기준 유지 시간
VERIFY_TIMEOUT_SEC = 60      # 이 안에 통과 못 하면 "운영자 판단 필요"
AI_TIMEOUT_SEC = 25          # AI 답 대기 한도
MEMO_TIMEOUT_SEC = 90        # 사건이 끝난 뒤 인계 메모 초안 대기 한도 (급하지 않은 일이라 길게)
MEMO_MAX_TOKENS = 400        # 메모 길이 한도

# ---- 탐지 기준 (요약본 4-6) ----
QPS_FACTOR = 3.0             # 쿼리 수(QPS)가 베이스라인(평소 값)의 3배 이상
QPS_MIN = 200.0              # 그리고 최소 초당 200건
NX_RATIO_MIN = 0.5           # NXDOMAIN("그런 도메인 없음" 응답) 비율 50% 이상
SOURCE_SHARE_MIN = 0.5       # 한 출발지가 쿼리의 절반 이상이면 차단 후보
BASELINE_LEARN_SEC = 20      # 시작 후 이 시간 동안은 베이스라인(평소 평균)만 잼, 탐지 안 함. AI 학습 아님

# ---- 복구 확인 (요약본 4-8) ----
# 정상 조회 확인(프로브): 관제 VM이 2초마다 아래 내부 도메인을 실험 DNS에 직접 조회한다.
# 1초 안에 답(주소)이 오면 성공. 화면의 "6/6"은 6개 중 성공한 수, ms는 성공한 조회의 평균 응답 시간.
PROBE_NAMES = [
    "gitea.aim.internal", "jenkins.aim.internal", "zot.aim.internal",
    "sonar.aim.internal", "grafana.aim.internal", "argocd.aim.internal",
]
PROBE_OK_MIN = 0.99          # 정상 조회 확인(프로브) 성공률: 6개 중 6개
NX_RECOVER_FACTOR = 2.0      # 초당 NXDOMAIN 수가 베이스라인의 2배 이하
NX_RECOVER_FLOOR = 5.0       # 평소가 0에 가까워도 초당 5건까지는 정상으로 봄
LATENCY_RECOVER_MS = 100.0   # 응답 시간 이 값 이하

# ---- AI (llm-choice.md) ----
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = "qwen3:1.7b"  # [제안] 모델 시험 결과로 바꿈

# ---- 승인 화면 ----
WEB_HOST = "0.0.0.0"          # 관제 VM의 모든 주소에서 열림. 보안 그룹이 sg-vpn·sg-lab만 받음
WEB_PORT = 8080               # [제안]

# ---- 기록 ----
DB_PATH = "dnsguard.sqlite"
RECORD_PATH = "run-record.jsonl"

# ---- 실험 서버에 보내는 명령 (전용 열쇠, 요약본 6장) ----
SSH_KEY_LAB_DNS = "/etc/dnsguard/keys/lab-dns"     # 실험 DNS: block/unblock/list/hits/sources 만 허용
SSH_KEY_CI_ROLE = "/etc/dnsguard/keys/ci-role"     # 감염 역할: start/stop/status 만 허용
BIND_STATS_URL = "http://%s:8053/json/v1/server" % LAB_DNS


def host_name(ip: str) -> str:
    return HOST_NAMES.get(ip, ip)
