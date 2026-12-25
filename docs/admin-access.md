# 관리자 페이지 접근 제한

주소는 하나, `https://aimw.duckdns.org/admin`. **VPN + `aim-admin`** 둘 다일 때만 열린다. (12-17 적용, 12-21에 공개 입구 이중화에 맞춰 대표 주소로 변경)

```
VPN 끔: PC → 인터넷 DNS → 125.6.37.143 → server-lb (출발지: 공인 IP)   → /admin 404
VPN 켬: PC → 내부 DNS   → 10.10.1.200  → server-lb (출발지: 10.10.1.77) → /admin 허용 → 프론트
```

`10.10.1.200`은 server-lb 두 대가 함께 쓰는 대표 주소다([lb-ha.md](lb-ha.md)). 단계별 흐름과 split DNS 설명은 [network-flow.md](network-flow.md) 3장, 왜 VPN과 404인지는 [network-faq.md](network-faq.md) 3장에 있다. 이 문서는 **설정 위치, 확인, 되돌리기**만 다룬다.

## 1. 누가 무엇을 하나

| 역할 | 누가 | 파일 |
|---|---|---|
| 길 나누기 | 내부 DNS 두 대 | `ansible/group_vars/dns.yml`의 `dns_override_zones` |
| 막고 열기 | server-lb 두 대의 Nginx | `server-lb/aim-admin-guard.conf` (`ansible/lb.yml`이 배치) + 사이트 설정의 `if` 한 줄 |
| 관리자 구분 | Keycloak + 백엔드 | `/api/admin/`에서 `aim-admin` 검사 (12-18부터) |

### 막는 규칙 (`aim-admin-guard.conf`)

| 줄 | 뜻 |
|---|---|
| `geo` | 출발지가 10.10.1.77이면 "VPN"(1), 아니면 0 |
| `map` | VPN이 아닌데(0) 관리자 경로면 "막기"(1) |
| `if` (사이트 설정) | 막기면 404 |

VPN에서만 열리는 경로: `/admin`, `/api/admin/`, `/grafana`, Keycloak 관리 콘솔(`/keycloak/…`. 로그인에 필요한 `realms/`와 `resources/`는 공개), `/keycloak/realms/master`

- **`$uri` 기준 검사**: `/%61dmin`, `/ADMIN`, `/x/../admin`도 막힌다 (로컬 테스트).
- **`10.10.1.77`만 허용**: `10.x` 전체면 쿠버네티스 노드 등 다른 서버도 통과한다.
- **화면 차단만으로는 부족하다.** 실제 보호 대상은 관리자 API이고, 백엔드가 권한을 다시 확인한다.

> **알고 있는 한계:** VPN Secondary(server-vpn-b)가 일하는 동안에는 출발지가 `10.10.1.101`이라 VPN을 켜도 관리자 페이지가 404다. `geo`에 한 줄을 더하면 풀리지만, server-lb 담당과 합의한 뒤에 한다([vpn-ha.md](vpn-ha.md) 6장).

## 2. 규칙을 바꿀 때

`[rocky@server-dns ~]$`

```bash
cd ~/aim-vpn-ansible && git pull --ff-only
ansible-playbook -i ansible/inventory-all.ini ansible/lb.yml --check --diff
```

바뀔 줄이 예상과 같으면 `--check --diff`를 빼고 실행한다. 두 대에 함께 적용된다. 먼저 한 대만 보려면 대기 중인 쪽에 `--limit server-lb-b`를 붙인다. `nginx -t`가 실패하면 플레이북이 원래대로 되돌리고 reload하지 않는다. 두 번째 실행은 `changed=0`이다.

## 3. 확인

| 어디서 | 명령 | 기대 |
|---|---|---|
| server-dns | `dig @10.10.2.16 aimw.duckdns.org +short`, `dig @10.10.2.81 aimw.duckdns.org +short` | 둘 다 `10.10.1.200` |
| PC (VPN 켬) | `curl.exe -s -o NUL -w "%{http_code}" https://aimw.duckdns.org/admin` | 200 |
| PC (VPN 끔) | 같은 명령 | 404 (`/`는 200) |
| server-lb | `sudo grep -rn "aim_admin_block" /etc/nginx/conf.d/` | `aim-admin-guard.conf`의 줄들과 사이트 설정의 `if` 한 줄 |

VPN을 켠 직후 PC에서 예전 주소가 나오면 `ipconfig /flushdns`를 한다.

## 4. 되돌리기

| 되돌릴 것 | 방법 |
|---|---|
| 차단 (server-lb 두 대에서 각각) | `sudo rm /etc/nginx/conf.d/aim-admin-guard.conf && sudo sed -i '/aim_admin_block/d' <duckdns 파일> && sudo nginx -t && sudo systemctl reload nginx`. 바뀐 파일의 백업은 같은 폴더의 `<파일>.<시각>~` |
| 길 나누기 | `dns.yml`의 `dns_override_zones`에서 `aimw.duckdns.org` 줄 삭제 → `git pull` → `dns.yml` 플레이북 실행 (`--limit` 없이) |

## 5. 적용 기록

| 날짜 | 한 일 |
|---|---|
| 12-17 | 사전 확인: 공개 요청의 출발지는 공인 IP, VPN 요청의 출발지는 10.10.1.77. 쿠버네티스 CoreDNS는 `aim.internal`만 내부 DNS에 물어 영향 없음 |
| 12-17 | server-lb 차단(`lb.yml`) → 내부 DNS 길 나누기(`dns.yml`) → 프론트 PR #5 병합 |
| 12-17 | 이전 방식(`admin.aim.internal`, HTTPRoute `admin-vpn-route`) 정리 |
| 12-18 | 백엔드 `/api/admin/`의 `aim-admin` 검사 병합, `/grafana`를 VPN 전용 경로에 추가 |
| 12-21 | split DNS가 가리키는 주소를 10.10.1.52 → 10.10.1.200으로 변경. server-lb-b에도 같은 규칙 확인(`changed=0`) |
