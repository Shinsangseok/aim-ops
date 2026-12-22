# 팀원용 VPN 사용 안내 (5분)

우리 개발 도구(Gitea, Jenkins, Zot, SonarQube)는 인터넷에 공개되어 있지 않다.
VPN을 켜면 내 PC가 우리 클라우드 내부망에 들어간 것처럼 되어 도구에 접속할 수 있다.
VPN이 켜져 있어도 유튜브·검색 등 일반 인터넷은 평소처럼 내 회선으로 나간다.

## 준비물
- 관리자에게 **1:1로** 받은 `내이름.conf` 파일 1개

## 1. 프로그램 설치 (처음 한 번)
- Windows: https://www.wireguard.com/install/ → "Download Windows Installer"
- macOS: App Store에서 "WireGuard"

## 2. 설정 파일 등록 (처음 한 번)
1. WireGuard 실행
2. 왼쪽 아래 **파일에서 터널 가져오기(Import tunnel(s) from file)**
3. 받은 `내이름.conf` 선택

## 3. 켜고 끄기 (매번)
- **활성화(Activate)** 버튼 → 상태가 `활성화됨(Active)`이면 연결된 것
- 다 쓰면 **비활성화(Deactivate)**

## 4. 도구 접속
VPN을 켠 상태에서 브라우저로 접속한다.

| 도구 | 주소 |
|---|---|
| Gitea (웹) | http://gitea.aim.internal |
| Gitea (git clone, HTTP, 포트 없음) | `http://gitea.aim.internal/<조직>/<저장소>.git` |
| Gitea (git clone, SSH) | `ssh://git@gitea.aim.internal:2222/<조직>/<저장소>.git` (SSH는 2222 유지) |
| Jenkins | http://jenkins.aim.internal |
| SonarQube | http://sonar.aim.internal |
| Zot (이미지 받기) | `zot.aim.internal` (예: `zot.aim.internal/aim/backend:<태그>`). **push는 `zot.aim.internal:5000`** |
| Grafana | http://grafana.aim.internal (테스트 구성) |
| Argo CD | http://argocd.aim.internal (테스트 구성, CLI는 `--grpc-web`) |

예전 포트 주소(`:3000`, `:8080` 등)도 계속 된다. 이미 내려받은 저장소의 원격 주소가 `localhost:13000` 같은 터널 주소면 한 번 바꾼다:
```bash
git remote set-url origin http://gitea.aim.internal/<조직>/<저장소>.git
```

SSH 복제를 포트 없이 쓰고 싶으면 각자 PC `~/.ssh/config`(Windows: `C:\Users\<사용자>\.ssh\config`)에 추가한다. Gitea 화면에는 계속 `:2222`로 표시된다.
```
Host gitea.aim.internal
    Port 2222
    User git
```

`*.aim.internal` 이름은 VPN을 켰을 때만 조회된다 (내부 DNS: 주 `10.10.2.16`, 예비 `10.10.2.81`).
이름이 안 되면 같은 자리에 IP(`10.10.2.12`)를 넣어 본다.

### 이름 조회 확인 (Windows PowerShell)
```powershell
Resolve-DnsName gitea.aim.internal
```
`10.10.2.12`가 나오면 정상. (`nslookup`은 VPN DNS를 무시할 수 있어 확인용으로 쓰지 않는다)

## 예비 DNS 추가 (12-22, 이미 설정 파일을 받은 사람)

주 DNS가 답하지 않을 때 PC가 예비 DNS에 묻도록, 각자 한 줄만 고친다. 서버 쪽은 바뀌는 것이 없다.

| 순서 | 할 일 |
|---|---|
| 1 | WireGuard 앱에서 터널을 고르고 **편집** (편집 화면에는 개인 키가 보이므로 캡처하거나 공유하지 않는다) |
| 2 | `[Interface]`의 `DNS = 10.10.2.16` 줄을 `DNS = 10.10.2.16, 10.10.2.81`로 고친다 |
| 3 | **저장** → 비활성화 → 활성화 |
| 4 | 확인: 인터페이스 정보에 `DNS 서버: 10.10.2.16, 10.10.2.81`이 보이고, 아래 명령에 `10.10.2.12`가 나온다 |

```powershell
Resolve-DnsName gitea.aim.internal -Server 10.10.2.81
```

평소에는 지금과 똑같이 주 DNS가 답한다. 되돌리려면 2번 줄을 원래대로 고친다.

## VPN 서버 이중화 (12-22)

VPN 서버가 두 대(주, 예비)가 됐다. 주 서버가 멈추면 예비 서버가 대신 받는다. 설정 파일은 바꾸지 않는다.

| 항목 | 내용 |
|---|---|
| 내가 할 일 | WireGuard를 한 번 **비활성화 → 활성화** (12-22 이전부터 켜 둔 경우. 그 뒤에 켠 사람은 할 일이 없다) |
| 주 서버가 멈추면 | 약 15초 뒤 스스로 다시 연결된다. 열어 둔 SSH 창은 끊기니 다시 접속한다 |
| 15초가 지나도 안 되면 | 비활성화 → 활성화를 한 번 한다 |

## 안 될 때
| 증상 | 해결 |
|---|---|
| 활성화했는데 `마지막 핸드셰이크(Latest handshake)`가 안 뜸 | 학교·회사·카페 와이파이가 막는 경우가 있음 → 휴대폰 핫스팟으로 다시 시도. 그래도 안 되면 관리자에게 |
| 핸드셰이크는 뜨는데 도구 페이지가 안 열림 | 관리자에게 (서버 쪽 설정 문제) |
| `*.aim.internal` 이름을 못 찾음 | WireGuard 앱 인터페이스 정보에 `DNS 서버: 10.10.2.16, 10.10.2.81`이 있는지 확인. 없으면 **편집** → `[Interface]`의 `Address` 줄 아래에 `DNS = 10.10.2.16, 10.10.2.81` 추가 → 저장 → 비활성화·활성화 |
| PC를 바꿈 / 파일을 잃어버림 | 관리자에게 재발급 요청 (기존 파일은 삭제 처리됨) |

## 꼭 지킬 것
- `내이름.conf`는 **나만 쓰는 열쇠**다. 단체방, Git, 메일로 공유하지 않는다.
- 다른 사람 파일을 빌려 쓰지 않는다. 필요하면 관리자에게 요청한다.
- 파일이 유출된 것 같으면 바로 관리자에게 알린다. (해당 열쇠를 즉시 폐기한다)
