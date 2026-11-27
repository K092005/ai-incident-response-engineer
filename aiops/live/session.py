"""P10.3 LiveSession: runs the incident-response loop on a TelemetryFeed.

Every tick (TICK_SEC of feed time):
  1. take the snapshot of telemetry visible at `now` (complete buckets only)
  2. run all detectors on it; anomalies not seen before are emitted
  3. correlate; incident groups get STABLE ids across ticks (a group keeps
     the id of the live incident whose trigger events it contains)
  4. an incident opens when its group first contains a trigger-detector
     event (the same rule as batch mode)
  5. RCA_DELAY_SEC of feed time after opening - enough post-onset evidence -
     RCA + agent run on the data visible at that moment and the incident is
     persisted (status AWAITING_APPROVAL). Engineers approve in the dashboard.

Everything the dashboard needs is appended to an event log (monotonic `seq`)
that the API streams with Server-Sent Events.
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field

from aiops import config
from aiops.contracts import Incident, new_id
from aiops.correlation.grouping import correlate
from aiops.db.session import session_scope
from aiops.detection.runner import estimated_onset, run_detection, trigger_detectors
from aiops.live.feed import ReplayFeed, TelemetryFeed
from aiops.topology.graph import app_graph

TICK_SEC = 20
RCA_DELAY_SEC = 60          # live eval: AC@1 is the same at 60 s and 300 s, so diagnose early

# ---------------------------------------------------------------- one-time model warm-up
# Loading the detectors, PyTorch and the embedding model takes ~50 s on the
# development laptop. It happens once per process (started in the background
# when the API boots); sessions only wait if they start before it is done.
_WARM = threading.Event()
_WARM_LOCK = threading.Lock()
WARM_STATE = {"status": "cold", "seconds": None, "error": None}


def ensure_warm(with_kb: bool = True) -> None:
    if _WARM.is_set():
        return
    with _WARM_LOCK:
        if _WARM.is_set():
            return
        t0 = time.time()
        WARM_STATE["status"] = "warming"
        try:
            from aiops.detection import runner
            runner.params()
            for app in ("online-boutique", "sock-shop", "train-ticket"):
                runner._iforest(app)
                runner._lstm(app)
            if with_kb:
                from aiops.knowledge.index import kb
                kb()
            WARM_STATE.update(status="ready", seconds=round(time.time() - t0, 1))
        except Exception as e:
            WARM_STATE.update(status="failed", error=f"{type(e).__name__}: {e}")
        finally:
            _WARM.set()


def warm_in_background() -> None:
    threading.Thread(target=ensure_warm, name="model-warm-up", daemon=True).start()


@dataclass
class LiveIncident:
    incident_id: str
    opened_at: float                       # feed time when it was detected
    rca_due_at: float = 0.0                # feed time when RCA + agent will run
    keys: set = field(default_factory=set)  # (fingerprint, timestamp) of its trigger events
    incident: Incident | None = None
    investigated: bool = False
    investigated_at: float | None = None
    top: str | None = None
    confidence: float | None = None
    rca_status: str | None = None
    recommendation: dict | None = None
    rca_candidates: list = field(default_factory=list)
    probes: dict = field(default_factory=dict)   # eval only: delay -> ranked candidate services

    def summary(self) -> dict:
        inc = self.incident
        return {"incident_id": self.incident_id, "opened_at": self.opened_at,
                "start_time": inc.start_time if inc else None,
                "severity": inc.max_severity if inc else None,
                "affected_services": inc.affected_services if inc else [],
                "n_raw_alerts": inc.n_raw_alerts if inc else 0,
                "investigated": self.investigated, "investigated_at": self.investigated_at,
                "rca_due_at": self.rca_due_at,
                "top_candidate": self.top, "confidence": self.confidence, "rca_status": self.rca_status,
                "recommendation": self.recommendation}


class LiveSession:
    def __init__(self, feed: TelemetryFeed, tick_sec: float = TICK_SEC, rca_delay_sec: float = RCA_DELAY_SEC,
                 persist: bool = True, run_agent: bool = True, method: str = "evidence",
                 probe_delays: tuple[float, ...] = (), started_by: str | None = None):
        self.session_id = f"LIVE-{uuid.uuid4().hex[:8]}"
        self.started_by = started_by      # signed-in user who started it (None for evaluation runs)
        self.feed = feed
        self.tick_sec = tick_sec
        self.rca_delay = rca_delay_sec
        self.persist = persist
        self.run_agent = run_agent
        self.method = method
        self.probe_delays = tuple(sorted(probe_delays))   # evaluation: extra RCA snapshots after opening
        self.status = "created"
        self.error: str | None = None
        self.log: list[dict] = []
        self.cond = threading.Condition()
        self.incidents: list[LiveIncident] = []
        self.seen: set = set()
        self.events: list = []
        self.tick_latency: list[float] = []
        self.investigation_latency: list[float] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.created_wall = time.time()
        self.app = feed.info.application
        self.graph = app_graph(self.app)
        self.trigger = trigger_detectors()

    # ------------------------------------------------------------------ event log
    def emit(self, type_: str, at: float | None = None, **data) -> None:
        """`at`: feed time the event refers to (defaults to the feed clock now;
        events produced while processing a tick are stamped with the tick time)."""
        with self.cond:
            self.log.append({"seq": len(self.log), "type": type_, "sim_time": self.feed.now() if at is None else at,
                             "wall_time": time.time(), **data})
            self.cond.notify_all()

    def events_after(self, seq: int) -> list[dict]:
        with self.cond:
            return self.log[seq + 1:] if seq >= 0 else list(self.log)

    def wait_for_events(self, after: int, timeout: float = 15.0) -> list[dict]:
        with self.cond:
            if len(self.log) <= after + 1 and self.status in ("created", "warming_up", "running"):
                self.cond.wait(timeout)
            return self.log[after + 1:]

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "LiveSession":
        self._thread = threading.Thread(target=self._run, name=self.session_id, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def run_blocking(self) -> "LiveSession":
        self._run()
        return self

    def state(self) -> dict:
        info = self.feed.info
        now = self.feed.now()
        span = (info.end - info.start) if info.end else None
        return {"session_id": self.session_id, "status": self.status, "error": self.error,
                "started_by": self.started_by,
                "feed": {"id": info.feed_id, "application": info.application, "source": info.source,
                         "start": info.start, "end": info.end,
                         "speed": getattr(self.feed, "speed", None)},
                "now": now, "progress": ((now - info.start) / span) if span else None,
                "warmup_end": info.start + config.WARMUP_SEC,
                "tick_sec": self.tick_sec, "rca_delay_sec": self.rca_delay,
                "n_anomalies": len(self.events), "incidents": [i.summary() for i in self.incidents],
                "tick_latency_ms": {"last": round(self.tick_latency[-1] * 1000, 1) if self.tick_latency else None,
                                    "max": round(max(self.tick_latency) * 1000, 1) if self.tick_latency else None},
                "last_seq": len(self.log) - 1}

    # ------------------------------------------------------------------ main loop
    def _warm_up(self) -> None:
        """Models must be loaded before the clock starts, so ticks stay fast."""
        if not _WARM.is_set():
            self.emit("warming_up", message="loading detection models and knowledge index (first session only)")
        ensure_warm(with_kb=self.run_agent)

    def _run(self) -> None:
        self.status = "warming_up"
        self._warm_up()
        if isinstance(self.feed, ReplayFeed):
            self.feed.restart_clock()
        self.status = "running"
        self.emit("started", feed=self.feed.info.__dict__, tick_sec=self.tick_sec, rca_delay_sec=self.rca_delay)
        try:
            t = self.feed.info.start
            while not self._stop.is_set():
                t = t + self.tick_sec
                self.feed.wait_until(t)
                self._tick()
                if self.feed.finished():
                    break
            # anything still waiting for its diagnosis delay is investigated with what exists
            snap = self.feed.snapshot()
            for li in self.incidents:
                for d in self.probe_delays:
                    if d not in li.probes:
                        self._probe(li, d, snap)
                if not li.investigated and not self._stop.is_set():
                    self._investigate(li, final=True)
            self.status = "stopped" if self._stop.is_set() else "finished"
            self.emit(self.status, summary=self._summary())
        except Exception as e:  # never kill the API process
            self.status, self.error = "failed", f"{type(e).__name__}: {e}"
            self.emit("failed", error=self.error, trace=traceback.format_exc()[-2000:])

    def _tick(self) -> None:
        now = self.feed.now()
        t0 = time.perf_counter()
        snap = self.feed.snapshot()
        events = run_detection(snap) if not snap.metrics.empty else []
        fresh = [e for e in events if (e.fingerprint, e.timestamp) not in self.seen]
        for e in fresh:
            self.seen.add((e.fingerprint, e.timestamp))
        self.events = events
        groups = correlate(events, self.app, self.graph, snap.case_id, trigger=self.trigger)
        self.tick_latency.append(time.perf_counter() - t0)

        self.emit("tick", at=now, now=now, visible_until=now, n_anomalies=len(events),
                  latency_ms=round(self.tick_latency[-1] * 1000, 1))
        for e in sorted(fresh, key=lambda e: e.timestamp):
            self.emit("anomaly", at=e.timestamp, event={"timestamp": e.timestamp, "service": e.service, "signal_type": e.signal_type,
                                        "detector": e.detector, "metric_name": e.metric_name,
                                        "score": round(e.score, 3), "severity": e.severity,
                                        "trigger": e.detector in self.trigger,
                                        "snippet": e.log_snippets[0][:200] if e.log_snippets else None})

        for g in groups:
            if g.max_severity == "info":
                continue
            keys = {(e.fingerprint, e.timestamp) for e in g.events if e.detector in self.trigger}
            li = next((x for x in self.incidents if x.keys & keys), None)
            if li is None:
                li = LiveIncident(incident_id=new_id("INC"), opened_at=now, rca_due_at=now + self.rca_delay, keys=keys)
                self.incidents.append(li)
                g.incident_id = li.incident_id
                li.incident = g
                self.emit("incident_opened", at=now, incident=li.summary())
                continue
            if li.investigated:
                continue
            before = set(li.incident.affected_services) if li.incident else set()
            li.keys |= keys
            g.incident_id = li.incident_id
            li.incident = g
            if set(g.affected_services) != before:
                self.emit("incident_updated", at=now, incident=li.summary())

        for li in self.incidents:
            for d in self.probe_delays:
                if d not in li.probes and now >= li.opened_at + d:
                    self._probe(li, d, snap)
            if not li.investigated and now >= li.opened_at + self.rca_delay:
                self._investigate(li)

    def _probe(self, li: LiveIncident, delay: float, snap) -> None:
        """Evaluation only: RCA ranking with the data visible `delay` s after opening."""
        from aiops.rca.engine import run_rca
        if li.incident is None:
            return
        onset = estimated_onset(li.incident, self.app)
        r = run_rca(snap, onset, self.events, li.incident_id, method=self.method, with_explanation=False)
        li.probes[delay] = [c.service for c in r.candidates]

    def _investigate(self, li: LiveIncident, final: bool = False) -> None:
        from aiops.rca.engine import run_rca
        from aiops.service.pipeline import investigate_and_persist, open_incident
        inc = li.incident
        if inc is None:
            return
        t0 = time.perf_counter()
        self.emit("investigating", incident_id=li.incident_id)
        snap = self.feed.snapshot()
        onset = estimated_onset(inc, self.app)
        inc.case_id = snap.case_id
        if self.persist and self.run_agent:
            with session_scope() as s:
                row = open_incident(s, inc, self.feed.info.source, onset, "live-monitor",
                                    case_id=snap.case_id, mode="live", session_id=self.session_id, started_by=self.started_by,
                                    detected_at_feed_time=li.opened_at)
                rca, inv = investigate_and_persist(s, row, snap, inc, onset, self.events, self.method)
            rec = inv.recommendation
            li.recommendation = {"id": rec.recommendation_id, "action_id": rec.action_id, "target": rec.target,
                                 "risk_level": rec.risk_level, "status": rec.status}
        else:
            rca = run_rca(snap, onset, self.events, inc.incident_id, method=self.method, with_explanation=False)
        li.investigated, li.investigated_at = True, self.feed.now()
        li.top = rca.top.service if rca.top else None
        li.confidence = rca.confidence
        li.rca_status = rca.status
        li.rca_candidates = [(c.service, c.confidence) for c in rca.candidates[:5]]
        self.investigation_latency.append(time.perf_counter() - t0)
        self.emit("rca_ready", incident=li.summary(), onset=onset,
                  candidates=[{"service": c.service, "confidence": round(c.confidence, 3)} for c in rca.candidates[:5]],
                  predicted_fault_type=rca.predicted_fault_type, final=final,
                  latency_ms=round(self.investigation_latency[-1] * 1000, 1))

    def _summary(self) -> dict:
        lat = sorted(self.tick_latency)
        pick = (lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))] * 1000, 1)) if lat else (lambda q: None)
        return {"ticks": len(lat), "anomalies": len(self.events), "incidents": len(self.incidents),
                "investigated": sum(i.investigated for i in self.incidents),
                "tick_latency_ms": {"p50": pick(0.5), "p95": pick(0.95), "max": pick(1.0)}}


def replay_session(case_id: str, speed: float = 10.0, **kw) -> LiveSession:
    return LiveSession(ReplayFeed(case_id, speed=speed), **kw)
