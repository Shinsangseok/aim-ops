"""DNS 쿼리 한 개를 보내고 답의 결과 코드를 읽는 최소 기능 (Python 기본 기능만 사용)."""
from __future__ import annotations

import random
import socket
import struct
import time

RCODE_NAMES = {0: "NOERROR", 2: "SERVFAIL", 3: "NXDOMAIN", 5: "REFUSED"}


def build_query(name: str, qid: int | None = None, qtype: int = 1) -> bytes:
    """A 레코드(qtype=1) 쿼리 패킷을 만든다."""
    if qid is None:
        qid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)  # 재귀 요청 플래그
    labels = b"".join(
        bytes([len(part)]) + part.encode("ascii") for part in name.strip(".").split(".")
    )
    return header + labels + b"\x00" + struct.pack(">HH", qtype, 1)


def parse_response(data: bytes) -> tuple[int, int, int]:
    """(쿼리 번호, 결과 코드, 답 개수)."""
    if len(data) < 12:
        raise ValueError("답이 너무 짧음")
    qid, flags, _qd, ancount, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    return qid, flags & 0x000F, ancount


def query(server: str, name: str, timeout: float = 1.0, sport: int | None = None, port: int = 53) -> dict:
    """쿼리 하나. 결과: ok(답 있음), rcode, ms(응답 시간), error.
    sport를 주면 그 출발 포트로 보낸다 (전환 시험의 시험 사용자). port는 시험에서만 바꾼다."""
    qid = random.randint(0, 0xFFFF)
    packet = build_query(name, qid)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = time.monotonic()
    try:
        if sport:
            sock.bind(("", sport))
        sock.sendto(packet, (server, port))
        while True:
            left = start + timeout - time.monotonic()   # 답이 아닌 것이 계속 와도 기다리는 시간은 timeout까지만
            if left <= 0:
                raise socket.timeout()
            sock.settimeout(left)
            data, _ = sock.recvfrom(4096)
            try:
                rid, rcode, ancount = parse_response(data)
            except ValueError:
                continue
            if rid == qid:
                ms = (time.monotonic() - start) * 1000
                return {"ok": rcode == 0 and ancount > 0, "rcode": RCODE_NAMES.get(rcode, str(rcode)),
                        "ms": ms, "error": None}
    except socket.timeout:
        return {"ok": False, "rcode": None, "ms": timeout * 1000, "error": "timeout"}
    except OSError as exc:
        return {"ok": False, "rcode": None, "ms": None, "error": str(exc)}
    finally:
        sock.close()
