# 검증 기록

키, 실제 FIP, 개인 IP는 가리고 기록한다.

| # | 항목 | 명령 | 기대 결과 | 결과 | 일시 |
|---|---|---|---|---|---|
| V1 | 서버 기동 | `sudo systemctl is-active wg-quick@wg0` | `active` | ✅ `active` | 2026-12-14 |
| V2 | 포트 대기 | `sudo ss -ulnp \| grep 51820` | UDP 51820 LISTEN | ✅ `0.0.0.0:51820`, `[::]:51820` | 2026-12-14 |
| V3 | 클라이언트 연결 | `sudo wg show` / 클라이언트 앱 | `latest handshake` 표시 | ✅ 핸드셰이크 12초 전, 송수신 확인 (Windows 클라이언트) | 2026-12-14 |
| V4 | 내부 접근 | (PC, VPN) `Test-NetConnection gitea.aim.internal -Port 3000` | `TcpTestSucceeded : True` | ✅ 경로: `ping 10.10.2.12` TTL 63(server-vpn 1홉). Gitea 바인딩에 `10.10.2.12` 추가 후 `TcpTestSucceeded : True` (출발지 10.99.0.2, sg-ci `3000, 2222 ← sg-vpn`) | 2026-12-15 |
| V5 | Split Tunnel | (PC, VPN) `tracert -d -h 3 8.8.8.8` | 첫 홉이 공유기 (`10.99.0.1` 아님) | ✅ 첫 홉 `192.168.1.1`(공유기). 인터넷 트래픽은 VPN을 타지 않음 | 2026-12-15 |
| V6 | 피어 삭제 | 테스트 피어 `vtest`(10.99.0.250)를 `-e`로 발급·연결 확인 → 기본 목록으로 재실행해 삭제 → vtest로 재연결 | 핸드셰이크 실패 | ✅ 발급 후 핸드셰이크·`ping 10.10.1.77` 응답. 삭제 실행 시 `clients/vtest.conf`·`peers/vtest` 삭제, 피어 수 1, sangseok 접속 유지. 이후 vtest로 `ping` 시간 초과 | 2026-12-15 |
| V7 | 키 미등록 접속 차단 | PC에서 새 키로 만든 터널(`v7test`, 10.99.0.251)로 연결 | 응답 없음 | ✅ 핸드셰이크 없음, `ping 10.10.1.77` 시간 초과 (WireGuard는 모르는 키에 응답하지 않음) | 2026-12-15 |
| V8 | 재부팅 후 자동 복구 | VM 중지·시작 후 아무 조치 없이 클라이언트 연결 → `ping 10.10.1.77` | 응답 | ✅ 18시 정지 후 08:59:26 부팅, 08:59:32 systemd가 `wg-quick@wg0` 자동 시작, `active`. 서버 조치 없이 PC → server-ci ping 성공 (NAT도 자동 복구) | 2026-12-15 |
| V9 | VPN 경유 관리 SSH | (PC, VPN 연결) `ssh rocky@10.10.1.77` | 접속 (SG에 관리자 공인 IP 규칙 없이) | ✅ 접속 | 2026-12-14 |
| V10 | Ansible 멱등성 (실서버) | `sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml` 2회 | 2회차 `changed=0`, VPN 접속 유지 | ✅ 1회차 `changed=3`(주석 반영·reload), 2회차 `changed=0`, VPN 경유 SSH 유지 | 2026-12-14 |
| V11 | 내부 DNS 서버 | (server-dns) `dns.yml` 2회, `dig @127.0.0.1 gitea.aim.internal` / `naver.com` | 2회차 `changed=0`, 내부·외부 이름 응답 | ✅ 1회차 `changed=5`, 2회차 `changed=0`. `gitea` → `10.10.2.12`, `naver.com` → 외부 IP 4개(전달 정상), `@10.10.2.16` 응답 | 2026-12-15 |
| V12 | VPN 경유 DNS 도달 | (PC, VPN) `nslookup gitea.aim.internal 10.10.2.16` | `10.10.2.12` | ✅ 응답 (sg-dns `53 ← sg-vpn` 동작). "서버: UnKnown"은 PTR 미설정 때문이며 정상 | 2026-12-15 |
| V13 | VPN 사용자 이름 조회 | (PC, `DNS = 10.10.2.16`) `Resolve-DnsName gitea.aim.internal`, `ping gitea.aim.internal`, `ssh rocky@vpn.aim.internal`, `Resolve-DnsName naver.com` | 내부 이름·외부 이름 모두 조회 | ✅ 모두 성공. server-vpn 재적용은 `clients/sangseok.conf`만 `changed=1`, `wg0.conf` 변경 없음(접속 유지) | 2026-12-15 |
| V14 | k8s → 내부 DNS (CoreDNS 조건부 전달) | (k8s-control) `dig @10.96.0.10 gitea.aim.internal`, `dig @10.96.0.10 kubernetes.default.svc.cluster.local` | 내부 이름은 BIND 응답, 클러스터 이름은 기존대로 | ✅ 노드→BIND 직접 `10.10.2.12`. Corefile에 `aim.internal` 블록 추가(diff로 추가 줄만 확인) → CoreDNS 2개 Pod 모두 `Reloading complete`(같은 SHA) → `gitea.aim.internal` `10.10.2.12`, `kubernetes.default` `10.96.0.1` | 2026-12-15 |
| V15 | k8s → Gitea·Zot | (k8s-control) `curl http://10.10.2.12:3000/`, 임시 Pod `curl http://gitea.aim.internal:3000/`, `curl http://10.10.2.12:5000/v2/_catalog` | 200, 이미지 목록 | ✅ 노드 3000·2222 열림·`200`, Pod → `gitea.aim.internal` `200`(CoreDNS→BIND→Gitea 전체 경로), Zot 목록 6개. Zot은 internal 네트워크 문제로 처음엔 응답 없음 → 기본 네트워크 추가 연결 후 해결 (`docs/server-ci-binding.md`) | 2026-12-15 |
| V16 | VPN → 내부 전체 서브넷 | (PC, VPN) `Test-NetConnection` 10.10.3.81:6443, 10.10.3.89:2049, 10.10.3.50:22, 10.10.1.52:22 / `curl.exe http://gitea.aim.internal:3000` / `curl.exe http://zot.aim.internal:5000/v2/_catalog` / `ssh rocky@10.10.3.81 "sudo kubectl ... get nodes"` | 모두 접속 | ✅ 4개 포트 모두 `True`, Gitea `200`, Zot 목록 6개, Bastion 없이 k8s-control SSH·kubectl 노드 5개 Ready. 내부 SG 8개에 `임의 ← sg-vpn` 추가 후. Jenkins 8080은 이 시점엔 컨테이너 포트 미공개로 실패 → V17 | 2026-12-15 |
| V17 | VPN → Jenkins | (server-ci) Quadlet에 `Network=podman`, `PublishPort` 8080 추가 후 `curl http://10.10.2.12:8080/login`, `podman exec jenkins-ci curl http://zot:5000/v2/` / (PC, VPN) `Test-NetConnection 10.10.2.12 -Port 8080` | 200, Zot 연결 유지, True | ✅ 기동 직후 `503` → `200`, Jenkins → Zot `200`, `jenkins-buildah-agent` `active`, PC `True` (`docs/server-ci-binding.md`) | 2026-12-15 |
| V18 | 포트 없는 주소 (Nginx 1단계) | (server-ci) `curl -H "Host: <이름>.aim.internal" http://10.10.2.12/` / (PC, VPN) `curl.exe http://gitea.aim.internal`, `curl.exe http://zot.aim.internal/v2/_catalog` | gitea·sonar 200, jenkins 200/403, zot 목록, IP 접속은 기존대로 | ✅ gitea `200`, jenkins `403`(로그인 화면), sonar `200`, zot 이름·IP 모두 목록 6개. PC → gitea `200`, zot 목록 (`docs/internal-proxy.md`) | 2026-12-15 |
| V19 | 포트 없는 주소 → k8s Grafana (테스트) | (server-ci) worker 4대 `curl http://<worker>:32618/api/health`, `curl -H 'Host: grafana.aim.internal' http://10.10.2.12/api/health` / (PC, VPN) `curl.exe http://grafana.aim.internal/api/health` | 모두 200 | ✅ NodePort 대상 포트 수정(80→`grafana`) 후 k8s-control `200`, `sg-k8s-worker` 규칙 반영 후 worker 4대 `200`, Nginx 경유 `200`, DNS 추가 후 PC `200` (`docs/internal-proxy.md`) | 2026-12-15 |
| V20 | Gitea 주소 설정 | (server-ci) `app.ini` `ROOT_URL`·`SSH_DOMAIN` 변경 후 재시작, 로그 확인 / (PC, VPN) 저장소 복제 버튼 | HTTP·SSH 복제 주소가 `gitea.aim.internal` | ✅ 로그 `AppURL(ROOT_URL): http://gitea.aim.internal/`, HTTP `http://gitea.aim.internal/aimgitea/vanilla-3tier-arch...`, SSH `ssh://git@gitea.aim.internal:2222/...`. Nginx WebSocket 헤더 추가 후 `200` | 2026-12-15 |
| V21 | VM 재시작 후 도구 자동 기동 | (server-ci) `sudo podman ps`, `systemctl is-active nginx jenkins-ci` / (PC, VPN) 포트 없는 주소 5개 `curl.exe -s -o NUL -w '%{http_code}'` | 컨테이너 5개 Up, 모두 200 | ⚠️→✅ Gitea·Zot·Jenkins·Nginx는 자동 기동. SonarQube 2개는 systemd 서비스가 없어 `Exited` → 수동 기동 후 `ci-sonarqube-postgres`·`ci-sonarqube` 서비스 추가(`enabled`·`active`, status `UP`). PC: gitea·jenkins `/login`·sonar·grafana `/api/health`·zot `/v2/_catalog` 모두 `200` (`docs/server-ci-binding.md`). 다음 아침에 SonarQube 자동 기동 재확인 | 2026-12-16 |
| V22 | 포트 없는 주소 → k8s Argo CD (테스트) | (k8s-control) `curl -sk https://10.10.3.81:32619/healthz` / (server-ci) worker 4대 `curl -sk https://<worker>:32619/healthz`, `curl -H 'Host: argocd.aim.internal' http://10.10.2.12/healthz`, 기존 도구 Host별 응답 / (PC, VPN) `nslookup argocd.aim.internal`, 브라우저 로그인 | ok, 기존 도구 변화 없음, 로그인 후 페이지 이동 | ✅ NodePort endpoints `<Pod>:8080`, k8s-control `ok`, SG 규칙 후 worker 4대 `ok`, Nginx 경유 `ok`·`200`, 기존 gitea `200`·jenkins `403`·sonar `200`·grafana `302` 그대로. DNS `changed=2` → PC `10.10.2.12`, 브라우저 로그인·이동 정상 (`docs/internal-proxy.md`) | 2026-12-16 |
| V23 | Ansible 제어 노드(server-dns) → server-ci Nginx | (server-dns) `ansible -i ansible/inventory-all.ini all -m ping`, `ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml --check --diff` 후 실제 실행 | 3대 `pong`, `changed=0` (서버 파일 = 저장소) | ✅ server-vpn·server-dns·server-ci `pong`, proxy.yml `--check`·실제 실행 모두 `changed=0`, `failed=0`. 실행 전 server-ci 백업 `/root/aim-internal.conf.bak-20261216` | 2026-12-16 |
| V24 | 제어 노드에서 기존 플레이북 미리보기 | (server-dns) `ansible-playbook -i ansible/inventory-all.ini ansible/site.yml --check --diff` / `... ansible/dns.yml --check --diff` | 둘 다 `changed=0` (서버별 로컬 실행과 같은 결과) | ✅ site.yml `changed=0` / dns.yml `ok=6 changed=0 failed=0 skipped=1`(firewalld 없음) | 2026-12-16 |

## 이중화 시험 (12-21 이후)

V24 다음의 이중화 시험은 각 문서에 시각과 함께 기록했다. 여기에는 결과만 모은다.

| 대상 | 시험 | 결과 | 날짜 | 기록 |
|---|---|---|---|---|
| 공개 입구 | server-lb-b의 Keepalived를 멈춰 대표 주소 이동 | ✅ 이동 약 1초, HTTPS 정상 응답까지 약 4초, 시간 초과 1건 | 2026-12-21 | [lb-ha.md](lb-ha.md) 3장 |
| VPN | server-vpn의 Keepalived를 60초 멈춤 | ✅ 대표 주소 이동 1초, PC 재연결 15초, 14초 뒤 원래 서버로 복귀 | 2026-12-22 | [vpn-ha.md](vpn-ha.md) 7장 |
| 내부 DNS | Primary가 15초(처음에는 30초) 동안 답하지 않게 함 | ✅ 두 DNS를 쓰는 곳의 조회 실패 0초 (약 2초 간격 측정) | 2026-12-22~25 | [dns-security/ha-demo.md](dns-security/ha-demo.md) 7장 |
| 내부 DNS | Primary, Secondary의 전원을 한 대씩 끔 | ✅ 나머지 한 대가 답함 | 2026-12-22~23 | 같음 |
| 내부 DNS | 두 대를 모두 끔 | 약 1분 51초 내부 이름 조회 중단, 팀 사이트는 계속 열림 | 2026-12-23 | 같음 |

## 메모
- 제어 노드 키 등록 시 `authorized_keys`에 `ssh-ed25519` 접두어가 빠져 접속이 거부됐다. 공개 키는 `ssh-ed25519 AAAA... ansible@server-dns` 한 줄 전체를 넣는다 (server-ci·server-vpn은 `sed`로 고침, 백업 `~/.ssh/authorized_keys.bak-20261216`).
- 이미지에 firewalld가 없어 방화벽 단계는 건너뜀. 접근 통제는 보안 그룹(sg-vpn)이 담당하고, NAT는 wg0의 PostUp(nftables)으로 적용됨 (`sudo nft list table ip wgnat`로 확인).
- `net.ipv4.ip_forward = 1` 확인.
- Windows에서 이름 조회 확인은 `nslookup`이 아니라 `Resolve-DnsName`·`ping`으로 한다. `nslookup`은 Windows 리졸버를 거치지 않아 VPN DNS가 적용돼도 공유기 DNS를 보여 줄 수 있다.
- WireGuard 앱의 엔드포인트 표시는 DuckDNS를 IP로 바꿔 보여 준 것이다 (설정 파일은 `vpn-aimw.duckdns.org`).
- VPN으로 들어온 트래픽은 VM 안에서 풀리므로 보안 그룹은 UDP 51820만 검사한다. 그래서 VPN 연결 시 sg-vpn에 SSH 규칙을 추가하지 않아도 사설 IP로 관리 SSH가 된다 (V9).
