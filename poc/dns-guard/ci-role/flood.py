#!/usr/bin/python3
"""server-ci 역할 VM(10.10.10.20)의 DNS 쿼리 발생기. 이 VM에서만 쓴다.

  python3 flood.py normal              # 평소: 내부 도메인 6개를 초당 20건 [제안값], 계속
  python3 flood.py attack              # 감염 모드(랜덤 서브도메인 공격): aim.internal 아래 무작위 서브도메인, 초당 2,400건, 120초

안전 장치 (바꾸려면 이 파일을 고쳐야 함. 실행 옵션으로는 못 바꿈):
  - 대상은 실험 DNS 10.10.10.10 하나로 고정
  - 이 VM 주소가 실험 서브넷(10.10.10.0/24)이 아니면 시작하지 않음
  - 감염 모드 최대 120초, 초당 최대 3,000건
  - 이름은 항상 aim.internal 아래 → 실험 DNS가 직접 "없음"으로 답하고 밖으로 찾으러 가지 않음
"""
import ipaddress
import random
import socket
import string
import struct
import sys
import time

TARGET = "10.10.10.10"
LAB_NET = ipaddress.ip_network("10.10.10.0/24")
ZONE = "aim.internal"
NORMAL_NAMES = ["gitea", "jenkins", "zot", "sonar", "grafana", "argocd"]
ATTACK_QPS = 2400
ATTACK_SEC = 120
MAX_QPS = 3000
NORMAL_QPS = 20


def packet(name):
    qid = random.randint(0, 0xFFFF)
    head = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    body = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"
    return head + body + struct.pack(">HH", 1, 1)


def own_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect((TARGET, 53))        # 실제로 보내지는 않음. 어느 주소로 나가는지만 확인
    ip = s.getsockname()[0]
    s.close()
    return ip


def run(names_fn, qps, seconds):
    qps = min(qps, MAX_QPS)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    start = time.monotonic()
    sent = 0
    while seconds is None or time.monotonic() - start < seconds:
        due = int((time.monotonic() - start) * qps)
        while sent < due:
            try:
                sock.sendto(packet(names_fn()), (TARGET, 53))
            except BlockingIOError:
                break
            sent += 1
        try:                       # 답은 읽어서 버림 (버퍼가 차지 않게)
            while True:
                sock.recv(4096)
        except (BlockingIOError, OSError):
            pass
        time.sleep(0.005)
    print("보낸 쿼리 %d건, %.0f초" % (sent, time.monotonic() - start))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    me = own_ip()
    if ipaddress.ip_address(me) not in LAB_NET:
        sys.exit("이 VM 주소 %s 가 실험 서브넷이 아니라서 멈춤" % me)
    if mode == "normal":
        run(lambda: random.choice(NORMAL_NAMES) + "." + ZONE, NORMAL_QPS, None)
    elif mode == "attack":
        chars = string.ascii_lowercase + string.digits
        run(lambda: "".join(random.choice(chars) for _ in range(12)) + "." + ZONE, ATTACK_QPS, ATTACK_SEC)
    else:
        sys.exit("사용법: flood.py normal | attack")


if __name__ == "__main__":
    main()
