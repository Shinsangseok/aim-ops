# Keycloak 운영 메모 (12-19)

> Keycloak = 로그인·회원가입·권한을 맡는 서버. 12-19부터 **우리가 관리**한다(배포는 aim-deploy `auth/`, Argo CD 앱 `aim-keycloak`).

## 1. 관리 콘솔 접속

| 항목 | 내용 |
|---|---|
| 주소 | `https://aimw.duckdns.org/keycloak/admin/` |
| 조건 | **VPN 켠 상태에서만** 열림 (VPN 밖은 server-lb가 404) |
| 로그인 | master realm 관리자 계정 (비밀번호는 Bitwarden, 저장소에 안 올림) |
| 작업 대상 | 왼쪽 위 realm 선택에서 **aim** 으로 바꾼 뒤 작업 (master는 관리자 계정용) |

## 2. 12-19 콘솔에서 바꾼 것

| 위치 | 바꾼 것 | 이유 |
|---|---|---|
| Clients → aim-backend → Service account roles | realm-management **view-users** 추가 | 작업 기록에 처리자·대상 아이디 표시 (없으면 403) |
| Realm roles → aim-user → Associated roles | account **delete-account** 추가 | 일반 사용자가 스스로 탈퇴 |
| Authentication → Required actions | **Delete Account** Enabled = On (Set as default = Off) | 탈퇴 화면 사용. default가 On이면 새 가입자마다 탈퇴 화면이 뜸 |

> **주의**: aim-deploy의 realm 템플릿(`auth/realm/aim-realm.template.json`)은 **realm을 처음 만들 때만** 읽힌다.
> 이미 돌고 있는 realm에는 반영되지 않으므로, 템플릿을 고쳤으면 콘솔에서도 같은 설정을 직접 해야 한다.

## 3. 회원 탈퇴 구조

| 단계 | 내용 |
|---|---|
| ① 화면 | 헤더의 아이디 클릭 → 계정 메뉴(내 계정, 로그아웃, **회원 탈퇴**) |
| ② 누가 보나 | 승인된 일반 사용자(aim-user)만. 관리자(aim-admin)·승인 대기는 숨김 |
| ③ 이동 | Keycloak 기본 탈퇴 화면(`kc_action=delete_account`)으로 이동, 필요하면 다시 로그인 |
| ④ 확인 | "계정 삭제 확인" 화면에서 한 번 더 확인 → 삭제 → 첫 화면(/) |
| ⑤ 기록 | Keycloak 이벤트 **DELETE_ACCOUNT** 남음 |

| 탈퇴 후 | 지워지나? |
|---|---|
| Keycloak 계정(아이디·이메일·비밀번호·세션) | 즉시 삭제 |
| 작업 기록(audit_logs, 서비스 DB) | 남음 (번호만, 1년 후 자동 삭제). 화면엔 번호 앞 8자리로 보임 |
| Keycloak 이벤트 | 남음 (로그인 이벤트 90일, 관리자 이벤트 1년) |

- 그래서 탈퇴 화면 문구를 Keycloak 기본 "모든 데이터 삭제" → **"계정 정보 삭제"** 로 바꿈
  (vanilla `keycloak/themes/aim/login/messages/messages_ko.properties` 의 `errasingData` 키. 철자는 Keycloak 원래 오타 그대로)
- 관련 코드: 프론트 `shared.jsx`(계정 메뉴), `authConfig.js`(`canDeleteAccount`), `session.js`(`deleteAccount`)

## 4. Keycloak 이벤트 IP 문제 (해결)

| 항목 | 내용 |
|---|---|
| 증상 | 로그인·탈퇴 이벤트 IP가 전부 `192.168.3.187` (Envoy Pod) |
| 확인 | server-lb·Envoy는 `X-Forwarded-For`(실제 IP 헤더)를 잘 넘김 / `KC_PROXY_HEADERS=xforwarded` 도 있음 |
| 원인 | `keycloak-config` ConfigMap의 `KC_PROXY_TRUSTED_ADDRESSES` = `192.168.3.209/32` (예전 Envoy Pod IP 하나). Envoy가 재시작돼 IP가 바뀌자 Keycloak이 헤더를 안 믿음 |
| 해결 | Deployment env에 `KC_PROXY_TRUSTED_ADDRESSES=192.168.0.0/16` (클러스터 Pod 대역). env가 ConfigMap보다 우선 |
| 결과 | VPN 밖 → 실제 공인 IP, VPN 안 → `10.10.1.77`(VPN 서버) |

- **트레이드오프**: 클러스터 안의 어떤 Pod든 IP 헤더를 믿게 됨. Keycloak은 ClusterIP라 밖에서는 Envoy를 거쳐야만 닿으므로 허용 범위.
- 비유: 예전엔 "3번 창구 직원 말만 믿기"였는데 직원이 바뀌자 아무 말도 안 믿게 됨 → "우리 건물 직원 말은 믿기"로 바꿈.
- 디버그 방법(다음에 또 필요하면): `KC_LOG_LEVEL=INFO,io.quarkus.vertx.http.runtime.ForwardedParser:debug,org.keycloak.events:debug`
  → 로그에 "Using X-Forwarded-For" 줄이 없으면 헤더를 안 믿는 것. `kc.sh show-config | grep -i proxy` 로 실제 값 확인.

## 5. Argo CD aim-keycloak 반영 절차 (수동 SYNC)

| 순서 | 할 일 |
|---|---|
| 1 | aim-deploy에 변경 병합 (테마 변경은 vanilla main 병합 → Jenkins가 이미지 태그를 aim-deploy에 자동 커밋) |
| 2 | Argo CD → aim-keycloak → **REFRESH** |
| 3 | DIFF에서 **OutOfSync 항목만** 확인 (예상한 이미지 태그·env만 바뀌었는지) |
| 4 | **SYNC** (필요하면 바뀐 항목만 선택). 전체 강제 sync·prune은 하지 않음 |
| 5 | k8s-control: `sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n security rollout status deploy/keycloak` |

- Keycloak은 1대(Recreate)라 재시작 동안 **약 1분 로그인 불가**. 여러 변경은 묶어서 SYNC 한 번으로.

## 6. 남은 일

| 할 일 | 비고 |
|---|---|
| `keycloak-config` ConfigMap의 `KC_PROXY_TRUSTED_ADDRESSES` 정리 | 지금은 Deployment env가 덮어씀. 헷갈리지 않게 같은 값으로 맞추거나 삭제 |
| NetworkPolicy로 Keycloak 8443은 Envoy만 접근 | /16 신뢰 범위를 실제로 좁히는 방법 (k8s 담당 협의) |
| server-lb `X-Forwarded-For` 처리 확인 | 사용자가 보낸 헤더에 덧붙이는 방식이면 첫 값 위조 가능 → `$remote_addr`로 덮어쓰기 검토 (백엔드 기록도 같은 영향) |
| 탈퇴 화면 문구 운영 반영 확인 | "계정 정보 삭제"로 보이는지 |
| realm 템플릿과 운영 설정 맞추기 | 콘솔에서 바꾼 것(2번 표)을 템플릿에도 기록 |
