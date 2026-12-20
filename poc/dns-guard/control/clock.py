"""시계. 실제 시계와, 시뮬레이터용 가상 시계(기다리지 않고 시간만 넘김)."""
from __future__ import annotations

import time


class RealClock:
    def now(self) -> float:
        return time.time()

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
