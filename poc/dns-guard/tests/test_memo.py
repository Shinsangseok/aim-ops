import json
import unittest

from control import memo

DATA = {"incident": 1, "detected_at_sec": 69, "ended_at_sec": 516, "duration_sec": 447, "duration_min": 7,
        "queries_per_sec_at_detection": 1936, "normal_queries_per_sec": 23, "nonexistent_name_pct": 98,
        "source": "SRC_1", "source_share_pct": 98, "follow_up": ["출처 SRC_1 서버 점검"]}
FACTS = {"data": DATA, "labels": {"SRC_1": "server-ci 역할(10.10.10.20)"}}
GOOD = "켠 뒤 69초에 랜덤 서브도메인 공격을 탐지했고 쿼리의 98%가 SRC_1에서 왔습니다. 초당 1,936건이었고 약 7분 뒤 끝났습니다."


class MemoCheckTest(unittest.TestCase):
    def test_good_passes_and_label_is_shown_as_name(self):
        self.assertEqual(memo.check(GOOD, DATA), [])
        r = memo.read_answer(json.dumps({"memo": GOOD}, ensure_ascii=False), FACTS)
        self.assertEqual(r["status"], "OK")
        self.assertIn("server-ci 역할(10.10.10.20)", r["text"])   # 검사 뒤에 이름으로 바꿈

    def test_number_not_in_record(self):
        p = memo.check(GOOD + " 영향받은 서버는 17대입니다.", DATA)
        self.assertTrue(any("17" in x for x in p))
        p = memo.check(GOOD.replace("약 7분", "약 8분"), DATA)    # 단위를 바꾸거나 계산하면 걸림
        self.assertTrue(any("숫자" in x for x in p))

    def test_address_command_hanzi_label(self):
        self.assertIn("주소가 들어 있음", memo.check(GOOD + " 출처는 10.10.10.20입니다.", DATA))
        self.assertIn("명령처럼 보이는 글", memo.check(GOOD + " sudo nft flush ruleset 실행.", DATA))
        self.assertIn("한자·일본 글자 섞임", memo.check(GOOD + " 已恢复.", DATA))
        self.assertTrue(any("이름표" in x for x in memo.check(GOOD + " SRC_2도 의심.", DATA)))
        self.assertIn("한국어가 아님", memo.check("The flood from SRC_1 was detected at 69 seconds.", DATA))

    def test_bad_format(self):
        self.assertEqual(memo.read_answer("그냥 글", FACTS)["status"], "BAD_FORMAT")
        self.assertEqual(memo.read_answer(None, FACTS)["status"], "NO_ANSWER")

    def test_prompt_labels_carry_units(self):
        p = memo.prompt_data(DATA)
        self.assertEqual(p["탐지 때 DNS 쿼리 수"], "초당 1936건")
        self.assertEqual(p["NXDOMAIN(없는 도메인) 응답 비율"], "98%")

    def test_prompt_has_no_address(self):
        self.assertNotIn("10.10.10.20", memo.build_prompt(DATA))


if __name__ == "__main__":
    unittest.main()
