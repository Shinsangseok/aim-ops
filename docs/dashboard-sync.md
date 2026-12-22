# 대시보드 자동 반영 (aim-dashboard-sync)

2026-12-22 추가. 손으로 넣은 것이며 아직 플레이북으로 관리하지 않는다.

## 한 줄 설명

server-dns가 30초마다 대시보드 저장소를 들여다보고, 바뀐 것이 있으면 로드밸런서 두 대에 새 파일을 가져다 놓는 예약 작업이다.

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
| 반영 대상 | server-lb (10.10.1.52), server-lb-b (10.10.1.105) 의 `/usr/share/nginx/html/aim-dashboard` |
| 실행 간격 | 30초 (systemd 타이머) |
| 접속 방법 | 계정 rocky, 키 `/home/rocky/.ssh/aim-ansible` (Ansible과 같은 것) |
| 상태 보관 | server-dns의 `/home/rocky/.aim-dashboard-sync` |

## 추가한 것 (되돌릴 때 이 목록대로 지운다)

| 어디 | 무엇 |
|---|---|
| 보안 그룹 sg-ci | 수신 TCP 3000 ← 10.10.2.16/32 (server-dns → Gitea 웹) |
| server-dns | `/usr/local/bin/aim-dashboard-sync` |
| server-dns | `/etc/systemd/system/aim-dashboard-sync.service`, `aim-dashboard-sync.timer` |
| 로드밸런서 두 대 | `/usr/share/nginx/html/aim-dashboard/` (화면 파일) |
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
