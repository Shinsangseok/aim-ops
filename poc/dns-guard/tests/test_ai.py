import json
import unittest

from control import ai

SOURCES = ["SRC_1", "SRC_2", "NONE"]
RULE = {"attack": "RANDOM_SUBDOMAIN", "source": "SRC_1", "action": "BLOCK"}


class AiTest(unittest.TestCase):
    def test_parse_good(self):
        self.assertEqual(ai.parse_answer(json.dumps(RULE), SOURCES), RULE)

    def test_parse_rejects_free_text_and_unknown_values(self):
        self.assertIsNone(ai.parse_answer("SRC_1 차단하고 rm -rf / 실행", SOURCES))
        self.assertIsNone(ai.parse_answer(json.dumps({**RULE, "source": "10.10.10.20"}), SOURCES))
        self.assertIsNone(ai.parse_answer(json.dumps({**RULE, "action": "SHELL"}), SOURCES))
        self.assertIsNone(ai.parse_answer("[1,2]", SOURCES))

    def test_compare(self):
        self.assertEqual(ai.compare(RULE, RULE)["status"], "MATCH")
        self.assertEqual(ai.compare(RULE, {**RULE, "source": "SRC_2"})["status"], "MISMATCH")
        self.assertEqual(ai.compare(RULE, None)["status"], "NO_ANSWER")
        self.assertEqual(ai.compare(RULE, None, answered=True)["status"], "BAD_FORMAT")

    def test_prompt_has_no_addresses(self):
        analysis = {"evidence": {"qps": 2400, "base_qps": 40, "nx_ratio": 0.97,
                                 "candidates": [{"id": "SRC_1", "ip": "10.10.10.20", "name": "server-ci 역할",
                                                 "share": 0.98, "count": 1}],
                                 "example_names": ["abc.aim.internal"]}}
        text, sources = ai.build_prompt(analysis)
        self.assertNotIn("10.10.10.20", text)
        self.assertNotIn("server-ci", text)
        self.assertIn("SRC_1", sources)
        self.assertIn("NONE", sources)

    def test_fake_timeout(self):
        f = ai.FakeAI(mode="timeout")
        job = f.start("p", 0)
        self.assertIsNone(job.poll(10))
        self.assertEqual(job.poll(25)["error"], "timeout")


if __name__ == "__main__":
    unittest.main()
