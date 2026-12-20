import os
import tempfile
import unittest

from control import sim


def kinds(eng):
    return [e["kind"] for e in eng.audit.events]


class EngineFlowTest(unittest.TestCase):
    """시뮬레이터 시나리오를 끝까지 돌려 흐름을 확인한다 (가짜 숫자)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def run_sc(self, name):
        return sim.run_scenario(name, self.tmp, quiet=True)

    def test_main_recovers_and_releases(self):
        eng = self.run_sc("main")
        k = kinds(eng)
        order = ["DETECTED", "ANALYZED", "SAFETY", "APPROVED", "BLOCKED", "RECOVERED", "RECHECK", "EXPIRED"]
        idx = [k.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        self.assertEqual(eng.state, "NORMAL")
        rec = next(e for e in eng.audit.events if e["kind"] == "RECOVERED")
        self.assertLessEqual(rec["data"]["block_to_recover_sec"], 60)
        self.assertTrue(os.path.getsize(os.path.join(self.tmp, "sim-main.jsonl")) > 0)

    def test_no_block_before_approval(self):
        eng = self.run_sc("reject")
        self.assertNotIn("BLOCKED", kinds(eng))
        self.assertEqual(eng.state, "NEEDS_OPERATOR")

    def test_protected_source_never_blocked(self):
        eng = self.run_sc("protected")
        self.assertNotIn("BLOCKED", kinds(eng))
        self.assertEqual(eng.state, "NEEDS_OPERATOR")

    def test_spread_needs_operator(self):
        eng = self.run_sc("spread")
        self.assertNotIn("BLOCKED", kinds(eng))
        self.assertEqual(eng.state, "NEEDS_OPERATOR")

    def test_verify_failure_is_not_success(self):
        eng = self.run_sc("two_sources")
        self.assertIn("BLOCKED", kinds(eng))
        self.assertIn("VERIFY_FAILED", kinds(eng))
        self.assertNotIn("RECOVERED", kinds(eng))
        self.assertEqual(eng.state, "NEEDS_OPERATOR")

    def test_extension_capped_at_15min(self):
        eng = self.run_sc("persist")
        ext = [e for e in eng.audit.events if e["kind"] == "EXTENDED"]
        self.assertTrue(ext)
        self.assertLessEqual(max(e["data"]["total_sec"] for e in ext), 900)
        self.assertEqual(eng.state, "NEEDS_OPERATOR")

    def test_ai_problems_do_not_stop_flow(self):
        for name, status in (("ai_timeout", "NO_ANSWER"), ("ai_garbage", "BAD_FORMAT"), ("ai_mismatch", "MISMATCH")):
            eng = self.run_sc(name)
            ai_ev = next(e for e in eng.audit.events if e["kind"] == "AI_RESULT")
            self.assertEqual(ai_ev["data"]["status"], status, name)
            self.assertIn("RECOVERED", kinds(eng), name)

    def test_buttons_refuse_in_wrong_state(self):
        eng = self.run_sc("main")
        self.assertFalse(eng.approve("x")["ok"])
        self.assertFalse(eng.unblock("x")["ok"])
        self.assertFalse(eng.close("x")["ok"])


if __name__ == "__main__":
    unittest.main()
