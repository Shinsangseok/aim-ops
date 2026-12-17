# Keycloak 주소 (2026-12-17 확정)

| 주소 | 무엇 | 누가 |
|---|---|---|
| `https://aimw.duckdns.org/login` | 프론트의 로그인 입구. 누르면 Keycloak 로그인 화면으로 이동 | 모두 |
| `https://aimw.duckdns.org/keycloak/realms/...` | Keycloak 로그인 화면 (자동으로 거쳐 감) | 모두 |
| `https://aimw.duckdns.org/keycloak/admin/` | Keycloak 관리 콘솔 | VPN만 |

```
VPN 끔: 인터넷 → server-lb → /keycloak/realms/, /keycloak/resources/ 만 통과 → Envoy → Keycloak
VPN 켬: server-dns → 10.10.1.52 → server-lb (출발지 10.10.1.77) → /keycloak 전체 통과 → 관리 콘솔
```
관리자 페이지(`/admin`)와 같은 방식(`docs/admin-access.md`). 공개 경로는 Keycloak 문서 권장(realms, resources)만. 관리자 로그인 realm `master`는 VPN만.

## Keycloak 담당에게 변경 요청 (현재 `/login` → `/keycloak`)

| 설정 | 지금 | 변경 |
|---|---|---|
| `KC_HTTP_RELATIVE_PATH` | `/login` | `/keycloak` |
| `KC_HOSTNAME` | `https://aimw.duckdns.org/login` | `https://aimw.duckdns.org/keycloak` |
| Issuer | `.../login/realms/aim` | `https://aimw.duckdns.org/keycloak/realms/aim` |
| 내부 URL | `https://keycloak.security.svc.cluster.local:8443/login` | `.../8443/keycloak` |
| HTTPRoute | PathPrefix `/login` | PathPrefix `/keycloak` (`/login`은 프론트로) |

그대로: `KC_PROXY_HEADERS=xforwarded`, realm `aim`, `aim-frontend`(Public, PKCE S256, Redirect `https://aimw.duckdns.org/*`, Web origins `https://aimw.duckdns.org`). Post logout redirect URI도 `https://aimw.duckdns.org/*` 필요.

확인: `https://aimw.duckdns.org/keycloak/realms/aim/.well-known/openid-configuration` 200, `issuer` 값이 위 Issuer와 같은지.

## 인프라 작업
1. server-lb: `server-lb/aim-admin-guard.conf` 에 `/keycloak` 줄 (이 파일). server-dns에서 `lb.yml` `--check --diff` → 실행. 지금 `/keycloak`을 쓰는 곳이 없어 미리 넣어도 영향 없음.
2. DNS·server-ci 변경 없음. 관리 콘솔은 split DNS로 VPN에서 이미 열린다.

확인 (Keycloak 변경 후)
- VPN 끔: `/keycloak/realms/aim/.well-known/openid-configuration` 200, `/keycloak/admin/`·`/keycloak/realms/master`(슬래시 유무 모두) 404, `/login` 200(프론트)
- VPN 켬: `/keycloak/admin/` 관리 콘솔 열림

## 공개 경로 연결 (12-17 확인: 없음)
`/keycloak/realms/aim` 이 프론트 index.html(200)을 돌려줌 → `/keycloak` 으로 가는 HTTPRoute가 없어 기존 프론트 라우트(`/`)가 받는다.

만든 것 (`k8s/keycloak-route.yaml`, 수동 apply)
| 리소스 | 위치 | 역할 |
|---|---|---|
| HTTPRoute `keycloak-route` | security | `aimw.duckdns.org` + `/keycloak` → `keycloak:8443` (Gateway https 리스너가 security 허용) |
| BackendTLSPolicy `keycloak-backend-tls` | security | Envoy → Keycloak HTTPS, `keycloak-ca`로 인증서 검증 |

- 담당: 사용자(백엔드·프론트 연결 담당). Keycloak 담당에게는 이 두 이름을 우리가 관리한다고 공유.
- Argo CD `aim-keycloak`은 수동 sync·자동 prune 없음. 추적 표시 없는 리소스는 건드리지 않는다.

## keycloak.aim.internal 을 쓰지 않은 이유
관리 콘솔은 브라우저 암호화 기능(Web Crypto) 때문에 HTTPS에서만 동작한다. `*.aim.internal`은 아직 HTTP라 콘솔이 빈 화면이 된다.
