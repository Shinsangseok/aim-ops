# 관리자 페이지 모니터링 (Grafana iframe, 2026-12-18)

관리자 페이지 `https://aimw.duckdns.org/admin/monitoring`에 Grafana 대시보드 두 개(추론 모니터링, 배포 흐름)를 iframe으로 넣는다.

```
브라우저(VPN) → server-lb(/grafana는 VPN만) → Envoy → 프론트 nginx /grafana/ → monitoring-grafana:80
```

## 왜 같은 주소 아래(/grafana/)인가

| 방식 | 문제 |
|---|---|
| `http://grafana.aim.internal` 그대로 iframe | HTTPS 페이지 안의 HTTP iframe은 브라우저가 막음(mixed content) |
| 별도 HTTPS 도메인 | 다른 사이트라 쿠키(SameSite)·SSO가 iframe 안에서 깨지기 쉬움, 인증서 필요 |
| **같은 사이트 `/grafana/`** | 같은 출처: 쿠키·Keycloak 로그인 그대로, 인증서 추가 없음. 차단은 `/admin`과 같은 server-lb 규칙 |

## 바뀌는 곳

| 위치 | 내용 |
|---|---|
| server-lb `aim-admin-guard.conf` | `/grafana` VPN 출발지만 (이 저장소, `lb.yml`) |
| aim-deploy `config/default.conf` | 프론트 nginx `/grafana/` → `monitoring-grafana.monitoring` (접두어 떼고 전달) |
| aim-deploy `monitoring/grafana-sso-values.yaml` | `root_url https://aimw.duckdns.org/grafana/`, `allow_embedding`, `auto_login` (Helm) |
| Keycloak `aim-grafana` 클라이언트 | Redirect URI에 `https://aimw.duckdns.org/grafana/login/generic_oauth` 추가 |
| 프론트 | 관리자 메뉴 "모니터링", 대시보드 uid 고정(`src/admin/grafanaConfig.js`) |

권한: Grafana는 Keycloak `aim-admin`만 Viewer(그 외 로그인 거부). iframe 안에서도 같은 규칙.

되돌리기: `helm rollback monitoring <이전 REVISION> -n monitoring`, aim-deploy 커밋 revert 후 프론트 재시작. 기존 `http://grafana.aim.internal`(NodePort)은 그대로 둔다.
