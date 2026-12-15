# k8s CoreDNS → BIND 조건부 전달 (`aim.internal`)

k8s 기본 CoreDNS는 **그대로 두고**, `aim.internal`로 끝나는 이름만 server-dns(BIND, `10.10.2.16`)에 물어보도록 블록을 하나 **추가**한다.
Corefile 전체는 팀 공용 설정이라 Ansible로 덮어쓰지 않고, 이 문서의 절차로 직접 추가한다.

```
Pod ──▶ CoreDNS ──┬─ *.cluster.local → 직접 응답 (기존 그대로)
                  ├─ *.aim.internal  → BIND 10.10.2.16 (추가)
                  └─ 그 외            → 기존 설정대로
```

> 상태: **미적용** (2026-12-15 기준, 팀 공지 후 적용 예정)

## 사전 조건 (완료)
- sg-dns: `UDP·TCP 53 ← 10.10.3.0/24` 허용
- BIND `allow-query`: `10.10.0.0/16` (k8s 노드 대역 포함)
- CoreDNS Pod의 질의는 보통 노드 IP(10.10.3.x)로 SNAT되어 나간다. 아래 확인 단계에서 실제로 응답이 오는지로 검증한다

## 적용 (k8s-control에서, 5분)
**클러스터 전체 설정이므로 팀에 먼저 알린다.**

1. 백업
   ```bash
   kubectl -n kube-system get configmap coredns -o yaml > ~/coredns-backup-$(date +%Y%m%d).yaml
   ```
2. 수정: 기존 `.:53 { ... }` 블록은 건드리지 않고, 그 **다음 줄에** 아래 블록을 추가 (들여쓰기는 기존 블록에 맞춤)
   ```bash
   kubectl -n kube-system edit configmap coredns
   ```
   ```
       aim.internal:53 {
           errors
           cache 30
           forward . 10.10.2.16
       }
   ```
3. 반영 확인: kubeadm 기본 Corefile에는 `reload`가 있어 1~2분 안에 자동 반영된다
   ```bash
   kubectl -n kube-system logs -l k8s-app=kube-dns --tail=5
   ```
   `Reloading complete`가 보이면 정상. 오류가 보이면 바로 **되돌리기**
4. Pod에서 조회
   ```bash
   kubectl run dnstest --rm -it --image=busybox:1.36 --restart=Never -- \
     sh -c "nslookup gitea.aim.internal; nslookup kubernetes.default.svc.cluster.local"
   ```
   - `gitea.aim.internal` → `10.10.2.12`
   - `kubernetes.default...` → 정상 응답 (기존 기능이 깨지지 않았는지 확인)

## 되돌리기
```bash
kubectl apply -f ~/coredns-backup-<날짜>.yaml
```

## 주의
- 오타가 있으면 reload는 실패하고 **기존 설정으로 계속 동작**한다. 하지만 그 상태로 CoreDNS Pod가 재시작되면(노드 재부팅 등) 뜨지 못해 **클러스터 전체 이름 조회가 멈춘다.** 3번 로그 확인을 빼먹지 않는다
- server-dns가 꺼져 있으면 `aim.internal` 조회만 실패하고 나머지 이름은 영향 없다
- **이미지 받기는 별개:** 이미지 pull은 Pod가 아니라 노드(containerd)가 하며 노드는 CoreDNS를 쓰지 않는다. `zot.aim.internal` 같은 레지스트리 이름을 쓰려면 노드의 DNS 설정(또는 containerd 설정)을 따로 해야 한다
