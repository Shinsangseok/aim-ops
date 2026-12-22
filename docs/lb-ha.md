# server-lb 이중화 (Nginx + Keepalived, Active-Standby)

> 12-21 팀원이 구성. 우리 몫: Ansible 통합 관리(B를 `[lb]`에 추가), 내부 split DNS를 VIP로 변경, 문서. **12-21 둘 다 완료.**

## 1. 구성

| 이름 | 사설 IP | 위치 | 역할 |
|---|---|---|---|
| server-lb (A) | 10.10.1.52 | 기존 영역 | Nginx + Keepalived |
| server-lb-b (B) | 10.10.1.105 | kr-pub-b | Nginx + Keepalived |
| 공유 VIP | 10.10.1.200 | A·B 중 Active가 가짐 | 실제 요청이 들어오는 주소 |
| Floating IP | 125.6.37.143 | VIP에 연결 | 인터넷 → VIP |

- NHN 관리형 로드밸런서가 아니라 **Nginx 두 대 + Keepalived(VRRP)**. 평소엔 한 대(Active)만 VIP를 갖고, 죽으면 다른 한 대가 약 1초 안에 VIP를 가져감.
- 비유: 가게 대표 전화번호(VIP)는 하나, 받는 직원(A·B)은 둘. 근무자가 쓰러지면 대기자가 그 번호를 넘겨받음.
- A·B 관리용 IP(10.10.1.52, 10.10.1.105)는 그대로. SSH·Ansible은 관리용 IP로, 서비스 요청은 VIP로.
- B의 Nginx 설정은 A에서 손으로 복제: `aim-admin-guard.conf`, HTTPS 프록시 설정, `proxy-headers.conf`, TLS 인증서.

## 2. 흐름

```
외부 사용자  → 125.6.37.143(FIP) → VIP 10.10.1.200 → Active Nginx → Envoy(30336) → 서비스
VPN 사용자   → (내부 DNS) aimw.duckdns.org = VIP 10.10.1.200 → Active Nginx → ...
```

- Keepalived는 VIP만 옮기고 **출발지 IP를 바꾸지 않음** → Nginx 로그에 외부 사용자, VPN(10.10.1.77), IoT NAT 출발지가 각각 따로 찍힘(팀원 확인).
- 그래서 관리자 차단(`aim-admin-guard.conf`의 `geo`: 10.10.1.77만 허용)도 A·B 어느 쪽이든 그대로 동작.

## 3. 전환 테스트 결과 (12-21, 팀원)

| 테스트 | 결과 |
|---|---|
| B Keepalived 종료 → VIP가 A로 이동 | 성공 |
| VRRP 상태 전환 | 약 1초 |
| 외부 HTTPS 정상 응답 재확인 | 약 4초 |
| 테스트 중 실패 | Timeout 1건 |

- Timeout 1건은 정상 범위: VIP가 넘어가는 순간 이미 열려 있던 연결은 끊김(세션 공유 없음). 브라우저 새로고침이면 복구.

## 4. Ansible 통합 관리 (12-21 완료)

왜: B는 손 복제라 나중에 A만 고치면 둘이 달라짐 → 전환되는 순간 관리자 차단이 다르게 동작할 수 있음. `lb.yml --check`가 두 대 모두 `changed=0`이면 "둘이 같다"가 확인됨.

- [x] B `authorized_keys`에 aim-ansible 공개키 `from="10.10.2.16"` 제한으로 등록 (방식은 [ansible-keys.md](ansible-keys.md)). 처음엔 `from=` 없이 들어가서 `sed`로 붙임 → 줄 맨 앞이 `from="10.10.2.16" ssh-ed25519`인지 꼭 확인
- [x] `ansible/inventory-all.ini` `[lb]`에 `server-lb-b ansible_host=10.10.1.105` (커밋 06813af), `ansible ... lb -m ping` 두 대 모두 pong
- [x] `lb.yml --check --diff` 두 대 모두 `changed=0` → B의 guard 설정·if 줄이 A와 같음, 적용할 것 없음
- `lb.yml`은 그대로. 이제부터 guard를 고치면 `lb.yml` 한 번으로 A·B 둘 다 바뀜
- 적용할 일이 생기면: B(대기 쪽)에 먼저 `--limit server-lb-b`, 확인 후 전체
- Keepalived 설정 자체는 아직 Ansible 밖(팀원 관리)

## 5. 내부 split DNS → VIP (12-21 완료)

- `ansible/group_vars/dns.yml`: `aimw.duckdns.org` 10.10.1.52 → **10.10.1.200** (커밋 8ee64c0, `dns.yml` 적용)
- 이유: 10.10.1.52(A 관리용 IP)를 가리키면 A가 죽었을 때 VPN 사용자만 관리자 페이지에 못 들어감. VIP를 가리키면 외부와 똑같이 자동 전환.
- 확인 (12-21):
  - 사전: VPN에서 `curl --resolve aimw.duckdns.org:443:10.10.1.200 .../admin` → 200
  - PC `nslookup aimw.duckdns.org 10.10.2.16` → 10.10.1.200
  - VPN에서 `/admin` 열림, VPN 밖 `/admin` 404
- 메모: 적용 때 zone serial이 이전 값보다 작아짐. secondary DNS가 없어(BIND 한 대, zone 전송 없음) 영향 없음. 나중에 secondary를 두면 serial이 커지게 맞춰야 함
- 되돌리기: 같은 줄을 10.10.1.52로 바꾸고 `dns.yml` 다시 실행

## 6. 남은 확인

| 항목 | 담당 | 내용 |
|---|---|---|
| Nginx 장애 감지 | 팀원 (12-21 확인 완료) | Keepalived `vrrp_script`(예: `pidof nginx` 또는 `curl`)로 "서버는 살아 있는데 Nginx만 죽은 경우"에도 VIP가 넘어감 |
| B Active일 때 /admin | 우리+팀원 | B가 VIP를 가진 상태(`ip -br addr \| grep 10.10.1.200`)에서 VPN `/admin` 200, VPN 밖 404 |
| Nginx·인스턴스 장애 테스트 | 팀원 | DNS 변경 후 Nginx 정지, 인스턴스 정지 각각 |
| X-Forwarded-For | 우리 | B의 `proxy-headers.conf`가 A와 같은지(`lb.yml` 밖 파일) + 위조 가능 여부(todo 보안 항목) |
| 백엔드·Keycloak 최종 IP | 우리 | B가 Active일 때 작업 기록 출발지, Keycloak 이벤트 IP가 실제 IP로 찍히는지 |
| Keepalived 설정 관리 | 나중 | `keepalived.conf`도 Ansible로 (비밀 값 `auth_pass`는 저장소에 안 올림) |
| TLS 인증서 갱신 | 나중 | 인증서 갱신 시 A·B 둘 다 바뀌는지 (한쪽만 갱신되면 전환 후 만료) |

## 7. 내부 DNS(server-dns) 이중화는 보류 [추가 12-21]

> **[갱신 12-21 밤]** 보류를 풀고 예비 DNS(server-dns-b, 새 VM)를 실증으로 당겼다. 이유와 위치는 `docs/dns-security/plan-ha.md` 2-4. 아래는 낮의 기록으로 남긴다.
>
> 결정(12-21): 지금은 내부 DNS를 이중화하지 않고, 공개 입구(server-lb)를 먼저 이중화했다. 시간이 부족해 근거만 남기고 구축은 나중에 한다.

### 보류 근거

내부 DNS는 VPN 사용자의 내부 도구 이름(gitea, jenkins 등)만 담당한다. 서비스 사용자는 공개 DNS(duckdns)를 쓰기 때문에 DNS가 멈춰도 서비스에는 영향이 없다. 설정은 전부 Ansible 코드(`dns.yml`)로 있어서, 서버가 죽어도 플레이북 한 번이면 몇 분 안에 다시 만들 수 있다. 영향 범위와 복구 시간을 비교해 보고, 공개 입구(server-lb)를 먼저 이중화했다.

| 비교 | server-lb (공개 입구) | server-dns (내부 DNS) |
|---|---|---|
| 멈추면 영향 | 서비스 사용자 전원 접속 불가 | VPN 사용자의 내부 도구 이름 조회만 불가 (서비스는 그대로) |
| 복구 | 손 복제 설정·TLS 인증서라 다시 만들기 어려움 | `dns.yml` 한 번, 몇 분 |
| 결론 | **먼저 이중화 (12-21 완료)** | 보류 |

### "그럼 고가용성이 아니지 않나?"에 대한 답

- VPN 사용자는 모두 server-vpn(10.10.1.77) **한 대**를 거친다. 그래서 내부 쪽 가용성의 한계는 DNS가 아니라 VPN이다.
- DNS VM을 따로 늘려도 server-vpn이 멈추면 내부 도구에 못 들어가는 건 같다 → 가용성이 오르지 않는다.
- 그래서 내부 쪽 다음 단계는 DNS가 아니라 **VPN 이중화**다.
  - **[갱신 12-22]** VPN 이중화를 시작했다 (server-vpn-b, 같은 Keepalived 대표 주소 방식): `docs/vpn-ha.md`
- 비유: 건물 출입문(VPN)이 하나인데 안내 데스크(DNS)만 두 개로 늘려도, 출입문이 닫히면 아무도 못 들어온다.

### 나중에 할 일 (약 1시간)

- 새 VM 없이 **server-vpn에 두 번째 BIND**를 두고, `dns.yml`로 두 곳(server-dns, server-vpn)에 같은 설정을 배포
  - server-vpn에 두는 이유: VPN이 살아 있으면 DNS도 살아 있음 → 두 대가 같이 멈추는 경우만 남고, 그건 어차피 VPN이 멈춘 것
- 클라이언트 설정: `DNS = 10.10.2.16, 10.10.1.77`로 변경. **서버 WireGuard 설정은 건드리지 않음**
- 기존 클라이언트 설정(`DNS = 10.10.2.16`)도 그대로 동작 → 새 설정 파일은 천천히 다시 나눠 줘도 됨
- 두 대가 되면 **zone serial이 늘 커지도록** 고쳐야 함. 12-21 `dns.yml` 적용 때 serial이 이전보다 작아진 적 있음(위 5번 메모). 한 대일 땐 무관하지만, 두 대에서 같은 값을 쓰거나 비교할 때 문제가 될 수 있음
- 필요한 것 확인: VPN 사용자 질의는 터널(wg0) 안으로 들어오므로 보안 그룹이 아니라 server-vpn 호스트 방화벽(nftables 등)에서 wg0 53번 허용 여부, BIND가 `10.10.1.77`에서 응답하는지(PC `nslookup gitea.aim.internal 10.10.1.77`)
