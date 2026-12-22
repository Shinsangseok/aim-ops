#!/usr/bin/env python3
"""dns-client.yml이 대상 서버에서 돌리는 사전 확인. 읽기만 하고 아무것도 바꾸지 않는다.

사용: dns-client-check.py <DNS 주소,주소> <꼭 찾아야 하는 이름,이름> [더 확인할 이름,이름]

확인 1. 우리 DNS 각각이 이 서버의 질문에 답하는가 (보안 그룹과 BIND 허용 범위가 열려 있는지)
확인 2. 이 서버가 평소 쓰는 이름을 우리 DNS도 찾는가
        대상: 패키지 저장소 주소(/etc/yum.repos.d), 시간 서버(chrony), 자기 이름, 더 확인할 이름
        "지금은 찾는데 우리 DNS는 못 찾는" 이름이 하나라도 있으면 실패한다.
        그런 이름은 클라우드 기본 DNS만 아는 이름이라, DNS를 옮기면 그 기능이 멈춘다.
파이썬 기본 기능만 쓴다 (dig 없이 동작, 파이썬 3.6 이상).
"""
import glob
import os
import random
import re
import socket
import struct
import sys


def ask(server, name, timeout=2.0):
    """DNS 한 대에 A 질문 1개를 직접 보낸다. 돌려주는 값: 'ok'(답 있음) / 'none'(그런 이름 없음) / 'silent'(답 없음·오류)."""
    qid = random.randint(0, 65535)
    labels = b"".join(bytes([len(p)]) + p.encode("ascii") for p in name.rstrip(".").split("."))
    packet = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + labels + b"\x00" + struct.pack(">HH", 1, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(packet, (server, 53))
        data, _ = sock.recvfrom(4096)
    except OSError:
        return "silent"
    finally:
        sock.close()
    if len(data) < 12 or data[:2] != packet[:2]:
        return "silent"
    flags, _, answers = struct.unpack(">HHH", data[2:8])
    rcode = flags & 0xF
    if rcode == 0 and (answers > 0 or flags & 0x0200):      # 답이 있거나, 길어서 잘린 답(TC)
        return "ok"
    if rcode in (0, 3):                                      # 그런 이름 없음 (NXDOMAIN 또는 답 0개)
        return "none"
    return "silent"                                          # SERVFAIL, REFUSED 등


def resolves_now(name):
    """이 서버의 지금 설정(hosts 파일 + 지금 쓰는 DNS)으로 찾아지는가."""
    try:
        socket.getaddrinfo(name, None, socket.AF_INET)
        return True
    except OSError:
        return False


def in_hosts_file(name):
    try:
        with open("/etc/hosts") as f:
            return any(name in line.split("#")[0].split()[1:] for line in f if line.strip())
    except OSError:
        return False


_IP = re.compile(r"^[0-9.]+$|:")


def names_this_server_uses():
    """이 서버가 평소 이름으로 찾는 곳: 패키지 저장소, 시간 서버, 자기 이름."""
    found = {}
    for path in sorted(glob.glob("/etc/yum.repos.d/*.repo")):
        try:
            text = open(path).read()
        except OSError:
            continue
        for line in text.splitlines():
            if re.match(r"\s*(baseurl|mirrorlist|metalink)\s*=", line):
                for host in re.findall(r"[a-z]+://([^/\s:$]+)", line):
                    found.setdefault(host.lower(), "패키지 저장소")
    for path in ["/etc/chrony.conf"] + sorted(glob.glob("/etc/chrony.d/*.conf")):
        try:
            text = open(path).read()
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"\s*(server|pool|peer)\s+(\S+)", line)
            if m:
                found.setdefault(m.group(2).lower(), "시간 서버")
    host = socket.gethostname()
    if host and not in_hosts_file(host):                     # hosts 파일에 있으면 DNS와 무관
        found.setdefault(host.lower(), "자기 이름")
    return {n: why for n, why in found.items() if not _IP.search(n)}


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    servers = [s for s in argv[1].split(",") if s]
    must = [n for n in argv[2].split(",") if n]
    extra = [n for n in (argv[3].split(",") if len(argv) > 3 else []) if n]
    bad = []

    print("[확인 1] 우리 DNS가 이 서버의 질문에 답하는가")
    for server in servers:
        for name in must:
            got = ask(server, name)
            if got == "silent":                              # 한 번 더 (UDP 한 개가 빠졌을 수 있음)
                got = ask(server, name)
            mark = {"ok": "답 받음", "none": "그런 이름 없음", "silent": "답 없음"}[got]
            print("  %-12s %-28s %s" % (server, name, mark))
            if got != "ok":
                bad.append("%s 이(가) %s 에 %s" % (server, name, mark))

    print("[확인 2] 이 서버가 평소 쓰는 이름을 우리 DNS도 찾는가")
    uses = names_this_server_uses()
    for name in extra:
        uses.setdefault(name.lower(), "지정한 이름")
    if not uses:
        print("  (확인할 이름 없음)")
    for name, why in sorted(uses.items()):
        now = resolves_now(name)
        ours = [ask(s, name) for s in servers]
        ours_ok = all(r == "ok" for r in ours)
        state = "지금 찾음" if now else "지금도 못 찾음"
        print("  %-40s %-10s %-12s 우리 DNS: %s" % (name, why, state, "찾음" if ours_ok else "못 찾음"))
        if now and not ours_ok:
            bad.append("%s (%s): 지금은 찾는데 우리 DNS는 못 찾음" % (name, why))

    if bad:
        print("[결과] 실패. 아무것도 바꾸지 않았습니다.")
        for line in bad:
            print("  - " + line)
        return 1
    print("[결과] 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
