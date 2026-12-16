# server-ci 포트 바인딩·자동 시작 (Gitea, Zot, Jenkins, SonarQube)

> 2026-12-15 적용. k8s·VPN에서 Gitea와 Zot에 접속할 수 있게 `10.10.2.12` 바인딩을 **추가**했다. `127.0.0.1`은 server-ci 안에서 쓰는 것이 깨지지 않도록 그대로 두었다.

| 도구 | 컨테이너 | 바인딩 (변경 후) | 데이터 (호스트) | 자동 시작 |
|---|---|---|---|---|
| Gitea | `gitea_server_1` (`gitea:28.4.0-rootless`) | `127.0.0.1` + `10.10.2.12` : `3000`(웹), `2222`(SSH) | `/root/gitea/data`, `/root/gitea/config` | `ci-gitea_server_1.service` (`podman start gitea_server_1`) |
| Zot | `zot` | `127.0.0.1` + `10.10.2.12` : `5000` | `/root/zot/data`, `/root/zot/config` | `ci-zot.service` (`podman start zot`) |
| Jenkins | `jenkins-ci` (Quadlet `/etc/containers/systemd/jenkins-ci.container`) | `127.0.0.1` + `10.10.2.12` : `8080` (12-15 오후 추가) | 볼륨 `jenkins_ci_home_v2` | Quadlet (`Restart=always`) |
| SonarQube | `sonarqube` + `sonarqube-postgres` | `127.0.0.1:9000` (변경 없음, Nginx `sonar.aim.internal`로 접속) | (변경 없음) | `ci-sonarqube-postgres.service`, `ci-sonarqube.service` (12-16 추가) |

## 알아야 할 것
- server-ci의 컨테이너 도구는 **Docker가 아니라 Podman(root)** 이다. `sudo podman ...`
- 포트는 컨테이너를 만들 때 정해진다. 바인딩을 바꾸려면 같은 설정으로 **컨테이너를 다시 만든다** (systemd 서비스는 이름으로 `podman start`하므로 같은 이름이면 서비스 수정 불필요)
- 처음 만든 명령 확인 (환경변수 값은 가림):
  ```bash
  sudo podman inspect <이름> --format '{{range .Config.CreateCommand}}{{.}} {{end}}' | sed -E 's/((-e|--env)[ =][A-Za-z0-9_]+=)[^ ]*/\1***/g'
  ```
- **Zot 주의:** `jenkins-migration-net`은 `internal=true` 네트워크라 **포트 포워딩이 만들어지지 않는다.** Zot은 이 네트워크(Jenkins가 `zot:5000`으로 접속)와 기본 `podman` 네트워크에 **둘 다** 연결해야 `-p`가 동작한다. 다시 만들 때 `--network podman`(또는 `podman network connect podman zot`)을 빠뜨리면 호스트·k8s에서 응답이 없다 (`curl` 시간 초과, `000`)
- k8s 매니페스트의 이미지 주소는 `10.10.2.12:5000/aim/<이름>:<태그>` (노드에서 `localhost`는 노드 자신)

## 적용한 명령 (기록)
Gitea:
```bash
sudo cp -a /root/gitea/config /root/gitea/config.bak-20261215
sudo podman stop -t 30 gitea_server_1 && sudo podman rename gitea_server_1 gitea_server_1-old
sudo podman run -d --name gitea_server_1 --restart=always --user 1000:1000 \
  -p 127.0.0.1:3000:3000 -p 10.10.2.12:3000:3000 -p 127.0.0.1:2222:2222 -p 10.10.2.12:2222:2222 \
  -v /root/gitea/data:/var/lib/gitea -v /root/gitea/config:/etc/gitea -v /usr/share/zoneinfo/Etc/UTC:/etc/localtime:ro \
  docker.gitea.com/gitea:28.4.0-rootless
sudo podman rm gitea_server_1-old      # 확인 후
```
Zot:
```bash
sudo podman stop -t 30 zot && sudo podman rename zot zot-old
sudo podman run -d --name zot --restart=unless-stopped --network jenkins-migration-net \
  -p 127.0.0.1:5000:5000 -p 10.10.2.12:5000:5000 \
  -v /root/zot/config:/etc/zot:ro -v /root/zot/data:/var/lib/registry:rw be279845926d
sudo podman network connect podman zot && sudo podman restart zot   # internal 네트워크 보완
sudo podman rm zot-old                 # 확인 후
```

## 확인
```bash
# server-ci
for h in 127.0.0.1 10.10.2.12; do curl -s -m 5 -o /dev/null -w "$h %{http_code}\n" http://$h:3000/; done
for h in 127.0.0.1 10.10.2.12; do curl -s -m 5 -o /dev/null -w "$h %{http_code}\n" http://$h:5000/v2/; done
sudo podman exec jenkins-ci curl -s -m 5 -o /dev/null -w 'jenkins->zot %{http_code}\n' http://zot:5000/v2/
# k8s-control
curl -s -m 5 -o /dev/null -w '%{http_code}\n' http://10.10.2.12:3000/
curl -s -m 5 http://10.10.2.12:5000/v2/_catalog
sudo kubectl --kubeconfig /etc/kubernetes/admin.conf run gitea-check --rm -i --restart=Never --image=curlimages/curl -- \
  curl -s -o /dev/null -w '%{http_code}\n' http://gitea.aim.internal:3000/
```
```powershell
# PC (VPN 연결)
Test-NetConnection gitea.aim.internal -Port 3000
```

## Jenkins 포트 공개 (2026-12-15 16:5x, 팀 요청)
Quadlet은 설정 파일을 고치고 `daemon-reload` → `restart`하면 컨테이너가 새 설정으로 다시 만들어진다 (데이터는 볼륨에 유지).
`jenkins-migration-net`, `jenkins-test-net` 둘 다 `internal=true`라서 Zot과 같은 이유로 기본 `podman` 네트워크를 추가해야 포트가 동작한다.

```bash
# server-ci
sudo cp -a /etc/containers/systemd/jenkins-ci.container /root/jenkins-ci.container.bak-20261215
sudo sed -i '/^Network=jenkins-test-net$/a Network=podman\nPublishPort=127.0.0.1:8080:8080\nPublishPort=10.10.2.12:8080:8080' /etc/containers/systemd/jenkins-ci.container
sudo grep -nE '^(Network|PublishPort)=' /etc/containers/systemd/jenkins-ci.container
sudo systemctl daemon-reload && sudo systemctl restart jenkins-ci
```

추가한 줄 (기존 `Network=` 2줄은 그대로):
```ini
Network=podman
PublishPort=127.0.0.1:8080:8080
PublishPort=10.10.2.12:8080:8080
```

확인: Ports `127.0.0.1:8080->8080/tcp, 10.10.2.12:8080->8080/tcp`, `curl http://10.10.2.12:8080/login` `200`(기동 직후 잠시 `503`), Jenkins → `zot:5000/v2/` `200`, `jenkins-buildah-agent` `active`, PC(VPN) `Test-NetConnection 10.10.2.12 -Port 8080` `True` (V17)

되돌리기:
```bash
sudo cp -a /root/jenkins-ci.container.bak-20261215 /etc/containers/systemd/jenkins-ci.container && sudo systemctl daemon-reload && sudo systemctl restart jenkins-ci
```

백업은 `/etc/containers/systemd` 밖(`/root`)에 둔다. 같은 폴더의 파일은 Quadlet 설정으로 읽힐 수 있다.

## SonarQube 자동 시작 추가 (2026-12-16)
**증상:** 아침 VM 시작 후 `sudo podman ps`에 SonarQube 2개가 없음. `podman ps -a`로 보면 `sonarqube-postgres Exited (0)`, `sonarqube Exited (130)` (전날 VM 정지 때 멈춤).

**원인:** server-ci의 컨테이너는 **systemd 서비스가 `podman start <이름>`으로 켠다** (`ci-gitea_server_1.service`, `ci-zot.service`, Jenkins는 Quadlet). SonarQube 2개만 서비스가 없었다. 컨테이너 자체 재시작 정책도 `restart=no`.
- `podman-restart.service`는 `disabled`. 켜지 않는다: systemd 서비스와 같은 컨테이너를 두 번 켜게 된다. 방식은 systemd 서비스 하나로 통일

**적용:** `ci-zot.service`와 같은 모양으로 두 파일 추가. SonarQube는 postgres가 먼저 떠야 하므로 `Requires`·`After`로 순서를 건다 (끌 때는 반대 순서).
```bash
sudo podman start sonarqube-postgres && sudo podman start sonarqube   # 당일 수동 기동
```
`/etc/systemd/system/ci-sonarqube-postgres.service`
```ini
[Unit]
Description=Start Podman container sonarqube-postgres
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/podman start sonarqube-postgres
ExecStop=/usr/bin/podman stop -t 30 sonarqube-postgres
TimeoutStopSec=45

[Install]
WantedBy=multi-user.target
```
`/etc/systemd/system/ci-sonarqube.service`
```ini
[Unit]
Description=Start Podman container sonarqube
Wants=network-online.target
Requires=ci-sonarqube-postgres.service
After=network-online.target ci-sonarqube-postgres.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/podman start sonarqube
ExecStop=/usr/bin/podman stop -t 60 sonarqube
TimeoutStopSec=75

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl daemon-reload && sudo systemctl enable --now ci-sonarqube-postgres ci-sonarqube
systemctl is-enabled ci-sonarqube-postgres ci-sonarqube   # enabled ×2
systemctl is-active  ci-sonarqube-postgres ci-sonarqube   # active ×2
curl -s http://127.0.0.1:9000/api/system/status            # "status":"UP" (기동에 1~2분, 그동안 STARTING)
```
- 컨테이너가 이미 켜진 상태라 `enable --now`는 재시작하지 않는다
- 서비스가 `active`로 등록돼 있어야 VM 정지 때 `ExecStop`으로 정상 종료된다 (전날의 `Exited (130)` 방지)
- 붙여넣기 주의: heredoc 첫 줄(`... >/dev/null <<'EOF'`)이 끊기면 `tee`가 입력을 기다리며 멈추고 파일이 깨진다. `Ctrl+C` 후 `cat`으로 파일을 확인하고 다시 만든다

**되돌리기:** `sudo systemctl disable --now ci-sonarqube ci-sonarqube-postgres` (컨테이너도 멈춤) → 두 파일 삭제 → `sudo systemctl daemon-reload`

## 되돌리기
바인딩을 `127.0.0.1`만 남기려면 위 `podman run`에서 `10.10.2.12` 쪽 `-p`를 빼고 같은 방법으로 다시 만든다. 데이터는 호스트 폴더에 있으므로 유지된다.

## 남은 일
- [ ] k8s 노드 5대 containerd에 HTTP 레지스트리 허용: `/etc/containerd/certs.d/10.10.2.12:5000/hosts.toml` (다음 작업자)
- [ ] Zot 익명 읽기 여부 확인 → 필요하면 imagePullSecret
- [x] Jenkins `PublishPort` 8080 (12-15 적용, VPN 접속 확인). k8s에서 Jenkins를 불러야 하면 sg-ci `TCP 8080 ← 10.10.3.0/24` 추가
- [x] Gitea `ROOT_URL`·`SSH_DOMAIN`을 `gitea.aim.internal`로 (12-15, `docs/internal-proxy.md`)
- [x] VPN 사용자 Zot 접근: 내부 SG `임의 ← sg-vpn`으로 해결 (V16)
