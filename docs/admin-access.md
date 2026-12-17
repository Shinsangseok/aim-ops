# 관리자 페이지 접근 (2026-12-17)

주소는 하나, `https://aimw.duckdns.org/admin`. **VPN + `aim-admin`** 둘 다일 때만 열린다.

```
VPN 끔: PC → 인터넷 DNS → 125.6.37.143 → server-lb (출발지: 공인 IP)  → /admin 404
VPN 켬: PC → server-dns → 10.10.1.52  → server-lb (출발지: 10.10.1.77) → /admin 허용 → 프론트
```

1. VPN 끈 사람은 인터넷 DNS가 공인 IP를 알려줘서 인터넷으로 들어온다.
2. VPN 켠 사람은 내부 DNS(server-dns)가 server-lb 사설 IP를 알려줘서 VPN으로 들어온다. 출발지는 server-vpn(`10.10.1.77`)으로 보인다(NAT, `docs/network-faq.md`).
3. server-lb Nginx가 `/admin`, `/api/admin/`을 출발지 `10.10.1.77`일 때만 허용한다.
4. 프론트·백엔드가 Keycloak `aim-admin` 권한을 확인한다. **필수.**

| 역할 | 누가 | 파일 |
|---|---|---|
| 길 나누기 | server-dns | `ansible/group_vars/dns.yml` `dns_override_zones` |
| 막고 열기 | server-lb Nginx | `ansible/lb.yml` (`server-lb/aim-admin-guard.conf` + duckdns 블록 `if` 한 줄) |
| 관리자 구분 | Keycloak + 백엔드 | `/api/admin/`에서 `aim-admin` 검사 (Keycloak 때) |

## 사전 확인 (12-17 완료)

- [x] 공개 요청 출발지 = 공인 IP (`client=14.36.141.67`)
- [x] VPN에서 `--resolve aimw.duckdns.org:443:10.10.1.52` → 200, 출발지 `client=10.10.1.77`
- [x] 서버들 영향 없음: k8s CoreDNS는 `aim.internal`만 server-dns에 묻는다

## 적용 순서

**A. server-lb 차단 (먼저, Ansible `lb.yml`)**: 막기만 하므로 지금 화면에 영향 없음

준비: server-dns 키(`aim-ansible`)를 server-lb `authorized_keys`에 등록, `sg-lb`에 `TCP 22 ← 10.10.2.16/32`.

`[rocky@server-dns ~]$`
```
cd ~/aim-vpn-ansible && git pull && ansible -i ansible/inventory-all.ini lb -m ping
ansible-playbook -i ansible/inventory-all.ini ansible/lb.yml --check --diff
```
바뀌는 건 `aim-admin-guard.conf`(새 파일)와 duckdns 파일의 `if ($aim_admin_block)` 한 줄, 둘뿐이어야 한다. 맞으면 `--check --diff` 빼고 실행. `nginx -t` 실패 시 플레이북이 원래대로 되돌리고 reload하지 않는다. 두 번째 실행은 `changed=0`.

확인: server-lb에서 `curl -sk -o /dev/null -w '%{http_code}\n' --resolve aimw.duckdns.org:443:10.10.1.52 https://aimw.duckdns.org/admin` → 404 (`/`는 200). PC(VPN)에서 `curl.exe -s -o NUL -w "%{http_code}" --resolve aimw.duckdns.org:443:10.10.1.52 https://aimw.duckdns.org/admin` → 200.

되돌리기 `[rocky@server-lb ~]$`: `sudo rm /etc/nginx/conf.d/aim-admin-guard.conf && sudo sed -i '/aim_admin_block/d' <duckdns 파일> && sudo nginx -t && sudo systemctl reload nginx` (바뀐 파일 백업은 같은 폴더 `<파일>.<시각>~`)

**B. server-dns 길 나누기** `[rocky@server-dns ~]$`

```
cd ~/aim-vpn-ansible && git pull && ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml --check --diff
```
바뀌는 건 named.conf(존 추가)와 `override-aimw.duckdns.org.zone` 두 개여야 한다. 맞으면 `--check --diff` 빼고 실행.

확인: `dig @127.0.0.1 aimw.duckdns.org +short` → `10.10.1.52`, `dig @127.0.0.1 gitea.aim.internal +short` → `10.10.2.12`. PC(VPN) `ipconfig /flushdns` 후 `Resolve-DnsName aimw.duckdns.org` → `10.10.1.52`, 브라우저로 `/admin` 열림. VPN 끄면 공인 IP.

되돌리기: `dns.yml`에서 `aimw.duckdns.org` 줄 삭제 → `git pull` → 같은 플레이북 실행.

**C. 프론트**: PR #5에 aim-admin-1217b 커밋(admin.aim.internal Host 검사 삭제, 버튼 `/admin`) → A 확인 후 병합.

**D. 이전 방식 정리** (A~C 확인 후): `kubectl -n cnc-wearpoint delete httproute admin-vpn-route`, 저장소에서 `k8s/admin-vpn-route.yaml`, server-ci `admin.aim.internal` 블록, DNS `admin` 레코드 삭제.

## 참고

- **왜 VPN + 권한**: 권한 검사는 필수, VPN은 한 겹 더. 권한 실수·계정 탈취가 있어도 VPN 밖에선 닿지 않는다.
- **`$uri` 기준 검사**: `/%61dmin`, `/ADMIN`, `/x/../admin`도 막힌다 (로컬 테스트).
- **`10.10.1.77`만 허용**: `10.x` 전체면 k8s 노드 등 다른 서버도 통과한다.
- **SPA**: 화면 `/admin` 차단만으론 부족하다. 실제 보호 대상은 관리자 API.
