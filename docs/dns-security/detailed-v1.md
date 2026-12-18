> **읽기 전 안내 (2026-12-18 추가):** 이 문서는 **v1 상세판**입니다. 옛 시나리오(실험망 외부 DNS Flood) 기준이라, 시나리오·대응·6시간 계획은 `summary.md`(v4)가 최신입니다. 그대로 쓸 수 있는 부분: nftables 차단 구조, 전용 열쇠(SSH forced-command), 숫자 수집, AI 양식·대체 분석, 안전 검사 원칙. 아래 코드와 설정은 Rocky Linux에서 아직 실행해 보지 않았습니다.

# BIND DNS DDoS 대응 + AI 분석 보안 시스템 — 기술 검토서 (초안 v0.1)

- 작성일: 2026-12-18
- 상태: **인프라 미확정 사항(0장)에 대한 답변을 받기 전의 초안**입니다. 이 문서의 명령어·설정·코드는 **Rocky Linux에서 아직 한 번도 실행해 보지 않았습니다.** 실행해 본 뒤 결과를 적는 칸(E-12)을 따로 두었습니다.
- 작성 환경에서 확인한 것(Rocky 아님, 일반 Linux 컨테이너): E-6 트래픽 생성기는 가짜 DNS 응답기를 상대로 정상 모드(성공률·지연 메트릭)와 폭주 모드가 동작하고, 대역 밖 대상·120초 초과 요청을 거부함. E-5 스크립트는 문법 검사와 입력 거부(대역 밖 IP, 보호 IP, TTL 초과, 허용 외 동사)만 확인함. E-7 수집기는 문법 검사만 함. BIND·nftables·Podman·Prometheus와의 연동은 **미검증**.

표기 규칙

| 표기 | 뜻 |
|---|---|
| **[확인 필요]** | 쓰는 버전이나 환경에 따라 다를 수 있어, 실제 서버에서 확인해야 하는 사실 |
| **[제안값]** | 제가 고른 기본값. 귀하의 환경에 맞게 바꿔도 되는 값 |
| **[추정]** | 실측 전 대략적인 수치 |
| **[미구현]** | 설계만 하고 PoC에서는 만들지 않는 기능. 발표에서도 이 표기 그대로 말해야 함 |

---

## 0. 먼저 답이 필요한 질문 (미확정 사항)

아래가 정해지지 않으면 구성도와 명령어 일부가 달라집니다. 답이 없을 때 이 문서가 임시로 쓰는 값은 "답이 없을 때"에 적었고, 문서에서는 **[제안값]**으로 표시했습니다.

| # | 질문 | 왜 필요한가 | 답이 없을 때 이 문서의 임시값 |
|---|---|---|---|
| Q1 | 쓸 수 있는 VM은 몇 대이고, 각각 vCPU·RAM·디스크는? Rocky Linux 8인가 9인가? | 1대/2대 구성, 로컬 LLM 가능 여부, 패키지 버전(BIND 9.11 vs 9.16 이상, Python 버전)이 갈림 | 2대(테스트 DNS VM + 관리 VM), Rocky 9, 각 2 vCPU / 4 GB |
| Q2 | 장애를 일으킬 DNS는 **기존에 팀이 쓰는 DNS 서버**인가, **새로 만든 테스트 전용 서버**인가? (기존 메모에 따르면 AIM 팀 NHN Cloud 환경에 VPN 내부 이름 해석용 server-dns가 있는데, 이번 프로젝트가 그 서버를 쓰는지 확인이 필요합니다) | 운영 중인 DNS에 장애를 일으키면 안 된다는 안전 조건과 직결됨 | **테스트 전용 VM에 테스트 전용 named**. 기존 서버는 건드리지 않음 |
| Q3 | BIND의 역할은 권한(authoritative) 서버인가, 재귀(recursive) 리졸버인가, 둘 다인가? | 재귀 리졸버에 무작위 도메인 폭주를 넣으면 **외부 인터넷으로 질의가 나감** → 격리 위반 위험 | 테스트 named는 `recursion no`, 테스트 영역 `lab.test`(RFC 6761 예약 TLD)만 권한 응답 |
| Q4 | 공격 트래픽은 어디서 만드나? 같은 VM 안 컨테이너 / 별도 클라이언트 VM | 차단 지점과 트래픽 경로가 달라짐 | 테스트 DNS VM 안의 Podman 컨테이너(고정 IP) |
| Q5 | 외부 LLM API를 쓸 수 있나? (키 제공 여부, VM에서 외부 인터넷 아웃바운드 허용 여부, 로그 요약을 외부로 보내도 되는지에 대한 수업·조직 규정) 쓴다면 어느 공급자? | LLM 방식 A/B/C 선택이 여기서 결정됨 | 외부 API(공급자 미정) + 규칙 기반 대체 분석 |
| Q6 | 절대 차단하면 안 되는 대역 목록: 관리망, WireGuard 대역, 게이트웨이, 운영자 PC IP 등 | Policy Controller의 보호 목록 | 테스트 대역 밖은 전부 차단 불가로 처리(허용 목록 방식) |
| Q7 | 시연할 때 강사님은 대시보드를 어떻게 보나? (강의실 PC → VPN → 관리 VM? 화면 공유?) | 대시보드 노출 방식, 인증 필요 여부 | VPN 또는 관리망 안에서만 접속 |
| Q8 | 테스트 DNS VM에 firewalld가 켜져 있나? | nftables 전용 테이블과 공존 방식 확인 | firewalld 켜짐(Rocky 기본값), 전용 nft 테이블을 별도로 둠 |
| Q9 | LangGraph 사용이 **과제 필수 조건**인가, 본인 선택인가? | 필수가 아니면 6시간 PoC에서는 순수 Python을 권장(B-1) | 필수 아님으로 가정하고 두 방식 모두 설명 |
| Q10 | 6시간은 혼자 기준인가 팀 기준인가? VM과 패키지 설치는 이미 끝난 상태인가? | 일정표(C장) 현실성 | 1인, VM은 있고 dnf로 패키지 설치 가능 |

---

## 1. 결론 요약

| 주제 | 권고 | 한 줄 이유 |
|---|---|---|
| 워크플로우 | **6시간 PoC는 순수 Python 상태 머신.** LangGraph는 과제 필수이거나 "승인 대기 중 재시작에도 상태 유지"가 꼭 필요할 때만 | 노드 7개, 분기 2개, 프로세스 1개짜리 흐름에 프레임워크를 더하면 얻는 것보다 디버깅 비용이 큼. 노드 함수를 프레임워크와 무관하게 짜 두면 나중에 LangGraph로 감싸는 비용은 작음 |
| LLM | **외부 API + 통계 요약만 전송 + IP 가명화**, 그리고 **규칙 기반 대체 분석을 항상 유지** | GPU 없는 저사양 VM에서 가장 빠르고 단순함. CPU 로컬 LLM은 3B급 4비트 양자화면 돌아가지만 응답에 수십 초 걸림 [추정]. DeepSeek-V3 원본은 로컬 실행 불가 |
| 차단 지점 | **테스트 DNS VM의 호스트 nftables 전용 테이블** (만료 시간이 있는 차단 목록) | 어느 클라우드·온프레미스에서도 똑같이 동작. AWS 보안 그룹처럼 "허용 규칙만" 있는 클라우드 방화벽은 특정 IP 차단에 맞지 않음 |
| 시각화 | **Cytoscape.js 한 페이지**(자동 레이아웃 + 실제 QPS에 비례한 흐름 애니메이션) + Grafana 시계열. Grafana Node Graph는 코드 없이 만드는 정적 백업 화면 | Kiali는 Istio 서비스 메시의 텔레메트리가 있어야 그래프가 나오므로 이 환경에는 그대로 못 씀 |
| 지식 그래프·Kafka·gRPC·MCP·Kubernetes·Loki | **PoC에서 제외** | 6시간 안에 도입 이유를 증명할 수 없는 기술 |
| 시나리오 | **A(DNS Flood)만 끝까지 완성.** B(WireGuard), C(방화벽 오류)는 [미구현] 확장 | 반쯤 되는 시나리오 3개보다 끝까지 증명되는 시나리오 1개가 강함 |

### 귀하의 제안 중 반대하거나 고치기를 권하는 부분

1. **"해결 버튼 = 차단 실행"으로 두지 말 것.** 해결 버튼은 "정책 검증을 통과한 대응안을 운영자가 승인한다"는 뜻으로 정의하고, 성공 여부는 Verification 단계가 판정해야 합니다. 버튼을 눌렀다고 초록색으로 바뀌면 안 됩니다.
2. **LLM이 차단할 IP를 만들어 내지 못하게 할 것.** 탐지 엔진이 근거와 함께 뽑은 후보(`SRC_1`, `SRC_2` …) 중에서 고르게만 합니다. LLM이 존재하지 않는 IP나 관리망 IP를 지어내는 경우를 구조적으로 막는 장치입니다.
3. **"장애 발생"의 실체를 정직하게 정의할 것.** 버튼이 일으키는 것은 "DNS 서버 고장"이 아니라 "격리된 테스트 대역에서 정해진 양만큼의 질의 폭주"입니다. 그리고 BIND는 초당 수백 건 정도로는 느려지지 않을 가능성이 높습니다. 그래서 (a) "서비스 장애"가 아니라 "이상 징후(QPS 급증, 출발지 집중)" 기준으로 시연하거나, (b) 테스트 named에 CPU 사용 상한을 일부러 걸어 저율 공격에서도 응답 지연이 실제로 생기게 하고 그 사실을 발표에서 밝혀야 합니다(A-5 참고).
4. **출발지 IP별 질의량은 BIND 통계 채널에 없습니다.** 질의 로그(query log)를 파싱해야 합니다. 이건 Loki 없이 짧은 Python 프로그램으로 충분합니다.
5. **정상 트래픽 생성기가 필요합니다.** 시연 환경에는 원래 사용자가 없으므로, 이게 없으면 기준선도, 초록색 정상 흐름도 생기지 않습니다. 이 정상 트래픽도 테스트용으로 만든 것이지만 실제로 BIND가 처리하는 진짜 DNS 질의라는 점을 발표에서 구분해 말하면 됩니다.
6. **차단한 뒤에도 공격 트래픽은 계속 들어오게 둘 것.** 그래야 "공격은 계속되는데 차단 규칙 카운터가 올라가고, 정상 클라이언트 응답은 회복됐다"로 대응 효과를 증명할 수 있습니다. 공격을 먼저 멈추면 차단이 효과가 있었는지 증명할 수 없습니다.
7. **같은 Podman 브리지 안의 컨테이너끼리 주고받는 트래픽은 호스트 방화벽(nftables input/forward)을 지나지 않을 수 있습니다**(L2 스위칭). 그래서 이 문서는 테스트 named를 **호스트에서** 돌리고 클라이언트 컨테이너가 호스트로 질의하게 했습니다. 그러면 트래픽이 호스트의 input 훅을 반드시 지납니다.

---

## A. 아키텍처 검토

### A-1. 전체 구성도 (권장: 2대 구성)

```
                    운영자 / 강사님 브라우저 (VPN 또는 관리망 경유)
                                   │
┌──────────────────────────────────▼──────────────── 관리 VM (mgmt) ─────────┐
│  controller  (FastAPI 컨테이너, 프로세스 1개)                               │
│    ├ Detection Engine  ── PromQL(5초마다) ──►  Prometheus  ◄── Grafana      │
│    ├ LLM Adapter       ── 요약 JSON ──► 외부 LLM API  (또는 Ollama)         │
│    ├ Policy Controller ── policy.yaml                                      │
│    ├ Response Engine   ── FirewallAdapter (SSH 강제 명령)                   │
│    ├ Verifier          ── PromQL + dig 프로브                               │
│    ├ Audit             ── SQLite                                           │
│    └ /ui               ── 토폴로지(Cytoscape.js) + 장애/해결/해제 버튼       │
└──────────────┬────────────────────────────────────────▲───────────────────┘
   SSH: 강제 명령 전용 키                                 │ 5초마다 수집(scrape)
   (block / unblock / list / flood-start / flood-stop 만 허용)
┌──────────────▼──────────────────────── 테스트 DNS VM (lab) ┴───────────────┐
│ aidns-lab-ctl          허용된 동사만 실행하는 스크립트 (입력값 재검증)      │
│ nftables  table inet aidns   차단 목록(만료 시간 있음) + 카운터              │
│ named (테스트 전용, 권한 서버, 영역 lab.test, recursion no)                 │
│   ├ statistics-channels 127.0.0.1:8053 ──► bind_exporter      :9119        │
│   └ query log ───────────────────────────► dnslab-exporter    :9200        │
│                                            (출발지별 QPS + nft 카운터)      │
│ node_exporter :9100 (CPU·메모리·NIC)                                        │
│ Podman 네트워크 dnslab 10.250.10.0/24 [제안값], 게이트웨이 10.250.10.1       │
│   ├ normal-client 10.250.10.10  상시 10 qps, 성공률·지연 메트릭 :9201       │
│   └ flood-gen     10.250.10.66  시나리오 실행 중에만, 최대 90초 후 자동 종료 │
└────────────────────────────────────────────────────────────────────────────┘
```

- 10.250.10.0/24는 제가 고른 값입니다. **VPC/사내 대역과 겹치지 않는지 확인**해야 합니다.
- VM이 1대뿐이면 관리 VM의 컨테이너를 테스트 DNS VM에 함께 올리고, SSH 대상만 `localhost`로 바꾸면 됩니다. 코드는 같습니다. 대신 공격 중 자원 경합으로 대시보드도 느려질 수 있다는 점을 감수해야 합니다(B-6).

### A-2. 컴포넌트 역할

| 컴포넌트 | 위치 | 역할 | 하지 않는 일 |
|---|---|---|---|
| named(테스트) | lab 호스트 | `lab.test` 권한 응답, 통계·질의 로그 제공 | 재귀 질의, 외부 질의 |
| bind_exporter | lab 컨테이너 | BIND 통계 채널 → Prometheus 메트릭(전체 QPS, 응답 코드별 수) | 출발지별 통계 |
| dnslab-exporter | lab 호스트(systemd) | 질의 로그 → 출발지별 QPS, nft 차단 카운터·차단 목록 → 메트릭 | 탐지 판단 |
| node_exporter | lab 컨테이너 | CPU, 메모리, NIC 트래픽 | |
| normal-client | lab 컨테이너 | 정상 질의를 꾸준히 보내고 성공률·지연을 메트릭으로 노출(**사용자 관점 지표**) | |
| flood-gen | lab 컨테이너 | 고정된 대상·속도·시간으로만 폭주 질의 | 대상·속도를 외부 입력으로 받지 않음 |
| aidns-lab-ctl | lab 호스트 | SSH로 들어온 요청 중 허용된 동사만 실행, IP·TTL 재검증 | 임의 명령 실행 |
| Prometheus | mgmt | 모든 메트릭의 단일 출처 | |
| Grafana | mgmt | 시계열 대시보드, (선택) Node Graph 백업 화면 | |
| controller | mgmt | 탐지 → 분석 → 정책 → 승인 → 대응 → 검증 → 감사 기록 | 셸 명령 직접 조립 |
| LLM | 외부 또는 로컬 | 분류·설명·위험도·대응안 **제안** | 명령 실행, IP 생성 |

### A-3. 데이터 흐름

1. normal-client와 flood-gen이 `10.250.10.1:53`(호스트 named)으로 UDP 질의를 보냅니다.
2. 패킷은 호스트 nftables `inet aidns` 테이블의 input 체인을 먼저 지납니다. 차단 목록에 있으면 여기서 버려지고 카운터가 올라갑니다.
3. 통과한 질의는 named가 처리하고, 통계 채널 카운터와 질의 로그에 남습니다.
4. bind_exporter, dnslab-exporter, node_exporter, normal-client가 각각 메트릭을 노출하고, Prometheus가 5초마다 가져갑니다.
5. controller의 Detection Engine이 5초마다 PromQL로 지표를 읽어 기준선과 비교합니다.
6. 이상이 일정 횟수 연속되면 **사건(incident)**을 만들고, 근거 통계를 요약 JSON으로 만듭니다(원본 로그 아님).
7. 요약 JSON이 LLM에 전달되고, LLM 응답은 Pydantic 스키마로 검증됩니다.
8. 토폴로지 화면은 1~2초마다 controller의 `/api/topology`를 읽습니다. 이 API는 Prometheus 값과 사건 상태를 합쳐 노드·연결선 데이터로 돌려줍니다. **화면의 모든 색과 흐름 속도는 이 값에서만 나옵니다.**

### A-4. 제어 흐름과 상태 머신

```
 NORMAL
   │ 이상 지표 3회 연속(15초)
   ▼
 DETECTED ──► ANALYZING ──(LLM 실패/시간 초과)──► 규칙 기반 분석으로 대체
                 │
                 ▼
             ANALYZED ──► POLICY_CHECK ──(거부)──► MONITORING  (대응 없음, 사유 기록)
                              │ 허용
                              ▼
                       PENDING_APPROVAL ◄── 화면에 "해결" 버튼 활성화
                         │ 승인        │ 거절
                         ▼             └──► MONITORING
                      EXECUTING ──(실행 실패)──► FAILED
                         │
                         ▼
                      VERIFYING  (최대 60초, 5초 간격 검사)
                       │ 기준 충족        │ 기준 미달
                       ▼                  ▼
                    RESOLVED          VERIFY_FAILED ──► 운영자 판단(추가 대응 또는 해제)
 모든 상태 전이는 Audit 테이블에 한 줄씩 기록
```

### A-5. 장애 발생 및 복구 흐름 (시나리오 A, 시간 순)

| 시각 [추정] | 일어나는 일 | 화면 |
|---|---|---|
| 시연 10분 전부터 | normal-client가 10 qps로 질의 → 기준선 학습 | 정상 연결선 초록, 느린 흐름 |
| t=0 | "장애 발생" 클릭 → controller가 `flood-start` 요청 → flood-gen이 300 qps로 90초 동안 질의 [제안값] | |
| t≈10~20초 | Prometheus에 급증 반영(5초 수집 + 30초 rate 창) | flood-gen → named 연결선이 굵고 빨라짐 |
| t≈20~30초 | 3회 연속 이상 → DETECTED. 출발지 집중도 계산 | 해당 노드·연결선 주황 → 빨강 |
| t≈25~40초 | LLM 분석 결과 도착(외부 API 기준). 실패 시 규칙 기반 결과 표시 | 분석 패널에 공격 유형·위험도·근거 |
| 직후 | 정책 검증 결과 표시(허용/거부, 사유) | "해결" 버튼 활성화 |
| 운영자 클릭 | `block 10.250.10.66 300` 실행 → 결과(성공/실패)와 nft 상태 재조회 | 실행 결과 표시, 아직 초록 아님 |
| +5~60초 | 검증: ① 차단 카운터 증가 ② named가 받는 해당 출발지 QPS ≈ 0 ③ 전체 QPS가 기준선 범위로 복귀 ④ normal-client 성공률 ≥ 99%, 지연 정상 ⑤ 별도 dig 프로브 정상 | 기준 모두 충족 시에만 RESOLVED → 초록 |
| t=90초 | flood-gen 스스로 종료 | 차단 연결선 카운터 증가 멈춤 |
| 차단 300초 뒤 | nft 원소가 만료되어 자동 해제(자동 롤백) | 차단 표시 사라짐 |

**"서비스 장애"를 실제로 보이고 싶다면 (선택):** 테스트 named에 `systemctl set-property --runtime named CPUQuota=20%`를 걸면 저율 공격에서도 응답 지연·타임아웃이 실제로 생길 수 있습니다 [추정, 실측 필요]. `--runtime`이라 재부팅하면 사라집니다. 이렇게 한다면 발표에서 "실험실 서버 자원을 일부러 제한했다"고 밝혀야 합니다.

### A-6. 실패 경로 (설계에 포함)

| 실패 | 처리 |
|---|---|
| LLM 시간 초과(10초)·스키마 위반 | 1회 재시도 후 규칙 기반 분석으로 대체, `analysis.source = "rule_fallback"`로 화면에 명시 |
| 정책 거부 | 대응 실행 안 함. 거부 사유를 화면과 감사 로그에 남김 |
| SSH·nft 실행 실패 | FAILED 상태, 표준 오류 내용 기록, 재시도는 운영자가 버튼으로 |
| 검증 실패 | VERIFY_FAILED. 자동으로 "복구 완료" 처리하지 않음 |
| controller가 죽음 | flood-gen은 자체 90초 제한으로 종료, 차단은 nft 만료 시간으로 해제 → 시스템이 죽어도 원래 상태로 돌아감 |
| 오탐으로 정상 IP 차단 | "차단 해제" 버튼(즉시 `unblock`), 만료 시간 최대 15분 제한, 보호 대역은 처음부터 차단 불가 |

---

## B. 기술 선택 근거

### B-1. 워크플로우: 순수 Python vs LangGraph vs CrewAI vs Microsoft Agent Framework

| 기준 | 순수 Python 상태 머신 | LangGraph | CrewAI | Microsoft Agent Framework |
|---|---|---|---|---|
| 이 프로젝트 적합성 | **높음.** 흐름이 거의 일직선이고 분기 2개 | 중간~높음. 상태·분기·승인 대기를 그래프로 명시 가능 | **낮음.** 역할을 맡은 여러 에이전트가 LLM 판단으로 협업하는 구조라 "LLM이 실행 흐름을 정하지 않는다"는 원칙과 충돌 (Flows 기능을 쓰면 결국 또 하나의 워크플로우 엔진) | 중간. 워크플로우·체크포인트·사람 승인 기능은 있으나 이 규모엔 과함 |
| 구현 난이도 | 낮음 | 중간(StateGraph, 리듀서, interrupt, 체크포인터 개념 학습) | 중간 | 중간~높음 |
| 유지보수 | 코드가 곧 문서, 의존성 없음 | 라이브러리 버전 변화가 잦은 편 → 버전 고정 필요 | 의존성 많음 | 2025년 10월 공개 프리뷰로 시작한 신규 프레임워크 → 현재 안정화 상태 **[확인 필요]** |
| 장애 대응·재시도 | 직접 작성(수십 줄) | 노드별 재시도 정책 제공 | 작업 단위 재시도 | 제공 |
| 상태 관리 | SQLite에 사건 상태 저장(직접) | 체크포인터(SQLite 등)로 단계별 상태 자동 저장, 이력 조회 | 제한적 | 체크포인트 제공 |
| 사람 승인(HITL) | 상태를 `PENDING_APPROVAL`로 두고 API로 승인(단순) | `interrupt()`로 그래프를 멈추고 승인 값으로 재개, **프로세스 재시작 후에도 이어짐** | 사람 입력 기능 있으나 대화형 중심 | 제공 |
| 저사양 부담 | 없음 | 작음(라이브러리, 별도 서버 불필요) | 의존성이 무거운 편 | 중간 |
| 실질적 이점 | 디버깅 쉬움, 6시간 안에 확실 | 그래프 시각화(Mermaid 출력), 승인 대기 내구성, 단계별 상태 이력 | 이 프로젝트엔 거의 없음 | 이 프로젝트엔 거의 없음 |
| 6시간 PoC 가능성 | **높음** | 경험 있으면 가능, 처음이면 1~2시간 추가 위험 | 낮음 | 낮음 |

**권고:** 6시간 PoC는 **순수 Python**으로 만듭니다. 단, 각 단계를 `def detect(state) -> dict`처럼 **상태를 받아 변경분을 돌려주는 함수**로 짜 둡니다. 이렇게 하면 LangGraph로 옮길 때 노드 함수는 그대로 쓰고 그래프 연결 코드 30~50줄만 추가하면 됩니다(E-10에 두 방식 코드 비교).

**LangGraph를 선택한다면 강사님께 말할 수 있는 근거 (과장 없이):**
1. **승인 대기의 내구성.** `interrupt()`와 SQLite 체크포인터를 쓰면 승인을 기다리는 동안 서버가 재시작돼도 같은 사건이 같은 단계에서 이어집니다. 순수 Python에서도 할 수 있지만 직접 짜야 합니다.
2. **조건 분기가 코드 구조로 드러남.** "정책 거부 → 감시만", "검증 실패 → 운영자 판단" 같은 분기가 그래프의 조건부 연결선으로 명시되고, 그래프를 Mermaid 그림으로 출력해 발표 자료에 그대로 쓸 수 있습니다.
3. **단계별 상태 이력.** 체크포인터가 노드마다 상태를 남기므로 감사 로그와 대조할 수 있습니다.
4. **LLM 노드만 재시도.** 노드 단위 재시도 정책으로 외부 API 일시 오류를 LLM 단계에서만 처리합니다.

**LangGraph를 쓰지 않는 편이 나은 이유 (솔직한 판단):** 이 흐름은 LLM이 다음 단계를 고르는 "에이전트 루프"가 아니라 순서가 정해진 파이프라인입니다. LangGraph의 강점(순환, 여러 에이전트, LLM 주도 분기)을 거의 쓰지 않습니다. 6시간 제약에서는 새 추상화를 배우고 디버깅하는 시간이 이점보다 큽니다.

**에이전트라는 말:** 노드 7개를 각각 "에이전트"라고 부를 필요가 없고, 그렇게 부르면 오히려 공격받습니다. LLM을 쓰는 단계는 분석 하나뿐이고 나머지는 결정론적 코드입니다. **독립 에이전트 서버 여러 개보다 프로세스 하나 안의 역할별 모듈이 맞습니다.** 서버를 쪼개면 네트워크 오류·인증·배포 대상만 늘어나고 얻는 것이 없습니다.

### B-2. LLM 운용 방식

| 기준 | A. 외부 API | B. 로컬 LLM (CPU) | C. Hybrid |
|---|---|---|---|
| 하드웨어 | 불필요 | RAM 4~8 GB 이상, 코어 많을수록 유리 | B와 같음 |
| 응답 시간 | 수 초 [추정] | 수십 초~1분 이상 [추정] | 경로에 따라 다름 |
| 출력 품질(구조화 JSON) | 좋음 | 3B 이하에서 형식 오류 빈도 높음 → 재시도·검증 필수 | |
| 외부 의존 | 네트워크·키·비용 | 없음 | 둘 다 |
| 데이터 반출 | 있음(요약·가명화로 줄임) | 없음 | 경로 정책 필요 |
| PoC 복잡도 | 낮음 | 중간(모델 설치·튜닝) | **높음** |

**CPU 로컬 LLM 현실성** (4비트 양자화 Q4_K_M 기준, 4 vCPU 가정, **모두 [추정], 실측 필요**)

| 모델 | 파일 크기 | 필요 RAM | 생성 속도 | 이 프로젝트 판단 |
|---|---|---|---|---|
| Qwen2.5 1.5B Instruct | 약 1 GB | 약 2 GB | 초당 10~20 토큰 | 돌아가지만 JSON 형식·판단 품질 불안 |
| Qwen2.5 3B Instruct / Qwen3 4B(생각 모드 끔) | 약 2~2.5 GB | 약 3~4 GB | 초당 5~10 토큰 | **CPU에서 쓸 만한 하한선.** 단 Qwen2.5 3B는 상업 이용이 제한된 라이선스라 판매를 고려하면 Qwen3 계열(Apache 2.0) 우선 **[확인 필요]** |
| Qwen2.5 7B Instruct / Qwen3 8B | 약 4.7~5 GB | 약 6~8 GB | 초당 2~5 토큰 | 품질 낫지만 200토큰 응답에 1분 안팎 |
| DeepSeek-R1-Distill-Qwen 1.5B / 7B | 위와 비슷 | 위와 비슷 | 위와 비슷 | **비권장.** 추론 모델이라 답 전에 긴 생각 과정(`<think>`)을 출력해 CPU에서 몇 배 느리고, 짧은 JSON 출력에 불리 |
| DeepSeek-V3 / R1 (원본) | 671B 파라미터 MoE(토큰당 약 37B 활성) | 4비트로도 수백 GB | — | **로컬 불가.** 소형 Distill 모델과 전혀 다른 모델. API로만 현실적 |

- CPU에서는 출력보다 **입력(프롬프트) 처리**도 느립니다. 입력을 800토큰 안쪽으로 유지해야 합니다.
- Ollama는 JSON 스키마를 지정한 구조화 출력(`format`)을 지원하고, OpenAI 호환 엔드포인트(`/v1/chat/completions`)도 제공합니다 **[확인 필요: 설치 버전]**.

**권고:** **A(외부 API) + 규칙 기반 대체 분석.** 외부 API를 쓸 수 없다면(Q5) **B: 별도 VM(RAM 8 GB 이상)에 Qwen 3~4B급 Instruct 모델**, 분석은 비동기로 돌리고 화면에는 "분석 중"을 표시합니다. **C(Hybrid)는 PoC에서 제외**하고 확장 항목으로 둡니다.

**LLM에 보내는 데이터를 통계 요약으로 제한하는 것은 맞습니다.** 이유는 세 가지입니다. (1) 원본 로그는 토큰 비용·지연이 크고 저사양 로컬 모델은 처리 불가, (2) 개인정보·내부 정보 반출 최소화, (3) 판단 근거가 탐지 엔진의 수치로 고정되므로 재현 가능. 추가로 **IP를 `SRC_1` 같은 가명으로 바꿔 보내고 응답의 가명을 로컬에서 실제 IP로 되돌리면**, LLM은 실제 IP를 보지도 만들지도 못합니다.

보내는 요약 예시:

```json
{
  "incident_id": "inc-20261218-001",
  "window_seconds": 30,
  "baseline": {"total_qps_mean": 10.2, "total_qps_std": 1.1, "nxdomain_ratio_mean": 0.01},
  "current": {"total_qps": 305.4, "nxdomain_ratio": 0.0, "servfail_ratio": 0.0,
              "probe_success_ratio": 0.97, "probe_latency_ms_p50": 4.0, "named_cpu_percent": 38},
  "top_sources": [
    {"ref": "SRC_1", "qps": 295.1, "share": 0.966, "unique_qnames": 1, "top_qname_pattern": "www.<zone>"},
    {"ref": "SRC_2", "qps": 10.1, "share": 0.033, "unique_qnames": 4, "top_qname_pattern": "*.<zone>"}
  ],
  "rule_findings": ["TOTAL_QPS_ABOVE_BASELINE", "SINGLE_SOURCE_CONCENTRATION"],
  "allowed_actions": ["BLOCK_SOURCE", "MONITOR_ONLY", "NO_ACTION"]
}
```

**모델 교체(LLM Adapter):** 두 가지 구현이면 대부분 덮습니다. ① OpenAI 호환 API 어댑터(OpenAI, DeepSeek API, Qwen의 호환 모드, Ollama의 `/v1`, vLLM이 이 형식을 제공) ② Anthropic Claude 전용 SDK 어댑터. 모델 이름은 코드가 아니라 환경 변수로 받습니다. 다만 **모델을 바꾸면 같은 프롬프트에도 판단과 형식 준수율이 달라지므로 "교체 가능"이지 "동일 성능 보장"은 아닙니다.** 모델을 바꿀 때마다 E-11의 분석 검증 케이스를 다시 돌려야 합니다.

### B-3. Prometheus / Grafana / Loki

| 도구 | PoC 포함 | 이유 |
|---|---|---|
| Prometheus | **포함** | 탐지 엔진·검증·토폴로지·Grafana가 **같은 수치**를 쓰게 하는 단일 출처. 화면과 판단이 다르다는 지적을 막음 |
| node_exporter | **포함** | CPU·메모리·NIC |
| bind_exporter | **포함** | 전체 질의 수, 응답 코드(NOERROR/NXDOMAIN/SERVFAIL) 수. 정확한 메트릭 이름은 `/metrics`에서 확인 **[확인 필요]** |
| Grafana | **포함** | 시계열 패널(QPS, 응답 코드 비율, 정상 클라이언트 성공률, 차단 카운터) |
| Loki | **제외(확장)** | 출발지별 집계는 짧은 Python 파서로 충분. Loki는 로그 검색이 필요해질 때 추가 |

Prometheus 수집 주기는 시연용으로 5초 [제안값]입니다. 탐지까지 최소 15~30초 걸리는 이유가 여기 있으며, 이를 숨기지 말고 "수집 주기 × 연속 판정 횟수"로 설명하면 됩니다.

### B-4. 실시간 토폴로지 시각화

| 기준 | Kiali | Grafana Node Graph | Cytoscape.js | D3.js | 기타 |
|---|---|---|---|---|---|
| 전제 조건 | **Istio 서비스 메시 + Envoy 사이드카 텔레메트리** | Grafana + 노드/연결선 형식의 데이터 소스 | 브라우저 JS 라이브러리 | 브라우저 JS 라이브러리 | Vizceral(Netflix, 흐름 입자 애니메이션) — 저장소 보관(archived) 상태 |
| BIND9·WireGuard 연동 | **사실상 불가.** 메시 트래픽이 없으면 그래프가 생기지 않음 | 가능(데이터를 만들어 주면) | 가능(API로 데이터 제공) | 가능 | |
| 트래픽 흐름 애니메이션 | 있음(메시 트래픽 기준) | **없음.** 새로고침마다 다시 그리는 정적 그래프 | 기본 기능은 아니나 점선 오프셋 애니메이션으로 쉽게 구현 | 직접 구현 | |
| 노드·선 색 변경 | 있음 | 노드 테두리 비율 색(`arc__` 필드), 연결선 색·굵기 필드는 Grafana 버전별 지원 차이 **[확인 필요]** | 데이터 속성 → 스타일 매핑 | 직접 구현 | |
| 자동 레이아웃 | 있음 | 있음 | 내장 레이아웃(breadthfirst, cose 등) | 직접(force 레이아웃 정도) | |
| 구현 난이도 | 이 환경에선 해당 없음 | **가장 낮음**(코드 거의 없음) | 낮음~중간(HTML 1개, 100~150줄) | **높음** | |
| Rocky Linux | 무관(K8s 필요) | 컨테이너로 실행 | 정적 파일 | 정적 파일 | |

**Kiali를 그대로 쓰지 않는 이유:** Kiali는 Istio가 수집한 서비스 간 요청 메트릭을 그래프로 그리는 서비스 메시 관측 도구입니다. 이 프로젝트의 트래픽은 메시 밖의 UDP DNS 질의라 Kiali에 들어갈 데이터 자체가 없습니다. Istio 메트릭 이름을 흉내 낸 가짜 데이터를 넣는 방법은 원칙(실제 데이터 연동)에 어긋나므로 권하지 않습니다.

**권고:**
- **메인 화면: Cytoscape.js 한 페이지.** FastAPI가 정적 HTML로 제공. 노드 6~7개라 `breadthfirst` 자동 레이아웃으로 배치가 해결되고, 디자인은 스타일 몇 줄이면 됩니다.
  - 연결선 굵기 = log(실제 QPS), 점선 흐름 속도 = 실제 QPS에 비례, 색 = 탐지 엔진 상태(초록/주황/빨강), 차단된 연결선 = 회색 점선 + 차단 카운터 표시.
  - 데이터는 `/api/topology`(Prometheus 값)에서만 오고, 값이 0이면 흐름도 멈춥니다. 이것이 "가짜 애니메이션이 아니다"의 근거입니다.
- **보조 화면: Grafana 시계열 대시보드.** 같은 Prometheus 값을 시간 축으로 보여줘 토폴로지 숫자를 교차 확인.
- **백업 화면: Grafana Node Graph.** Cytoscape 화면이 시연 중 문제가 생기면 쓰는 코드 없는 대안. 애니메이션은 없다는 점을 알고 쓸 것.

### B-5. 지식 그래프(Neo4j / GraphRAG)

| 기준 | SQLite + Python | Neo4j | GraphRAG |
|---|---|---|---|
| 이 PoC에서 필요한 관계 | 사건 ↔ 출발지 IP ↔ 대응 ↔ 검증 결과 (1:N 몇 개) | 다단계 관계 탐색(IP → 도메인 → 위협 인텔 → 다른 사건) | 대량 비정형 문서를 LLM 검색에 활용 |
| 운영 부담 | 파일 1개 | JVM, 메모리 1~2 GB 이상 [추정] | 색인 구축·LLM 호출 비용 큼 |
| 6시간 PoC | 적합 | 부적합 | 부적합 |

**권고: 도입하지 않습니다.** 지금 질문은 "어떤 IP가 얼마나 보냈나"라는 집계이지 관계 탐색이 아닙니다. 위협 인텔리전스 피드, 여러 사건 사이의 연결 추적이 요구될 때 확장 항목으로 검토합니다.

### B-6. 통신 방식과 배포 위치

| 기술 | PoC | 이유 |
|---|---|---|
| REST(FastAPI) | **사용** | 브라우저 ↔ controller. 그 밖의 서비스 간 통신이 없음 |
| SSH 강제 명령 | **사용** | controller → lab VM 대응 채널. 별도 API 서버 없이 허용 동작만 실행하게 강제 |
| gRPC | 제외 | 서비스 간 고빈도 호출이 없음 |
| Kafka / RabbitMQ | 제외 | 이벤트 초당 수 건, 소비자 1개. 큐는 장애 지점만 늘림 |
| MCP | 제외 | 아래 참고 |

**MCP가 필요한가:** 아닙니다. MCP(Model Context Protocol)는 LLM 애플리케이션이 외부 도구·데이터에 접근하는 방식을 표준화한 프로토콜이지, 에이전트 간 통신 규격이 아닙니다(에이전트 간 통신용으로는 A2A 같은 별도 규격이 있습니다). 그리고 이 설계는 **LLM이 도구를 호출하지 않는 것**이 핵심 원칙이므로, MCP로 방화벽 도구를 LLM에 노출하면 오히려 원칙에 반합니다.

**AI 분석 서버를 BIND와 같은 VM에 둘 것인가:**

| 기준 | 같은 VM | 별도 관리 VM(권장) |
|---|---|---|
| 장애 격리 | 공격으로 CPU가 차면 탐지·대시보드도 느려짐 | 공격받는 서버와 관측·대응 시스템이 분리 |
| 보안 | LLM API 키·대시보드가 공격 노출 서버에 있음 | 키와 관리 화면이 관리망에만 |
| 권한 | controller에 높은 권한이 같은 서버에 생김 | lab VM에는 강제 명령 키 하나만 |
| 비용·준비 | VM 1대 | VM 2대 |

### B-7. 클라우드 비종속(Cloud-Agnostic) 설계

**실제 종속이 생기는 지점:**

| 지점 | 종속 내용 | 이 설계의 처리 |
|---|---|---|
| VM 생성·네트워크 | 콘솔·API·Terraform 프로바이더가 클라우드별 | VM 생성은 수동/클라우드별, **VM 안의 구성은 동일**(Rocky + Podman) |
| 클라우드 방화벽 | AWS 보안 그룹은 **허용 규칙만** 있음(거부 불가) → 거부는 NACL(규칙 수 제한, 상태 비저장). Azure NSG는 우선순위 있는 거부 규칙 가능. NHN Cloud 보안 그룹도 허용 규칙 중심이며 별도 네트워크 ACL 기능 존재 **[확인 필요]** | **호스트 nftables를 기본 차단 지점**으로. 클라우드 방화벽은 어댑터 인터페이스만 정의 [미구현] |
| 로드밸런서·관리형 DNS·관리형 DB | 서비스별 API | 쓰지 않음(BIND, SQLite/PostgreSQL 직접 운영) |
| 비밀 관리·IAM | KMS, IAM 역할 | 환경 변수·파일 권한(PoC). 확장 시 Vault 등 중립 도구 검토 |
| 컨테이너 레지스트리 | ECR, ACR 등 | 공개 이미지 + 로컬 빌드 |
| Kubernetes | 쓰더라도 LB·스토리지 클래스·CNI·인그레스가 클라우드별로 달라짐 | **쓰지 않음.** K8s 자체가 비종속을 보장하지 않음 |
| LLM | 공급자별 API·모델 특성 | LLM 어댑터 + 스키마 검증 + 규칙 기반 대체 |

**제안하신 설계 항목 판단:** OCI 컨테이너, Podman, 방화벽 어댑터, REST, SDK와 핵심 로직 분리, JSON 이벤트 형식(Pydantic 검증) — **모두 타당합니다.** DB는 PoC에서 SQLite, 여러 인스턴스가 필요해지면 PostgreSQL로 옮깁니다(SQLAlchemy 등으로 SQL 방언 의존 최소화). 단, **Podman 자체가 "Rocky 기준"이라는 점**은 알아 두세요. 다른 OS에서는 Docker로도 같은 이미지가 돌아가므로 이미지 수준에서 비종속입니다.

---

## C. 현실적인 구현 계획

### C-1. 6시간 일정 (1인, VM과 dnf 설치 가능 상태 가정 — Q10)

| 시간 | 작업 | 끝났다고 판단하는 기준 |
|---|---|---|
| 0:00–0:30 | 환경 확인(OS 버전, SELinux, firewalld, 대역, 디스크), 0장 답 반영 | E-11의 환경 점검 명령 결과 기록 |
| 0:30–1:10 | 테스트 named + `lab.test` 영역 + 통계 채널 + 질의 로그 | `dig @10.250.10.1 www.lab.test` 응답, `curl 127.0.0.1:8053` 응답 |
| 1:10–1:50 | Podman 네트워크, normal-client, flood-gen 이미지(짧게 1회 실행 시험) | 질의 로그에 두 출발지 IP가 찍힘 |
| 1:50–2:30 | bind_exporter, node_exporter, dnslab-exporter, Prometheus, Grafana 기본 패널 | Prometheus 화면에서 출발지별 QPS 그래프 |
| 2:30–3:10 | nft 테이블 + aidns-lab-ctl + SSH 강제 명령 키 | controller 쪽에서 `block`/`unblock`/`list` 수동 실행 성공, 허용 외 명령 거부 확인 |
| 3:10–3:50 | Detection Engine(기준선+하한값) + 사건 상태 SQLite | flood 시 15~30초 안에 DETECTED |
| 3:50–4:20 | LLM 어댑터 + 스키마 검증 + 규칙 기반 대체 | API 키 없앤 상태에서도 대체 분석으로 흐름 진행 |
| 4:20–4:45 | Policy Controller + 승인 API + Verifier + 감사 로그 | 정책 거부 케이스 1개, 허용 케이스 1개, 검증 성공/실패 판정 |
| 4:45–5:30 | Cytoscape 토폴로지 + 버튼 3개(장애 발생 / 해결 / 차단 해제) | 화면 색·흐름이 Prometheus 값에 따라 바뀜 |
| 5:30–6:00 | 처음부터 끝까지 2회 리허설, 화면 녹화(백업) | 두 번 다 RESOLVED까지 도달 |

**솔직한 평가:** 막힘 없이 진행해야 겨우 들어오는 일정입니다. 흔히 시간을 잡아먹는 곳은 SELinux 거부, firewalld와 Podman 네트워크 상호작용, bind_exporter의 통계 형식(JSON/XML) 불일치입니다. 밀리면 **시각화를 Grafana Node Graph(백업 화면)로 대체**하고 Cytoscape를 포기하는 순서로 줄이세요. 탐지·정책·대응·검증은 줄이면 안 되는 핵심입니다.

### C-2. 범위 구분

| 구분 | 항목 |
|---|---|
| **필수(PoC)** | 테스트 named, 정상/폭주 트래픽 생성기, 메트릭 수집, 기준선 기반 탐지, LLM 분석 + 대체 분석, 정책 검증, 승인 후 nft 차단(만료 시간), 다단계 검증, 감사 로그, 토폴로지 화면, 버튼 3개 |
| **선택(시간 남으면)** | Grafana Node Graph 백업 화면, CPUQuota로 실제 서비스 저하 시연, 무작위 서브도메인(NXDOMAIN) 공격 모드, LangGraph로 감싸기 |
| **확장(PoC 이후, [미구현])** | 시나리오 B(WireGuard), 시나리오 C(방화벽 오류), 클라우드 방화벽 어댑터 구현, Loki, 로컬 LLM/Hybrid, PostgreSQL, 위협 인텔리전스, 지식 그래프, BIND RRL 비교 실험, 자동 대응(승인 없는) 모드 |

시나리오 B·C를 확장으로 둘 때 화면에서는 WireGuard 노드를 회색 "미연동"으로 표시하거나 아예 빼세요. 연결되지 않은 노드를 초록으로 그리면 안 됩니다.

---

## D. 강사님 예상 질문과 답변

각 답은 **근거 / 한계 / 반론 대응** 순서입니다.

**1. 왜 단순 Python이 아니라 LangGraph를 사용했는가?**
- (순수 Python으로 갔다면) 근거: 흐름이 정해진 파이프라인이고 LLM이 다음 단계를 고르지 않습니다. 상태 머신과 SQLite로 같은 기능을 더 적은 의존성으로 구현했습니다.
- (LangGraph로 갔다면) 근거: 승인 대기 중 재시작에도 이어지는 체크포인트, 조건 분기의 명시, 단계별 상태 이력, LLM 노드 한정 재시도(B-1).
- 한계: LangGraph의 핵심 장점인 순환·다중 에이전트는 이 프로젝트에서 쓰지 않습니다.
- 반론 대응: "그럼 왜 썼나?" → "기능이 아니라 상태 내구성과 흐름의 가시성 때문이며, 노드 함수는 프레임워크와 분리되어 있어 제거해도 동작합니다."

**2. LangGraph가 없으면 구현이 불가능한가?**
- 근거: 아닙니다. 노드 함수가 프레임워크와 무관하게 작성되어 있습니다(E-10).
- 한계: 체크포인트·재시도를 직접 짜면 코드가 늘고 검증할 것이 늘어납니다.
- 반론 대응: 같은 노드 함수로 두 실행 방식을 보여 줄 수 있습니다.

**3. AI가 직접 방화벽을 조작하면 위험하지 않은가?**
- 근거: 그래서 조작하지 않습니다. LLM 출력은 열거형 대응 종류와 후보 참조(`SRC_1`)뿐이고, 명령은 Response Engine이 고정 형식으로 만들며, lab VM의 스크립트가 IP 대역·보호 목록·TTL을 **다시** 검증합니다. SSH 키는 허용 동사 외에는 실행할 수 없습니다.
- 한계: controller 서버 자체가 탈취되면 테스트 대역 IP는 차단할 수 있습니다. 피해 범위는 "테스트 대역, 최대 15분"으로 제한됩니다.
- 반론 대응: 3중 검증(스키마 → 정책 → 실행 측 재검증)과 최소 권한 키를 시연할 수 있습니다(허용 외 명령 거부 화면).

**4. LLM이 잘못된 분석을 하면 어떻게 하는가?**
- 근거: 대응 대상은 탐지 엔진의 수치 근거로 정해지고 LLM은 그 안에서만 고릅니다. 정책이 위험도·대상·범위를 다시 검사하고, 사람이 승인하며, 실행 뒤 검증이 실패하면 복구로 처리하지 않습니다.
- 한계: LLM이 공격 유형을 잘못 이름 붙이거나 위험도를 낮게 매길 수 있습니다. 이는 설명의 품질 문제이고, 대응 대상 오류로는 이어지지 않도록 설계했습니다.
- 반론 대응: 규칙 기반 판정과 LLM 판정이 다르면 화면에 둘 다 표시하고 "불일치"로 표시합니다.

**5. 외부 LLM API가 중단되면?**
- 근거: 10초 시간 초과 + 1회 재시도 후 규칙 기반 분석으로 대체되고, 탐지·정책·대응·검증은 그대로 동작합니다. 시연 중 API 키를 빼고 보여 줄 수 있습니다.
- 한계: 대체 분석은 미리 정한 패턴(단일 출발지 집중, NXDOMAIN 급증)만 설명합니다.

**6. GPU가 없는데 LLM을 어떻게 쓰는가?**
- 근거: 기본은 외부 API입니다. 로컬이 필요하면 3~4B급 모델을 4비트 양자화해 CPU에서 돌릴 수 있으나 응답이 수십 초 걸린다는 측정값(직접 측정 후 기입)을 제시합니다.
- 한계: CPU 소형 모델은 판단 품질과 JSON 형식 준수율이 낮습니다. DeepSeek-V3 원본은 로컬 불가입니다.

**7. 왜 특정 클라우드에 종속되지 않는가?**
- 근거: 차단 지점이 호스트 nftables이고, 실행 단위가 OCI 컨테이너, 저장소가 SQLite, LLM이 어댑터 뒤에 있습니다. 클라우드 API를 호출하는 코드가 핵심 경로에 없습니다.
- 한계: VM 생성과 클라우드 보안 그룹 설정은 클라우드마다 다릅니다. 클라우드 방화벽 어댑터는 인터페이스만 있고 구현하지 않았습니다.
- 반론 대응: "AWS 보안 그룹은 거부 규칙이 없다"는 사실이 호스트 방화벽을 기본으로 한 근거입니다.

**8. Kiali를 그대로 쓰지 않는 이유는?**
- 근거: Kiali는 Istio 메시의 요청 텔레메트리로 그래프를 만듭니다. BIND9 UDP 질의는 메시 밖에 있어 데이터가 없습니다.
- 반론 대응: "K8s에 BIND를 올리면?" → UDP DNS를 메시에 넣어도 Istio의 L7 요청 지표가 DNS 질의 단위로 나오지 않고, 시연 목적에 비해 구성 부담이 너무 큽니다.

**9. 트래픽이 움직이는 화면은 어떤 데이터에 근거하는가?**
- 근거: 연결선 굵기·흐름 속도 = Prometheus의 출발지별 QPS(질의 로그 집계), 차단선 = nft 규칙 카운터, 노드 색 = 탐지 엔진 상태. Grafana 시계열과 같은 값이며 `/api/topology` JSON을 열어 숫자를 보여 줄 수 있습니다.
- 한계: 흐름 점선은 "패킷 하나하나"가 아니라 초당 질의량을 속도로 바꾼 표현입니다. 수집 주기 때문에 5~15초 지연이 있습니다.

**10. 장애 발생 버튼은 실제로 어떤 장애를 일으키는가?**
- 근거: 테스트 대역의 고정 IP 컨테이너가 테스트 named에 정해진 속도(300 qps)로 최대 90초 질의합니다. 대상·속도·시간은 서버 쪽 스크립트에 고정되어 있고 버튼은 시작만 요청합니다.
- 한계: 저율이라 실제 운영 DDoS(수만~수백만 qps, 분산 출발지)와 규모가 다르며, 단일 출발지라 분산 공격은 재현하지 않습니다.

**11. 해결 버튼을 누르면 실제로 무엇이 수행되는가?**
- 근거: 정책을 통과한 대응안(`BLOCK_SOURCE 10.250.10.66, TTL 300초`)의 승인이 기록되고, lab VM의 nft 차단 목록에 만료 시간과 함께 추가됩니다. 실행 결과는 `nft list set`으로 다시 확인합니다.

**12. 복구됐다는 것을 어떻게 증명하는가?**
- 근거: 다섯 기준을 모두 만족해야 RESOLVED입니다. ① 차단 카운터 증가(공격이 계속 들어오는데 막힘) ② named가 받는 해당 출발지 QPS ≈ 0 ③ 전체 QPS가 기준선 범위 ④ 정상 클라이언트 성공률 ≥ 99%, 지연 정상 ⑤ 별도 dig 프로브 성공. 각 값과 판정 시각이 감사 로그에 남습니다.
- 한계: 판정 기준값(99% 등)은 제가 정한 값이며 운영 SLO에서 나온 값이 아닙니다.

**13. 지식 그래프가 꼭 필요한가?** 아니요. 현재 질문이 집계이지 관계 탐색이 아니라서 SQLite로 충분합니다(B-5). 위협 인텔·사건 간 연결이 필요해지면 검토합니다.

**14. MCP가 필요한가?** 아니요. 에이전트 간 통신 규격이 아니고, LLM에게 도구를 주지 않는 설계 원칙과도 맞지 않습니다(B-6).

**15. 공격을 잘못 탐지하면?**
- 근거: 하한값 + 기준선 + 연속 3회 조건으로 일시적 급증을 거르고, 대응은 승인 기반이며, 오탐이면 "대응 안 함"으로 종료하고 사유를 기록합니다.
- 한계: 기준선 학습 시간이 짧아(시연 10분) 통계적 신뢰도가 낮습니다. 실제 운영이라면 요일·시간대 패턴을 반영해야 합니다.

**16. 정상 사용자 IP를 잘못 차단하면?**
- 근거: 보호 대역은 차단 불가, 차단은 항상 만료 시간(최대 15분), "차단 해제" 버튼으로 즉시 해제, 모든 차단은 승인자와 함께 기록.
- 한계: 여러 사용자가 NAT 뒤 같은 IP를 쓰면 함께 차단됩니다. 실제 운영에선 IP 차단보다 속도 제한(RRL)이 먼저입니다.

**17. 기존 IDS/IPS와 다른 점은?**
- 근거: Suricata 같은 IDS/IPS는 패킷을 시그니처·프로토콜 분석으로 검사하는 탐지·차단 엔진입니다. 이 시스템은 탐지 엔진이라기보다 **탐지 이후의 흐름(설명 → 정책 검증 → 승인 → 대응 → 복구 검증 → 기록)을 묶는 운영 자동화 계층**입니다.
- 한계: 탐지 정확도는 IDS/IPS보다 낫다고 말할 수 없습니다. 탐지는 단순 통계입니다.
- 반론 대응: IDS 경보를 이벤트 입력으로 받는 것은 확장으로 가능합니다(이벤트 형식이 JSON이라서).

**18. BIND9의 RRL과 AI 기반 탐지는 어떻게 다른가?**
- 근거: RRL은 BIND 안에서 같은 응답을 같은 클라이언트 대역에 초당 몇 개 이상 보내지 않도록 응답을 버리거나(drop) 잘라서(TC) 보내는 기능으로, 주로 반사·증폭 공격 완화용입니다. 즉시·저비용으로 동작하는 1차 방어입니다. 이 시스템은 서버 밖에서 지표를 보고, 원인을 설명하고, 사람 승인을 거쳐 네트워크 수준 차단과 복구 검증까지 하는 2차 운영 계층입니다.
- 한계: 처리 속도·비용은 RRL이 압도적으로 낫습니다. 실제 운영에서는 RRL을 켜 두는 것이 맞고, 이 시스템은 RRL을 대체하지 않습니다.
- 반론 대응: RRL은 응답을 줄일 뿐 질의 유입과 그 처리 부담은 남습니다. "RRL로 충분하지 않나"라는 질문에는 "충분한 경우가 많고, 이 시스템의 가치는 탐지 성능이 아니라 대응 과정의 통제와 증명"이라고 답하는 것이 정직합니다.

---

## E. 실제 구현 단계 (Rocky Linux 9 기준, 미실행)

### E-1. 디렉터리 구조 [제안값]

```
dns-ai-sec/
├── lab/                       # 테스트 DNS VM에 올라가는 것
│   ├── named/  named.conf.lab, lab.test.zone
│   ├── nft/    aidns.nft, aidns-nft.service
│   ├── ctl/    aidns-lab-ctl, sudoers.aidns
│   ├── exporter/ dnslab_exporter.py, dnslab-exporter.service
│   └── gen/    Containerfile, dnsgen.py
├── mgmt/                      # 관리 VM
│   ├── prometheus/prometheus.yml
│   ├── controller/
│   │   ├── app/  main.py, workflow.py, detect.py, llm.py, policy.py,
│   │   │         respond.py, verify.py, audit.py, schemas.py
│   │   ├── policy.yaml
│   │   ├── static/topology.html
│   │   └── Containerfile
│   └── run-mgmt.sh
└── docs/  validation.md       # 실제 실행 결과 기록
```

### E-2. 패키지

```bash
# [테스트 DNS VM]
sudo dnf install -y bind bind-utils podman nftables python3 policycoreutils-python-utils
named -v            # BIND 버전 확인 (9.16 이상인지)
```

```bash
# [관리 VM]
sudo dnf install -y podman bind-utils python3.12
```

Rocky 9 기본 Python은 3.9입니다. LangGraph 등 최신 라이브러리는 3.10 이상을 요구할 수 있어 **controller는 `python:3.12-slim` 컨테이너로** 돌리는 것을 권합니다 **[확인 필요: 쓰는 라이브러리 버전의 요구 사항]**.

### E-3. 테스트 named 설정

`/etc/named.conf` (테스트 전용 VM이므로 통째로 교체. 기존 파일은 먼저 백업)

```bash
sudo cp -a /etc/named.conf /etc/named.conf.bak.$(date +%F)
```

```
acl "dnslab" { 10.250.10.0/24; 127.0.0.1; };

options {
    listen-on port 53 { any; };
    listen-on-v6 { none; };
    directory "/var/named";
    dump-file "/var/named/data/cache_dump.db";
    statistics-file "/var/named/data/named_stats.txt";
    allow-query { dnslab; };
    recursion no;                 // 외부로 질의가 나가지 않게
    querylog yes;
    pid-file "/run/named/named.pid";
};

statistics-channels {
    inet 127.0.0.1 port 8053 allow { 127.0.0.1; };
};

logging {
    channel default_debug { file "data/named.run"; severity dynamic; };
    channel querylog {
        file "data/query.log" versions 3 size 50m;
        print-time yes;
        severity info;
    };
    category queries { querylog; };
};

zone "lab.test" IN {
    type master;                  // 9.16 이상은 "primary"도 가능
    file "lab.test.zone";
    allow-update { none; };
};
```

`/var/named/lab.test.zone`

```
$TTL 60
@   IN SOA ns1.lab.test. admin.lab.test. ( 2026121801 300 60 86400 60 )
    IN NS  ns1.lab.test.
ns1  IN A 10.250.10.1
www  IN A 10.250.10.100
mail IN A 10.250.10.101
api  IN A 10.250.10.102
```

```bash
sudo chown root:named /var/named/lab.test.zone && sudo restorecon -v /var/named/lab.test.zone
sudo named-checkconf && sudo named-checkzone lab.test /var/named/lab.test.zone
sudo systemctl enable --now named
curl -s http://127.0.0.1:8053/json | head -c 300; echo   # JSON 통계 지원 여부 확인
sudo ausearch -m avc -ts recent | tail                 # SELinux 거부 확인 (8053 포트 등)
```

8053 바인딩이 SELinux에 막히면 `sudo semanage port -a -t dns_port_t -p tcp 8053` **[확인 필요]**. `/json`이 404면 XML(`/xml/v3`)만 지원하는 빌드이므로 bind_exporter 설정을 맞춥니다.

### E-4. nftables 전용 테이블

firewalld 테이블은 건드리지 않고 별도 테이블을 둡니다. **`nftables.service`는 켜지 마세요.** 이 서비스는 중지할 때 전체 규칙을 비우므로 firewalld 규칙까지 지울 수 있습니다.

`/etc/nftables/aidns.nft`

```
table inet aidns
delete table inet aidns
table inet aidns {
    set blocklist4 {
        type ipv4_addr
        flags timeout
        timeout 300s
    }
    chain input {
        type filter hook input priority -10; policy accept;
        ip saddr @blocklist4 meta l4proto { tcp, udp } th dport 53 counter drop comment "aidns-drop"
    }
}
```

`/etc/systemd/system/aidns-nft.service`

```
[Unit]
Description=AI DNS lab nftables table
After=firewalld.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/nftables/aidns.nft
ExecStop=/usr/sbin/nft delete table inet aidns

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now aidns-nft
sudo nft list table inet aidns
sudo firewall-cmd --reload && sudo nft list table inet aidns   # firewalld 재적용 뒤에도 남는지 [확인 필요]
```

컨테이너 → 호스트 53번 질의가 firewalld에 막히면, Podman 브리지 인터페이스가 속한 영역에 dns 서비스를 허용해야 합니다(`firewall-cmd --get-active-zones`로 확인) **[확인 필요]**.

### E-5. 대응 실행 스크립트 (SSH 강제 명령)

`/usr/local/sbin/aidns-lab-ctl` (root 소유, 0750)

```bash
#!/usr/bin/bash
# 허용 동사만 실행. 입력은 SSH_ORIGINAL_COMMAND. controller 쪽 검증과 별개로 여기서 다시 검증한다.
set -euo pipefail
LAB_PREFIX="10.250.10."                 # 차단 허용 대역 [제안값]
PROTECTED=("10.250.10.1")               # 게이트웨이(=named) 보호
FLOOD_IMG="localhost/dnslab-gen:poc"
log(){ logger -t aidns-lab-ctl "$*"; echo "$*"; }

read -r -a ARGS <<< "${SSH_ORIGINAL_COMMAND:-}"
VERB="${ARGS[0]:-}"; IP="${ARGS[1]:-}"; TTL="${ARGS[2]:-300}"

valid_ip(){
  [[ "$1" =~ ^10\.250\.10\.([0-9]{1,3})$ ]] || return 1
  (( BASH_REMATCH[1] >= 2 && BASH_REMATCH[1] <= 254 )) || return 1
  for p in "${PROTECTED[@]}"; do [[ "$1" == "$p" ]] && return 1; done
  return 0
}

case "$VERB" in
  block)
    valid_ip "$IP" || { log "DENY block $IP"; exit 2; }
    [[ "$TTL" =~ ^[0-9]+$ ]] && (( TTL >= 30 && TTL <= 900 )) || { log "DENY ttl $TTL"; exit 2; }
    nft add element inet aidns blocklist4 "{ $IP timeout ${TTL}s }"
    log "BLOCK $IP ttl=${TTL}s" ;;
  unblock)
    valid_ip "$IP" || { log "DENY unblock $IP"; exit 2; }
    nft delete element inet aidns blocklist4 "{ $IP }" || true
    log "UNBLOCK $IP" ;;
  list)
    nft -j list set inet aidns blocklist4 ;;
  flood-start)
    if podman container exists flood-gen; then log "DENY flood already running"; exit 3; fi
    podman run -d --rm --name flood-gen --network dnslab --ip 10.250.10.66 \
      --stop-timeout 2 "$FLOOD_IMG" --mode flood --target 10.250.10.1 --rate 300 --duration 90
    log "FLOOD start" ;;
  flood-stop)
    podman stop flood-gen 2>/dev/null || true
    log "FLOOD stop" ;;
  *)
    log "DENY verb '$VERB'"; exit 2 ;;
esac
```

계정과 권한:

```bash
# [테스트 DNS VM]
sudo useradd -r -m -s /bin/bash aidnsctl
sudo install -d -m 700 -o aidnsctl -g aidnsctl /home/aidnsctl/.ssh
# 관리 VM에서 만든 공개키를 아래 형식 한 줄로 authorized_keys에 넣는다
#   restrict,command="sudo /usr/local/sbin/aidns-lab-ctl" ssh-ed25519 AAAA... controller
printf '%s\n' 'Defaults!/usr/local/sbin/aidns-lab-ctl env_keep += "SSH_ORIGINAL_COMMAND"' \
  'aidnsctl ALL=(root) NOPASSWD: /usr/local/sbin/aidns-lab-ctl' | sudo tee /etc/sudoers.d/aidns
sudo chmod 440 /etc/sudoers.d/aidns && sudo visudo -c
```

```bash
# [관리 VM] 허용·거부 확인
ssh -i ~/.ssh/aidns_ctl aidnsctl@<LAB_VM_IP> list
ssh -i ~/.ssh/aidns_ctl aidnsctl@<LAB_VM_IP> "block 8.8.8.8 300"     # 거부되어야 함
ssh -i ~/.ssh/aidns_ctl aidnsctl@<LAB_VM_IP> "rm -rf /"             # 거부되어야 함
```

컨테이너는 **root 권한 Podman**으로 띄웁니다. rootless Podman은 컨테이너 트래픽의 출발지 주소가 바뀌어(호스트 주소 등으로) 출발지별 탐지·차단이 성립하지 않을 수 있습니다 **[확인 필요]**.

### E-6. 트래픽 생성기 (표준 라이브러리만 사용)

`lab/gen/dnsgen.py`

```python
#!/usr/bin/env python3
"""dnslab 트래픽 생성기. 격리 대역 밖의 대상, 상한을 넘는 속도/시간은 거부한다."""
import argparse, ipaddress, os, random, socket, string, struct, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer

LAB_NET = ipaddress.ip_network(os.environ.get("LAB_NET", "10.250.10.0/24"))
MAX_RATE, MAX_FLOOD_SECONDS = 1000, 120
ZONE, VALID = "lab.test", ["www", "mail", "api", "ns1"]
stats = {"ok": 0, "nxdomain": 0, "timeout": 0, "other": 0}
lat = {"sum": 0.0, "count": 0}

def query(qname: str, qid: int) -> bytes:
    hdr = struct.pack("!HHHHHH", qid, 0x0000, 1, 0, 0, 0)          # RD=0 (재귀 요청 안 함)
    q = b"".join(bytes([len(p)]) + p.encode() for p in qname.split(".")) + b"\x00"
    return hdr + q + struct.pack("!HH", 1, 1)                        # A, IN

def qname(mode: str) -> str:
    if mode == "normal":
        return f"{random.choice(VALID)}.{ZONE}"
    if mode == "flood":
        return f"www.{ZONE}"
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=12)) + "." + ZONE

class Metrics(BaseHTTPRequestHandler):
    def do_GET(self):
        lines = [f'dnslab_probe_queries_total{{result="{k}"}} {v}' for k, v in stats.items()]
        lines += [f"dnslab_probe_latency_seconds_sum {lat['sum']}",
                  f"dnslab_probe_latency_seconds_count {lat['count']}"]
        body = ("\n".join(lines) + "\n").encode()
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["normal", "flood", "random-subdomain"], required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--rate", type=float, required=True)
    ap.add_argument("--duration", type=int, default=0, help="0=무기한(normal 모드만)")
    ap.add_argument("--metrics-port", type=int, default=0)
    a = ap.parse_args()

    if ipaddress.ip_address(a.target) not in LAB_NET:
        sys.exit(f"거부: 대상 {a.target} 은(는) {LAB_NET} 밖")
    if not 0 < a.rate <= MAX_RATE:
        sys.exit(f"거부: rate 는 0~{MAX_RATE}")
    if a.mode != "normal" and not 0 < a.duration <= MAX_FLOOD_SECONDS:
        sys.exit(f"거부: 폭주 모드 duration 은 1~{MAX_FLOOD_SECONDS}초")

    if a.metrics_port:
        threading.Thread(target=HTTPServer(("0.0.0.0", a.metrics_port), Metrics).serve_forever,
                         daemon=True).start()

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    deadline = time.monotonic() + a.duration if a.duration else float("inf")
    interval, nxt = 1.0 / a.rate, time.monotonic()
    while time.monotonic() < deadline:
        qid = random.randint(0, 0xFFFF)
        pkt = query(qname(a.mode), qid)
        if a.mode == "normal":                      # 응답을 기다려 성공률/지연 측정
            s.settimeout(1.0); t0 = time.monotonic()
            try:
                s.sendto(pkt, (a.target, 53))
                resp, _ = s.recvfrom(4096)
                if struct.unpack("!H", resp[:2])[0] != qid:
                    stats["other"] += 1
                else:
                    rcode = resp[3] & 0x0F
                    stats["ok" if rcode == 0 else "nxdomain" if rcode == 3 else "other"] += 1
                    lat["sum"] += time.monotonic() - t0; lat["count"] += 1
            except socket.timeout:
                stats["timeout"] += 1
        else:                                       # 폭주: 보내기만, 응답은 버림
            s.sendto(pkt, (a.target, 53))
            s.setblocking(False)
            try:
                while True: s.recv(4096)
            except BlockingIOError:
                pass
            s.setblocking(True)
        nxt += interval
        time.sleep(max(0.0, nxt - time.monotonic()))

if __name__ == "__main__":
    main()
```

`lab/gen/Containerfile`

```
FROM docker.io/library/python:3.12-slim
COPY dnsgen.py /dnsgen.py
ENTRYPOINT ["python3", "-u", "/dnsgen.py"]
```

```bash
# [테스트 DNS VM]
sudo podman build -t localhost/dnslab-gen:poc lab/gen/
sudo podman network create --subnet 10.250.10.0/24 --gateway 10.250.10.1 dnslab
sudo podman run -d --name normal-client --restart=always --network dnslab --ip 10.250.10.10 \
  -p 9201:9201 localhost/dnslab-gen:poc --mode normal --target 10.250.10.1 --rate 10 --metrics-port 9201
```

`--restart=always`는 Podman에선 재부팅 후 자동 시작을 보장하지 않습니다. 재부팅 대비가 필요하면 Quadlet(systemd) 유닛으로 옮기세요 **[확장]**.

### E-7. dnslab-exporter (질의 로그 + nft 카운터 → 메트릭)

`lab/exporter/dnslab_exporter.py` (호스트에서 root로 실행: nft 조회와 로그 읽기 때문)

```python
#!/usr/bin/env python3
import ipaddress, json, os, re, subprocess, threading, time
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = "/var/named/data/query.log"
LAB_NET = ipaddress.ip_network("10.250.10.0/24")
CLIENT_RE = re.compile(r"client (?:@\S+ )?([0-9a-fA-F:.]+)#\d+")
counts, lock = Counter(), threading.Lock()

def follow():
    f, inode = None, None
    while True:
        try:
            st = os.stat(LOG)
            if f is None or st.st_ino != inode:          # 로그 회전 대응
                f = open(LOG, "r", errors="replace"); inode = st.st_ino
                if not counts: f.seek(0, os.SEEK_END)
            line = f.readline()
            if not line:
                time.sleep(0.2); continue
            m = CLIENT_RE.search(line)
            if m:
                ip = m.group(1)
                try:
                    key = ip if ipaddress.ip_address(ip) in LAB_NET else "other"   # 레이블 폭발 방지
                except ValueError:
                    key = "other"
                with lock: counts[key] += 1
        except FileNotFoundError:
            time.sleep(1)

def nft_metrics():
    out = []
    try:
        data = json.loads(subprocess.run(["nft", "-j", "list", "table", "inet", "aidns"],
                                         capture_output=True, text=True, check=True).stdout)
        for item in data.get("nftables", []):
            rule = item.get("rule")
            if rule and rule.get("comment") == "aidns-drop":
                for e in rule["expr"]:
                    if "counter" in e:
                        out.append(f'dnslab_nft_blocked_packets_total {e["counter"]["packets"]}')
            s = item.get("set")
            if s and s.get("name") == "blocklist4":
                for el in s.get("elem", []):
                    ip = el["elem"]["val"] if isinstance(el, dict) and "elem" in el else el
                    out.append(f'dnslab_nft_blocked{{client="{ip}"}} 1')
        out.append("dnslab_nft_up 1")
    except Exception:
        out.append("dnslab_nft_up 0")
    return out

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        with lock:
            lines = [f'dnslab_client_queries_total{{client="{k}"}} {v}' for k, v in counts.items()]
        body = ("\n".join(lines + nft_metrics()) + "\n").encode()
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

threading.Thread(target=follow, daemon=True).start()
HTTPServer(("0.0.0.0", 9200), H).serve_forever()
```

질의 로그 형식은 BIND 버전에 따라 조금 다릅니다. 실제 로그 한 줄로 정규식을 먼저 확인하세요 **[확인 필요]**. nft JSON의 차단 목록 원소 구조도 버전별로 다를 수 있습니다 **[확인 필요]**.

### E-8. 수집기 컨테이너와 Prometheus

```bash
# [테스트 DNS VM]
sudo podman run -d --name node-exporter --network host --pid host \
  -v /:/host:ro,rslave quay.io/prometheus/node-exporter:latest --path.rootfs=/host
sudo podman run -d --name bind-exporter --network host \
  docker.io/prometheuscommunity/bind-exporter:latest \
  --bind.stats-url=http://127.0.0.1:8053/ --web.listen-address=:9119
# 관리 VM에서 9100, 9119, 9200, 9201 포트로 수집할 수 있게 방화벽 허용(관리 VM IP만)
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=<MGMT_VM_IP>/32 port port=9100-9201 protocol=tcp accept'
sudo firewall-cmd --reload
```

이미지 태그는 시연 전에 특정 버전으로 고정하세요(`latest`는 재현성이 없음). bind_exporter 플래그 이름은 쓰는 버전의 `--help`로 확인 **[확인 필요]**.

`mgmt/prometheus/prometheus.yml`

```yaml
global:
  scrape_interval: 5s
  evaluation_interval: 5s
scrape_configs:
  - job_name: node
    static_configs: [{ targets: ["<LAB_VM_IP>:9100"] }]
  - job_name: bind
    static_configs: [{ targets: ["<LAB_VM_IP>:9119"] }]
  - job_name: dnslab
    static_configs: [{ targets: ["<LAB_VM_IP>:9200"] }]
  - job_name: probe
    static_configs: [{ targets: ["<LAB_VM_IP>:9201"] }]
```

```bash
# [관리 VM]
sudo podman network create mgmt
sudo podman run -d --name prometheus --network mgmt -p 9090:9090 \
  -v ./mgmt/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml:ro,Z \
  quay.io/prometheus/prometheus:latest
sudo podman run -d --name grafana --network mgmt -p 3000:3000 docker.io/grafana/grafana-oss:latest
```

탐지·화면에 쓰는 PromQL [제안값]:

| 지표 | PromQL |
|---|---|
| 출발지별 QPS | `sum by (client) (rate(dnslab_client_queries_total[30s]))` |
| 전체 QPS | `sum(rate(dnslab_client_queries_total[30s]))` (bind_exporter 값과 교차 확인) |
| NXDOMAIN 비율 | bind_exporter 응답 코드 메트릭으로 작성 — 이름 확인 후 기입 **[확인 필요]** |
| 정상 클라이언트 성공률 | `rate(dnslab_probe_queries_total{result="ok"}[30s]) / sum(rate(dnslab_probe_queries_total[30s]))` |
| 정상 클라이언트 평균 지연 | `rate(dnslab_probe_latency_seconds_sum[30s]) / rate(dnslab_probe_latency_seconds_count[30s])` |
| 차단 효과 | `rate(dnslab_nft_blocked_packets_total[30s])` |
| named CPU | node_exporter의 프로세스별 CPU는 기본 수집이 아님 → 호스트 전체 CPU 사용률로 대체 |

### E-9. 탐지 로직 (기준선 + 하한값)

```python
# detect.py (요지)
class Baseline:
    """지수 가중 평균/분산. 이상 상태 동안에는 갱신을 멈춰 기준선 오염을 막는다."""
    def __init__(self, alpha=0.1): self.a, self.mean, self.var, self.n = alpha, None, 0.0, 0
    def update(self, x):
        if self.mean is None: self.mean = x; self.n = 1; return
        d = x - self.mean; self.mean += self.a * d
        self.var = (1 - self.a) * (self.var + self.a * d * d); self.n += 1
    def threshold(self, k=4.0, floor=50.0, ratio=3.0):
        std = self.var ** 0.5
        return max(floor, self.mean + k * std, self.mean * ratio)   # 셋 중 가장 큰 값

RULES = {"consecutive": 3, "concentration_share": 0.5, "concentration_min_qps": 50,
         "nxdomain_ratio": 0.3, "probe_success_min": 0.99}

def evaluate(sample, base, streak):
    findings = []
    if base.n >= 60 and sample.total_qps > base.threshold():   # 최소 5분(5초×60) 학습 후
        findings.append("TOTAL_QPS_ABOVE_BASELINE")
    top = max(sample.by_client.items(), key=lambda kv: kv[1], default=(None, 0))
    if sample.total_qps and top[1] / sample.total_qps >= RULES["concentration_share"] \
            and top[1] >= RULES["concentration_min_qps"]:
        findings.append("SINGLE_SOURCE_CONCENTRATION")
    if sample.nxdomain_ratio >= RULES["nxdomain_ratio"]:
        findings.append("NXDOMAIN_SPIKE")
    if sample.probe_success < RULES["probe_success_min"]:
        findings.append("SERVICE_DEGRADED")
    streak = streak + 1 if findings else 0
    if not findings: base.update(sample.total_qps)             # 정상일 때만 기준선 갱신
    return findings, streak, streak >= RULES["consecutive"]
```

고정값만 쓰지 않고 기준선을 쓰는 것이 맞지만, **기준선만 쓰면** 학습 초기(냉시동)와 트래픽이 거의 없는 시간대에 작은 변화도 이상으로 잡힙니다. 그래서 하한값(floor)과 함께 씁니다. 시연 전에 최소 10분은 정상 트래픽을 흘려야 합니다.

### E-10. 스키마, 정책, 워크플로우

`schemas.py`

```python
from enum import Enum
from typing import Literal
from pydantic import BaseModel, Field

class AttackType(str, Enum):
    DNS_FLOOD = "DNS_FLOOD"; RANDOM_SUBDOMAIN = "RANDOM_SUBDOMAIN"; UNKNOWN = "UNKNOWN"; BENIGN = "BENIGN"
class Risk(str, Enum):
    LOW = "LOW"; MEDIUM = "MEDIUM"; HIGH = "HIGH"; CRITICAL = "CRITICAL"
class Action(str, Enum):
    BLOCK_SOURCE = "BLOCK_SOURCE"; MONITOR_ONLY = "MONITOR_ONLY"; NO_ACTION = "NO_ACTION"

class LlmAnalysis(BaseModel):
    attack_type: AttackType
    risk_level: Risk
    recommended_action: Action
    target_refs: list[str] = Field(default_factory=list, max_length=3)   # "SRC_1" 형태만
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=600)
    source: Literal["llm", "rule_fallback"] = "llm"

class PolicyDecision(BaseModel):
    allowed: bool
    action: Action
    targets: list[str]            # 실제 IP (가명 → IP 복원 후)
    ttl_seconds: int | None
    requires_approval: bool
    reasons: list[str]
```

`policy.yaml` [제안값]

```yaml
allowed_actions: [BLOCK_SOURCE, MONITOR_ONLY, NO_ACTION]
blockable_cidrs: ["10.250.10.0/24"]          # 이 안에서만 차단 가능 (허용 목록 방식)
protected_cidrs:                             # Q6 답변으로 채움
  - "10.250.10.1/32"                         # named 자신
  - "<MGMT_VM_IP>/32"
  - "<WIREGUARD_CIDR>"
  - "<ADMIN_CIDR>"
ttl_seconds: {default: 300, min: 30, max: 900}
max_targets_per_action: 1
max_active_blocks: 3
approval_required: {LOW: true, MEDIUM: true, HIGH: true, CRITICAL: true}   # PoC는 모두 승인
target_must_be_detected_candidate: true      # 탐지 엔진 후보 밖의 대상은 거부
```

정책 검증 순서: ① 스키마 통과 ② 대응 종류가 허용 목록 ③ 가명이 이번 사건의 후보 목록에 있음 → 실제 IP 복원 ④ IP가 `blockable_cidrs` 안, `protected_cidrs` 밖 ⑤ 대상 수·활성 차단 수 한도 ⑥ TTL 범위 ⑦ 승인 필요 여부 결정. 하나라도 실패하면 `allowed=false`와 사유 목록.

**순수 Python 워크플로우** (`workflow.py` 요지)

```python
def run_incident(state: dict) -> dict:
    state |= analyze(state)            # LLM 또는 규칙 기반 대체
    state |= validate_policy(state)
    audit(state, "POLICY_CHECKED")
    if not state["decision"]["allowed"]:
        return state | {"status": "MONITORING"}
    return state | {"status": "PENDING_APPROVAL"}     # DB 저장 후 반환, 승인 API가 이어받음

def on_approve(incident_id: str, approver: str) -> dict:
    state = load(incident_id) | {"approver": approver}
    audit(state, "APPROVED")
    state |= respond(state)            # SSH 강제 명령으로 block
    state |= verify(state)             # 최대 60초 반복 검사
    state["status"] = "RESOLVED" if state["verification"]["passed"] else "VERIFY_FAILED"
    audit(state, state["status"]); save(state)
    return state
```

**같은 노드 함수를 LangGraph로 감싼 경우** (Q9가 "필수"일 때. API 이름은 설치 버전에서 확인 **[확인 필요]**)

```python
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command, RetryPolicy
from langgraph.checkpoint.sqlite import SqliteSaver      # pip: langgraph-checkpoint-sqlite

def approval(state):
    answer = interrupt({"incident": state["incident_id"], "plan": state["decision"]})
    return {"approved": answer["approved"], "approver": answer["approver"]}

g = StateGraph(IncidentState)
g.add_node("analyze", analyze, retry_policy=RetryPolicy(max_attempts=2))
g.add_node("policy", validate_policy)
g.add_node("approval", approval)
g.add_node("respond", respond)
g.add_node("verify", verify)
g.add_node("audit", audit_node)
g.add_edge(START, "analyze"); g.add_edge("analyze", "policy")
g.add_conditional_edges("policy", lambda s: "approval" if s["decision"]["allowed"] else "audit")
g.add_conditional_edges("approval", lambda s: "respond" if s["approved"] else "audit")
g.add_edge("respond", "verify"); g.add_edge("verify", "audit"); g.add_edge("audit", END)
graph = g.compile(checkpointer=SqliteSaver.from_conn_string("state.db"))   # 버전에 따라 컨텍스트 매니저
# 시작: graph.invoke(initial, {"configurable": {"thread_id": incident_id}})
# 해결 버튼: graph.invoke(Command(resume={"approved": True, "approver": "user"}), 같은 config)
# 발표 자료: print(graph.get_graph().draw_mermaid())
```

### E-11. API 설계

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | controller, Prometheus, SSH 대상 연결 상태 |
| GET | `/api/topology` | 노드·연결선·상태(화면용). 값은 모두 Prometheus에서 |
| GET | `/api/status` | 현재 사건 요약(상태, 분석, 정책, 실행, 검증) |
| POST | `/api/scenarios/dns-flood/start` | 장애 발생 버튼. 본문 없음(매개변수는 서버 고정). 이미 실행 중이면 409 |
| POST | `/api/scenarios/dns-flood/stop` | 시나리오 강제 중지 |
| GET | `/api/incidents` / `/api/incidents/{id}` | 사건 목록·상세 |
| POST | `/api/incidents/{id}/approve` | 해결 버튼. `PENDING_APPROVAL`일 때만 허용, 그 외 409 |
| POST | `/api/incidents/{id}/reject` | 대응 거절 |
| POST | `/api/actions/{id}/rollback` | 차단 해제 버튼 |
| GET | `/api/audit?incident_id=` | 감사 로그 |

PoC 인증: 관리망/VPN 안에서만 열고, 쓰기 API에는 고정 토큰 헤더 [제안값]. 승인자 이름은 요청 본문으로 받아 감사 로그에 기록.

`/api/topology` 응답 예시

```json
{
  "generated_at": "2026-12-18T10:20:05Z",
  "nodes": [
    {"id": "normal", "label": "정상 클라이언트\n10.250.10.10", "kind": "client", "state": "ok"},
    {"id": "flood", "label": "테스트 공격원\n10.250.10.66", "kind": "client", "state": "critical"},
    {"id": "fw", "label": "nftables\naidns", "kind": "firewall", "state": "ok"},
    {"id": "named", "label": "BIND9 (lab.test)", "kind": "dns", "state": "warning"},
    {"id": "ctl", "label": "Controller / AI", "kind": "control", "state": "ok"}
  ],
  "edges": [
    {"id": "e1", "source": "normal", "target": "fw", "qps": 10.1, "state": "ok"},
    {"id": "e2", "source": "flood", "target": "fw", "qps": 298.7, "state": "critical", "blocked_pps": 0},
    {"id": "e3", "source": "fw", "target": "named", "qps": 308.8, "state": "warning"}
  ],
  "incident": {"id": "inc-20261218-001", "status": "PENDING_APPROVAL"}
}
```

`static/topology.html` 핵심 (Cytoscape.js, 흐름 속도 = 실제 QPS)

```html
<div id="cy" style="width:100%;height:70vh"></div>
<script src="/static/cytoscape.min.js"></script>  <!-- 시연장 인터넷 장애 대비 로컬 파일 -->
<script>
const COLOR = {ok: "#2e7d32", warning: "#ef6c00", critical: "#c62828", blocked: "#9e9e9e"};
const cy = cytoscape({
  container: document.getElementById("cy"),
  style: [
    {selector: "node", style: {"label": "data(label)", "text-wrap": "wrap", "text-valign": "bottom",
      "background-color": e => COLOR[e.data("state")] || "#607d8b", "width": 48, "height": 48}},
    {selector: "edge", style: {"curve-style": "bezier", "target-arrow-shape": "triangle",
      "line-style": "dashed", "line-dash-pattern": [8, 6],
      "line-color": e => COLOR[e.data("state")], "target-arrow-color": e => COLOR[e.data("state")],
      "width": e => 1 + Math.log10(1 + e.data("qps")) * 3,
      "label": e => e.data("blocked_pps") > 0 ? `차단 ${e.data("blocked_pps").toFixed(0)} pps`
                                              : `${e.data("qps").toFixed(0)} qps`}}
  ]
});
let laidOut = false;
async function refresh() {
  const t = await (await fetch("/api/topology")).json();
  cy.batch(() => {
    for (const n of t.nodes) { const el = cy.getElementById(n.id);
      el.length ? el.data(n) : cy.add({group: "nodes", data: n}); }
    for (const e of t.edges) { const el = cy.getElementById(e.id);
      el.length ? el.data(e) : cy.add({group: "edges", data: e}); }
  });
  if (!laidOut) { cy.layout({name: "breadthfirst", directed: true, spacingFactor: 1.4}).run(); laidOut = true; }
}
// 흐름 애니메이션: 오프셋 이동 속도가 실제 qps에 비례, qps=0 이면 멈춤
let last = performance.now();
function animate(now) {
  const dt = (now - last) / 1000; last = now;
  cy.edges().forEach(e => {
    const speed = Math.min(200, 10 * Math.log10(1 + e.data("qps")) * 6);
    e.style("line-dash-offset", (parseFloat(e.style("line-dash-offset")) || 0) - speed * dt);
  });
  requestAnimationFrame(animate);
}
refresh(); setInterval(refresh, 2000); requestAnimationFrame(animate);
</script>
```

### E-12. 검증 방법과 결과 기록표

아래 표의 "결과" 칸은 비어 있습니다. **실제로 실행한 뒤에만 채우고**, 채우지 않은 항목은 발표에서 "검증 완료"라고 말하지 않습니다.

| # | 검증 항목 | 방법 | 기대 결과 | 결과 |
|---|---|---|---|---|
| V1 | 환경 | `cat /etc/rocky-release; getenforce; systemctl is-active firewalld; named -v; podman --version; nft --version` | 버전 기록 | |
| V2 | 격리: 재귀 차단 | `dig @10.250.10.1 example.com` (컨테이너 안에서) | REFUSED 또는 응답 없음 | |
| V3 | 격리: 생성기 대상 제한 | `podman run --rm localhost/dnslab-gen:poc --mode flood --target 8.8.8.8 --rate 10 --duration 5` | 거부 메시지로 종료 | |
| V4 | 정상 응답 | `dig @10.250.10.1 www.lab.test +short` | 10.250.10.100 | |
| V5 | 출발지별 메트릭 | `curl <LAB_VM_IP>:9200/metrics` | 10.250.10.10 카운터 증가 | |
| V6 | 강제 명령 거부 | E-5의 거부 시험 3건 | 모두 DENY, 로그 기록 | |
| V7 | 탐지 지연 | flood 시작 시각 vs DETECTED 시각 | 30초 이내 [제안 기준] | |
| V8 | LLM 대체 | API 키 제거 후 시나리오 | `rule_fallback`으로 진행 | |
| V9 | 정책 거부 | 후보 밖 IP·보호 IP로 승인 시도(테스트 코드) | `allowed=false`, 사유 기록 | |
| V10 | 차단 효과 | 차단 후 `nft list table inet aidns` 카운터, 출발지별 QPS | 카운터 증가, 66번 QPS ≈ 0 | |
| V11 | 복구 판정 | 검증 다섯 기준 | 모두 충족 시에만 RESOLVED | |
| V12 | 검증 실패 경로 | 차단 대신 MONITOR_ONLY 승인 | VERIFY_FAILED, 초록 안 됨 | |
| V13 | 자동 롤백 | TTL 60초로 차단 후 대기 | 60초 뒤 차단 목록에서 사라짐 | |
| V14 | controller 중단 내성 | 시나리오 중 controller 정지 | flood 90초 후 종료, 차단 TTL 만료 | |
| V15 | firewalld 재적용 | `firewall-cmd --reload` 후 nft 테이블 | aidns 테이블 유지 | |
| V16 | 리허설 | 처음부터 끝까지 2회 | 2회 모두 RESOLVED | |

### E-13. 시연 당일 대비

- 시연 10분 전 normal-client가 돌고 있는지, 기준선 학습량(`base.n`)이 충분한지 확인.
- 화면 녹화본을 준비(네트워크·VPN 장애 대비). 녹화본을 보여 줄 때는 녹화본이라고 밝힐 것.
- Cytoscape 파일은 로컬에 둘 것(CDN 의존 제거).
- 강사님이 "데이터가 진짜냐"고 물으면 `/api/topology` JSON, Prometheus 화면, `nft list table inet aidns` 카운터, 질의 로그 `tail`을 차례로 보여 줄 수 있게 터미널 창을 미리 열어 둘 것.

---

## 부록: 이 문서에서 아직 사실 확인이 필요한 목록

1. bind_exporter의 메트릭 이름·플래그, BIND 통계 채널 JSON 지원 여부 (E-3, E-8)
2. BIND 버전별 질의 로그 형식 (E-7 정규식)
3. nft JSON 출력의 집합 원소 구조 (E-7)
4. firewalld 재적용 시 별도 nft 테이블 유지 여부, Podman 브리지 인터페이스의 firewalld 영역 (E-4)
5. root Podman / rootless Podman에서 컨테이너 출발지 IP 보존 여부 (E-5)
6. Grafana 사용 버전의 Node Graph 연결선 색·굵기 필드 지원 (B-4)
7. NHN Cloud 보안 그룹·네트워크 ACL의 거부 규칙 지원 범위 (B-7)
8. LangGraph 설치 버전의 `RetryPolicy`·`interrupt`·`SqliteSaver` 사용법 (E-10)
9. Microsoft Agent Framework의 현재 안정화 상태 (B-1)
10. CPU 로컬 LLM의 실제 응답 시간 (B-2, 실측)
