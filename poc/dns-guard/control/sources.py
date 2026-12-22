"""숫자를 읽어 오는 곳.

- FakeWorld: VM 없이 돌리는 가짜 실험망 (시뮬레이터·시험용). 숫자는 모두 가짜다.
- BindSource / SshBlocker / DnsProber: 실제 실험 DNS에서 읽고 바꾼다. 12-20 실험망에서 동작 확인.
- FailoverClient / FakeTester: 전환 시험의 "시험 사용자" (12-22). 주 DNS에 먼저 묻고 답이 없으면 예비 DNS에 묻는다.

모든 Source는 같은 모양으로 답한다.
  counters()          -> {"queries": 누적 쿼리 수, "nx": 누적 NXDOMAIN 응답 수}
  sources(window)     -> {"counts": {출발지: 최근 window초 쿼리 수}, "names": [가장 많이 보낸 출발지가 물은 도메인 예시]}
  probe(names)        -> [{"name", "ok", "ms"}]  정상 조회 확인(프로브): 내부 도메인을 직접 조회
"""
from __future__ import annotations

import json
import random
import re
import string
import subprocess
import threading
import time
import urllib.request

from . import config, dnsproto


# --------------------------------------------------------------------------
# 가짜 실험망
# --------------------------------------------------------------------------
class FakeWorld:
    """가짜 실험망. 출발지별 초당 쿼리 수를 정해 두고 시간에 따라 누적한다.

    capacity: 실험 DNS가 초당 답할 수 있는 양 (요약본 4-4: 약 1,500건으로 낮춤)
    """

    def __init__(self, clock, scenario: dict, seed: int = 7):
        self.clock = clock
        self.rng = random.Random(seed)
        self.sc = scenario
        self.capacity = scenario.get("capacity", 1500.0)
        # 평소 출발지: 초당 쿼리 수와 NXDOMAIN 비율 (평소에도 오타 등으로 조금 있음)
        self.normal = scenario.get("normal", {
            config.CI_ROLE: (20.0, 0.02),
            "10.10.1.77": (15.0, 0.02),     # VPN 사용자들 (server-vpn NAT 주소)
            config.CONTROL: (5.0, 0.0),     # 정상 조회 확인(프로브)을 보내는 관제 VM
        })
        self.attacks = scenario.get("attacks", [])  # [{"ip", "start", "duration", "qps", "nx"}]
        self.cut_until = 0.0     # 전환 시험: 이 시각까지 주 DNS가 시험 사용자의 질문만 버림
        self.cut_dropped = 0     # 전환 시험으로 버려진 시험 질문 누적
        self.out_until = 0.0     # 주 DNS 정지 시연: 이 시각까지 주 DNS가 모든 질문을 버림
        self.out_dropped = 0.0   # 정지 시연으로 버려진 질문 누적
        self.blocked = {}        # ip -> 만료 시각
        self.limited = {}        # ip -> (만료 시각, 초당 허용 쿼리 수)  속도 제한
        self.dropped = 0.0       # 차단으로 떨어진 쿼리 누적 (nft 카운터 역할)
        self.queries = 0.0
        self.nx = 0.0
        self.last_t = clock.now()
        self.recent = []         # (t, {ip: 쿼리 수}) 1초 단위 기록 → sources()용

    # ---- 시간 흐름 ----
    def _rates(self, t: float) -> dict:
        """시각 t에 출발지별 (초당 쿼리, NXDOMAIN 비율). 공격 중인 출발지는 평소 양에 공격 양을 더한다."""
        rates = {ip: list(v) for ip, v in self.normal.items()}
        for a in self.attacks:
            if a["start"] <= t < a["start"] + a["duration"]:
                q0, nx0 = rates.get(a["ip"], [0.0, 0.0])
                total = q0 + a["qps"]
                rates[a["ip"]] = [total, (q0 * nx0 + a["qps"] * a["nx"]) / total]
        return rates

    def limit_of(self, ip: str, t: float):
        """그 주소가 시각 t에 속도 제한 중이면 초당 허용 수, 아니면 None."""
        v = self.limited.get(ip)
        return v[1] if v is not None and t < v[0] else None

    def is_blocked(self, ip: str, t: float) -> bool:
        """그 주소가 시각 t에 차단 목록에 있는지."""
        exp = self.blocked.get(ip)
        return exp is not None and t < exp

    def _advance(self) -> None:
        """지난번부터 지금까지 1초씩 쿼리를 쌓는다. 차단된 출발지의 쿼리는 BIND에 닿지 않고 떨어진 수로만 센다.
        속도 제한 중인 출발지는 초당 허용 수까지만 BIND에 닿고, 넘는 것은 떨어진 수로 센다."""
        now = self.clock.now()
        t = self.last_t
        while t < now:
            dt = min(1.0, now - t)
            counts = {}
            for ip, (qps, nxr) in self._rates(t).items():
                n = qps * dt * self.rng.uniform(0.95, 1.05)
                if t < self.out_until:          # 정지 시연 중: 어떤 질문도 BIND에 닿지 않음
                    self.out_dropped += n
                    continue
                if self.is_blocked(ip, t):
                    self.dropped += n
                    continue
                lim = self.limit_of(ip, t)
                if lim is not None and n > lim * dt:
                    self.dropped += n - lim * dt
                    n = lim * dt
                counts[ip] = n
                self.queries += n
                self.nx += n * nxr
            self.recent.append((t, counts))
            t += dt
        self.last_t = now
        keep_from = now - 60
        self.recent = [r for r in self.recent if r[0] >= keep_from]

    def load(self) -> float:
        """지금 실험 DNS에 도착하는 초당 쿼리 수 (차단된 것은 빠짐)."""
        t = self.clock.now()
        if t < self.out_until:
            return 0.0
        total = 0.0
        for ip, (q, _) in self._rates(t).items():
            if self.is_blocked(ip, t):
                continue
            lim = self.limit_of(ip, t)
            total += q if lim is None else min(q, lim)
        return total

    # ---- Source 모양 ----
    def counters(self) -> dict:
        self._advance()
        return {"queries": int(self.queries), "nx": int(self.nx)}

    def sources(self, window: float) -> dict:
        """최근 window초 출발지별 쿼리 수 + 가장 많이 보낸 곳이 물은 도메인 예시."""
        self._advance()
        since = self.clock.now() - window
        counts = {}
        for t, c in self.recent:
            if t >= since:
                for ip, n in c.items():
                    counts[ip] = counts.get(ip, 0.0) + n
        counts = {ip: int(n) for ip, n in counts.items() if n >= 1}
        names = []
        if counts:
            top = max(counts, key=counts.get)
            if any(a["ip"] == top for a in self.attacks):
                names = [self._random_name() for _ in range(5)]
            else:
                names = self.rng.sample(config.PROBE_NAMES, 3)
        return {"counts": counts, "names": names}

    def _random_name(self) -> str:
        label = "".join(self.rng.choice(string.ascii_lowercase + string.digits) for _ in range(12))
        return label + ".aim.internal"

    def probe(self, names) -> list:
        """처리 능력(capacity)을 넘친 만큼 조회가 실패하고 느려진다 (실제 BIND가 밀릴 때를 흉내)."""
        if self.clock.now() < self.out_until:      # 정지 시연 중: 관제의 확인 조회도 답을 못 받음
            return [{"name": name, "ok": False, "ms": 1000.0} for name in names]
        load = self.load()
        over = max(0.0, load - self.capacity)
        ok_p = 1.0 if over == 0 else self.capacity / load
        base_ms = self.sc.get("base_ms", 3.0)
        results = []
        for name in names:
            ok = self.rng.random() < ok_p
            ms = base_ms + (over / self.capacity) * 400 + self.rng.uniform(0, 2)
            results.append({"name": name, "ok": ok, "ms": ms if ok else 1000.0})
        return results


class FakeStandby:
    """가짜 예비 DNS (시뮬레이터·시험용). 주 DNS가 답하지 못한 VPN 사용자 쿼리가 이쪽으로 넘어온다고 가정한다.
    숫자는 모두 가짜다. down=True면 예비 DNS도 답하지 않는 경우."""

    USER_IP = "10.10.1.77"   # VPN 사용자들 (server-vpn NAT 주소)

    def __init__(self, world: FakeWorld, down: bool = False):
        self.world, self.down = world, down
        self.sent = 0            # 관제가 보낸 확인 조회 누적
        self.failover = 0.0      # 주 DNS가 못 받아 넘어온 사용자 쿼리 누적
        self.last_t = world.clock.now()

    def _advance(self) -> None:
        now = self.world.clock.now()
        load = self.world.load()
        miss = 0.0 if load <= self.world.capacity else 1.0 - self.world.capacity / load   # 주 DNS가 답하지 못한 비율
        if now <= self.world.out_until or self.last_t < self.world.out_until:
            miss = 1.0                                    # 정지 시연 중: 예비 주소를 아는 사용자의 질문이 전부 넘어옴
        user_qps = self.world._rates(now).get(self.USER_IP, [0.0, 0.0])[0]
        self.failover += user_qps * miss * max(0.0, now - self.last_t)
        self.last_t = now

    def counters(self):
        """예비 DNS가 받은 쿼리 누적 (관제의 확인 조회 포함)."""
        if self.down:
            raise RuntimeError("예비 DNS 통계 응답 없음 (가짜)")
        self._advance()
        return {"queries": int(self.failover) + self.sent}

    def probe(self, names) -> list:
        self._advance()
        self.sent += len(names)
        if self.down:
            return [{"name": n, "ok": False, "ms": 1000.0} for n in names]
        return [{"name": n, "ok": True, "ms": 3.0 + self.world.rng.uniform(0, 2)} for n in names]


class FakeBlocker:
    """가짜 차단기. 실제로는 실험 DNS의 nftables 차단 목록 (lab-dns/dnsguard-cmd)."""

    def __init__(self, world: FakeWorld):
        self.world = world

    def block(self, ip: str, ttl: int, limit_qps=None) -> dict:
        """limit_qps가 있으면 속도 제한, 없으면 완전 차단."""
        self.world._advance()
        exp = self.world.clock.now() + ttl
        if limit_qps is None:
            self.world.blocked[ip] = exp
        else:
            self.world.limited[ip] = (exp, float(limit_qps))
        return {"ok": True, "ip": ip, "ttl": ttl}

    def unblock(self, ip: str) -> dict:
        self.world._advance()
        self.world.blocked.pop(ip, None)
        self.world.limited.pop(ip, None)
        return {"ok": True, "ip": ip}

    def hits(self) -> int:
        """차단으로 떨어진 쿼리 누적 수 (실제로는 nft 카운터)."""
        self.world._advance()
        return int(self.world.dropped)

    def listed(self) -> dict:
        now = self.world.clock.now()
        out = {ip: int(exp - now) for ip, exp in self.world.blocked.items() if exp > now}
        out.update({ip: int(exp - now) for ip, (exp, _) in self.world.limited.items() if exp > now})
        return out

    def cut(self, sec: int) -> dict:
        """전환 시험: 주 DNS가 시험 사용자의 질문만 sec초 동안 버린다 (가짜)."""
        self.world.cut_until = self.world.clock.now() + sec
        return {"ok": True, "packets": self.world.cut_dropped}

    def uncut(self) -> dict:
        self.world.cut_until = 0.0
        return {"ok": True, "packets": self.world.cut_dropped}

    def outage(self, sec: int) -> dict:
        """주 DNS 정지 시연: 주 DNS가 모든 질문을 sec초 동안 버린다 (가짜)."""
        self.world._advance()
        self.world.out_until = self.world.clock.now() + sec
        return {"ok": True, "packets": int(self.world.out_dropped)}

    def unoutage(self) -> dict:
        self.world._advance()
        self.world.out_until = min(self.world.out_until, self.world.clock.now())
        return {"ok": True, "packets": int(self.world.out_dropped)}


class FakeTester:
    """가짜 시험 사용자 (시뮬레이터·시험용). 가상 시계로 1초에 한 번 이름을 묻는다고 치고 숫자만 만든다.
    주 DNS가 시험 질문을 버리는 동안에는 예비 DNS가 답한 것으로 센다 (예비가 꺼져 있으면 실패)."""

    def __init__(self, world: FakeWorld, standby=None):
        self.world, self.standby = world, standby
        self.end = None
        self._reset()

    def _reset(self):
        self.st = {"total": 0, "via_primary": 0, "via_standby": 0, "failed": 0, "returned": 0,
                   "switch_ms": None, "last": None, "error": None}

    def start(self, seconds: float) -> None:
        self._reset()
        self.last_t = self.world.clock.now()
        self.end = self.last_t + seconds

    def stop(self) -> None:
        if self.end is not None:
            self._advance()
            self.end = min(self.end, self.world.clock.now())

    def _advance(self) -> None:
        now = min(self.world.clock.now(), self.end)
        st, names = self.st, config.PROBE_NAMES
        while self.last_t + 1.0 <= now:
            self.last_t += 1.0
            name = names[st["total"] % len(names)]
            st["total"] += 1
            if self.last_t <= self.world.cut_until:
                self.world.cut_dropped += 1
                if self.standby is not None and not self.standby.down:
                    self.standby.failover += 1          # 예비 DNS가 받은 질문으로 셈
                    st["via_standby"] += 1
                    ms = 1000 * config.FAILOVER_TIMEOUT_SEC + 3
                    st["switch_ms"] = st["switch_ms"] or round(ms)
                    st["last"] = {"name": name, "via": "standby", "ms": round(ms)}
                else:
                    st["failed"] += 1
                    st["last"] = {"name": name, "via": "none", "ms": round(2000 * config.FAILOVER_TIMEOUT_SEC)}
            else:
                st["via_primary"] += 1
                if st["via_standby"] or st["failed"]:
                    st["returned"] += 1
                st["last"] = {"name": name, "via": "primary", "ms": 3}

    def stats(self) -> dict:
        if self.end is None:
            return {**self.st, "running": False}
        self._advance()
        return {**self.st, "running": self.world.clock.now() < self.end}


class FakeInjector:
    """가짜 장애 주입기. 실제로는 server-ci 역할 VM의 flood (ci-role/)."""

    def __init__(self, world: FakeWorld):
        self.world = world

    def start(self) -> dict:
        now = self.world.clock.now()
        self.world.attacks.append({"ip": config.CI_ROLE, "start": now, "duration": 120,
                                   "qps": 2400.0, "nx": 0.98})
        return {"ok": True}

    def stop(self) -> dict:
        now = self.world.clock.now()
        for a in self.world.attacks:
            if a["start"] <= now < a["start"] + a["duration"]:
                a["duration"] = now - a["start"]
        return {"ok": True}


# --------------------------------------------------------------------------
# 실제 실험 DNS  [미검증]
# --------------------------------------------------------------------------
def _ssh(key: str, host: str, command: str, timeout: float = 5.0) -> str:
    """정해진 명령 한 줄만 보낸다. 상대 쪽은 forced command라서 이 문자열을 다시 검사한다."""
    args = [
        "ssh", "-i", key, "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "GSSAPIAuthentication=no",
        "-o", "ConnectTimeout=3",
        "-o", "ControlMaster=auto", "-o", "ControlPath=/run/dnsguard/ssh-%r@%h",
        "-o", "ControlPersist=120",
        "%s@%s" % (config.SSH_USERS.get(host, "root"), host), command,
    ]
    out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        # 처리기가 거부하면 이유를 표준 출력(JSON)에 적는다. 표준 오류가 비어 있으면 그것을 보여 준다
        raise RuntimeError("ssh %s 실패: %s" % (command.split()[0], (out.stderr.strip() or out.stdout.strip())[:200]))
    return out.stdout


class BindSource:
    """BIND 통계(statistics-channels JSON) + 실험 DNS의 출발지 집계.

    BIND 통계는 켠 뒤 누적값이라 detector가 10초 전 값과의 차이로 초당 수를 구한다.
    출발지별 수는 BIND 쿼리 기록(querylog)을 실험 DNS 쪽 dnsguard-cmd가 세어 준다."""

    def __init__(self, url: str = config.BIND_STATS_URL, prober=None):
        self.url = url
        self.prober = prober or DnsProber()

    def counters(self) -> dict:
        """Requestv4+v6 = 받은 쿼리 누적, QryNXDOMAIN = NXDOMAIN으로 답한 누적."""
        with urllib.request.urlopen(self.url, timeout=2) as resp:
            data = json.load(resp)
        ns = data.get("nsstats", {})
        return {"queries": int(ns.get("Requestv4", 0)) + int(ns.get("Requestv6", 0)),
                "nx": int(ns.get("QryNXDOMAIN", 0))}

    def sources(self, window: float) -> dict:
        """주소 형식이 아닌 값은 버리고, 도메인 예시는 글자를 걸러 5개까지만 (AI에 데이터로만 보냄)."""
        raw = _ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "sources %d" % int(window))
        data = json.loads(raw)
        counts = {ip: int(n) for ip, n in data.get("counts", {}).items() if _is_ipv4(ip)}
        names = [_clean_name(n) for n in data.get("names", [])][:5]
        return {"counts": counts, "names": names}

    def probe(self, names) -> list:
        return self.prober.probe(names)


class DnsProber:
    """정상 조회 확인(프로브): 내부 도메인을 실험 DNS에 실제로 조회한다. 1초 안에 주소가 오면 성공."""

    def __init__(self, server: str = config.LAB_DNS):
        self.server = server

    def probe(self, names) -> list:
        """이름들을 한꺼번에 묻는다 (12-22 수정). 예전에는 하나씩 차례로 물어서, DNS가 전혀 답하지 않으면
        이름 수 × 1초를 기다렸다. 운영 정지 시연에서 한 회차가 2초 → 약 9초로 늘어나, 화면이 끊겨 보이고
        실패 시간이 적게 잡혔다. 지금은 DNS가 전혀 답하지 않아도 1초쯤이면 끝난다. 결과 순서는 이름 순서 그대로."""
        names = list(names)
        res, errs = [None] * len(names), []

        def ask(i, name):
            try:
                r = dnsproto.query(self.server, name, timeout=1.0)
                res[i] = {"name": name, "ok": r["ok"], "ms": r["ms"] if r["ms"] is not None else 1000.0}
            except Exception as exc:      # 질문을 보내지도 못한 경우 (네트워크 오류 등)
                errs.append(exc)

        threads = [threading.Thread(target=ask, args=(i, name), daemon=True) for i, name in enumerate(names)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(3.0)
        if errs:                          # 예전과 같게: 읽기 실패로 올려 이번 회차를 건너뛰게 한다
            raise errs[0]
        return [r if r is not None else {"name": name, "ok": False, "ms": 1000.0} for r, name in zip(res, names)]


class StandbySource:
    """예비 DNS를 보기만 한다 (12-21 이중화 계획). 설정·방화벽은 건드리지 않는다.  [실제 서버에서는 미검증]
    - probe: 내부 도메인을 예비 DNS에 직접 조회 (주 DNS와 같은 확인)
    - counters: BIND 통계가 열려 있으면 받은 쿼리 누적. 관제가 보낸 확인 조회 수(sent)는 engine이 빼고 본다"""

    def __init__(self, server: str, stats_url: str = None):
        self.server = server
        self.stats_url = stats_url or "http://%s:%d/json/v1/server" % (server, config.STANDBY_STATS_PORT)
        self.prober = DnsProber(server)
        self.sent = 0

    def counters(self) -> dict:
        with urllib.request.urlopen(self.stats_url, timeout=2) as resp:
            ns = json.load(resp).get("nsstats", {})
        return {"queries": int(ns.get("Requestv4", 0)) + int(ns.get("Requestv6", 0))}

    def probe(self, names) -> list:
        self.sent += len(names)
        return self.prober.probe(names)


class SshBlocker:
    """실험 DNS의 차단 목록을 바꾼다. 명령 형식은 프로그램이 고정해서 만든다 (AI는 관여 안 함).
    실험 DNS 쪽 dnsguard-cmd가 주소·기한·보호 주소를 한 번 더 검사한다 (이중 확인)."""

    def block(self, ip: str, ttl: int, limit_qps=None) -> dict:
        """limit_qps가 있으면 속도 제한(limit), 없으면 완전 차단(block)."""
        if not _is_ipv4(ip):
            raise ValueError("주소 형식이 아님")
        if limit_qps is None:
            _ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "block %s %d" % (ip, int(ttl)))
        else:
            _ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "limit %s %d %d" % (ip, int(ttl), int(limit_qps)))
        return {"ok": True, "ip": ip, "ttl": ttl}

    def unblock(self, ip: str) -> dict:
        if not _is_ipv4(ip):
            raise ValueError("주소 형식이 아님")
        _ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "unblock %s" % ip)
        return {"ok": True, "ip": ip}

    def hits(self) -> int:
        """nft 차단 규칙에 걸려 떨어진 패킷 누적 수."""
        return int(json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "hits"))["packets"])

    def listed(self) -> dict:
        return {ip: int(s) for ip, s in
                json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "list")).items()}

    def cut(self, sec: int) -> dict:
        """전환 시험: 주 DNS가 시험 사용자의 질문만 sec초 동안 버리게 한다.
        대상 주소와 출발 포트는 주 DNS 쪽에 고정돼 있어 여기서 정하지 않는다 (명령에 주소를 넣을 수 없음)."""
        return json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "cut %d" % int(sec)))

    def uncut(self) -> dict:
        """전환 시험을 바로 끝낸다. 이미 풀렸어도 성공으로 답한다."""
        return json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "uncut"))

    def outage(self, sec: int) -> dict:
        """주 DNS 정지 시연: 주 DNS가 모든 DNS 질문을 sec초 동안 버리게 한다 (최대 60초, 기한이 지나면 스스로 풀림).
        주 DNS 쪽에 허용 파일이 없으면 처리기가 거부한다."""
        return json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "outage %d" % int(sec)))

    def unoutage(self) -> dict:
        """정지를 바로 끝낸다. 이미 풀렸어도 성공으로 답한다."""
        return json.loads(_ssh(config.SSH_KEY_LAB_DNS, config.LAB_DNS, "unoutage"))


class FailoverClient:
    """전환 시험의 "시험 사용자" (12-22). DNS 주소를 두 개 아는 PC와 같은 순서로 이름을 묻는다:
    주 DNS에 먼저 묻고, 정해진 시간(1초) 안에 답이 없으면 예비 DNS에 묻는다.
    주 DNS로 가는 질문은 정해진 출발 포트로 보낸다 (시험 중에 주 DNS가 버리는 것은 이 포트의 질문뿐).
    별도 스레드에서 돌고, start()에 준 시간이 지나면 스스로 멈춘다. 서버 설정은 아무것도 바꾸지 않는다."""

    def __init__(self, primary: str, standby: str, names=None, sport=None, timeout=None, every=None,
                 primary_port: int = 53, standby_port: int = 53):
        self.primary, self.standby = primary, standby
        self.names = list(names or config.PROBE_NAMES)
        self.sport = config.FAILOVER_SPORT if sport is None else sport
        self.timeout = config.FAILOVER_TIMEOUT_SEC if timeout is None else timeout
        self.every = config.FAILOVER_EVERY_SEC if every is None else every
        self.primary_port, self.standby_port = primary_port, standby_port   # 53이 아닌 값은 자동 시험에서만
        self.lock = threading.Lock()
        self.thread = None
        self.halt = threading.Event()
        self._reset()

    def _reset(self):
        self.st = {"total": 0, "via_primary": 0, "via_standby": 0, "failed": 0, "returned": 0,
                   "switch_ms": None, "last": None, "error": None}

    def lookup(self, name: str) -> dict:
        """이름 하나를 PC처럼 묻는다. via = 답한 곳(primary / standby / none), ms = 처음 물은 때부터 답까지."""
        t0 = time.monotonic()
        r = dnsproto.query(self.primary, name, timeout=self.timeout, sport=self.sport, port=self.primary_port)
        err = r["error"] if r["error"] not in (None, "timeout") else None    # 보내지도 못한 경우 (예: 출발 포트를 못 씀)
        via = "primary"
        if not r["ok"]:
            r2 = dnsproto.query(self.standby, name, timeout=self.timeout, port=self.standby_port)
            via = "standby" if r2["ok"] else "none"
        return {"name": name, "via": via, "ms": round((time.monotonic() - t0) * 1000), "error": err}

    def start(self, seconds: float) -> None:
        self.stop()
        with self.lock:
            self._reset()
        self.halt = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(seconds, self.halt), daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.halt.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=2 * self.timeout + 1)

    def _run(self, seconds: float, halt: threading.Event) -> None:
        end = time.monotonic() + seconds
        i = 0
        while not halt.is_set() and time.monotonic() < end:
            t0 = time.monotonic()
            res = self.lookup(self.names[i % len(self.names)])
            i += 1
            with self.lock:
                st = self.st
                st["total"] += 1
                if res["via"] == "primary":
                    st["via_primary"] += 1
                    if st["via_standby"] or st["failed"]:
                        st["returned"] += 1          # 예비로 넘어갔다가 주 DNS로 돌아온 뒤의 답
                elif res["via"] == "standby":
                    st["via_standby"] += 1
                    if st["switch_ms"] is None:
                        st["switch_ms"] = res["ms"]  # 처음 넘어갈 때 걸린 시간 (주 DNS를 기다린 시간 + 예비의 응답 시간)
                else:
                    st["failed"] += 1
                st["last"] = {"name": res["name"], "via": res["via"], "ms": res["ms"]}
                if res["error"]:
                    st["error"] = str(res["error"])[:120]
            halt.wait(max(0.0, self.every - (time.monotonic() - t0)))

    def stats(self) -> dict:
        with self.lock:
            return {**self.st, "running": self.thread is not None and self.thread.is_alive()}


class SshInjector:
    """server-ci 역할 VM에서 미리 정한 장애(최대 120초)만 켜고 끈다."""

    def start(self) -> dict:
        _ssh(config.SSH_KEY_CI_ROLE, config.CI_ROLE, "start")
        return {"ok": True}

    def stop(self) -> dict:
        _ssh(config.SSH_KEY_CI_ROLE, config.CI_ROLE, "stop")
        return {"ok": True}


_IPV4 = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
_NAME_OK = re.compile(r"[^a-z0-9.\-]")


def _is_ipv4(s: str) -> bool:
    return bool(_IPV4.match(s)) and all(0 <= int(p) <= 255 for p in s.split("."))


def _clean_name(s: str) -> str:
    """예시 이름은 글자 종류와 길이를 제한한다 (AI에 데이터로만 보냄)."""
    return _NAME_OK.sub("?", str(s).lower())[:80]
