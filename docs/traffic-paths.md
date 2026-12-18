# 트래픽 경로 쉬운 정리 (2026-12-19)

누가 어느 문으로 들어가서 어디를 거쳐 서비스에 닿는지를 한 문서에 모았습니다.

- 근거: 저장소 문서(`network-flow.md`, `admin-access.md`, `k8s-coredns.md`, `todo.md`), 설정 파일, 12-19 server-lb·`kubectl` 조회 결과
- **확인된 것**과 **확인 필요**를 나눠 적었습니다. 확인 필요 목록은 8장에 있습니다.

---

## 1. 한눈에 보기

```
[클러스터 밖]                                   [쿠버네티스 클러스터 안]

인터넷 사용자 → server-lb → [문 30336] → Envoy ─┬→ frontend
  (DuckDNS)     (Nginx)                (worker3) ├→ keycloak  (/keycloak)
                                                 └→ grafana   (/grafana, VPN만)

VPN 팀원 ──→ server-ci Nginx ──→ [문 32619] ─────→ Argo CD   (Envoy 안 거침)

쿠버네티스 파드 ──(이름: CoreDNS → BIND)──→ server-ci (Gitea·Zot)
```

| 방향 | 들어가는 문 | 이름 찾기 | Envoy |
|---|---|---|---|
| 인터넷 → 서비스 | server-lb → NodePort 30336 | DuckDNS | **거침** |
| VPN 팀원 → 관리자 페이지 | server-lb(내부 IP) → 30336 | **BIND** (split DNS) | 거침 |
| VPN 팀원 → Argo CD | server-ci Nginx → NodePort 32619 | BIND | 안 거침 |
| 파드 → server-ci | 문 없음 (내부 주소로 바로) | CoreDNS → BIND | 안 거침 |
| 파드 → 파드 | 문 없음 (서비스 이름으로 바로) | CoreDNS | 안 거침 |

**비유 (아파트 단지)**

| 실제 | 비유 |
|---|---|
| 쿠버네티스 클러스터 | 담장이 있는 **단지** |
| 파드끼리 통신 | 단지 안 주민끼리. 문이 필요 없음 |
| NodePort | 담장에 낸 **출입문** |
| Envoy | 정문 **안내 데스크** (경로를 보고 각 동으로 안내) |
| server-lb | 단지 밖 큰길의 **경비 초소** |
| Argo CD 32619 | 관리사무소 **전용 쪽문** |

---

## 2. 인터넷 사용자 → 서비스 (server-lb → Envoy)

### 2-1. 움직이는 순서

| 단계 | 어디서 | 무슨 일 | 근거 |
|---|---|---|---|
| ① | 사용자 PC | `aimw.duckdns.org`를 DuckDNS에 물어 공인 IP(125.6.37.143)를 받음 | DuckDNS |
| ② | NHN 인터넷 게이트웨이 | 공인 IP로 온 요청을 server-lb 내부 주소(10.10.1.52)로 넘김 (Floating IP, 2-4) | NHN 설정 |
| ③ | server-lb | `http://`면 `https://`로 다시 오게 함 | `wearpoint-http-redirect.conf` |
| ④ | server-lb | 이름이 `aimw.duckdns.org`가 아닌 HTTPS 요청은 거절 | `default-https-reject.conf` |
| ⑤ | server-lb | 공인 인증서로 HTTPS를 풀고, 관리자 경로는 VPN 출발지만 통과 (3장) | `wearpoint-https-proxy.conf`, `aim-admin-guard.conf` |
| ⑥ | server-lb | 워커 노드 4대(10.10.3.50·96·16·93)의 30336 중 하나를 **돌아가며** 고름 | `envoy-https-upstream.conf` |
| ⑦ | server-lb | 고른 노드가 한 번 실패하면 그 노드를 **30초 동안 빼고** 보냄 | `max_fails=1 fail_timeout=30s` |
| ⑧ | 워커 노드 | 30336으로 온 요청을 Envoy 파드로 넘김. **어느 노드로 들어왔든** 같은 Envoy로 감 | NodePort, `externalTrafficPolicy: Cluster` |
| ⑨ | Envoy (worker3) | 내부 인증서로 다시 HTTPS를 풀고 주소 뒷부분을 봄 | Gateway `https` 리스너, `envoy-internal-tls` |
| ⑩ | Envoy | `/keycloak`으로 시작하면 keycloak, 나머지는 전부 frontend | `keycloak-route`, `cnc-wearpoint-route` |
| ⑪ | 쿠버네티스 | keycloak(worker2), frontend(worker1) 파드로 전달 | Service·EndpointSlice |

포트 번호 30336 → 443 → 10443은 **같은 문의 바깥 번호와 안쪽 번호**입니다. 길이 따로 있는 것이 아닙니다.

### 2-2. Envoy는 1개, 노드 사이를 건너감

- 출입문(노드)은 4개지만 Envoy 파드는 **worker3에 1개**입니다. 어느 문으로 들어와도 worker3으로 모입니다.
- 예: server-lb가 worker1을 고르면 worker1 → worker3(Envoy) → worker2(keycloak)로 **최대 두 번** 건너갑니다. 쿠버네티스에서는 정상 동작이고, 지연은 아주 작습니다 [추정].
- `externalTrafficPolicy: Cluster`가 "어느 노드로 들어와도 파드가 있는 곳으로 넘겨 줘라"라는 설정입니다. 반대 설정(`Local`)은 Envoy가 없는 노드로 들어온 요청을 실패시키므로, Envoy가 1개인 지금은 `Cluster`가 맞습니다.
- **단일 장애점:** worker3이나 Envoy 파드가 멈추면 문 4개가 열려 있어도 사이트 전체가 멈춥니다. Envoy 다중화는 k8s 담당과 정할 일입니다.
- `envoy-gateway` 파드(worker2)는 길 안내 표를 쓰는 **관리자**이고 손님을 받지 않습니다. 멈추면 표를 새로 고칠 수 없을 뿐, 이미 정해진 길은 보통 계속 동작합니다 [일반 동작, 우리 환경 미시험].
- 10.10.3.81(k8s-control)은 Gateway 주소 목록에는 있지만 server-lb 목록에는 없습니다. 사용자 트래픽을 컨트롤 노드로 보내지 않으려는 것으로 보입니다 [의도 확인 필요].

### 2-3. 암호화(HTTPS) 구간

HTTPS는 **구간마다 따로** 걸립니다. server-lb와 Envoy에서 각각 풀고 다시 잠급니다. 그래서 두 곳 모두 경로(`/admin`, `/keycloak`)를 보고 길을 나눌 수 있습니다.

| 구간 | 인증서 | 상대 확인 | 상태 |
|---|---|---|---|
| 사용자 → server-lb | 공인 인증서 | 브라우저가 확인 | 동작 중 |
| server-lb → Envoy | `envoy-internal-tls` | server-lb가 Envoy 인증서를 확인하는지 **모름** | 연결(TCP)만 확인 |
| Envoy → keycloak | keycloak 인증서 | **확인하도록 설정**(`keycloak-ca`, `keycloak.security.svc.cluster.local`) | 설정 통과, 실제 연결 성공은 미확인 |
| Envoy → frontend | 없음 (일반 HTTP) | — | 클러스터 내부라 흔한 구성 |

### 2-4. 공인 IP와 내부 IP는 같은 server-lb

| 주소 | 무엇 |
|---|---|
| 10.10.1.52 | server-lb에 원래 붙은 **내부 주소**. 서버 안에서 보이는 주소는 이것뿐 |
| 125.6.37.143 | NHN이 붙여 준 **공인 주소(Floating IP)**. NHN이 바깥에서 들고 있다가 받는 주소를 10.10.1.52로 바꿔 넘김 |

---

## 3. VPN 팀원 → 관리자 페이지

주소는 하나(`https://aimw.duckdns.org/admin`)이고, **VPN + 관리자 권한**일 때만 열립니다. 명령어와 적용 기록은 `docs/admin-access.md`에 있습니다.

### 3-1. 원리: 세 겹

| 겹 | 누가 | 하는 일 | 파일 |
|---|---|---|---|
| ① 길 나누기 | server-dns (split DNS) | VPN 사용자에게 `aimw.duckdns.org` = **10.10.1.52**(내부 IP)를 알려 줌 | `ansible/group_vars/dns.yml` |
| ② 막고 열기 | server-lb | 관리자 경로는 출발지 **10.10.1.77**(server-vpn)만 통과, 나머지 404 | `server-lb/aim-admin-guard.conf` |
| ③ 관리자 구분 | Keycloak + 백엔드 | `aim-admin` 권한 확인 | 백엔드 검사는 **todo에 남아 있음** |

### 3-2. 순서: VPN을 켰을 때

```
① PC: "aimw.duckdns.org 어디?" → 받는 곳 10.10.2.16(server-dns) → 10.10.x라 VPN 터널로
② server-vpn: 출발지를 10.10.1.77로 바꿔 넘김 (NAT)
③ server-dns: "10.10.1.52" (split DNS) → 같은 길로 PC에 답
④ PC → 10.10.1.52: 이것도 10.10.x라 VPN 터널로
⑤ server-vpn: 출발지를 10.10.1.77로 바꿈
⑥ server-lb: "/admin이고 출발지가 10.10.1.77" → 통과
⑦ → 문 30336 → Envoy → frontend (관리자 화면) → 관리자 API는 백엔드가 권한 확인
```

**VPN 터널을 두 번 지납니다.** 한 번은 주소를 물을 때, 한 번은 실제로 접속할 때입니다.

### 3-3. 순서: VPN을 껐을 때

```
① PC → 원래 DNS(공유기·통신사) → DuckDNS → 125.6.37.143
② 인터넷 → NHN → server-lb (출발지: 집 공인 IP)
③ server-lb: "/admin인데 10.10.1.77이 아님" → 404
```

### 3-4. "DNS = server-dns" 설정은 어디서 오나

| 순서 | 위치 | 내용 |
|---|---|---|
| ① 값 | `ansible/group_vars/vpn.yml` | `dns_server: "10.10.2.16"` |
| ② 틀 | `ansible/templates/client.conf.j2` | `DNS = {{ dns_server }}` |
| ③ 결과 | server-vpn `/etc/wireguard/clients/<이름>.conf` | 팀원별 설정 파일, 1:1 전달 |
| ④ 팀원 PC | WireGuard 앱 | `[Interface]` 아래 `DNS = 10.10.2.16` |

- 터널을 켜는 순간 WireGuard 앱이 Windows의 이름 조회를 10.10.2.16으로 돌립니다. 팀 README 기준으로 **모든 이름 조회**가 이 서버로 갑니다. 터널을 끄면 원래 DNS로 돌아갑니다.
- BIND를 만들기 전에 VPN을 받은 팀원은 이 줄이 없을 수 있습니다. 그럴 때는 앱에서 직접 추가합니다(`docs/onboarding.md`).
- 확인: WireGuard 앱 인터페이스 정보에 "DNS 서버: 10.10.2.16". 확인에는 `Resolve-DnsName`을 씁니다(`nslookup`은 VPN DNS를 무시할 수 있음).

### 3-5. BIND가 이름별로 하는 일 (VPN 켬)

| 물은 이름 | BIND가 하는 일 | PC가 받는 답 |
|---|---|---|
| `gitea.aim.internal` | 자기 장부(aim.internal)로 바로 답함 | 10.10.2.12 |
| `없는이름.aim.internal` | aim.internal의 주인이라 **"없음"으로 끝냄**. 밖에 안 물어봄 | NXDOMAIN |
| `aimw.duckdns.org` | **split DNS 장부**로 바로 답함. 밖에 안 물어봄 | **10.10.1.52** |
| `naver.com`, `vpn-aimw.duckdns.org` | 주인이 아니라 **8.8.8.8·1.1.1.1에 대신 물어** 답을 전달 | 공인 IP |

- PC는 VPN을 켜면 **BIND에만** 묻습니다. 바깥에 묻는 일은 BIND가 대신 합니다.
- DuckDNS와 BIND는 **서로 묻지 않는 별개의 장부**입니다. DuckDNS 값은 DuckDNS 사이트에, BIND 값은 `dns.yml`에 우리가 직접 적었습니다.

### 3-6. split DNS가 왜 필요한가

**비유:** 외부 사람이 114에 "AIM 번호?" 하고 물으면 대표번호를 받고, 사내 직원의 사내 전화번호부에는 같은 이름 옆에 내선번호가 적혀 있는 것과 같습니다. 이름은 같은데 어느 번호부를 보느냐에 따라 답이 갈립니다(split).

```
split DNS가 없으면:
PC → BIND → (대신 물어봄) → 125.6.37.143
   → 공인 IP는 VPN 대상(10.10.0.0/16)이 아님 → 터널을 안 타고 인터넷으로 감
   → server-lb에 집 공인 IP로 도착 → /admin 404 ✖

split DNS가 있으면:
PC → BIND → 10.10.1.52 → VPN 터널 → NAT(10.10.1.77) → server-lb → /admin 통과 ✔
```

**split DNS는 VPN 사용자의 접속을 터널 안으로 끌어들이는 장치입니다.** 그래야 server-lb가 출발지로 VPN 사용자를 골라낼 수 있습니다.

| 설정 위치 | 내용 |
|---|---|
| `ansible/group_vars/dns.yml` | `dns_override_zones: { name: aimw.duckdns.org, ip: "10.10.1.52" }` |
| `ansible/templates/named.conf.j2` | `zone "aimw.duckdns.org"`: 이 이름은 BIND가 주인인 것처럼 답함 |
| `ansible/templates/override-zone.j2` | `@ IN A 10.10.1.52` |

영향 범위: VPN 사용자만 바뀝니다. 인터넷 사용자는 BIND에 묻지 않고, 파드(CoreDNS)는 `aim.internal`만 BIND에 묻습니다.

### 3-7. NAT 두 종류: 바꾸는 쪽이 반대

| NAT | 바꾸는 것 | server-lb에 보이는 출발지 |
|---|---|---|
| **Floating IP** (NHN) | **받는 주소** (125.6.37.143 → 10.10.1.52) | 사용자 **집 공인 IP 그대로** (12-17 확인: `client=14.36.141.67`) |
| **server-vpn NAT** | **보낸 주소** (10.99.0.x → 10.10.1.77) | VPN 사용자 전원이 **10.10.1.77** |

이 차이 덕분에 server-lb는 출발지만 보고 VPN 여부를 판단할 수 있습니다.

### 3-8. 10.10.1.77만 통과시키는 규칙

| 위치 | 내용 |
|---|---|
| 저장소 `server-lb/aim-admin-guard.conf` | 원본 규칙 |
| 저장소 `ansible/lb.yml` | 위 파일 배치 + 사이트 설정에 `if ($aim_admin_block) { return 404; }` 한 줄 추가 |
| server-lb `/etc/nginx/conf.d/aim-admin-guard.conf` | 실제 적용된 파일 |

규칙 뜻:
- `geo`: 출발지가 10.10.1.77이면 "VPN"(1), 아니면 0
- `map`: VPN이 아닌데(0) 관리자 경로면 "막기"(1)
- `if`: 막기면 404

VPN만 들어가는 경로: `/admin`, `/api/admin/`, `/grafana`, Keycloak 관리 콘솔(`/keycloak/…`, 단 로그인에 필요한 `realms/`·`resources/`는 공개), `/keycloak/realms/master`

| 질문 | 답 |
|---|---|
| 왜 403이 아니라 404? | 403은 "있지만 안 됨"이라 관리자 페이지가 있다는 걸 알려 줌. 404면 밖에서는 존재 자체가 안 보임 |
| 왜 `10.x` 전체가 아니라 10.10.1.77만? | `10.x` 전체면 쿠버네티스 노드 등 다른 서버도 통과함 |
| 권한 검사가 있는데 VPN은 왜? | 한 겹 더. 권한 코드 실수나 계정 탈취가 있어도 VPN 밖에서는 닿지 않음 |

server-lb에서 확인 (`[rocky@server-lb ~]$`):

```bash
sudo grep -rn "aim_admin_block" /etc/nginx/conf.d/
```

`aim-admin-guard.conf`의 줄들과 사이트 설정의 `if` 한 줄이 같이 나오면 적용된 것입니다.

---

## 4. server-ci와 쿠버네티스 사이

### 4-1. Nginx는 두 대

| | server-lb Nginx | server-ci Nginx |
|---|---|---|
| 역할 | **공개 정문** | **내부 안내판.** 포트 없는 내부 주소(`gitea.aim.internal` 등)를 실제 프로그램으로 연결 |
| 누가 씀 | 인터넷 사용자, VPN 관리자 | VPN 팀원 |
| Envoy | **거침** | **안 거침** (12-17 점검: server-ci에는 Envoy로 가는 설정 없음) |

### 4-2. 쿠버네티스 → server-ci

| 누가 | 무엇을 | 길 | 상태 |
|---|---|---|---|
| Argo CD 파드 | Gitea에서 배포 설정 읽기 | 파드 → (CoreDNS → BIND로 이름 찾기) → server-ci | k8s → Gitea 접속 확인 |
| 노드(containerd) | Zot에서 이미지 받기 | 노드 → server-ci Zot(5000) 직접 | 목록 조회 확인, HTTP 레지스트리 설정은 남은 작업 |
| Grafana 파드 | CI 쪽 정보를 가져오는지? | — | **모름** |

들어가려면 관문 두 개를 통과해야 합니다.

| 관문 | 내용 |
|---|---|
| ① 보안 그룹 sg-ci | 출발지는 파드 주소(192.168.x)가 아니라 **노드 주소(10.10.3.x)**로 보임. 규칙도 노드 대역 기준 |
| ② 서버 안 프로그램 | 그 포트가 **10.10.2.12에서 듣고 있어야** 함. 원래 127.0.0.1에서만 듣던 Gitea·Zot를 12-15에 바꿈(`docs/server-ci-binding.md`) |

**DNS는 주소만 알려 줍니다.** 실제로 들어가지는지는 보안 그룹과 프로그램이 듣는 주소가 정합니다. DNS가 정상인데 접속이 안 되면 이 두 가지를 차례로 봅니다.

### 4-3. server-ci → 쿠버네티스

| 무엇 | 길 | 상태 |
|---|---|---|
| `argocd.aim.internal` | 팀원 → server-ci Nginx → NodePort **32619**(HTTPS) → Argo CD | 확인 (12-16, 테스트 입구) |
| `grafana.aim.internal` | server-ci Nginx가 `aimw.duckdns.org/grafana/`로 다시 보냄(301). 이후는 server-lb → Envoy 길 | 12-18 정식 입구로 변경 |
| Jenkins → 쿠버네티스 배포 | Jenkins가 API(6443)로 직접 넣는지, Argo CD가 Gitea를 보고 가져가는지 | **모름** |

- server-ci Nginx 설정에는 노드 **IP와 포트가 직접** 적혀 있습니다. 그래서 이 구간은 BIND가 멈춰도 영향이 없습니다.
- 사용자 서비스(front·backend)로 가는 길은 확인된 것이 없습니다.

---

## 5. 왜 Argo CD는 Envoy가 아니라 NodePort(쪽문)인가

### 5-1. 먼저 알아 둘 것

- 쿠버네티스 안 서비스(ClusterIP)는 **클러스터 밖에서 직접 들어갈 수 없습니다.** 밖에서 들어가려면 반드시 **NodePort 문**이 필요합니다.
- **Envoy도 NodePort(30336)로 들어갑니다.** 차이는 문 뒤에 무엇이 있느냐입니다.

| 문 | 문 뒤 | 특징 |
|---|---|---|
| 30336 | **Envoy** → 경로로 여러 서비스에 나눠 보냄 | 서비스가 늘어도 문은 하나 |
| 32619 | **Argo CD** 하나 | 서비스마다 문 하나 |

- 모든 서비스는 **같은 클러스터 안**에 있습니다. 위치가 다른 게 아니라, **들어가는 문과 거치는 곳**만 다릅니다.

### 5-2. 결정 이유

> **Envoy로 갈 수는 있는데, 테스트 단계라 사용자가 쓰는 사이트에 영향을 주지 않는 쪽을 먼저 택했다.** (12-16)

| 정문(Envoy)을 쓰면 | 쪽문(NodePort)을 내면 |
|---|---|
| 사용자가 쓰는 길표를 고쳐야 함. 실수하면 **사이트 전체**에 영향 | Argo CD 하나만 바뀜 |
| k8s 담당 팀원의 설정(Gateway·HTTPRoute)을 바꿔야 함 | 최소한으로 |
| 인터넷에서 Argo CD까지 **길이 생김**. 규칙으로 막아야 함 | 인터넷에서 오는 길이 **아예 없음** |
| Envoy가 멈추면 Argo CD도 같이 멈춤 | Envoy가 멈춰도 Argo CD로 들어가 복구 가능 |

HTTP라서, 또는 빨라서 고른 것이 아닙니다. 32619는 HTTPS이고, Envoy를 한 번 더 거치는 지연은 1ms 미만입니다 [추정].

### 5-3. Envoy로 옮긴다면 (정식 입구 결정 때)

Grafana가 12-18에 실제로 Envoy로 옮겼습니다. 정문을 쓰되, 앞의 server-lb에서 VPN 출발지만 통과시키는 방식입니다.

| 할 일 | 누가 |
|---|---|
| HTTPRoute에 Argo CD 경로 추가 | k8s 담당 |
| server-lb `aim-admin-guard.conf`에 경로 추가 (VPN만) | 인프라 (`lb.yml`) |
| Argo CD가 하위 경로(`/argocd` 등)에서 동작하도록 설정 | k8s 담당 [확인 필요: 설정 이름] |
| 사이트 전체 확인 | 함께 |

---

## 6. 자주 헷갈리는 것

| 질문 | 답 |
|---|---|
| DNS가 트래픽을 중계하나? | 아니요. 주소만 알려 주는 **안내데스크**. 접속은 받은 주소로 직접 감 |
| VPN을 켜면 이름이 없을 때 공인 IP로 가나? | 이름의 주인에 따라 다름. `aim.internal`에 없으면 "없음"으로 끝. 주인이 아닌 이름은 BIND가 대신 물어 공인 IP를 줌 (3-5) |
| DuckDNS가 BIND에 묻나? | 아니요. 별개의 장부이고, BIND는 인터넷에서 닿지 않음 |
| 공인 IP → 사설 IP는 누가 바꾸나? | DNS가 아니라 **NHN(Floating IP)**이 받는 주소를 바꿈 (2-4) |
| 노드 4개로 나누는데 Envoy가 멈추면? | 4개 문이 다 Envoy 하나로 모이므로 전체가 멈춤 (2-2) |
| 내부에서는 NodePort가 필요 없나? | 클러스터 **안**끼리는 필요 없음. 클러스터 **밖**(server-ci, VPN)에서는 필요 |

---

## 7. DNS가 멈추면 이 문서의 길 중 어디가 끊기나

| 길 | 영향 |
|---|---|
| 인터넷 사용자 → 서비스 | 없음 (DuckDNS) |
| VPN 팀원 → 관리자 페이지 | **끊김** (split DNS 답을 못 받음). 임시: `docs/dns-down.md` hosts 줄 |
| VPN 팀원 → `*.aim.internal` | **끊김** |
| 파드 → server-ci (이름 사용 시) | CoreDNS 캐시 30초 뒤 **끊김** (예: Argo CD가 Gitea를 이름으로 쓰면 새 배포 멈춤) |
| server-ci → NodePort | 없음 (IP 직접) |

---

## 8. 확인 필요

| # | 항목 | 누구에게 |
|---|---|---|
| 1 | 백엔드 `/api/admin/` `aim-admin` 권한 검사 (todo 미완료. 안 돼 있으면 VPN 팀원 누구나 관리자 API 호출 가능) | 백엔드 |
| 2 | server-lb가 Envoy 인증서를 확인하는지 (`proxy_ssl_verify`) | 인프라 |
| 3 | Envoy → keycloak HTTPS 실제 연결 성공 (로그인 화면 열림으로 확인) | k8s·Keycloak |
| 4 | server-lb가 사용자 IP를 헤더(X-Forwarded-For)로 넘기는지 | 인프라 |
| 5 | 10.10.3.81(k8s-control)을 server-lb 목록에서 뺀 것이 의도인지 | k8s |
| 6 | Argo CD가 Gitea를 이름으로 쓰는지 IP로 쓰는지 | k8s |
| 7 | Jenkins 배포 방식 (API 직접 / Argo CD) | CI·k8s |
| 8 | Grafana가 server-ci 쪽 정보를 가져오는지 | k8s |
| 9 | server-lb → Envoy 설정 파일(`wearpoint-https-proxy.conf`, `envoy-https-upstream.conf` 등) 사본을 저장소에 보관 | 인프라 |
