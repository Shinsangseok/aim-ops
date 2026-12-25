# 작업 현황 / TODO

> 저장소 이름: `aim-ops` (12-19까지 `aim-vpn`). VPN만이 아니라 인프라·운영 전체 기록이라 이름 변경.
>
> 이중화는 모두 적용이 끝났다: 공개 입구 [lb-ha.md](lb-ha.md), 내부 DNS [dns-ha.md](dns-ha.md), VPN [vpn-ha.md](vpn-ha.md). 끝난 항목의 주소와 명령은 **그날의 기록**이라 지금과 다를 수 있다.

## 완료 (2026-12-14)
- [x] server-vpn 생성 (Rocky 9, Service-public, FIP), sg-vpn (UDP 51820 전체, TCP 22 Bastion 사설 IP만)
- [x] DuckDNS `vpn-aimw.duckdns.org` → server-vpn FIP
- [x] `wg-server-setup.sh` 실행: wg0 `10.99.0.1/24`, IP 포워딩, NAT(masquerade)
- [x] 첫 피어 발급(`10.99.0.2`), Windows 클라이언트 연결, 핸드셰이크 확인
- [x] VPN → VPC 도달 확인, VPN 경유 관리 SSH 확인 (V1·V2·V3·V9)
- [x] 작업용 임시 SSH 규칙 정리 (sg-vpn, sg-bastion)
- [x] server-ci 도구 상태 조사
- [x] 팀원용 안내 문서 `docs/onboarding.md`

## 완료 (2026-12-15)
- [x] V8 재부팅 후 자동 복구 확인
- [x] VPN → server-ci 경로 확인 (`ping 10.10.2.12`, V4 경로). sg-ci에 `ALL ICMP ← sg-vpn` 추가 (장애 확인용으로 유지)
- [x] server-dns 사설 IP 확인: `10.10.2.16`
- [x] server-dns에 BIND9 적용 (`dns.yml`, 2회차 `changed=0`, 내부·외부 이름 응답) (V11)
- [x] VPN `dns_server: 10.10.2.16` 적용, 내 PC 설정에 `DNS` 추가 → 이름 조회·이름으로 SSH 확인 (V12, V13)
- [x] V5 Split Tunnel 확인
- [x] 보안 그룹 규칙 문서화 (`docs/security-groups.md`), CoreDNS 절차 문서화 (`docs/k8s-coredns.md`)
- [x] V6 (피어 삭제 → 즉시 차단), V7 (미등록 키 차단): 테스트 피어 vtest로 발급·사용·삭제 리허설 완료
- [x] CoreDNS `aim.internal` → BIND 조건부 전달 적용, 팀 공유 (V14, `docs/k8s-coredns.md`)

## VPN 내부 전체 접근 (2026-12-15, 완료)
- 팀 요청: VPN 사용자가 server-ci뿐 아니라 k8s 등 내부 서브넷 전체에 접근
- 원인은 `/32`가 아니라 보안 그룹. 클라이언트 `AllowedIPs`는 원래 `10.10.0.0/16` 전체
- 내부 SG 8개에 `임의 ← sg-vpn` 추가 (`docs/security-groups.md`). 클라이언트 `.conf` 재배포 없음
- 확인: Gitea·Zot·k8s API·NFS·worker·LB, Bastion 없이 k8s-control kubectl (V16)
- Jenkins 8080 공개도 적용: Quadlet에 `Network=podman`, `PublishPort` 127.0.0.1·10.10.2.12 추가, 백업 `/root/jenkins-ci.container.bak-20261215` (V17)
- 남은 일: `jenkins.aim.internal` DNS 추가, 필요 시 sg-ci `TCP 8080 ← 10.10.3.0/24`

## 포트 없는 내부 주소 (2026-12-15 결정, 1단계 적용)
- 강사님 요청: `http://gitea.aim.internal`처럼 포트 없이 접속. Grafana·Argo CD·SonarQube도 포함
- 결정: server-ci에 이미 있는 Nginx(:80)를 리버스 프록시로 사용, 6개 이름 모두 `10.10.2.12`. 근거·비교 `docs/internal-proxy.md`
- [x] 기존 Nginx 설정 확인(팀원 `zot.conf`: Zot 읽기 전용 pull), 팀원 동의 → `zot.aim.internal` 이름만 추가
- [x] `aim-internal.conf` 적용: gitea·jenkins·sonar (V18). 사본 `nginx/`
- [x] DNS `sonar` 추가, PC(VPN) `http://sonar.aim.internal` `200`. `grafana`·`argocd`는 2단계
- [x] Gitea `ROOT_URL`·`SSH_DOMAIN` → `gitea.aim.internal` (V20), Nginx gitea WebSocket 헤더
- [ ] Jenkins URL `http://jenkins.aim.internal/` (Jenkins 담당자), SonarQube base URL
- [ ] 팀원 로컬 저장소 원격 주소 변경 안내 (`git remote set-url`)
- [x] k8s 확인: Grafana·Argo CD 모두 ClusterIP, 공개 Envoy Gateway(server-lb 경유)에는 붙이지 않기로
- [x] Grafana 테스트 연결 (NodePort 32618, sg-k8s-worker 규칙, Nginx, DNS) → `http://grafana.aim.internal` (V19)
- [x] Grafana 정식 입구 (12-18): `https://aimw.duckdns.org/grafana/` (VPN 전용, 프론트 nginx 경유). `grafana.aim.internal`은 301. `docs/grafana-embed.md`
- [x] Argo CD 테스트 연결 (12-16, k8s 담당자 허락): NodePort 32619(HTTPS), sg-k8s-worker 규칙, Nginx(`proxy_cookie_flags ~ nosecure`), DNS → `http://argocd.aim.internal` (V22). Argo 설정 변경 없음
- [ ] Argo CD 정식 입구 결정 (Grafana와 함께, k8s 담당자)
- [x] MLflow 내부 주소 (12-21): NodePort 32621, sg-k8s-worker 규칙, Nginx(Host `mlflow:5000`), DNS → `http://mlflow.aim.internal` (VPN 전용). `docs/mlflow-internal.md`
- [ ] (나중) MLflow 로그인: 기본 인증 또는 Keycloak 앞단
- [x] server-ci `/etc/hosts` + cloud-init 템플릿에 `mlflow.aim.internal` (12-21, Jenkins buildah-agent용, 수동)
- [ ] 위 hosts 설정을 Ansible로 옮기기 (`proxy.yml`에 `lineinfile` 2개: `/etc/hosts`, `/etc/cloud/templates/hosts.redhat.tmpl`)
- [ ] Jenkins `aim-model-deploy` 마지막 빌드 성공 확인 (12-21 확인 전)
- [ ] (보류) Zot 레지스트리 주소를 이름으로 (`docs/internal-proxy.md` 다음 단계 참고)

## 관리자 페이지 VPN 전용 (2026-12-17, split DNS)
- 주소 `https://aimw.duckdns.org/admin`, VPN + `aim-admin`만. 절차 `docs/admin-access.md`
- [x] 사전 확인: 공개 출발지 공인 IP, VPN 출발지 10.10.1.77
- [x] A. server-lb `/admin`, `/api/admin/` 차단 (10.10.1.77만, `ansible/lb.yml`). 준비: 키 등록, sg-lb 22 ← 10.10.2.16/32 (12-17 완료)
- [x] B. server-dns `aimw.duckdns.org` → 10.10.1.52 (`dns.yml`). 12-21에 대표 주소 10.10.1.200으로 변경
- [x] C. 프론트 PR #5에 1217b 반영 후 병합
- [x] D. 이전 방식(admin.aim.internal, `admin-vpn-route`) 정리 (12-17 완료)
- [ ] 저장소에 남은 옛 파일 정리: `k8s/admin-vpn-route.yaml`(12-17에 내린 라우트), `k8s/keycloak-route.yaml`(원본은 aim-deploy)
- [x] Keycloak 때 백엔드 `/api/admin/` `aim-admin` 검사 (12-18 백엔드 병합)

## Keycloak (2026-12-17)
- `/login` 프론트 로그인 입구(공개), `/keycloak/realms/` 로그인 화면(공개), `/keycloak/admin/` 관리 콘솔(VPN만). `docs/keycloak.md`
- [x] server-lb `/keycloak` 줄 (`lb.yml`, 12-17)
- [x] 경로 `/login` → `/keycloak` 변경, HTTPRoute (12-18 aim-deploy 병합)
- [x] 프론트 `keycloakConfig.js` url 입력 (12-17)
- [x] 12-19부터 Keycloak도 우리가 관리. 운영 메모 `docs/keycloak-ops.md`

## Keycloak용 MySQL (2026-12-17)
- 공용 MySQL에 `keycloak` DB·전용 계정(REQUIRE SSL, 최대 30연결)·SAN 인증서(기존 CA로 서명). 백엔드는 TLS 안 써서 영향 없음. `docs/keycloak-db.md`
- [x] 0단계 확인, 작업 전 전체 백업(k8s-control `~/backup`)
- [x] DB·계정, Secret `security/keycloak-db`
- [x] SAN 서버 인증서 + RELOAD TLS, VERIFY_IDENTITY 접속 확인
- [x] CA ConfigMap `security/mysql-ca`
- [ ] 자동 백업 CronJob `k8s/mysql-backup.yaml` 적용·수동 1회 확인
- [ ] 나중: `root`@`%` 정리, NetworkPolicy, 복구 연습, CronJob을 aim-deploy로 이전

## Ansible 제어 노드 전환 (2026-12-16, 완료)
- 결정: 서버마다 저장소를 받아 자기 자신에게 실행하던 방식 → **server-dns 한 대**에서 SSH로 server-vpn·server-dns·server-ci를 관리 (`ansible/inventory-all.ini`, 커밋 bfc9aa9). 이유: 공인 IP 없는 내부 서버, 이미 저장소·Ansible 있음. Bastion·server-vpn은 인터넷에 열려 있어 제외
- [x] server-dns 전용 키 `~/.ssh/aim-ansible`(ed25519) → server-ci·server-vpn `authorized_keys` 등록 (백업 `authorized_keys.bak-20261216`)
- [x] `sg-ci`·`sg-vpn`에 `TCP 22 ← 10.10.2.16/32` (`docs/security-groups.md`)
- [x] server-ci에 ansible-core 설치(로컬 실행 비상용), Nginx 설정 백업 `/root/aim-internal.conf.bak-20261216`
- [x] 3대 `ping` → `pong`, `proxy.yml` 실제 실행 `changed=0` (V23), `site.yml`·`dns.yml --check` 모두 `changed=0` (V24)
- [ ] 기존 서버별 `~/aim-vpn-ansible`(server-vpn)·서버별 인벤토리는 당분간 비상용으로 유지 → 정리 시점 결정
- 실행은 server-dns에서 **sudo 없이** (`ansible-playbook -i ansible/inventory-all.ini ansible/<플레이북>.yml`)

## Infra DNS 결정 (2026-12-15)
- dns-labs 저장소에서 CoreDNS로 Infra DNS를 검증했으나, CoreDNS의 강점은 k8s 안이므로 **Infra DNS는 BIND9(server-dns)**, k8s는 기본 CoreDNS + `aim.internal` 조건부 전달로 결정
- dns-labs에서 옮기지 않은 기능: `*.apps` 와일드카드(Ingress), 역방향 PTR, Prometheus 메트릭, 질의 로그 → 아래 "남은 작업"
- 검증용 VM dns-01, k8s-01: 12-15 정지 확인 후 **인스턴스 삭제 완료**. `cnc-wp-dns-sg` 삭제 완료. 남은 자원은 12-16 확인: Block Storage 14개·Floating IP 5개 모두 사용 중 인스턴스에 연결(남은 것 없음), 키 페어 `dns-key`는 사용하는 인스턴스가 없어 삭제. 같은 `10.60.0.x` 대역의 `cnc-wp-app-01`은 다른 프로젝트라 그대로 둠

## server-ci 바인딩 변경 (2026-12-15, 완료)
- Gitea(3000·2222), Zot(5000)에 `10.10.2.12` 바인딩 추가 (`127.0.0.1` 유지). 컨테이너만 같은 설정으로 재생성, 데이터·자동 시작 그대로
- Zot은 `jenkins-migration-net`(internal)에 더해 기본 `podman` 네트워크 연결 (internal만이면 포트 포워딩 없음)
- 확인: k8s 노드·Pod → Gitea `200`, k8s → Zot 목록, VPN → Gitea (V4, V15). 상세 `docs/server-ci-binding.md`
- 남은 일: 노드 containerd HTTP 레지스트리 설정(다음 작업자). Jenkins 포트, Gitea `ROOT_URL`·`SSH_DOMAIN`은 12-15 완료

## server-ci 조사 결과 (2026-12-14)
| 도구 | 상태 | 문제 |
|---|---|---|
| Gitea (`gitea_server_1`) | 컨테이너 있음, 정지 | 포트가 `127.0.0.1:3000`, `127.0.0.1:2222`에만 바인딩 → VPC에서 접근 불가 |
| Jenkins (`jenkins` 외 테스트 2개) | 컨테이너 있음, 정지 | 8080이 호스트에 공개되지 않음 |
| Zot, SonarQube | (12-14 기준) 없음 | 12-15 확인: 둘 다 server-ci에 있음 (`zot` 5000, `sonarqube` 127.0.0.1:9000) |
| 공통 | 자동 시작 설정 없음 | 매일 18시 VM 정지 → 아침에 컨테이너가 안 뜸. 12-16: 모두 systemd 서비스로 해결 (V21) |

## 팀 확인 필요
- [x] Gitea 바인딩 변경 (12-15 완료)
- [x] Jenkins 웹 포트 공개 (12-15, 실제 사용 컨테이너 `jenkins-ci`)
- [x] Zot, SonarQube 설치 위치: 둘 다 server-ci
- [x] 컨테이너 자동 시작: systemd 서비스 `ci-<이름>.service`로 통일 (Gitea·Zot 기존, SonarQube 12-16 추가, Jenkins는 Quadlet). `podman-restart`는 쓰지 않음 (V21)
- [ ] 12-17 아침 SonarQube 자동 기동 재확인 (`sudo podman ps`, `curl -s http://127.0.0.1:9000/api/system/status`)
- [ ] Object Storage 정체 (자체 설치 MinIO / NHN 관리형)
- [ ] VDI 위치 (VPC 안이면 sg-ci·DNS 설정 필요)

## 남은 작업
- [x] 도구 준비 후 sg-ci에 `원격: sg-vpn` → 도구 포트 허용 → V4 완료 (12-15, 이후 내부 SG 8개 `임의 ← sg-vpn`으로 확대)
- [x] Ansible 플레이북 작성·테스트 (`ansible/`, 테스트 환경에서 기존 키 유지·멱등·추가/삭제 확인)
- [x] server-vpn에서 Ansible 실제 적용 (기존 키 유지, 재실행 `changed=0`, V10)
- [x] server-dns VM 생성 (App-private, sg-dns: 53 ← sg-vpn·10.10.3.0/24·10.10.2.0/24, 22 ← sg-bastion)
- [x] BIND9 플레이북 작성·테스트 (`ansible/dns.yml`)
- [x] 서버 키 교체 여부 결정: 교체하지 않음 (12-15)
- [x] 팀원 피어 발급 시 새 설정 파일(DNS 포함) 전달. 12-22부터 두 DNS 주소가 들어감 (`docs/onboarding.md`)
- [x] 키 백업: `/etc/wireguard` gpg 암호화 파일을 관리자 PC에 보관 (`wg-backup-20261215.tgz.gpg`, 암호로 열리는지 확인, 서버 사본 삭제). 절차 `ansible/README.md` "키 백업"
- [ ] 피어 추가·삭제 후마다 키 백업 다시 만들기
- [x] 팀원 4명 VPN 발급 (12-15): minseok `.3`, jiin `.4`, jeonghoon `.5`, sungil `.6`. 설정 파일 1:1 전달, 키 백업 갱신(`wg-backup-20261215b`, 피어 5명)
- [x] 팀원별 접속 확인: 팀원 전원 VPN 설치·Gitea 접속 완료 (12-15)
- [x] server-vpn 정리: 예전 폴더 `~/aim-vpn`·설정 복사본 `~/sangseok.conf` 삭제, `~/aim-vpn-ansible` 최신으로 pull (12-15)
- [x] dns-01, k8s-01 인스턴스 삭제 (12-15)
- [x] `cnc-wp-dns-sg` 삭제 (연결 장치·원격 참조 없음 확인 후, 12-15)
- [x] 남은 자원 정리 (12-16): Block Storage·Floating IP는 남은 것 없음, `dns-key` 삭제 (인스턴스 13대 키: `goodee-mlops` 12, `cnc-wp-app-key` 1)
- [ ] dns-labs README에 "Infra DNS는 BIND9로 이전" 기록 (커밋 여부 확인)
- [ ] `dns.yml` 개선: `*.apps` 와일드카드(Ingress IP 확정 후, 이름 검사 수정 필요), PTR, 메트릭(statistics-channels + bind_exporter)
- [ ] Zot을 이름으로 쓸 경우 k8s 노드 DNS(containerd) 설정 (Pod용 CoreDNS와 별개)
- [x] 저장소 private 전환 (12-19), 이름 `aim-vpn` → `aim-ops`
- [x] 읽기 전용 Deploy key (12-21): server-dns `~/.ssh/aim-ops-deploy`, `~/.ssh/config` `Host github-aim-ops`, 원격 `git@github-aim-ops:Shinsangseok/aim-ops.git`
- [ ] 내부 HTTPS 방식 결정 (내부 CA / 우선 http). 12-17 점검: server-ci에는 Envoy 경유 블록 없음, Envoy 경로는 server-lb→30336으로 이미 HTTPS (`docs/internal-proxy.md` "내부 HTTPS 점검")
- [x] 팀원 피어 발급 및 1:1 전달 (12-15)
- [ ] VPN 클라이언트끼리 통신 차단(nftables), 필요 시 사용자별 접근 제한
- [ ] 다이어그램 정리: 검은 박스 예시 IP, `*.example.com` 라벨, 외부 개발자 경로(VPN 경유), Bastion 추가

## 운영 메모
- 학원 규칙: 18시 이후 VM 정지. server-vpn은 `wg-quick@wg0` enabled 상태라 시작만 하면 VPN 자동 복구
- 아침에 켤 때 **Secondary도 함께 켠다**: server-lb-b, server-vpn-b, server-dns-b, 그리고 server-monitor. 필요한 프로그램은 켜질 때 자동으로 시작한다. 켠 뒤 VPN은 `ansible/vpn-ha.yml --tags verify`, DNS는 `docs/dns-ha.md` 5장으로 확인한다
- 관리 접속: VPN 연결 → `ssh rocky@10.10.1.77` (공인 IP가 바뀌어도 SG 수정 불필요)
- private VM(server-ci `10.10.2.12`, server-dns `10.10.2.16`, server-dns-b `10.10.2.81`, server-monitor `10.10.2.60`)은 VPN을 켜면 바로 접속된다. VPN이 안 될 때는 Bastion 경유. Windows는 `-J` 대신 ProxyCommand:
  `ssh -i <키> -o ProxyCommand="ssh -i <키> -W %h:%p rocky@<Bastion FIP>" rocky@10.10.2.12`
  (키는 전체 경로로 지정. 상대 경로면 PowerShell 시작 폴더 `C:\Windows\System32`에서 찾다가 실패)

## 관리자 페이지 모니터링 (2026-12-18 완료)
- [x] A. server-lb `/grafana*` VPN만 (`lb.yml`)
- [x] B. Keycloak `aim-grafana` Redirect URI 추가
- [x] C. 프론트 nginx `/grafana/`, `/grafana-admin` (aim-deploy)
- [x] D. Grafana Helm rev6 (`root_url`, `allow_embedding`, `auto_login`, Recreate·PVC 값 기록)
- [x] E. 관리자 메뉴 "모니터링" (jenkins-38), SonarQube 정규식 수정
- [x] 관제 페이지로 이동 (12-24): `https://aimw.duckdns.org/monitor.html`, 관리자 메뉴에서는 제거 (`docs/grafana-embed.md`)
- [x] server-ci `grafana.aim.internal` 301, `/api/` 직접 (`proxy.yml`)
- [x] DB 조회 전용 접속(DBeaver, 터널) `docs/db-readonly.md`

## server-lb 이중화 (2026-12-21, Nginx + Keepalived)
- 팀원 구성: A 10.10.1.52, B 10.10.1.105(kr-pub-b), 공유 VIP 10.10.1.200, FIP 125.6.37.143 → VIP. `docs/lb-ha.md`
- [x] (팀원) B에 A 설정 복제, VIP 전환 테스트(VRRP 약 1초, HTTPS 복구 약 4초, Timeout 1건)
- [x] B `authorized_keys`에 aim-ansible(`from="10.10.2.16"`), `[lb]`에 `server-lb-b` 추가(06813af), ping 두 대 pong
- [x] `lb.yml --check --diff` 두 대 `changed=0` (B guard가 A와 같음)
- [x] split DNS `aimw.duckdns.org` → 10.10.1.200 (`dns.yml`, 8ee64c0), nslookup 10.10.1.200, VPN `/admin` 열림, 공개 `/admin` 404
- [ ] B가 Active일 때 VPN `/admin` 200, 밖 404
- [x] (팀원) `vrrp_script`로 Nginx 장애 감지 (12-21 확인)
- [ ] (팀원) DNS 변경 후 Nginx·인스턴스 장애 테스트
- [ ] XFF·백엔드·Keycloak 기록 IP를 B Active 상태에서 확인
- [ ] (나중) Keepalived 설정·TLS 인증서도 Ansible로

## 내부 DNS 이중화 (2026-12-21~22, BIND 두 대)
- 구성: Primary server-dns(10.10.2.16, kr-pub-a) + Secondary server-dns-b(10.10.2.81, kr-pub-b). 구성·운영 `docs/dns-ha.md`, 시연·시험 결과 `docs/dns-security/ha-demo.md`
- [x] 12-21 낮에는 공개 입구를 먼저 하려고 미뤘다가, 밤에 새 VM server-dns-b로 시작 (이유 `docs/dns-ha.md` 6장). server-vpn 안에 두 번째 BIND를 두는 안은 쓰지 않음
- [x] 팀원 PC의 `DNS = 10.10.2.16, 10.10.2.81` (12-22)
- [x] 파드(CoreDNS)에 Secondary 추가, 순서대로 (12-22, `docs/k8s-coredns.md`)
- [x] 서버 네 대의 이름 조회를 우리 DNS로 연결 (12-22. server-monitor, server-vpn, server-dns-b, server-dns. `docs/dns-client.md`)
- [x] 두 서버의 이름 목록 번호를 `dns.yml`이 끝날 때 자동 비교 (12-21). 서로 복사하지 않으므로 번호가 늘 커지게 할 필요는 없음
- [x] Primary 응답 중단, 한 대씩 전원 끄기, 두 대 모두 끄기 시험 (12-22~23)
- [ ] 위 네 대가 다음 날 서버를 켠 뒤에도 유지되는지 확인 (결과 기록이 없음)
- [ ] server-vpn-b의 이름 조회를 우리 DNS로 연결 (`[dnsclient]`에 추가)
- [ ] server-ci, 쿠버네티스 노드, server-lb 연결 (담당자 합의 뒤. server-lb는 `sg-dns`에 53번 허용 추가도 필요)
- [ ] Secondary의 통계(TCP 8053)를 관제가 읽지 못하는 원인 확인
- [ ] `demo.aim.internal` 버튼에 로그인 붙이기 (지금은 VPN 사용자 누구나 운영 Primary DNS를 15초 멈출 수 있음)
- [ ] 발표가 끝나면 [장애 발생] 기능 끄기 (`docs/dns-security/ha-demo.md` 8장)

## VPN 이중화 (2026-12-22, WireGuard + Keepalived)
- 구성: Primary server-vpn(10.10.1.77, kr-pub-a) + Secondary server-vpn-b(10.10.1.101, kr-pub-b) + 대표 주소 10.10.1.201과 그 플로팅 IP. 설계·결과, 콘솔 작업과 원리 `docs/vpn-ha.md`
- [x] 콘솔: Secondary VM, 가상 IP `vip-vpn`, 두 서버의 추가 허용 주소, 플로팅 IP 두 개, `sg-vpn`에 `임의 ← sg-vpn` (Primary 작업 때 팀 VPN 약 3분 끊김)
- [x] `ansible/vpn-ha.yml` 적용: 두 서버에 Keepalived, Secondary에 Primary와 같은 WireGuard 설정. 확인 단계 통과
- [x] 운영 전환 시험 (18:45): Secondary가 1초 만에 대표 주소를 받음, PC는 15초 뒤 설정을 바꾸지 않고 다시 붙음, Primary는 다시 켜진 지 14초 뒤 되찾음
- [x] DuckDNS `vpn-aimw` → 대표 주소의 플로팅 IP (12-22 저녁, 이름 조회로 확인)
- [ ] 팀원 전원이 WireGuard를 한 번 껐다 켰는지 확인 (그래야 대표 주소로 붙는다. 안내 `docs/onboarding.md`)
- [ ] 다음 날 서버를 켠 뒤에도 대표 주소가 한 대에만 있는지 확인 (`--tags verify`. 결과 기록이 없음)
- [ ] server-lb 관리자 차단에 VPN Secondary 주소(10.10.1.101) 한 줄 추가 (담당자 합의 뒤. 그 전에는 Secondary가 일하는 동안 관리자 페이지가 열리지 않음)
- [x] 팀 사이트 구성도에 VPN Secondary 추가 (12-23). 대시보드 저장소(`aim-dashboard`) 쪽은 확인하지 않음
- [ ] (개선) 전환 때 PC가 끊기는 15초 줄이기: 넘겨받은 서버가 PC에게 먼저 연결을 거는 방식 검토

## 관리자 기능 (2026-12-18 ~ 12-19)
- [x] 관리자 작업 기록(승인·거절) + 사용자 활동 기록(업로드·추론 등), 1년 후 자동 삭제. 흐름 `docs/activity-log-flow.md`
- [x] 처리자·대상 아이디 표시, 출발지 `IP (VPN)`, 업로드·추론 상세 팝업, 구간 지정 제외 (12-19)
- [x] 회원 탈퇴 (Keycloak 기본 기능, 문구 "계정 정보 삭제") `docs/keycloak-ops.md`
- [x] Keycloak 이벤트 실제 IP (`KC_PROXY_TRUSTED_ADDRESSES`) `docs/keycloak-ops.md`
- [x] 가입 알림 메일 (Gmail `aim.cnc.noreply`, 1분 주기) `docs/signup-mail.md`
- [x] 메일 템플릿 3종 + 승인·거절 시 가입자 메일 (12-20)
- [x] 작업 기록: IoT 장치 요청 제외, 토큰 없는 "기타" 목록에서 숨김, 결과 배지 제거 (12-20)
- [x] 보관 기간 기준 `docs/data-retention.md`
- [x] 회원 목록 메뉴(조회만, 거절 계정 포함), 관리자 전원에게 가입 알림, IoT 초기화 기록 이름 (12-21, PR #32, 운영 확인)
- [x] 회원 상태 "활성" 라벨, 관리자 전원 가입 알림 메일 테스트 (12-21 운영 확인)
- 하루 요약: `docs/worklog-1219.md`, `docs/worklog-1220.md`, `docs/worklog-1221.md`

## 그 밖의 남은 일 (12-20 기준. 이중화 관련은 위의 각 절)
| 우선 | 할 일 | 비고 |
|---|---|---|
| 정리 | 테스트 계정 정리 (`testadmin1`, 메일 테스트 계정 `+test` 등) | Keycloak 콘솔(VPN) |
| 정리 | 다른 Google 계정에 잘못 만든 앱 비밀번호 삭제 | |
| 정리 | `keycloak-config` ConfigMap의 `KC_PROXY_TRUSTED_ADDRESSES` 값 맞추기 | 지금은 Deployment env가 덮어씀 |
| 보안 | server-lb `X-Forwarded-For` 위조 가능 여부 확인 → `$remote_addr`로 덮어쓰기 검토 | Keycloak·백엔드 기록 IP 모두 영향. 12-21부터 A·B 두 대 모두 (`docs/lb-ha.md`) |
| 보안 | NetworkPolicy: Keycloak 8443은 Envoy만 | k8s 담당 협의 |
| 보안 | MySQL `root`@`%` → localhost (먼저 백업 전용 계정 + CronJob 변경) | |
| 확인 | IoT 장치(출발지 133.186.246.68) 담당 팀원 확인 | 토큰 없이 5분마다 보냄. 숨긴 기록은 DB에 남아 있음 |
| 나중 | (필요해지면) 거절 사유 칸: 선택 입력, 작업 기록에만 저장, 메일엔 안 넣음 | `docs/worklog-1221.md` 결정 2 |
| 나중 | OpenBao 비밀 관리, 관리자 화면 로그인 기록 탭, Grafana Keycloak SSO | |

## 저장소 이름 변경 (12-19)
- GitHub가 옛 주소(`aim-vpn`)를 새 주소로 넘겨 주지만, 서버의 원격 주소도 바꿔 둔다. 서버 폴더 이름 `~/aim-vpn-ansible`은 그대로.
- server-dns 프롬프트 (server-ci·server-vpn 비상용 사본도 같음):
  `cd ~/aim-vpn-ansible && git remote set-url origin https://github.com/Shinsangseok/aim-ops.git && git remote -v`
- [x] (12-21) Deploy key로 전환: server-dns 원격 `git@github-aim-ops:Shinsangseok/aim-ops.git` (`~/.ssh/config`의 `Host github-aim-ops`가 `aim-ops-deploy` 키를 씀). server-ci·server-vpn 비상용 사본은 그대로(필요할 때 같은 방식)
