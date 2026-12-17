# Keycloak용 MySQL 준비 (2026-12-17 완료)

공용 MySQL(k8s `cnc-wearpoint` / `mysql-0`, 8.4.13)에 Keycloak DB를 **추가만** 했다.
전역 `require_secure_transport`(OFF), 기존 계정(`cnc_user`), 기존 DB는 그대로.

| # | 요청 | 결과 |
|---|---|---|
| 1 | `keycloak` DB | 생성 (utf8mb4) |
| 2 | 전용 계정, `keycloak.*`만 권한 | `keycloak`@`%`, 최대 연결 30 |
| 3 | `REQUIRE SSL` | `ssl_type=ANY`, SSL 없이 접속 시 거부 확인 |
| 4 | SAN 서버 인증서 | 기존 CA로 서명, RELOAD TLS, VERIFY_IDENTITY 접속 확인 |
| 5 | CA 전달 | ConfigMap `security/mysql-ca` (키 `ca.pem`) |
| 6 | 백업 | 작업 전 수동 백업 + 자동 백업 CronJob (`k8s/mysql-backup.yaml`) |

## 확인한 것 (0단계)
- 인증서: MySQL이 12-15에 자동 생성한 것(데이터 폴더 `ca.pem`, `ca-key.pem`, `server-*.pem`). SAN 없음.
- 백엔드: `DB_SSL_ENABLED=0` → **MySQL에 TLS를 안 씀**. 서버 인증서를 바꿔도 영향 없음.
  단, 전역 `require_secure_transport`를 켜면 백엔드가 끊긴다. 켜지 말 것.
- 코드상 백엔드가 TLS를 켜도 `ssl_verify_cert=True`, `ssl_verify_identity=False` → CA만 같으면 통과. 그래서 CA는 그대로 두고 서버 인증서만 새로 서명했다.
- `max_connections` 151, 최고 사용 13. Keycloak 기본 연결 풀은 100개라 공용 DB를 다 쓸 수 있어 계정에 30개 제한.
- cert-manager 없음, 백업 CronJob 없음(작업 전 백업이 전혀 없었음).
- root 비밀번호는 Pod 환경변수 `MYSQL_ROOT_PASSWORD` 사용(`sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD"'`), 화면에 꺼내지 않음.

## 결과 값 (Keycloak 담당용)
- 주소: `mysql.cnc-wearpoint.svc.cluster.local:3306`, DB `keycloak`
- 계정: Secret `security/keycloak-db` (키 `username`, `password`)
- CA: ConfigMap `security/mysql-ca` (키 `ca.pem`)
- SAN: `mysql.cnc-wearpoint.svc.cluster.local`, `mysql-0.mysql.cnc-wearpoint.svc.cluster.local`, `mysql`
- 권장: `sslMode=VERIFY_IDENTITY`, `KC_DB_POOL_MAX_SIZE=20` (계정 제한 30)

## 인증서 교체 방법 (다음에 또 할 때)
k8s-control `~/mysql-tls`에서: 데이터 폴더의 `ca.pem`·`ca-key.pem`으로 새 서버 인증서 서명 → CA 키 사본 `shred` → Pod 안 기존 파일 `*.bak-YYYYMMDD` 백업 → `cat >`로 내용만 덮어쓰기(소유자·권한 유지) → `ALTER INSTANCE RELOAD TLS`.
- 재시작 없음. 새 연결부터 적용, 기존 연결 유지. 새 인증서가 잘못되면 RELOAD가 실패하고 기존 인증서 계속 사용.
- 파일은 PVC에 있어 Pod 재시작 후에도 유지(파일이 있으면 MySQL이 새로 만들지 않음).
- 만료: 825일(2029-03 경). 만료 전 같은 방법으로 재발급.
- CA 자체를 바꿀 때(cert-manager 등): TLS 쓰는 클라이언트에 새 CA를 **먼저 추가**(옛+새 묶음) → 서버 교체 → 옛 CA 제거.

되돌리기
```
k -n cnc-wearpoint exec mysql-0 -- sh -c 'cd /var/lib/mysql && cat server-cert.pem.bak-20261217 > server-cert.pem && cat server-key.pem.bak-20261217 > server-key.pem && mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -e "ALTER INSTANCE RELOAD TLS;" 2>/dev/null'
```
계정·DB 되돌리기(Keycloak이 쓰기 전만): `DROP USER 'keycloak'@'%'; DROP DATABASE keycloak;`

## 백업
- 작업 전 수동: k8s-control `~/backup/mysql-all-20261217.sql.gz` (909K, 권한 600)
- 자동: `k8s/mysql-backup.yaml` = 새 PVC `mysql-backup`(nfs-client 2Gi) + CronJob 매일 03:00 KST, `--all-databases`(keycloak 포함), 7일 보관. 완료 줄(`Dump completed`) 확인 후에만 파일 확정.
- 클라우드 종속 서비스(NHN Object Storage)·MinIO는 쓰지 않기로 함(사용자 결정 12-17).
- 한계: 백업과 DB 데이터가 같은 NFS 서버에 있다. NFS 서버가 망가지면 둘 다 잃는다. 중요한 시점엔 k8s-control로도 한 부 복사.
- `cnc-wearpoint`는 Argo CD 앱이 관리한다. 이 CronJob은 Argo CD 저장소 밖이라 Argo CD가 지우지는 않지만, 나중에 배포 저장소(aim-deploy)로 옮기는 게 맞다.

복구 (전체)
```
zcat <백업파일> | k -n cnc-wearpoint exec -i mysql-0 -- sh -c 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD"'
```
특정 DB만 복구할 때는 전체 복구 전에 따로 정하기(다른 서비스 데이터까지 덮어씀).

## 나중
- `root`@`%` 정리(어디서든 root 접속 가능), NetworkPolicy로 3306을 백엔드·Keycloak만 허용
- 복구 연습 1회
