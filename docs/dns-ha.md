# 내부 DNS 이중화 (server-dns + server-dns-b)

> **상태: 적용 완료.** 12-21에 두 번째 서버를 세웠고, 12-22에 팀원 PC, 파드, 우리가 맡은 서버 네 대가 두 DNS를 모두 쓰게 했다.
> 이 문서는 **지금 구성과 운영 방법**이다. 시연 화면과 회차별 시험 결과는 [dns-security/ha-demo.md](dns-security/ha-demo.md), 두 대가 모두 멈췄을 때는 [dns-down.md](dns-down.md)를 본다.

## 1. 무엇이 바뀌었나

| | 이전 | 지금 |
|---|---|---|
| 내부 DNS | 한 대 (server-dns) | 두 대 (Primary server-dns, Secondary server-dns-b) |
| 한 대가 멈추면 | VPN 사용자의 모든 이름 조회와 파드의 내부 이름 조회가 끊김 | 나머지 한 대가 답한다. 사람이 할 일은 없다 |
| 두 대가 모두 멈추면 | - | 내부 이름 조회가 끊긴다. 인터넷 사용자의 서비스는 계속된다 |

## 2. 구성

| | Primary | Secondary |
|---|---|---|
| 서버 | server-dns | server-dns-b |
| 주소 | 10.10.2.16 | 10.10.2.81 |
| 가용 영역 | kr-pub-a | kr-pub-b |
| 서브넷, 보안 그룹 | App-private, `sg-dns` | 같음 |
| 프로그램, 설정 | BIND, `ansible/dns.yml` | 같은 코드로 설정 |
| 다른 일 | Ansible 제어 노드, 대시보드 파일 반영 | 없음 |

- 두 서버는 이름 목록을 **서로 복사하지 않는다.** 같은 목록(`ansible/group_vars/dns.yml`)을 Ansible에서 각자 받는다.
- 목록이 같은지는 번호(serial)로 비교한다. 번호는 목록 내용으로 계산하므로 같으면 목록도 같다. `dns.yml`이 끝날 때 자동으로 비교하고, 다르면 멈춘다.

### 공개 입구, VPN과 다른 점

공개 입구와 VPN은 **서버끼리 대표 주소를 주고받는다.** DNS에는 대표 주소가 없다. 묻는 쪽에 주소를 두 개 등록해 두면, 첫 번째가 답하지 않을 때 **묻는 쪽이 스스로** 두 번째에 묻는다. 그래서 서버를 한 대 더 세우는 것만으로는 부족하고, 묻는 곳마다 두 주소를 넣어야 한다.

## 3. 누가 두 주소를 알고 있나

| 묻는 곳 | 묻는 이름 | 설정한 곳 | Primary가 답하지 않을 때 | 상태 |
|---|---|---|---|---|
| VPN 팀원 PC | 모든 이름 | WireGuard 설정의 `DNS = 10.10.2.16, 10.10.2.81` ([onboarding.md](onboarding.md)) | Secondary가 답함. 발표자 PC에서 조회당 0.1초 이내 | 적용 (12-22) |
| 파드 | `aim.internal`만 | CoreDNS의 `forward` ([k8s-coredns.md](k8s-coredns.md)) | 처음 몇 번은 조회마다 약 2초, 그 뒤 2~3밀리초 | 적용 (12-22) |
| server-monitor, server-vpn, server-dns-b, server-dns | 모든 이름 | `/etc/resolv.conf` ([dns-client.md](dns-client.md)) | 조회마다 약 2초 늦음 | 적용 (12-22) |
| server-vpn-b | 묻지 않음 (클라우드 기본 DNS) | - | 영향 없음 | 남은 일 |
| server-ci, 쿠버네티스 노드, server-lb 두 대 | 묻지 않음 (클라우드 기본 DNS) | - | 영향 없음 | 담당자 합의 뒤 |
| 인터넷 사용자 | 묻지 않음 (공개 DNS) | - | 영향 없음 | 해당 없음 |

## 4. 시험 결과 (운영)

| 시험 | 결과 |
|---|---|
| Primary가 답하지 않게 함 (30초 3번, 15초로 줄인 뒤 여러 번. 12-22~23) | 두 DNS를 쓰는 곳의 조회 실패 **0초**. Primary만 쓰는 곳은 멈춘 시간만큼 실패 |
| Primary 서버의 전원을 끔 (12-22) | Secondary가 답하고 PC 조회도 성공 |
| Secondary 서버의 전원을 끔 (12-23) | Primary가 계속 답함 |
| 두 서버를 모두 끔 (12-23 22:00) | 약 1분 51초 동안 내부 이름 조회 중단. 팀 사이트는 계속 열림 |

실패 시간은 관제가 약 2초 간격으로 물어서 잰 값이다. **그보다 짧은 끊김은 잡지 못할 수 있다.** 회차별 시각과 값은 [dns-security/ha-demo.md](dns-security/ha-demo.md) 7장에 있다.

## 5. 운영 방법

### 이름을 추가하거나 지울 때

`ansible/group_vars/dns.yml`의 `dns_records`를 고친 뒤 server-dns에서 실행한다. **`--limit`을 붙이지 않는다.** 한 대에만 넣으면 두 목록이 달라진다.

```bash
cd ~/aim-vpn-ansible && git pull --ff-only
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml --check --diff
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml
```

### 두 대가 정상인지 볼 때

VPN을 켠 PC의 PowerShell에서 실행한다. 둘 다 `10.10.2.12`가 나오면 정상이다.

```powershell
Resolve-DnsName gitea.aim.internal -Server 10.10.2.16 -DnsOnly
Resolve-DnsName gitea.aim.internal -Server 10.10.2.81 -DnsOnly
```

목록 번호가 같은지는 server-dns에서 본다. 두 줄의 세 번째 값이 같아야 한다.

```bash
dig +short @10.10.2.16 aim.internal SOA; dig +short @10.10.2.81 aim.internal SOA
```

### 서버를 점검할 때

한 번에 한 대만 끈다. 끈 서버가 돌아와 답하는 것을 확인한 다음에 다른 서버를 끈다. server-dns를 끄면 그동안 Ansible 실행과 대시보드 자동 반영도 멈춘다.

## 6. 왜 이렇게 했나

| 결정 | 이유 |
|---|---|
| 12-21 낮에는 미루고 공개 입구를 먼저 함 | 내부 DNS가 멈춰도 서비스 사용자는 영향이 없다. 공개 입구가 멈추면 전원이 접속하지 못한다 |
| 같은 날 밤에 시작함 | 장애 대응을 판단하는 동안에도 조회가 이어져야 했다. 또 파드는 VPN을 거치지 않으므로, VPN이 한 대이던 때에도 효과가 있었다 |
| server-vpn 안에 두지 않고 새 서버를 만듦 | 팀 전원이 거치고 인터넷에 열린 서버에 일을 더 얹지 않으려고 |
| 다른 가용 영역에 둠 | 한 영역에 문제가 생겨도 두 대가 함께 멈추지 않게 |
| 서로 복사하지 않고 Ansible로 각자 넣음 | 이미 쓰던 코드에 서버 한 줄만 더하면 된다. 대신 두 대에 함께 실행해야 한다 |
| 파드는 "순서대로"(`policy sequential`) | 주소만 두 개 적으면 CoreDNS가 평소에도 질문의 절반을 Secondary로 보낸다 |

자세한 검토 과정은 [dns-security/plan-ha.md](dns-security/plan-ha.md) 2-4, 8-4에 있다.

## 7. 남은 일

| 할 일 | 메모 |
|---|---|
| server-vpn-b의 이름 조회를 우리 DNS로 연결 | `ansible/inventory-all.ini`의 `[dnsclient]`에 추가 |
| server-ci, 쿠버네티스 노드, server-lb 연결 | 담당자 합의 뒤. server-lb는 `sg-dns`에 53번 허용도 필요 |
| Secondary의 통계(TCP 8053)를 관제가 읽지 못하는 문제 | 12-22 23:23 기준 `Connection refused`. 이름 조회는 정상. 원인 미확인 |
| 장애 알림, DNS 프로그램 자동 재시작 | 지금은 없다. 관제 화면으로 확인한다 |

## 8. 예상 질문

| 질문 | 답 |
|---|---|
| 전환은 누가 하나요? | "사용자 PC와 쿠버네티스에 두 DNS가 모두 등록되어 있습니다. Primary가 답하지 않으면 스스로 Secondary에 묻습니다. 관제는 지켜보고 보여 주는 역할입니다." |
| 두 DNS의 이름 목록이 달라지면요? | "같은 설정 코드로 두 서버에 함께 넣고, 끝날 때 목록 번호를 자동으로 비교합니다. 다르면 실행이 멈춥니다." |
| DNS가 멈추면 서비스도 멈추나요? | "인터넷 사용자는 공개 DNS를 쓰기 때문에 영향이 없습니다. 영향을 받는 것은 VPN으로 접속하는 팀원과, 내부 이름을 쓰는 파드입니다." |
| 두 대가 모두 멈추면요? | "내부 이름 조회가 중단됩니다. 그럴 가능성을 줄이려고 두 서버를 서로 다른 가용 영역에 두었습니다." |

시연 화면에 관한 질문은 [dns-security/ha-demo.md](dns-security/ha-demo.md) 6장에 있다.
