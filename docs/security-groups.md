# 보안 그룹 규칙 (NHN Cloud 콘솔 관리)

보안 그룹은 Ansible이 관리하지 않는다 (Terraform 제외 결정). 콘솔에서 바꾸면 **이 문서도 같이 고친다.**
공인 IP(FIP, 관리자 IP)는 저장소가 공개될 수 있으므로 적지 않는다.

> 마지막 확인: 2026-12-15 (콘솔 화면 기준)

## 핵심 원리: VPN 사용자는 `sg-vpn`으로 보인다
VPN으로 들어온 트래픽은 server-vpn에서 NAT(masquerade)되어 출발지가 `10.10.1.77`(server-vpn)로 바뀐다.
그래서 도구 쪽 보안 그룹에는 VPN 대역(`10.99.0.0/24`)이 아니라 **원격: 보안 그룹 `sg-vpn`** 을 허용한다.
(검증: PC → `ping 10.10.2.12` TTL 63 = server-vpn 1홉 경유)

## VPN = 내부 전체 접근 (2026-12-15 팀 결정)
VPN 사용자는 내부 서브넷 전체(10.10.1.0/24, 10.10.2.0/24, 10.10.3.0/24)에 접근할 수 있어야 한다.
그래서 내부 보안 그룹 **8개**에 같은 규칙 1줄을 넣었다.

| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | 임의 | - | 보안 그룹 `sg-vpn` | VPN 내부 접근 |

- 넣은 곳: `sg-bastion`, `sg-ci`, `sg-dns`, `sg-k8s`, `sg-k8s-worker`, `sg-lb`, `sg-nfs-server`, `sg-obj`
- 넣지 않은 곳: `sg-vpn`(자기 자신), `default`(다른 VM까지 열림), `kubeflow-sg`(k8s 노드는 sg-k8s 계열로 이미 허용), `cnc-wp-app-sg`(다른 프로젝트)
- 클라이언트 `.conf`의 `AllowedIPs = 10.10.0.0/16, 10.99.0.0/24`는 처음부터 VPC 전체였다. 막고 있던 것은 보안 그룹이다. 주소 뒤 `/32`는 각자 VPN 주소가 1개라는 뜻일 뿐 접근 범위와 관계없다.
- 영향: VPN 키를 가진 사람은 내부 서버의 모든 포트에 접근할 수 있다. `.conf` 파일은 공유·업로드 금지, 퇴사·분실 시 즉시 피어 삭제(V6).
- 새 내부 보안 그룹을 만들면 이 규칙도 같이 넣는다. 아래 표의 포트별 `sg-vpn` 규칙은 이 규칙에 포함되지만, 나중에 범위를 좁힐 때를 대비해 남겨 둔다.
- 나중에 좁히려면 `임의` 규칙을 지우고 필요한 포트만 `sg-vpn`으로 연다.

## 이 저장소가 관리하는 보안 그룹

### sg-vpn (server-vpn `10.10.1.77`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | UDP | 51820 | `0.0.0.0/0` | WireGuard (키 없는 접속에는 응답하지 않음) |
| 수신 | TCP | 22 | `10.10.1.57/32` (Bastion 사설 IP) | 비상용 관리 SSH. 평소에는 VPN 연결 후 `ssh rocky@10.10.1.77` |
| 수신 | TCP | 22 | `10.10.2.16/32` (server-dns) | **2026-12-16 추가.** Ansible 제어 노드 → server-vpn (`ansible/inventory-all.ini`) |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

### sg-dns (server-dns `10.10.2.16`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | 임의 | - | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 내부 접근 (위 절) |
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
| 수신 | 임의 | - | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 내부 접근 (위 절) |
| 수신 | ICMP (ALL ICMP) | - | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 경로 확인·장애 확인용 |
| 수신 | TCP | 3000 | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 사용자 → Gitea 웹 |
| 수신 | TCP | 2222 | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 사용자 → Gitea SSH(git clone) |
| 수신 | TCP | 22 | 보안 그룹 `sg-bastion` | 관리 SSH |
| 수신 | TCP | 22 | `10.10.2.16/32` (server-dns) | **2026-12-16 추가.** Ansible 제어 노드 → server-ci (`ansible/inventory-all.ini`) |
| 수신 | TCP | 3000, 2222, 5000, 9100 | `10.10.3.0/24` | k8s → Gitea(웹·SSH), 5000, node exporter |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

Gitea(3000·2222)와 Zot(5000)은 2026-12-15에 `10.10.2.12` 바인딩을 추가해 위 규칙이 실제로 동작한다 (V4, V15, `docs/server-ci-binding.md`).
VPN 사용자는 `임의 ← sg-vpn` 규칙으로 모든 포트가 열려 있다 (Zot `zot.aim.internal:5000` VPN 접속 확인, V16).
Jenkins(8080)는 12-15 오후 포트를 공개해 VPN에서 접속된다 (V17). k8s에서도 써야 하면 `TCP 8080 ← 10.10.3.0/24`를 추가한다.

### sg-bastion (cnc-wp-bastion `10.10.1.57`)
| 방향 | 프로토콜 | 포트 | 원격 | 설명 |
|---|---|---|---|---|
| 수신 | TCP | 22 | `<관리자 공인 IP>/32` | 관리자 SSH. 접속 장소(공인 IP)가 바뀌면 이 규칙을 고쳐야 함 |
| 수신 | 임의 | - | 보안 그룹 `sg-vpn` | **2026-12-15 추가.** VPN 내부 접근 |
| 송신 | 임의 | - | `0.0.0.0/0`, `::/0` | 기본 |

## 범위 밖 (다른 팀원 관리)
`sg-k8s`, `sg-k8s-worker`, `sg-lb`, `sg-nfs-server`, `sg-obj`, `kubeflow-sg`, `default`, `cnc-wp-app-sg` (`cnc-wp-app-sg`는 CNC 프로젝트 `cnc-wp-app-01`이 사용 중, 건드리지 않음)
- 이 중 `sg-k8s`, `sg-k8s-worker`, `sg-lb`, `sg-nfs-server`, `sg-obj`에는 `임의 ← sg-vpn` 1줄만 이 저장소 작업으로 추가했다 (나머지 규칙은 각 담당자 관리)
- `cnc-wp-dns-sg`: CoreDNS 검증용 VM(dns-01)용. dns-01·k8s-01 삭제 후 연결된 장치 없음, `cnc-wp-app-sg`·`default` 규칙에서 원격 참조 없음 확인 → **12-15 삭제** (보안 그룹 13개 → 12개)

## 변경 이력
| 날짜 | 보안 그룹 | 변경 |
|---|---|---|
| 2026-12-14 | sg-vpn | 생성 (UDP 51820, TCP 22 ← Bastion 사설 IP). 작업용 임시 SSH 규칙 정리 |
| 2026-12-14 | sg-dns | 생성 (53 ← sg-vpn·k8s·app-private, 22 ← sg-bastion) |
| 2026-12-15 | sg-ci | `TCP 3000, 2222 ← sg-vpn` 추가 (Gitea 바인딩 변경 전에 미리) |
| 2026-12-15 | sg-ci | `ALL ICMP ← sg-vpn` 추가 |
| 2026-12-15 | sg-bastion, sg-ci, sg-dns, sg-k8s, sg-k8s-worker, sg-lb, sg-nfs-server, sg-obj | `임의 ← sg-vpn` 추가 (VPN 내부 전체 접근, 팀 요청) |
| 2026-12-15 | sg-k8s-worker | `TCP 32618 ← sg-ci` 추가 (Grafana 테스트 NodePort, server-ci Nginx → worker). 정식 입구 결정 후 정리 |
| 2026-12-16 | sg-k8s-worker | `TCP 32619 ← sg-ci` 추가 (Argo CD 테스트 NodePort, server-ci Nginx → worker). 정식 입구 결정 후 정리 |
| 2026-12-16 | sg-ci, sg-vpn | `TCP 22 ← 10.10.2.16/32` 추가 (Ansible 제어 노드 server-dns → SSH) |
| 2026-12-15 | cnc-wp-dns-sg | 삭제 (검증 VM dns-01 삭제 후 미사용, 원격 참조 없음 확인) |
