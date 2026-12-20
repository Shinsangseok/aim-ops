# 12-20 작업 기록

> 하루 요약. 자세한 내용은 "문서" 칸을 본다.

## 한 일

| 분야 | 한 일 | 결과 | 문서 |
|---|---|---|---|
| 가입 알림 | 메일 템플릿 3종: 관리자 가입 대기 알림(아이디·이메일·신청 시각), 가입자 승인 메일, 거절 메일 | 운영 확인 (vanilla `feature/signup-mail` 5d767f4) | [signup-mail.md](signup-mail.md) 5번 |
| 가입 알림 | 테스트는 Gmail `+` 주소(`+test1` 등)로 메일함 하나 재사용 | 새 메일 계정 안 만들어도 됨 | [signup-mail.md](signup-mail.md) 6번 |
| 작업 기록 | IoT 장치의 `POST /api/measurements/iot-batches`(·`/readiness`)가 5분마다 익명 "기타"로 쌓이던 문제 → **기록 제외** | 새로 안 쌓임 | [activity-log-flow.md](activity-log-flow.md) 4번 |
| 작업 기록 | 로그인 토큰 없는 "기타" 쓰기는 기록 안 함 | 나중에 프로그램용 API가 또 생겨도 안 쌓임 | 같음 |
| 작업 기록 | 이미 쌓인 토큰 없는 "기타"는 **목록에서만 숨김** (DB엔 남김) | 화면 깨끗, 기록 보존 | 같음 |
| 작업 기록 | 결과 칸 노란 배지 제거 (실패·거부도 일반 글자) | 화면 통일 | - |

- 작업 기록 패치 3개는 vanilla 브랜치 `fix/audit-skip-iot` 하나로 (백엔드 iot·hide, 프론트 plain).

## 원인 (IoT 기록)

| 질문 | 답 |
|---|---|
| 왜 쌓였나 | 활동 기록은 이름 없는 쓰기 요청도 "기타"로 경로만 남기는 규칙. `iot-batches`는 규칙을 만든 뒤 생긴 장치용 API라 제외 목록에 없었음 |
| 누가 보냈나 | 사람 아님. IoT 장치·시뮬레이터가 토큰 없이 5분마다 보냄 |

## 결정

| 결정 | 이유 |
|---|---|
| 예전 IoT 기록은 DELETE 안 함, 목록에서만 숨김 | 팀원 테스트 기록일 수 있음. 필요하면 SQL로 볼 수 있게 |
| 이름 있는 작업은 토큰 없어도 기록 | 업로드·재시도는 사람이 한 일이라 익명이라도 남길 가치 있음 |

숨긴 기록 보기 (k8s-control에서 mysql-0 접속 후 mysql 프롬프트):
`SELECT * FROM audit_logs WHERE action='api.other' AND actor_id IS NULL ORDER BY id DESC LIMIT 20;`

## 남은 일 → [todo.md](todo.md) "남은 일"
