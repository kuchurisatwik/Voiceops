"""Tests for R4 observability: request-id correlation and the /metrics endpoint."""
from app.observability import MetricsRegistry, metrics


def test_health_echoes_request_id(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    # Middleware must attach a correlation id to every response.
    assert resp.headers.get("X-Request-ID")


def test_request_id_is_propagated_when_supplied(client):
    resp = client.get("/health", headers={"X-Request-ID": "trace-abc-123"})
    assert resp.headers.get("X-Request-ID") == "trace-abc-123"


def test_metrics_endpoint_counts_requests(client):
    metrics.reset()
    client.get("/health")
    client.get("/health")
    body = client.get("/metrics").text
    assert "voiceops_http_requests_total" in body
    assert 'path="/health"' in body
    # request duration histogram is exposed as _sum/_count
    assert "voiceops_http_request_duration_ms_count" in body


def test_registry_counters_and_histogram():
    reg = MetricsRegistry()
    reg.inc("hits", method="GET")
    reg.inc("hits", method="GET")
    reg.inc("hits", method="POST")
    reg.observe("latency", 10.0)
    reg.observe("latency", 20.0)
    out = reg.render()
    assert 'hits{method="GET"} 2.0' in out
    assert 'hits{method="POST"} 1.0' in out
    assert "latency_sum 30.0" in out
    assert "latency_count 2" in out


def test_registry_reset_clears_state():
    reg = MetricsRegistry()
    reg.inc("x")
    reg.observe("y", 1.0)
    reg.reset()
    assert reg.render() == ""
