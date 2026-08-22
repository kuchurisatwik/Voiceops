"""The operator console SPA is served same-origin from the control plane."""


def test_app_shell_is_served(client):
    resp = client.get("/app/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    body = resp.text
    assert "<title>VoiceOps</title>" in body
    assert 'id="app"' in body
    assert "/app/app.js" in body


def test_app_js_is_served_and_calls_real_endpoints(client):
    resp = client.get("/app/app.js")
    assert resp.status_code == 200
    body = resp.text
    # The SPA must talk to the real same-origin endpoints (no external hosts).
    for path in ["/v1/auth/login", "/v1/analytics/business", "/v1/calls",
                 "/v1/billing/plans", "/v1/members"]:
        assert path in body


def test_dashboard_redirects_to_app(client):
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code in (307, 308)
    assert resp.headers["location"] == "/app/"
