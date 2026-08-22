"""Tool Gateway — the authoritative LLM → action boundary (05-ai/tool-specification).

The LLM never touches a database or business API directly. Every tool call is
validated and executed here: authorization → input schema → idempotency →
execute (with timeout) → sanitize result → audit + cost. Tools are tenant-scoped.
"""
