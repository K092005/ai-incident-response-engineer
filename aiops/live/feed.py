"""P10.2 Telemetry feeds for live mode.

A feed answers one question: "what telemetry exists at simulated/wall time
`now`?" The LiveSession only talks to this interface, so swapping the
recorded-case replay for a real cluster means implementing one class.

  ReplayFeed      a recorded RCAEval case played back at `speed` x real time
  PrometheusFeed  HOOK for a real cluster (option 2) - documents the mapping,
                  not implemented here (no cluster / Docker on this machine)
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from aiops import config
from aiops.data.loader import CaseData, load_case


@dataclass
class FeedInfo:
    feed_id: str            # case id or cluster name
    application: str
    source: str             # e.g. "RE2-OB" or "live:prometheus"
    start: float            # first timestamp of available telemetry
    end: float | None       # None for an endless live feed


class TelemetryFeed(ABC):
    """Contract used by aiops.live.session.LiveSession."""

    info: FeedInfo

    @abstractmethod
    def now(self) -> float:
        """Current time on the feed's clock (epoch seconds)."""

    @abstractmethod
    def snapshot(self) -> CaseData:
        """All telemetry visible at now(), in the case-store schema
        (10 s canonical metrics, 1-min log-template counts, 1-min trace
        edges, anomalous log lines, span sample). Only complete buckets."""

    @abstractmethod
    def finished(self) -> bool:
        """True when no more telemetry will arrive."""

    def wait_until(self, t: float) -> None:
        """Block until the feed clock reaches t (no-op for max-speed replay)."""


class ReplayFeed(TelemetryFeed):
    """Plays a recorded case. speed = simulated seconds per wall second
    (1 = real time, 10 = ten times faster, 0 = as fast as possible)."""

    def __init__(self, case_id: str, speed: float = 10.0, start_offset: float = 0.0):
        self.case = load_case(case_id)
        self.speed = speed
        self.info = FeedInfo(feed_id=case_id, application=self.case.application, source=self.case.source,
                             start=self.case.start, end=self.case.end + config.DETECT_STEP_SEC)
        self._sim0 = self.case.start + start_offset
        self._wall0 = time.monotonic()
        self._manual: float | None = self._sim0 if speed == 0 else None
        self._paused = True          # the clock starts when the session calls restart_clock()

    def restart_clock(self) -> None:
        """Reset the wall-clock reference (called once models are loaded)."""
        self._wall0 = time.monotonic()
        self._paused = False

    def now(self) -> float:
        if self._manual is not None:
            return self._manual
        if self._paused:
            return self._sim0
        return min(self._sim0 + (time.monotonic() - self._wall0) * self.speed, self.info.end)

    def advance_to(self, t: float) -> None:
        """Max-speed mode: the session moves the clock explicitly."""
        if self._manual is not None:
            self._manual = min(t, self.info.end)

    def wait_until(self, t: float) -> None:
        if self._manual is not None:
            self.advance_to(t)
            return
        while self.now() < min(t, self.info.end):
            remaining = (min(t, self.info.end) - self.now()) / self.speed
            time.sleep(min(max(remaining, 0.01), 0.5))

    def snapshot(self) -> CaseData:
        return self.case.window(self.case.start, self.now())

    def finished(self) -> bool:
        return self.now() >= self.info.end


class PrometheusFeed(TelemetryFeed):
    """HOOK for option 2 (live microservice cluster). Not implemented here.

    To connect a real cluster (e.g. Online Boutique on Kubernetes/Docker with
    Prometheus, Loki/Elasticsearch and Jaeger), implement snapshot() so it
    returns the same schema as the case store, e.g. every 10 s:

      cpu          rate(container_cpu_usage_seconds_total{container=~"<svc>"}[30s])
      mem          container_memory_working_set_bytes{container=~"<svc>"}
      latency_p50  histogram_quantile(0.5, sum by (le, service)(rate(<request_duration>_bucket[30s])))
      latency_p90  histogram_quantile(0.9, ...same...)
      throughput   sum by (service)(rate(<requests_total>[30s]))
      error        error requests / all requests (5xx or gRPC status != OK)
      disk_io      rate(container_fs_writes_bytes_total[30s]) + rate(container_fs_reads_bytes_total[30s])
      sockets      container_sockets (cAdvisor) or process_open_fds

      logs         pull new lines from Loki/Elasticsearch, mask with
                   dataset_pipeline/src/load_logs.mask_one, match against the
                   Drain3 templates -> 1-min (service, event_id, count)
      traces       Jaeger API: spans of the last minute -> (caller, callee,
                   request_count, mean_latency_ms, error_count)

    Detectors normalise every service against its own first 4 minutes, so a
    live feed must also supply a warm-up period of normal operation (start
    the session at least WARMUP_SEC before injecting a fault).
    """

    def __init__(self, prometheus_url: str, application: str):
        self.url = prometheus_url
        self.info = FeedInfo(feed_id=prometheus_url, application=application, source="live:prometheus",
                             start=time.time(), end=None)

    def now(self) -> float:
        return time.time()

    def snapshot(self) -> CaseData:
        raise NotImplementedError("PrometheusFeed is a documented hook; see the class docstring")

    def finished(self) -> bool:
        return False
