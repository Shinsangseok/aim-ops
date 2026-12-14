# 검증 기록

키, 실제 FIP, 개인 IP는 가리고 기록한다.

| # | 항목 | 명령 | 기대 결과 | 결과 | 일시 |
|---|---|---|---|---|---|
| V1 | 서버 기동 | `sudo systemctl is-active wg-quick@wg0` | `active` | | |
| V2 | 포트 대기 | `sudo ss -ulnp \| grep 51820` | UDP 51820 LISTEN | | |
| V3 | 클라이언트 연결 | `sudo wg show` | `latest handshake` 표시 | | |
| V4 | 내부 접근 | (PC) `ping <도구 VM 사설 IP>` | 응답 | | |
| V5 | Split Tunnel | (PC) 일반 사이트 접속 | VPN 없이도 정상 | | |
| V6 | 피어 삭제 | `wg-del-peer.sh <이름>` 후 재연결 | 핸드셰이크 실패 | | |
| V7 | 키 미등록 접속 차단 | 등록 안 된 키로 연결 | 응답 없음 | | |
