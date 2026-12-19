# 가입 알림 메일 (12-19 켬)

> 새 사용자가 가입하면 **관리자 메일**로 "승인 대기" 알림이 간다. 비밀번호 같은 비밀 값은 저장소에 없고 k8s Secret에만 있다.

## 1. 구성

| 항목 | 내용 |
|---|---|
| 보내는 계정 | `aim.cnc.noreply` Gmail (표시명 "AIM 알림"). 앱 비밀번호는 Bitwarden "AIM 알림 Gmail" |
| 받는 곳 | 관리자 메일 (Secret `ADMIN_NOTIFY_EMAILS`, 쉼표로 여러 명) |
| 보내는 쪽 | 백엔드가 1분마다 Keycloak의 승인 대기 가입자를 확인 → 새 사람이 있으면 메일 |
| 메일 서버 | `smtp.gmail.com:587` (STARTTLS) |
| 중복 방지 | 가입자 1명당 1번만 (기록이 메일보다 먼저 저장됨 → 실패한 가입자는 다시 안 보냄, 테스트는 새 계정으로) |
| 로그 | 성공하면 로그 없음, 실패만 `mail send failed` 경고 |

## 2. Secret `cnc-wearpoint/aim-backend-mail`

| 키 | 뜻 |
|---|---|
| `SMTP_USER` | 보내는 Gmail 주소 |
| `SMTP_PASSWORD` | Gmail **앱 비밀번호** 16자리 (일반 비밀번호 아님) |
| `ADMIN_NOTIFY_EMAILS` | 받는 관리자 메일 |
| `SIGNUP_CHECK_SECONDS` | 확인 주기(초). 지금 `60` |

- 백엔드 Deployment(aim-deploy `backend-k8s.yaml`)에 `envFrom: secretRef aim-backend-mail (optional: true)` 추가.
  optional이라 Secret이 없으면 메일 기능만 꺼지고 백엔드는 정상 동작.
- 값 확인 (k8s-control 프롬프트, 비밀번호는 안 보이게):
  `sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n cnc-wearpoint exec deploy/backend -- printenv | grep -E 'SMTP_USER|ADMIN_NOTIFY|SIGNUP_CHECK'`

## 3. 켜는 순서 (다시 만들 때)

| # | 어디서 | 할 일 |
|---|---|---|
| 1 | 보내는 Gmail | **2단계 인증 켜기** → 앱 비밀번호 만들기 (2단계 인증 없으면 메뉴가 안 보임) |
| 2 | k8s-control | Secret 생성 (`read -s`로 비밀번호 입력, 명령 기록에 안 남게) |
| 3 | aim-deploy | `envFrom` 줄 push → Argo 자동 sync → 백엔드 재시작 |
| 4 | 브라우저 | 새 계정으로 테스트 가입 → 관리자 메일 확인 |

## 4. 12-19 실패 사례

| 증상 | 원인 | 해결 |
|---|---|---|
| 로그인 단계에서 연결 끊김 / `535` | 앱 비밀번호를 **다른 Google 계정**에서 만들었음 | 보내는 계정(`aim.cnc.noreply`)으로 로그인한 상태에서 다시 만듦 |
| 앱 비밀번호 메뉴 없음 | 새 계정이라 Google "보안 지연" | 하루 뒤 재시도, 휴대폰 패스키로 재인증 |
| 메일이 "기본" 탭에 안 보임 | Gmail이 다른 탭으로 분류 | 받는 쪽 Gmail 필터: 보낸사람 `aim.cnc.noreply` → 받은편지함·중요 |

- 진단 스크립트: `smtp-check` (Pod 안에서 587·465 접속, 로그인 응답 코드·나가는 IP 출력, 비밀번호는 출력 안 함). 비교 순서: Pod → PC → 서버 호스트.
- 비밀번호를 잘못 만든 계정의 앱 비밀번호는 지울 것(남은 일).

## 5. 다음 (12-20)

- 메일 템플릿 3종: 가입 대기(관리자에게), 승인, 거절(가입자에게).
- 승인·거절 시 가입자에게 메일: 이메일은 DB에 저장하지 않고 그때 Keycloak에서 조회. `SIGNUP_RESULT_MAIL=0`이면 끔.
- 관리자 메일에 가입자 아이디·이름·신청 시각(KST) 표시.
