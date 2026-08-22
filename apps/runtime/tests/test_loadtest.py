"""Load harness aggregation + concurrent runner (R4)."""
from voiceops_runtime.loadtest import CallOutcome, run_load, summarize


def test_summarize_computes_rates_and_percentiles():
    outcomes = [CallOutcome(True, 100), CallOutcome(True, 200), CallOutcome(False, 50, "boom")]
    r = summarize(outcomes, wall_seconds=2.0, concurrency=3)
    assert r["total_calls"] == 3
    assert r["succeeded"] == 2 and r["failed"] == 1
    assert r["failure_rate_pct"] == round(1 / 3 * 100, 2)
    assert r["latency_ms_p50"] in (100, 200)
    assert r["throughput_calls_per_sec"] == 1.5


def test_summarize_empty():
    r = summarize([], wall_seconds=0.0, concurrency=1)
    assert r["total_calls"] == 0 and r["failure_rate_pct"] == 0.0


def test_run_load_runs_all_calls_concurrently():
    seen = []

    def run_one(i):
        seen.append(i)

    r = run_load(run_one, concurrency=5, total=20)
    assert r["total_calls"] == 20 and r["succeeded"] == 20 and r["failed"] == 0
    assert sorted(seen) == list(range(20))


def test_run_load_records_failures_without_aborting():
    def run_one(i):
        if i % 2 == 0:
            raise ValueError("half fail")

    r = run_load(run_one, concurrency=4, total=10)
    assert r["total_calls"] == 10
    assert r["failed"] == 5 and r["succeeded"] == 5
    assert r["failure_rate_pct"] == 50.0
