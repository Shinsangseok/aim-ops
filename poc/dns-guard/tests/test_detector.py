import unittest

from control import config
from control.detector import Detector, candidates


def feed(det, t0, t1, qps, nx_ratio, state):
    res = None
    t = t0
    while t <= t1:
        state["q"] += qps * config.POLL_SEC
        state["nx"] += qps * nx_ratio * config.POLL_SEC
        s = det.update(t, {"queries": int(state["q"]), "nx": int(state["nx"])})
        res = det.judge(s)
        t += config.POLL_SEC
    return res


class DetectorTest(unittest.TestCase):
    def test_learning_then_detect_after_two(self):
        d, st = Detector(), {"q": 0, "nx": 0}
        feed(d, 0, 40, 40, 0.01, st)
        self.assertAlmostEqual(d.base_qps, 40, delta=2)
        # 폭주 첫 판정은 연속 1번이라 아직 탐지 아님
        r1 = feed(d, 42, 42, 2400, 0.98, st)
        self.assertTrue(r1["anomalous"])
        self.assertFalse(r1["detected"])
        r2 = feed(d, 44, 44, 2400, 0.98, st)
        self.assertTrue(r2["detected"])

    def test_high_volume_without_nx_is_not_attack(self):
        d, st = Detector(), {"q": 0, "nx": 0}
        feed(d, 0, 40, 40, 0.01, st)
        r = feed(d, 42, 60, 2400, 0.01, st)
        self.assertFalse(r["detected"])

    def test_no_detection_while_learning(self):
        d, st = Detector(), {"q": 0, "nx": 0}
        r = feed(d, 0, 10, 3000, 0.99, st)
        self.assertFalse(r["detected"])

    def test_counter_reset_is_not_negative(self):
        d = Detector()
        d.update(0, {"queries": 1000, "nx": 10})
        s = d.update(2, {"queries": 5, "nx": 0})   # BIND 재시작
        self.assertGreaterEqual(s["qps"], 0)

    def test_candidates(self):
        c = candidates({"10.10.10.20": 980, "10.10.1.77": 20})
        self.assertEqual(c[0]["id"], "SRC_1")
        self.assertEqual(c[0]["ip"], "10.10.10.20")
        self.assertAlmostEqual(c[0]["share"], 0.98)
        self.assertEqual(candidates({}), [])


if __name__ == "__main__":
    unittest.main()
