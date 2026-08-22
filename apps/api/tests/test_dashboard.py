"""The operator dashboard is served as same-origin HTML from the control plane."""


def test_dashboard_serves_html(client):
    resp = client.get("/dashboard")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "<title>VoiceOps Dashboard</title>" in body
    # It must call the real same-origin endpoints (no external hosts / CORS).
    assert "/v1/auth/login" in body
    assert "/v1/analytics/overview" in body
    assert "/v1/analytics/routing" in body
    assert "/v1/calls" in body
    assert "http://" not in body and "https://" not in body
