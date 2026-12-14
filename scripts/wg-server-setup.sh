#!/usr/bin/env bash
# WireGuard VPN Gateway 설치 (Rocky 9, root로 실행)
# 사용: sudo bash wg-server-setup.sh
set -euo pipefail

# ===== 환경에 맞게 수정 =====
VPN_CIDR="10.99.0.0/24"      # VPN 클라이언트 대역 (VPC와 겹치면 안 됨)
VPN_SERVER_IP="10.99.0.1"    # wg0 주소
WG_PORT="51820"              # 보안 그룹에 UDP 이 포트 허용
WAN_IF="$(ip -4 route show default | awk '{print $5; exit}')"   # VPC 쪽 NIC (보통 eth0)
# ===========================

[ "$(id -u)" = 0 ] || { echo "root로 실행하세요"; exit 1; }
echo "[1/5] 패키지 설치"
dnf install -y wireguard-tools nftables >/dev/null

echo "[2/5] IP 포워딩"
echo 'net.ipv4.ip_forward = 1' > /etc/sysctl.d/99-wireguard.conf
sysctl -q -p /etc/sysctl.d/99-wireguard.conf

echo "[3/5] 서버 키"
umask 077; mkdir -p /etc/wireguard/clients
[ -f /etc/wireguard/server.key ] || wg genkey > /etc/wireguard/server.key
wg pubkey < /etc/wireguard/server.key > /etc/wireguard/server.pub

echo "[4/5] wg0.conf"
if [ ! -f /etc/wireguard/wg0.conf ]; then
cat > /etc/wireguard/wg0.conf <<CONF
[Interface]
Address = ${VPN_SERVER_IP}/${VPN_CIDR#*/}
ListenPort = ${WG_PORT}
PrivateKey = $(cat /etc/wireguard/server.key)
# VPN 클라이언트 → VPC 트래픽을 이 VM의 사설 IP로 바꿔 보냄(SNAT).
# 그래서 VPC 라우팅 테이블을 고치지 않아도 응답이 돌아온다.
PostUp   = nft add table ip wgnat; nft add chain ip wgnat post '{ type nat hook postrouting priority 100; }'; nft add rule ip wgnat post ip saddr ${VPN_CIDR} oifname "${WAN_IF}" masquerade
PostDown = nft delete table ip wgnat
CONF
else
  echo "  wg0.conf가 이미 있어 그대로 둡니다(피어 보존)"
fi
chmod 600 /etc/wireguard/wg0.conf

echo "[5/5] 방화벽과 서비스"
if systemctl is-active -q firewalld; then
  firewall-cmd -q --permanent --add-port=${WG_PORT}/udp
  firewall-cmd -q --permanent --zone=trusted --add-interface=wg0
  firewall-cmd -q --permanent --add-masquerade
  firewall-cmd -q --reload
fi
systemctl enable -q --now wg-quick@wg0
systemctl restart wg-quick@wg0

echo
echo "완료: wg0 $(ip -4 -br addr show wg0 | awk '{print $3}'), UDP ${WG_PORT}, 출구 NIC ${WAN_IF}"
echo "서버 공개키: $(cat /etc/wireguard/server.pub)"
echo "다음: sudo bash scripts/wg-add-peer.sh <개발자이름>"
