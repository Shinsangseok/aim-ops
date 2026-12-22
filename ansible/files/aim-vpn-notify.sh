#!/bin/sh
# Ansible이 관리 (ansible/vpn-ha.yml). Keepalived가 상태가 바뀔 때마다 실행한다 (인자: 종류, 이름, 상태, 우선순위)
#   1) 보호 규칙을 다시 넣는다 (이미 있어도 같은 내용으로 바꿔 넣는다)
#   2) 바뀐 상태를 서버 기록에 남긴다: journalctl -t aim-vpn-ha
/usr/sbin/nft -f /etc/keepalived/aim-vpn-guard.nft 2>/dev/null
logger -t aim-vpn-ha "state=$3 name=$2 priority=$4" 2>/dev/null
exit 0
