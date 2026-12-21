"""숫자를 읽어 오는 곳.

- FakeWorld: VM 없이 돌리는 가짜 실험망 (시뮬레이터·시험용). 숫자는 모두 가짜다.
- BindSource / SshBlocker / DnsProber: 실제 실험 DNS에서 읽고 바꾼다. 12-20 실험망에서 동작 확인.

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
        raise RuntimeError("ssh %s 실패: %s" % (command.split()[0], out.stderr.strip()[:200]))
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
        res = []
        for name in names:
            r = dnsproto.query(self.server, name, timeout=1.0)
            res.append({"name": name, "ok": r["ok"], "ms": r["ms"] if r["ms"] is not None else 1000.0})
        return res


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
