# 포트 없는 내부 주소 (리버스 프록시) 결정

> 2026-12-15 결정. **1단계 적용 완료(17:50): Gitea·Jenkins·Zot·SonarQube. Grafana는 테스트 경로로 연결(19:15, k8s 담당자 허락). Argo CD도 12-16 테스트 경로로 연결(k8s 담당자 허락, Argo 설정 변경 없음).** 강사님 요청: 도구 주소에서 포트 번호를 없앤다 (`http://gitea.aim.internal`처럼).

## 목표

| 도구 | 지금 | 변경 후 (VPN·내부) | 실제 위치 |
|---|---|---|---|
| Gitea | `gitea.aim.internal:3000` (팀원 터널 `localhost:13000`) | `http://gitea.aim.internal` | server-ci `127.0.0.1:3000` |
| Jenkins | `jenkins.aim.internal:8080` (터널 `localhost:18080`) | `http://jenkins.aim.internal` | server-ci `127.0.0.1:8080` |
| Zot | `zot.aim.internal:5000` (터널 `localhost:15000`) | `http://zot.aim.internal` | server-ci `127.0.0.1:5000` |
| SonarQube | 터널 `localhost:9000` | `http://sonar.aim.internal` | server-ci `127.0.0.1:9000` (`sonarqube` 컨테이너) |
| Grafana | 터널 `localhost:13001` | `http://grafana.aim.internal` | k8s `monitoring/monitoring-grafana` (ClusterIP) → 테스트용 NodePort `32618` |
| Argo CD | - | `http://argocd.aim.internal` | k8s `argocd/argocd-server` (ClusterIP, HTTPS) → 테스트용 NodePort `32619` |

브라우저는 포트를 생략하면 80번으로 접속한다. 80번에서 받아 **주소 이름(Host 헤더)을 보고 각 도구로 넘겨주는** 리버스 프록시를 하나 둔다.

## 결정: server-ci의 Nginx를 내부 도구 입구로 사용

```
DNS: gitea / jenkins / zot / sonar / grafana / argocd .aim.internal → 10.10.2.12

server-ci Nginx :80  (server_name으로 분기)
  gitea    → 127.0.0.1:3000
  jenkins  → 127.0.0.1:8080
  zot      → 127.0.0.1:5000
  sonar    → 127.0.0.1:9000
  grafana  → k8s
  argocd   → k8s
```

## 적용 현황 (1단계, 2026-12-15)

| 이름 | 처리 파일 | 동작 | 확인 |
|---|---|---|---|
| `gitea.aim.internal` | `aim-internal.conf` | → `127.0.0.1:3000` | server-ci `200`, PC(VPN) `200` |
| `jenkins.aim.internal` | `aim-internal.conf` | → `127.0.0.1:8080` | `403`(로그인 화면, 정상) |
| `sonar.aim.internal` | `aim-internal.conf` | → `127.0.0.1:9000` | server-ci `200`, DNS 추가 후 PC(VPN) `200` |
| `zot.aim.internal` | `zot.conf` (팀원) | → `127.0.0.1:5000`, **읽기 전용·익명 pull** | 이름·IP 모두 이미지 목록, PC(VPN) 목록 |
| `grafana.aim.internal` | `aim-internal.conf` | → worker 4대 `:32618` (NodePort `grafana-aim-nodeport`) | server-ci `200`, PC(VPN) `/api/health` `200` (V19). **테스트 구성** |
| `10.10.2.12` (IP, 그 외 모든 이름) | `zot.conf` (기본 서버) | Zot 읽기 전용 | 기존 동작 유지 |

설정 사본: 저장소 `nginx/aim-internal.conf`, `nginx/zot.conf`. 서버 위치: `/etc/nginx/conf.d/`. 백업: `/root/nginx.bak-20261215` (zot.conf 변경 직후에 만들어 zot.conf는 이름이 추가된 상태).

### 기존 zot.conf (팀원 작성, 12-15 09:36)
- `listen 10.10.2.12:80`, GET만 허용(`limit_except GET`), `Authorization`·`Cookie` 헤더 제거 → **로그인 없는 읽기 전용 pull 입구**. push는 `:5000`(인증)
- 팀원이 "임시로 만든 것, 수정해도 된다"고 동의 → 기존 설계는 유지하고 `server_name`에 `zot.aim.internal`만 추가 (안 A). 완전히 새로 짜는 안은 k8s pull 경로를 깰 위험이 있어 제외
- **주의:** zot.conf가 `10.10.2.12:80`으로 듣기 때문에 다른 server 블록도 `listen 10.10.2.12:80;`으로 써야 한다. `listen 80;`으로 쓰면 그 IP로 온 요청은 이름과 상관없이 zot.conf로 간다
- 따라서 **포트 없는 `zot.aim.internal`은 pull 전용.** 이미지 push는 `zot.aim.internal:5000`

### 적용 명령 (server-ci)
```bash
sudo cp -a /etc/nginx /root/nginx.bak-20261215
sudo sed -i 's/^    server_name 10.10.2.12;/    server_name 10.10.2.12 zot.aim.internal;/' /etc/nginx/conf.d/zot.conf
sudo tee /etc/nginx/conf.d/aim-internal.conf > /dev/null <<'EOF'   # 내용은 nginx/aim-internal.conf
...
EOF
sudo nginx -t && sudo systemctl reload nginx
```
SELinux는 server-ci에서 꺼져 있다(`getsebool`: disabled) → `httpd_can_network_connect` 설정 불필요. nginx는 `enabled`(부팅 시 자동 시작).

### 확인
```bash
# server-ci
for h in gitea jenkins sonar; do echo "$h $(curl -s -o /dev/null -w '%{http_code}' -H "Host: $h.aim.internal" http://10.10.2.12/)"; done
curl -s -H 'Host: zot.aim.internal' http://10.10.2.12/v2/_catalog
curl -s http://10.10.2.12/v2/_catalog
# PC (VPN)
curl.exe -s -o NUL -w "%{http_code}`n" http://gitea.aim.internal
curl.exe -s http://zot.aim.internal/v2/_catalog
```

### 되돌리기
```bash
sudo rm -f /etc/nginx/conf.d/aim-internal.conf
sudo sed -i 's/ zot.aim.internal;/;/' /etc/nginx/conf.d/zot.conf
sudo nginx -t && sudo systemctl reload nginx
```

## Grafana 테스트 연결 (2026-12-15 19시, k8s 담당자 허락)

k8s 확인 결과 Grafana(`monitoring/monitoring-grafana`)와 Argo CD(`argocd/argocd-server`)는 둘 다 **ClusterIP**라 클러스터 밖에서 접근할 입구가 없다. HTTPRoute는 `cnc-wearpoint-route` 하나뿐인데, 이 Envoy Gateway는 server-lb(인터넷 공개) → NodePort 31302 경로라 **관리 화면을 붙이면 외부에 노출**된다. 그래서 테스트는 NodePort로 했다.

- Argo CD: 12-15에는 k8s 담당자가 "손대지 말 것" → 아무것도 만들지 않음 (처음 시도한 명령은 오타로 실패, 생성된 리소스 없음). 12-16 허락 후 연결 → 아래 "Argo CD 테스트 연결"
- Grafana: 담당자가 테스트 허락

```
PC → grafana.aim.internal → server-ci Nginx :80 → worker 4대 :32618 (NodePort) → Grafana Pod :3000
```

### 바꾼 것 (되돌릴 때 이 4개)

| 위치 | 변경 | 되돌리기 |
|---|---|---|
| k8s | `monitoring/grafana-aim-nodeport` NodePort 서비스 **추가** (기존 서비스 변경 없음) | `kubectl -n monitoring delete svc grafana-aim-nodeport` |
| 보안 그룹 | `sg-k8s-worker`: `TCP 32618 ← sg-ci` (설명 "Grafana 테스트") | 콘솔에서 해당 규칙 삭제 |
| server-ci Nginx | `aim-internal.conf`에 `upstream k8s_grafana` + `grafana.aim.internal` 블록 | 두 블록 삭제 → `nginx -t && systemctl reload nginx` |
| DNS | `dns.yml`에 `grafana` | 줄 삭제 → server-dns `dns.yml` 적용 |

### 시행착오 (기록)
- `kubectl expose svc monitoring-grafana`는 **대상 포트를 서비스 포트(80)로 복사**했다. Grafana 컨테이너는 3000(이름 `grafana`)이라 응답이 없었다 (`endpoints`가 `:80`). `kubectl patch ... targetPort: grafana`로 고침 → `:3000`. 다시 만들 때는 `--target-port grafana`를 붙인다
- `127.0.0.1:<NodePort>`는 응답하지 않을 수 있다(Cilium). 노드 IP로 확인한다
- 보안 그룹 규칙은 추가 직후 몇 초 뒤에 반영됐다 (첫 시도 `000` → 재시도 `200`)

### 다시 만들 때 (참고)
```bash
sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n monitoring expose svc monitoring-grafana --name grafana-aim-nodeport --type NodePort --target-port grafana
```

### 정식 방향 (k8s 담당자와 결정)
- 추천: **내부 전용 Envoy Gateway**를 따로 만들고 HTTPRoute로 Grafana(이후 Argo CD 등)를 붙인 뒤, server-ci Nginx는 그 Gateway 하나로만 넘긴다. 팀 방식(Gateway API)과 일관되고 공개 Gateway와 분리된다
- 옮겨도 팀원 주소(`http://grafana.aim.internal`)는 그대로다. Nginx `upstream`과 보안 그룹만 바뀐다
- 기존 공개 Gateway(server-lb 경유)에 붙이는 방식은 쓰지 않는다

## Argo CD 테스트 연결 (2026-12-16, k8s 담당자 허락)

조건: **영향 없게.** Argo CD 설정(ConfigMap)·기존 `argocd-server` 서비스·Pod는 건드리지 않고 **추가만** 했다. Grafana와 같은 구조다.

```
PC → argocd.aim.internal → server-ci Nginx :80 → worker 4대 :32619 (NodePort, HTTPS) → argocd-server Pod :8080
```

### 바꾼 것 (되돌릴 때 이 4개)

| 위치 | 변경 | 되돌리기 |
|---|---|---|
| k8s | `argocd/argocd-aim-nodeport` NodePort `32619` 서비스 **추가** (`443 → 8080`, selector는 `argocd-server`와 같음) | `kubectl -n argocd delete svc argocd-aim-nodeport` |
| 보안 그룹 | `sg-k8s-worker`: `TCP 32619 ← sg-ci` (설명 "Argo CD 테스트") | 콘솔에서 해당 규칙 삭제 |
| server-ci Nginx | `aim-internal.conf`에 `upstream k8s_argocd` + `argocd.aim.internal` 블록. 백업 `/root/aim-internal.conf.bak-20261216` | 두 블록 삭제(또는 백업 복원) → `nginx -t && systemctl reload nginx` |
| DNS | `dns.yml`에 `argocd` | 줄 삭제 → server-dns `dns.yml` 적용 |

### Grafana와 다른 점
- **Argo CD는 HTTPS로만 응답한다** (`server.insecure` 설정 없음). 그래서 Nginx가 `proxy_pass https://...` + `proxy_ssl_verify off`(자체 서명 인증서)로 넘긴다. Argo CD를 HTTP 모드로 바꾸지 않아도 된다
- **로그인 쿠키의 `Secure` 표시**: Argo CD는 HTTPS 모드에서 로그인 쿠키(`argocd.token`)에 `Secure`를 붙인다. 브라우저는 `http://` 주소에서 `Secure` 쿠키를 저장하지 않으므로, 그대로 두면 로그인해도 다시 로그인 화면으로 돌아간다. Nginx `proxy_cookie_flags ~ nosecure;`로 표시만 떼어 브라우저가 쿠키를 저장하게 했다 (Argo CD 설정 변경 없음). 쿠키는 VPN(WireGuard) 터널 안에서만 오간다
- CLI(`argocd`)로 이 주소를 쓸 때는 `--grpc-web`을 붙인다

### 적용 명령 (기록)
```bash
# k8s-control: 서비스 내용을 직접 적어서 생성 (expose는 대상 포트를 잘못 복사할 수 있음). 먼저 --dry-run=server
echo '{"apiVersion":"v1","kind":"Service","metadata":{"name":"argocd-aim-nodeport","namespace":"argocd","annotations":{"description":"server-ci nginx -> argocd.aim.internal (test, 2026-12-16)"}},"spec":{"type":"NodePort","selector":{"app.kubernetes.io/instance":"argocd","app.kubernetes.io/name":"argocd-server"},"ports":[{"name":"https","port":443,"targetPort":8080,"nodePort":32619,"protocol":"TCP"}]}}' | sudo kubectl --kubeconfig /etc/kubernetes/admin.conf apply -f -
sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n argocd get endpoints argocd-aim-nodeport   # <Pod IP>:8080
curl -sk https://10.10.3.81:32619/healthz                                                           # ok

# server-ci (SG 규칙 추가 후)
for n in 10.10.3.50 10.10.3.96 10.10.3.16 10.10.3.93; do echo "$n $(curl -sk -m 3 https://$n:32619/healthz)"; done
sudo cp -a /etc/nginx/conf.d/aim-internal.conf /root/aim-internal.conf.bak-20261216
# (argocd 블록 덧붙임: 저장소 nginx/aim-internal.conf 참고)
sudo nginx -t && sudo systemctl reload nginx
curl -s -H 'Host: argocd.aim.internal' http://10.10.2.12/healthz                                    # ok
```

### 확인 (V22)
- server-ci: worker 4대 `ok`, Nginx 경유 `healthz` `ok`, 첫 화면 `200`. 기존 도구 응답 변화 없음 (gitea `200`, jenkins `403`, sonar `200`, grafana `302`)
- server-dns: `changed=2`(존 파일, reload), `failed=0`. PC `nslookup argocd.aim.internal` → `10.10.2.12`
- PC 브라우저: `http://argocd.aim.internal` 로그인, 페이지 이동 정상 (Sync 등 변경 버튼은 누르지 않음)

### 시행착오 (기록)
- 처음 `dns.yml` 적용 때 `changed=0`: GitHub 웹 편집기에서 커밋이 안 된 상태로 `git pull`했다. 커밋 기록을 확인하고 다시 적용 → `changed=2`
- 보안 그룹 규칙 추가 전에는 worker 응답 없음(빈 값) → 규칙 추가 후 `ok`

## Gitea 주소 설정 (2026-12-15 19:30)

| 항목 (`/root/gitea/config/app.ini`) | 이전 | 이후 |
|---|---|---|
| `ROOT_URL` | `http://127.0.0.1:13000/` (팀원 SSH 터널 주소) | `http://gitea.aim.internal/` |
| `SSH_DOMAIN` | `localhost` | `gitea.aim.internal` |
| `SSH_PORT` | `2222` | 그대로 |

```bash
# server-ci
sudo cp -a /root/gitea/config/app.ini /root/gitea/config/app.ini.bak-20261215b
sudo sed -i -e 's|^ROOT_URL = http://127.0.0.1:13000/|ROOT_URL = http://gitea.aim.internal/|' -e 's|^SSH_DOMAIN = localhost|SSH_DOMAIN = gitea.aim.internal|' /root/gitea/config/app.ini
sudo podman restart gitea_server_1
```

확인: 로그 `AppURL(ROOT_URL): http://gitea.aim.internal/`, 저장소 복제 버튼 HTTP `http://gitea.aim.internal/aimgitea/...`, SSH `ssh://git@gitea.aim.internal:2222/...` (V20)

되돌리기: `sudo cp -a /root/gitea/config/app.ini.bak-20261215b /root/gitea/config/app.ini && sudo podman restart gitea_server_1`

영향: Gitea가 만드는 링크가 모두 `gitea.aim.internal`(VPN 필요)로 나간다. 팀원 로컬 저장소의 원격 주소는 각자 `git remote set-url`로 바꾼다. Jenkins·Argo가 저장소를 가져오는 주소는 각자 설정에 따로 있어 영향 없음.

### Git SSH는 `:2222`가 남는다
- 포트 없는 주소는 HTTP의 Host 이름으로 나누는 방식인데 SSH에는 이름 정보가 없다
- 22번은 server-ci 관리용 SSH가 쓰고 있다
- 대안: HTTP 복제(포트 없음, 추천) / 개인 `~/.ssh/config`에 `Port 2222` (onboarding 참고)
- 관리 SSH 포트를 옮기거나 Gitea 전용 IP를 붙이는 방법은 접속 끊김 위험·작업량 때문에 하지 않는다

### Gitea WebSocket
Gitea 실시간 알림(`/-/ws`)은 WebSocket이다. 처음 gitea 블록에 `Upgrade`·`Connection` 헤더가 빠져 있어 추가했다 (`proxy_http_version 1.1` 포함). 주요 기능(저장소·이슈·PR·복제)은 헤더와 무관하게 동작했다.

### 다음 단계
- [x] DNS `sonar` 추가 (12-15 18시 전, server-dns `failed=0`, PC `200`)
- [x] Gitea `ROOT_URL`·`SSH_DOMAIN` (아래 "Gitea 주소 설정", V20)
- [x] Nginx gitea 블록에 WebSocket 헤더 추가 (실시간 알림 `/-/ws`)
- [ ] Jenkins 관리 → System → Jenkins URL `http://jenkins.aim.internal/` (Jenkins 담당자)
- [ ] SonarQube 관리 → 일반 → Server base URL `http://sonar.aim.internal`
- [x] Grafana 테스트 연결 (아래 "Grafana 테스트 연결")
- [ ] Grafana 정식 입구 결정 (k8s 담당자): 테스트 NodePort 유지 / 내부 전용 Envoy Gateway로 이전 / 되돌리기
- [x] Argo CD 테스트 연결 (12-16, 위 "Argo CD 테스트 연결", V22)
- [ ] Argo CD 정식 입구 결정 (k8s 담당자): Grafana와 함께 내부 전용 Envoy Gateway로 옮길지 결정
- [ ] (보류) Zot 레지스트리 주소를 이름으로: 이름 입구에서 push 허용 + Jenkinsfile `REGISTRY` + `aim-deploy` 매니페스트 이미지 주소 + 노드 containerd를 **같은 날 함께** 바꿔야 함 (매니페스트만 옛 주소면 배포 태그 갱신이 조용히 멈춤). 담당자 일정 맞춰 진행
- [ ] k8s에서 이름(80번)으로 쓰려면 sg-ci `TCP 80 ← 10.10.3.0/24`
- [x] nginx 설정을 Ansible로 관리 (12-16): 원본 저장소 `nginx/aim-internal.conf`, server-dns(제어 노드)에서 `ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml` → 서버 파일과 같아 `changed=0` (V23). 실행 전 백업 `/root/aim-internal.conf.bak-20261216`. **이제 server-ci에서 파일을 직접 고치지 않는다**

## 근거

1. **이미 있다.** 12-15 확인 결과 server-ci에 호스트 Nginx가 `0.0.0.0:80`으로 실행 중이다 (팀원 설치). 새 소프트웨어를 들이지 않고, 80번 포트 충돌도 없다. 설정 파일 1개(`/etc/nginx/conf.d/aim-internal.conf`) 추가로 끝난다.
2. **도구 6개 중 4개가 같은 서버다.** Gitea·Jenkins·Zot·SonarQube가 모두 server-ci에 있어 프록시가 `127.0.0.1`로 바로 넘긴다. 네트워크 홉이 늘지 않고, 도구 포트를 밖으로 더 열 필요가 없다 (SonarQube는 `127.0.0.1:9000` 그대로 둬도 된다).
3. **인터넷에 노출되지 않는다.** server-ci는 공인 IP가 없고 sg-ci가 VPN(`sg-vpn`)·k8s 대역만 허용한다. 외부용 입구(server-lb)에 붙이면 Jenkins·Gitea 관리 화면이 인터넷에서 닿을 위험이 생긴다.
4. **k8s 장애와 분리된다.** k8s Ingress에 맡기면 클러스터가 고장 났을 때 그걸 고치는 데 필요한 Gitea·Jenkins까지 접속이 안 된다. CI 도구 접속은 클러스터 상태와 무관해야 한다.
5. **비용·복잡도가 가장 낮다.** 관리형 로드밸런서는 여러 서버에 나눠 보낼 때 이점이 있는데, 도구가 서버 1대에 있어 나눌 대상이 없다. 비용과 설정(리스너·멤버·헬스 체크·L7 정책)만 늘어난다.
6. **표준 기능이다.** 이름별 분기(`server_name`)는 Nginx의 기본 기능이고, server-lb도 Nginx라 팀이 이미 익숙하다.
7. **나중에 바꾸기 쉽다.** 내부 HTTPS(인증서)를 붙일 때 Nginx 한 곳만 고치면 된다. Grafana·Argo를 k8s Gateway로 옮기고 싶으면 DNS 두 줄만 바꾸면 된다.

## 검토한 다른 방법

| 방법 | 장점 | 단점 | 판단 |
|---|---|---|---|
| **server-ci Nginx** | 이미 설치, 4개 도구와 같은 서버, 비용 없음, 외부 비공개 | Grafana·Argo는 k8s로 한 번 더 넘김, server-ci가 단일 입구 | **채택** |
| server-lb (외부용 Nginx VM) | 80·443 이미 열림 | 인터넷 공개 입구. 내부 관리 화면 노출 위험, 서비스 트래픽과 섞임 | 제외 |
| NHN Cloud 로드밸런서 (내부용, 사설 IP) | 외부 노출 없음, 관리형 | 분산·장애 대응할 서버가 1대뿐이라 이점이 없음, 시간당 비용, `127.0.0.1`에만 열린 도구(SonarQube 등)를 `10.10.2.12`로 다시 열어야 함, 설정이 콘솔에만 있음 | 제외 (아래 "내부 로드밸런서와 비교") |
| k8s Ingress / Envoy Gateway | k8s 앱(Grafana·Argo)에는 자연스러움 | 클러스터 밖 도구 연결이 어색함, k8s 장애 시 CI 도구도 접속 불가 | k8s 앱에만 고려 |
| Caddy·Traefik 새로 설치 | 설정이 짧음 | Nginx가 이미 80 사용, 둘 중 하나를 빼야 함 | 이점 없음 |

## 내부 로드밸런서와 비교
내부(사설) 로드밸런서도 외부 노출이 없어서 가능한 선택이다. 그래도 Nginx를 고른 이유:

1. **로드밸런서의 핵심 가치는 여러 서버에 나누고, 죽은 서버를 빼는 것**인데, 도구가 server-ci 1대에 있어 나눌 대상이 없다. server-ci가 꺼지면 LB가 있어도 접속이 안 되므로 가용성이 늘지 않고 경유 단계만 하나 늘어난다.
2. **LB는 다른 서버에서 접속하므로 도구 포트를 밖으로 열어야 한다.** SonarQube는 지금 `127.0.0.1:9000`에만 열려 있어 컨테이너를 다시 만들어야 한다. Nginx는 같은 서버라 `127.0.0.1`로 바로 넘긴다.
3. **비용이 든다.** 관리형 LB는 시간당 과금이다. Nginx는 이미 설치되어 있어 추가 비용이 없다.
4. **설정을 코드로 남기기 쉽다.** Nginx 설정은 파일이라 저장소에 기록하고 Ansible로 다시 적용할 수 있다. LB 설정(리스너·풀·L7 정책)은 콘솔 화면에만 남는다.
5. **도구별 세부 설정이 필요하다.** Zot 대용량 업로드(본문 크기 제한 해제, 버퍼링 끄기), Jenkins·Grafana WebSocket, 긴 시간 초과 같은 설정을 Nginx는 도구별로 정확히 줄 수 있다. 관리형 LB에서는 이런 옵션이 제한될 수 있다.
6. **문제를 찾기 쉽다.** Nginx는 server-ci에서 접속 로그·에러 로그를 바로 볼 수 있다.

**LB로 바꿀 시점:** 도구를 여러 서버로 나누거나(예: Jenkins 2대), 같은 도구를 이중화하거나, 관리형 인증서가 필요해질 때. 그때도 DNS만 LB IP로 바꾸면 되므로 지금 Nginx를 쓰는 것이 나중 선택을 막지 않는다.

## 감수하는 점

- **server-ci가 단일 입구다.** server-ci가 꺼지면 6개 이름 모두 접속이 안 된다. 다만 4개 도구가 어차피 server-ci에 있어 실질 차이는 Grafana·Argo뿐이다 (이 둘은 k8s 쪽 경로로 우회 가능).
- **Nginx를 팀원과 함께 쓴다.** 기존 설정은 건드리지 않고 `aim-internal.conf` 파일만 추가한다. 바꾸기 전에 설치한 팀원과 확인한다.
- **Git SSH(2222)는 포트를 없앨 수 없다.** HTTP 프록시 대상이 아니다. 포트 없는 클론은 HTTP 주소(`http://gitea.aim.internal/<조직>/<저장소>.git`)를 쓴다.
- 기존 포트(3000, 8080, 5000)는 그대로 둔다. k8s containerd의 `10.10.2.12:5000` 설정 등 지금 쓰는 것이 깨지지 않게 하기 위해서다.

## 적용 시 주의 (작업 메모)

- SELinux: 켜져 있는 서버라면 `httpd_can_network_connect`가 필요하다. server-ci는 SELinux가 꺼져 있어 해당 없음.
- Zot: 이미지 업로드가 크므로 `client_max_body_size 0;`, `proxy_request_buffering off;`.
- Jenkins·Grafana·Argo: WebSocket 헤더(`Upgrade`, `Connection`) 전달.
- 도구별 주소 설정: Gitea `ROOT_URL = http://gitea.aim.internal/` (재시작), Jenkins URL, Grafana `root_url`, Argo CD는 HTTP로 받으려면 `server.insecure: true`.
- DNS: `group_vars/dns.yml`에 `sonar`, `grafana`, `argocd` → `10.10.2.12` 추가.
- 보안 그룹: VPN은 `임의 ← sg-vpn`으로 이미 허용. k8s에서 이름(80번)으로 쓰려면 sg-ci에 `TCP 80 ← 10.10.3.0/24` 추가.

## 공수 (추정)

| 작업 | 시간 |
|---|---|
| 현황 확인 (기존 Nginx 설정, k8s의 Grafana·Argo 노출 방식) | 15~20분 |
| Nginx 설정 (server-ci 도구 4개) | 30~40분 |
| DNS 3개 추가 | 10분 |
| Grafana·Argo CD 연결 | 40~60분 |
| 도구별 주소 설정 (Gitea·Jenkins·Grafana) | 15~20분 |
| VPN에서 6개 확인, 문서 | 30분 |
| **합계** | **약 2.5~3시간** (server-ci 4개만: 1~1.5시간) |

## 관리자 페이지 연결 (2026-12-17, VPN 전용)

> **대체됨 (12-17)**: 주소를 공개와 같은 `aimw.duckdns.org/admin`으로 쓰기로 해서 `docs/admin-access.md` 방식으로 바꾼다. 아래는 기록용, 정리 절차도 그 문서에 있다.

결정: 관리자 페이지(`/admin`)는 VPN에서만 연다. 공개 주소 `https://aimw.duckdns.org/admin`은 프론트 `nginx.conf`가 404로 막고(vanilla-3tier-arch 31402d4), VPN 주소 `http://admin.aim.internal/admin`만 연다. 새 NodePort 대신 **기존 Envoy Gateway 입구**를 쓴다.

```
PC(VPN) → admin.aim.internal → server-ci Nginx :80 (Host 고정 admin.aim.internal)
        → worker 4대 :31302 (envoy-cnc-wearpoint-cnc-wearpoint-gateway, HTTP) → HTTPRoute admin-vpn-route → 프론트
```

### 왜 VPN 전용인가

권한(`aim-admin`) 검사는 어느 방식이든 필수다. VPN은 그 앞에 한 겹 더 두는 것이다.

| 방식 | 막는 것 | 남는 위험 |
|---|---|---|
| 공개 + TLS | 도청 | TLS는 암호화일 뿐 접근 제한이 아님. 누구나 화면·API에 닿음 |
| 공개 + 권한만 | 비관리자 | 권한 검사 실수 하나, 관리자 계정 탈취 시 바로 뚫림 |
| 공개 + IP 허용 | 허용 IP 밖 | 관리자 IP가 바뀌면 관리 부담, 공인 IP 노출 |
| **VPN + 권한 (채택)** | VPN 밖 전부 + 비관리자 | 위 실수가 있어도 VPN 밖에서는 닿지 않음 |

관리자 기능(가입 승인, 권한 회수)은 영향이 커서 VPN + 권한으로 한다. Grafana·Argo CD 등 다른 관리 도구도 같은 기준(VPN 전용)이다.

### 바꿀 것 (되돌릴 때 이 4개)

| 위치 | 변경 | 되돌리기 |
|---|---|---|
| k8s | HTTPRoute `admin-vpn-route` **추가** (`k8s/admin-vpn-route.yaml`, hostnames `admin.aim.internal`). 기존 Gateway·Route 변경 없음 | `kubectl -n cnc-wearpoint delete httproute admin-vpn-route` |
| 보안 그룹 | `sg-k8s-worker`: `TCP 31302 ← sg-ci` (이미 있으면 생략) | 콘솔에서 해당 규칙 삭제 |
| server-ci Nginx | `aim-internal.conf`에 `upstream k8s_envoy_admin` + `admin.aim.internal` 블록 | 두 블록 삭제 → `proxy.yml` 실행 |
| DNS | `group_vars/dns.yml`에 `admin` | 줄 삭제 → `dns.yml` 실행 |

k8s 변경은 **k8s 담당자 허락 후**.

### 공개 쪽으로 새지 않게 (필수 확인)
12-17 확인: server-lb(10.10.1.52)는 기본 80/443 블록이 `return 444`(443은 `ssl_reject_handshake on`), `aimw.duckdns.org` 443 블록도 `if ($host != aimw.duckdns.org) { return 444; }`. 공개 요청은 Envoy **443(30336)** listener로만 가고 Host는 항상 `aimw.duckdns.org`다. 우리 라우트는 `sectionName: http`(80, 31302)에만 붙으므로 공개 경로와 분리된다. **server-lb 수정 불필요.**
```bash
# server-lb: 현재 설정 보기
sudo nginx -T 2>/dev/null | grep -n -E "server_name|proxy_pass|proxy_set_header Host|listen"
# PC(인터넷): 404여야 정상 (200이면 server-lb 수정 필요)
curl.exe -s -o NUL -w "%{http_code}`n" -H "Host: admin.aim.internal" https://aimw.duckdns.org/admin
```

### 적용 순서
```bash
# 1. k8s-control: 확인 결과 (12-17)
#    Gateway listener: http 80 HTTP (hostname 없음), https 443 HTTPS aimw.duckdns.org
#    cnc-wearpoint-route: parentRefs Gateway만(sectionName 없음), backendRefs Service frontend:80
#    → admin-vpn-route.yaml은 sectionName http, backend frontend:80
K="sudo kubectl --kubeconfig /etc/kubernetes/admin.conf"
$K -n cnc-wearpoint get httproute cnc-wearpoint-route -o jsonpath='{.spec.hostnames}{"\n"}'
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: admin.aim.internal' http://10.10.3.50:31302/   # 적용 전 값 기록

# 2. k8s-control: 적용 (먼저 dry-run)
$K apply --dry-run=server -f admin-vpn-route.yaml
$K apply -f admin-vpn-route.yaml
$K -n cnc-wearpoint get httproute admin-vpn-route -o jsonpath='{.status.parents[*].conditions[*].type}{"\n"}'   # Accepted ResolvedRefs
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: admin.aim.internal' http://10.10.3.50:31302/admin           # 200

# 3. server-dns (제어 노드, sudo 없이)
cd ~/aim-vpn-ansible && git pull
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml --check --diff
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml
```

### 확인
```bash
# server-ci
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: admin.aim.internal' http://10.10.2.12/admin   # 200
# PC (VPN)
curl.exe -s -o NUL -w "%{http_code}`n" http://admin.aim.internal/admin                            # 200
curl.exe -s -o NUL -w "%{http_code}`n" https://aimw.duckdns.org/admin                             # 404
```

### 참고
- 기존 공개 라우트·서비스는 바꾸지 않는다. 공개 사이트 응답이 그대로인지(`https://aimw.duckdns.org/` 200) 함께 확인
- 화면만 막은 것이다. Keycloak 연동 때 관리자 API는 `aim-admin` 토큰 + VPN 출발지로 제한한다
