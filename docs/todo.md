# 작업 현황 / TODO

## 완료 (2026-12-14)
- [x] server-vpn 생성 (Rocky 9, Service-public, FIP), sg-vpn (UDP 51820 전체, TCP 22 Bastion 사설 IP만)
- [x] DuckDNS `vpn-aimw.duckdns.org` → server-vpn FIP
- [x] `wg-server-setup.sh` 실행: wg0 `10.99.0.1/24`, IP 포워딩, NAT(masquerade)
- [x] 첫 피어 발급(`10.99.0.2`), Windows 클라이언트 연결, 핸드셰이크 확인
- [x] VPN → VPC 도달 확인, VPN 경유 관리 SSH 확인 (V1·V2·V3·V9)
- [x] 작업용 임시 SSH 규칙 정리 (sg-vpn, sg-bastion)
- [x] server-ci 도구 상태 조사
- [x] 팀원용 안내 문서 `docs/onboarding.md`

## server-ci 조사 결과 (2026-12-14)
| 도구 | 상태 | 문제 |
|---|---|---|
| Gitea (`gitea_server_1`) | 컨테이너 있음, 정지 | 포트가 `127.0.0.1:3000`, `127.0.0.1:2222`에만 바인딩 → VPC에서 접근 불가 |
| Jenkins (`jenkins` 외 테스트 2개) | 컨테이너 있음, 정지 | 8080이 호스트에 공개되지 않음 |
| Zot, SonarQube | 없음 | 설치 위치 미정 |
| 공통 | 자동 시작 설정 없음 | 매일 18시 VM 정지 → 아침에 컨테이너가 안 뜸 |

## 팀 확인 필요
- [ ] Gitea 바인딩 변경 가능 여부 (`127.0.0.1` → `10.10.2.12`). 불가하면 nginx 리버스 프록시
- [ ] Jenkins 웹 포트 공개 여부, 실제 사용하는 컨테이너
- [ ] Zot, SonarQube 설치 위치 (server-ci / k8s)
- [ ] 컨테이너 자동 시작 (`--restart=always` + `systemctl enable podman-restart`)
- [ ] Object Storage 정체 (자체 설치 MinIO / NHN 관리형)
- [ ] VDI 위치 (VPC 안이면 sg-ci·DNS 설정 필요)

## 남은 작업
- [ ] 도구 준비 후 sg-ci에 `원격: sg-vpn` → 도구 포트 허용 → V4 완료
- [ ] V5 (Split Tunnel), V6 (피어 삭제), V7 (미등록 키 차단), V8 (재부팅 후 자동 복구)
- [x] Ansible 플레이북 작성·테스트 (`ansible/`, 테스트 환경에서 기존 키 유지·멱등·추가/삭제 확인)
- [ ] server-vpn에서 Ansible 실제 적용 (`--check --diff` → 적용 → 재실행 `changed=0`)
- [ ] server-ci 앞 nginx 리버스 프록시 (팀 동의 후, 도구 바인딩 변경 없이 이름으로 접속)
- [ ] BIND9 (`*.aim.internal`) 설치 → 저장소 `dns/`, 클라이언트 `DNS_SERVER` 설정
- [ ] CoreDNS: `aim.internal` → BIND9 조건부 전달
- [ ] 내부 HTTPS 방식 결정 (내부 CA / 우선 http)
- [ ] 팀원 피어 발급 및 1:1 전달
- [ ] 다이어그램 정리: 검은 박스 예시 IP, `*.example.com` 라벨, 외부 개발자 경로(VPN 경유), Bastion 추가

## 운영 메모
- 학원 규칙: 18시 이후 VM 정지. server-vpn은 `wg-quick@wg0` enabled 상태라 시작만 하면 VPN 자동 복구
- 관리 접속: VPN 연결 → `ssh rocky@10.10.1.77` (공인 IP가 바뀌어도 SG 수정 불필요)
