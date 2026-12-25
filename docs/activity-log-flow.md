# 사용자 활동 기록이 남는 과정

예: 12-19 19:25, 로그인한 사용자가 Set test에서 이미지·CSV를 업로드 → 작업 기록에 `업로드·추론 / #331` 한 줄.

한 줄 요약: **API용 토큰을 새로 만든 게 아니라, 로그인할 때 Keycloak이 준 "로그인 토큰"을 요청에 같이 보내고, 백엔드가 그 토큰에서 사용자 번호(UUID)만 꺼내 기록한다.** 요청을 막지는 않는다.

## 전체 순서

| # | 어디서 | 파일 | 하는 일 |
|---|---|---|---|
| 1 | 브라우저 | frontend/src/auth/session.js `initAuth()` | 로그인. Keycloak이 로그인 토큰(JWT)을 줌, 브라우저 메모리에 보관 |
| 2 | 브라우저 | session.js `authFetch()` | 요청 보낼 때 `Authorization: Bearer <토큰>` 헤더를 붙임 |
| 3 | 브라우저 | frontend/src/aim-ui/pages/ManualInputPage.jsx `predict()` | 업로드 버튼 → `POST /api/measurements/auto-predict`를 authFetch로 보냄 |
| 4 | 백엔드 | backend/app/services/activity_log.py `ActivityLogMiddleware` | 모든 요청이 먼저 지나는 곳. 기록 대상인지 보고, 응답이 끝나면 기록 시작 |
| 5 | 백엔드 | backend/app/api/routers/auto_prediction.py `_note_upload()` | 실제 업로드 처리 중에 추론 번호·파일 이름·크기를 미들웨어에 넘김 |
| 6 | 백엔드 | activity_log.py `write()` → `actor_id_from()` | 토큰 검사 → UUID 꺼냄, 작업 이름·결과·IP 정리 |
| 7 | 백엔드 | backend/app/services/audit_log.py `record()` | MySQL `audit_logs` 표에 INSERT |
| 8 | 백엔드 | backend/app/api/routers/admin_audit.py + services/user_names.py | 관리자가 화면을 열면 표를 읽고, UUID를 Keycloak에 물어 아이디로 바꿈 |
| 9 | 브라우저 | frontend/src/aim-ui/components/AdminAudit.jsx | 표로 표시 |

## 1. 로그인, 토큰 보관 — `frontend/src/auth/session.js`

```js
export async function initAuth() {
  const kc = new Keycloak(settings);
  await kc.init({ onLoad: "check-sso", pkceMethod: "S256", ... });
  keycloak = kc;          // 토큰은 이 객체 안(브라우저 메모리)에 있음
}
```

- 토큰 안에는 `sub`(사용자 UUID), `preferred_username`(아이디), 역할(aim-user 등), 만료 시각이 들어 있고 Keycloak이 서명함.
- localStorage나 쿠키에 따로 저장하지 않음.

## 2. 요청에 토큰 붙이기 — `session.js authFetch()`

```js
export async function authFetch(input, options = {}) {
  const token = await getAccessToken();      // 만료 30초 전이면 새로 받음(updateToken(30))
  if (!token) return fetch(input, options);  // 로그인 안 했으면 그냥 보냄 → 기록은 "익명"
  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return fetch(input, { ...options, headers });
}
```

- 원래 `fetch`였던 대시보드 쓰기 요청 5곳을 `authFetch`로 바꿈(업로드, 재추론, 재생 추론, 알림 확인, 전체 재생 시작).

## 3. 업로드 버튼 — `ManualInputPage.jsx predict()`

```js
response = await authFetch(new URL(path, API_BASE), {   // path = "/api/measurements/auto-predict"
  credentials: "same-origin", ...options, signal: controller.signal,
});
```

## 4. 백엔드 입구 — `backend/app/services/activity_log.py`

`app/main.py`의 `app.add_middleware(ActivityLogMiddleware)`로 등록. 모든 요청이 라우터보다 먼저 여기를 지남.

```python
async def __call__(self, scope, receive, send):
    if scope["type"] != "http" or classify(scope["method"], scope["path"]) is None:
        await self.app(scope, receive, send)    # 기록 대상 아니면 그냥 통과
        return
    ...
    await self.app(scope, receive, send_wrapper)  # 실제 업로드 처리(본문은 읽지 않음)
    # 응답이 끝난 뒤 별도 스레드에서 기록 → 업로드 속도에 영향 없음
    asyncio.to_thread(_safe_write, method, path, status, headers.get("authorization"), source_ip, upload)
```

기록할지, 작업 이름은 무엇인지는 `ACTIONS`·`SKIP` 표로 정함.

```python
ACTIONS = [
    ("POST", r"^/api/measurements/auto-predict$", "measurement.upload"),       # 업로드·추론
    ("POST", r"^/api/measurements/(?P<id>\d+)/retry$", "measurement.retry"),   # 재시도
    ("POST", r"^/api/measurements/(?P<id>\d+)/replay-predict$", "measurement.replay"),
    ...
]
SKIP = ... /api/admin/, 프로그램용 API, /api/sensors/cutting-segment(구간 지정),
       /api/measurements/iot-batches(IoT 장치, 12-20) ...
```

- GET(조회)은 기록 안 함. 관리자 API(`/api/admin/`)는 승인·거절 코드에서 따로 기록.
- (12-20) 로그인 토큰이 없는 "기타"(`api.other`) 쓰기는 기록 안 함. 이름 있는 작업(업로드·재시도 등)은 익명이어도 남김.
- (12-20) 예전에 쌓인 토큰 없는 "기타"는 DB엔 두고 작업 기록 **목록에서만 숨김** (`audit_log.py list_logs()`). 결과 칸은 배지 없이 글자로 표시.

## 5. 추론 번호·파일 정보 — `backend/app/api/routers/auto_prediction.py`

```python
_note_upload(request, image, sensor_csv)                 # 저장 전 실패해도 파일 정보는 남게
measurement = await create_measurement(image=image, sensor_csv=sensor_csv)
_note_upload(request, image, sensor_csv, measurement_id)  # 331
```

`request.state.audit_upload`에 `{"measurement_id": 331, "image": [이름, 크기], "sensor": [...]}`를 넣어 두면 미들웨어가 응답 뒤에 꺼내 씀.

## 6. 누가, 무엇을, 어디서 — `activity_log.py write()`

```python
def actor_id_from(authorization):
    if not authorization or not authorization.lower().startswith("bearer "):
        return None                                   # 토큰 없음 → 익명
    user = get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=...))
    return user["id"]                                 # 토큰의 sub = 사용자 UUID
    # 검사 실패(만료·위조)도 None → 익명. 요청은 이미 끝났으므로 막지 않음
```

토큰 검사(`backend/app/core/auth.py get_current_user()`):
- Keycloak 공개키(JWKS)로 서명 확인, 발급자(`KEYCLOAK_ISSUER`)·대상(`aim-backend`)·만료 확인, `azp`가 `aim-frontend`인지 확인.
- 통과하면 `claims["sub"]` = UUID.

나머지 값:

| 값 | 정하는 방법 |
|---|---|
| 작업(action) | 위 `ACTIONS` 표 → `measurement.upload` |
| 결과(result) | 응답 코드: 200~399 success, 401·403·429 denied, 그 외 failed |
| 대상 | 업로드는 추론 번호(331), 재시도·재생은 주소의 번호 |
| detail | 업로드는 `{"http": 201, "image": [이름, 크기], "sensor": [이름, 크기]}` |
| 출발지 IP | `X-Forwarded-For` 첫 주소(server-lb가 붙여 줌), 없으면 직접 연결 주소 |

## 7. 저장 — `backend/app/services/audit_log.py record()`

```python
cursor.execute("INSERT IGNORE INTO audit_logs (created_at, actor_type, actor_id, ...) VALUES (...)", (...))
```

- 저장 실패해도 예외를 삼키고 로그만 남김 → 업로드는 정상 처리.

`audit_logs` 표(`backend/migrations/20261218_audit_logs.sql`)에 들어간 값 예:

| 컬럼 | #331 예 |
|---|---|
| created_at | 2026-12-19 10:25:xx (UTC, 화면에서 한국 시간으로) |
| actor_type | user |
| actor_id | 5f0c2a9e-…(UUID) |
| actor_name | NULL (아이디는 저장 안 함) |
| action | measurement.upload |
| target_type / target_id | measurement / 331 |
| result | success |
| detail | {"http": 201, "image": [...], "sensor": [...]} |
| source_ip | 59.11.x.x 또는 10.10.1.77(VPN) |

- 보관: 1년 지나면 `run_retention_worker()`가 하루 한 번 삭제(`AUDIT_RETENTION_DAYS`).

## 8. 관리자 화면 조회 — `admin_audit.py`, `user_names.py`

```python
@router.get("")                                   # GET /api/admin/audit-logs (aim-admin만)
def list_audit_logs(...):
    logs = audit_log.list_logs(limit=limit, action=action, actor_type=actor_type)
    user_names.fill_names(logs)                   # UUID → 아이디
    return {"logs": logs}
```

- `list_logs()`: 표를 최신순으로 읽고, `source_ip`가 VPN 서버 주소면 `via_vpn: true`. 주소는 환경 변수 `AUDIT_VPN_SOURCE_IPS`에서 읽고, 없으면 10.10.1.77 하나다. **VPN Secondary(10.10.1.101)로 들어온 기록은 지금 "(VPN)" 표시가 붙지 않는다**([vpn-ha.md](vpn-ha.md) 10장).
- `user_names.resolve()`: aim-backend 서비스 계정으로 Keycloak `GET /users/{UUID}` → `username`. 5분 캐시, 한 번에 최대 50명. 탈퇴·실패는 None.
- 서비스 계정에 realm-management `view-users` 권한이 필요(없으면 403 → 아이디 대신 UUID 앞 8자리).

## 9. 화면 — `frontend/src/aim-ui/components/AdminAudit.jsx`

- `adminApi.listAudit()` → `auditList()`(frontend/src/utils/auditLogs.js)로 정리 → 표.
- 처리자: 아이디, 없으면 UUID 앞 8자리, 토큰 없던 요청은 "익명".
- 출발지: `59.11.x.x` / VPN이면 `10.10.1.77 (VPN)`. 12-24부터 화면에서는 이 칸을 숨겼다. DB에는 그대로 남는다.
- 대상 `#331`을 누르면 `GET /api/admin/measurements/331`로 추론 상세 팝업.

## 자주 받는 질문

| 질문 | 답 |
|---|---|
| API 토큰을 따로 만든 건가? | 아니다. Keycloak 로그인 토큰을 그대로 보낸다 |
| 토큰 없으면 막나? | 막지 않는다. 익명으로 기록된다(API 보호는 보류 결정) |
| 아이디·이메일이 DB에 있나? | 없다. UUID만. 아이디는 볼 때 Keycloak에서 조회 |
| 업로드가 느려지나? | 아니다. 응답이 끝난 뒤 별도 스레드에서 기록 |
| 기록이 실패하면? | 업로드는 그대로 성공, 백엔드 로그에 `audit log write failed` |

## 부록. 상세 팝업의 "추론 번호"는 어느 테이블? (12-21)

| 화면 / 이름 | 테이블 | 내용 |
|---|---|---|
| 추론 번호 (예: #814) | `measurements.id` | 업로드 1건 = 1줄. 파일 이름·크기, 처리 상태. MLflow run 번호 **아님** |
| 판정, 마모량(µm), 모델 이름·버전 | `predictions` (`measurement_id`로 연결) | 추론 결과. 조회 코드 `backend/app/api/routers/admin_measurements.py` |
| (참고) MLflow | - | 모델 이름·버전만 제공 |
| (참고) 추론 큐 (`SKIP LOCKED`) | `monitoring_inference_runs` | Set 1~8 재생 추론용. 업로드 추론과 **다른 표** |

직접 보기 (k8s-control에서 mysql-0 접속 후 mysql 프롬프트):
```sql
SELECT * FROM measurements WHERE id=814\G
SELECT * FROM predictions WHERE measurement_id=814\G
```
