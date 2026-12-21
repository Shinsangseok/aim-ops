# 가입 알림 메일 (12-19 켬)

> 새 사용자가 가입하면 **관리자 메일**로 "승인 대기" 알림이 가고, 승인·거절하면 **가입자**에게 결과 메일이 간다(12-20). 비밀번호 같은 비밀 값은 저장소에 없고 k8s Secret에만 있다.

## 1. 구성

| 항목 | 내용 |
|---|---|
| 보내는 계정 | `aim.cnc.noreply` Gmail (표시명 "AIM 알림"). 앱 비밀번호는 Bitwarden "AIM 알림 Gmail" |
| 받는 곳 | Keycloak `approved-admins` 그룹 관리자 전원 + Secret `ADMIN_NOTIFY_EMAILS` (중복 제거, 12-21 운영 확인: 일반 사용자는 안 받음) |
| 보내는 쪽 | 백엔드가 1분마다 Keycloak의 승인 대기 가입자를 확인 → 새 사람이 있으면 메일 |
| 메일 종류 | 아래 "메일 3종" 표 |
| 메일 서버 | `smtp.gmail.com:587` (STARTTLS) |
| 중복 방지 | 가입자 1명당 1번만 (기록이 메일보다 먼저 저장됨 → 실패한 가입자는 다시 안 보냄, 테스트는 새 계정으로) |
| 로그 | 성공하면 로그 없음, 실패만 `mail send failed` 경고 |

## 2. Secret `cnc-wearpoint/aim-backend-mail`

| 키 | 뜻 |
|---|---|
| `SMTP_USER` | 보내는 Gmail 주소 |
| `SMTP_PASSWORD` | Gmail **앱 비밀번호** 16자리 (일반 비밀번호 아님) |
| `ADMIN_NOTIFY_EMAILS` | 추가로 받을 관리자 메일 (관리자 그룹 밖 주소도 가능) |
| `SIGNUP_CHECK_SECONDS` | 확인 주기(초). 지금 `60` |
| `SIGNUP_RESULT_MAIL` | (선택) `0`이면 가입자 결과 메일만 끔. 없으면 켜짐 |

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

## 5. 메일 3종 (12-20 운영 확인, vanilla `feature/signup-mail` 5d767f4)

| 받는 사람 | 언제 | 제목 | 내용 |
|---|---|---|---|
| 관리자 | 새 가입자 (1분 주기) | [AIM] 가입 승인 대기 N명 | 아이디, 이메일, 신청 시각(KST), [가입 승인 화면 열기] 버튼 |
| 가입자 | 승인했을 때 | [AIM] 가입이 승인되었습니다 | 권한(일반 사용자·관리자), [로그인하기] 버튼 |
| 가입자 | 거절했을 때 | [AIM] 가입 신청 결과 안내 | 승인되지 않았다는 안내, 문의는 관리자에게 |

- 가입자 이메일은 승인·거절하는 순간 Keycloak에서 조회해 **메일 본문에만** 넣음. DB·작업 기록엔 지금처럼 사용자 번호만.
- 메일은 응답이 나간 뒤 보냄 → 승인 속도에 영향 없음, 발송 실패해도 승인·거절은 그대로.
- 문구 고칠 곳: 백엔드 `app/services/mail_templates.py` 한 파일.
- 발송 확인 (k8s-control 프롬프트):
  `sudo kubectl --kubeconfig /etc/kubernetes/admin.conf -n cnc-wearpoint logs deploy/backend | grep -i "result mail\|mail send"` → `sent` / `failed`

## 6. 테스트 요령

| 요령 | 설명 |
|---|---|
| Gmail `+` 주소 | `내주소+test1@gmail.com`처럼 `+`를 붙이면 Gmail은 같은 메일함으로 받음. 가입할 때마다 숫자만 바꾸면 메일함 하나로 여러 계정 테스트 |
| 항상 새 계정 | 한 번 알림을 보낸 가입자는 다시 안 보냄 |
| 테스트 뒤 정리 | 테스트 계정은 Keycloak 콘솔(VPN)에서 삭제 |
