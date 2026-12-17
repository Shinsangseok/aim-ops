# 관리자 페이지 접근 (2026-12-17, 계획)

주소는 공개와 같다: `https://aimw.duckdns.org/admin`.
**VPN을 켜고 `aim-admin` 권한이 있을 때만** 열린다. 둘 중 하나라도 아니면 막힌다.

> `admin.aim.internal` 방식(`docs/internal-proxy.md` "관리자 페이지 연결", 커밋 07e18a0)을 대체한다. 주소가 달라 사용자에게 어색하다는 이유로 변경.

## 핵심: 같은 주소라도 "어느 길로 왔는지"로 구분

1. **VPN 끈 사람**: 인터넷 DNS가 `aimw.duckdns.org` → 공인 IP `125.6.37.143`을 알려준다. 요청은 인터넷을 거쳐 server-lb에 도착하고, server-lb가 보는 출발지는 그 사람의 공인 IP다.
2. **VPN 켠 사람**: DNS로 내부 DNS(server-dns `10.10.2.16`)를 쓴다(WireGuard 설정 `DNS =`). 여기에 `aimw.duckdns.org → 10.10.1.52`(server-lb 사설 IP)를 한 줄 넣는다. 같은 주소를 쳐도 요청이 VPN 사설망으로 server-lb에 도착하고, 출발지는 server-vpn `10.10.1.77`로 보인다(server-vpn이 NAT하기 때문).
3. **server-lb Nginx**: `/admin`과 관리자 API는 출발지가 `10.10.1.77`일 때만 허용하고, 나머지는 막는다.
4. **프론트·백엔드**: Keycloak 토큰의 `aim-admin` 권한을 확인한다. **필수.**

| 역할 | 담당 |
|---|---|
| 길 나누기 | server-dns (내부 DNS) |
| 막고 열기 | server-lb Nginx (출발지 IP) |
| 관리자 구분 | Keycloak `aim-admin` (프론트 + 백엔드) |

주소와 인증서는 공개와 같다. 이 방식에서는 server-ci를 거치지 않는다.

```
VPN 끔: PC → 인터넷 DNS → 125.6.37.143 → server-lb (출발지 공인 IP) → /admin 차단
VPN 켬: PC → server-dns → 10.10.1.52 → server-vpn(NAT) → server-lb (출발지 10.10.1.77) → /admin 허용 → Envoy 30336 → 프론트
```

## 왜 VPN + 권한인가

권한 검사는 어느 방식이든 필수다. VPN은 그 앞에 한 겹 더 두는 것이다. 둘 중 하나를 고르는 게 아니다.

| 방식 | 막는 것 | 남는 위험 |
|---|---|---|
| 공개 + TLS | 도청 | TLS는 암호화일 뿐 접근 제한이 아님 |
| 공개 + 권한만 | 비관리자 | 권한 검사 실수, 관리자 계정 탈취 시 바로 뚫림 |
| 공개 + IP 허용 | 허용 IP 밖 | 관리자 IP 바뀔 때마다 관리, 집·카페에서 못 씀 |
| **VPN + 권한 (채택)** | VPN 밖 전부 + 비관리자 | 위 실수가 있어도 VPN 밖에서는 닿지 않음 |

관리자 기능(가입 승인, 권한 회수)은 영향이 커서 이쪽을 쓴다.

## 정리해 둔 개념

- **DNS = 주소 안내, Nginx = 배달.** DNS는 "이 이름은 이 IP"만 알려준다. 막고 여는 것은 요청을 받는 Nginx가 한다.
- **리버스 프록시**: 서버 앞에서 대신 받는 것. server-lb·server-ci의 Nginx가 이것. (포워드 프록시는 사용자 쪽에서 대신 나가는 것. 여기서는 안 씀.)
- **공인 IP**: `125.6.37.143`은 NHN Cloud가 server-lb에 붙여 준 공인 IP다. 인터넷 요청은 이 IP로 들어와 server-lb(`10.10.1.52`)에 도착한다.
- **VPN은 Split Tunnel**: `10.10.0.0/16`만 VPN으로 가고, 나머지 인터넷은 원래대로 나간다. 그래서 VPN 사용자도 외부 DNS 대신 내부 DNS가 답을 줘야 사설망 길로 간다.
- **SPA 주의**: 화면 경로 `/admin` 차단은 직접 접속만 막는다. 화면 코드(JS)는 클라이언트 라우팅으로 열릴 수 있으므로 **실제 보호 대상은 관리자 API**다. API는 server-lb 출발지 검사 + 백엔드 `aim-admin` 검사를 둘 다 건다.
- **구간별 암호화**: PC → server-lb는 HTTPS(VPN이면 WireGuard도). server-lb → Envoy는 HTTPS(30336). Envoy → 프론트·백엔드 Pod는 클러스터 안 HTTP. 내부 HTTPS는 후속 과제.

## 바꿀 것 (적용 전, 계획)

| 위치 | 변경 | 되돌리기 |
|---|---|---|
| server-dns | `aimw.duckdns.org` 존 추가, `@ A 10.10.1.52` (dns.yml) | 존 삭제 후 `dns.yml` |
| server-lb | duckdns 443 블록에 `/admin`, 관리자 API location 추가 (아래) | 추가한 location 삭제, `nginx -t && reload` |
| 백엔드 | 관리자 API를 `/api/admin/` 아래로 모으고 `aim-admin` 검사 (Keycloak 때) | - |
| 프론트 | 31402d4 되돌림: nginx `/admin` Host 검사 삭제, `ADMIN_URL` 기본값 `/admin` | - |

server-lb 추가 예시 (기존 `location /`의 proxy 설정을 그대로 복사):

```nginx
location ^~ /admin {
    allow 10.10.1.77;   # server-vpn (VPN 사용자 NAT 출발지)
    deny  all;
    # 기존 location / 의 proxy_pass, proxy_set_header 그대로
}
location ^~ /api/admin/ {
    allow 10.10.1.77;
    deny  all;
    # 동일
}
```

`10.x` 전체가 아니라 `10.10.1.77`만 허용한다. 10.x에는 k8s 노드 등 다른 서버도 있기 때문이다.

## 적용 전 확인

| # | 확인 | 명령 (프롬프트) | 기대 |
|---|---|---|---|
| 1 | VPN 클라이언트 DNS가 server-dns | `PS C:\> Get-DnsClientServerAddress \| Select InterfaceAlias,ServerAddresses` | WireGuard 인터페이스에 `10.10.2.16` |
| 2 | AllowedIPs에 server-lb 포함 | `PS C:\> Get-NetRoute -DestinationPrefix 10.10.0.0/16` | WireGuard 인터페이스 경로 (`10.10.0.0/16` ⊃ `10.10.1.52`) |
| 3 | server-lb가 보는 출발지 | VPN 켜고 `PS C:\> curl.exe -sk -o NUL https://10.10.1.52/ -H "Host: aimw.duckdns.org"` 후 `[rocky@server-lb]$ sudo tail -3 /var/log/nginx/access.log` | 출발지 `10.10.1.77` |
| 4 | 공개 요청 출발지가 진짜 공인 IP | VPN 끄고 공개 주소 접속 후 3번 로그 | 사설 IP가 아니어야 함 (앞에 NHN LB가 있어 10.x로 보이면 이 방식 불가) |
| 5 | sg-lb에서 VPN 443 허용 | 콘솔 `sg-lb` | `임의 ← sg-vpn` (12-15 추가됨) |
| 6 | server-lb 443이 사설 IP로도 받음 | `[rocky@server-lb]$ sudo ss -ltnp \| grep ':443'` | `0.0.0.0:443` 또는 `10.10.1.52:443` |
| 7 | Host 검사 충돌 없음 | 3번 결과가 200 | `if ($host != aimw.duckdns.org)`는 같은 주소라 통과 |
| 8 | 관리자 API 경로 | 백엔드 담당과 `/api/admin/` 합의 | - |

## 이전 방식(admin.aim.internal) 정리

| 항목 | 상태 | 할 일 |
|---|---|---|
| HTTPRoute `admin-vpn-route` | k8s 적용됨, 공개 200 유지 확인 | 새 방식 확인 후 `kubectl -n cnc-wearpoint delete httproute admin-vpn-route`, `k8s/admin-vpn-route.yaml` 삭제 |
| server-ci `admin.aim.internal` 블록 | 저장소 반영(07e18a0) | 삭제 후 `proxy.yml` |
| DNS `admin` 레코드 | 저장소 반영(07e18a0) | 삭제 후 `dns.yml` |
| 프론트 PR #5 (31402d4) | 병합 전 | 위 "프론트" 줄대로 되돌린 뒤 병합. 그대로 병합하면 VPN에서도 `/admin` 404 |
