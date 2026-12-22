"""관제 프로그램 설정. 값은 모두 [제안값]이며 리허설에서 조정한다 (요약본 0-3, 4-6, 4-8)."""
from __future__ import annotations

import ipaddress
import json
import os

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

# ---- 대응 방식 (12-21 결정) ----
# 기본은 속도 제한: 그 출발지의 쿼리를 초당 LIMIT_QPS건까지만 받고 넘는 것만 버림 (가장 약한 조치부터).
#   - 운영에서 다른 사람이 작업 중이라 영향이 적은 쪽을 기본으로 함
#   - 측정상 운영 server-ci는 평소 BIND를 쓰지 않지만(10분 0건), 다른 환경에서는 막을 서버가 BIND를 쓸 수 있음
# 완전 차단(BLOCK_SRC, --block)은 실험망에서 검증한 방식이라 지우지 않고 옵션으로 남김.
# 격리(서버를 네트워크에서 떼기)는 이 프로그램이 하지 않음. 담당자가 판단 (server-ci-recovery.md)
RESPONSE = "LIMIT_SRC"       # "LIMIT_SRC"(속도 제한) 또는 "BLOCK_SRC"(완전 차단)
LIMIT_QPS = 50               # 속도 제한 때 그 출발지에서 받는 초당 쿼리 수 [제안: 그 출발지의 평소 쿼리를 재고 정함]
LIMIT_MARGIN = 1.2           # 복구 확인 ①: BIND에 닿은 그 출발지 쿼리가 LIMIT_QPS의 1.2배 이하면 "제한이 걸림"으로 봄 (측정 오차 여유)

# ---- 예비 DNS (12-21 이중화 계획, docs/dns-security/plan-ha.md) ----
# 관제는 예비 DNS를 "보기만" 한다: 정상 조회 확인을 보내고, 통계가 열려 있으면 받은 쿼리 수를 읽는다.
# 예비 DNS의 설정이나 방화벽은 바꾸지 않는다.
STANDBY_DNS = None            # 예비 DNS 주소. None이면 예비 없음(한 대 구조). main.py --standby <주소>로 켬
STANDBY_STATS_PORT = 8053     # 예비 DNS의 BIND 통계 포트. 못 읽으면 받은 쿼리 수 없이 정상 조회 확인만 함
STANDBY_SERVING_QPS = 0.3     # 관제의 확인 조회를 뺀 쿼리가 초당 이만큼 이상이면 "예비가 대신 응답 중" [제안값: 발표자 PC 한 대 기준]

# ---- 전환 시험 (12-22, 지도 화면의 "전환 시험" 단추) ----
# 관제 서버 안의 "시험 사용자"가 DNS 주소를 두 개 아는 PC와 같은 순서로 이름을 묻는다:
#   주 DNS에 먼저 묻고, FAILOVER_TIMEOUT_SEC 안에 답이 없으면 예비 DNS에 묻는다.
# 단추를 누르면 주 DNS가 이 시험 사용자의 질문(출발 포트 FAILOVER_SPORT)만 FAILOVER_CUT_SEC초 동안 버린다.
# 운영 DNS는 멈추지 않는다. 관제의 정상 조회 확인(다른 출발 포트)과 다른 사용자의 질문은 그대로 답을 받는다.
FAILOVER_SPORT = 20053        # 시험 사용자의 출발 포트. 주 DNS 쪽 dnsguard-cmd의 TEST_SPORT와 같은 값 (자동 시험이 확인)
FAILOVER_CUT_SEC = 30         # 주 DNS가 시험 사용자의 질문을 버리는 시간. 지나면 주 DNS에서 스스로 풀림 (처리기 한도 60초)
FAILOVER_TAIL_SEC = 10        # 풀린 뒤 주 DNS로 돌아오는지 지켜보는 시간 (3번 답을 받으면 먼저 끝냄)
FAILOVER_TIMEOUT_SEC = 1.0    # 시험 사용자가 답을 기다리는 시간
FAILOVER_EVERY_SEC = 1.0      # 시험 사용자가 이름을 묻는 간격

# ---- 주 DNS 정지 시연 (12-22, 지도 화면의 "주 DNS 정지" 단추) ----
# 전환 시험과 달리 운영에 실제 영향이 있다: 주 DNS가 모든 DNS 질문을 OUTAGE_SEC초 동안 버린다 (BIND는 켜 둠).
# 예비 DNS 주소를 아는 PC와 파드는 예비 DNS로 넘어가고, 주 DNS만 아는 곳은 그동안 이름 조회가 실패한다.
# 그래서 평소에는 꺼 둔다. main.py --outage-demo 로 켜고, 주 DNS 쪽에도 허용 파일이 있어야 한다 (둘 다 Ansible이 함께 켬).
OUTAGE_DEMO = False           # 꺼져 있으면 화면에 단추가 없고 명령도 보내지 않음
OUTAGE_SEC = 30               # 주 DNS가 모든 질문을 버리는 시간. 지나면 주 DNS에서 스스로 풀림 (처리기 한도 60초)
OUTAGE_TAIL_SEC = 20          # 풀린 뒤 주 DNS가 다시 답하는지 지켜보는 시간 (2번 연속 전부 답하면 먼저 끝냄)

# ---- 시간 (요약본 0-3) ----
POLL_SEC = 2                 # 숫자 읽기 주기
IMPACT_GAP_MAX_SEC = 10      # "이름 조회가 실패한 시간"을 셀 때 한 회차에 더하는 시간의 한도.
                             # 회차 사이가 이보다 길면(관제가 멈췄다 돌아온 경우 등) 그 사이는 알 수 없으므로 여기까지만 센다.
                             # 12-22: 예전 한도(4초)는 주 DNS가 전혀 답하지 않아 회차가 길어졌을 때 실패 시간을 절반만 셌다 (운영에서 30초 정지를 14.5초로 기록)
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
# 1초 안에 답(주소)이 오면 성공. 화면의 "7/7"은 7개 중 성공한 수, ms는 성공한 조회의 평균 응답 시간.
# 목록은 내부 DNS에 등록된 이름 중 Nginx(server-ci)를 거쳐 여는 도구 전부다 (ansible/group_vars/dns.yml).
# 12-22: mlflow 추가(6개 → 7개). 지도 화면의 도구 칸과 같은 순서.
PROBE_NAMES = [
    "gitea.aim.internal", "jenkins.aim.internal", "zot.aim.internal",
    "sonar.aim.internal", "grafana.aim.internal", "argocd.aim.internal",
    "mlflow.aim.internal",
]
PROBE_OK_MIN = 0.99          # 정상 조회 확인(프로브) 성공률: 전부 성공
NX_RECOVER_FACTOR = 2.0      # 초당 NXDOMAIN 수가 베이스라인의 2배 이하
NX_RECOVER_FLOOR = 5.0       # 평소가 0에 가까워도 초당 5건까지는 정상으로 봄
LATENCY_RECOVER_MS = 100.0   # 응답 시간 이 값 이하

# ---- AI (llm-choice.md) ----
OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = "qwen3:1.7b"  # [제안] 모델 시험 결과로 바꿈

# ---- 승인 화면 ----
WEB_HOST = "0.0.0.0"          # 관제 VM의 모든 주소에서 열림. 보안 그룹이 sg-vpn·sg-lab만 받음
WEB_PORT = int(os.environ.get("DNSGUARD_WEB_PORT", "8080"))   # 기본 8080. 운영 서비스는 DNSGUARD_WEB_PORT=80으로 :8080 없이 접속

# ---- 지도 화면 (/ha) ----
# 화면 파일은 docs/dns-security/demo-ha.html 하나다. 관제 VM에 poc/dns-guard만 복사했다면 그 파일을 control/ha.html로 복사한다.
HA_PAGE_PATHS = ["control/ha.html", "../../docs/dns-security/demo-ha.html"]   # poc/dns-guard 폴더 기준, 먼저 있는 것을 씀

# ---- 통합 대시보드 (12-22) ----
# 팀 통합 대시보드(Gitea aim-dashboard 저장소) 파일이 놓인 폴더. 관제는 이 폴더의 파일을 그대로 내주기만 한다.
#   http://demo.aim.internal/          이 이름으로 부르면 대시보드가 첫 화면 (DNS에 demo → 관제 서버 등록)
#   http://monitor.aim.internal/dash/  이름 등록 전에도 볼 수 있는 주소
# 대시보드의 시나리오 3이 같은 주소의 /api/state 를 읽고 /api/<버튼> 으로 단추를 보낸다. 폴더가 없으면 이 기능은 꺼진 것과 같다.
DASH_DIR = os.environ.get("DNSGUARD_DASH_DIR", "/opt/aim-dashboard")
DASH_HOSTS = ("demo.",)       # Host 가 이 글자로 시작하면 대시보드를 첫 화면으로

# ---- 기록 ----
DB_PATH = "dnsguard.sqlite"
RECORD_PATH = "run-record.jsonl"

# ---- 실험 서버에 보내는 명령 (전용 열쇠, 요약본 6장) ----
SSH_KEY_LAB_DNS = "/etc/dnsguard/keys/lab-dns"     # 실험 DNS: block/unblock/list/hits/sources 만 허용
SSH_KEY_CI_ROLE = "/etc/dnsguard/keys/ci-role"     # 감염 역할: start/stop/status 만 허용
BIND_STATS_URL = "http://%s:8053/json/v1/server" % LAB_DNS
SSH_USERS = {}               # 주소 -> SSH 계정. 없으면 root (실험망). 운영 DNS는 rocky + sudo (sshd 설정을 바꾸지 않으려고)

# ---- 설치 장소별 값 (12-21 운영 DNS 연결) ----
# 환경 변수 DNSGUARD_SITE가 가리키는 JSON 파일이 있으면 아래 이름의 값만 바꾼다. 없으면 위 실험망 값 그대로.
# 대응 대상이 될 수 있는 대역(LAB_NET)은 여기서 바꿀 수 없다: 운영에 연결해도 속도 제한은 실험망 주소에만 걸린다.
SITE_BANNER = "실험망 실제 숫자"     # 승인 화면 위에 보이는 한 줄
SITE_MODE = "REAL (실험망)"          # 실행 기록에 남는 구분
_SITE_KEYS = ("LAB_DNS", "CI_ROLE", "CONTROL", "HOST_NAMES", "PROTECTED_IPS", "PROTECTED_NETS",
              "SSH_USERS", "SITE_BANNER", "SITE_MODE")


def apply_site(path: str) -> list:
    """장소 파일을 읽어 값을 바꾼다. 바뀐 이름 목록을 돌려준다. 모르는 이름이 있으면 멈춘다 (오타 방지)."""
    with open(path, encoding="utf-8") as f:
        site = json.load(f)
    unknown = sorted(set(site) - set(_SITE_KEYS))
    if unknown:
        raise ValueError("장소 파일에 모르는 이름: %s" % ", ".join(unknown))
    g = globals()
    for key, value in site.items():
        if key == "PROTECTED_NETS":
            value = {ipaddress.ip_network(net): label for net, label in value.items()}
        g[key] = value
    g["BIND_STATS_URL"] = "http://%s:8053/json/v1/server" % g["LAB_DNS"]
    return sorted(site)


if os.environ.get("DNSGUARD_SITE"):
    apply_site(os.environ["DNSGUARD_SITE"])


def host_name(ip: str) -> str:
    return HOST_NAMES.get(ip, ip)


class Override:
    """설정 일부만 바꾼 사본 (예: --block으로 차단 방식 시연). 나머지 값은 이 파일 그대로 읽는다."""

    def __init__(self, **values):
        self._values = values

    def __getattr__(self, name):
        if name in self._values:
            return self._values[name]
        return globals()[name]
