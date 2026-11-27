"""Replays a recorded case as if it were live telemetry.

`ReplayStream` yields growing windows of the case in time order. The online
detectors only ever see data up to the current replay time, which is what
makes the evaluation honest: no detector can look at the future.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from aiops import config
from aiops.data.loader import CaseData, load_case


@dataclass
class ReplayTick:
    now: float              # current replay time (exclusive upper bound of visible data)
    visible: CaseData       # all telemetry with timestamp < now


class ReplayStream:
    def __init__(self, case: CaseData | str, step_sec: int = 60, start_after_sec: int = config.WARMUP_SEC):
        self.case = load_case(case) if isinstance(case, str) else case
        self.step = step_sec
        self.start_after = start_after_sec

    def __iter__(self) -> Iterator[ReplayTick]:
        start, end = self.case.start, self.case.end
        t = start + self.start_after
        while t <= end + self.step:
            yield ReplayTick(now=t, visible=self.case.window(start, t))
            t += self.step
