# aim-ops

AIM(CNC WearPoint) 서비스의 **인프라 운영 저장소**입니다. VPN, 내부 DNS, 공개 입구, 내부 도구 주소, DNS 관제를 Ansible 코드와 문서로 관리합니다.

| 찾는 것 | 있는 곳 |
|---|---|
| 서비스 코드 (화면, 백엔드) | Gitea `vanilla-3tier-arch` |
| 쿠버네티스 배포 설정 | Gitea `aim-deploy` |
| 서버 설정, 네트워크, 운영 문서 | **이 저장소** |

> 용어: **Primary**는 평소에 일하는 서버, **Secondary**는 대신 받을 서버입니다. 예전 기록과 코드 주석의 "주", "예비"와 같은 말입니다.

## 1. 지금 구성

```mermaid
flowchart LR
  user[인터넷 사용자] --> lbvip
  pc[VPN 팀원 PC] --> vpnvip

  subgraph lb[공개 입구]
    lbvip([대표 주소 10.10.1.200]) --> lb1[server-lb]
    lbvip -.-> lb2[server-lb-b]
  end

  subgraph vpn[VPN]
    vpnvip([대표 주소 10.10.1.201]) --> v1[server-vpn]
    vpnvip -.-> v2[server-vpn-b]
  end

  subgraph dns[내부 DNS]
    d1[server-dns]
    d2[server-dns-b]
  end

  lb1 --> k8s[쿠버네티스 · 서비스]
  v1 -->|이름 조회| d1
  v1 -.->|답이 없을 때| d2
  v1 -->|관리자 페이지| lbvip
  v1 --> ci[server-ci · 개발 도구]
  k8s -->|aim.internal 조회| d1
  k8s -.->|답이 없을 때| d2
  mon[server-monitor · DNS 관제] -->|약 2초마다 확인| dns
```

실선은 평소 길, 점선은 Primary가 멈췄을 때의 길입니다.

| 서버 | 사설 주소 | 역할 |
|---|---|---|
| server-lb / server-lb-b | 10.10.1.52 / 10.10.1.105 | 공개 입구 (Nginx). `https://aimw.duckdns.org` |
| server-vpn / server-vpn-b | 10.10.1.77 / 10.10.1.101 | VPN (WireGuard, UDP 51820) |
| server-dns / server-dns-b | 10.10.2.16 / 10.10.2.81 | 내부 DNS (BIND). server-dns는 Ansible 제어 노드도 겸함 |
| server-monitor | 10.10.2.60 | DNS 관제 |
| server-ci | 10.10.2.12 | Gitea, Jenkins, Zot, SonarQube, 내부 도구 입구(Nginx) |

## 2. 이중화 현황

| 대상 | 넘어가는 방식 | 운영에서 확인한 결과 | 문서 |
|---|---|---|---|
| 공개 입구 (12-21) | 두 서버가 대표 주소 `10.10.1.200`을 주고받음 | 대표 주소 이동 약 1초, HTTPS 정상 응답까지 약 4초 | [lb-ha.md](docs/lb-ha.md) |
| 내부 DNS (12-21~22) | 묻는 쪽이 주소 두 개를 알고, 답이 없으면 **스스로** Secondary에 물음 | Primary를 15초 멈춘 시험에서 조회 실패 0초 (약 2초 간격으로 측정) | [dns-ha.md](docs/dns-ha.md) |
| VPN (12-22) | 두 서버가 대표 주소 `10.10.1.201`을 주고받음 | 대표 주소 이동 1초, PC는 15초 뒤 스스로 다시 연결 | [vpn-ha.md](docs/vpn-ha.md) |

### DNS 장애 시나리오 시연

Primary DNS가 응답하지 않을 때 Secondary DNS가 이어받는 모습입니다. 화면과 발표 방법은 [ha-demo.md](docs/dns-security/ha-demo.md)에 있습니다. 12-24 새벽에 녹화한 것이라 버튼 이름(장애 생성 → 지금은 장애 발생) 등 일부 문구가 지금 화면과 다릅니다.

![DNS 장애 시나리오 시연](docs/dns-security/images/dns-demo.gif)

### 남은 한계

**아직 한 대인 것:** server-ci, server-monitor, Keycloak, Envoy Pod(12-19 확인 기준).

**VPN Secondary의 한계:** VPN Secondary가 일하는 동안에는 관리자 페이지가 열리지 않습니다. 공개 입구가 VPN Primary의 주소(`10.10.1.77`)만 허용하기 때문입니다([vpn-ha.md](docs/vpn-ha.md) 6장).

## 3. 자주 하는 일

server-dns의 `~/aim-vpn-ansible`에서 **sudo 없이** 실행합니다. 먼저 `--check --diff`를 붙여 바뀔 내용을 보고, 맞으면 빼고 실행합니다.

```bash
cd ~/aim-vpn-ansible && git pull --ff-only
ansible-playbook -i ansible/inventory-all.ini ansible/<플레이북>.yml --check --diff
```

| 하려는 일 | 고칠 파일 | 실행할 플레이북 |
|---|---|---|
| 내부 이름 추가·삭제 | `ansible/group_vars/dns.yml` | `dns.yml` (**`--limit` 없이.** 두 DNS에 함께 들어감) |
| VPN 팀원 추가·삭제 | `ansible/group_vars/vpn.yml` | `site.yml` → **이어서 `vpn-ha.yml`** (빼먹으면 Secondary에 반영되지 않음) |
| 내부 도구 주소 추가 | `nginx/aim-internal.conf` | `proxy.yml` |
| 관리자 경로 제한 변경 | `server-lb/aim-admin-guard.conf` | `lb.yml` (두 대 모두) |
| VPN 이중화 상태 확인 | - | `vpn-ha.yml --tags verify` |
| 관제 다시 배포 | `poc/dns-guard/control/` | `monitor.yml` (**그냥 실행하면 [장애 발생] 시연 기능이 꺼집니다.** 켜 두려면 `-e outage_demo=true`) |

자세한 사용법은 [ansible/README.md](ansible/README.md)에 있습니다. 보안 그룹, 플로팅 IP, DuckDNS는 Ansible이 아니라 콘솔에서 바꾸고 [security-groups.md](docs/security-groups.md)에 적습니다.

## 4. 문서 안내

### 처음 보는 사람

| 문서 | 내용 |
|---|---|
| [onboarding.md](docs/onboarding.md) | VPN 설치와 내부 도구 접속 (팀원용) |
| [network-flow.md](docs/network-flow.md) | 요청이 어디를 거쳐 가는지 (인터넷, VPN, 쿠버네티스) |
| [network-faq.md](docs/network-faq.md) | 왜 이렇게 만들었는지 (질문과 답) |

### 장애가 났을 때

| 상황 | 문서 |
|---|---|
| 이름이 안 열림 (`gitea.aim.internal` 등) | [dns-down.md](docs/dns-down.md) |
| VPN이 안 붙음 | [onboarding.md](docs/onboarding.md)의 "안 될 때", [vpn-ha.md](docs/vpn-ha.md) 3장 |
| 사이트가 안 열림 | [lb-ha.md](docs/lb-ha.md), [network-flow.md](docs/network-flow.md) 7장 |

### 분야별

| 분야 | 문서 |
|---|---|
| 이중화 | [lb-ha.md](docs/lb-ha.md) · [vpn-ha.md](docs/vpn-ha.md) · [dns-ha.md](docs/dns-ha.md) |
| DNS | [k8s-coredns.md](docs/k8s-coredns.md) (파드) · [dns-client.md](docs/dns-client.md) (서버) |
| DNS 시연과 관제 | [ha-demo.md](docs/dns-security/ha-demo.md) (화면, 발표, 시험 결과) · [dns-security/](docs/dns-security/README.md) (설계 기록) · [dns-guard](poc/dns-guard/README.md) (관제 프로그램) |
| 관리자 페이지 | [admin-access.md](docs/admin-access.md) · [activity-log-flow.md](docs/activity-log-flow.md) · [data-retention.md](docs/data-retention.md) · [signup-mail.md](docs/signup-mail.md) |
| 로그인 (Keycloak) | [keycloak.md](docs/keycloak.md) (주소) · [keycloak-ops.md](docs/keycloak-ops.md) (운영) · [keycloak-db.md](docs/keycloak-db.md) (DB) |
| 내부 도구 | [internal-proxy.md](docs/internal-proxy.md) · [server-ci-binding.md](docs/server-ci-binding.md) · [mlflow-internal.md](docs/mlflow-internal.md) · [grafana-embed.md](docs/grafana-embed.md) · [dashboard-sync.md](docs/dashboard-sync.md) |
| 접속과 권한 | [security-groups.md](docs/security-groups.md) · [ansible-keys.md](docs/ansible-keys.md) · [deploy-key.md](docs/deploy-key.md) · [db-readonly.md](docs/db-readonly.md) |
| 기록 | [todo.md](docs/todo.md) · [validation.md](docs/validation.md) · 작업 기록 [12-19](docs/worklog-1219.md) [12-20](docs/worklog-1220.md) [12-21](docs/worklog-1221.md) [12-22](docs/worklog-1222.md) [12-23](docs/worklog-1223.md) |

작업 기록, `validation.md`, `dns-security/`의 설계 기록은 **그날의 기록**이라 나중에 바뀐 내용을 반영하지 않습니다. 지금 상태는 위의 분야별 문서를 봅니다.

## 5. 폴더

| 폴더 | 내용 |
|---|---|
| `ansible/` | 플레이북, 변수, 설정 틀 |
| `nginx/`, `server-lb/` | server-ci와 공개 입구의 Nginx 설정 원본 |
| `k8s/` | 이 저장소에서 넣은 쿠버네티스 리소스 |
| `poc/dns-guard/` | DNS 관제 프로그램 |
| `scripts/` | Ansible 이전에 쓰던 WireGuard 셸 스크립트 |
| `docs/` | 문서 |

## 6. 지킬 것

- 비밀번호, 개인 키, WireGuard 설정 파일은 올리지 않습니다. `.gitignore`가 `*.conf`, `*.key`, `*.pub`를 막습니다. Nginx 설정처럼 꼭 필요한 `.conf`만 `git add -f`로 넣습니다.
- 서버에서 설정 파일을 직접 고치지 않습니다. 다음 실행 때 저장소 내용으로 덮어써집니다.
- 구성을 바꾸면 해당 문서도 같은 커밋에서 고칩니다. 같은 내용을 두 문서에 적지 않고 링크로 잇습니다.
