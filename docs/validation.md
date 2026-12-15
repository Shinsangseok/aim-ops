# 검증 기록

키, 실제 FIP, 개인 IP는 가리고 기록한다.

| # | 항목 | 명령 | 기대 결과 | 결과 | 일시 |
|---|---|---|---|---|---|
| V1 | 서버 기동 | `sudo systemctl is-active wg-quick@wg0` | `active` | ✅ `active` | 2026-12-14 |
| V2 | 포트 대기 | `sudo ss -ulnp \| grep 51820` | UDP 51820 LISTEN | ✅ `0.0.0.0:51820`, `[::]:51820` | 2026-12-14 |
| V3 | 클라이언트 연결 | `sudo wg show` / 클라이언트 앱 | `latest handshake` 표시 | ✅ 핸드셰이크 12초 전, 송수신 확인 (Windows 클라이언트) | 2026-12-14 |
| V4 | 내부 접근 | (PC) `ping <도구 VM 사설 IP>` | 응답 | ⏳ 경로 확인: (PC, VPN) `ping 10.10.2.12` 응답, TTL 63(server-vpn 1홉 경유). sg-ci에 `ALL ICMP ← sg-vpn` 추가. Gitea가 `127.0.0.1`에만 바인딩되어 도구 포트는 바인딩 변경 후 확인 (`sg-vpn → 3000/2222` 추가 예정) | 2026-12-15 |
| V5 | Split Tunnel | (PC) 일반 사이트 접속 | VPN 없이도 정상 | | |
| V6 | 피어 삭제 | `wg-del-peer.sh <이름>` 후 재연결 | 핸드셰이크 실패 | | |
| V7 | 키 미등록 접속 차단 | 등록 안 된 키로 연결 | 응답 없음 | | |
| V8 | 재부팅 후 자동 복구 | VM 중지·시작 후 아무 조치 없이 클라이언트 연결 → `ping 10.10.1.77` | 응답 | ✅ 18시 정지 후 08:59:26 부팅, 08:59:32 systemd가 `wg-quick@wg0` 자동 시작, `active`. 서버 조치 없이 PC → server-ci ping 성공 (NAT도 자동 복구) | 2026-12-15 |
| V9 | VPN 경유 관리 SSH | (PC, VPN 연결) `ssh rocky@10.10.1.77` | 접속 (SG에 관리자 공인 IP 규칙 없이) | ✅ 접속 | 2026-12-14 |
| V10 | Ansible 멱등성 (실서버) | `sudo ansible-playbook -i ansible/inventory.ini ansible/site.yml` 2회 | 2회차 `changed=0`, VPN 접속 유지 | ✅ 1회차 `changed=3`(주석 반영·reload), 2회차 `changed=0`, VPN 경유 SSH 유지 | 2026-12-14 |

## 메모
- 이미지에 firewalld가 없어 방화벽 단계는 건너뜀. 접근 통제는 보안 그룹(sg-vpn)이 담당하고, NAT는 wg0의 PostUp(nftables)으로 적용됨 (`sudo nft list table ip wgnat`로 확인).
- `net.ipv4.ip_forward = 1` 확인.
- VPN으로 들어온 트래픽은 VM 안에서 풀리므로 보안 그룹은 UDP 51820만 검사한다. 그래서 VPN 연결 시 sg-vpn에 SSH 규칙을 추가하지 않아도 사설 IP로 관리 SSH가 된다 (V9).
