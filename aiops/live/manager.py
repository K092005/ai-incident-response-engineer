"""P10.4 In-process registry of live sessions (one background thread each)."""
from __future__ import annotations

import threading

from aiops.live.feed import ReplayFeed
from aiops.live.session import RCA_DELAY_SEC, TICK_SEC, LiveSession

MAX_ACTIVE = 3
ACTIVE = ("created", "warming_up", "running")

_sessions: dict[str, LiveSession] = {}
_lock = threading.Lock()


class TooManySessions(RuntimeError):
    pass


def start_replay(case_id: str, speed: float = 10.0, rca_delay_sec: float = RCA_DELAY_SEC,
                 tick_sec: float = TICK_SEC, started_by: str | None = None) -> LiveSession:
    with _lock:
        active = [s for s in _sessions.values() if s.status in ACTIVE]
        if len(active) >= MAX_ACTIVE:
            raise TooManySessions(f"{len(active)} live sessions already running (max {MAX_ACTIVE}); stop one first")
        s = LiveSession(ReplayFeed(case_id, speed=speed), tick_sec=tick_sec, rca_delay_sec=rca_delay_sec,
                        started_by=started_by)
        _sessions[s.session_id] = s
    return s.start()


def get(session_id: str) -> LiveSession | None:
    return _sessions.get(session_id)


def all_sessions() -> list[LiveSession]:
    return sorted(_sessions.values(), key=lambda s: -s.created_wall)


def stop(session_id: str) -> bool:
    s = _sessions.get(session_id)
    if s is None:
        return False
    s.stop()
    return True
