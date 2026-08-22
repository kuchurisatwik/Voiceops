"""Logging configuration with PII/secret redaction (G-12).

Structured logs must never contain transcripts, audio, credentials, tokens, or
unnecessary caller PII. This filter scrubs common sensitive patterns from log
messages as a safety net; the primary control is simply not logging such data.
"""
import logging
import re

_PATTERNS = [
    # Bearer tokens / JWTs
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"), "bearer [REDACTED]"),
    (re.compile(r"eyJ[A-Za-z0-9._\-]{10,}"), "[REDACTED_JWT]"),
    # Common secret-ish key/value pairs
    (re.compile(r"(?i)(password|secret|api[_-]?key|token)\s*[=:]\s*\S+"), r"\1=[REDACTED]"),
    # E.164 phone numbers → keep last 2 digits only
    (re.compile(r"\+\d{6,}(\d{2})\b"), r"+[REDACTED]\1"),
]


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        redacted = msg
        for pattern, repl in _PATTERNS:
            redacted = pattern.sub(repl, redacted)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging() -> None:
    root = logging.getLogger()
    redaction = RedactionFilter()
    for handler in root.handlers:
        handler.addFilter(redaction)
    # Ensure uvicorn access/error loggers are also filtered.
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            handler.addFilter(redaction)
