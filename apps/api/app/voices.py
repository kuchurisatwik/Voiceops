"""The voices an agent can be given: speakers Sarvam's bulbul:v3 service accepts.

Checked against the server's own list (2026-09-25) and the LiveKit plugin's table: "amelia" and "sophia" were
in the plugin's table but refused by the server, and a demo made with one failed on its first word. One list,
used by the demo form and by every agent config write, so a voice nobody can hear is never saved.
"""
from __future__ import annotations

FEMALE_VOICES = ("ritu", "pooja", "simran", "kavya", "ishita", "shreya", "priya", "neha", "roopa",
                 "suhani", "rupali", "tanya", "shruti", "kavitha")
MALE_VOICES = ("shubh", "rahul", "amit", "ratan", "rohan", "dev", "manan", "sumit", "aditya", "kabir",
               "varun", "aayan", "ashutosh", "advait")
ALLOWED_VOICES = FEMALE_VOICES + MALE_VOICES
