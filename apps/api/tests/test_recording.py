"""Recording storage + serving (Track C).

recording.ready -> a Recording row; GET /v1/calls/{id}/recording mints a short-TTL
signed URL; the download endpoint verifies the signature and streams the REAL file
from the local recordings dir (404 when absent -> graceful, 403 on bad signature).
"""
import json
import time
import uuid
from urllib.parse import parse_qs, urlparse

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _signed(client, path, payload):
    body = json.dumps(payload).encode()
    ts = repr(time.time())  # sub-second ts -> unique signature (avoids replay dedupe)
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(path, content=body, headers={
        "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def _event(org, call_id, aid, etype, payload=None):
    return {"event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id,
            "session_id": str(uuid.uuid4()), "agent_id": aid, "from_number": "+919000000001",
            "to_number": "+911140000000", "direction": "inbound", "event_type": etype,
            "payload": payload or {}, "latency_ms": None}


def _make_call_with_recording(client, tmp_path, email):
    get_settings().recordings_dir = str(tmp_path)
    a = signup(client, email, "Rec Clinic")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Rec", "description": "x"}, headers=hdr).json()["id"]
    cid = str(uuid.uuid4())
    started = _signed(client, "/internal/events", _event(org, cid, aid, "call.started", {}))
    real_id = started.json()["call_id"]
    storage_key = f"{org}/2026/09/{real_id}.ogg"
    rr = _signed(client, "/internal/events", _event(org, cid, aid, "recording.ready",
                 {"storage_key": storage_key, "duration_ms": 5000}))
    assert rr.status_code == 202, rr.text
    return org, hdr, real_id, storage_key


def _download(client, url):
    q = parse_qs(urlparse(url).query)
    return client.get("/internal/recordings/download",
                      params={"key": q["key"][0], "expires": q["expires"][0], "sig": q["sig"][0]})


def test_recording_ready_serves_real_bytes(client, tmp_path):
    org, hdr, call_id, storage_key = _make_call_with_recording(client, tmp_path, "rec@clinic.example.com")
    # Place a real file where the download endpoint will look for it.
    target = tmp_path / storage_key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"OggS-FAKE-AUDIO-BYTES")

    resp = client.get(f"/v1/calls/{call_id}/recording", headers=hdr)
    assert resp.status_code == 200, resp.text
    dl = _download(client, resp.json()["url"])
    assert dl.status_code == 200, dl.text
    assert dl.content == b"OggS-FAKE-AUDIO-BYTES"


def test_recording_download_404_when_file_missing(client, tmp_path):
    org, hdr, call_id, _ = _make_call_with_recording(client, tmp_path, "rec2@clinic.example.com")
    # No file placed on disk -> the row exists but the download is a graceful 404.
    resp = client.get(f"/v1/calls/{call_id}/recording", headers=hdr)
    assert resp.status_code == 200
    dl = _download(client, resp.json()["url"])
    assert dl.status_code == 404


def test_recording_download_rejects_bad_signature(client):
    dl = client.get("/internal/recordings/download",
                    params={"key": "some/key.ogg", "expires": str(int(time.time()) + 300), "sig": "deadbeef"})
    assert dl.status_code == 403
