# DNS 시연과 설계 기록

내부 DNS 이중화의 **시연 자료**와, 그 전에 만든 "DNS 공격 탐지 → 분석 → 사람 승인 → 대응 → 복구 확인"의 **설계 기록**이 있는 폴더다.

| 알고 싶은 것 | 볼 문서 |
|---|---|
| 지금 DNS가 어떻게 구성되어 있나 | [../dns-ha.md](../dns-ha.md) |
| 시연을 어떻게 하고 무엇을 말하나 | **[ha-demo.md](ha-demo.md)** |
| DNS가 멈췄을 때 무엇을 하나 | [../dns-down.md](../dns-down.md) |

## 지금 상태 (2026-12-25)

- 운영 DNS는 두 대이고, 관제 서버(server-monitor)가 약 2초마다 두 DNS를 확인한다.
- 시연은 팀 사이트 `https://aimw.duckdns.org/dns`에서 관리자가 [장애 발생]을 눌러 한다. 운영 Primary DNS가 실제로 15초 동안 답하지 않고, Secondary가 이어받는다.
- 공격 탐지와 속도 제한 기능은 관제 프로그램에 남아 있지만 **발표에서는 뺐다.** 12-22 새벽에 운영에서 낮은 부하로 확인한 기록이 [plan-ha.md](plan-ha.md) 7-5에 있다.

## 문서

### 지금 쓰는 문서

| 파일 | 내용 |
|---|---|
| [ha-demo.md](ha-demo.md) | 화면의 원리, 발표 순서, 예상 질문, 시험 결과, 켜고 끄는 방법, 파일 위치 |
| [../../poc/dns-guard/README.md](../../poc/dns-guard/README.md) | 관제 프로그램. 폴더 구성, 시뮬레이터, 자동 시험, 실험망 실측 기록 |

### 설계 기록 (그때의 내용 그대로. 지금과 다른 부분이 있다)

| 파일 | 내용 | 날짜 |
|---|---|---|
| [plan-ha.md](plan-ha.md) | 이중화 계획서와 12-22 운영 시험 기록 (30초 정지 3번, 공격 대응 시험, 예상 질문) | 12-21~22 |
| [response-choice.md](response-choice.md) | 대응 방식 결정: 속도 제한 기본, 차단은 옵션, 격리는 담당자. NIST SP 800-61 근거 | 12-21 |
| [summary.md](summary.md) | 공격 탐지·AI 분석 시스템의 요약본 v5. DNS가 한 대이던 때의 설계 | 12-19 |
| [llm-choice.md](llm-choice.md) | AI(LLM) 선택과 모델 시험 계획. 모델 시험은 하지 않음 | 12-19~20 |
| [talk-why-server-ci.md](talk-why-server-ci.md) | 옛 시나리오(감염된 server-ci)의 발표 대본 | 12-19~20 |
| [server-ci-recovery.md](server-ci-recovery.md) | server-ci 감염 시 대응·복구 절차 초안. 해 본 적 없음 | 12-19 |
| [detailed-v1.md](detailed-v1.md) | 상세판 v1 (코드·설정 예시). 가장 오래된 판 | 12-18 |

### 화면 시안 (예시 숫자. 실제 서버에 연결되지 않음)

| 파일 | 내용 |
|---|---|
| [demo-ha.html](demo-ha.html) | 이중화 지도 화면. 관제 프로그램이 `/ha` 화면으로도 쓰는 파일이라 **지우면 안 된다** |
| [demo-intrusion.html](demo-intrusion.html) | 공격 → 승인 → 복구 시안 (v5) |
| [demo-external-ddos.html](demo-external-ddos.html) | 첫 시안 (외부 공격) |

GitHub에서는 HTML이 소스로만 보인다. 파일을 **내려받아 브라우저(Chrome, Edge)로 열면** 된다. 인터넷 연결 없이도 동작하고, 1920×1080에 맞춰져 있다. 주소 끝에 `?speed=4`를 붙이면 4배 빠르게 재생한다.

![이중화 화면 시안: 정상 → 공격 질문 폭주 → Secondary로 전환 → 탐지·영향 분석 → 승인 → 속도 제한 → 복귀 → 복구 검증 (예시 숫자, 1.5배속)](images/demo-ha.gif)

![시안 v5: 장애 발생 → 승인 대기 → 승인 → 복구 확인 (예시 데이터, 3배속)](images/demo-intrusion.gif)

### 관제 화면 기록 (2026-12-22, 닫기 전)

`monitor.aim.internal`의 관제 화면이 돌아가던 모습이다. 12-22에 기능을 통합 대시보드로 옮기고 이 주소는 닫았다. 같은 프로그램을 가짜 숫자로 돌려 찍었다(4배속).

![관제 화면: 장애 생성 → 탐지 → 승인 → 복구 확인 → 장애 중지 → 속도 제한 해제 → 전환 시험 → 주 DNS 정지와 복구](images/monitor-1222.gif)

## 이 폴더에 넣지 않는 것

- API 키, 메일 계정 비밀번호, 개인 키 (서버 설정 파일에만)

이전 사본: 같은 내용의 v3 이전 판이 별도 저장소 `dns-ai-security-poc`에 있고, v4 문서는 이 폴더의 이전 커밋에 있다.
