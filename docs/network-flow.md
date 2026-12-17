# VPN 접속 흐름 정리 (2026-12-17)

VPN을 켜고 `http://jenkins.aim.internal`에 들어갈 때 실제로 일어나는 일.

## 등장 서버

| 서버 | 사설 IP | 역할 |
|---|---|---|
| server-vpn | 10.10.1.77 (공인 133.186.212.108) | VPN 입구. 암호화 통로 + 포워딩 + NAT |
| server-dns | 10.10.2.16 | 내부 DNS. `*.aim.internal` 주소 안내 |
| server-ci | 10.10.2.12 | Nginx 리버스 프록시 + Gitea/Jenkins/SonarQube/Zot |
| server-lb | 10.10.1.52 (공인 125.6.37.143) | 공개 입구(aimw.duckdns.org) |

VPC: cnc-wp-vpc-2 (10.10.0.0/16)

## 전체 흐름 (두 번 왕복)

```
1번째: 주소 묻기
PC --(WireGuard 통로)--> server-vpn --(포워딩+NAT)--> server-dns
PC <------------------- server-vpn <------------------ "10.10.2.12"

2번째: 실제 접속
PC --(WireGuard 통로)--> server-vpn --(포워딩+NAT)--> server-ci Nginx --> Jenkins
```

## 단계별 (VPN 주소는 예시로 10.99.0.5)

패킷 주소가 바뀌는 모습:

| 구간 | 보내는 사람 → 받는 사람 |
|---|---|
| PC 안 | 10.99.0.5 → 10.10.2.16 |
| 인터넷 (암호화 봉투 겉면) | PC 공인 IP → 133.186.212.108 (server-vpn) |
| server-vpn에서 연 뒤, NAT 후 | 10.10.1.77 → 10.10.2.16 |
| server-dns 답장 | 10.10.2.16 → 10.10.1.77 |
| server-vpn이 되돌린 뒤 | 10.10.2.16 → 10.99.0.5 (다시 봉투에 넣어 PC로) |

1. **PC: 질문 만들기**
   WireGuard 설정의 `DNS = 10.10.2.16`을 보고 "jenkins.aim.internal 어디?"를 server-dns로 보낸다.
   확인: `PS> Resolve-DnsName jenkins.aim.internal`

2. **PC: 통로로 보낼지 결정**
   `AllowedIPs`에 10.10.0.0/16이 있으면 VPN 통로로 보낸다.
   WireGuard가 패킷을 암호화 봉투에 넣고, 겉봉에 server-vpn 공인 IP를 적어 **인터넷으로** 보낸다.
   (VPN은 전용선이 아니라 인터넷 위의 비밀 통로. 중간에서는 겉봉만 보인다.)
   확인: `PS> Find-NetRoute -RemoteIPAddress 10.10.2.16`

3. **server-vpn: 봉투 열기 (WireGuard, wg0)**
   WireGuard는 양쪽에 하나씩: PC 앱이 잠그고, server-vpn의 wg0가 연다. 돌아올 땐 반대.
   wg0는 WireGuard가 만든 가상 네트워크 카드. 등록된 키의 PC가 보낸 봉투만 연다.
   확인: `sudo wg show`, `ip addr show wg0`

4. **server-vpn: 넘겨주기 (리눅스 IP 포워딩)**
   목적지가 자기가 아니니 다른 서버로 넘긴다. 리눅스 기본값은 꺼짐(0) → 우리가 켬(1).
   확인: `sysctl net.ipv4.ip_forward`

5. **server-vpn: 보낸 사람 바꾸기 (NAT)**
   출발지를 VPN 주소(10.99.0.x)에서 10.10.1.77로 바꾼다. 원래 누구였는지 기억해 둔다.
   확인: `sudo grep -i PostUp /etc/wireguard/wg0.conf`

6. **NHN VPC: 배달 (라우팅 테이블)**
   server-vpn은 eth0(VPC에 꽂힌 랜선 구멍)으로 내보내기만 한다. 건너편은 NHN 가상 라우터(서브넷 게이트웨이, 예: 10.10.1.1).
   "어디로 보낼지"를 따로 설정하지 않는다. 목적지는 PC가 DNS 답을 받아 패킷에 이미 적어 두었다.

   라우팅 표는 두 군데:

   | 어디 | 내용 | 누가 |
   |---|---|---|
   | server-vpn 리눅스 | 모르는 곳은 eth0 건너편 10.10.1.1로 (`default via 10.10.1.1 dev eth0`) | 서버 생성 시 자동 |
   | NHN VPC 라우팅 테이블 | 아래 표 | VPC 생성 시 자동 |

   우리 VPC의 라우팅 테이블:
   - cnc-wp-public-rt: igw-main 연결. 공인 IP 서버(server-vpn, server-lb, 10.10.1.x)
   - cnc-wp-private-rt: 인터넷 게이트웨이 없음. 내부 서버(server-ci, server-dns, k8s)
   - 세 표 모두 `10.10.0.0/16 → local`이 기본으로 있어 서브넷끼리 통한다.

   NHN 라우터가 보는 표:

   | 목적지 | 보낼 곳 |
   |---|---|
   | 10.10.0.0/16 | local (VPC 안에서 직접 배달) |
   | 0.0.0.0/0 | igw-main (인터넷) |

   더 좁게 맞는 줄이 이긴다 → 10.10.x는 local. NHN은 VPC 안 모든 서버의 위치를 알고 있어서 바로 배달한다. 서브넷이 달라도(10.10.1.x → 10.10.2.x) 별도 설정 없이 통한다.
   답장도 server-ci/dns 쪽 cnc-wp-private-rt의 local 줄로 10.10.1.77에 돌아온다.
   확인: `ip route`, `ip route get 10.10.2.12`, 콘솔 Network > Routing > 표 선택 > 라우트 탭

7. **보안 그룹 검사**
   도착 직전에 받는 서버의 보안 그룹(sg-dns, sg-ci)이 허용 여부를 검사한다.

8. **server-dns: 답하기**
   BIND 내부 장부에서 "jenkins = 10.10.2.12"를 찾아 답한다. 답은 server-vpn이 기억해 둔 대로 PC에 돌려준다. **server-dns 역할은 여기서 끝.**
   확인: `dig @127.0.0.1 jenkins.aim.internal +short`

9. **2번째 왕복: server-ci로 접속**
   PC가 10.10.2.12로 같은 길(2~7)을 한 번 더 탄다.
   server-ci Nginx가 요청에 적힌 이름(Host)을 보고 담당자에게 넘긴다.

   | 이름 | 넘기는 곳 |
   |---|---|
   | gitea.aim.internal | 127.0.0.1:3000 |
   | jenkins.aim.internal | 127.0.0.1:8080 |
   | sonar.aim.internal | 127.0.0.1:9000 |
   | zot.aim.internal | 127.0.0.1:5000 |
   | grafana / argocd.aim.internal | k8s 워커 |

## server-vpn 안의 역할 나누기

| 누가 | 하는 일 |
|---|---|
| WireGuard (wg0) | 봉투 잠그기·열기만 (통로) |
| 리눅스 IP 포워딩 | "내 것 아니니 넘겨줘도 된다" 허가 스위치. DNS 질의든 server-ci 접속이든 매번 거침 |
| 리눅스 NAT | 넘길 때 보낸 사람을 10.10.1.77로 바꾸고, 답장 때 되돌림 |

WireGuard만 있으면 server-vpn 자신과만 통신된다. 뒤 서버로 가려면 포워딩 + NAT가 필요하다.

## 누가 설정했나

| 설정 | 누가 |
|---|---|
| PC의 DNS, AllowedIPs | 우리 (WireGuard 클라이언트 설정) |
| wg0, 키 등록 | 우리 |
| IP 포워딩, NAT | 우리 (server-vpn) |
| 목적지 IP | 자동 (DNS 답을 PC가 패킷에 적음) |
| 10.10.0.0/16 → local | 자동 (VPC 만들 때 NHN) |
| 보안 그룹 규칙 | 우리 |
| *.aim.internal 레코드 | 우리 (server-dns BIND, Ansible dns.yml) |
| Nginx 이름 분기 | 우리 (server-ci, Ansible proxy.yml) |

## 비유

- VPC = 회사 건물, server-vpn = 정문 경비실, server-dns = 안내데스크, WireGuard = 출입증 + 잠긴 금고 택배
- DNS = 주소 안내, Nginx = 실제 배달

## VPN 안 켰을 때 / duckdns는?

- VPN 안 켬: 인터넷 DNS만 본다. `*.aim.internal`은 못 찾는다.
- VPN 켜도 `aimw.duckdns.org`는 지금 내부 장부에 없어서 공인 IP를 받고, AllowedIPs에 없으니 **통로를 안 타고** 일반 인터넷으로 server-lb에 간다.
- 관리자 페이지 계획(admin-access.md): 내부 장부에 aimw.duckdns.org → 10.10.1.52를 넣어 VPN 사용자만 통로로 보내고, server-lb가 출발지 10.10.1.77만 /admin 허용.

## 더 알아두면 좋은 것 (Claude에 물어볼 질문)

- "우리 WireGuard 설정이 Split Tunnel이야 Full Tunnel이야? 차이와 장단점은?"
- "server-vpn wg0.conf의 PostUp/PostDown 줄을 한 줄씩 설명해줘"
- "NAT 없이 VPC 라우팅 테이블에 10.99.0.0/24 → server-vpn을 추가하면 뭐가 달라져?"
- "보안 그룹과 Network ACL 차이는? 우리는 어디서 막고 있어?"
- "public 서브넷과 private 서브넷 차이, private 서버는 인터넷에 어떻게 나가?"
- "DNS 질의가 실패하면 어디부터 확인해야 해? (dig, Resolve-DnsName, BIND 로그)"
- "VPN 사용자끼리 서로 접속 못 하게 막으려면?" (todo 항목)
- "내부 HTTPS를 적용하면 위 흐름에서 어디가 바뀌어?"
- "패킷이 실제로 어디까지 갔는지 보려면? (tcpdump, wg show, Nginx access 로그)"
- "MTU 문제로 VPN에서 일부 사이트만 안 열리는 경우는 왜 생겨?"
