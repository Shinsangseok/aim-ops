"""실험 VM용 도구(dnsguard-cmd, flood.py, dnsproto)의 입력 검사와 해석. nft·BIND 없이 확인할 수 있는 부분만."""
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime

from control import dnsproto

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


CMD = load(os.path.join(HERE, "lab-dns", "dnsguard-cmd"), "dnsguard_cmd")
FLOOD = load(os.path.join(HERE, "ci-role", "flood.py"), "flood")


class LabCmdTest(unittest.TestCase):
    def setUp(self):
        CMD.AUDIT = os.devnull

    def deny(self, *words):
        os.environ["SSH_ORIGINAL_COMMAND"] = " ".join(words)
        buf = io.StringIO()
        with redirect_stdout(buf), self.assertRaises(SystemExit):
            CMD.main()
        return json.loads(buf.getvalue())["error"]

    def test_rejects(self):
        self.assertIn("허용되지", self.deny("rm", "-rf", "/"))
        self.assertIn("허용되지", self.deny("block", "10.10.10.20"))          # 인자 수
        self.assertIn("실험망 밖", self.deny("block", "10.10.2.16", "300"))   # 운영 server-dns
        self.assertIn("실험망 밖", self.deny("block", "8.8.8.8", "300"))
        self.assertIn("보호", self.deny("block", "10.10.10.30", "300"))
        self.assertIn("보호", self.deny("block", "10.10.10.10", "300"))
        self.assertIn("기한", self.deny("block", "10.10.10.20", "901"))
        self.assertIn("기한", self.deny("block", "10.10.10.20", "5;reboot"))
        self.assertIn("형식", self.deny("unblock", "10.10.10.20;id"))
        # 속도 제한도 같은 잠금 + 제한 값 범위
        self.assertIn("허용되지", self.deny("limit", "10.10.10.20", "300"))   # 인자 수
        self.assertIn("실험망 밖", self.deny("limit", "10.10.2.12", "300", "50"))
        self.assertIn("보호", self.deny("limit", "10.10.10.10", "300", "50"))
        self.assertIn("기한", self.deny("limit", "10.10.10.20", "901", "50"))
        self.assertIn("초당", self.deny("limit", "10.10.10.20", "300", "0"))
        self.assertIn("초당", self.deny("limit", "10.10.10.20", "300", "999"))
        self.assertIn("초당", self.deny("limit", "10.10.10.20", "300", "50;id"))

    def test_cut_takes_no_address(self):
        """전환 시험 명령: 주소를 인자로 받지 않고, 시간만 1~60초로 받는다."""
        self.assertIn("허용되지", self.deny("cut"))
        self.assertIn("허용되지", self.deny("cut", "10.10.2.16", "30"))      # 주소를 넣으면 명령 자체가 거부
        self.assertIn("허용되지", self.deny("uncut", "10.10.2.16"))
        self.assertIn("시험 시간", self.deny("cut", "0"))
        self.assertIn("시험 시간", self.deny("cut", "61"))
        self.assertIn("시험 시간", self.deny("cut", "5;reboot"))
        CMD.TEST_CLIENT_FILE = os.path.join(tempfile.mkdtemp(), "none")
        self.assertIn("주소 파일 없음", self.deny("cut", "30"))               # 설치 때 적어 둔 파일이 없으면 거부
        self.assertIn("주소 파일 없음", self.deny("uncut"))
        with open(CMD.TEST_CLIENT_FILE, "w") as f:
            f.write("10.10.2.60; rm -rf /\n")
        self.assertIn("형식", self.deny("cut", "30"))

    def test_cut_port_matches_control_and_rule_file(self):
        from control import config
        self.assertEqual(CMD.TEST_SPORT, config.FAILOVER_SPORT)              # 관제와 주 DNS가 같은 출발 포트를 씀
        self.assertLessEqual(config.FAILOVER_CUT_SEC, CMD.MAX_CUT_SEC)
        self.assertTrue(1024 < CMD.TEST_SPORT < 32768)                       # 다른 프로그램이 자동으로 받는 포트 범위 밖
        with open(os.path.join(HERE, "lab-dns", "dnsguard.nft"), encoding="utf-8") as f:
            self.assertIn("ip saddr @testcut udp sport %d udp dport 53 counter drop" % CMD.TEST_SPORT, f.read())

    def test_cut_drops_are_not_counted_as_attack_drops(self):
        """전환 시험으로 버린 질문은 공격 대응 숫자(hits)에 섞이지 않는다. nft 출력은 1.0.9에서 받은 모양."""
        table = {"nftables": [
            {"rule": {"chain": "input", "expr": [
                {"match": {"op": "==", "left": {"payload": {"protocol": "ip", "field": "saddr"}}, "right": "@blocklist"}},
                {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "dport"}}, "right": 53}},
                {"counter": {"packets": 7, "bytes": 400}}, {"drop": None}]}},
            {"rule": {"chain": "ratelimit", "expr": [
                {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "dport"}}, "right": 53}},
                {"limit": {"rate": 50, "burst": 50, "per": "second", "inv": True}},
                {"counter": {"packets": 100, "bytes": 6000}}, {"drop": None}]}},
            {"rule": {"chain": "input", "expr": [
                {"match": {"op": "==", "left": {"payload": {"protocol": "ip", "field": "saddr"}}, "right": "@testcut"}},
                {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "sport"}}, "right": 20053}},
                {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "dport"}}, "right": 53}},
                {"counter": {"packets": 30, "bytes": 1800}}, {"drop": None}]}},
        ]}

        class R:
            returncode, stdout, stderr = 0, json.dumps(table), ""
        orig = CMD.nft
        CMD.nft = lambda *a: R
        try:
            buf = io.StringIO()
            os.environ["SSH_ORIGINAL_COMMAND"] = "hits"
            with redirect_stdout(buf):
                CMD.main()
            self.assertEqual(json.loads(buf.getvalue()), {"packets": 107})
            self.assertEqual(CMD.testcut_hits(), 30)
        finally:
            CMD.nft = orig

    def test_outage_needs_allow_file_and_takes_only_seconds(self):
        """주 DNS 정지 명령: 허용 파일이 있어야 받고, 시간(1~60초)만 받는다. 주소나 포트를 넣을 수 없다."""
        from control import config
        d = tempfile.mkdtemp()
        CMD.OUTAGE_ALLOW_FILE = os.path.join(d, "outage-allowed")
        self.assertIn("켜져 있지 않음", self.deny("outage", "30"))            # 평소: 허용 파일이 없어 거부
        with open(CMD.OUTAGE_ALLOW_FILE, "w"):
            pass
        self.assertIn("정지 시간", self.deny("outage", "0"))
        self.assertIn("정지 시간", self.deny("outage", "61"))
        self.assertIn("정지 시간", self.deny("outage", "30;reboot"))
        self.assertIn("허용되지", self.deny("outage"))
        self.assertIn("허용되지", self.deny("outage", "10.10.2.16", "30"))
        self.assertIn("허용되지", self.deny("unoutage", "53"))
        self.assertLessEqual(config.OUTAGE_SEC, CMD.MAX_OUTAGE_SEC)          # 관제가 보내는 시간이 처리기 한도 안
        self.assertLessEqual(CMD.MAX_OUTAGE_SEC, 60)
        with open(os.path.join(HERE, "lab-dns", "dnsguard.nft"), encoding="utf-8") as f:
            text = f.read()
        for proto in ("udp", "tcp"):                                          # 자기 자신에게 묻는 질문(lo)은 버리지 않음
            self.assertIn('iifname != "lo" %s dport @outage counter drop' % proto, text)

    def test_outage_drops_are_not_counted_as_attack_drops(self):
        """정지 시연으로 버린 질문은 공격 대응 숫자(hits)에 섞이지 않는다. nft 출력은 1.0.9에서 받은 모양."""
        def outage_rule(proto, n):
            return {"rule": {"chain": "input", "expr": [
                {"match": {"op": "!=", "left": {"meta": {"key": "iifname"}}, "right": "lo"}},
                {"match": {"op": "==", "left": {"payload": {"protocol": proto, "field": "dport"}}, "right": "@outage"}},
                {"counter": {"packets": n, "bytes": 60 * n}}, {"drop": None}]}}
        table = {"nftables": [
            {"rule": {"chain": "ratelimit", "expr": [
                {"match": {"op": "==", "left": {"payload": {"protocol": "udp", "field": "dport"}}, "right": 53}},
                {"limit": {"rate": 50, "burst": 50, "per": "second", "inv": True}},
                {"counter": {"packets": 100, "bytes": 6000}}, {"drop": None}]}},
            outage_rule("udp", 400), outage_rule("tcp", 2),
        ]}

        class R:
            returncode, stdout, stderr = 0, json.dumps(table), ""
        orig = CMD.nft
        CMD.nft = lambda *a: R
        try:
            buf = io.StringIO()
            os.environ["SSH_ORIGINAL_COMMAND"] = "hits"
            with redirect_stdout(buf):
                CMD.main()
            self.assertEqual(json.loads(buf.getvalue()), {"packets": 100})
            self.assertEqual(CMD.set_hits("outage"), 402)
            self.assertEqual({CMD.rule_proto(r) for r in CMD.set_rules("outage")}, {"udp", "tcp"})
            self.assertEqual(CMD.testcut_hits(), 0)
        finally:
            CMD.nft = orig

    def test_sources_parse(self):
        now = datetime.now()
        old = datetime.fromtimestamp(time.time() - 120)
        f = lambda d: d.strftime("%d-%b-%Y %H:%M:%S") + ".123"
        lines = [
            f(old) + " queries: info: client @0x7f00 10.10.10.21#1111 (old.aim.internal): query: old.aim.internal IN A +E(0) (10.10.10.10)",
        ] + [
            f(now) + " queries: info: client @0x7f01 10.10.10.20#5353 (k%d.aim.internal): query: k%d.aim.internal IN A +E(0) (10.10.10.10)" % (i, i)
            for i in range(8)
        ] + [
            now.strftime("%Y-%m-%dT%H:%M:%S") + ".001 client 10.10.1.77#4000 (gitea.aim.internal): query: gitea.aim.internal IN A + (10.10.10.10)",
        ]
        tmp = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
        tmp.write("\n".join(lines) + "\n")
        tmp.close()
        CMD.QUERY_LOG = tmp.name
        os.environ["SSH_ORIGINAL_COMMAND"] = "sources 10"
        buf = io.StringIO()
        with redirect_stdout(buf):
            CMD.main()
        out = json.loads(buf.getvalue())
        self.assertEqual(out["counts"], {"10.10.10.20": 8, "10.10.1.77": 1})
        self.assertEqual(len(out["names"]), 5)
        os.unlink(tmp.name)


class FloodAndDnsTest(unittest.TestCase):
    def test_flood_target_fixed(self):
        self.assertEqual(FLOOD.TARGET, "10.10.10.10")
        self.assertLessEqual(FLOOD.ATTACK_SEC, 120)
        self.assertLessEqual(FLOOD.ATTACK_QPS, FLOOD.MAX_QPS)

    def test_query_roundtrip_with_local_server(self):
        """가짜 DNS 서버(127.0.0.1)가 '없음'으로 답할 때 결과 코드를 읽는지."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]

        def answer():
            data, addr = srv.recvfrom(512)
            qid = struct.unpack(">H", data[:2])[0]
            srv.sendto(struct.pack(">HHHHHH", qid, 0x8183, 1, 0, 0, 0) + data[12:], addr)

        threading.Thread(target=answer, daemon=True).start()
        pkt = FLOOD.packet("abc.aim.internal")
        c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        c.settimeout(2)
        c.sendto(pkt, ("127.0.0.1", port))
        data, _ = c.recvfrom(512)
        qid, rcode, an = dnsproto.parse_response(data)
        self.assertEqual(rcode, 3)   # NXDOMAIN
        self.assertEqual(an, 0)
        self.assertEqual(dnsproto.build_query("abc.aim.internal", 1)[12:], pkt[12:])
        c.close()
        srv.close()


if __name__ == "__main__":
    unittest.main()


class HaPageTest(unittest.TestCase):
    """지도 화면(/ha): 파일을 찾고, 관제 연결 부분이 들어 있는지."""

    def test_ha_page_is_found_and_has_live_source(self):
        from control import web
        page = web.ha_page()
        self.assertIsNotNone(page)
        text = page.decode("utf-8")
        self.assertIn("LiveSource", text)
        self.assertIn("/api/state", text)


class FailoverClientTest(unittest.TestCase):
    """시험 사용자(실제 UDP): 주 DNS가 답하지 않으면 예비에 묻고, 주 DNS가 다시 답하면 돌아오는지. 가짜 DNS 두 대(127.0.0.1)."""

    def test_asks_standby_when_primary_is_silent_and_comes_back(self):
        from control.sources import FailoverClient
        prim = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        prim.bind(("127.0.0.1", 0))
        stby = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        stby.bind(("127.0.0.1", 0))
        free = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        free.bind(("127.0.0.1", 0))
        sport = free.getsockname()[1]
        free.close()
        silent = threading.Event()
        silent.set()                       # 처음에는 주 DNS가 답하지 않음 (시험 중)
        seen = {"prim_ports": set(), "stby": 0}
        stop = threading.Event()

        def answer(sock, data, addr):      # 주소 하나를 담은 정상 답
            body = data[12:]
            rr = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + bytes([10, 10, 2, 12])
            sock.sendto(data[:2] + struct.pack(">HHHHH", 0x8180, 1, 1, 0, 0) + body + rr, addr)

        def serve(sock, is_primary):
            sock.settimeout(0.05)
            while not stop.is_set():
                try:
                    data, addr = sock.recvfrom(512)
                except socket.timeout:
                    continue
                if is_primary:
                    seen["prim_ports"].add(addr[1])
                    if silent.is_set():
                        continue
                else:
                    seen["stby"] += 1
                answer(sock, data, addr)

        for sock, flag in ((prim, True), (stby, False)):
            threading.Thread(target=serve, args=(sock, flag), daemon=True).start()
        c = FailoverClient("127.0.0.1", "127.0.0.1", sport=sport, timeout=0.2, every=0.05,
                           primary_port=prim.getsockname()[1], standby_port=stby.getsockname()[1])
        try:
            c.start(4.0)
            time.sleep(1.0)
            st = c.stats()
            self.assertTrue(st["running"])
            self.assertGreaterEqual(st["via_standby"], 2)          # 주 DNS가 답이 없는 동안 예비가 답함
            self.assertEqual(st["via_primary"], 0)
            self.assertEqual(st["failed"], 0)
            self.assertGreaterEqual(st["switch_ms"], 200)          # 주 DNS를 기다린 시간(0.2초)이 들어 있음
            silent.clear()                                         # 주 DNS가 다시 답함 (시험 끝)
            time.sleep(0.6)
            st = c.stats()
            self.assertGreaterEqual(st["returned"], 2)             # 주 DNS로 돌아옴
            self.assertEqual(st["last"]["via"], "primary")
            self.assertEqual(seen["prim_ports"], {sport})          # 주 DNS로는 정해진 출발 포트로만 보냄
            self.assertEqual(seen["stby"], st["via_standby"])
            c.stop()
            self.assertFalse(c.stats()["running"])
        finally:
            c.stop()
            stop.set()
            time.sleep(0.1)
            prim.close()
            stby.close()
