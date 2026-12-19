# 12-19 작업 기록

> 하루 요약. 자세한 내용은 표의 "문서" 칸을 본다.

## 한 일

| 분야 | 한 일 | 결과 | 문서 |
|---|---|---|---|
| 작업 기록 | 처리자·대상을 **아이디로** 표시 (DB엔 사용자 번호(UUID)만, 화면 열 때 Keycloak에 물어봄) | 탈퇴했거나 못 찾으면 번호 앞 8자리 | [activity-log-flow.md](activity-log-flow.md) |
| 작업 기록 | Keycloak `aim-backend` 서비스계정에 `view-users` 추가 | 이름 조회 403 해결 | [keycloak-ops.md](keycloak-ops.md) 2번 |
| 작업 기록 | 출발지 칸 `IP (VPN)` 표시 | VPN 사용자는 모두 `10.10.1.77`(VPN 서버)로 보여서 표시만 구분 | - |
| 작업 기록 | 업로드·추론 **상세 팝업** (#번호 클릭 → 파일 이름·크기, 상태, 결과) | 운영 확인(#331) | [activity-log-flow.md](activity-log-flow.md) |
| 작업 기록 | 구간 지정(그래프용 계산, 저장 없음)은 기록에서 **제외** | 의미 없는 줄 줄임, 기존 2줄 삭제 | - |
| 회원 탈퇴 | 헤더 아이디 → 계정 메뉴 → 회원 탈퇴 (Keycloak 기본 탈퇴 화면) | 운영 테스트 성공 | [keycloak-ops.md](keycloak-ops.md) 3번 |
| 회원 탈퇴 | 문구 "모든 데이터 삭제" → **"계정 정보 삭제"** (테마 → Jenkins `keycloak:jenkins-50` → Argo `aim-keycloak` 수동 SYNC) | 운영 확인 | [keycloak-ops.md](keycloak-ops.md) 5번 |
| Keycloak | 이벤트 IP가 전부 Envoy Pod로 찍히던 문제: `KC_PROXY_TRUSTED_ADDRESSES`가 옛 Envoy Pod IP → `192.168.0.0/16` | 실제 IP 기록됨, 디버그 로그 제거 | [keycloak-ops.md](keycloak-ops.md) 4번 |
| 가입 알림 | Gmail 앱 비밀번호 + Secret + aim-deploy `envFrom` | 관리자 메일 수신 성공, 1분 주기 | [signup-mail.md](signup-mail.md) |
| 정리 | Gitea vanilla 저장소의 병합된 내 브랜치 13개 삭제 | - | - |
| 운영 방식 | Keycloak도 이제 **우리가 관리** (배포 aim-deploy `auth/`) | - | [keycloak-ops.md](keycloak-ops.md) |

## 결정

| 결정 | 이유 |
|---|---|
| DB에는 사용자 번호만, 아이디는 화면 열 때 조회 | 탈퇴하면 Keycloak에서 지워지므로 서비스 DB에 개인정보가 안 남음 |
| 탈퇴는 Keycloak 기본 기능 사용 (백엔드 코드 없음) | 백엔드에 사용자 삭제 권한(manage-users)을 안 줘도 됨. 탈퇴 기록은 Keycloak `DELETE_ACCOUNT` 이벤트 |
| 관리자(aim-admin)는 탈퇴 메뉴 숨김 | 마지막 관리자가 실수로 지우는 것 방지 |
| 사람별 출발지 IP는 나중 | VPN NAT 때문에 모두 VPN 서버 IP. "VPN 사용자끼리 차단" 작업 때 같이 |

## 남은 일 → [todo.md](todo.md) "12-19 이후"
