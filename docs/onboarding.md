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
| Grafana | https://aimw.duckdns.org/grafana/ (관리자 계정 로그인. 예전 주소 `grafana.aim.internal`도 이곳으로 넘어간다) |
| Argo CD | http://argocd.aim.internal (테스트 구성, CLI는 `--grpc-web`) |
| MLflow | http://mlflow.aim.internal (로그인 없음. 실험 기록을 지우지 않게 주의) |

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

`*.aim.internal` 이름은 VPN을 켰을 때만 조회된다 (내부 DNS: Primary `10.10.2.16`, Secondary `10.10.2.81`).
이름이 안 되면 같은 자리에 IP(`10.10.2.12`)를 넣어 본다.

### 이름 조회 확인 (Windows PowerShell)
```powershell
Resolve-DnsName gitea.aim.internal
```
`10.10.2.12`가 나오면 정상. (`nslookup`은 VPN DNS를 무시할 수 있어 확인용으로 쓰지 않는다)

## 12-22 이전에 설정 파일을 받은 사람

VPN 서버와 내부 DNS가 각각 두 대가 됐다. 한 대가 멈춰도 이어지게 하려면 **각자 한 번** 아래를 한다. 12-22 이후에 파일을 받은 사람은 할 일이 없다.

| 순서 | 할 일 |
|---|---|
| 1 | WireGuard 앱에서 터널을 고르고 **편집** (편집 화면에는 개인 키가 보이므로 캡처하거나 공유하지 않는다) |
| 2 | `[Interface]`의 `DNS = 10.10.2.16` 줄을 `DNS = 10.10.2.16, 10.10.2.81`로 고친다. 이미 두 개면 그대로 둔다 |
| 3 | **저장** → **비활성화 → 활성화**. 이때부터 VPN도 대표 주소로 붙는다 |
| 4 | 확인: 인터페이스 정보에 `DNS 서버: 10.10.2.16, 10.10.2.81`이 보이고, 아래 명령에 `10.10.2.12`가 나온다 |

```powershell
Resolve-DnsName gitea.aim.internal -Server 10.10.2.81
```

접속 주소(`Endpoint`)는 고치지 않는다. 이름이 같고, 가리키는 곳만 바뀌었다.

## 서버 한 대가 멈추면

| 멈춘 것 | 내 PC에서 일어나는 일 | 내가 할 일 |
|---|---|---|
| VPN Primary | 약 15초 뒤 스스로 다시 연결된다. 열어 둔 SSH 창은 끊긴다 | SSH는 다시 접속한다. 15초가 지나도 안 되면 비활성화 → 활성화 |
| Primary DNS | Secondary가 답한다. 거의 느껴지지 않는다 | 없음 |

VPN Secondary로 붙어 있는 동안에는 관리자 페이지(`/admin`)만 열리지 않는다. Primary가 돌아오면 다시 열린다.

## 안 될 때
| 증상 | 해결 |
|---|---|
| 활성화했는데 `마지막 핸드셰이크(Latest handshake)`가 안 뜸 | 학교·회사·카페 와이파이가 막는 경우가 있음 → 휴대폰 핫스팟으로 다시 시도. 그래도 안 되면 관리자에게 |
| 핸드셰이크는 뜨는데 도구 페이지가 안 열림 | 관리자에게 (서버 쪽 설정 문제) |
| 관리자 페이지만 404 | VPN이 켜져 있는지, 관리자 계정인지 확인. 둘 다 맞으면 VPN Secondary로 붙어 있는 경우일 수 있음 → 관리자에게 |
| `*.aim.internal` 이름을 못 찾음 | WireGuard 앱 인터페이스 정보에 `DNS 서버: 10.10.2.16, 10.10.2.81`이 있는지 확인. 없으면 **편집** → `[Interface]`의 `Address` 줄 아래에 `DNS = 10.10.2.16, 10.10.2.81` 추가 → 저장 → 비활성화·활성화. 그래도 안 되면 [dns-down.md](dns-down.md) 2장 |
| PC를 바꿈 / 파일을 잃어버림 | 관리자에게 재발급 요청 (기존 파일은 삭제 처리됨) |

## 꼭 지킬 것
- `내이름.conf`는 **나만 쓰는 열쇠**다. 단체방, Git, 메일로 공유하지 않는다.
- 다른 사람 파일을 빌려 쓰지 않는다. 필요하면 관리자에게 요청한다.
- 파일이 유출된 것 같으면 바로 관리자에게 알린다. (해당 열쇠를 즉시 폐기한다)
