#!/bin/sh
# Ansible이 관리 (ansible/vpn-ha.yml). Keepalived가 몇 초마다 실행한다. 읽기만 한다.
# 이 서버의 WireGuard가 일할 수 있는 상태인지 본다. 0이 아닌 값으로 끝나면 "일 못 함"
#   → 이 서버의 우선순위가 내려가고 다른 서버가 대표 주소를 가져간다
IF="${1:-wg0}"
[ -e "/sys/class/net/$IF" ] || exit 1                                   # WireGuard 장치가 있는가
f=$(cat "/sys/class/net/$IF/flags" 2>/dev/null) || exit 1
[ $(( f & 1 )) -eq 1 ] || exit 1                                        # 켜져 있는가
[ "$(cat /proc/sys/net/ipv4/ip_forward 2>/dev/null)" = "1" ] || exit 1  # 받은 통신을 안쪽으로 넘길 수 있는가
/usr/sbin/nft list table ip wgnat 2>/dev/null | grep -q masquerade || exit 1   # 출발지 주소를 바꾸는 규칙이 있는가
exit 0
