# k8s CoreDNS → BIND 조건부 전달 (`aim.internal`)

k8s 기본 CoreDNS는 **그대로 두고**, `aim.internal`로 끝나는 이름만 내부 DNS 두 대(BIND)에 물어보도록 블록을 하나 **추가**했다. 평소에는 Primary(`10.10.2.16`)에 묻고, 답이 없을 때만 Secondary(`10.10.2.81`)에 묻는다.
Corefile 전체는 팀 공용 설정이라 Ansible로 덮어쓰지 않고, 이 문서의 절차로 직접 추가한다.

```
Pod ──▶ CoreDNS ──┬─ *.cluster.local → 직접 응답 (기존 그대로)
                  ├─ *.aim.internal  → Primary 10.10.2.16, 답이 없으면 Secondary 10.10.2.81 (추가)
                  └─ 그 외            → 기존 설정대로
```

> 상태: **적용 완료.** 처음 연결 2026-12-15(팀 승인 후, 검증 V14), Secondary 추가 2026-12-22.
> 백업(k8s-control): `~rocky/coredns-backup-20261215.yaml`(처음 연결 전), `~rocky/coredns-backup-20261222-ha.yaml`(Secondary 추가 전)

지금 들어 있는 블록:

```
aim.internal:53 {
    errors
    cache 30
    forward . 10.10.2.16 10.10.2.81 {
        policy sequential
    }
}
```

`policy sequential`(순서대로)을 꼭 함께 넣는다. 주소만 두 개 적으면 평소에도 질문의 절반이 Secondary로 간다(기본값이 "번갈아").

## 이 클러스터 정보
- kubeadm v1.33, 노드 5대 (k8s-control `10.10.3.81`, worker1~4), CoreDNS 서비스 IP `10.96.0.10`
- **rocky 계정에는 kubeconfig가 없다.** 관리자 설정을 직접 지정해서 쓴다 (클러스터 최고 권한이므로 필요한 명령에만):
  ```bash
  K="sudo kubectl --kubeconfig /etc/kubernetes/admin.conf"   # 현재 터미널에서만 유효한 줄임말
  ```

## 사전 조건 (완료)
- sg-dns: `UDP·TCP 53 ← 10.10.3.0/24` 허용
- BIND `allow-query`: `10.10.0.0/16` (k8s 노드 대역 포함)
- CoreDNS Pod의 질의는 보통 노드 IP(10.10.3.x)로 SNAT되어 나간다. 아래 확인 단계에서 실제로 응답이 오는지로 검증한다

## 처음 연결한 방법 (12-15, k8s-control에서)

아래 순서의 블록에는 Primary 주소만 있다. **처음부터 다시 만들 때는 2번의 블록을 위의 "지금 들어 있는 블록"으로 바꿔 넣는다.** 그러면 다음 장의 "Secondary 추가"는 하지 않아도 된다.

**클러스터 전체 설정이므로 팀에 먼저 알리고, 끝나면 변경 내용·백업 위치를 공유한다.**

0. 사전 확인: 노드에서 BIND 도달 `dig @10.10.2.16 gitea.aim.internal +short` → `10.10.2.12`

1. 백업
   ```bash
   $K -n kube-system get configmap coredns -o yaml > ~/coredns-backup-$(date +%Y%m%d).yaml
   ```
2. 새 Corefile 만들기 (기존 내용 + 블록, 아직 클러스터 변화 없음) → 눈으로 확인
   ```bash
   { $K -n kube-system get configmap coredns -o jsonpath='{.data.Corefile}'; echo; cat <<'EOF2'
   aim.internal:53 {
       errors
       cache 30
       forward . 10.10.2.16
   }
   EOF2
   } > /tmp/Corefile.new && cat /tmp/Corefile.new
   ```
   `kubectl edit`(YAML 안의 글을 vi로 직접 수정)은 들여쓰기 실수가 잦아 쓰지 않는다
3. 미리 보기 (`diff`는 아무것도 바꾸지 않음). `+` 줄이 aim.internal 블록뿐이고 Corefile에 `-` 줄이 없어야 한다
   ```bash
   $K -n kube-system create configmap coredns --from-file=Corefile=/tmp/Corefile.new --dry-run=client -o yaml | $K diff -f -
   ```
4. 적용. `--dry-run`은 파이프 **앞** 명령에만 걸리고, 뒤의 `apply`가 실제로 바꾼다. `last-applied-configuration` 경고는 kubeadm이 만든 리소스를 처음 apply할 때 나오는 정상 메시지
   ```bash
   ls -l ~/coredns-backup-*.yaml && $K -n kube-system create configmap coredns --from-file=Corefile=/tmp/Corefile.new --dry-run=client -o yaml | $K apply -f -
   ```
5. 반영 확인: kubeadm 기본 Corefile에는 `reload`가 있어 1~2분 안에 자동 반영된다
   ```bash
   $K -n kube-system logs -l k8s-app=kube-dns --tail=3 --prefix
   ```
   `Reloading complete`가 보이면 정상. 오류가 보이면 바로 **되돌리기**
6. 조회: 노드에서 CoreDNS 서비스 IP로 직접 질의 (Pod 없이 확인 가능)
   ```bash
   DNSIP=$($K -n kube-system get svc kube-dns -o jsonpath='{.spec.clusterIP}'); dig @$DNSIP gitea.aim.internal +short; dig @$DNSIP kubernetes.default.svc.cluster.local +short
   ```
   - `gitea.aim.internal` → `10.10.2.12`
   - `kubernetes.default...` → `10.96.0.1` (기존 기능이 깨지지 않았는지 확인)

## Secondary DNS 추가 (이중화, 12-22)

> 상태: **적용 완료 (2026-12-22).** 0~6번 결과가 모두 예상과 같았음: 버전 1.12.0, Secondary DNS 조회 `10.10.2.12`, 미리 보기에서 `-` 한 줄 `+` 세 줄, CoreDNS 파드 2개 모두 `Reloading complete`(두 파드의 설정 값이 같고 그 뒤 오류 줄 없음), 조회 `10.10.2.12`와 `10.96.0.1`. 백업은 k8s-control `~rocky/coredns-backup-20261222-ha.yaml`.
> **Primary DNS가 멈췄을 때의 확인 (12-22 13:54):** Primary DNS 정지 시연(30초) 중에 k8s-control에서 CoreDNS(`10.96.0.10`)로 2초마다 조회. 받은 11줄 모두 응답, 실패 0건. 정지 시작 뒤 3번은 각각 약 2초, 그 뒤 2~3밀리초. 파드 안 프로그램에서 직접 재지는 않음. 같은 버전으로 한 미리 시험 결과는 아래 표.
> 확인할 때는 매번 새 이름을 묻는다. CoreDNS가 답을 30초 기억해 두므로(`cache 30`), 실제 이름을 물으면 기억해 둔 답이 나와 넘어갔는지 알 수 없다. 없는 이름의 답 `NXDOMAIN`도 DNS가 답한 것이다.
> `for i in $(seq 1 20); do echo -n "$(date +%T) "; dig @10.96.0.10 podcheck-$RANDOM.aim.internal +time=5 +tries=1 | grep -oE "status: [A-Z]+|Query time: [0-9]+ msec|timed out" | tr '\n' ' '; echo; sleep 2; done`
> 3번 미리 보기 명령은 `--from-file`이다 (`--form-file`로 치면 `unknown flag` 오류가 나고 아무것도 바뀌지 않음).

바뀌는 것은 `forward` 한 줄이다. 이중화 전체 구성은 [dns-ha.md](dns-ha.md)에 있다.

**시험 결과** (CoreDNS 1.12.0, 가짜 DNS 두 대, 0.2초마다 질문 1건)

| 상황 | 순서대로 (`policy sequential`) | 주소만 두 개 |
|---|---|---|
| 평소 | 전부 Primary DNS | Primary 10건, Secondary 10건 |
| Primary DNS가 답하지 않음 (질문이 버려짐) | 실패 0건. 처음 약 6초 동안은 질문마다 2초 늦고, 그 뒤로는 바로 Secondary DNS가 답함 | 실패 0건. 비슷하게 늦어짐 |
| Primary DNS 프로그램이 꺼짐 | 실패 0건, 늦어짐 없이 바로 Secondary DNS | 실패 0건 |
| Primary DNS 복구 | 약 1초 안에 다시 Primary DNS | 계속 절반씩 |

### 적용 (k8s-control에서, 5분)

0. 사전 확인: CoreDNS 버전, 노드에서 Secondary DNS에 닿는지 (`10.10.2.12`가 나와야 함)
   ```bash
   $K -n kube-system get deploy coredns -o jsonpath='{.spec.template.spec.containers[0].image}'; echo; dig @10.10.2.81 gitea.aim.internal +short
   ```
1. 백업
   ```bash
   $K -n kube-system get configmap coredns -o yaml > ~/coredns-backup-$(date +%Y%m%d)-ha.yaml
   ```
2. 새 Corefile 만들기 (아직 클러스터 변화 없음). 끝에 바뀐 세 줄이 보여야 한다
   ```bash
   $K -n kube-system get configmap coredns -o jsonpath='{.data.Corefile}' | sed 's|^\( *\)forward \. 10\.10\.2\.16 *$|\1forward . 10.10.2.16 10.10.2.81 {\n\1    policy sequential\n\1}|' > /tmp/Corefile.new && grep -n -A2 '10.10.2.81' /tmp/Corefile.new
   ```
3. 미리 보기. `-` 줄은 `forward . 10.10.2.16` 하나, `+` 줄은 위의 세 줄뿐이어야 한다
   ```bash
   $K -n kube-system create configmap coredns --from-file=Corefile=/tmp/Corefile.new --dry-run=client -o yaml | $K diff -f -
   ```
4. 적용
   ```bash
   ls -l ~/coredns-backup-*-ha.yaml && $K -n kube-system create configmap coredns --from-file=Corefile=/tmp/Corefile.new --dry-run=client -o yaml | $K apply -f -
   ```
5. 반영 확인 (1~2분 뒤 `Reloading complete`). 오류가 보이면 바로 **되돌리기**
   ```bash
   $K -n kube-system logs -l k8s-app=kube-dns --tail=3 --prefix
   ```
6. 조회 (`10.10.2.12`, `10.96.0.1`)
   ```bash
   DNSIP=$($K -n kube-system get svc kube-dns -o jsonpath='{.spec.clusterIP}'); dig @$DNSIP gitea.aim.internal +short; dig @$DNSIP kubernetes.default.svc.cluster.local +short
   ```

되돌릴 때는 1번에서 만든 백업 파일로 아래 "되돌리기"를 한다.

## 되돌리기
```bash
$K apply -f ~/coredns-backup-<날짜>.yaml
```

## 주의
- 오타가 있으면 reload는 실패하고 **기존 설정으로 계속 동작**한다. 하지만 그 상태로 CoreDNS Pod가 재시작되면(노드 재부팅 등) 뜨지 못해 **클러스터 전체 이름 조회가 멈춘다.** 5번 로그 확인을 빼먹지 않는다
- 내부 DNS 한 대가 꺼지면 나머지 한 대가 답한다. **두 대가 모두** 꺼지면 `aim.internal` 조회만 실패하고 나머지 이름은 영향 없다
- **이미지 받기는 별개:** 이미지 pull은 Pod가 아니라 노드(containerd)가 하며 노드는 CoreDNS를 쓰지 않는다. `zot.aim.internal` 같은 레지스트리 이름을 쓰려면 노드의 DNS 설정(또는 containerd 설정)을 따로 해야 한다
