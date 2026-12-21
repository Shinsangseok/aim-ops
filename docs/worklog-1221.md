# 12-21 작업 기록

> 하루 요약. vanilla `feature/admin-members`는 PR #32로 병합.

**운영 확인 완료 (12-21)**: 회원 목록 정상 표시, "활성" 라벨 PR 병합, 관리자 전원 가입 알림 메일 테스트 통과(관리자는 받고 일반 사용자는 안 받음, Gmail `+` 주소로 테스트).

## 한 일

| 분야 | 한 일 | 비고 |
|---|---|---|
| 관리자 화면 | **회원 목록** 메뉴 추가 (조회만) | `GET /api/admin/users`가 Keycloak 그룹을 그때그때 읽음. DB에 복사 안 함, 응답은 `Cache-Control: no-store`(브라우저에 안 남김) |
| 가입 알림 | 받는 사람 = `approved-admins` 그룹 관리자 전원 + `ADMIN_NOTIFY_EMAILS` (같은 주소는 한 번만) | 관리자가 늘어도 Secret 안 고쳐도 됨. [signup-mail.md](signup-mail.md) |
| 작업 기록 | IoT 데이터 초기화 요청을 **"IoT 데이터 초기화"** 이름으로 기록 | 예전 "기타"로 찍힌 초기화 줄은 **화면에서만** 이름을 바꿔 보여 줌 (DB는 그대로) |
| 회원 목록 | 상태 이름 "사용 중" → **"활성"** | `fix/member-status-label` 병합 |
| 반영 | 12-20 IoT 제외·숨김 PR #30, 결과 배지 제거 PR #31 병합 | [worklog-1220.md](worklog-1220.md) |
| 메모 | 상세 팝업 "추론 번호" = `measurements.id`, 결과는 `predictions`, 추론 큐는 별도 표 `monitoring_inference_runs` | [activity-log-flow.md](activity-log-flow.md) 부록 |

## 결정 1. 회원 목록에 거절된 계정도 보인다

| 질문 | 답 |
|---|---|
| 왜 거절 계정도 보여 주나 | 거절해도 계정은 Keycloak에 **남아 있음**(로그인만 막힘). 그래서 같은 아이디·이메일로 다시 가입하면 "이미 있음"이 뜸 |
| 그래서 무엇이 필요한가 | "가입이 안 돼요" 문의가 오면 관리자가 그 계정을 **찾아서 확인**할 수 있어야 함 |
| 개인정보는? | 목록은 Keycloak을 그때 읽어 보여 주기만 함. 서비스 DB에 사본 없음, 캐시 안 남김 |

## 결정 2. 거절 사유는 지금은 안 받는다 (그냥 거절)

| 이유 | 설명 |
|---|---|
| 규모가 작음 | 가입자가 적고 관리자도 정해진 몇 명 → 작업 기록의 "누가·언제 거절"로 충분 |
| 일이 커짐 | 사유를 받으려면 입력 화면, 저장 위치, 메일에 넣을지 결정이 모두 필요 |
| 개인정보 위험 | 자유 입력 글에 개인정보가 들어갈 수 있음 → 보관 기간 규칙까지 필요 ([data-retention.md](data-retention.md)) |

- 나중에 필요해지면: **선택 입력** 사유 칸, **작업 기록에만** 저장, 가입자 메일에는 안 넣음.

## 오후: MLflow 내부 주소 (12-21)
- `http://mlflow.aim.internal` 개통 (VPN 전용). PC에서 `nslookup` → 10.10.2.12, `/health` 200. 자세히 [mlflow-internal.md](mlflow-internal.md)
- 길: PC → BIND → server-ci Nginx :80 → 워커 4대 :32621(NodePort `mlflow-aim-nodeport`) → MLflow Pod :5000
- MLflow가 `--allowed-hosts`로 이름을 검사해서 Nginx가 Host를 `mlflow:5000`으로 바꿔 보냄 → MLflow 변경 없음
- 처음엔 Runs 목록 `INTERNAL_ERROR`: MLflow 출처 검사가 POST를 403. MLflow StatefulSet env `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS=http://mlflow.aim.internal`로 해결(aim-deploy `k8s/mlflow-k8s.yaml`, Argo 자동 sync, 14:57 브라우저 Runs 정상 확인). 다른 사이트 요청은 계속 차단. 되돌리기: env 삭제 → sync
- **주의: MLflow는 로그인이 없어 VPN 사용자 누구나 실험·모델을 수정·삭제할 수 있음** → 공개 입구(server-lb)에는 안 붙임. 나중 후보: MLflow 로그인. Nginx 두 대 역할 차이도 같은 문서에 정리

## 오후: server-dns 저장소 Deploy key (12-21)
- private `aim-ops`를 server-dns에서 `git pull` 하려고 **읽기 전용 Deploy key** 등록
- 키 `~/.ssh/aim-ops-deploy`, `~/.ssh/config`에 `Host github-aim-ops`(이 키만 사용), 원격 주소 `git@github-aim-ops:Shinsangseok/aim-ops.git`
- 읽기 전용이라 서버에서 push는 안 됨(커밋은 GitHub 웹에서). 키가 새도 저장소를 바꿀 수 없음

## 오후: Jenkins에서 MLflow 이름 쓰기 (12-21)
- `aim-model-deploy`(aim-deploy `feat/model-deploy-automation`, `Jenkinsfile.model-deploy`)는 `MLFLOW_URL=http://mlflow.aim.internal`. buildah-agent는 server-ci 호스트 프로세스라 k8s 내부 주소는 `curl (6)`
- 해결: server-ci `/etc/hosts`에 `10.10.2.12 mlflow.aim.internal` + cloud-init 템플릿 `hosts.redhat.tmpl`에도 추가(재부팅 대비, 백업 `.bak-20261221`). server-ci curl 200
- 정리: 사람·클러스터 밖은 `mlflow.aim.internal`, Pod는 `mlflow.cnc-wearpoint.svc.cluster.local:5000`
- Jenkins Replay는 이전 파라미터 재사용, 기본값은 한 번 실행 후 갱신 → #5·#6 실패 원인
- 마지막 빌드 성공 여부: **확인 전**
- 자세히 [mlflow-internal.md](mlflow-internal.md) "Jenkins에서 MLflow 부르기"

## 오후: server-lb 이중화 반영 (12-21)
- 팀원이 server-lb를 Nginx + Keepalived Active-Standby로 이중화(B 10.10.1.105, VIP 10.10.1.200, FIP → VIP). 관리형 LB 아님
- Keepalived는 출발지 IP를 안 바꿔서 로그 IP 구분·관리자 차단(10.10.1.77만) 그대로
- 우리 몫: B를 Ansible `[lb]`에 넣어 `lb.yml`로 A·B 설정을 같게 유지, 내부 split DNS를 VIP로(A가 죽어도 VPN 관리자 접속 유지)
- 완료: B 키 등록(`from="10.10.2.16"`), inventory 06813af, ping 두 대 pong, `lb.yml --check` 두 대 `changed=0`(B 설정이 A와 같음)
- 완료: `dns.yml` 8ee64c0 → `aimw.duckdns.org` = 10.10.1.200, VPN `/admin` 열림, 밖 404. serial이 작아졌지만 secondary 없어 무관
- 팀원: `vrrp_script`로 Nginx 장애 감지 확인
- 남은 것: XFF·백엔드·Keycloak 최종 IP, B Active일 때 `/admin`
- 자세히 [lb-ha.md](lb-ha.md)

## 결정: 내부 DNS 이중화는 보류 (12-21) [추가]
- 내부 DNS는 VPN 사용자의 내부 도구 이름만 담당, 서비스 사용자는 공개 DNS(duckdns) → 멈춰도 서비스 영향 없음
- 설정은 Ansible 코드(`dns.yml`) → 플레이북 한 번, 몇 분 안에 복구
- 영향 범위와 복구 시간을 비교해 공개 입구(server-lb)를 먼저 이중화
- 내부 쪽 한계는 server-vpn 한 대 → 다음 단계는 VPN 이중화. 나중에 server-vpn에 두 번째 BIND(약 1시간)
- 자세히 [lb-ha.md](lb-ha.md) 7번

## 밤: 예비 DNS server-dns-b 구성 (12-21) [추가]
- 낮의 "내부 DNS 이중화 보류"를 풀고 실증으로 당김. 이유와 위치는 [dns-security/plan-ha.md](dns-security/plan-ha.md) 2-4
- VM: server-dns-b `10.10.2.81`, kr-pub-b(주 DNS는 kr-pub-a), 서브넷 App-private, 보안 그룹 `sg-dns`, 플로팅 IP 없음, m2.c2m4, 삭제 시 디스크도 삭제
- 보안 그룹: `sg-dns`에 `TCP 22 ← 10.10.2.16/32` 추가 (Ansible 제어 노드). [security-groups.md](security-groups.md)
- 키: aim-ansible 공개 키를 `from="10.10.2.16"` 제한으로 등록, 백업 `~/.ssh/authorized_keys.bak-20261221`
- 적용: 4ab4517, `dns.yml --limit server-dns-b` (패키지 설치 → 미리 보기 → 적용, 실패 0건). 주 DNS에는 실행하지 않음
- 확인(server-dns에서): 두 서버 목록 번호 같음(233440134), 예비가 `gitea.aim.internal` → 10.10.2.12, `aimw.duckdns.org` → 10.10.1.200, 인터넷 이름에도 답함, 53번과 통계용 8053번 열림
- 통계는 `10.10.10.30`(lab-control)에서만 읽게 넣어 둠. 관제 위치가 정해지면 값과 보안 그룹을 맞춤
- 추가: `dns.yml` 끝에 두 서버 목록 번호 자동 비교(`group_vars/dns.yml`의 `dns_servers`). 다르면 실행이 멈춤
- 되돌리기: `inventory-all.ini`와 `dns_servers`에서 server-dns-b 줄 삭제 → VM 삭제 → `sg-dns`의 22번 규칙 삭제. 주 DNS는 바뀐 것이 없어 되돌릴 것이 없음
- 남은 것: VPN을 켠 PC에서 예비 조회, 관제를 운영 주소로 연결, 공격·전환 시험
- 확인 추가: `dns.yml`을 두 서버에 실행해 자동 비교 "같음" 통과, 두 서버 `changed=0`. VPN을 켠 PC에서 예비 DNS에 물어 `gitea.aim.internal` → 10.10.2.12

## 밤: 관제 서버 server-monitor 준비 (12-21) [추가]
- 관제는 운영 쪽에 두기로 함(실험 관제 VM은 공격 역할 서버와 같은 대역이라 쓰지 않음). 새 VM server-monitor `10.10.2.60`, kr-pub-a, App-private, 보안 그룹 `sg-monitor`(새로 만듦)
- 공격 질문은 실제 server-ci가 아니라 lab-ci(10.10.10.20)에서. 속도 제한 처리기는 실험망 주소만 받음
- 준비한 것: `ansible/monitor.yml`, `monitor-remove.yml`, `named.conf.j2`에 질문 기록(값을 준 서버만), 관제의 장소 파일
- 시험 컨테이너에서: 설치 → 미리 보기 → 적용 → 다시 실행(바뀐 것 없음) → 되돌리기 통과, 자동 시험 64개 통과

## 밤: 관제를 운영 DNS에 적용·검증 (12-21) [추가]
- 보안 그룹 5줄 추가(콘솔): `sg-dns`에 8053·22 ← 관제, UDP 53 ← attack-sim / `sg-lab`에 송신 UDP 53 → 주 DNS, 수신 22 ← 관제. [security-groups.md](security-groups.md)
- 공격 역할 서버 이름을 lab-ci → **attack-sim**으로 바꿈(콘솔 표시 이름만, 주소 10.10.10.20 그대로라 구성에 영향 없음). 지울 때 헷갈리지 않게
- `dns.yml` 적용: 주 DNS에 통계(8053, 관제만)·질문 기록 추가, 예비 DNS 통계 허용 주소를 관제로. 두 서버 `failed=0`, 목록 번호 같음
- **질문 기록 버그 발견·수정:** `querylog yes;`는 named를 다시 읽기(reload)만 해서는 안 켜짐(시작할 때만 봄). `dns.yml`이 `rndc`로 켜짐/꺼짐을 설정과 맞추게 함(다를 때만). 시험 BIND에서 켜기·끄기 모두 확인
- `monitor.yml` 적용: 관제 `failed=0`, 주 DNS에 처리기·목록 틀·관제 열쇠 한 줄 `changed=6 failed=0`
- **검증(실제 서버):** 관제에서 두 DNS 통계 JSON 읽힘 / 관제 → 주 DNS 정해진 명령 `list` → `{}` / `limit 10.10.2.12`(운영 주소) → "실험망 밖 주소" 거부
- 남은 것: attack-sim 준비(공격 대상·세기, 관제 열쇠), 관제 실행과 지도 화면, 낮은 부하 공격·전환 시험
- 순서와 되돌리기는 [dns-security/plan-ha.md](dns-security/plan-ha.md) 7-4
