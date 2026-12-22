# Ansible로 VPN·내부 DNS 서버 관리

`scripts/*.sh`와 같은 일을 Ansible 플레이북으로 한다. 차이점:
- **멱등**: 몇 번을 실행해도 결과가 같다. 바뀐 게 없으면 `changed=0`
- **개발자 목록을 파일로 관리**: `group_vars/vpn.yml`의 `peers`에 넣고 빼면 추가·삭제가 끝난다
- 셸 스크립트로 이미 발급한 사람은 **기존 키를 그대로 가져온다** (설정 파일 재전달 불필요)

## 한눈에 보기 (서버별로 쓰는 파일)
> Ansible 설정은 하나의 Git 저장소에 있고, 서버마다 자기 역할에 맞는 playbook과 변수 파일만 실행한다. VPN 서버는 `site.yml`로 WireGuard를, DNS 서버는 `dns.yml`로 BIND를, CI 서버는 `proxy.yml`로 내부 도구 입구(Nginx)를 설정한다. 예를 들어 도메인을 추가할 때는 `group_vars/dns.yml`에 한 줄을 넣고 DNS 서버에서 `dns.yml`을 실행하면 된다.

| 구분 | server-vpn (10.10.1.77) | server-dns (10.10.2.16) | server-ci (10.10.2.12) |
|---|---|---|---|
| 대상 (inventory) | `inventory.ini` → `[vpn]` | `inventory-dns.ini` → `[dns]` | `inventory-ci.ini` → `[ci]` |
| 할 일 (playbook) | `site.yml` | `dns.yml` | `proxy.yml` |
| 평소에 고치는 파일 | `group_vars/vpn.yml` (팀원 목록, VPN 대역, 클라이언트 DNS 주소) | `group_vars/dns.yml` (도메인 레코드 목록) | 저장소 `nginx/aim-internal.conf` (도구별 server 블록) |
| 설정 파일 틀 (templates) | `wg0.conf.j2` (서버), `client.conf.j2` (팀원) | `named.conf.j2` (BIND), `zone.j2` (`aim.internal` 영역) | 없음 (파일을 그대로 복사) |
| 결과물 | `/etc/wireguard/wg0.conf`, 팀원별 `.conf` | `/etc/named.conf`, `aim.internal` 영역 파일 | `/etc/nginx/conf.d/aim-internal.conf` |

- 세 서버 모두 같은 저장소를 `~/aim-vpn-ansible`에 받아 둔다
- inventory가 `localhost ansible_connection=local`이라 **각 서버는 자기 자신만** 설정한다 (다른 서버에 SSH로 들어가 바꾸지 않는다)
- 어느 playbook을 실행하느냐로 역할이 갈린다

```bash
# server-vpn
cd ~/aim-vpn-ansible && git pull && sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml
# server-dns
cd ~/aim-vpn-ansible && git pull && sudo ansible-playbook -i ansible/inventory-dns.ini ansible/dns.yml
# server-ci
cd ~/aim-vpn-ansible && git pull && sudo ansible-playbook -i ansible/inventory-ci.ini ansible/proxy.yml
```
(실행 전 미리보기: 명령 끝에 `--check --diff`)

### 제어 노드 방식 (server-dns에서 SSH로 전체 관리, 2026-12-16 추가)
위처럼 서버마다 저장소를 받아 자기 자신에게 실행하는 대신, **server-dns 한 대**에서 `inventory-all.ini`로 다른 서버에 SSH 접속해 설정한다. 플레이북은 그대로이고 인벤토리만 다르다.
- 제어 노드가 server-dns인 이유: 공인 IP가 없는 내부 서버, 이미 저장소·Ansible이 있음. Bastion·server-vpn은 인터넷에 열려 있어 모든 서버에 sudo 가능한 키를 두지 않는다. Windows PC는 제어 노드가 될 수 없다
- 준비: server-dns에 전용 키 `/home/rocky/.ssh/aim-ansible`(ed25519) → 공개 키를 server-ci·server-vpn의 `rocky` `authorized_keys`에 추가 → `sg-ci`·`sg-vpn`에 `TCP 22 ← 10.10.2.16/32`
- **sudo 없이 실행한다** (`sudo`로 실행하면 root로 SSH 접속을 시도해 실패)
```bash
# server-dns
cd ~/aim-vpn-ansible && git pull
ansible -i ansible/inventory-all.ini all -m ping                                   # 연결 확인
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml --check --diff      # server-ci
ansible-playbook -i ansible/inventory-all.ini ansible/site.yml  --check --diff      # server-vpn
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml   --check --diff      # server-dns + server-dns-b (주, 예비 DNS 둘 다)
ansible-playbook -i ansible/inventory-all.ini ansible/lb.yml    --check --diff      # server-lb (관리자 페이지 차단, docs/admin-access.md)
ansible-playbook -i ansible/inventory-all.ini ansible/monitor.yml --check --diff     # server-monitor(관제) + 주 DNS의 속도 제한 처리기 (12-21, 순서는 파일 맨 위)
ansible-playbook -i ansible/inventory-all.ini ansible/dns-client.yml --limit server-monitor --check --diff   # 서버의 이름 조회를 우리 DNS로 (12-22, 한 대씩. docs/dns-client.md)
ansible-playbook -i ansible/inventory-all.ini ansible/vpn-ha.yml --check --diff      # VPN 이중화: 예비 server-vpn-b 설정 + 대표 주소 (12-22, docs/vpn-ha.md)
```
- **DNS는 두 대다(12-21, 예비 server-dns-b).** 이름 목록(`group_vars/dns.yml`)을 바꾸면 위 `dns.yml` 줄처럼 `--limit` 없이 실행해 두 서버에 같이 넣는다. 실행이 끝날 때 두 서버의 목록 번호를 자동으로 비교하고, 다르면 빨간 글씨로 멈춘다. 예전 방식(`inventory-dns.ini`, 주 DNS 혼자)으로 실행해도 이 비교에 걸린다
- 기존 서버별 인벤토리와 각 서버의 `~/aim-vpn-ansible`은 당분간 그대로 둔다 (비상용)
- 키를 없애려면 각 서버 `authorized_keys`에서 `ansible@server-dns` 줄을 지우고 보안 그룹 규칙을 삭제한다

**Ansible 밖에서 관리하는 것** (직접 변경 + 문서 기록)

| 대상 | 방법 | 기록 |
|---|---|---|
| 보안 그룹 | NHN 콘솔 | `docs/security-groups.md` |
| k8s (CoreDNS 전달, NodePort) | `kubectl` | `docs/internal-proxy.md`, `docs/validation.md` |
| 팀원 `zot.conf` (server-ci Nginx, Zot 읽기 전용 입구) | 담당 팀원이 직접 | 저장소 `nginx/zot.conf` (사본) |

## 구성
| 파일 | 역할 |
|---|---|
| `site.yml` | 플레이북 (패키지, IP 포워딩, 키, wg0.conf, 개발자 설정 파일, 서비스) |
| `group_vars/vpn.yml` | 환경 값과 개발자 목록 ← **평소에 고치는 파일은 이것 하나** |
| `templates/` | `wg0.conf`, 개발자 설정 파일 틀 |
| `inventory.ini` | 대상 서버 (server-vpn 안에서 자기 자신에게 실행) |

## 처음 한 번 (server-vpn에서)
```bash
sudo dnf install -y ansible-core git
git clone https://github.com/Shinsangseok/aim-vpn.git ~/aim-vpn-ansible
cd ~/aim-vpn-ansible
```

## 실행
```bash
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml --check --diff   # 미리보기 (변경 없음)
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml                  # 적용
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml                  # 한 번 더 → changed=0 이면 멱등 확인
```

## 개발자 추가·삭제
`group_vars/vpn.yml`의 `peers`를 고치고 위 "적용"을 실행한다.
```yaml
peers:
  - { name: sangseok, ip: "10.99.0.2" }
  - { name: kim,      ip: "10.99.0.3" }   # 추가: 줄을 넣는다 → /etc/wireguard/clients/kim.conf 생성
```
- 삭제: 줄을 지우고 실행 → 서버에서 즉시 차단, 그 사람의 키·설정 파일 삭제
- `ip`는 한 번 정하면 바꾸지 않는다. 이름·IP가 겹치면 실행 전에 멈춘다
- 반영은 `wg syncconf`(reload)로 하므로 접속 중인 다른 사람은 끊기지 않는다
- **VPN 서버가 두 대가 된 뒤(12-22, `docs/vpn-ha.md`)**: 위 "적용"(주 서버) 다음에 server-dns에서 `ansible/vpn-ha.yml`도 실행한다. 예비 서버에 같은 목록이 들어간다. 빼먹으면 지운 사람이 예비 서버에 남는다 (`vpn-ha.yml --tags verify`가 두 서버의 목록이 다르면 알려 준다)
- 개발자 설정 파일은 개인 키를 포함한다. 1:1로만 전달한다
- 설정 파일은 서버에 복사본을 만들지 말고 PC로 바로 받는다 (PC PowerShell, VPN 연결 상태):
  ```powershell
  ssh -i <키> rocky@vpn.aim.internal "sudo cat /etc/wireguard/clients/kim.conf" | Out-File -Encoding ascii kim.conf
  ```
  전달 후 PC의 파일은 지운다
- 서버 상태는 `sudo wg show`로 본다 (키를 `(hidden)`으로 가림). `wg0.conf`·`clients/*.conf`를 `cat`한 내용은 캡처·채팅·단체방에 붙이지 않는다

### 테스트 피어 (저장소에 커밋하지 않고 임시로)
`-e`로 목록 전체를 넘기면 `vpn.yml`의 `peers` 대신 쓰인다. **기존 사람을 빠뜨리면 그 사람이 삭제되므로** 반드시 `--check`로 먼저 확인한다 ("목록에서 빠진 사람" 단계가 모두 skipping이어야 함).
```bash
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml --check -e '{"peers":[{"name":"sangseok","ip":"10.99.0.2"},{"name":"vtest","ip":"10.99.0.250"}]}'
```
확인 후 `--check`를 빼고 적용. 테스트가 끝나면 `-e` 없이 실행하면 vtest가 삭제된다 (V6). 삭제 실행은 vtest가 아닌 터널로 접속한 상태에서 한다.

> `--check`도 **키 파일은 실제로 만든다** (`check_mode: false`, 미리보기에서 설정 파일 diff를 보여 주기 위해). 적용하지 않으면 키 파일만 남고, 다음 정상 실행 때 "목록에서 빠진 사람" 단계가 지운다.

## 주의
- `/etc/wireguard/wg0.conf`를 손으로 고치지 않는다. 다음 실행 때 플레이북 내용으로 덮어쓴다
- 보안 그룹, FIP, DuckDNS는 플레이북이 관리하지 않는다 (콘솔 작업, 루트 README "사전 준비" 참고)
- VPN 경유 SSH로 접속한 상태에서 실행해도 된다. 만약 VPN이 끊기면 sg-vpn에 임시로 `TCP 22, 내 공인 IP/32`를 추가해 FIP로 접속한다

## 키 교체 (키가 노출됐을 때)
서버 키가 바뀌면 **모든 개발자 설정 파일을 다시 보내야** 한다. VPN을 거쳐 접속한 상태에서 하면 교체 순간 접속이 끊기므로, sg-vpn에 임시 규칙(`TCP 22, 관리자 공인 IP/32`)을 넣고 **FIP로 SSH 접속**해서 진행한다.
```bash
sudo rm -f /etc/wireguard/server.key /etc/wireguard/server.pub      # 서버 키 교체 시
sudo rm -rf /etc/wireguard/peers/<이름> /etc/wireguard/clients/<이름>.conf   # 개발자 키 교체 시
sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml
sudo systemctl restart wg-quick@wg0                                  # 서버 키를 바꿨다면
```
새 `clients/<이름>.conf`를 1:1로 전달하고, 임시 SSH 규칙을 삭제한다.
- VPN 서버가 두 대일 때(12-22): 서버 키를 바꿨다면 이어서 server-dns에서 `ansible/vpn-ha.yml`을 실행하고, 예비 서버(server-vpn-b)에서도 `sudo systemctl restart wg-quick@wg0`을 한다. 두 서버의 키가 다르면 전환됐을 때 아무도 붙지 못한다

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

`dns.yml`은 server-dns에서 실행한다. VPN 플레이북과 **인벤토리가 다르다** (`inventory-dns.ini`).

| 파일 | 역할 |
|---|---|
| `dns.yml` | BIND 설치, `named.conf`, 존 파일, 서비스 |
| `group_vars/dns.yml` | 허용 대역, 외부 전달 DNS, **이름 목록(`dns_records`)** ← 평소에 고치는 파일 |
| `templates/named.conf.j2`, `templates/zone.j2` | 설정 틀 |
| `inventory-dns.ini` | 대상 서버 (server-dns 자기 자신) |

## 처음 한 번 (server-dns에서, Bastion 경유 접속)
```bash
sudo dnf install -y ansible-core git
git clone https://github.com/Shinsangseok/aim-vpn.git ~/aim-vpn-ansible
cd ~/aim-vpn-ansible
sudo ansible-playbook -i ansible/inventory-dns.ini ansible/dns.yml --check --diff   # 미리보기
sudo ansible-playbook -i ansible/inventory-dns.ini ansible/dns.yml                  # 적용 (2회 실행 → changed=0)
```

## 이름 추가·삭제
`group_vars/dns.yml`의 `dns_records`를 고치고 실행한다. 반영은 reload라 서비스가 끊기지 않는다.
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
- 존 serial은 레코드 내용으로 계산한다 (내용이 같으면 같은 값 → 멱등). 보조 DNS가 없으므로 값이 커지지 않아도 문제없다

## 확인
```bash
dig @127.0.0.1 gitea.aim.internal +short   # server-dns에서 → 10.10.2.12
dig @127.0.0.1 naver.com +short            # 외부 이름 전달
```

## VPN 사용자에게 적용
`group_vars/vpn.yml`의 `dns_server`에 server-dns IP를 넣고 **server-vpn에서** VPN 플레이북을 실행한다. 개발자 설정 파일에 `DNS = <IP>`가 추가되므로 **모두에게 다시 전달**해야 한다.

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
| `inventory-ci.ini` | 대상 서버 (server-ci 안에서 자기 자신에게 실행) |

## 처음 한 번 (server-ci에서)
```bash
sudo dnf install -y ansible-core          # git은 이미 있음
git clone https://github.com/Shinsangseok/aim-vpn.git ~/aim-vpn-ansible
cd ~/aim-vpn-ansible
sudo ansible-playbook -i ansible/inventory-ci.ini ansible/proxy.yml --check --diff   # 미리보기: 서버 파일과 같으면 changed=0
```

## 도구 추가·수정
1. 저장소 `nginx/aim-internal.conf`에 server 블록을 추가·수정해 커밋 (`listen 10.10.2.12:80;` 필수)
2. DNS 이름이 새로 필요하면 `group_vars/dns.yml`에 한 줄 → server-dns에서 `dns.yml`
3. server-ci에서
```bash
cd ~/aim-vpn-ansible && git pull
sudo ansible-playbook -i ansible/inventory-ci.ini ansible/proxy.yml --check --diff   # 바뀔 줄 확인
sudo ansible-playbook -i ansible/inventory-ci.ini ansible/proxy.yml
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
