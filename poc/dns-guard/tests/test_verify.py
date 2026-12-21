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

    def test_limit_mode(self):
        # 속도 제한: 그 출발지가 BIND에 초당 50건(×1.2 여유)까지 닿아도 ① 통과, 넘으면 실패
        probes = [{"name": "a", "ok": True, "ms": 3.0}] * 6
        stats = {"nx_rate": 50.0}
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.10.20": 500}, stats, 0.5, probes,
                          blocked_rate=2400, limit_qps=50)
        self.assertTrue(all(c["ok"] for c in r))                       # 초당 50건 닿음 = 제한이 걸림
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.10.20": 2000}, stats, 0.5, probes,
                          blocked_rate=2400, limit_qps=50)
        self.assertFalse(r[0]["ok"])                                   # 초당 200건 닿음 = 제한이 안 걸림
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.10.20": 500}, stats, 0.5, probes, blocked_rate=2400)
        self.assertFalse(r[0]["ok"])                                   # 같은 숫자라도 차단이면 실패 (0건이어야 함)
        r = verify.checks("10.10.10.20", 100, 5000, {"10.10.10.20": 500}, {"nx_rate": 80.0}, 0.5, probes,
                          blocked_rate=2400, limit_qps=50)
        self.assertFalse(r[1]["ok"])                                   # 제한 몫을 넘는 NXDOMAIN은 평소 아님

    def test_passed_ok(self):
        self.assertTrue(verify.passed_ok("a", {}, None))
        self.assertFalse(verify.passed_ok("a", {"a": 1}, None))
        self.assertTrue(verify.passed_ok("a", {"a": 600}, 50))           # 10초에 600건 = 초당 60건 (여유 안)
        self.assertFalse(verify.passed_ok("a", {"a": 601}, 50))


if __name__ == "__main__":
    unittest.main()
