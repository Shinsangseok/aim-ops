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
