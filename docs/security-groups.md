# 보안 그룹 규칙 (NHN Cloud 콘솔 관리)

보안 그룹은 Ansible이 관리하지 않는다 (Terraform 제외 결정). 콘솔에서 바꾸면 **이 문서도 같이 고친다.**
공인 IP(FIP, 관리자 IP)는 저장소가 공개될 수 있으므로 적지 않는다.

> 마지막 확인: 2026-12-15 (콘솔 화면 기준)

## 핵심 원리: VPN 사용자는 `sg-vpn`으로 보인다
VPN으로 들어온 트래픽은 server-vpn에서 NAT(masquerade)되어 출발지가 `10.10.1.77`(server-vpn)로 바뀐다.
그래서 도구 쪽 보안 그룹에는 VPN 대역(`10.99.0.0/24`)이 아니라 **원격: 보안 그룹 `sg-vpn`** 을 허용한다.
(검증: PC → `ping 10.10.2.12` TTL 63 = server-vpn 1홉 경유)

## 이 저장소가 관리하는 보안 그룹

### sg-vpn (server-vpn `10.10.1.77`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | UDP | 51820 | `0.0.0.0/0` | WireGuard (키 없는 접속에는 응답하지 않음) |
| 수신 | TCP | 22 | `10.10.1.57/32` (Bastion 사설 IP) | 비상용 관리 SSH. 평소에는 VPN 연결 후 `ssh rocky@10.10.1.77` |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

### sg-dns (server-dns `10.10.2.16`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | UDP·TCP | 53 | 보안 그룹 `sg-vpn` | VPN 사용자 이름 조회 |
| 수신 | UDP·TCP | 53 | `10.10.3.0/24` | k8s 노드 (CoreDNS 조건부 전달, V14로 동작 확인) |
| 수신 | UDP·TCP | 53 | `10.10.2.0/24` | App-private 서버 |
| 수신 | TCP | 22 | 보안 그룹 `sg-bastion` | 관리 SSH (Bastion 경유) |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 외부 DNS 전달(8.8.8.8, 1.1.1.1), 패키지 설치 |

BIND 자체도 `allow-query { 10.10.0.0/16 }`으로 한 번 더 제한한다 (`group_vars/dns.yml`의 `dns_clients`).

## 이 저장소와 관련된 다른 보안 그룹

### sg-ci (server-ci `10.10.2.12`) — 팀 공용
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | ICMP (ALL ICMP) | - | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 경로 확인·장애 확인용 |
| 수신 | TCP | 3000 | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 사용자 → Gitea 웹 |
| 수신 | TCP | 2222 | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 사용자 → Gitea SSH(git clone) |
| 수신 | TCP | 22 | 보안 그룹 `sg-bastion` | 관리 SSH |
| 수신 | TCP | 3000, 2222, 5000, 9100 | `10.10.3.0/24` | k8s → Gitea(웹·SSH), 5000, node exporter |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

Gitea(3000·2222)와 Zot(5000)은 2026-12-15에 `10.10.2.12` 바인딩을 추가해 위 규칙이 실제로 동작한다 (V4, V15, `docs/server-ci-binding.md`).
VPN 사용자가 Zot을 써야 하면 `TCP 5000 ← sg-vpn`을, Jenkins 포트를 공개하면 `TCP 8080 ← sg-vpn`(필요 시 k8s)을 추가한다.

### sg-bastion (cnc-wp-bastion `10.10.1.57`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | TCP | 22 | `<관리자 공인 IP>/32` | 관리자 SSH. 접속 장소(공인 IP)가 바뀌면 이 규칙을 고쳐야 함 |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

## 범위 밖 (다른 팀원 관리)
`sg-k8s`, `sg-k8s-worker`, `sg-lb`, `sg-nfs-server`, `kubeflow-sg`, `default`, `cnc-wp-app-sg`, `cnc-wp-dns-sg`
- `cnc-wp-dns-sg`: CoreDNS 검증용 VM(dns-01)의 것으로 추정. dns-01·k8s-01 정리 시 다른 VM이 쓰지 않으면 함께 삭제

## 변경 이력
| 날짜 | 보안 그룹 | 변경 |
|---|---|---|
| 2026-12-14 | sg-vpn | 생성 (UDP 51820, TCP 22 ← Bastion 사설 IP). 작업용 임시 SSH 규칙 정리 |
| 2026-12-14 | sg-dns | 생성 (53 ← sg-vpn·k8s·app-private, 22 ← sg-bastion) |
| 2026-12-15 | sg-ci | `TCP 3000, 2222 ← sg-vpn` 추가 (Gitea 바인딩 변경 전에 미리) |
| 2026-12-15 | sg-ci | `ALL ICMP ← sg-vpn` 추가 |
