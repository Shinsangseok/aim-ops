import os
import tempfile
import unittest

from control import config, sim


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

    def test_late_approval_refused_after_flood_stops(self):
        # 12-20 실측: 폭주가 끝난 뒤 승인 → 정상 쿼리만 막혔음. 이제는 늦은 승인을 거절하고 차단하지 않는다
        eng = self.run_sc("late_approve")
        k = kinds(eng)
        self.assertIn("ATTACK_SUBSIDED", k)            # 승인 대기 화면에서 먼저 알림
        self.assertIn("APPROVE_REFUSED", k)
        self.assertNotIn("BLOCKED", k)
        self.assertNotIn("RECOVERED", k)
        self.assertEqual(eng.state, "NORMAL")          # 사람이 '사건 종료'로 끝냄
        closed = next(e for e in eng.audit.events if e["kind"] == "INCIDENT_CLOSED")
        self.assertFalse(closed["data"]["verified"])

    def test_flood_ending_at_approval_not_counted_as_block_recovery(self):
        # 승인 순간 폭주가 끝남 (멈춘 지 10초 전이라 승인은 됨) → 차단 효과를 숫자로 확인 못 함
        eng = self.run_sc("ends_at_approval")
        self.assertIn("BLOCKED", kinds(eng))
        self.assertEqual(eng.state, "NEEDS_OPERATOR")
        self.assertIn("폭주가 이미 멈춘", eng.need_reason)
        self.assertNotIn("RECOVERED", kinds(eng))

    def test_memo_after_incident(self):
        eng = self.run_sc("main")
        summ = next(e for e in eng.audit.events if e["kind"] == "SUMMARY")
        det = next(e for e in eng.audit.events if e["kind"] == "DETECTED")
        self.assertEqual(summ["data"]["data"]["queries_per_sec_at_detection"], det["data"]["qps"])  # 표 숫자 = 기록 숫자
        self.assertEqual(summ["data"]["data"]["recovery_check"], "통과")
        self.assertNotIn("10.10.10.20", eng.memo_facts["data"].__repr__())   # AI에게 주는 사실에는 주소 없음
        res = next(e for e in eng.audit.events if e["kind"] == "MEMO_RESULT")
        self.assertEqual(res["data"]["status"], "OK")
        self.assertEqual(eng.snapshot()["memo"]["status"], "OK")

    def test_unblock_during_flood_detects_again_and_keeps_first_memo(self):
        # 12-20 실측: 복구 확인 뒤 폭주가 끝나기 전에 풀었더니 다시 '사람 승인'으로 감
        eng = self.run_sc("unblock_early")
        unb = next(e for e in eng.audit.events if e["kind"] == "UNBLOCKED")
        self.assertGreaterEqual(unb["data"]["blocked_qps"], 200)              # 풀 때 폭주가 아직 막히고 있었음
        self.assertEqual(eng.incident, 2)                                     # 새 사건으로 다시 탐지
        memo1 = [e for e in eng.audit.events if e["kind"] == "MEMO_RESULT" and e["incident"] == 1]
        self.assertTrue(memo1)                                                # 첫 사건 메모가 지워지지 않음
        summ = next(e for e in eng.audit.events if e["kind"] == "SUMMARY" and e["incident"] == 1)
        self.assertTrue(summ["data"]["data"]["flood_running_at_unblock"])
        blk = next(e for e in eng.audit.events if e["kind"] == "BLOCKED")
        self.assertEqual(summ["data"]["data"]["block_limit_sec"], 300)                  # 기한
        self.assertEqual(summ["data"]["data"]["block_actual_sec"], round(unb["t"] - blk["t"]))   # 실제 (기한과 섞지 않음)

    def test_memo_with_wrong_number_is_discarded(self):
        eng = self.run_sc("memo_bad")
        res = next(e for e in eng.audit.events if e["kind"] == "MEMO_RESULT")
        self.assertEqual(res["data"]["status"], "REJECTED")
        self.assertIsNone(res["data"]["text"])
        self.assertTrue(eng.snapshot()["memo"]["rows"])   # 사실 표는 남음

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

    def test_no_ai_leaves_no_ai_trace(self):
        # 12-21 AI 보류: --no-ai면 AI를 부르지 않고, 기록·사실 표·메모에 AI 줄이 없어야 한다. 흐름은 그대로
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True)
        k = kinds(eng)
        for x in ("AI_ASKED", "AI_RESULT", "MEMO_ASKED", "MEMO_RESULT"):
            self.assertNotIn(x, k)
        self.assertIn("RECOVERED", k)
        appr = next(e for e in eng.audit.events if e["kind"] == "APPROVED")
        self.assertNotIn("ai_at_approval", appr["data"])
        snap = eng.snapshot()
        self.assertFalse(snap["ai_on"])
        self.assertEqual(snap["memo"]["status"], "OFF")
        self.assertFalse(any("AI 교차 확인" in r[1] for r in snap["memo"]["rows"]))   # "NXDOMAIN"에도 AI 글자가 있어 문구로 찾음

    def test_limit_is_default_and_lets_normal_queries_through(self):
        # 12-21 결정: 기본은 속도 제한. 그 출발지는 초당 LIMIT_QPS건까지 BIND에 닿고, 넘는 것만 버림
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True)
        blk = next(e for e in eng.audit.events if e["kind"] == "BLOCKED")
        self.assertEqual(blk["data"]["mode"], "LIMIT_SRC")
        self.assertEqual(blk["data"]["limit_qps"], config.LIMIT_QPS)
        self.assertIn("RECOVERED", kinds(eng))
        rec = next(e for e in eng.audit.events if e["kind"] == "RECOVERED")
        self.assertIn("초당 %d건" % config.LIMIT_QPS, rec["data"]["checks"][0]["note"])   # 닿은 양을 보여 줌
        summ = next(e for e in eng.audit.events if e["kind"] == "SUMMARY")["data"]
        self.assertIn("속도 제한", summ["data"]["proposal"])
        self.assertFalse(any("차단" in r[1] for r in summ["rows"]))          # 표에 '차단'이라고 쓰지 않음
        self.assertIn("속도 제한 실행", [e["kind"] for e in eng.snapshot()["events"]])

    def test_block_option_keeps_old_behaviour(self):
        # --block: 예전 완전 차단. 흐름·결과가 속도 제한과 같아야 한다
        expect = {"main": "NORMAL", "two_sources": "NEEDS_OPERATOR", "ends_at_approval": "NEEDS_OPERATOR",
                  "persist": "NEEDS_OPERATOR", "late_approve": "NORMAL"}
        for name, state in expect.items():
            eng = sim.run_scenario(name, self.tmp, quiet=True, no_ai=True, block=True)
            self.assertEqual(eng.state, state, name)
            for e in [e for e in eng.audit.events if e["kind"] == "BLOCKED"]:
                self.assertEqual(e["data"]["mode"], "BLOCK_SRC", name)
                self.assertIsNone(e["data"]["limit_qps"], name)
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True, block=True)
        rec = next(e for e in eng.audit.events if e["kind"] == "RECOVERED")
        self.assertIn("허용 0건", rec["data"]["checks"][0]["note"])
        summ = next(e for e in eng.audit.events if e["kind"] == "SUMMARY")["data"]
        self.assertIn("차단", summ["data"]["proposal"])
        self.assertNotIn("속도 제한", summ["data"]["proposal"])

    def test_limit_mode_same_outcomes_as_block(self):
        # 속도 제한이어도 빈틈 잡기(남은 폭주, 이미 멈춘 폭주, 15분 상한)는 그대로
        for name, state in (("two_sources", "NEEDS_OPERATOR"), ("ends_at_approval", "NEEDS_OPERATOR"),
                            ("persist", "NEEDS_OPERATOR"), ("unblock_early", None)):
            eng = sim.run_scenario(name, self.tmp, quiet=True, no_ai=True)
            if state:
                self.assertEqual(eng.state, state, name)
        eng = sim.run_scenario("persist", self.tmp, quiet=True, no_ai=True)
        self.assertIn("격리 판단", eng.need_reason)                          # 15분이 지나면 담당자에게 넘김

    def test_buttons_refuse_in_wrong_state(self):
        eng = self.run_sc("main")
        self.assertFalse(eng.approve("x")["ok"])
        self.assertFalse(eng.unblock("x")["ok"])
        self.assertFalse(eng.close("x")["ok"])


if __name__ == "__main__":
    unittest.main()


class StandbyTest(unittest.TestCase):
    """예비 DNS 보기와 '이름 조회가 실패한 시간' (12-21 이중화 계획, 가짜 숫자)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_without_standby_snapshot_says_none(self):
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True)
        snap = eng.snapshot()
        self.assertIsNone(snap["standby"])
        self.assertNotIn("sb_probe_ok", eng.last)                 # 기록 모양은 예전 그대로
        # 폭주 중 주 DNS 조회가 실패했으므로 실패 시간이 잡히고, 예비가 없으면 두 값이 같다
        self.assertGreater(snap["impact"]["single_sec"], 0)
        self.assertEqual(snap["impact"]["single_sec"], snap["impact"]["ha_sec"])

    def test_standby_takes_over_and_returns(self):
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True, standby=True)
        k = kinds(eng)
        self.assertIn("STANDBY_SERVING", k)
        self.assertIn("STANDBY_IDLE", k)
        self.assertLess(k.index("STANDBY_SERVING"), k.index("BLOCKED"))    # 승인을 기다리는 동안 예비가 받음
        self.assertLess(k.index("BLOCKED"), k.index("STANDBY_IDLE"))       # 속도 제한 뒤 대기로 돌아감
        snap = eng.snapshot()
        n = len(config.PROBE_NAMES)
        self.assertEqual(snap["standby"]["probe_ok"], "%d/%d" % (n, n))
        self.assertFalse(snap["standby"]["serving"])
        self.assertGreater(snap["impact"]["single_sec"], 0)      # 주 DNS만 쓰는 PC는 실패를 겪음
        self.assertEqual(snap["impact"]["ha_sec"], 0)            # 두 DNS를 쓰는 PC는 겪지 않음
        self.assertEqual(eng.state, "NORMAL")                    # 예비를 붙여도 대응 흐름은 같음
        self.assertIn("RECOVERED", k)

    def test_standby_is_protected_from_response(self):
        cfg_ips = sim.config.PROTECTED_IPS
        eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True, standby=True)
        self.assertIn(sim.FAKE_STANDBY, eng.cfg.PROTECTED_IPS)
        self.assertNotIn(sim.FAKE_STANDBY, cfg_ips)              # 기본 설정은 바꾸지 않음

    def test_standby_read_failure_does_not_stop_detection(self):
        from control.sources import FakeStandby
        orig = FakeStandby.__init__

        def down(self, world, down=False):
            orig(self, world, down=True)
        FakeStandby.__init__ = down
        try:
            eng = sim.run_scenario("main", self.tmp, quiet=True, no_ai=True, standby=True)
        finally:
            FakeStandby.__init__ = orig
        k = kinds(eng)
        self.assertIn("STANDBY_DOWN", k)
        self.assertNotIn("READ_ERROR", k)                        # 예비가 죽어도 주 DNS 감시는 계속
        self.assertIn("RECOVERED", k)
        snap = eng.snapshot()
        self.assertFalse(snap["standby"]["ok"])
        self.assertIsNone(snap["standby"]["client_qps"])
        self.assertEqual(snap["impact"]["single_sec"], snap["impact"]["ha_sec"])   # 예비도 답이 없으면 차이가 없음


def quiet_engine(case, standby=True, down=False, outage=False):
    """공격이 없는 가짜 실험망 + (선택) 가짜 예비 DNS와 가짜 시험 사용자. 전환 시험만 따로 볼 때 쓴다.
    outage=True면 '주 DNS 정지' 단추를 켠 관제 (main.py --outage-demo 와 같음)."""
    from control.ai import NoAI
    from control.audit import Audit
    from control.clock import SimClock
    from control.engine import Engine
    from control.sources import FakeBlocker, FakeInjector, FakeStandby, FakeTester, FakeWorld
    clock = SimClock()
    world = FakeWorld(clock, {"attacks": []})
    cfg = config.Override(STANDBY_DNS=sim.FAKE_STANDBY, OUTAGE_DEMO=outage) if standby else config
    audit = Audit(os.path.join(case.tmp, "ft.sqlite"), os.path.join(case.tmp, "ft.jsonl"), {"run_id": "ft"})
    case.addCleanup(audit.close)
    sb = FakeStandby(world, down=down) if standby else None
    eng = Engine(clock, world, FakeBlocker(world), NoAI(), audit, injector=FakeInjector(world), cfg=cfg,
                 standby=sb, tester=FakeTester(world, sb) if standby else None)
    return eng, clock, world


def run_for(eng, clock, sec):
    end = clock.now() + sec
    while clock.now() < end:
        eng.tick()
        clock.sleep(config.POLL_SEC)


class PrimaryPowerOffTest(unittest.TestCase):
    """주 DNS 서버가 실제로 꺼진 경우 (12-22): 통계·SSH·조회가 모두 안 된다. 화면이 끄기 전 값에 멈춰 있으면 안 된다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def power(self, eng, world, on):
        if not hasattr(self, "real"):
            self.real = (world.counters, world.sources, world.probe, eng.blocker.hits)
        if on:
            world.counters, world.sources, world.probe, eng.blocker.hits = self.real
            return

        def dead(*a):
            raise OSError("No route to host")
        world.counters = world.sources = world.probe = eng.blocker.hits = dead

    def test_screen_shows_primary_down_then_back(self):
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 40)
        self.power(eng, world, False)
        run_for(eng, clock, 60)
        s = eng.snapshot()
        n = len(config.PROBE_NAMES)
        self.assertEqual(s["last"]["probe_ok"], "0/%d" % n)       # 끄기 전의 7/7에 멈춰 있지 않음
        self.assertLessEqual(s["now"] - s["last"]["t"], 2 * config.POLL_SEC)
        self.assertIsNone(s["last"]["qps"])                       # 못 읽은 숫자를 지어내지 않음
        self.assertTrue(all(not p["ok"] and p["sb_ok"] for p in s["probes"]))
        self.assertTrue(s["standby"]["ok"])
        self.assertGreater(s["primary_down_sec"], 50)
        self.assertEqual(s["impact"]["ha_sec"], 0)                # 두 DNS를 쓰는 곳은 실패 없음
        self.assertGreater(s["impact"]["single_sec"], 50)
        self.assertEqual(eng.state, "NORMAL")
        self.assertIn("주 DNS가 지금 정상이 아니라", eng.outage_test("op")["error"])
        k = kinds(eng)
        self.assertEqual((k.count("READ_ERROR"), k.count("PRIMARY_DOWN")), (1, 1))   # 2초마다 같은 줄을 쌓지 않음
        self.power(eng, world, True)
        run_for(eng, clock, 40)
        s = eng.snapshot()
        self.assertEqual(s["last"]["probe_ok"], "%d/%d" % (n, n))
        self.assertIsNotNone(s["last"]["qps"])
        self.assertIsNone(s["primary_down_sec"])
        self.assertIsNone(s["read_error"])
        k = kinds(eng)
        self.assertEqual((k.count("READ_OK"), k.count("PRIMARY_UP")), (1, 1))
        self.assertNotIn("DETECTED", k)                           # 돌아온 직후의 숫자를 공격으로 보지 않음
        self.assertTrue(eng.outage_test("op")["ok"])              # 시연도 다시 할 수 있음

    def test_unreadable_numbers_do_not_mean_down(self):
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)

        def dead(*a):
            raise RuntimeError("ssh sources 실패")
        world.sources = dead                                      # DNS는 답하는데 숫자만 못 읽음
        run_for(eng, clock, 20)
        s = eng.snapshot()
        self.assertTrue(all(p["ok"] for p in s["probes"]))
        self.assertIsNone(s["primary_down_sec"])
        self.assertIn("ssh sources", s["read_error"])
        self.assertNotIn("PRIMARY_DOWN", kinds(eng))

    def test_outage_demo_is_not_reported_as_real_failure(self):
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        self.assertTrue(eng.outage_test("op")["ok"])
        run_for(eng, clock, config.OUTAGE_SEC + 20)
        self.assertNotIn("PRIMARY_DOWN", kinds(eng))


class FailoverTestTest(unittest.TestCase):
    """지도 화면의 '전환 시험' 단추 (12-22, 가짜 숫자): 주 DNS가 시험 사용자의 질문만 버리면 예비 DNS가 받는지."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_switches_to_standby_then_returns(self):
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)                                   # 평소 값 측정(20초)이 끝난 뒤
        self.assertFalse(eng.snapshot()["failover"]["running"])
        self.assertTrue(eng.failover_test("op")["ok"])
        run_for(eng, clock, 6)
        view = eng.snapshot()["failover"]
        self.assertTrue(view["running"])
        self.assertEqual(view["phase"], "cut")
        self.assertGreater(view["via_standby"], 0)                # 시험 중에는 예비 DNS가 답함
        self.assertEqual(view["via_primary"], 0)
        run_for(eng, clock, 60)
        k = kinds(eng)
        order = ["FAILOVER_TEST", "FAILOVER_SWITCHED", "STANDBY_SERVING", "FAILOVER_RETURNED", "FAILOVER_DONE", "STANDBY_IDLE"]
        idx = [k.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        done = next(e for e in eng.audit.events if e["kind"] == "FAILOVER_DONE")["data"]
        self.assertEqual(done["failed"], 0)                       # 한 건도 실패하지 않고 넘어감
        self.assertGreaterEqual(done["via_standby"], config.FAILOVER_CUT_SEC - 2)
        self.assertEqual(done["dropped"], done["via_standby"])    # 주 DNS가 버린 수 = 예비가 대신 답한 수
        self.assertTrue(done["returned"])
        self.assertGreaterEqual(done["switch_ms"], 1000 * config.FAILOVER_TIMEOUT_SEC)
        # 운영 쪽 숫자는 그대로: 사건으로 올라가지 않고, 공격 대응 숫자·이름 조회 실패 시간도 0
        self.assertNotIn("DETECTED", k)
        self.assertEqual(eng.state, "NORMAL")
        self.assertEqual(eng.blocker.hits(), 0)
        self.assertEqual(eng.snapshot()["impact"]["single_sec"], 0)
        self.assertEqual(world.cut_until, 0.0)                    # 끝나면 주 DNS의 버림이 남지 않음
        view = eng.snapshot()["failover"]
        self.assertFalse(view["running"])
        self.assertEqual(view["via_standby"], done["via_standby"])  # 끝난 뒤에도 마지막 결과를 화면에 줌

    def test_refused_when_it_should_not_run(self):
        eng, clock, _ = quiet_engine(self, standby=False)
        run_for(eng, clock, 30)
        self.assertIsNone(eng.snapshot()["failover"])             # 예비 없이 켜면 단추 자체가 없음
        self.assertIn("예비 DNS 없이", eng.failover_test("op")["error"])

        eng, clock, _ = quiet_engine(self)
        run_for(eng, clock, 4)
        self.assertIn("평소 상태", eng.failover_test("op")["error"])      # 평소 값 측정 중
        run_for(eng, clock, 30)
        self.assertTrue(eng.failover_test("op")["ok"])
        self.assertIn("이미 진행 중", eng.failover_test("op")["error"])   # 두 번 누름

        eng, clock, _ = quiet_engine(self, down=True)
        run_for(eng, clock, 30)
        self.assertIn("예비 DNS가 응답하지", eng.failover_test("op")["error"])   # 예비가 꺼져 있으면 시작하지 않음
        self.assertNotIn("FAILOVER_TEST", kinds(eng))

        eng = sim.run_scenario("reject", self.tmp, quiet=True, no_ai=True, standby=True)
        self.assertEqual(eng.state, "NEEDS_OPERATOR")
        self.assertIn("평소 상태", eng.failover_test("op")["error"])      # 사건 처리 중

    def test_stop_button_ends_it_at_once(self):
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)
        self.assertFalse(eng.failover_stop("op")["ok"])           # 진행 중인 시험이 없으면 거절
        eng.failover_test("op")
        run_for(eng, clock, 6)
        self.assertGreater(world.cut_until, clock.now())
        self.assertTrue(eng.failover_stop("op")["ok"])
        self.assertEqual(world.cut_until, 0.0)                    # 주 DNS의 버림이 바로 풀림
        done = next(e for e in eng.audit.events if e["kind"] == "FAILOVER_DONE")
        self.assertEqual(done["data"]["why"], "사람이 바로 복귀시킴")
        self.assertEqual(done["actor"], "op")
        self.assertFalse(eng.snapshot()["failover"]["running"])

    def test_cut_command_failure_starts_nothing(self):
        eng, clock, _ = quiet_engine(self)
        run_for(eng, clock, 30)

        def boom(sec):
            raise RuntimeError("ssh cut 실패")
        eng.blocker.cut = boom
        self.assertFalse(eng.failover_test("op")["ok"])
        self.assertIn("FAILOVER_ERROR", kinds(eng))
        self.assertFalse(eng.snapshot()["failover"]["running"])   # 시험 사용자를 돌리지 않음


class OutageDemoTest(unittest.TestCase):
    """지도 화면의 '주 DNS 정지' 단추 (12-22, 가짜 숫자): 주 DNS가 모든 질문을 잠깐 버리면 예비 DNS가 이어받고,
    기한이 지나면 사람 손 없이 주 DNS로 돌아오는지. 평소에는 꺼져 있어야 한다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def data(self, eng, kind):
        return next(e for e in eng.audit.events if e["kind"] == kind)["data"]

    def test_off_unless_turned_on(self):
        self.assertFalse(config.OUTAGE_DEMO)                      # 기본값은 끔
        eng, clock, world = quiet_engine(self)                    # 예비 DNS는 있지만 정지 시연은 켜지 않음
        run_for(eng, clock, 30)
        self.assertIsNone(eng.snapshot()["outage"])               # 화면에 단추가 없음
        self.assertIn("켜져 있지 않음", eng.outage_test("op")["error"])
        self.assertEqual(world.out_until, 0.0)                    # 주 DNS에 명령을 보내지 않음
        self.assertNotIn("OUTAGE_TEST", kinds(eng))
        eng, clock, world = quiet_engine(self, standby=False)
        run_for(eng, clock, 30)
        self.assertIsNone(eng.snapshot()["outage"])               # 예비 DNS 없이는 켤 수 없음

    def test_standby_takes_over_and_primary_comes_back_by_itself(self):
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        base = eng.det.base_qps
        self.assertEqual(eng.snapshot()["outage"], {"running": False, "cut_sec": config.OUTAGE_SEC})
        self.assertTrue(eng.outage_test("op")["ok"])
        run_for(eng, clock, 14)
        snap = eng.snapshot()
        view = snap["outage"]
        self.assertTrue(view["running"])
        self.assertEqual(view["phase"], "cut")
        self.assertTrue(view["down"])                             # 주 DNS: 정상 조회 0건
        self.assertEqual(snap["last"]["probe_ok"], "0/%d" % len(config.PROBE_NAMES))
        self.assertTrue(snap["standby"]["ok"])                    # 예비 DNS는 전부 답함
        self.assertTrue(view["switched"])                         # 사용자 질문이 예비 DNS로 넘어옴 (사람 승인 없음)
        self.assertEqual(eng.state, "NORMAL")
        run_for(eng, clock, 60)
        k = kinds(eng)
        order = ["OUTAGE_TEST", "OUTAGE_DOWN", "OUTAGE_SWITCHED", "OUTAGE_RELEASED", "OUTAGE_DONE"]
        idx = [k.index(x) for x in order]
        self.assertEqual(idx, sorted(idx))
        done = self.data(eng, "OUTAGE_DONE")
        self.assertTrue(done["recovered"])                        # 주 DNS가 다시 전부 답함
        self.assertIn(done["cut_sec"], (config.OUTAGE_SEC, config.OUTAGE_SEC + config.POLL_SEC))
        self.assertEqual(done["impact_ha_sec"], 0)                # 두 DNS를 쓰는 곳: 실패 시간 0
        self.assertGreaterEqual(done["impact_single_sec"], config.OUTAGE_SEC - 2 * config.POLL_SEC)   # 주 DNS만 쓰는 곳: 정지 시간만큼
        self.assertGreater(done["sb_max_qps"], 5)                 # VPN 사용자 질문(가짜 초당 15건)이 넘어옴
        self.assertGreater(done["dropped"], 0)
        self.assertEqual(self.data(eng, "OUTAGE_RELEASED")["why"], "정지 시간 끝")
        self.assertLessEqual(world.out_until, clock.now())        # 주 DNS의 버림이 남지 않음
        self.assertEqual(world.probe(config.PROBE_NAMES)[0]["ok"], True)
        # 공격 대응 쪽은 그대로: 사건으로 올라가지 않고, 공격으로 버린 수도 0
        self.assertNotIn("DETECTED", k)
        self.assertEqual(eng.blocker.hits(), 0)
        # 정지 중의 0에 가까운 값을 평소 값으로 배우지 않음 → 돌아온 평소 질문을 폭주로 보지 않음
        self.assertGreater(eng.det.base_qps, base * 0.9)
        view = eng.snapshot()["outage"]
        self.assertFalse(view["running"])
        self.assertTrue(view["recovered"])                        # 끝난 뒤에도 마지막 결과를 화면에 줌
        self.assertEqual(view["impact"]["ha_sec"], 0)

    def test_refused_when_it_should_not_run(self):
        eng, clock, _ = quiet_engine(self, outage=True)
        run_for(eng, clock, 4)
        self.assertIn("평소 상태", eng.outage_test("op")["error"])           # 평소 값 측정 중
        run_for(eng, clock, 30)
        self.assertTrue(eng.failover_test("op")["ok"])
        self.assertIn("전환 시험이 진행 중", eng.outage_test("op")["error"])  # 전환 시험과 겹치지 않음
        eng.failover_stop("op")
        self.assertTrue(eng.outage_test("op")["ok"])
        self.assertIn("이미 진행 중", eng.outage_test("op")["error"])        # 두 번 누름
        self.assertIn("정지 시연이 진행 중", eng.failover_test("op")["error"])
        self.assertIn("정지 시연이 진행 중", eng.inject("op")["error"])      # 정지 중에는 공격 시연을 시작하지 않음

        eng, clock, world = quiet_engine(self, down=True, outage=True)
        run_for(eng, clock, 30)
        self.assertIn("예비 DNS가 모든 이름에 답하지", eng.outage_test("op")["error"])   # 예비가 꺼져 있으면 멈추지 않음
        self.assertEqual(world.out_until, 0.0)
        self.assertNotIn("OUTAGE_TEST", kinds(eng))

        eng = sim.run_scenario("reject", self.tmp, quiet=True, no_ai=True, standby=True, outage_demo=True)
        self.assertEqual(eng.state, "NEEDS_OPERATOR")
        self.assertIn("평소 상태", eng.outage_test("op")["error"])           # 사건 처리 중

    def test_restore_button_releases_at_once(self):
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        self.assertFalse(eng.outage_stop("op")["ok"])             # 진행 중인 정지가 없으면 거절
        eng.outage_test("op")
        run_for(eng, clock, 6)
        self.assertGreater(world.out_until, clock.now())
        self.assertTrue(eng.outage_stop("op")["ok"])
        self.assertLessEqual(world.out_until, clock.now())        # 주 DNS의 버림이 바로 풀림
        self.assertEqual(eng.snapshot()["outage"]["phase"], "return")
        self.assertIn("이미 풀렸음", eng.outage_stop("op")["error"])
        rel = next(e for e in eng.audit.events if e["kind"] == "OUTAGE_RELEASED")
        self.assertEqual((rel["actor"], rel["data"]["why"]), ("op", "사람이 바로 복구시킴"))
        run_for(eng, clock, 10)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertTrue(done["recovered"])
        self.assertLess(done["cut_sec"], 10)
        self.assertIn("사람이 바로 복구시킴", done["why"])

    def test_standby_failing_midway_restores_primary_at_once(self):
        """안전장치: 정지 중에 예비 DNS까지 답하지 않으면 기한을 기다리지 않고 주 DNS를 바로 푼다."""
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        eng.outage_test("op")
        run_for(eng, clock, 6)
        eng.standby.down = True
        run_for(eng, clock, 2)
        self.assertLessEqual(world.out_until, clock.now())
        self.assertEqual(self.data(eng, "OUTAGE_RELEASED")["why"], "예비 DNS가 답하지 않아 바로 복구")
        run_for(eng, clock, 10)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertTrue(done["recovered"])
        self.assertLess(done["cut_sec"], 12)
        self.assertEqual(done["sb_bad"], 1)

    def test_command_failure_starts_nothing(self):
        eng, clock, _ = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)

        def boom(sec):
            raise RuntimeError("ssh outage 실패: 주 DNS 정지 시연이 켜져 있지 않음 (허용 파일 없음)")
        eng.blocker.outage = boom
        r = eng.outage_test("op")
        self.assertFalse(r["ok"])
        self.assertIn("허용 파일 없음", self.data(eng, "OUTAGE_ERROR")["error"])   # 주 DNS 쪽이 거부한 이유가 기록에 남음
        self.assertFalse(eng.snapshot()["outage"]["running"])

    def test_primary_not_answering_after_release_is_reported_not_hidden(self):
        """풀린 뒤에도 주 DNS가 답하지 않으면 '복구 확인'이라고 하지 않는다."""
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        eng.outage_test("op")
        run_for(eng, clock, 6)
        world.probe = lambda names: [{"name": n, "ok": False, "ms": 1000.0} for n in names]   # 주 DNS가 계속 답하지 않음
        eng.outage_stop("op")
        run_for(eng, clock, config.OUTAGE_TAIL_SEC + 6)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertFalse(done["recovered"])
        self.assertIn("아직 전부 답하지 않음", done["why"])
        view = eng.snapshot()["outage"]
        self.assertFalse(view["running"])
        self.assertIs(view["recovered"], False)

    def test_slow_rounds_while_primary_is_silent_do_not_distort_the_numbers(self):
        """12-22 운영에서 본 것: 주 DNS가 전혀 답하지 않으면 관제의 한 회차가 길어진다 (그때 약 9초).
        그래도 정지 시간은 주 DNS의 기한(30초)으로, 주 DNS만 쓰는 곳의 실패 시간은 정지 시간에 가깝게 남아야 한다.
        고치기 전에는 정지 33초, 실패 시간 14.5초로 기록됐다."""
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        self.assertTrue(eng.outage_test("op")["ok"])
        slow = 9
        while eng.snapshot()["outage"]["phase"] == "cut":         # 정지 중에는 회차 사이가 9초
            eng.tick()
            clock.sleep(slow)
        run_for(eng, clock, 30)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertTrue(done["recovered"])
        self.assertEqual(done["cut_sec"], config.OUTAGE_SEC)       # 관제가 늦게 봤어도 정지 시간은 주 DNS의 기한
        self.assertEqual(self.data(eng, "OUTAGE_RELEASED")["after_sec"], config.OUTAGE_SEC)
        self.assertEqual(eng.snapshot()["outage"]["cut_took"], config.OUTAGE_SEC)
        self.assertEqual(done["impact_ha_sec"], 0)
        self.assertGreaterEqual(done["impact_single_sec"], config.OUTAGE_SEC - slow)   # 절반으로 줄지 않음
        self.assertLessEqual(done["impact_single_sec"], config.OUTAGE_SEC + slow)

    def test_release_by_person_keeps_the_time_it_was_pressed(self):
        """사람이 '바로 복구'를 누른 경우의 정지 시간은 누른 때까지다 (기한이 아니라)."""
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        self.assertTrue(eng.outage_test("op")["ok"])
        run_for(eng, clock, 10)
        self.assertTrue(eng.outage_stop("op")["ok"])
        run_for(eng, clock, 30)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertLess(done["cut_sec"], config.OUTAGE_SEC)
        self.assertIn(done["cut_sec"], (10, 10 + config.POLL_SEC))

    def test_press_right_after_the_deadline_is_not_recorded_as_a_person_release(self):
        """기한이 지난 직후(관제가 다음 회차를 돌기 전)에 '바로 복구'가 눌려도 사람이 푼 것으로 기록하지 않는다.
        12-22 운영 2회차: 31초에 눌린 단추 때문에 결과가 '사람이 바로 복구시킴'으로 남았다."""
        eng, clock, world = quiet_engine(self, outage=True)
        run_for(eng, clock, 30)
        self.assertTrue(eng.outage_test("op")["ok"])
        run_for(eng, clock, config.OUTAGE_SEC)                    # 마지막 회차는 기한 2초 전. 지금 시각이 기한
        view = eng.snapshot()["outage"]
        self.assertEqual((view["phase"], view["left_sec"]), ("cut", 0))   # 화면은 아직 '정지 중 · 남은 0초'
        clock.sleep(1)                                            # 기한을 1초 넘김. 회차는 아직 돌지 않음
        self.assertGreater(clock.now(), eng.og["cut_until"])
        res = eng.outage_stop("op")
        self.assertFalse(res["ok"])
        self.assertIn("이미 끝남", res["error"])
        run_for(eng, clock, 30)
        done = self.data(eng, "OUTAGE_DONE")
        self.assertEqual(done["cut_sec"], config.OUTAGE_SEC)      # 정지 시간은 주 DNS의 기한
        self.assertIn("정지 시간 끝", done["why"])
        self.assertNotIn("사람", done["why"])
        rel = next(e for e in eng.audit.events if e["kind"] == "OUTAGE_RELEASED")
        self.assertEqual(rel["actor"], "system")
        self.assertTrue(done["recovered"])


class ProberTest(unittest.TestCase):
    """정상 조회 확인이 이름을 한꺼번에 묻는지 (12-22). DNS가 전혀 답하지 않아도 관제의 한 회차가 길어지지 않게."""

    def test_names_are_asked_at_once_and_order_is_kept(self):
        import time
        from unittest import mock
        from control import sources

        def no_answer(server, name, timeout=1.0, **kw):
            time.sleep(0.3)                                       # 답을 기다리는 시간
            ok = not name.startswith("zot")
            return {"ok": ok, "ms": 3.0 if ok else None}

        with mock.patch.object(sources.dnsproto, "query", no_answer):
            t0 = time.monotonic()
            res = sources.DnsProber("192.0.2.1").probe(config.PROBE_NAMES)
            took = time.monotonic() - t0
        self.assertLess(took, 0.3 * len(config.PROBE_NAMES) / 2)  # 하나씩 물으면 0.3초 × 이름 수(2.1초)가 걸린다
        self.assertEqual([r["name"] for r in res], list(config.PROBE_NAMES))
        self.assertEqual([r["ok"] for r in res], [not n.startswith("zot") for n in config.PROBE_NAMES])
        self.assertEqual(next(r["ms"] for r in res if not r["ok"]), 1000.0)

    def test_send_error_is_still_a_read_error(self):
        """질문을 보내지도 못한 경우는 '답이 없음'으로 치지 않고 예전처럼 읽기 실패로 올린다 (그 회차는 판단하지 않음)."""
        from unittest import mock
        from control import sources

        def boom(server, name, timeout=1.0, **kw):
            raise OSError("network is unreachable")

        with mock.patch.object(sources.dnsproto, "query", boom):
            with self.assertRaises(OSError):
                sources.DnsProber("192.0.2.1").probe(config.PROBE_NAMES)


class ButtonErrorTest(unittest.TestCase):
    """단추가 부른 바깥 명령이 실패해도 화면에는 이유가 보여야 한다 (12-22).
    예전에는 오류가 그대로 새어 나가 화면 서버가 답을 못 했고, 화면은 '관제 프로그램에 연결 안 됨'이라고 보여 줬다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_inject_while_previous_attack_still_running_says_so(self):
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)

        def busy():
            raise RuntimeError('ssh start 실패: {"ok":false,"error":"이미 실행 중"}')
        eng.injector.start = busy
        res = eng.inject("op")                                    # 오류를 던지지 않고 이유를 답한다
        self.assertFalse(res["ok"])
        self.assertIn("이미 나가는 중", res["error"])
        self.assertEqual(eng.state, "NORMAL")
        self.assertIn("INJECT_ERROR", kinds(eng))
        self.assertNotIn("INJECT", kinds(eng))                    # 시작됐다고 기록하지 않음

        def slow():
            raise TimeoutError("ssh timed out")
        eng.injector.start = slow
        res = eng.inject("op")
        self.assertFalse(res["ok"])
        self.assertIn("시작 명령 실패", res["error"])

    def test_stop_inject_failure_is_answered(self):
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)

        def broken():
            raise RuntimeError("ssh stop 실패: Connection timed out")
        eng.injector.stop = broken
        res = eng.stop_inject("op")
        self.assertFalse(res["ok"])
        self.assertIn("중지 명령 실패", res["error"])
        self.assertNotIn("INJECT_STOP", kinds(eng))

    def test_web_always_answers_a_button_even_if_it_blows_up(self):
        """화면 서버: 단추 처리 중 예상 못 한 오류가 나도 연결을 끊지 않고 JSON으로 답한다."""
        import json
        import urllib.error
        import urllib.request
        from control import web
        eng, clock, world = quiet_engine(self)
        run_for(eng, clock, 30)
        srv = web.serve(eng, host="127.0.0.1", port=0)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        code = json.load(urllib.request.urlopen(base + "/api/state", timeout=5))["approve_code"]

        def post(name):
            req = urllib.request.Request(base + "/api/" + name, method="POST", headers={"Content-Type": "application/json"},
                                         data=json.dumps({"operator": "op", "code": code}).encode())
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, json.load(e)

        def boom(operator):
            raise ValueError("예상 못 한 오류")
        eng.close = boom
        status, body = post("close")                              # 연결이 끊기면 여기서 예외가 난다
        self.assertEqual(status, 500)
        self.assertFalse(body["ok"])
        self.assertIn("관제 안에서 오류", body["error"])
        status, body = post("reject")                             # 그 뒤에도 다른 단추는 그대로 동작
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": False, "error": "거부할 것이 없음"})
