# DB 조회 전용 접속 (DBeaver, 2026-12-18)

PC에서 DBeaver로 공용 MySQL(`cnc-wearpoint/mysql-0`)을 **조회만** 한다. MySQL은 밖으로 열지 않고 터널로만 붙는다.

```
PC DBeaver 127.0.0.1:13306 → (SSH 터널) → k8s-control 127.0.0.1:13306 → (port-forward) → mysql-0:3306
```

## 접속 순서

1. `[rocky@k8s-control ~]$` 포트 포워드 (창 열어 둠)
   ```
   sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n cnc-wearpoint port-forward pod/mysql-0 13306:3306
   ```
2. PC PowerShell(VPN 켬)에서 SSH 터널 (창 열어 둠)
   ```
   ssh -i $HOME\Downloads\goodee-mlops.pem -N -L 13306:127.0.0.1:13306 rocky@10.10.3.81
   ```
3. DBeaver: Host `127.0.0.1`, Port `13306`, 조회 전용 계정 `aim`, 비밀번호는 비밀번호 관리자에서. Driver properties `useSSL=true`, `requireSSL=true`

## 원칙

- 계정은 조회(SELECT)만. 수정은 이 계정으로 하지 않는다.
- SSL 필수(계정 `REQUIRE SSL`). 비밀번호는 문서·채팅에 쓰지 않는다.
- 다 쓰면 두 창을 닫는다(포트 포워드는 상시로 두지 않음).
