"""Cost-amplification guards (R2, ADR-0003).

The single biggest cost risk is doing expensive work repeatedly on one call:
looping tools, retrying the LLM, regenerating TTS, or escalating to the fallback
model over and over. The ``CostGuard`` bounds each of these per call. When a
bound is hit, the guard reports it (``tripped``) so the runtime degrades safely
(e.g. human transfer) rather than spending without limit.

Pure and side-effect free: it only counts and compares, so it is trivially
testable and safe to consult on the hot path.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class GuardLimits:
    max_llm_calls: int = 8          # LLM invocations per call
    max_tool_calls: int = 6         # tool invocations per call
    max_tts_segments: int = 60      # synthesized segments per call
    max_fallbacks: int = 2          # escalations to the stronger model (fallback_budget)


@dataclass
class CostGuard:
    """Per-call amplification counters with check-and-consume semantics.

    Each ``try_*`` method records one use and returns True if still within the
    limit, or False if the bound is now exceeded (the caller must not proceed and
    should degrade). ``tripped`` records which guard(s) fired, for auditing.
    """

    limits: GuardLimits = field(default_factory=GuardLimits)
    llm_calls: int = 0
    tool_calls: int = 0
    tts_segments: int = 0
    fallbacks: int = 0
    tripped: list[str] = field(default_factory=list)

    def _consume(self, name: str, current: int, limit: int) -> tuple[bool, int]:
        current += 1
        if current > limit:
            if name not in self.tripped:
                self.tripped.append(name)
            return False, current
        return True, current

    def try_llm_call(self) -> bool:
        ok, self.llm_calls = self._consume("llm_calls", self.llm_calls, self.limits.max_llm_calls)
        return ok

    def try_tool_call(self) -> bool:
        ok, self.tool_calls = self._consume("tool_calls", self.tool_calls, self.limits.max_tool_calls)
        return ok

    def try_tts_segment(self) -> bool:
        ok, self.tts_segments = self._consume("tts_segments", self.tts_segments, self.limits.max_tts_segments)
        return ok

    def try_fallback(self) -> bool:
        ok, self.fallbacks = self._consume("fallbacks", self.fallbacks, self.limits.max_fallbacks)
        return ok

    @property
    def any_tripped(self) -> bool:
        return bool(self.tripped)
