# 내부 DNS 장애 시 비상 메모

- **언제 보나:** VPN을 켰는데 `gitea.aim.internal` 같은 이름이 안 열릴 때
- 12-22부터 내부 DNS는 두 대다([dns-ha.md](dns-ha.md)). **한 대만 멈추면 나머지 한 대가 답하므로 급하지 않다.** 이 메모의 3장(임시 우회)은 두 대가 모두 멈췄을 때 쓴다.
- `ansible/group_vars/dns.yml`의 이름 목록이 바뀌면 3장의 hosts 줄도 같이 고친다.

| 서버 | 주소 |
|---|---|
| Primary server-dns | 10.10.2.16 |
| Secondary server-dns-b | 10.10.2.81 |

---

## 1. 무엇이 멈추고 무엇이 계속되나

| 누가 | 한 대만 멈춤 | 두 대 모두 멈춤 |
|---|---|---|
| VPN 팀원 (두 DNS를 등록한 PC) | 계속됨 | **모든** 이름 조회 중단 (`*.aim.internal`, naver.com 같은 인터넷 이름까지). 관리자 페이지와 `/grafana`도 안 열림 |
| VPN 팀원 (Primary만 등록한 PC) | Primary가 멈추면 중단 → 4장의 표 | 중단 |
| 파드의 `aim.internal` 조회 | 처음 몇 번 약 2초 늦고 계속됨 | CoreDNS 캐시 30초가 지난 뒤 중단. `cluster.local`은 계속됨 |
| 우리 DNS를 쓰는 서버 네 대 ([dns-client.md](dns-client.md)) | 조회마다 약 2초 늦음 | 이름 조회 중단 |
| 인터넷 사용자의 서비스 이용 | 계속됨 | 계속됨 |
| 이미 연결된 접속, **IP로 직접** 하는 SSH | 계속됨 | 계속됨 |

두 대를 모두 꺼 본 시험(12-23 22:00)에서 내부 이름 조회는 약 1분 51초 끊겼고, 팀 사이트는 계속 열렸다.

---

## 2. DNS 문제인지 확인 (내 PC, PowerShell)

```powershell
Resolve-DnsName gitea.aim.internal -Server 10.10.2.16 -DnsOnly
Resolve-DnsName gitea.aim.internal -Server 10.10.2.81 -DnsOnly
ping 10.10.2.12
```

| 10.10.2.16 | 10.10.2.81 | ping | 판단 |
|---|---|---|---|
| 성공 | 성공 | 성공 | DNS는 정상. PC의 캐시 문제면 `ipconfig /flushdns` |
| 실패 | 성공 | 성공 | **Primary만 멈춤** → 4장. 그동안 이름은 Secondary가 답한다 |
| 성공 | 실패 | 성공 | **Secondary만 멈춤** → 4장. 사용자 영향은 없지만 남은 한 대뿐이니 빨리 고친다 |
| 실패 | 실패 | 성공 | **두 대 모두 멈춤** → 3장(임시 우회), 4장 |
| 실패 | 실패 | 실패 | **VPN 문제**일 가능성 → WireGuard 앱 연결 상태, [vpn-ha.md](vpn-ha.md) 3장 |

한 대가 답하는데도 내 PC에서만 이름이 안 열리면, WireGuard 앱의 `DNS 서버`에 두 주소가 모두 있는지 본다([onboarding.md](onboarding.md)).

---

## 3. 임시 우회: hosts 파일 (두 대 모두 멈췄을 때만)

**Windows:** 메모장을 **관리자 권한으로 실행** → `C:\Windows\System32\drivers\etc\hosts` 열기 → 맨 아래에 붙여 넣기 → 저장

```
# ---- AIM 임시 (내부 DNS 복구 후 이 블록 삭제) ----
10.10.2.12  gitea.aim.internal jenkins.aim.internal zot.aim.internal sonar.aim.internal grafana.aim.internal argocd.aim.internal mlflow.aim.internal
10.10.2.60  demo.aim.internal
10.10.1.77  vpn.aim.internal
10.10.1.200 aimw.duckdns.org
# ---- AIM 임시 끝 ----
```

적용 확인: `ipconfig /flushdns` 뒤 `ping gitea.aim.internal`이 `10.10.2.12`로 답하면 된다. Mac과 Linux는 `sudo nano /etc/hosts`로 같은 줄을 넣는다.

| 주의 | 이유 |
|---|---|
| `aimw.duckdns.org` 줄은 **VPN을 켰을 때만** 맞음 | VPN을 끈 상태에서 이 줄이 남아 있으면 공개 사이트에 접속이 안 됨 |
| DNS가 복구되면 **블록 전체를 지우고** `ipconfig /flushdns` | 남겨 두면 나중에 서버 주소가 바뀌었을 때 원인 모를 접속 실패가 생김 |
| 인터넷 이름(naver.com, NHN 콘솔)은 hosts로 해결하지 않음 | **VPN을 잠깐 끄면** PC 원래 DNS로 인터넷이 됨 |

---

## 4. 서버 확인 (관리자)

1. **NHN 콘솔**에서 멈춘 서버(server-dns 또는 server-dns-b)가 켜져 있는지 확인한다. 콘솔이 이름 조회 때문에 안 열리면 **VPN을 끄고** 접속한다.
2. 그 서버에 SSH로 들어간다. IP로 접속하므로 DNS가 없어도 된다(방법은 [todo.md](todo.md) "운영 메모").
3. 순서대로 확인한다. 두 서버에서 같은 명령을 쓴다.

```bash
# (server-dns만) 시연용 차단이 남아 있으면 풀기
sudo nft flush set inet dnsguard outage
# 상태, 설정, 최근 기록, 직접 조회
sudo systemctl status named --no-pager | head -15
sudo named-checkconf && echo 설정정상
sudo journalctl -u named -n 50 --no-pager
dig @127.0.0.1 gitea.aim.internal +short
```

| 결과 | 조치 |
|---|---|
| `named`가 멈춰 있음, 설정 정상 | `sudo systemctl restart named` 후 `dig` 다시 |
| 설정 오류 | 최근 커밋 확인 → 고친 뒤 `dns.yml` 다시 실행 ([ansible/README.md](../ansible/README.md)) |
| `dig`는 되는데 PC에서 안 됨 | 보안 그룹 sg-dns의 53번 규칙, server-vpn 확인. server-dns라면 위 차단 풀기도 확인 |
| Primary가 멈췄고 PC가 Primary만 등록되어 있음 | WireGuard 설정의 `DNS =` 줄에 `10.10.2.81` 추가 ([onboarding.md](onboarding.md)) |
| VM 자체가 망가짐 | 5장 |

**한 번에 한 대만 끄거나 다시 시작한다.** 돌아온 서버가 답하는 것을 확인한 다음에 다른 서버를 만진다.

---

## 5. 다시 세우기 (VM이 망가졌을 때)

나머지 한 대가 답하고 있으면 서두르지 않아도 된다. `dns.yml`이 서버 주소를 자동으로 잡으므로 새 VM에서 실행하면 같은 DNS가 된다.

### Secondary(server-dns-b)가 망가진 경우

1. App-private 서브넷, kr-pub-b에 Rocky Linux VM을 만들고 sg-dns를 붙인다. **같은 사설 IP(10.10.2.81)로** 만든다.
2. Ansible 열쇠를 등록한다([ansible-keys.md](ansible-keys.md)의 새 서버 절차).
3. server-dns에서 `dns.yml`을 `--limit` 없이 실행한다.

### Primary(server-dns)가 망가진 경우

server-dns는 **Ansible 제어 노드와 대시보드 반영도 맡고 있어** 함께 복구해야 한다.

1. App-private 서브넷, kr-pub-a에 VM을 만들고 sg-dns를 붙인다. **같은 사설 IP(10.10.2.16)로** 만든다.
2. 저장소 받기: 비공개라 Deploy key가 필요하다([deploy-key.md](deploy-key.md)).
3. 제어 노드 열쇠 `~/.ssh/aim-ansible`을 새로 만들고 각 서버에 등록한다([ansible-keys.md](ansible-keys.md)).
4. `dns.yml`을 실행한다([ansible/README.md](../ansible/README.md)).
5. 관제의 명령을 받는 처리기를 다시 넣는다: `monitor.yml`
6. 대시보드 자동 반영을 다시 설치한다([dashboard-sync.md](dashboard-sync.md) "다시 설치").

NHN 콘솔에서 사설 IP를 지정해 VM을 만들 수 있는지는 해 보지 않았다 [확인 필요]. 마지막에 2장의 확인을 다시 한다.

### IP가 바뀌면 고칠 곳

| 곳 | Primary | Secondary | 담당 |
|---|---|---|---|
| `ansible/group_vars/dns.yml`의 `dns_servers`, `ansible/inventory-all.ini` | ✔ | ✔ | 인프라 |
| `ansible/group_vars/vpn.yml`의 `dns_server` → 팀원 WireGuard의 `DNS =` 줄 | ✔ | ✔ | VPN 관리자, 팀원 각자 |
| CoreDNS `aim.internal` 전달 주소 ([k8s-coredns.md](k8s-coredns.md)) | ✔ | ✔ | 쿠버네티스 담당 |
| 서버들의 이름 조회 설정 → `dns-client.yml` 다시 실행 ([dns-client.md](dns-client.md)) | ✔ | ✔ | 인프라 |
| 관제 설정 → `monitor.yml` 다시 실행 | ✔ | ✔ | 인프라 |
| 보안 그룹의 `TCP 22 ← 10.10.2.16/32`와 sg-ci의 `TCP 3000 ← 10.10.2.16/32` ([security-groups.md](security-groups.md)) | ✔ | - | 인프라 |
| 각 서버 `authorized_keys`의 `from="10.10.2.16"` ([ansible-keys.md](ansible-keys.md)) | ✔ | - | 인프라 |
| 이 메모와 문서의 IP | ✔ | ✔ | 문서 담당 |

---

## 6. 복구 뒤

- [ ] 두 DNS가 모두 답하는지 2장의 명령으로 확인
- [ ] hosts 블록을 넣은 사람이 있으면 삭제 + `ipconfig /flushdns` 안내
- [ ] 원인, 걸린 시간, 한 일을 [todo.md](todo.md)에 기록
