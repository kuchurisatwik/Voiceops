"""Load / concurrency harness (R4, roadmap).

Drives many concurrent calls and reports latency, throughput, and failure rate at
concurrency levels 1/5/10/25/50. The aggregation is a pure function so it is unit
tested; the runner uses a thread pool and can drive in-process mock sessions or,
via the CLI, real calls against a running control plane.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass


@dataclass
class CallOutcome:
    ok: bool
    latency_ms: float
    error: str | None = None


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def summarize(outcomes: list[CallOutcome], wall_seconds: float, concurrency: int) -> dict:
    """Pure aggregation of call outcomes into a load report."""
    total = len(outcomes)
    ok = [o for o in outcomes if o.ok]
    failed = total - len(ok)
    lat = [o.latency_ms for o in ok]
    return {
        "concurrency": concurrency,
        "total_calls": total,
        "succeeded": len(ok),
        "failed": failed,
        "failure_rate_pct": round(failed / total * 100, 2) if total else 0.0,
        "latency_ms_p50": _percentile(lat, 50),
        "latency_ms_p95": _percentile(lat, 95),
        "latency_ms_max": round(max(lat), 2) if lat else 0.0,
        "throughput_calls_per_sec": round(total / wall_seconds, 2) if wall_seconds > 0 else 0.0,
        "wall_seconds": round(wall_seconds, 2),
    }


def run_load(run_one: Callable[[int], None], *, concurrency: int, total: int) -> dict:
    """Run ``total`` calls with ``concurrency`` workers; ``run_one(i)`` runs one call.

    ``run_one`` should raise on failure. Per-call latency is measured here.
    """
    outcomes: list[CallOutcome] = []

    def _wrapped(i: int) -> CallOutcome:
        started = time.perf_counter()
        try:
            run_one(i)
            return CallOutcome(ok=True, latency_ms=(time.perf_counter() - started) * 1000)
        except Exception as err:  # noqa: BLE001 - record failure, keep the run going
            return CallOutcome(ok=False, latency_ms=(time.perf_counter() - started) * 1000,
                               error=f"{type(err).__name__}: {err}"[:200])

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(_wrapped, range(total)))
    wall = time.perf_counter() - wall_start
    return summarize(outcomes, wall, concurrency)
