"""시계. 실제 시계와, 시뮬레이터용 가상 시계(기다리지 않고 시간만 넘김)."""
from __future__ import annotations

import time


class RealClock:
    """프로그램을 켠 뒤 지난 초. 화면·실행 기록에 "몇 초째"로 보이게 함 (실제 시각은 감사 로그의 wall에 따로 남음)."""

    def __init__(self):
        self.t0 = time.monotonic()

    def now(self) -> float:
        return round(time.monotonic() - self.t0, 1)

    def sleep(self, sec: float) -> None:
        time.sleep(sec)


class SimClock:
    """가상 시계. speed=0이면 즉시 넘기고, speed=1이면 실제 시간만큼 기다린다 (화면 확인용)."""

    def __init__(self, start: float = 0.0, speed: float = 0.0):
        self.t = start
        self.speed = speed

    def now(self) -> float:
        return self.t

    def sleep(self, sec: float) -> None:
        if self.speed > 0:
            time.sleep(sec / self.speed)
        self.t += sec
