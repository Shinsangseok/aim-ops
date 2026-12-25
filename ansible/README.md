# Ansible 사용법

VPN, 내부 DNS, 내부 도구 입구, 공개 입구의 접근 제한, DNS 관제를 Ansible로 관리한다. **server-dns 한 대**(제어 노드)에서 SSH로 다른 서버에 들어가 설정한다.

- **몇 번을 실행해도 결과가 같다.** 바뀐 게 없으면 `changed=0`이다.
- 사람과 이름 목록은 파일로 관리한다. 넣고 빼고 실행하면 추가·삭제가 끝난다.

## 한눈에 보기

`[rocky@server-dns ~]$` 에서 **sudo 없이** 실행한다. (`sudo`로 실행하면 root로 SSH 접속을 시도해 실패한다)

```bash
cd ~/aim-vpn-ansible && git pull --ff-only
ansible -i ansible/inventory-all.ini all -m ping                                        # 연결 확인
ansible-playbook -i ansible/inventory-all.ini ansible/<플레이북>.yml --check --diff      # 미리보기
ansible-playbook -i ansible/inventory-all.ini ansible/<플레이북>.yml                     # 적용
```

| 플레이북 | 대상 | 하는 일 | 평소에 고치는 파일 |
|---|---|---|---|
| `dns.yml` | server-dns, server-dns-b | 내부 DNS (BIND). **두 대에 함께** | `group_vars/dns.yml`의 `dns_records` |
| `site.yml` | server-vpn | WireGuard, 팀원 키와 설정 파일 | `group_vars/vpn.yml`의 `peers` |
| `vpn-ha.yml` | server-vpn, server-vpn-b | Secondary에 같은 WireGuard 설정, 대표 주소 (Keepalived) | `group_vars/vpnha.yml` (거의 안 바뀜) |
| `lb.yml` | server-lb, server-lb-b | 관리자 경로를 VPN에서만 열기 | `../server-lb/aim-admin-guard.conf` |
| `proxy.yml` | server-ci | 내부 도구 입구 (Nginx) | `../nginx/aim-internal.conf` |
| `monitor.yml` | server-monitor, server-dns | DNS 관제와 시연용 처리기. `-e outage_demo=true`를 붙여야 [장애 발생] 기능이 켜지고, 빼고 실행하면 꺼진다 | `../poc/dns-guard/control/` |
| `dns-client.yml` | `[dnsclient]`에 적은 서버 | 서버의 이름 조회를 우리 DNS로 | `inventory-all.ini`의 `[dnsclient]` |

되돌리는 플레이북: `vpn-ha-remove.yml`, `monitor-remove.yml`, `dns-client-remove.yml`

### 두 대짜리 서버에서 지킬 것

| 대상 | 지킬 것 | 빼먹으면 |
|---|---|---|
| 내부 DNS | `dns.yml`에 `--limit`을 붙이지 않는다 | 두 서버의 이름 목록이 달라진다. 실행 끝의 자동 비교가 빨간 글씨로 멈춰 알려 준다 |
| VPN | `site.yml` 다음에 `vpn-ha.yml`을 이어서 실행한다 | 지운 사람이 Secondary에 남고, 추가한 사람은 전환 때 못 붙는다. `vpn-ha.yml --tags verify`가 두 목록이 다르면 알려 준다 |
| 공개 입구 | `lb.yml`에 `--limit`을 붙이지 않는다 (시험할 때만 `--limit server-lb-b`) | 전환되면 관리자 차단이 다르게 동작한다 |

구성과 시험 결과는 [dns-ha.md](../docs/dns-ha.md), [vpn-ha.md](../docs/vpn-ha.md), [lb-ha.md](../docs/lb-ha.md)에 있다.

### 제어 노드가 server-dns인 이유

- 공인 IP가 없는 내부 서버이고, 저장소와 Ansible이 이미 있다. Bastion과 server-vpn은 인터넷에 열려 있어 모든 서버에 들어갈 수 있는 열쇠를 두지 않는다. Windows PC는 제어 노드가 될 수 없다.
- 열쇠는 `/home/rocky/.ssh/aim-ansible`이고, 각 서버에 공개 열쇠를 등록한다. 새 서버를 추가하는 절차는 [ansible-keys.md](../docs/ansible-keys.md)에 있다.
- server-dns가 꺼지면 Ansible을 실행할 수 없다. 급할 때는 아래 비상용 방법을 쓴다.

<details>
<summary>비상용: 각 서버에서 자기 자신에게 실행</summary>

12-16 이전에 쓰던 방식이다. 서버마다 `~/aim-vpn-ansible`과 전용 인벤토리가 남아 있다. 저장소가 비공개로 바뀐 뒤 server-vpn과 server-ci의 사본은 `git pull`이 되지 않으므로([deploy-key.md](../docs/deploy-key.md)), 내용이 최신인지 먼저 확인한다. 한 대만 바뀌므로 끝나면 위 방법으로 다시 맞춘다.

```bash
# server-vpn
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml --check --diff
# server-dns
sudo ansible-playbook -i ansible/inventory-dns.ini ansible/dns.yml --check --diff
# server-ci
sudo ansible-playbook -i ansible/inventory-ci.ini ansible/proxy.yml --check --diff
```

</details>

**Ansible 밖에서 관리하는 것** (직접 변경 + 문서 기록)

| 대상 | 방법 | 기록 |
|---|---|---|
| 보안 그룹 | NHN 콘솔 | `docs/security-groups.md` |
| k8s (CoreDNS 전달, NodePort) | `kubectl` | `docs/k8s-coredns.md`, `docs/internal-proxy.md` |
| 팀원 `zot.conf` (server-ci Nginx, Zot 읽기 전용 입구) | 담당 팀원이 직접 | 저장소 `nginx/zot.conf` (사본) |
| server-lb의 HTTPS 설정, 인증서, Keepalived | 담당 팀원이 직접 | [lb-ha.md](../docs/lb-ha.md) |
| 대시보드 자동 반영 (server-dns 타이머) | 손으로 설치 | [dashboard-sync.md](../docs/dashboard-sync.md) |

---

# VPN (WireGuard)

`site.yml`이 server-vpn의 패키지, IP 포워딩, 키, `wg0.conf`, 팀원 설정 파일, 서비스를 맡는다. server-vpn-b는 `vpn-ha.yml`이 같은 설정을 옮겨 넣는다.

## 개발자 추가·삭제
`group_vars/vpn.yml`의 `peers`를 고치고, server-dns에서 **두 플레이북을 이어서** 실행한다.
```bash
ansible-playbook -i ansible/inventory-all.ini ansible/site.yml      # Primary
ansible-playbook -i ansible/inventory-all.ini ansible/vpn-ha.yml    # Secondary에 같은 목록 + 확인
```
```yaml
peers:
  - { name: sangseok, ip: "10.99.0.2" }
  - { name: kim,      ip: "10.99.0.3" }   # 추가: 줄을 넣는다 → /etc/wireguard/clients/kim.conf 생성
```
- 삭제: 줄을 지우고 두 플레이북을 실행 → 두 서버에서 차단, 그 사람의 키·설정 파일 삭제
- `ip`는 한 번 정하면 바꾸지 않는다. 이름·IP가 겹치면 실행 전에 멈춘다
- 반영은 `wg syncconf`(reload)로 하므로 접속 중인 다른 사람은 끊기지 않는다
- 개발자 설정 파일은 개인 키를 포함한다. 1:1로만 전달한다
- 설정 파일은 서버에 복사본을 만들지 말고 PC로 바로 받는다 (PC PowerShell, VPN 연결 상태):
  ```powershell
  ssh -i <키> rocky@vpn.aim.internal "sudo cat /etc/wireguard/clients/kim.conf" | Out-File -Encoding ascii kim.conf
  ```
  전달 후 PC의 파일은 지운다
- 서버 상태는 `sudo wg show`로 본다 (키를 `(hidden)`으로 가림). `wg0.conf`·`clients/*.conf`를 `cat`한 내용은 캡처·채팅·단체방에 붙이지 않는다

### 테스트 피어 (저장소에 커밋하지 않고 임시로)
`-e`로 목록 전체를 넘기면 `vpn.yml`의 `peers` 대신 쓰인다. **기존 사람을 빠뜨리면 그 사람이 삭제되므로** 반드시 `--check`로 먼저 확인한다 ("목록에서 빠진 사람" 단계가 모두 skipping이어야 함). **아래 예시는 팀원이 한 명일 때의 것이라 그대로 쓰면 나머지 팀원이 삭제된다.** 지금 `peers`에 있는 사람을 모두 넣고 vtest를 더한다.
```bash
ansible-playbook -i ansible/inventory-all.ini ansible/site.yml --check -e '{"peers":[{"name":"sangseok","ip":"10.99.0.2"},{"name":"vtest","ip":"10.99.0.250"}]}'
```
확인 후 `--check`를 빼고 적용. vtest는 Primary에만 들어가므로 전환 시험에 쓰려면 `vpn-ha.yml`도 실행한다. 테스트가 끝나면 `-e` 없이 실행하면 vtest가 삭제된다 (V6). 삭제 실행은 vtest가 아닌 터널로 접속한 상태에서 한다.

> `--check`도 **키 파일은 실제로 만든다** (`check_mode: false`, 미리보기에서 설정 파일 diff를 보여 주기 위해). 적용하지 않으면 키 파일만 남고, 다음 정상 실행 때 "목록에서 빠진 사람" 단계가 지운다.

## 주의
- `/etc/wireguard/wg0.conf`를 손으로 고치지 않는다. 다음 실행 때 플레이북 내용으로 덮어쓴다
- 보안 그룹, 플로팅 IP, DuckDNS는 플레이북이 관리하지 않는다. 콘솔에서 바꾸고 문서에 적는다 ([security-groups.md](../docs/security-groups.md), [vpn-ha.md](../docs/vpn-ha.md) 4장)
- VPN 경유 SSH로 접속한 상태에서 실행해도 된다. 만약 VPN이 끊기면 sg-vpn에 임시로 `TCP 22, 내 공인 IP/32`를 추가해 그 서버의 플로팅 IP로 접속한다

## 키 교체 (키가 노출됐을 때)
서버 키가 바뀌면 **모든 팀원의 설정 파일을 다시 보내야** 한다. VPN을 거쳐 접속한 상태에서 하면 교체 순간 접속이 끊기므로, sg-vpn에 임시 규칙(`TCP 22, 관리자 공인 IP/32`)을 넣고 **플로팅 IP로 SSH 접속**해서 진행한다.

| 순서 | 어디서 | 할 일 |
|---|---|---|
| 1 | server-vpn | 서버 키 교체면 `sudo rm -f /etc/wireguard/server.key /etc/wireguard/server.pub`, 팀원 키 교체면 `sudo rm -rf /etc/wireguard/peers/<이름> /etc/wireguard/clients/<이름>.conf` |
| 2 | server-dns | `site.yml` 실행 → 새 키 생성 |
| 3 | server-vpn | 서버 키를 바꿨다면 `sudo systemctl restart wg-quick@wg0` |
| 4 | server-dns | `vpn-ha.yml` 실행 → Secondary에 같은 설정. **두 서버의 키가 다르면 전환됐을 때 아무도 붙지 못한다** |
| 5 | server-vpn-b | 서버 키를 바꿨다면 `sudo systemctl restart wg-quick@wg0` |
| 6 | - | 새 `clients/<이름>.conf`를 1:1로 전달하고, 임시 SSH 규칙을 삭제 |

## 키 백업
팀원 키를 만들고 보관하는 곳은 server-vpn의 `/etc/wireguard`뿐이다. 팀원을 추가·삭제하거나 키를 바꾼 뒤마다 암호로 잠근 사본을 만들어 관리자 PC에 둔다. 마지막 기록은 12-15(`wg-backup-20261215b`, 5명)이다.
```bash
# [server-vpn] 만들기 (암호를 물어본다) → 열리는지 확인
sudo tar czf - -C /etc wireguard | gpg --symmetric --cipher-algo AES256 -o ~/wg-backup-$(date +%Y%m%d).tgz.gpg
gpg -d ~/wg-backup-$(date +%Y%m%d).tgz.gpg | tar tzf - > /dev/null && echo 정상
```
PC로 옮긴 뒤 서버에 있는 사본은 지운다. 암호는 비밀번호 관리자에 둔다.

> 키를 읽는 작업은 `no_log`, 키가 들어가는 템플릿은 `diff: false`라서 `--check --diff`나 `-v`로 실행해도 키가 화면에 나오지 않는다.

## 검증 (2026-12-14, 테스트 환경)
| 시나리오 | 결과 |
|---|---|
| 셸 스크립트로 만든 기존 상태에 적용 | 서버 키·sangseok 키 그대로 유지, 클라이언트 재전달 불필요 |
| 같은 플레이북 2회 실행 | 2회차 `changed=0` |
| 개발자 추가 → 삭제 | 추가 시 키·설정 생성, 삭제 시 wg0.conf에서 제거 + 파일 삭제 |
| 이름·IP 중복 | 실행 전 검사에서 중단 |
| 빈 서버에 새로 설치 | 1회차 설치, 2회차 `changed=0`, 키·설정 파일 권한 600 |

---

# 내부 DNS (BIND 9, `*.aim.internal`)

`dns.yml` 하나로 Primary(server-dns)와 Secondary(server-dns-b)를 함께 설정한다. 이중화 구성은 [dns-ha.md](../docs/dns-ha.md)에 있다.

| 파일 | 역할 |
|---|---|
| `dns.yml` | BIND 설치, `named.conf`, 존 파일, 서비스 |
| `group_vars/dns.yml` | 허용 대역, 외부 전달 DNS, **이름 목록(`dns_records`)** ← 평소에 고치는 파일 |
| `templates/named.conf.j2`, `templates/zone.j2` | 설정 틀 |
| `inventory-all.ini`의 `[dns]` | 대상 서버 두 대 |

## 서버를 새로 만들었을 때
Secondary는 [ansible-keys.md](../docs/ansible-keys.md)의 새 서버 절차 뒤에 `dns.yml`을 실행하면 끝난다. Primary는 제어 노드도 겸하므로 [dns-down.md](../docs/dns-down.md) 5장의 순서를 따른다.

## 이름 추가·삭제
`group_vars/dns.yml`의 `dns_records`를 고치고 `dns.yml`을 **`--limit` 없이** 실행한다. 반영은 reload라 서비스가 끊기지 않는다.
```yaml
dns_records:
  - { name: gitea, ip: "10.10.2.12" }
  - { name: zot,   ip: "10.10.2.12" }   # 추가
```

## 동작
| 질의 | 처리 |
|---|---|
| `*.aim.internal` | BIND가 직접 응답 |
| 그 외 (`naver.com` 등) | `dns_forwarders`(외부 DNS)에 대신 물어서 전달 |
| 허용 대역(`10.10.0.0/16`) 밖에서 온 질의 | 거부 |

- 설정 파일은 적용 전에 `named-checkconf`, `named-checkzone`으로 검사하고, 오류가 있으면 적용하지 않는다
- 존 번호(serial)는 레코드 내용으로 계산한다. 내용이 같으면 같은 값이다. 두 서버는 서로 복사하지 않고 같은 목록을 각자 받으므로, 번호가 커질 필요 없이 **같기만 하면** 된다. 실행이 끝날 때 두 서버의 번호를 비교하고 다르면 멈춘다

## 확인
```bash
# server-dns에서. 두 서버 모두 10.10.2.12가 나와야 한다
for s in 10.10.2.16 10.10.2.81; do dig @$s gitea.aim.internal +short; done
dig @10.10.2.81 naver.com +short            # 외부 이름 전달
```

## VPN 사용자에게 적용
`group_vars/vpn.yml`의 `dns_server`에 두 주소가 들어 있어(`10.10.2.16, 10.10.2.81`) 새로 만드는 설정 파일에는 자동으로 들어간다. 주소를 바꿀 때는 값을 고치고 `site.yml`을 실행한 뒤, 이미 나눠 준 파일은 각자 WireGuard 앱에서 고친다([onboarding.md](../docs/onboarding.md)).

## 검증 (2026-12-15, 테스트 환경 BIND 9.18)
| 시나리오 | 결과 |
|---|---|
| 2회 실행 | 2회차 `changed=0` |
| `gitea`·`jenkins.aim.internal` 조회 | `10.10.2.12` |
| 없는 이름 | `NXDOMAIN` |
| 레코드 추가 후 조회 | 새 레코드 응답 |
| 잘못된 IP 입력 | 실행 전 검사에서 중단 |
| 외부 이름 전달 | 테스트 환경은 외부 DNS가 막혀 있어 미확인 → 실서버에서 확인 |

---

# 내부 도구 입구 (server-ci Nginx, `*.aim.internal` 포트 없는 주소)

`http://gitea.aim.internal`처럼 포트 없이 들어오는 요청을 이름(Host)별로 각 도구에 넘기는 Nginx 설정을 Ansible로 관리한다. 배경·구조는 [docs/internal-proxy.md](../docs/internal-proxy.md).

| 파일 | 역할 |
|---|---|
| `../nginx/aim-internal.conf` | **원본.** 도구(server 블록) 추가·수정은 이 파일만 고친다 |
| `proxy.yml` | 원본을 서버에 복사 → `nginx -t` → 통과하면 reload |

## 도구 추가·수정
1. 저장소 `nginx/aim-internal.conf`에 server 블록을 추가·수정해 커밋 (`listen 10.10.2.12:80;` 필수)
2. DNS 이름이 새로 필요하면 `group_vars/dns.yml`에 한 줄 → `dns.yml` (`--limit` 없이)
3. server-dns에서
```bash
cd ~/aim-vpn-ansible && git pull --ff-only
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml --check --diff   # 바뀔 줄 확인
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml
```

## 동작
- 파일이 같으면 아무것도 안 바꾼다 (`changed=0`, reload 없음)
- 바뀌면 같은 폴더에 백업(`aim-internal.conf.<번호>.<시각>~`)을 남기고 교체 → `nginx -t`
  - 통과: `nginx reload` (연결 끊김 없음)
  - **실패: 원래 파일로 되돌리고 reload하지 않는다.** 지금 동작 중인 설정은 그대로이고 실행은 실패로 끝난다. 오류를 보고 원본을 고친다
- 백업 파일은 `.conf`로 끝나지 않아 Nginx가 읽지 않는다

## 주의
- **서버에서 `aim-internal.conf`를 직접 고치지 않는다.** 다음 실행 때 저장소 내용으로 덮어쓴다
- 팀원 `zot.conf`(Zot 읽기 전용 입구, IP·기본 서버)는 관리하지 않는다
- k8s 도구(Grafana·Argo CD)의 worker IP·NodePort가 바뀌면 `upstream` 블록을 같이 고친다

## 검증 (2026-12-16, 테스트 환경 ansible-core 2.22, 가짜 nginx -t)
| 시나리오 | 결과 |
|---|---|
| 서버 파일과 원본이 같음 (`--check --diff`, 실제 실행) | `changed=0` |
| 원본 수정 후 실행 | `changed=1`, 백업 생성, 내용 반영 |
| 문법 오류 원본 | `nginx -t` 실패 → 이전 파일로 복구, reload 없음, 실행 실패 |
| 파일이 없던 상태 + 문법 오류 | 새 파일 삭제, 실행 실패 |
