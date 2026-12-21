import unittest

from control import config, safety

CANDS = [{"id": "SRC_1", "ip": config.CI_ROLE, "share": 0.98, "name": "x", "count": 1}]


def prop(**kw):
    p = {"rank": 2, "action": "BLOCK_SRC", "target": "SRC_1", "ip": config.CI_ROLE, "ttl": 300, "label": "t"}
    p.update(kw)
    return p


class SafetyTest(unittest.TestCase):
    def test_block_infected_passes(self):
        self.assertTrue(safety.check(prop(), CANDS)["ok"])

    def test_limit_src_value_checked(self):
        self.assertTrue(safety.check(prop(action="LIMIT_SRC", limit_qps=50), CANDS)["ok"])
        for bad in (0, config.QPS_MIN + 1, "50", None):
            r = safety.check(prop(action="LIMIT_SRC", limit_qps=bad), CANDS)
            self.assertFalse(r["ok"], bad)
            self.assertIn("제한 값", r["reason"])

    def test_limit_all_rejected(self):
        r = safety.check({"action": "LIMIT_ALL", "target": "ALL", "ttl": 300}, CANDS)
        self.assertFalse(r["ok"])
        self.assertIn("영향 범위", r["reason"])

    def test_unknown_action_rejected(self):
        self.assertFalse(safety.check(prop(action="RUN_COMMAND"), CANDS)["ok"])

    def test_target_must_be_candidate(self):
        self.assertFalse(safety.check(prop(target="SRC_9"), CANDS)["ok"])

    def test_ip_must_match_candidate(self):
        self.assertFalse(safety.check(prop(ip="10.10.10.21"), CANDS)["ok"])

    def test_protected_ips_never_blocked(self):
        for ip in list(config.PROTECTED_IPS) + ["10.10.1.57"]:
            c = [{"id": "SRC_1", "ip": ip, "share": 0.9, "name": ip, "count": 1}]
            r = safety.check(prop(ip=ip), c)
            self.assertFalse(r["ok"], ip)

    def test_outside_lab_rejected(self):
        c = [{"id": "SRC_1", "ip": "10.10.2.12", "share": 0.9, "name": "server-ci 운영", "count": 1}]
        r = safety.check(prop(ip="10.10.2.12"), c)
        self.assertFalse(r["ok"])
        self.assertIn("실험망", r["reason"])

    def test_ttl_limits(self):
        self.assertFalse(safety.check(prop(ttl=0), CANDS)["ok"])
        self.assertFalse(safety.check(prop(ttl=config.MAX_BLOCK_TTL_SEC + 1), CANDS)["ok"])
        self.assertTrue(safety.check(prop(ttl=config.MAX_BLOCK_TTL_SEC), CANDS)["ok"])

    def test_low_share_rejected(self):
        c = [{"id": "SRC_1", "ip": config.CI_ROLE, "share": 0.3, "name": "x", "count": 1}]
        self.assertFalse(safety.check(prop(), c)["ok"])

    def test_pick_first_passing(self):
        props = [{"rank": 1, "action": "LIMIT_ALL", "target": "ALL", "ttl": 300, "label": "a"}, prop(),
                 {"rank": 3, "action": "WATCH", "target": None, "ttl": 0, "label": "w"}]
        chosen, results = safety.pick(props, CANDS)
        self.assertEqual(chosen["action"], "BLOCK_SRC")
        self.assertEqual([r["ok"] for r in results], [False, True, True])


class SharePct(unittest.TestCase):
    def test_not_all_is_not_100(self):
        # 12-20 실측 화면: 99.9%가 반올림돼 "100%"로 보였음. 진짜 전부일 때만 100%
        from control.analyzer import share_pct
        self.assertEqual(share_pct(0.9988), 99)
        self.assertEqual(share_pct(1.0), 100)
        self.assertEqual(share_pct(0.98), 98)


if __name__ == "__main__":
    unittest.main()
