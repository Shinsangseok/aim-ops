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

**키 백업이 있을 때 (팀원 재배포 불필요)**: 3번 전에 백업한 `server.key`, `server.pub`, `peers/`를 `/etc/wireguard/`에 root 600으로 복원하고 `site.yml` 실행. 플레이북은 키가 있으면 새로 만들지 않는다. (백업 방식은 미정: 인스턴스 이미지 / 키만 암호화 보관)

server-dns는 키가 없으므로 새 VM에서 `dns.yml`만 실행하면 그대로 복구된다. 사설 IP가 바뀌면 `vpn.yml`의 `dns_server`, CoreDNS 전달 주소, 문서의 IP를 함께 고친다.

## 문제 해결
| 증상 | 확인 |
|---|---|
| 핸드셰이크 안 됨 | 보안 그룹 UDP 51820, DuckDNS IP, `systemctl status wg-quick@wg0` |
| 핸드셰이크는 되는데 ping 안 됨 | 도구 VM 보안 그룹에 WireGuard VM 사설 IP, `sysctl net.ipv4.ip_forward` = 1 |
| ping은 되는데 도구 페이지가 안 열림 | 도구 VM에서 `sudo ss -tlnp`: `127.0.0.1:<포트>`로만 열려 있으면 VPC에서 접근 불가 → `<VM 사설 IP>:<포트>`로 바인딩 |
| 큰 파일 전송 중 멈춤 | 클라이언트 `MTU = 1420` → 1380 |
| 집 네트워크와 대역 충돌 | `VPC_CIDR`를 실제 서브넷 단위로 좁힘 |

검증 기록은 [docs/validation.md](docs/validation.md), 팀원용 사용 안내는 [docs/onboarding.md](docs/onboarding.md), 남은 작업은 [docs/todo.md](docs/todo.md).
