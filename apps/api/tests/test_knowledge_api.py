"""Knowledge API (R3): create KB, upload+ingest document, list status, search, isolation."""
from tests.conftest import auth_header, signup

_POLICY = (
    "Our cancellation policy allows free cancellation up to 24 hours before the "
    "appointment. Refunds are processed within five business days. "
    "We accept most major insurance providers."
)


def _kb(client, token, name="Clinic FAQ"):
    return client.post("/v1/knowledge-bases", json={"name": name}, headers=auth_header(token)).json()["id"]


def test_create_kb_and_upload_document_indexes(client):
    a = signup(client, "kb-a@clinic.example.com", "KB A")
    hdr = auth_header(a["access_token"])
    kb_id = _kb(client, a["access_token"])

    resp = client.post(f"/v1/knowledge-bases/{kb_id}/documents",
                       json={"title": "Policies", "text": _POLICY, "language": "en-IN"}, headers=hdr)
    assert resp.status_code == 201, resp.text
    doc = resp.json()
    assert doc["status"] == "ready" and doc["chunk_count"] > 0

    docs = client.get(f"/v1/knowledge-bases/{kb_id}/documents", headers=hdr).json()
    assert len(docs) == 1 and docs[0]["status"] == "ready"


def test_empty_document_reports_error_status(client):
    a = signup(client, "kb-empty@clinic.example.com", "KB Empty")
    hdr = auth_header(a["access_token"])
    kb_id = _kb(client, a["access_token"])
    doc = client.post(f"/v1/knowledge-bases/{kb_id}/documents",
                      json={"title": "Empty", "text": "   "}, headers=hdr).json()
    assert doc["status"] == "error" and doc["error"] == "no_content_after_cleaning"


def test_search_returns_grounded_chunk(client):
    a = signup(client, "kb-search@clinic.example.com", "KB Search")
    hdr = auth_header(a["access_token"])
    kb_id = _kb(client, a["access_token"])
    client.post(f"/v1/knowledge-bases/{kb_id}/documents",
                json={"title": "Policies", "text": _POLICY}, headers=hdr)

    hits = client.post(f"/v1/knowledge-bases/{kb_id}/search",
                       json={"query": "what is your refund policy?"}, headers=hdr).json()
    assert hits and "refund" in hits[0]["content"].lower()

    # Non-knowledge query is gated out (no retrieval).
    gated = client.post(f"/v1/knowledge-bases/{kb_id}/search",
                        json={"query": "okay"}, headers=hdr).json()
    assert gated == []


def test_upload_requires_elevated_role(client):
    a = signup(client, "kb-rbac@clinic.example.com", "KB RBAC")
    # Analyst/viewer cannot create a KB (manager+ only) — use a fresh viewer.
    import uuid

    from app.models import OrganizationMember, Role, User
    from app.security import create_access_token, hash_password
    session = client.app.state.session_factory()
    try:
        u = User(email=f"v-{uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(u)
        session.flush()
        session.add(OrganizationMember(organization_id=a["organization_id"], user_id=u.id, role=Role.VIEWER.value))
        session.commit()
        viewer = create_access_token(user_id=u.id, organization_id=a["organization_id"], role=Role.VIEWER.value)
    finally:
        session.close()
    assert client.post("/v1/knowledge-bases", json={"name": "x"}, headers=auth_header(viewer)).status_code == 403


def test_knowledge_is_tenant_isolated(client):
    a = signup(client, "kb-i-a@clinic.example.com", "KB IA")
    b = signup(client, "kb-i-b@clinic.example.com", "KB IB")
    kb_id = _kb(client, a["access_token"])
    client.post(f"/v1/knowledge-bases/{kb_id}/documents",
                json={"title": "P", "text": _POLICY}, headers=auth_header(a["access_token"]))
    # Tenant B cannot see A's KB, its documents, or search it.
    assert client.get("/v1/knowledge-bases", headers=auth_header(b["access_token"])).json() == []
    assert client.get(f"/v1/knowledge-bases/{kb_id}/documents",
                      headers=auth_header(b["access_token"])).status_code == 404
    assert client.post(f"/v1/knowledge-bases/{kb_id}/search",
                       json={"query": "refund?"}, headers=auth_header(b["access_token"])).status_code == 404
