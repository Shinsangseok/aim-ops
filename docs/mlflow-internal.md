# MLflow 내부 주소 (`http://mlflow.aim.internal`)

> 2026-12-21 **적용 완료, 브라우저 Runs까지 확인(14:57)**. Grafana·Argo CD 테스트 연결과 **같은 구조, 추가만**. MLflow 설정·이미지·기존 `mlflow` 서비스는 바꾸지 않았다.

## 완료 기록 (12-21)
| 단계 | 결과 |
|---|---|
| 1. k8s NodePort `mlflow-aim-nodeport` `5000:32621` | 워커 4대 `/health` 200 |
| 2. `sg-k8s-worker` TCP 32621 ← sg-ci | server-ci에서 4대 200 |
| 3·4. `nginx/aim-internal.conf`, `dns.yml` → `proxy.yml`, `dns.yml` 적용 | server-dns에서 실행 |
| 5. MLflow env `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS` (aim-deploy) | 브라우저 Runs 정상 (아래 "INTERNAL_ERROR" 기록) |
| 확인 (PC, VPN) | `nslookup mlflow.aim.internal` → 서버 10.10.2.16, 답 10.10.2.12 / `http://mlflow.aim.internal/health` 200 |

- 누가 쓸 수 있나: **VPN 설정에 내부 DNS(`DNS = 10.10.2.16, 10.10.2.81`)가 있는 사람 전원.** 없는 사람은 그 한 줄 추가([onboarding.md](onboarding.md)). VPN 밖(인터넷)에서는 이름도 안 풀리고 길도 없다.
- server-dns 자신에서도 `nslookup mlflow.aim.internal`로 바로 확인할 수 있다. 12-22부터 이 서버도 우리 DNS를 쓴다([dns-client.md](dns-client.md)). 그 전에는 127.0.0.1을 지정해야 했다.

```
PC(VPN) → mlflow.aim.internal → server-ci Nginx :80 → worker 4대 :32621 (NodePort) → MLflow Pod :5000
```

## 확인한 사실
- 저장소 `vanilla-3tier-arch/mlflow/Containerfile.mlflow`: `mlflow server --port 5000 ... --allowed-hosts mlflow:5000,cnc-wearpoint-mlflow:5000,localhost:5000,127.0.0.1:5000` (MLflow v3.18.0)
- MLflow는 **Host 헤더 검사**(`--allowed-hosts`)를 한다. `mlflow.aim.internal`은 목록에 없어 그대로 보내면 거부된다
- 그래서 Nginx가 MLflow에 넘길 때 Host를 `mlflow:5000`(목록에 있는 값)으로 바꿔 보낸다 → **MLflow 쪽 변경 없음**

## 주의: MLflow는 로그인이 없다 (VPN 사용자 누구나 수정 가능)
- 접속만 되면 실험·모델 삭제, 모델 단계 변경이 가능하다. 서빙이 쓰는 등록 모델도 포함
- 그래서 **VPN 전용**(server-ci는 공인 IP 없음, sg-ci는 VPN·k8s 대역만). duckdns(server-lb)에는 붙이지 않는다
- 나중 후보: MLflow 기본 인증(`--app-name basic-auth`) 또는 Keycloak 앞단 인증

## 바꾸는 것 (되돌릴 때 이 4개)

| 위치 | 변경 | 되돌리기 |
|---|---|---|
| k8s | `cnc-wearpoint/mlflow-aim-nodeport` NodePort `32621` 서비스 **추가** | `kubectl -n cnc-wearpoint delete svc mlflow-aim-nodeport` |
| 보안 그룹 | `sg-k8s-worker`: `TCP 32621 ← sg-ci` (설명 "MLflow 내부 주소") | 콘솔에서 규칙 삭제 |
| server-ci Nginx | `nginx/aim-internal.conf` 맨 끝에 `upstream k8s_mlflow` + `mlflow.aim.internal` 블록 | 두 블록 삭제 → `proxy.yml` |
| DNS | `ansible/group_vars/dns.yml` `dns_records`에 `mlflow` 한 줄 | 줄 삭제 → `dns.yml` |

## 1. GitHub 웹에서 추가할 내용

`ansible/group_vars/dns.yml` → `dns_records:` 목록의 argocd 줄 아래:
```yaml
  - { name: mlflow,  ip: "10.10.2.12" }   # [추가 12-21] k8s MLflow (server-ci Nginx → NodePort 32621, VPN 전용)
```

`nginx/aim-internal.conf` → 파일 **맨 끝**에 붙이기:
```nginx
# [추가 12-21] MLflow (k8s cnc-wearpoint/mlflow). NodePort mlflow-aim-nodeport:32621 경유, VPN 전용
# MLflow --allowed-hosts에 mlflow.aim.internal이 없어서 Host를 목록에 있는 mlflow:5000으로 바꿔 보낸다 (MLflow 변경 없음)
upstream k8s_mlflow {
    server 10.10.3.50:32621 max_fails=1 fail_timeout=10s;
    server 10.10.3.96:32621 max_fails=1 fail_timeout=10s;
    server 10.10.3.16:32621 max_fails=1 fail_timeout=10s;
    server 10.10.3.93:32621 max_fails=1 fail_timeout=10s;
}
server {
    listen 10.10.2.12:80;
    server_name mlflow.aim.internal;
    access_log /var/log/nginx/mlflow-access.log;
    client_max_body_size 512m;   # 모델 파일(artifact) 업로드
    location / {
        proxy_pass http://k8s_mlflow;
        proxy_http_version 1.1;
        proxy_set_header Host mlflow:5000;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 3s;
        proxy_read_timeout 300s;
    }
}
```

## 2. 적용 순서

```bash
# [k8s-control 10.10.3.81] 0) 현재 상태 확인 (결과를 기록)
K="sudo kubectl --kubeconfig /etc/kubernetes/admin.conf"
$K -n cnc-wearpoint get svc mlflow -o wide
$K -n cnc-wearpoint get endpoints mlflow
$K get svc -A | grep 32621          # 아무것도 안 나와야 함(포트 비어 있음)

# [k8s-control] 1) NodePort 서비스 추가 (selector는 기존 mlflow 서비스에서 그대로 복사됨)
$K -n cnc-wearpoint expose svc mlflow --name mlflow-aim-nodeport --type NodePort --port 5000 --target-port 5000 --dry-run=server -o yaml
$K -n cnc-wearpoint expose svc mlflow --name mlflow-aim-nodeport --type NodePort --port 5000 --target-port 5000
$K -n cnc-wearpoint patch svc mlflow-aim-nodeport --type=json -p '[{"op":"replace","path":"/spec/ports/0/nodePort","value":32621}]'
$K -n cnc-wearpoint get endpoints mlflow-aim-nodeport     # <Pod IP>:5000
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: mlflow:5000' http://10.10.3.50:32621/health   # 200

# [NHN 콘솔] 2) sg-k8s-worker 인바운드: TCP 32621, 원격 sg-ci, 설명 "MLflow 내부 주소"

# [server-ci 10.10.2.12] 3) 길 확인
for n in 10.10.3.50 10.10.3.96 10.10.3.16 10.10.3.93; do echo "$n $(curl -s -m 3 -o /dev/null -w '%{http_code}' -H 'Host: mlflow:5000' http://$n:32621/health)"; done   # 모두 200

# [server-dns 10.10.2.16, sudo 없이] 4) GitHub 커밋 후
cd ~/aim-vpn-ansible && git pull
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml --check --diff   # mlflow 블록만 추가되는지
ansible-playbook -i ansible/inventory-all.ini ansible/proxy.yml
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml --check --diff
ansible-playbook -i ansible/inventory-all.ini ansible/dns.yml
```

## 3. 확인

```bash
# [server-ci]
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: mlflow.aim.internal' http://10.10.2.12/health   # 200
# [PC PowerShell, VPN 켜고]
nslookup mlflow.aim.internal                                                       # 10.10.2.12
curl.exe -s -o NUL -w "%{http_code}`n" http://mlflow.aim.internal/health           # 200
```
브라우저에서 `http://mlflow.aim.internal` → 실험 목록이 보이면 성공.
[변경 12-21] 처음 적용 때 화면은 떴지만 Runs 목록이 `Request error INTERNAL_ERROR`. MLflow 로그: `Blocked cross-origin request from http://mlflow.aim.internal` → `POST /ajax-api/...` 403 (GET은 정상). NodePort로 Origin 없이 직접 POST하면 run 목록 정상 → 데이터 문제 아님.

### 원인 (MLflow 3.18 소스 확인)
- `CORSBlockingMiddleware`: POST·PUT·DELETE 등에서 `Origin`이 **없거나, localhost거나, 허용 목록에 있을 때만** 통과. Host와는 비교하지 않는다. UI는 목록 조회도 POST(`runs/search`)라 막혔다.
- 허용 목록 = `--cors-allowed-origins` 또는 환경 변수 `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS`. **명령줄 값이 환경 변수보다 우선**(click `envvar`).
- `Containerfile.mlflow` 명령줄에는 `--allowed-hosts`만 있고 `--cors-allowed-origins`는 없다 → **환경 변수로 넣으면 적용된다**.
- 반대로 `--allowed-hosts`는 명령줄에 있어서 환경 변수 `MLFLOW_SERVER_ALLOWED_HOSTS`를 넣어도 **무시된다**. 그래서 Host는 지금처럼 Nginx가 `mlflow:5000`으로 바꿔 보내는 방식을 유지한다(이미지·args 변경 불필요).

### 결정 (12-21): MLflow 쪽 허용 목록에 우리 주소 추가 (env 1줄) — **적용 완료**
- StatefulSet `mlflow`(cnc-wearpoint) 컨테이너에 `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS=http://mlflow.aim.internal`
- 다른 사이트에서 오는 요청은 계속 403(CSRF 보호 유지). `*`는 쓰지 않는다
- Nginx는 그대로(Host `mlflow:5000` 유지). Host까지 그대로 넘기고 싶으면 `Containerfile.mlflow`의 `--allowed-hosts`에 `mlflow.aim.internal` 추가 + 이미지 재빌드가 필요해서 이번 범위에서 뺐다
- 검토했다가 안 쓴 것: Nginx에서 Origin을 지우는 방식(MLflow 설정 밖에서 보안 검사를 우회하는 셈이라 MLflow 쪽 설정으로 결정)

### 적용 완료 기록 (12-21 14:57)
- aim-deploy(Gitea) `k8s/mlflow-k8s.yaml` mlflow 컨테이너 env에 `MLFLOW_SERVER_CORS_ALLOWED_ORIGINS=http://mlflow.aim.internal` 추가, main 커밋 (AI 담당자에게 알림)
- Argo 자동 sync → `mlflow-0` 재시작, `printenv`로 값 확인
- 브라우저 Runs 목록 정상, 로그에서 `POST /ajax-api/...` 200

### 적용 방법 (기록)
```bash
# [k8s-control] 0) 지금 실행 명령·env 확인 (args에 --cors-allowed-origins가 있으면 env는 무시되니 args에 추가해야 함)
K="sudo kubectl --kubeconfig /etc/kubernetes/admin.conf"
$K -n cnc-wearpoint get sts mlflow -o jsonpath='{.spec.template.spec.containers[0].name}{"\n"}{.spec.template.spec.containers[0].command}{"\n"}{.spec.template.spec.containers[0].args}{"\n"}{.spec.template.spec.containers[0].env}{"\n"}'
$K -n cnc-wearpoint get sts mlflow -o jsonpath='{.metadata.labels}{"\n"}{.metadata.annotations.argocd\.argoproj\.io/tracking-id}{"\n"}'   # 어느 Argo 앱인지
```
aim-deploy(Gitea)의 mlflow StatefulSet 매니페스트, mlflow 컨테이너 `env:`에 추가 (env가 없으면 `env:` 줄부터):
```yaml
            # [추가 12-21] mlflow.aim.internal(VPN 내부 주소) 브라우저 저장·조회 허용. 다른 출처는 계속 차단. docs: aim-ops docs/mlflow-internal.md
            - name: MLFLOW_SERVER_CORS_ALLOWED_ORIGINS
              value: "http://mlflow.aim.internal"
```
- 커밋·push → Argo 앱 Sync(자동 sync 앱이면 몇 분 안에 반영) → `mlflow-0` Pod 재시작(sqlite 파일은 PVC에 있어 유지되는지 0단계에서 volumeMounts도 같이 확인)

### 확인
```bash
# [k8s-control]
$K -n cnc-wearpoint get pod mlflow-0 -o wide                                   # Running, AGE 새로
$K -n cnc-wearpoint logs mlflow-0 | grep -i "security middleware"              # 허용 목록에 mlflow.aim.internal 보이면 OK
# [server-ci]
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: mlflow.aim.internal' -H 'Origin: http://mlflow.aim.internal' -H 'Content-Type: application/json' -X POST http://10.10.2.12/ajax-api/2.0/mlflow/runs/search -d '{"experiment_ids":["1"],"max_results":1}'   # 200
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: mlflow.aim.internal' -H 'Origin: http://evil.example' -H 'Content-Type: application/json' -X POST http://10.10.2.12/ajax-api/2.0/mlflow/runs/search -d '{"experiment_ids":["1"],"max_results":1}'          # 403 (막혀야 정상)
```
브라우저: Runs 목록이 보이면 완료.

### 되돌리기
aim-deploy `k8s/mlflow-k8s.yaml`에서 env 항목(name·value) 삭제 → 커밋 → Sync (Pod 재시작). 되돌려도 MLflow 자체는 원래대로 동작(브라우저 내부 주소에서 POST만 다시 403).

## 이 방식을 고른 이유
- Grafana·Argo CD와 같은 입구(server-ci Nginx)라 팀원이 주소 규칙(`<도구>.aim.internal`)만 알면 된다
- 공개 Envoy(server-lb 경유)에 붙이지 않아 인터넷 노출이 없다 (로그인 없는 도구라 필수)
- k8s·MLflow는 **서비스 1개 추가**뿐, 지우면 원래대로

## 왜 server-ci Nginx를 거치나 (12-21 질문 정리)

### 요청이 가는 길
```
PC(VPN) ─① 이름 묻기─▶ 내부 DNS(평소 server-dns 10.10.2.16): "mlflow.aim.internal = 10.10.2.12"
PC ─② http://mlflow.aim.internal (80번)─▶ server-ci Nginx 10.10.2.12:80
Nginx ─③ 포트·Host 바꿔서─▶ 워커 노드 :32621 (NodePort, 4대 중 살아 있는 곳)
워커 ─④ k8s 내부 전달─▶ MLflow Pod :5000
```
비유: BIND는 **안내 데스크**(어느 건물로 가세요), server-ci Nginx는 **건물 로비 접수처**(몇 층 몇 호인지 대신 찾아서 연결), NodePort는 **각 층 엘리베이터**(어느 층에서 타도 MLflow 방으로 감).

### BIND와 CoreDNS는 다른 전화번호부
| | BIND (server-dns) | CoreDNS (k8s 안) |
|---|---|---|
| 누가 묻나 | VPN 사용자 PC, VPC 서버들 | k8s Pod만 |
| 무엇이 들어 있나 | **우리가 `dns.yml`에 적은 이름만** (`*.aim.internal`) | k8s 서비스 이름(`mlflow.cnc-wearpoint.svc...`) → 클러스터 내부 IP |
| PC에서 닿나 | 닿음 (VPN DNS로 지정) | 안 닿음. 답을 받아도 그 IP(10.108.x)는 클러스터 안에서만 통함 |

- 워커 노드 IP도 BIND에 자동으로 있는 게 아니다. BIND는 적어 준 이름만 안다.
- CoreDNS → BIND 방향은 있음: Pod가 `*.aim.internal`을 물으면 CoreDNS가 BIND에 대신 묻는다(docs/k8s-coredns.md). 반대(PC → CoreDNS)는 없음.
- 그래서 "CoreDNS에 이름 적고 쓰기"는 PC에서는 안 된다. PC가 아는 전화번호부는 BIND 하나다.

### 왜 DNS가 워커가 아니라 server-ci를 답하나
1. **DNS는 포트를 담지 못한다.** DNS 답은 IP뿐이라 워커 IP를 주면 `http://mlflow.aim.internal:32621`처럼 포트를 직접 쳐야 한다. "포트 없는 주소"(12-15 강사님 요청)가 목표라 80번으로 받아 줄 곳이 필요하다 → server-ci Nginx.
2. **워커 하나를 적으면 그 워커가 죽을 때 같이 끊긴다.** Nginx는 4대를 목록으로 갖고 죽은 곳을 건너뛴다(`max_fails`).
3. **Pod는 옮겨 다닌다.** MLflow Pod가 어느 워커에 있든 NodePort는 4대 모두에서 열리므로 Pod 위치는 신경 안 써도 된다.
4. **입구를 하나로.** Gitea·Jenkins·Grafana·Argo CD가 모두 10.10.2.12라 규칙이 같다(`<도구>.aim.internal`).

### 왜 워커:32621로 바로 안 가나
- MLflow가 `--allowed-hosts`로 **주소 이름을 검사**한다. 브라우저는 Host에 `mlflow.aim.internal:32621`을 넣어 보내므로 403 거부. Nginx가 Host를 `mlflow:5000`으로 바꿔 줘서 MLflow 설정을 안 건드린다.
- 포트를 외워야 하고, 워커 1대 장애에 약하다(위 1·2).
- [변경 12-21] 보안 그룹으로 막혀 있는 건 아니다. `sg-k8s-worker`에 기존 규칙 "임의(전체 프로토콜) ← sg-vpn, VPN 내부 접근"이 있어 VPN PC에서 워커:32621로 직접 닿기는 한다. 직접 안 가는 이유는 위의 403(이름 검사), 포트 입력, 워커 1대 고정 문제다.
- 참고: 이름 검사는 보안 장치가 아니다(`curl -H 'Host: mlflow:5000'`이면 통과). MLflow 보호는 "VPN 안에서만 닿는다"는 것뿐이므로 VPN 계정 관리가 곧 MLflow 접근 관리다.

### 왜 Envoy(인그레스)로 바로 안 가나
- 지금 Envoy Gateway는 **공개 입구**(인터넷 → server-lb → Envoy)다. MLflow는 **로그인이 없어** 공개 쪽에 붙이면 안 된다(누구나 모델 삭제 가능).
- 내부 전용 Envoy를 새로 만드는 건 정식 방향 후보지만 Gateway·listener·인증서 등 k8s 쪽 변경이 커서 이번엔 Grafana·Argo CD와 같은 "추가만" 방식을 택했다. 나중에 옮겨도 주소(`mlflow.aim.internal`)는 그대로, Nginx upstream만 바뀐다.

### Nginx가 하는 일 3가지
1. 80번으로 받아서 32621로 넘긴다 (포트 숨기기)
2. Host를 `mlflow:5000`으로 바꾼다 (MLflow 이름 검사 통과)
3. 워커 4대(10.10.3.50, 10.10.3.96, 10.10.3.16, 10.10.3.93) 중 살아 있는 곳으로 보낸다 (장애 대비)

## Nginx가 두 대다: 역할이 다르다 (12-21 정리)
| | server-lb (10.10.1.52, 공인 125.6.37.143) | server-ci (10.10.2.12) |
|---|---|---|
| 역할 | **공개 입구**: 인터넷 사용자 → 서비스 | **내부 입구**: VPN 사용자 → 개발·운영 도구 |
| 받는 주소 | `aimw.duckdns.org` | `*.aim.internal` (gitea, jenkins, sonar, zot, grafana, argocd, **mlflow**) |
| 넘기는 곳 | k8s Envoy Gateway(HTTPS 30336) → 프론트·백엔드·Keycloak | server-ci 안의 도구(127.0.0.1), k8s 도구는 NodePort |
| 누가 닿나 | 누구나 (단 `/admin`·`/grafana`·`/keycloak/admin`은 VPN 출발지만) | VPN·VPC 안만 (공인 IP 없음) |
| 설정 관리 | `ansible/lb.yml` | `nginx/aim-internal.conf` → `ansible/proxy.yml` |

비유: server-lb는 **손님용 정문**, server-ci는 **직원용 출입구**. 로그인 없는 도구(MLflow 등)는 직원용 출입구에만 붙인다.

## Ansible 용어 메모
- **inventory** = 어디에 (서버 목록, `ansible/inventory-all.ini`)
- **playbook** = 무엇을 (`proxy.yml` = server-ci Nginx, `dns.yml` = BIND, `lb.yml` = server-lb)
- server-dns(제어 노드)에서 `ansible-playbook -i <어디에> <무엇을>`

## Jenkins에서 MLflow 부르기 (12-21 오후)

### 상황
- Jenkins 작업 `aim-model-deploy` (aim-deploy 브랜치 `feat/model-deploy-automation`, `Jenkinsfile.model-deploy`)의 `MLFLOW_URL` 기본값 = `http://mlflow.aim.internal`
- 이 작업은 agent label `buildah`에서 돈다. **buildah-agent는 server-ci 호스트에서 바로 도는 프로세스**(`java agent.jar`, `/home/jenkins-agent`, `jenkins` 사용자, 컨테이너 아님)
- 처음엔 k8s 내부 주소(`*.svc.cluster.local`)를 썼다가 `curl: (6)`(이름 못 찾음)으로 실패. server-ci는 k8s 밖이라 CoreDNS를 모른다
- `jenkins-ci` 컨테이너도 `aim.internal` 이름을 모른다(000) → 실행은 buildah-agent(호스트)에서 하므로 호스트만 고치면 된다

### 누가 어떤 주소를 쓰나
| 누가 | 주소 | 이유 |
|---|---|---|
| 사람(VPN PC), server-ci 호스트(Jenkins buildah-agent) | `http://mlflow.aim.internal` | k8s 밖 → server-ci Nginx → NodePort |
| k8s Pod (서빙, 등록 Job 등) | `http://mlflow.cnc-wearpoint.svc.cluster.local:5000` | 클러스터 안 주소(200 확인). Nginx를 안 거쳐 빠르고 단순 |

한 줄로: **사람·클러스터 밖은 `mlflow.aim.internal`, Pod는 클러스터 내부 주소.**

### 해결: server-ci `/etc/hosts`에 한 줄
server-ci 자신은 내부 DNS(server-dns)가 아니라 NHN 기본 DNS를 쓰기 때문에 `mlflow.aim.internal`을 모른다. 이름 하나만 필요해서 hosts 파일로 처리했다.
```bash
# [server-ci 10.10.2.12]
echo '10.10.2.12 mlflow.aim.internal' | sudo tee -a /etc/hosts
curl -s -o /dev/null -w '%{http_code}\n' http://mlflow.aim.internal/health   # 200 (확인 완료)
```

### 재부팅 대비: cloud-init 템플릿에도 같은 줄
- **cloud-init** = 클라우드 VM이 켜질 때 호스트 이름·네트워크·hosts 파일 같은 기본 설정을 자동으로 만들어 주는 프로그램
- server-ci는 `manage_etc_hosts: true`라 **재부팅할 때마다 `/etc/hosts`를 템플릿으로 다시 만든다** → 직접 넣은 줄이 사라진다
- 그래서 템플릿 `/etc/cloud/templates/hosts.redhat.tmpl` 끝에도 같은 줄 추가 (백업 `hosts.redhat.tmpl.bak-20261221`)
```bash
# [server-ci]
sudo cp -a /etc/cloud/templates/hosts.redhat.tmpl /etc/cloud/templates/hosts.redhat.tmpl.bak-20261221
echo '10.10.2.12 mlflow.aim.internal' | sudo tee -a /etc/cloud/templates/hosts.redhat.tmpl
```

### 되돌리기
```bash
# [server-ci] 두 파일에서 그 줄 삭제
sudo sed -i '/ mlflow\.aim\.internal$/d' /etc/hosts /etc/cloud/templates/hosts.redhat.tmpl
```

### 남은 것
- 수동 설정이라 **Ansible로 옮기기**: `proxy.yml`에 `lineinfile` 두 개(`/etc/hosts`, cloud-init 템플릿)
- 마지막 `aim-model-deploy` 빌드 성공 여부는 **아직 확인 전**

### Jenkins 주의 (이번에 겪은 것)
- **Replay는 이전 빌드의 파라미터를 그대로 쓴다.** Jenkinsfile 기본값을 고쳐도 Replay에는 반영되지 않는다
- **파라미터 기본값은 Jenkinsfile을 한 번 실행한 뒤에야 갱신된다.** 그래서 #5·#6은 예전 `MLFLOW_URL`로 실패했다 → 기본값을 바꾼 뒤 첫 실행은 "Build with Parameters"에서 값을 눈으로 확인하고 돌린다
