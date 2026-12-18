# 내부 DNS(server-dns) 장애 시 비상 메모

- 작성: 2026-12-18 · 기준: `ansible/group_vars/dns.yml` (커밋 17d200a)
- **언제 보나:** VPN을 켰는데 `gitea.aim.internal` 같은 이름이 안 열릴 때
- IP는 NHN 콘솔 인스턴스 목록에도 있습니다. 이 메모의 목적은 **바로 붙여 넣을 수 있는 hosts 줄**과 **확인 순서**입니다.
- `dns.yml`의 이름 목록이 바뀌면 3번의 hosts 줄도 같이 고칩니다.

---

## 1. 무엇이 멈추고 무엇이 계속되나

| 멈춤 | 계속됨 |
|---|---|
| VPN 사용자의 **모든** 이름 조회 (`*.aim.internal`, naver.com 같은 인터넷 이름까지) | 인터넷 사용자의 서비스 이용 (DuckDNS → server-lb) |
| VPN 사용자의 관리자 페이지 (`aimw.duckdns.org/admin`, `/grafana`) | 이미 연결된 접속, **IP로 직접** 하는 SSH |
| 파드의 `aim.internal` 조회 (CoreDNS 캐시 30초가 지난 뒤) | 쿠버네티스 안 서비스 이름(`cluster.local`) |

---

## 2. DNS 문제인지 확인 (내 PC, PowerShell)

`PS C:\...>` 프롬프트에서:

```powershell
Resolve-DnsName gitea.aim.internal -Server 10.10.2.16 -DnsOnly
```

```powershell
ping 10.10.2.12
```

| 이름 조회 | ping 10.10.2.12 | 판단 |
|---|---|---|
| 실패 | 성공 | **DNS 문제** → 3번(임시 우회), 4번(서버 확인) |
| 실패 | 실패 | **VPN 문제**일 가능성 → WireGuard 앱 연결 상태, server-vpn 확인 (`docs/onboarding.md`) |
| 성공 | 성공 | DNS는 정상. PC의 캐시 문제면 `ipconfig /flushdns` |

---

## 3. 임시 우회: hosts 파일 (DNS 복구 전까지만)

**Windows:** 메모장을 **관리자 권한으로 실행** → `C:\Windows\System32\drivers\etc\hosts` 열기 → 맨 아래에 붙여 넣기 → 저장

```
# ---- AIM 임시 (server-dns 복구 후 이 블록 삭제) ----
10.10.2.12  gitea.aim.internal jenkins.aim.internal zot.aim.internal sonar.aim.internal grafana.aim.internal argocd.aim.internal
10.10.1.77  vpn.aim.internal
10.10.1.52  aimw.duckdns.org
# ---- AIM 임시 끝 ----
```

적용 확인 (`PS C:\...>`):

```powershell
ipconfig /flushdns
```

```powershell
ping gitea.aim.internal
```

`10.10.2.12`로 답하면 적용된 것입니다.

**Mac·Linux:** `sudo nano /etc/hosts`로 같은 줄을 넣습니다.

**꼭 지킬 것**

| 주의 | 이유 |
|---|---|
| `aimw.duckdns.org` 줄은 **VPN을 켰을 때만** 맞음 | VPN을 끈 상태에서 이 줄이 남아 있으면 공개 사이트에 접속이 안 됨 |
| DNS가 복구되면 **블록 전체를 지우고** `ipconfig /flushdns` | 남겨 두면 나중에 서버 주소가 바뀌었을 때 원인 모를 접속 실패가 생김 |
| 인터넷 이름(naver.com, NHN 콘솔)은 hosts로 해결하지 않음 | **VPN을 잠깐 끄면** PC 원래 DNS로 인터넷이 됨 |

---

## 4. 서버 확인 (관리자)

1. **NHN 콘솔**에서 server-dns 인스턴스가 켜져 있는지 확인합니다. 콘솔은 인터넷 사이트라 이름 조회가 안 되면 **VPN을 끄고** 접속합니다.
2. server-dns에 SSH (Bastion 경유, IP로 접속하므로 DNS 없이 됨. 방법은 `docs/todo.md` "운영 메모").
3. `[rocky@server-dns ~]$` 프롬프트에서:

```bash
sudo systemctl status named --no-pager
```

```bash
sudo named-checkconf && echo 설정정상
```

```bash
sudo journalctl -u named -n 50 --no-pager
```

```bash
dig @127.0.0.1 gitea.aim.internal +short
```

| 결과 | 조치 |
|---|---|
| `named`가 멈춰 있음, 설정 정상 | `sudo systemctl restart named` 후 `dig` 다시 |
| 설정 오류 | 최근 커밋 확인 → 고친 뒤 `dns.yml` 다시 실행 (`ansible/README.md`) |
| `dig`는 되는데 PC에서 안 됨 | 보안 그룹 sg-dns의 53번 규칙, server-vpn 확인 |
| VM 자체가 망가짐 | 5번 |

---

## 5. 다시 세우기 (VM이 망가졌을 때)

`dns.yml`이 서버 주소를 자동으로 잡으므로 **새 VM에서 실행하면 같은 DNS가 됩니다** (README "server-dns는 키가 없으므로…").

1. 같은 서브넷(App-private)에 Rocky Linux VM을 만들고 sg-dns를 붙입니다. **가능하면 같은 사설 IP(10.10.2.16)로** 만듭니다 [확인 필요: NHN 콘솔에서 IP 지정 가능 여부].
2. 저장소 받기: 저장소가 비공개라 **Deploy key가 필요**합니다 (`docs/deploy-key.md`).
3. `dns.yml` 실행 (`ansible/README.md`의 server-dns 명령).
4. 확인: `dig @127.0.0.1 gitea.aim.internal +short` → `10.10.2.12`, PC에서 2번 다시.

**server-dns는 Ansible 제어 노드도 겸합니다.** VM을 새로 만들면 아래도 같이 복구해야 합니다.

| 함께 복구할 것 | 문서 |
|---|---|
| 제어 노드 키 `~/.ssh/aim-ansible` 새로 만들고 각 서버 `authorized_keys`에 등록 (`from=` 제한 포함) | `docs/ansible-keys.md` |
| 그동안 급한 설정 배포는 server-ci의 비상용 Ansible(로컬 실행) | `docs/todo.md` "Ansible 제어 노드 전환" |

**IP가 바뀌면 고칠 곳**

| 곳 | 담당 |
|---|---|
| `ansible/group_vars/vpn.yml`의 `dns_server` → 팀원 WireGuard 설정의 `DNS =` 줄 다시 배포 | VPN 관리자 |
| CoreDNS `aim.internal` 전달 주소 | **쿠버네티스 담당** (`docs/k8s-coredns.md`) |
| 보안 그룹 `TCP 22 ← 10.10.2.16/32` (sg-ci, sg-vpn, sg-lb) | `docs/security-groups.md` |
| 각 서버 `authorized_keys`의 `from="10.10.2.16"` | `docs/ansible-keys.md` |
| 이 메모와 문서의 IP | 문서 담당 |

---

## 6. 복구 뒤

- [ ] 팀원에게 hosts 블록 삭제 + `ipconfig /flushdns` 안내
- [ ] 원인, 걸린 시간, 한 일을 `docs/validation.md` 또는 `docs/todo.md`에 기록
- [ ] 다시 세우는 데 걸린 시간은 이중화 판단 근거로 남김 (`docs/dns-security/summary.md` 10-3, 11장)
