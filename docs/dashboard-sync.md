# 대시보드 자동 반영 (aim-dashboard-sync)

2026-12-22 추가. 손으로 넣은 것이며 아직 플레이북으로 관리하지 않는다.

## 한 줄 설명

server-dns가 30초마다 대시보드 저장소를 들여다보고, 바뀐 것이 있으면 로드밸런서 두 대(공개판)와 관제 서버(내부판)에 새 파일을 가져다 놓는 예약 작업이다.

## 왜 이렇게 했나

대시보드 화면 파일은 로드밸런서에 놓여 있는데, 로드밸런서는 Gitea에 접속할 수 없게 막혀 있다.
그래서 Gitea와 로드밸런서 양쪽에 다 닿는 server-dns가 중간에서 대신 옮겨 준다.
30초마다 저장소 내용을 받아서 지난번과 같으면 아무것도 하지 않고, 달라졌을 때만 로드밸런서에 반영한다.

## 구성

| 항목 | 값 |
|---|---|
| 공개 주소 | https://aimdemo.duckdns.org/ |
| 저장소 | Gitea `sangseok/aim-dashboard` (main, 공개 저장소) |
| 실행하는 서버 | server-dns (10.10.2.16) |
| 반영 대상 (공개판) | server-lb (10.10.1.52), server-lb-b (10.10.1.105) 의 `/usr/share/nginx/html/aim-dashboard` |
| 반영 대상 (내부판) | server-monitor (10.10.2.60) 의 `/opt/aim-dashboard` |
| 내부 주소 | http://demo.aim.internal/ (VPN 전용) |
| 실행 간격 | 30초 (systemd 타이머) |
| 접속 방법 | 계정 rocky, 키 `/home/rocky/.ssh/aim-ansible` (Ansible과 같은 것) |
| 상태 보관 | server-dns의 `/home/rocky/.aim-dashboard-sync` |

## 공개판과 내부판

같은 저장소의 같은 파일이 두 곳에 올라간다. 두 곳 모두 시나리오 3은 관제 프로그램의 실제 상태로 움직인다.

| | 공개판 | 내부판 |
|---|---|---|
| 주소 | https://aimdemo.duckdns.org/ | http://demo.aim.internal/ |
| 볼 수 있는 사람 | 누구나 | VPN을 켠 팀원 |
| 지나는 길 | 사용자 → 로드밸런서 → 관제 서버 | 사용자 → VPN → 관제 서버 |
| 화면 파일을 내주는 곳 | 로드밸런서 두 대 (Nginx) | 관제 서버 (관제 프로그램 dns-guard) |
| 시나리오 3 | 실제 상태 | 실제 상태 |
| 단추 | 실제 명령. **비밀번호 없음** (12-22 팀 결정) | 실제 명령 |
| 시나리오 1, 2, 4 | 시뮬레이션 | 시뮬레이션 (상태를 내주는 곳이 아직 없음) |
| 로드밸런서가 모두 멈추면 | 안 열림 | 열림 |

- 관제 프로그램은 내부에 그대로 있다. 로드밸런서는 `aimdemo` 주소의 `/api/` 요청만 관제 서버(10.10.2.60:80)로 넘긴다. 관제 서버는 인터넷에 직접 나오지 않는다.
- 대시보드는 열릴 때 같은 주소의 `/api/state`를 한 번 읽어 본다. 답이 오면 실제 연동, 없으면 시뮬레이션이다. 그래서 저장소에는 내부 주소가 들어가지 않는다.
- 단추를 눌러도 운영자 이름을 묻지 않는다. 브라우저마다 `web-xxxx` 이름을 한 번 만들어 기억하고 관제 기록에 그 이름으로 남긴다. 승인 코드는 관제가 상태에 실어 주므로 화면이 알아서 채운다.
- 예전 관제 화면(`monitor.aim.internal`)의 단추와 상세는 12-22에 시나리오 3으로 옮겼다: 전환 시험, 주 DNS 정지, 장애 중지, 속도 제한 해제, 거부, 사건 종료, 그리고 "관제 상세" 칸(분석, 조치안 안전 검사, 복구 확인 3가지, 이름별 조회).
- `monitor.aim.internal` 이름은 12-22에 내부 DNS에서 지웠다. 예전 화면은 지우지 않았으므로 비상시 VPN에서 서버 주소로 열 수 있다: http://10.10.2.60/ (지도), `/panel` (글자). 이름을 되살리려면 `group_vars/dns.yml`의 주석 줄을 되살리고 `dns.yml` 실행. 화면이 돌아가던 모습은 `docs/dns-security/images/monitor-1222.gif`.
- 관제 쪽 코드: `poc/dns-guard/control/web.py`의 `dash_file`, `config.py`의 `DASH_DIR`. 대시보드 쪽: 저장소의 `scenarios/scenario3.js` 맨 위 `mapState`, `act`.

### 공개판을 열어 두는 동안 알아 둘 것

| 항목 | 내용 |
|---|---|
| 누를 수 있는 사람 | 주소를 아는 누구나. "주 DNS 정지"를 켜 둔 동안에는 누구나 운영 DNS를 30초 멈출 수 있다 |
| 바깥에 보이는 값 | 관제 상태에 들어 있는 내부 서버 주소(10.10.x.x)와 승인 코드 |
| 단추만 막으려면 | 로드밸런서 두 대의 `aimdemo-https.conf`에서 `location /api/` 줄을 지우고 `sudo nginx -t && sudo systemctl reload nginx`. 공개판은 시뮬레이션으로 돌아간다 |
| "주 DNS 정지"만 끄려면 | `ansible-playbook -i ansible/inventory-all.ini ansible/monitor.yml` (`-e outage_demo=true` 없이) |
| 발표 뒤 | 위 둘 중 하나는 하기를 권함 |

## 추가한 것 (되돌릴 때 이 목록대로 지운다)

| 어디 | 무엇 |
|---|---|
| 보안 그룹 sg-ci | 수신 TCP 3000 ← 10.10.2.16/32 (server-dns → Gitea 웹) |
| server-dns | `/usr/local/bin/aim-dashboard-sync` |
| server-dns | `/etc/systemd/system/aim-dashboard-sync.service`, `aim-dashboard-sync.timer` |
| 로드밸런서 두 대 | `/usr/share/nginx/html/aim-dashboard/` (화면 파일) |
| server-monitor | `/opt/aim-dashboard/` (화면 파일, `monitor.yml`이 폴더를 만듦) |
| 내부 DNS | `demo` → 10.10.2.60 (`group_vars/dns.yml`) |
| 보안 그룹 sg-monitor | 수신 TCP 80 ← 10.10.1.52/32, 10.10.1.105/32 (로드밸런서 → 관제) |
| 로드밸런서 두 대 | `aimdemo-https.conf`의 `location /api/ { proxy_pass http://10.10.2.60; ... }` 한 줄. 넣기 전 사본은 같은 폴더의 `aimdemo-https.conf.bak-1222` |
| 로드밸런서 두 대 | `/etc/nginx/conf.d/aimdemo-http.conf`, `aimdemo-https.conf` |
| 로드밸런서 두 대 | `/etc/nginx/ssl/aimdemo.duckdns.org/` (인증서, 약 2027-03-22 만료, 자동 갱신 안 됨) |

세 파일의 사본은 이 저장소 `ansible/files/dashboard-sync/` 에 있다. 서버를 다시 만들면 아래 "다시 설치" 대로 넣는다.

## 자주 쓰는 명령 (server-dns에서)

| 하려는 일 | 명령 |
|---|---|
| 최근 반영 기록 | `sudo journalctl -u aim-dashboard-sync.service --since "10 min ago" --no-pager \| grep -E "반영\|못함\|실패"` |
| 타이머 상태 | `systemctl list-timers aim-dashboard-sync.timer --no-pager` |
| 지금 바로 한 번 실행 | `/usr/local/bin/aim-dashboard-sync` |
| 멈추기 | `sudo systemctl disable --now aim-dashboard-sync.timer` |
| 다시 켜기 | `sudo systemctl enable --now aim-dashboard-sync.timer` |

기록에 아무것도 없으면 그동안 저장소가 바뀌지 않았다는 뜻이다(바뀐 것이 없으면 말없이 끝난다).

## 다시 설치

server-dns의 이 저장소 폴더에서:

```
sudo install -m 755 ansible/files/dashboard-sync/aim-dashboard-sync /usr/local/bin/
sudo install -m 644 ansible/files/dashboard-sync/aim-dashboard-sync.service ansible/files/dashboard-sync/aim-dashboard-sync.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now aim-dashboard-sync.timer
```

## 자주 나오는 질문

| 질문 | 답 |
|---|---|
| 왜 Jenkins로 안 했나 | 지금 Jenkins는 이미지를 만들어 쿠버네티스에 배포하는 일만 한다. 로드밸런서에 파일을 놓으려면 Jenkins에 공개 입구로 들어가는 접속 길을 새로 줘야 해서, 더 안전한 쪽을 골랐다 |
| 왜 server-dns인가 | Ansible 제어 노드라서 이미 로드밸런서에 접속할 수 있다. 새로 연 길은 server-dns → Gitea 하나뿐이다 |
| DNS에 영향이 있나 | 없다. BIND 설정이나 포트를 건드리지 않는다. 하는 일은 60KB쯤 되는 파일을 받아 비교하는 정도다 |
| 로드밸런서에 영향이 있나 | 대시보드 폴더의 파일만 바뀐다. Nginx 설정과 인증서는 건드리지 않고 Nginx를 다시 시작하지도 않는다 |
| DNS 시연(주 DNS 정지) 중에는 | 이름이 아니라 주소(10.10.2.12)로 접속하므로 BIND가 멈춰도 계속 돈다. server-dns 서버 자체가 꺼지면 멈추고, 켜지면 저절로 이어진다. 이미 올라간 화면은 계속 열린다 |
| 잘못된 것이 올라가면 | 저장소에서 고쳐 다시 올리면 30초 안에 바뀐다. 급하면 타이머를 끈다 |

## 알아 둘 점

- 저장소 내용은 공개 주소에 그대로 올라간다(README.md 제외). 내부 IP, 비밀번호, 키를 저장소에 넣지 않는다.
- 저장소에서 지운 파일은 로드밸런서에서 자동으로 지워지지 않는다. 필요하면 손으로 지운다.
- `index.html` 이 없는 내용은 반영하지 않는다.
- 한 서버에 반영이 실패하면 다음 실행 때 그 서버만 다시 시도한다.
- 오래 운영한다면 대시보드를 쿠버네티스 안으로 옮겨 기존 배포 흐름(Jenkins → Zot → Argo CD)에 합치는 것이 맞다.
