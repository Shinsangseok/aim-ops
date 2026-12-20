import unittest

from control import verify

OK = [{"id": i, "ok": True} for i in (1, 2, 3)]
BAD = [{"id": 1, "ok": True}, {"id": 2, "ok": False}, {"id": 3, "ok": True}]


class VerifyTest(unittest.TestCase):
    def test_must_hold_10s(self):
        v = verify.Verifier(0)
        self.assertEqual(v.step(2, OK), "WAIT")
        self.assertEqual(v.step(10, OK), "WAIT")
        self.assertEqual(v.step(12, OK), "PASS")

    def test_break_resets_hold(self):
        v = verify.Verifier(0)
        v.step(2, OK)
        v.step(8, BAD)
        self.assertEqual(v.step(12, OK), "WAIT")
        self.assertEqual(v.step(22, OK), "PASS")

    def test_timeout_fails(self):
        v = verify.Verifier(0)
        self.assertEqual(v.step(58, BAD), "WAIT")
        self.assertEqual(v.step(60, BAD), "FAIL")

    def test_checks_detail(self):
        probes = [{"name": "a", "ok": True, "ms": 3.0}] * 6
        stats = {"nx_rate": 1.0}
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.1.77": 10}, stats, 0.5, probes, blocked_rate=2400)
        self.assertTrue(all(c["ok"] for c in r))
        # 12-20 실측: 폭주가 이미 멈추고 정상 쿼리(초당 20건)만 막히면 ① 실패
        r = verify.checks("10.10.10.20", 100, 546, {}, stats, 0.5, probes, blocked_rate=20)
        self.assertFalse(r[0]["ok"])
        self.assertTrue(r[1]["ok"] and r[2]["ok"])
        # 차단 대상이 아직 BIND 기록에 보이면 ① 실패
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.10.20": 3}, stats, 0.5, probes, blocked_rate=2400)
        self.assertFalse(r[0]["ok"])
        # 막힌 수가 안 오르면 ① 실패 (차단이 실제로 걸렸는지 모름)
        r = verify.checks("10.10.10.20", 500, 500, {}, stats, 0.5, probes)
        self.assertFalse(r[0]["ok"])
        # 조회 하나 실패 → ③ 실패 (99% 기준)
        bad = probes[:5] + [{"name": "f", "ok": False, "ms": 1000.0}]
        r = verify.checks("10.10.10.20", 100, 5000, {}, stats, 0.5, bad, blocked_rate=2400)
        self.assertFalse(r[2]["ok"])


if __name__ == "__main__":
    unittest.main()
