# aim-vpn

외부 개발자가 Private Subnet의 CI/CD 도구(Gitea, Jenkins, Zot, SonarQube)에 접근하기 위한 WireGuard VPN Gateway 구축 스크립트.

## 구성
```
개발자 PC ──UDP 51820──▶ vpn-aimw.duckdns.org (WireGuard VM, Public Subnet, FIP)
                              │ SNAT (VM 사설 IP로 변환)
                              ▼
                        Infra Private Subnet: BIND9, Gitea, Jenkins, Zot, SonarQube
```
- **Split Tunnel**: VPC 대역만 VPN으로 보내고, 일반 인터넷은 개발자 회선을 그대로 사용
- **SNAT 방식**: VPN 사용자의 패킷을 VM 사설 IP로 바꿔 보내므로 VPC 라우팅 테이블 변경이 필요 없음
- 도구 VM에는 FIP를 붙이지 않음

## 사전 준비 (NHN Cloud 콘솔)
| 항목 | 설정 |
|---|---|
| VM | Rocky 9, Public Subnet, FIP 할당 |
| WireGuard VM 보안 그룹 | 인바운드 UDP 51820 (0.0.0.0/0), SSH 22 (Bastion 사설 IP만. 평소 관리는 VPN 연결 후 `ssh rocky@<VPN VM 사설 IP>`) |
| 도구 VM 보안 그룹 | 인바운드에 WireGuard VM 사설 IP 허용 (SNAT 때문) |
| DuckDNS | `vpn-aimw` → WireGuard VM FIP |

## 설치
```bash
sudo bash scripts/wg-server-setup.sh        # 서버 설치 (다시 실행해도 기존 피어 유지)
sudo bash scripts/wg-add-peer.sh <이름>     # 개발자 추가 → /etc/wireguard/clients/<이름>.conf
sudo bash scripts/wg-del-peer.sh <이름>     # 개발자 삭제 (퇴장, 키 유출 시)
sudo wg show                                # 접속 상태 (latest handshake)
```
각 스크립트 맨 위의 변수를 환경에 맞게 수정한다.

> Ansible로도 같은 설치·피어 관리를 할 수 있다(멱등, 개발자 목록을 파일로 관리). [ansible/README.md](ansible/README.md)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `VPN_CIDR` / `VPN_PREFIX` | `10.99.0.0/24` / `10.99.0` | VPN 대역 (VPC와 겹치면 안 됨) |
| `VPC_CIDR` | `10.10.0.0/16` | 클라이언트가 VPN으로 보낼 대역 |
| `ENDPOINT` | `vpn-aimw.duckdns.org:51820` | 클라이언트 접속 주소 |
| `DNS_SERVER` | (비어 있음) | BIND9 준비 후 입력. 지정하면 개발자 PC의 **모든** 이름 조회가 이 서버로 감 (Ansible에서는 `dns_server: 10.10.2.16` 적용 중) |

## 내부 DNS
- server-dns `10.10.2.16` (BIND9, `*.aim.internal`), Ansible `ansible/dns.yml`로 관리 → [ansible/README.md](ansible/README.md)
- 보안 그룹 규칙: [docs/security-groups.md](docs/security-groups.md) / k8s 연동: [docs/k8s-coredns.md](docs/k8s-coredns.md)

## 개발자 PC
1. WireGuard 공식 클라이언트 설치
2. 전달받은 `<이름>.conf`를 "파일에서 터널 가져오기"로 등록 후 연결
3. `ping <도구 VM 사설 IP>`로 확인

## 보안 원칙
- 서버 키와 `clients/*.conf`(개인 키 포함)는 VM의 `/etc/wireguard/`에만 있고 **Git에 올리지 않는다** (`.gitignore`로 차단).
- 개발자 설정 파일은 본인에게만 따로 전달한다. 단체방이나 메일 공유 금지.
- 퇴장자나 키 유출 시 즉시 `wg-del-peer.sh`로 삭제한다.

## 장애 복구 (단일 장애점 대응)
`wg0.conf`는 저장소의 템플릿 + `vpn.yml` + 서버의 키로 언제든 다시 만들어진다. **다시 만들 수 없는 것은 키**(`/etc/wireguard/server.key`, `peers/`)뿐이며, 키는 어떤 경우에도 Git에 올리지 않는다.

**기본 (키 백업 없음, 현재 방식)**
1. 새 VM(Rocky 9, Service-public, sg-vpn) 생성
2. 기존 FIP를 새 VM에 연결 (DuckDNS 수정 불필요)
3. `ansible/README.md`의 "처음 한 번" → `site.yml` 실행: 목록의 모든 사람에게 **새 키·설정 파일** 생성
4. 모든 팀원에게 새 `<이름>.conf`를 1:1로 다시 전달 (기존 터널 삭제 후 가져오기)
5. 검증: V1~V3, V8

**키 백업으로 복구 (팀원 재배포 불필요)**: 위 3번 대신 백업을 `/etc/wireguard/`에 풀고 `site.yml`을 실행한다. 플레이북은 키가 있으면 새로 만들지 않으므로 모든 팀원의 기존 설정이 그대로 동작한다. 절차는 아래 "키 백업".

server-dns는 키가 없으므로 새 VM에서 `dns.yml`만 실행하면 그대로 복구된다. 사설 IP가 바뀌면 `vpn.yml`의 `dns_server`, CoreDNS 전달 주소, 문서의 IP를 함께 고친다.

## 키 백업 (2026-12-15 결정: 암호화 파일을 관리자 PC에 보관)
`/etc/wireguard` 전체를 gpg 대칭 암호(AES256)로 묶어 **관리자 PC에만** 둔다. 서버에는 남기지 않고, Git에는 절대 올리지 않는다. 암호는 파일과 다른 곳(비밀번호 관리자)에 보관한다.

- 현재 백업: `wg-backup-20261215b.tgz.gpg` (피어 5명: sangseok, minseok, jiin, jeonghoon, sungil)
- **피어를 추가·삭제할 때마다 다시 백업한다.** 새 피어의 키는 이전 백업에 없다.

**만들기** (server-vpn)
```bash
sudo tar czf /root/wg-backup.tgz -C /etc wireguard
sudo gpg --symmetric --cipher-algo AES256 --pinentry-mode loopback -o ~/wg-backup-$(date +%Y%m%d).tgz.gpg /root/wg-backup.tgz   # 암호 2회 입력
sudo shred -u /root/wg-backup.tgz && sudo chown rocky: ~/wg-backup-*.tgz.gpg && chmod 600 ~/wg-backup-*.tgz.gpg
sudo gpgconf --kill gpg-agent    # 기억된 암호 지우기
sudo gpg --pinentry-mode loopback -d ~/wg-backup-*.tgz.gpg 2>/dev/null | tar tzf -   # 암호를 넣어 목록이 나오는지 확인
```
PC(PowerShell)로 가져온 뒤 서버의 파일은 지운다.
```powershell
scp -i "$HOME\Downloads\goodee-mlops.pem" rocky@vpn.aim.internal:wg-backup-<날짜>.tgz.gpg "$HOME\Documents\"
```
```bash
rm -f ~/wg-backup-*.tgz.gpg    # server-vpn에서
```

**복원** (새 VM, "처음 한 번" 준비 후 `site.yml` 실행 전)
```powershell
scp -i "$HOME\Downloads\goodee-mlops.pem" "$HOME\Documents\wg-backup-<날짜>.tgz.gpg" rocky@<새 VM 사설 IP>:
```
```bash
sudo gpg --pinentry-mode loopback -d ~/wg-backup-<날짜>.tgz.gpg | sudo tar xzf - -C /etc
sudo ls -laR /etc/wireguard      # root 소유, 600/700 확인 (파일 내용은 열지 않는다)
rm -f ~/wg-backup-<날짜>.tgz.gpg
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml   # 키는 그대로, wg0.conf만 다시 생성
```
검증: V1~V3, V8. 팀원 PC 설정은 바꾸지 않는다 (기존 FIP를 새 VM에 연결했다면 DuckDNS도 수정 불필요).

## 문제 해결
| 증상 | 확인 |
|---|---|
| 핸드셰이크 안 됨 | 보안 그룹 UDP 51820, DuckDNS IP, `systemctl status wg-quick@wg0` |
| 핸드셰이크는 되는데 ping 안 됨 | 도구 VM 보안 그룹에 WireGuard VM 사설 IP, `sysctl net.ipv4.ip_forward` = 1 |
| ping은 되는데 도구 페이지가 안 열림 | 도구 VM에서 `sudo ss -tlnp`: `127.0.0.1:<포트>`로만 열려 있으면 VPC에서 접근 불가 → `<VM 사설 IP>:<포트>`로 바인딩 |
| 큰 파일 전송 중 멈춤 | 클라이언트 `MTU = 1420` → 1380 |
| 집 네트워크와 대역 충돌 | `VPC_CIDR`를 실제 서브넷 단위로 좁힘 |

검증 기록은 [docs/validation.md](docs/validation.md), 팀원용 사용 안내는 [docs/onboarding.md](docs/onboarding.md), 남은 작업은 [docs/todo.md](docs/todo.md).
