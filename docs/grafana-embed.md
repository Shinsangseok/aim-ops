# 모니터링 화면 (Grafana iframe, 2026-12-18 완료)

> **12-24 변경:** 모니터링을 관리자 페이지에서 관제 페이지로 옮겼다. 지금 주소는 `https://aimw.duckdns.org/monitor.html`이고, 관리자 메뉴의 "모니터링"은 없앴다. 화면은 누구나 열 수 있지만 Grafana 내용은 전과 같이 **VPN + 관리자 로그인**일 때만 나온다. 아래의 `/grafana/` 연결 방식은 그대로다.

화면 안에서 Grafana 대시보드 두 개(추론 모니터링 `aim-inference`, 배포 흐름 `aim-nhn-cicd-flow`)를 탭으로 본다.

```
브라우저(VPN) → server-lb(/grafana는 VPN만) → Envoy → 프론트 nginx /grafana/ → monitoring-grafana:80
```

## 왜 같은 주소 아래(/grafana/)인가

| 방식 | 문제 |
|---|---|
| `http://grafana.aim.internal` 그대로 iframe | HTTPS 페이지 안의 HTTP iframe은 브라우저가 막음(mixed content) |
| 별도 HTTPS 도메인 | 다른 사이트라 쿠키·SSO가 iframe 안에서 깨지기 쉬움, 인증서 필요 |
| **같은 사이트 `/grafana/`** | 쿠키·Keycloak 로그인 그대로, 인증서 추가 없음. 차단은 `/admin`과 같은 server-lb 규칙 |

## 주소

| 주소 | 용도 |
|---|---|
| `https://aimw.duckdns.org/grafana/` | Grafana (Keycloak 자동 로그인, `aim-admin`만 Viewer) |
| `https://aimw.duckdns.org/grafana-admin` | Grafana 로컬 admin 로그인 화면 (`/grafana/login?disableAutoLogin=true`로 이동) |
| `http://grafana.aim.internal` | 화면은 새 주소로 301(경로 유지), `/api/`는 그대로 직접 연결(토큰 호출 보호) |

모두 VPN 안에서만 열린다. VPN 밖은 `/grafana`로 시작하는 주소 전부 404.

## 적용한 것 (A~E)

| 단계 | 위치 | 내용 |
|---|---|---|
| A | server-lb `aim-admin-guard.conf` (`lb.yml`) | `/grafana*` VPN 출발지만 |
| B | Keycloak `aim-grafana` 클라이언트 | Redirect URI `https://aimw.duckdns.org/grafana/login/generic_oauth`, Web origin 추가 (기존 값 유지) |
| C | aim-deploy `config/default.conf` | 프론트 nginx `/grafana/` → Grafana (접두어 떼고 전달), `/grafana-admin` 302. 적용 후 `rollout restart deploy frontend` |
| D | Helm `monitoring` (`monitoring/grafana-sso-values.yaml`) | `root_url https://aimw.duckdns.org/grafana/`, `allow_embedding`, `auto_login` → rev6 |
| E | 프론트(vanilla-3tier-arch) | 관리자 메뉴 "모니터링"(12-24에 `/monitor.html`로 옮김), uid 고정 `src/admin/grafanaConfig.js` (jenkins-38) |
| - | server-ci `nginx/aim-internal.conf` (`proxy.yml`) | `grafana.aim.internal` 301, `/api/` 직접 (D 뒤에 적용) |

## 겪은 문제

- **Helm 충돌(D)**: 다른 담당자가 `kubectl patch`로 바꿔 둔 값(배포 방식 `Recreate`, 저장소 `existingClaim: grafana-data-local`)이 Helm 값과 달라 충돌. 같은 값을 넣고 `--force-conflicts`로 적용 → 값 파일에도 기록. 교훈: Helm으로 설치한 것은 `kubectl patch` 대신 값 파일로 바꾼다.
- **로컬 admin 로그인**: `auto_login` 때문에 기본 로그인 화면이 안 보임. 끄면 Keycloak 커스텀 화면 대신 Grafana 기본 화면이 나와서, 켜 둔 채 `/grafana-admin` 짧은 주소를 만듦.
- **SonarQube Quality Gate(jenkins-37)**: 끝 슬래시를 지우는 정규식 `/\/+$/`가 "느린 정규식"으로 걸림 → 반복문(`trimTrailingSlash`)으로 바꾸고 테스트 추가.

## 확인 (12-18)

- VPN 밖 `/grafana/` 404, VPN 안 `/grafana/api/health` ok
- VPN 안 `https://aimw.duckdns.org/grafana/` → Keycloak → Grafana(Viewer)
- `http://grafana.aim.internal/` → 301 새 주소
- 관리자 페이지 `/admin/monitoring` 두 탭 표시 (jenkins-38)

되돌리기: `helm rollback monitoring <이전 REVISION> -n monitoring`, aim-deploy 커밋 revert 후 프론트 재시작, `nginx/aim-internal.conf` revert 후 `proxy.yml`.
