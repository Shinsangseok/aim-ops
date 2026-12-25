# Keycloak 주소 (2026-12-17 확정)

> 운영 방법(콘솔 접속, 탈퇴, 이벤트 IP, 반영 절차)은 [keycloak-ops.md](keycloak-ops.md), DB는 [keycloak-db.md](keycloak-db.md)에 있다.

## 세 주소의 관계
- `/login`: 프론트(React)의 로그인 입구. 들어오면 Keycloak 로그인 화면으로 보내고, 로그인 후 원래 페이지로 돌아온다.
- `/keycloak`: Keycloak 자체의 주소(`KC_HTTP_RELATIVE_PATH=/keycloak`). 로그인 화면·토큰 발급은 `/keycloak/realms/aim/...`.
- `/keycloak/admin/`: Keycloak 관리 콘솔. 콘솔 안쪽 `/admin/` 은 Keycloak이 정한 경로라 바꿀 수 없다. VPN에서 `/keycloak` 만 입력해도 콘솔로 이동.

## 접근 범위 (공개: realms·resources / VPN 전용: admin·master)
| 주소 | 내용 | VPN 밖 | VPN 안 |
|---|---|---|---|
| `/keycloak/realms/aim/...` | 로그인 화면, 토큰 | 열림 | 열림 |
| `/keycloak/resources/...` | 로그인 화면의 CSS·이미지 | 열림 | 열림 |
| `/keycloak/admin/` | 관리 콘솔 | 404 | 열림 |
| `/keycloak/realms/master` | 관리자 로그인 영역 | 404 | 열림 |

12-17 확인: VPN 밖에서 issuer 정상, `/keycloak/admin/`·`/keycloak/realms/master` 404.

```
VPN 끔: 인터넷 → server-lb → /keycloak/realms/, /keycloak/resources/ 만 통과 → Envoy → Keycloak
VPN 켬: 내부 DNS → 10.10.1.200(server-lb 대표 주소) → server-lb (출발지 10.10.1.77) → /keycloak 전체 통과 → 관리 콘솔
```
막는 곳은 server-lb(`server-lb/aim-admin-guard.conf`). 관리자 페이지(`/admin`)와 같은 방식(`docs/admin-access.md`). 공개 경로는 Keycloak 문서 권장(realms, resources)만.

## 경로 변경 기록 (`/login` → `/keycloak`, 12-18 완료)

| 설정 | 이전 | 지금 |
|---|---|---|
| `KC_HTTP_RELATIVE_PATH` | `/login` | `/keycloak` |
| `KC_HOSTNAME` | `https://aimw.duckdns.org/login` | `https://aimw.duckdns.org/keycloak` |
| Issuer | `.../login/realms/aim` | `https://aimw.duckdns.org/keycloak/realms/aim` |
| 내부 URL | `https://keycloak.security.svc.cluster.local:8443/login` | `.../8443/keycloak` |
| HTTPRoute | PathPrefix `/login` | PathPrefix `/keycloak` (`/login`은 프론트로) |

바꾸지 않은 것: `KC_PROXY_HEADERS=xforwarded`, realm `aim`, `aim-frontend`(Public, PKCE S256, Redirect `https://aimw.duckdns.org/*`, Web origins `https://aimw.duckdns.org`). Post logout redirect URI도 `https://aimw.duckdns.org/*` 필요.

확인: `https://aimw.duckdns.org/keycloak/realms/aim/.well-known/openid-configuration` 200, `issuer` 값이 위 Issuer와 같은지.

## 인프라 쪽 설정
- server-lb 두 대: `server-lb/aim-admin-guard.conf`의 `/keycloak` 줄 (`lb.yml`, 12-17 적용)
- DNS·server-ci는 바꾼 것 없음. 관리 콘솔은 split DNS로 VPN에서 열린다.

확인
- VPN 끔: `/keycloak/realms/aim/.well-known/openid-configuration` 200, `/keycloak/admin/`·`/keycloak/realms/master`(슬래시 유무 모두) 404, `/login` 200(프론트)
- VPN 켬: `/keycloak/admin/` 관리 콘솔 열림

## 공개 경로 연결 (12-18 완료)
처음에는 `/keycloak`으로 가는 HTTPRoute가 없어 프론트 라우트(`/`)가 받았다. 아래를 만들어 해결했다.

만든 것 (원본: aim-deploy `auth/`, Argo CD 앱 `aim-keycloak`)
| 리소스 | 파일 | 역할 |
|---|---|---|
| HTTPRoute `keycloak-route` (security) | `auth/keycloak-http-route.yaml` | `aimw.duckdns.org` + `/keycloak` → `keycloak:8443` |
| BackendTLSPolicy `keycloak-backend-tls` (security) | `auth/keycloak-backend-tls-policy.yaml` | Envoy → Keycloak HTTPS, `keycloak-ca`로 검증 |

- 12-17 수동 apply로 먼저 연결 → aim-deploy에 같은 내용을 넣고 Argo sync로 인계. 수정은 aim-deploy에서.
- Argo sync 확인 후 이 저장소의 `k8s/keycloak-route.yaml` 삭제 (원본은 aim-deploy 하나).
- 공개 범위 제한은 server-lb(`server-lb/aim-admin-guard.conf`). 경로를 좁히면 VPN 관리 콘솔이 안 열리므로 `/keycloak` 하나로 둔다.

## keycloak.aim.internal 을 쓰지 않은 이유
관리 콘솔은 브라우저 암호화 기능(Web Crypto) 때문에 HTTPS에서만 동작한다. `*.aim.internal`은 아직 HTTP라 콘솔이 빈 화면이 된다.
