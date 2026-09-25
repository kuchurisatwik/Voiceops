"""Move agents off voices the speech service no longer has.

"amelia" and "sophia" were offered by the demo form and the voice picker because the LiveKit Sarvam
plugin still listed them for bulbul:v3, but Sarvam's server refuses both ("Speaker 'sophia' is not
recognized"). Every call to an agent saved with one of them failed on its first word. The runtime
now swaps such a voice for a supported one; this makes the saved configuration say what actually
plays, so the console shows the voice the caller hears. Any other voice the service does not have
(bulbul:v2's anushka, abhilash, ...) is moved the same way: female voices to "ritu", the rest to "shubh",
exactly as the runtime swaps them. JSON is rewritten in Python so it runs on SQLite and Postgres.

Revision ID: 0018_retired_voices
Revises: 0017_call_id_width
Create Date: 2026-09-25
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_retired_voices"
down_revision: str | None = "0017_call_id_width"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# app.voices.ALLOWED_VOICES at the time of writing (a migration must not import app code).
_ALLOWED = frozenset((
    "ritu", "pooja", "simran", "kavya", "ishita", "shreya", "priya", "neha", "roopa", "suhani", "rupali", "tanya",
    "shruti", "kavitha", "shubh", "rahul", "amit", "ratan", "rohan", "dev", "manan", "sumit", "aditya", "kabir",
    "varun", "aayan", "ashutosh", "advait",
))
_RETIRED_FEMALE = frozenset(("amelia", "sophia", "anushka", "manisha", "vidya", "arya"))


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, voice_config_json FROM agent_versions WHERE voice_config_json LIKE '%speaker%'"
    )).fetchall()
    for row_id, raw in rows:
        try:
            voice = json.loads(raw or "{}")
        except ValueError:
            continue
        if not isinstance(voice, dict) or not voice.get("speaker"):
            continue
        name = voice["speaker"].strip().lower() if isinstance(voice["speaker"], str) else ""
        if name in _ALLOWED:
            continue
        voice["speaker"] = "ritu" if name in _RETIRED_FEMALE else "shubh"
        bind.execute(sa.text("UPDATE agent_versions SET voice_config_json = :v WHERE id = :i"),
                     {"v": json.dumps(voice), "i": row_id})


def downgrade() -> None:
    # The old voices do not work; there is nothing to restore them to.
    pass
