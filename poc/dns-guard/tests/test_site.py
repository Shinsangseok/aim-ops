"""장소 파일(DNSGUARD_SITE): 운영 DNS에 연결할 때 주소만 바꾸고, 대응 대상 대역은 못 바꾸는지 확인."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOW = ("import json; from control import config, safety; "
        "print(json.dumps({'dns': config.LAB_DNS, 'url': config.BIND_STATS_URL, 'net': str(config.LAB_NET), "
        "'users': config.SSH_USERS, 'banner': config.SITE_BANNER, "
        "'prot': sorted(str(n) for n in config.PROTECTED_NETS), "
        "'check': safety.check({'action': 'LIMIT_SRC', 'target': 'S1', 'ttl': 300, 'limit_qps': 50}, "
        "[{'id': 'S1', 'ip': TARGET, 'share': 0.99}])['reason']}))")


def run(site, target):
    env = dict(os.environ)
    env.pop("DNSGUARD_SITE", None)
    with tempfile.TemporaryDirectory() as d:
        if site is not None:
            path = os.path.join(d, "site.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(site, f)
            env["DNSGUARD_SITE"] = path
        out = subprocess.run([sys.executable, "-c", SHOW.replace("TARGET", repr(target))],
                             cwd=HERE, env=env, capture_output=True, text=True)
    return out


PROD = {"LAB_DNS": "10.10.2.16", "CI_ROLE": "10.10.10.20", "CONTROL": "10.10.2.99",
        "HOST_NAMES": {"10.10.2.16": "주 DNS"},
        "PROTECTED_IPS": {"10.10.2.16": "주 DNS", "10.10.2.81": "예비 DNS", "10.10.2.99": "관제"},
        "PROTECTED_NETS": {"10.10.1.0/24": "관리망", "10.10.2.0/24": "운영 서버 대역", "10.10.3.0/24": "쿠버네티스 대역"},
        "SSH_USERS": {"10.10.2.16": "rocky"}, "SITE_BANNER": "운영 DNS 실제 숫자", "SITE_MODE": "REAL (운영 DNS)"}


class SiteTest(unittest.TestCase):
    def test_no_file_keeps_lab_values(self):
        r = json.loads(run(None, "10.10.10.20").stdout)
        self.assertEqual(r["dns"], "10.10.10.10")
        self.assertEqual(r["users"], {})
        self.assertIsNone(r["check"])                      # 실험망의 lab-ci는 제한 가능

    def test_prod_file_changes_addresses_only(self):
        r = json.loads(run(PROD, "10.10.10.20").stdout)
        self.assertEqual(r["dns"], "10.10.2.16")
        self.assertEqual(r["url"], "http://10.10.2.16:8053/json/v1/server")
        self.assertEqual(r["users"], {"10.10.2.16": "rocky"})
        self.assertEqual(r["net"], "10.10.10.0/24")        # 대응 대상 대역은 그대로
        self.assertIsNone(r["check"])                      # lab-ci는 여전히 제한 가능

    def test_prod_never_limits_production_addresses(self):
        for ip in ("10.10.2.12", "10.10.2.16", "10.10.2.81", "10.10.1.77", "10.10.3.81"):
            r = json.loads(run(PROD, ip).stdout)
            self.assertIsNotNone(r["check"], ip)           # 운영 서버·VPN·쿠버네티스 주소는 안전 검사에서 탈락
            self.assertIn("보호 대상", r["check"], ip)

    def test_cannot_widen_target_net(self):
        out = run(dict(PROD, LAB_NET="10.10.0.0/16"), "10.10.10.20")
        self.assertNotEqual(out.returncode, 0)             # 대응 대상 대역을 넓히는 파일은 거부하고 시작하지 않음
        self.assertIn("모르는 이름", out.stderr)


if __name__ == "__main__":
    unittest.main()
