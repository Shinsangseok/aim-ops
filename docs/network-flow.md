# 네트워크 흐름: 요청이 어디를 거쳐 가나

누가 어느 문으로 들어가서 어디를 거쳐 서비스에 닿는지 모은 문서다. "왜 이렇게 했나"는 [network-faq.md](network-faq.md)에 있다.

> 근거: 저장소 설정 파일, 12-17~12-19 서버와 `kubectl` 조회 결과, 이중화 적용 기록([lb-ha.md](lb-ha.md), [vpn-ha.md](vpn-ha.md), [dns-ha.md](dns-ha.md)).
> 같은 내용이던 `traffic-paths.md`를 이 문서에 합쳤다 (12-25). 확인하지 못한 것은 9장에 있다.

## 1. 한눈에 보기

```
[클러스터 밖]                                        [쿠버네티스 클러스터 안]

인터넷 사용자 → 공개 입구 → [문 30336] → Envoy ─┬→ frontend
  (DuckDNS)    (server-lb 두 대)                ├→ keycloak  (/keycloak)
                                                └→ grafana   (/grafana, VPN만)

VPN 팀원 → VPN 서버(두 대) ─┬→ 공개 입구 → Envoy        관리자 페이지
                            └→ server-ci Nginx ─┬→ Gitea · Jenkins · SonarQube · Zot
                                                └→ [문 32619] → Argo CD (Envoy 안 거침)

파드 → CoreDNS → 내부 DNS(두 대)로 이름 조회 → server-ci (Gitea · Zot)
```

| 방향 | 들어가는 문 | 이름 찾기 | Envoy |
|---|---|---|---|
| 인터넷 → 서비스 | 공개 입구 → NodePort 30336 | DuckDNS | **거침** |
| VPN 팀원 → 관리자 페이지 | 공개 입구(내부 주소) → 30336 | **내부 DNS** (split DNS) | 거침 |
| VPN 팀원 → Gitea, Jenkins 등 | server-ci Nginx | 내부 DNS | 안 거침 |
| VPN 팀원 → Argo CD | server-ci Nginx → NodePort 32619 | 내부 DNS | 안 거침 |
| 파드 → server-ci | 문 없음 (내부 주소로 바로) | CoreDNS → 내부 DNS | 안 거침 |
| 파드 → 파드 | 문 없음 (서비스 이름으로 바로) | CoreDNS | 안 거침 |

비유 (아파트 단지): 쿠버네티스 클러스터는 담장이 있는 단지, NodePort는 담장에 낸 출입문, Envoy는 정문 안내 데스크, server-lb는 큰길의 경비 초소, Argo CD의 32619는 관리사무소 전용 쪽문이다. 파드끼리는 단지 안 주민이라 문이 필요 없다.

### 서버와 주소

VPC는 cnc-wp-vpc-2 (10.10.0.0/16)이다.

| 역할 | Primary | Secondary | 대표 주소 |
|---|---|---|---|
| 공개 입구 (Nginx) | server-lb 10.10.1.52 | server-lb-b 10.10.1.105 | **10.10.1.200** (공인 125.6.37.143) |
| VPN 입구 (WireGuard) | server-vpn 10.10.1.77 | server-vpn-b 10.10.1.101 | **10.10.1.201** |
| 내부 DNS (BIND) | server-dns 10.10.2.16 | server-dns-b 10.10.2.81 | 없음. 묻는 쪽이 두 주소를 안다 |
| 개발 도구 | server-ci 10.10.2.12 | 없음 | - |

아래 설명은 **평소(Primary가 일할 때)** 기준이다. 한 대가 멈췄을 때 달라지는 점은 7장에 있다.

---

## 2. VPN 팀원 → 내부 도구

VPN을 켜고 `http://jenkins.aim.internal`에 들어갈 때, **통로를 두 번 왕복한다.** 한 번은 주소를 물을 때, 한 번은 실제로 접속할 때다.

```
1번째: 주소 묻기
PC --(WireGuard 통로)--> server-vpn --(포워딩+NAT)--> server-dns
PC <------------------- server-vpn <------------------ "10.10.2.12"

2번째: 실제 접속
PC --(WireGuard 통로)--> server-vpn --(포워딩+NAT)--> server-ci Nginx --> Jenkins
```

### 패킷 주소가 바뀌는 모습 (VPN 주소는 예시로 10.99.0.5)

| 구간 | 보내는 사람 → 받는 사람 |
|---|---|
| PC 안 | 10.99.0.5 → 10.10.2.16 |
| 인터넷 (암호화 봉투 겉면) | PC 공인 IP → VPN 대표 주소의 플로팅 IP |
| NHN이 공인 주소를 바꾼 뒤 | PC 공인 IP → 10.10.1.201 (server-vpn이 들고 있음) |
| server-vpn에서 봉투를 열고 NAT 한 뒤 | 10.10.1.77 → 10.10.2.16 |
| server-dns 답장 | 10.10.2.16 → 10.10.1.77 |
| server-vpn이 되돌린 뒤 | 10.10.2.16 → 10.99.0.5 (다시 봉투에 넣어 PC로) |

### 단계별

1. **PC: 질문 만들기.** WireGuard 설정의 `DNS = 10.10.2.16, 10.10.2.81`을 보고 "jenkins.aim.internal 어디?"를 묻는다. 평소에는 앞의 주소(server-dns)가 답한다.
   확인: `PS> Resolve-DnsName jenkins.aim.internal`

2. **PC: 통로로 보낼지 결정.** `AllowedIPs`에 10.10.0.0/16이 있으므로 VPN 통로로 보낸다. WireGuard가 패킷을 암호화 봉투에 넣고, 겉봉에 VPN 서버의 공인 주소를 적어 **인터넷으로** 보낸다. VPN은 전용선이 아니라 인터넷 위의 비밀 통로다. 중간에서는 겉봉만 보인다.
   확인: `PS> Find-NetRoute -RemoteIPAddress 10.10.2.16`

3. **server-vpn: 봉투 열기 (WireGuard, wg0).** PC 앱이 잠그고 server-vpn의 wg0가 연다. 돌아올 때는 반대다. wg0는 WireGuard가 만든 가상 네트워크 카드이고, 등록된 키의 PC가 보낸 봉투만 연다.
   확인: `sudo wg show`, `ip addr show wg0`

4. **server-vpn: 넘겨주기 (리눅스 IP 포워딩).** 목적지가 자기가 아니니 다른 서버로 넘긴다. 리눅스 기본값은 꺼짐(0)이라 우리가 켰다(1).
   확인: `sysctl net.ipv4.ip_forward`

5. **server-vpn: 보낸 사람 바꾸기 (NAT).** 출발지를 VPN 주소(10.99.0.x)에서 10.10.1.77로 바꾼다. 원래 누구였는지 기억해 둔다.
   확인: `sudo grep -i PostUp /etc/wireguard/wg0.conf`

6. **NHN VPC: 배달 (라우팅 테이블).** server-vpn은 eth0으로 내보내기만 하고, NHN 가상 라우터(서브넷 게이트웨이, 예: 10.10.1.1)가 목적지로 배달한다. 목적지는 PC가 DNS 답을 받아 패킷에 이미 적어 두었다.
   확인: `ip route`, `ip route get 10.10.2.12`, 콘솔 Network > Routing > 표 선택 > 라우트 탭

   | 어디 | 내용 | 누가 |
   |---|---|---|
   | server-vpn 리눅스 | 모르는 곳은 10.10.1.1로 (`default via 10.10.1.1 dev eth0`) | 서버 생성 시 자동 |
   | NHN 라우팅 테이블 | `10.10.0.0/16 → local`(VPC 안에서 직접 배달), 공개 서브넷은 `0.0.0.0/0 → igw-main`(인터넷) | VPC 생성 시 자동 |

   더 좁게 맞는 줄이 이긴다. 그래서 10.10.x는 서브넷이 달라도(10.10.1.x → 10.10.2.x) 별도 설정 없이 통한다. 내부 서버(server-ci, DNS, k8s)가 쓰는 cnc-wp-private-rt에는 인터넷 게이트웨이가 없다.

7. **보안 그룹 검사.** 도착 직전에 받는 서버의 보안 그룹(sg-dns, sg-ci)이 허용 여부를 검사한다.

8. **server-dns: 답하기.** BIND가 내부 장부에서 "jenkins = 10.10.2.12"를 찾아 답한다. **DNS의 역할은 여기서 끝난다.**
   확인: `dig @127.0.0.1 jenkins.aim.internal +short`

9. **2번째 왕복: server-ci로 접속.** PC가 10.10.2.12로 같은 길(2~7)을 한 번 더 탄다. server-ci의 Nginx가 요청에 적힌 이름(Host)을 보고 도구로 넘긴다.

   | 이름 | 넘기는 곳 |
   |---|---|
   | gitea.aim.internal | 127.0.0.1:3000 |
   | jenkins.aim.internal | 127.0.0.1:8080 |
   | sonar.aim.internal | 127.0.0.1:9000 |
   | zot.aim.internal | 127.0.0.1:5000 |
   | argocd / mlflow.aim.internal | 쿠버네티스 워커 노드의 NodePort |
   | grafana.aim.internal | 화면은 `https://aimw.duckdns.org/grafana/`로 다시 보냄 |

### server-vpn 안의 역할 나누기

| 누가 | 하는 일 |
|---|---|
| WireGuard (wg0) | 봉투 잠그기·열기만 (통로) |
| 리눅스 IP 포워딩 | "내 것 아니니 넘겨줘도 된다"는 허가 스위치. 이름 조회든 접속이든 매번 거침 |
| 리눅스 NAT | 넘길 때 보낸 사람을 10.10.1.77로 바꾸고, 답장 때 되돌림 |

WireGuard만 있으면 server-vpn 자신과만 통신된다. 뒤 서버로 가려면 포워딩과 NAT가 필요하다.

### 누가 설정했나

| 설정 | 누가 |
|---|---|
| PC의 DNS, AllowedIPs | 우리 (WireGuard 설정 파일) |
| wg0, 키 등록, IP 포워딩, NAT | 우리 (`site.yml`, Secondary는 `vpn-ha.yml`) |
| 목적지 IP | 자동 (DNS 답을 PC가 패킷에 적음) |
| 10.10.0.0/16 → local | 자동 (VPC 만들 때 NHN) |
| 보안 그룹 규칙 | 우리 (콘솔) |
| `*.aim.internal` 이름 | 우리 (`dns.yml`, 두 DNS에 함께) |
| Nginx 이름 분기 | 우리 (`proxy.yml`) |

비유: VPC는 회사 건물, server-vpn은 정문 경비실, 내부 DNS는 안내데스크, WireGuard는 출입증과 잠긴 택배다. DNS는 주소를 안내하고, Nginx가 실제로 배달한다.

---

## 3. VPN 팀원 → 관리자 페이지

주소는 하나(`https://aimw.duckdns.org/admin`)이고, **VPN + 관리자 권한**일 때만 열린다. 설정 파일, 확인 명령, 되돌리는 방법은 [admin-access.md](admin-access.md)에 있다.

### 세 겹

| 겹 | 누가 | 하는 일 |
|---|---|---|
| ① 길 나누기 | 내부 DNS (split DNS) | VPN 사용자에게 `aimw.duckdns.org` = **10.10.1.200**(공개 입구의 대표 주소)을 알려 줌 |
| ② 막고 열기 | server-lb 두 대 | 관리자 경로는 출발지 **10.10.1.77**(server-vpn)만 통과, 나머지는 404 |
| ③ 관리자 구분 | Keycloak + 백엔드 | `aim-admin` 권한 확인 |

### VPN을 켰을 때

```
① PC: "aimw.duckdns.org 어디?" → 10.10.2.16(server-dns) → 10.10.x라 VPN 통로로
② server-vpn: 출발지를 10.10.1.77로 바꿔 넘김 (NAT)
③ server-dns: "10.10.1.200" (split DNS) → 같은 길로 PC에 답
④ PC → 10.10.1.200: 이것도 10.10.x라 VPN 통로로
⑤ server-vpn: 출발지를 10.10.1.77로 바꿈
⑥ server-lb: "/admin이고 출발지가 10.10.1.77" → 통과
⑦ 문 30336 → Envoy → frontend (관리자 화면) → 관리자 API는 백엔드가 권한 확인
```

### VPN을 껐을 때

```
① PC → 원래 DNS(공유기·통신사) → DuckDNS → 125.6.37.143
② 인터넷 → NHN → server-lb (출발지: 집 공인 IP)
③ server-lb: "/admin인데 10.10.1.77이 아님" → 404
```

### split DNS가 하는 일

같은 이름을 어느 DNS에 묻느냐에 따라 답이 갈린다. 외부 사람이 114에 물으면 대표번호를, 사내 직원이 사내 전화번호부를 보면 내선번호를 받는 것과 같다.

```
split DNS가 없으면:
PC → 내부 DNS → (대신 물어봄) → 125.6.37.143
   → 공인 IP는 VPN 대상(10.10.0.0/16)이 아님 → 통로를 안 타고 인터넷으로 감
   → server-lb에 집 공인 IP로 도착 → /admin 404 ✖

split DNS가 있으면:
PC → 내부 DNS → 10.10.1.200 → VPN 통로 → NAT(10.10.1.77) → server-lb → /admin 통과 ✔
```

**VPN 사용자의 접속을 통로 안으로 끌어들이는 장치다.** 그래야 server-lb가 출발지로 VPN 사용자를 골라낼 수 있다.

### 내부 DNS가 이름별로 하는 일 (VPN 켬)

| 물은 이름 | 하는 일 | PC가 받는 답 |
|---|---|---|
| `gitea.aim.internal` | 자기 장부로 바로 답함 | 10.10.2.12 |
| `없는이름.aim.internal` | aim.internal의 주인이라 **"없음"으로 끝냄**. 밖에 안 물어봄 | NXDOMAIN |
| `aimw.duckdns.org` | **split DNS 장부**로 바로 답함. 밖에 안 물어봄 | **10.10.1.200** |
| `naver.com`, `vpn-aimw.duckdns.org` | 주인이 아니라 **8.8.8.8, 1.1.1.1에 대신 물어** 답을 전달 | 공인 IP |

- VPN을 켠 PC는 **모든 이름**을 내부 DNS에 묻는다. 바깥에 묻는 일은 내부 DNS가 대신 한다.
- DuckDNS와 내부 DNS는 **서로 묻지 않는 별개의 장부**다. DuckDNS 값은 DuckDNS 사이트에, 내부 DNS 값은 `dns.yml`에 우리가 적었다.
- split DNS는 VPN 사용자에게만 영향을 준다. 인터넷 사용자는 내부 DNS에 묻지 않고, 파드는 `aim.internal`만 묻는다.

### `DNS = …` 설정은 어디서 오나

| 순서 | 위치 | 내용 |
|---|---|---|
| ① 값 | `ansible/group_vars/vpn.yml` | `dns_server: "10.10.2.16, 10.10.2.81"` |
| ② 틀 | `ansible/templates/client.conf.j2` | `DNS = {{ dns_server }}` |
| ③ 결과 | server-vpn `/etc/wireguard/clients/<이름>.conf` | 팀원별 설정 파일, 1:1 전달 |
| ④ 팀원 PC | WireGuard 앱 | `[Interface]` 아래 `DNS = 10.10.2.16, 10.10.2.81` |

12-22 이전에 파일을 받은 사람은 Secondary 주소가 없을 수 있다. 앱에서 직접 추가한다([onboarding.md](onboarding.md)).

### NAT 두 종류: 바꾸는 쪽이 반대

| NAT | 바꾸는 것 | server-lb에 보이는 출발지 |
|---|---|---|
| **플로팅 IP** (NHN) | **받는 주소** (125.6.37.143 → 10.10.1.200) | 사용자의 공인 IP 그대로 |
| **server-vpn NAT** | **보낸 주소** (10.99.0.x → 10.10.1.77) | VPN 사용자 전원이 **10.10.1.77** |

이 차이 덕분에 server-lb는 출발지만 보고 VPN 여부를 판단할 수 있다.

---

## 4. 인터넷 사용자 → 서비스

| 단계 | 어디서 | 무슨 일 | 근거 |
|---|---|---|---|
| ① | 사용자 PC | `aimw.duckdns.org`를 DuckDNS에 물어 공인 IP(125.6.37.143)를 받음 | DuckDNS |
| ② | NHN | 공인 IP로 온 요청을 공개 입구의 대표 주소(10.10.1.200)로 넘김 | 플로팅 IP |
| ③ | server-lb | 대표 주소를 들고 있는 서버가 받음. `http://`면 `https://`로 다시 오게 함 | `wearpoint-http-redirect.conf` |
| ④ | server-lb | 이름이 `aimw.duckdns.org`가 아닌 HTTPS 요청은 거절 | `default-https-reject.conf` |
| ⑤ | server-lb | 공인 인증서로 HTTPS를 풀고, 관리자 경로는 VPN 출발지만 통과 (3장) | `wearpoint-https-proxy.conf`, `aim-admin-guard.conf` |
| ⑥ | server-lb | 워커 노드 4대(10.10.3.50·96·16·93)의 30336 중 하나를 **돌아가며** 고름 | `envoy-https-upstream.conf` |
| ⑦ | server-lb | 고른 노드가 한 번 실패하면 그 노드를 **30초 동안 빼고** 보냄 | `max_fails=1 fail_timeout=30s` |
| ⑧ | 워커 노드 | 30336으로 온 요청을 Envoy 파드로 넘김. 어느 노드로 들어왔든 같은 Envoy로 감 | NodePort, `externalTrafficPolicy: Cluster` |
| ⑨ | Envoy | 내부 인증서로 다시 HTTPS를 풀고 주소 뒷부분을 봄 | Gateway `https` 리스너, `envoy-internal-tls` |
| ⑩ | Envoy | `/keycloak`으로 시작하면 keycloak, 나머지는 전부 frontend | `keycloak-route`, `cnc-wearpoint-route` |
| ⑪ | 쿠버네티스 | keycloak, frontend 파드로 전달 | Service·EndpointSlice |

포트 번호 30336 → 443 → 10443은 **같은 문의 바깥 번호와 안쪽 번호**다. 길이 따로 있는 것이 아니다.

### Envoy는 1개, 노드 사이를 건너감 (12-19 확인 기준)

- 출입문(노드)은 4개지만 Envoy 파드는 1개다. 어느 문으로 들어와도 그 파드로 모인다. 그래서 노드 사이를 **최대 두 번** 건너갈 수 있다. 정상 동작이고, 지연은 아주 작다 [추정].
- `externalTrafficPolicy: Cluster`는 "어느 노드로 들어와도 파드가 있는 곳으로 넘겨 줘라"라는 설정이다. 반대 설정(`Local`)은 Envoy가 없는 노드로 들어온 요청을 실패시키므로, Envoy가 1개일 때는 `Cluster`가 맞다.
- **남은 단일 장애점:** 공개 입구를 두 대로 늘렸어도 Envoy 파드나 그 노드가 멈추면 사이트 전체가 멈춘다. Envoy 다중화는 쿠버네티스 담당과 정할 일이다.
- `envoy-gateway` 파드는 길 안내 표를 쓰는 **관리자**이고 손님을 받지 않는다. 멈추면 표를 새로 고칠 수 없을 뿐, 이미 정해진 길은 보통 계속 동작한다 [일반 동작, 우리 환경 미시험].

### 암호화(HTTPS) 구간

HTTPS는 **구간마다 따로** 걸린다. server-lb와 Envoy에서 각각 풀고 다시 잠근다. 그래서 두 곳 모두 경로(`/admin`, `/keycloak`)를 보고 길을 나눌 수 있다.

| 구간 | 인증서 | 상대 확인 | 상태 |
|---|---|---|---|
| 사용자 → server-lb | 공인 인증서 | 브라우저가 확인 | 동작 중 |
| server-lb → Envoy | `envoy-internal-tls` | server-lb가 Envoy 인증서를 확인하는지 **모름** | 연결(TCP)만 확인 |
| Envoy → keycloak | keycloak 인증서 | 확인하도록 설정 (`keycloak-ca`) | 동작 중 |
| Envoy → frontend | 없음 (일반 HTTP) | - | 클러스터 내부라 흔한 구성 |

---

## 5. server-ci와 쿠버네티스 사이

### Nginx는 두 종류

| | server-lb Nginx (두 대) | server-ci Nginx (한 대) |
|---|---|---|
| 역할 | **공개 정문** | **내부 안내판.** 포트 없는 내부 주소를 실제 프로그램으로 연결 |
| 누가 씀 | 인터넷 사용자, VPN 관리자 | VPN 팀원 |
| Envoy | **거침** | **안 거침** |

### 쿠버네티스 → server-ci

| 누가 | 무엇을 | 길 | 상태 |
|---|---|---|---|
| Argo CD 파드 | Gitea에서 배포 설정 읽기 | 파드 → (CoreDNS → 내부 DNS로 이름 찾기) → server-ci | 접속 확인 |
| 노드(containerd) | Zot에서 이미지 받기 | 노드 → server-ci Zot(5000) 직접 | 목록 조회 확인 |
| Grafana 파드 | CI 쪽 정보를 가져오는지? | - | **모름** |

들어가려면 관문 두 개를 통과해야 한다.

| 관문 | 내용 |
|---|---|
| ① 보안 그룹 sg-ci | 출발지는 파드 주소(192.168.x)가 아니라 **노드 주소(10.10.3.x)**로 보인다. 규칙도 노드 대역 기준 |
| ② 서버 안 프로그램 | 그 포트가 **10.10.2.12에서 듣고 있어야** 한다 ([server-ci-binding.md](server-ci-binding.md)) |

**DNS는 주소만 알려 준다.** DNS가 정상인데 접속이 안 되면 이 두 가지를 차례로 본다.

### server-ci → 쿠버네티스

| 무엇 | 길 | 상태 |
|---|---|---|
| `argocd.aim.internal` | server-ci Nginx → NodePort **32619**(HTTPS) → Argo CD | 확인 (12-16, 테스트 입구) |
| `mlflow.aim.internal` | server-ci Nginx → NodePort **32621** → MLflow | 확인 (12-21, [mlflow-internal.md](mlflow-internal.md)) |
| `grafana.aim.internal` | `aimw.duckdns.org/grafana/`로 다시 보냄(301). 이후는 공개 입구 → Envoy 길 | 12-18 정식 입구로 변경 ([grafana-embed.md](grafana-embed.md)) |
| 서비스 배포 | Jenkins가 이미지를 Zot에 올리고 `aim-deploy`의 태그를 바꿈 → Argo CD가 가져가 반영. Jenkins가 쿠버네티스에 직접 넣지 않음 | 동작 중 |

server-ci Nginx 설정에는 노드 **IP와 포트가 직접** 적혀 있다. 그래서 이 구간은 내부 DNS가 멈춰도 영향이 없다.

---

## 6. 왜 Argo CD는 Envoy가 아니라 NodePort인가

쿠버네티스 안 서비스(ClusterIP)는 **클러스터 밖에서 직접 들어갈 수 없다.** 밖에서 들어가려면 NodePort 문이 필요하다. Envoy도 NodePort(30336)로 들어간다. 차이는 문 뒤에 무엇이 있느냐다.

| 문 | 문 뒤 | 특징 |
|---|---|---|
| 30336 | **Envoy** → 경로로 여러 서비스에 나눠 보냄 | 서비스가 늘어도 문은 하나 |
| 32619 | **Argo CD** 하나 | 서비스마다 문 하나 |

> **Envoy로 갈 수는 있는데, 테스트 단계라 사용자가 쓰는 사이트에 영향을 주지 않는 쪽을 먼저 택했다.** (12-16)

| 정문(Envoy)을 쓰면 | 쪽문(NodePort)을 내면 |
|---|---|
| 사용자가 쓰는 길표를 고쳐야 함. 실수하면 **사이트 전체**에 영향 | Argo CD 하나만 바뀜 |
| 쿠버네티스 담당 팀원의 설정(Gateway·HTTPRoute)을 바꿔야 함 | 최소한으로 |
| 인터넷에서 Argo CD까지 **길이 생김**. 규칙으로 막아야 함 | 인터넷에서 오는 길이 **아예 없음** |
| Envoy가 멈추면 Argo CD도 같이 멈춤 | Envoy가 멈춰도 Argo CD로 들어가 복구 가능 |

Envoy로 옮기려면 HTTPRoute에 경로 추가(쿠버네티스 담당), `aim-admin-guard.conf`에 VPN 전용 경로 추가(인프라), Argo CD의 하위 경로 설정(쿠버네티스 담당, 설정 이름 확인 필요)이 필요하다. Grafana가 12-18에 이 방식으로 옮겼다.

---

## 7. 한 대가 멈추면

| 멈춘 것 | 인터넷 사용자 | VPN 팀원 | 파드 |
|---|---|---|---|
| server-lb 한 대 | 몇 초 끊긴 뒤 이어짐 | 관리자 페이지도 같음 (server-lb-b가 일할 때의 `/admin`은 아직 시험 전) | 영향 없음 |
| server-vpn | 영향 없음 | 약 15초 뒤 스스로 다시 연결. **그동안 관리자 페이지만 열리지 않음** (출발지가 10.10.1.101로 바뀜) | 영향 없음 |
| server-dns | 영향 없음 | Secondary가 답함 | 처음 몇 번 약 2초 늦고 이어짐 |
| 내부 DNS 두 대 모두 | 영향 없음 (DuckDNS) | 모든 이름 조회 중단. 임시 방법은 [dns-down.md](dns-down.md) | CoreDNS 캐시 30초 뒤 `aim.internal` 조회 중단 |
| server-ci | 영향 없음 | 내부 도구 접속 불가 | 새 배포, 이미지 받기 불가 |
| Envoy 파드 | **사이트 전체 중단** | 관리자 페이지 중단. Argo CD는 열림 | 영향 없음 |

근거: [lb-ha.md](lb-ha.md) 3장, [vpn-ha.md](vpn-ha.md) 3·6장, [dns-ha.md](dns-ha.md) 4장. server-ci와 Envoy 줄은 구성으로 본 것이고 실제로 멈춰 보지는 않았다.

---

## 8. 자주 헷갈리는 것

| 질문 | 답 |
|---|---|
| DNS가 트래픽을 중계하나? | 아니다. 주소만 알려 주는 **안내데스크**. 접속은 받은 주소로 직접 간다 |
| VPN을 켜면 이름이 없을 때 공인 IP로 가나? | 이름의 주인에 따라 다르다. `aim.internal`에 없으면 "없음"으로 끝난다. 주인이 아닌 이름은 내부 DNS가 대신 물어 공인 IP를 준다 (3장) |
| VPN을 안 켜면 `*.aim.internal`은? | 찾을 수 없다. 인터넷 DNS는 이 이름을 모른다 |
| 공인 IP → 사설 IP는 누가 바꾸나? | DNS가 아니라 **NHN(플로팅 IP)**이 받는 주소를 바꾼다 |
| 포트포워딩을 쓰나? | VPN에서 쓰는 것은 **IP 포워딩 + NAT**다. 공인 주소를 내부 주소로 바꾸는 일은 NHN 플로팅 IP가 한다 |
| 노드 4개로 나누는데 Envoy가 멈추면? | 4개 문이 다 Envoy 하나로 모이므로 전체가 멈춘다 |
| 내부에서는 NodePort가 필요 없나? | 클러스터 **안**끼리는 필요 없다. 클러스터 **밖**(server-ci, VPN)에서는 필요하다 |

---

## 9. 확인 필요

| # | 항목 | 누구에게 |
|---|---|---|
| 1 | server-lb가 Envoy 인증서를 확인하는지 (`proxy_ssl_verify`) | 인프라 |
| 2 | server-lb의 사용자 IP 헤더(X-Forwarded-For)를 바깥에서 위조할 수 있는지 | 인프라 |
| 3 | 10.10.3.81(k8s-control)을 server-lb 목록에서 뺀 것이 의도인지 | 쿠버네티스 |
| 4 | Argo CD가 Gitea를 이름으로 쓰는지 IP로 쓰는지 | 쿠버네티스 |
| 5 | Grafana가 server-ci 쪽 정보를 가져오는지 | 쿠버네티스 |
| 6 | server-lb 설정 파일(`wearpoint-https-proxy.conf`, `envoy-https-upstream.conf` 등) 사본을 저장소에 보관 | 인프라 |
| 7 | Envoy 파드가 지금도 1개인지 (12-19 확인) | 쿠버네티스 |
