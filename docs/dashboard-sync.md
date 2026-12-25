# 통합 대시보드: 원리와 자동 반영

Gitea `sangseok/aim-dashboard` 저장소의 화면 파일을 서버에 자동으로 올리고, 관제 서버의 실제 DNS 상태와 연결한 대시보드다. (2026-12-22 추가. 손으로 넣은 것이며 아직 플레이북으로 관리하지 않는다)

> **지금 상태:** 내부판 `http://demo.aim.internal/`(VPN 전용)만 실제 상태와 연결되어 있다. 공개판 `https://aimdemo.duckdns.org/`는 12-23에 관제와 끊어서 **화면만 열리고 시뮬레이션으로 움직인다.** 로그인 없이 누구나 운영 DNS를 멈출 수 있는 상태였기 때문이다.
> 발표와 시연은 팀 사이트의 `https://aimw.duckdns.org/dns`에서 한다([dns-security/ha-demo.md](dns-security/ha-demo.md)).
> 원리를 적은 `dashboard-how-it-works.md`를 이 문서에 합쳤다 (12-25).

## 1. 한눈에 보기

```mermaid
flowchart LR
  team[팀원] -->|커밋| gitea[Gitea aim-dashboard]
  gitea -->|30초마다 읽음| dns[server-dns 타이머]
  dns -->|파일 복사| lb[server-lb 두 대]
  dns -->|파일 복사| mon[관제 서버]
  out[바깥 사용자] -->|aimdemo.duckdns.org · 화면만| lb
  vpn[VPN 팀원] -->|demo.aim.internal| mon
  mon -->|감시 · 명령| bind[내부 DNS 두 대]
```

| 흐름 | 무엇이 움직이나 | 언제 | 맡은 것 |
|---|---|---|---|
| 1. 파일 반영 | 화면 파일 (구성도, 탭, 시나리오) | 저장소가 바뀌었을 때, 30초 안에 | server-dns의 타이머 |
| 2. 화면 열기 | 브라우저가 화면 파일을 받음 | 주소를 열 때 | server-lb(공개판), 관제 서버(내부판) |
| 3. 실제 상태와 단추 | 숫자, 노드 색, 명령 | 1초마다, 단추를 누를 때 | 관제 프로그램 (내부판만) |

| 항목 | 값 |
|---|---|
| 저장소 | Gitea `sangseok/aim-dashboard` (main) |
| 실행하는 서버 | server-dns (10.10.2.16), 30초 간격 (systemd 타이머) |
| 반영 대상 (공개판) | server-lb (10.10.1.52), server-lb-b (10.10.1.105)의 `/usr/share/nginx/html/aim-dashboard` |
| 반영 대상 (내부판) | server-monitor (10.10.2.60)의 `/opt/aim-dashboard` |
| 접속 방법 | 계정 rocky, 키 `/home/rocky/.ssh/aim-ansible` (Ansible과 같은 것) |
| 상태 보관 | server-dns의 `/home/rocky/.aim-dashboard-sync` |

## 2. 파일 반영

| 순서 | 일어나는 일 |
|---|---|
| 1 | 팀원이 저장소(main)에 커밋한다 |
| 2 | server-dns의 타이머가 30초마다 저장소 내용을 통째로 받아 지난번과 비교한다 |
| 3 | 달라졌으면 세 서버에 SSH로 접속해 파일을 풀어 놓는다. 같으면 아무것도 하지 않는다 |

- 서버가 저장소를 "들여다보는" 방식이다. 그래서 Gitea와 Jenkins에는 서버 접속 권한이 없다.
- server-dns가 맡은 까닭은, server-lb는 Gitea에 접속할 수 없게 막혀 있고 server-dns는 Ansible 제어 노드라서 이미 세 서버에 접속할 수 있기 때문이다. 새로 연 길은 server-dns → Gitea 하나뿐이다.

### 자주 쓰는 명령 (server-dns에서)

| 하려는 일 | 명령 |
|---|---|
| 최근 반영 기록 | `sudo journalctl -u aim-dashboard-sync.service --since "10 min ago" --no-pager \| grep -E "반영\|못함\|실패"` |
| 타이머 상태 | `systemctl list-timers aim-dashboard-sync.timer --no-pager` |
| 지금 바로 한 번 실행 | `/usr/local/bin/aim-dashboard-sync` |
| 멈추기 | `sudo systemctl disable --now aim-dashboard-sync.timer` |
| 다시 켜기 | `sudo systemctl enable --now aim-dashboard-sync.timer` |

기록에 아무것도 없으면 그동안 저장소가 바뀌지 않았다는 뜻이다.

### 다시 설치

server-dns의 이 저장소 폴더에서 실행한다. 원본은 `ansible/files/dashboard-sync/`에 있다.

```bash
sudo install -m 755 ansible/files/dashboard-sync/aim-dashboard-sync /usr/local/bin/
sudo install -m 644 ansible/files/dashboard-sync/aim-dashboard-sync.service ansible/files/dashboard-sync/aim-dashboard-sync.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now aim-dashboard-sync.timer
```

### 알아 둘 점

- 저장소 내용은 공개 주소에 그대로 올라간다(README.md 제외). 내부 IP, 비밀번호, 키를 저장소에 넣지 않는다.
- 저장소에서 지운 파일은 서버에서 자동으로 지워지지 않는다. 필요하면 손으로 지운다.
- `index.html`이 없는 내용은 반영하지 않는다.
- 한 서버에 반영이 실패하면 다음 실행 때 그 서버만 다시 시도한다.

## 3. 실제 상태와 단추

화면은 실제 서버가 어디 있는지 모른다. 자기가 열린 주소 아래의 `/api/state`에 물어볼 뿐이다.

| 순서 | 일어나는 일 |
|---|---|
| 1 | 화면이 열리면 같은 주소의 `/api/state`를 한 번 읽어 본다 |
| 2 | 답이 오면 "실제 연동"을 켜고 1초마다 다시 읽는다. 답이 없으면 시뮬레이션으로 둔다 |
| 3 | 받은 상태를 대시보드 형식(노드 색, 선, 지표, 단계, 문구, 눌리는 단추)으로 바꿔 그린다 |
| 4 | 단추를 누르면 같은 주소의 `/api/<단추 이름>`으로 보낸다. 관제가 실제 조치를 하고, 다음 상태에 결과가 실려 온다 |

| | 공개판 | 내부판 |
|---|---|---|
| 주소 | https://aimdemo.duckdns.org/ | http://demo.aim.internal/ |
| 볼 수 있는 사람 | 누구나 | VPN을 켠 팀원 |
| 화면 파일을 내주는 곳 | server-lb 두 대 (Nginx) | 관제 서버 (관제 프로그램) |
| `/api/state`의 답 | 없음 (12-23부터) → **시뮬레이션** | 관제 프로그램이 직접 답함 → **시나리오 3이 실제 상태** |
| 단추 | 화면만 움직임 | **실제 명령. 로그인 없음** |
| 시나리오 1, 2, 4 | 시뮬레이션 | 시뮬레이션 (상태를 내주는 곳이 아직 없음) |

이렇게 한 까닭:

| 까닭 | 설명 |
|---|---|
| 저장소에 내부 주소가 들어가지 않는다 | 화면 파일에는 `/api/state`라는 경로만 있다 |
| 브라우저가 막지 않는다 | 브라우저는 화면이 열린 주소와 다른 주소로 보내는 요청을 기본으로 막는다 |
| 파일이 하나다 | 공개판용, 내부판용 파일을 따로 만들지 않는다 |

- **화면은 판단하지 않는다.** 숫자 읽기, 안전 검사, 복구 확인, 기록, 어떤 단추를 눌러도 되는지는 모두 관제 프로그램이 정한다. 그래서 화면을 여러 개 열어도 같은 장면을 보고, 단추가 충돌하지 않는다.
- 내부판의 단추는 운영자 이름을 묻지 않는다. 브라우저마다 `web-xxxx` 이름을 만들어 관제 기록에 남긴다. 승인 코드는 관제가 상태에 실어 주므로 화면이 알아서 채운다.
- 관제 프로그램은 `demo.…` 이름으로 불리면 통합 대시보드를, 그 밖의 이름이나 서버 주소로 불리면 예전 DNS 지도 화면을 내준다.
- 예전 관제 화면의 이름 `monitor.aim.internal`은 12-22에 지웠다. 비상시 VPN에서 서버 주소로는 열 수 있다: `http://10.10.2.60/` (지도), `/panel` (글자). 이름을 되살리려면 `group_vars/dns.yml`의 주석 줄을 되살리고 `dns.yml`을 실행한다.
- 관제 쪽 코드: `poc/dns-guard/control/web.py`의 `dash_file`, `config.py`의 `DASH_DIR`. 대시보드 쪽: 저장소의 `scenarios/scenario3.js` 맨 위 `mapState`, `act`.
- 다른 시나리오를 연동하려면 "상태를 내주는 주소"가 필요하다. Prometheus가 모아 둔 숫자를 대시보드 형식으로 바꿔 내주는 작은 중계를 하나 두면 세 시나리오가 함께 쓸 수 있다.

## 4. 무엇이 멈추면 어떻게 되나

| 멈춘 것 | 공개판 (화면만) | 내부판 | 관제(감시·기록) |
|---|---|---|---|
| server-lb 한 대 | 몇 초 끊겼다가 다른 한 대로 열림 | 영향 없음 | 영향 없음 |
| server-lb 두 대 | 안 열림 | 열림 | 영향 없음 |
| server-vpn 한 대 | 영향 없음 | 약 15초 끊긴 뒤 열림 | 영향 없음 |
| 관제 서버 | 영향 없음 | 안 열림 | 멈춤 |
| Primary DNS의 응답 (시연) | 영향 없음 | 두 DNS를 등록한 PC는 열림 | 계속 동작 |
| server-dns 서버 자체 | 이미 올라간 화면은 그대로. 새 커밋이 반영되지 않음 | 같음 | Primary가 없는 상태로 감시 |
| Gitea | 이미 올라간 화면은 그대로. 새 커밋을 할 수 없음 | 같음 | 영향 없음 |

타이머는 이름이 아니라 주소(10.10.2.12)로 Gitea에 접속하므로 DNS 시연 중에도 계속 돈다.

## 5. 추가한 것 (되돌릴 때 이 목록대로 지운다)

| 어디 | 무엇 |
|---|---|
| 보안 그룹 sg-ci | 수신 TCP 3000 ← 10.10.2.16/32 (server-dns → Gitea 웹) |
| server-dns | `/usr/local/bin/aim-dashboard-sync`, `/etc/systemd/system/aim-dashboard-sync.service`, `aim-dashboard-sync.timer` |
| server-lb 두 대 | `/usr/share/nginx/html/aim-dashboard/` (화면 파일) |
| server-lb 두 대 | `/etc/nginx/conf.d/aimdemo-http.conf`, `aimdemo-https.conf` |
| server-lb 두 대 | `/etc/nginx/ssl/aimdemo.duckdns.org/` (인증서, 약 2027-03-22 만료, 자동 갱신 안 됨) |
| server-monitor | `/opt/aim-dashboard/` (화면 파일, `monitor.yml`이 폴더를 만듦) |
| 내부 DNS | `demo` → 10.10.2.60 (`group_vars/dns.yml`) |

**12-23에 지운 것:** 보안 그룹 sg-monitor의 `TCP 80 ← 10.10.1.52/32, 10.10.1.105/32`. 이 두 줄이 공개판과 관제를 잇던 길이다. **다시 열지 않는다.** 12-25에 확인하니 공개판의 `/api/state`는 서버 오류만 돌려준다(관제와 끊겨 있음). `aimdemo-https.conf`의 `location /api/` 줄은 남아 있는 것으로 보인다 [추정]. 남아 있어도 보안 그룹에서 막힌다.

## 6. 자주 나오는 질문

| 질문 | 답 |
|---|---|
| 같은 파일인데 어떻게 주소에 따라 다르게 움직이나 | 화면이 열릴 때 같은 주소에 실제 상태가 있는지 물어본다. 답이 있으면 실제 연동, 없으면 시뮬레이션이다 |
| 왜 Jenkins로 배포하지 않았나 | Jenkins는 이미지를 만들어 쿠버네티스에 배포하는 일만 한다. server-lb에 파일을 놓으려면 Jenkins에 공개 입구로 들어가는 접속 권한을 새로 줘야 한다. 서버가 저장소를 읽어 가는 쪽이 여는 길이 적다 |
| DNS에 영향이 있나 | 없다. BIND 설정이나 포트를 건드리지 않는다. 60KB쯤 되는 파일을 받아 비교하는 정도다 |
| server-lb에 영향이 있나 | 대시보드 폴더의 파일만 바뀐다. Nginx 설정과 인증서는 건드리지 않고 다시 시작하지도 않는다 |
| 잘못된 것이 올라가면 | 저장소에서 고쳐 다시 올리면 30초 안에 바뀐다. 급하면 타이머를 끈다 |
| 관제 서버에 대시보드를 함께 둔 까닭 | 화면과 상태가 같은 주소에서 나오게 하면 팀 공용 Nginx를 고치지 않아도 된다 |

## 7. 남은 일

| 할 일 | 메모 |
|---|---|
| 내부판 단추에 로그인 붙이기 | VPN 사용자는 로그인 없이 운영 Primary DNS를 15초 멈출 수 있다 ([dns-security/ha-demo.md](dns-security/ha-demo.md) 11장) |
| 타이머, `aimdemo` 설정을 플레이북으로 옮기기 | 지금은 서버를 다시 만들면 5장의 목록대로 손으로 넣어야 한다 |
| 오래 운영한다면 | 대시보드를 쿠버네티스로 옮겨 기존 배포 흐름(Jenkins → Zot → Argo CD)에 합치는 것이 맞다. 장애에 더 강해지는 것은 아니고 관리 방식이 팀과 같아진다 |
