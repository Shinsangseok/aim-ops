#!/usr/bin/env bash
# 개발자 피어 추가 → 클라이언트 설정 파일 생성
# 사용: sudo bash wg-add-peer.sh <이름>      예) sudo bash wg-add-peer.sh kim
set -euo pipefail

# ===== 환경에 맞게 수정 =====
ENDPOINT="vpn-aimw.duckdns.org:51820"   # 또는 WireGuard VM의 FIP:51820
VPC_CIDR="10.10.0.0/16"                 # 클라이언트가 VPN으로 보낼 대역(Split Tunnel)
VPN_PREFIX="10.99.0"                    # VPN 대역 앞 세 자리
DNS_SERVER=""                           # BIND9 준비 후 IP 입력(예: 10.0.20.53). 비우면 DNS 설정 안 함
# ===========================

NAME="${1:-}"; [[ "$NAME" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo "사용: $0 <이름(영문·숫자)>"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "root로 실행하세요"; exit 1; }
CONF=/etc/wireguard/wg0.conf; DIR=/etc/wireguard/clients; umask 077
grep -q "^# peer: ${NAME}$" "$CONF" && { echo "이미 있는 이름: $NAME"; exit 1; }

# 비어 있는 다음 IP (.2 ~ .254)
for i in $(seq 2 254); do grep -q "AllowedIPs = ${VPN_PREFIX}.${i}/32" "$CONF" || { IP="${VPN_PREFIX}.${i}"; break; }; done
[ -n "${IP:-}" ] || { echo "남은 IP 없음"; exit 1; }

PRIV=$(wg genkey); PUB=$(echo "$PRIV" | wg pubkey); PSK=$(wg genpsk)
printf '\n# peer: %s\n[Peer]\nPublicKey = %s\nPresharedKey = %s\nAllowedIPs = %s/32\n' "$NAME" "$PUB" "$PSK" "$IP" >> "$CONF"
# 재시작 없이 반영(접속 중인 다른 개발자 유지)
wg syncconf wg0 <(wg-quick strip wg0)

{
  echo "[Interface]"
  echo "PrivateKey = $PRIV"
  echo "Address = ${IP}/32"
  [ -n "$DNS_SERVER" ] && echo "DNS = ${DNS_SERVER}"
  echo "MTU = 1420"
  echo
  echo "[Peer]"
  echo "PublicKey = $(cat /etc/wireguard/server.pub)"
  echo "PresharedKey = $PSK"
  echo "Endpoint = ${ENDPOINT}"
  echo "AllowedIPs = ${VPC_CIDR}, ${VPN_PREFIX}.0/24"
  echo "PersistentKeepalive = 25"
} > "${DIR}/${NAME}.conf"

echo "추가됨: ${NAME} → ${IP}"
echo "클라이언트 파일: ${DIR}/${NAME}.conf  (개인 키 포함: 본인에게만 전달, Git·메신저 단체방 금지)"
