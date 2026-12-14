#!/usr/bin/env bash
# 개발자 피어 삭제 (퇴장, 키 유출 시)   사용: sudo bash wg-del-peer.sh <이름>
set -euo pipefail
NAME="${1:?이름}"; CONF=/etc/wireguard/wg0.conf
grep -q "^# peer: ${NAME}$" "$CONF" || { echo "없는 이름: $NAME"; exit 1; }
# '# peer: 이름' 줄부터 그 피어 블록 끝(다음 빈 줄)까지 삭제
awk -v n="# peer: ${NAME}" '$0==n{skip=1; next} skip&&/^$/{skip=0} !skip' "$CONF" > "$CONF.tmp" && mv "$CONF.tmp" "$CONF"; chmod 600 "$CONF"
wg syncconf wg0 <(wg-quick strip wg0)
rm -f "/etc/wireguard/clients/${NAME}.conf"
echo "삭제됨: $NAME"
