r"""Replay every stored call through the conversation engine and diff what it decides.

The safety net for changing a live agent. Each real call's caller lines are fed to the engine
exactly as the worker feeds them (engine.turn with the per-utterance STT language), under the
call's own agent config and knowledge base, on the call's own date. What the engine decides on
every turn - intent, goal, what it is waiting for, whether it spoke or handed the turn to the
model, which tools it called, whether it hung up - is written to a snapshot. Two snapshots, one
from before a change and one after, diff to the list of past calls whose handling changed, and
where.

    python scripts\replay_calls.py snapshot --out .replay\before.json
    python scripts\replay_calls.py snapshot --out .replay\after.json
    python scripts\replay_calls.py compare .replay\before.json .replay\after.json

Deterministic by construction: the phrase rotation is reset per call, "today" is frozen to the
call's date, tools are a fixed stub, and model replies are not generated - where the engine
handed a turn to the model, the reply the caller actually heard is recorded back with
note_spoken, as the worker does. Knowledge search goes to the running control plane (the same
signed endpoint the worker uses), so the API must be up.

Only the FIRST divergence per call is meaningful: after it, the caller's recorded lines were
answers to what the old build said, not the new one.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sqlite3
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from voiceops_runtime import http_client  # noqa: E402
from voiceops_runtime.conversation import grounding as G  # noqa: E402
from voiceops_runtime.conversation import phrases as P  # noqa: E402
from voiceops_runtime.conversation.engine import ConversationEngine  # noqa: E402
from voiceops_runtime.conversation.goals import workflow_from_config  # noqa: E402
from voiceops_runtime.worker import MERGE_MAX_MESSAGES  # noqa: E402

DEFAULT_DB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "api", "voiceops_dev.db")
CONTROL_PLANE_URL = os.environ.get("CONTROL_PLANE_URL", "http://127.0.0.1:8000")
# Same source as the worker: the env var, else its local-development default.
INTERNAL_SECRET = os.environ.get("APP_INTERNAL_EVENT_SECRET", "insecure-dev-event-secret-change-me")
# The decision fields compared between builds. The spoken wording is compared separately, so a
# rephrased line is not mistaken for a changed decision.
DECISION_FIELDS = ("intent", "goal", "awaiting", "kind", "llm_task", "conditional", "followup",
                   "tools", "end_call", "closed")


class ReplayTools:
    """A calendar and message desk that always works, so decisions - not tool luck - are compared."""

    def __init__(self, today: dt.date):
        self.today = today
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name: str, args: dict) -> dict:
        self.calls.append((name, dict(args)))
        tomorrow = (self.today + dt.timedelta(days=1)).isoformat()
        if name == "check_availability":
            return {"status": "succeeded", "output": {"date": args.get("date"), "available": True,
                                                      "slots": ["10:00 AM", "11:30 AM", "4:00 PM", "5:00 PM"]}}
        if name == "book_appointment":
            return {"status": "succeeded", "output": {"booking_id": "REPLAY-1"}}
        if name == "find_appointment":
            return {"status": "succeeded", "output": {"found": True, "booking_id": "REPLAY-1", "date": tomorrow,
                                                      "slot": "10:00 AM", "service": "consultation"}}
        return {"status": "succeeded", "output": {"ok": True, "reference": "REPLAY-REF"}}


class Knowledge:
    """The worker's knowledge search, cached per (knowledge base, query) for the run."""

    def __init__(self):
        self._cache: dict[tuple[str, str], list[str]] = {}

    def for_call(self, org: str, kb_id: str | None):
        async def search(query: str) -> list[str]:
            if not kb_id:
                return []
            key = (kb_id, query)
            if key not in self._cache:
                try:
                    out = await asyncio.to_thread(
                        http_client.signed_post, CONTROL_PLANE_URL + "/internal/knowledge/search",
                        {"organization_id": org, "knowledge_base_id": kb_id, "query": query,
                         "top_k": G.KNOWLEDGE_TOP_K}, INTERNAL_SECRET.encode(), 5.0)
                    self._cache[key] = [str(c.get("content", ""))[:G.MAX_PASSAGE_CHARS]
                                        for c in out.get("chunks", [])]
                except Exception:  # noqa: BLE001 - a failed lookup is what the worker degrades to
                    self._cache[key] = []
            return self._cache[key]
        return search


def load_calls(db_path: str, only: set[str] | None) -> list[dict]:
    db = sqlite3.connect(db_path)
    rows = db.execute(
        "select c.id, c.organization_id, c.agent_id, c.created_at, t.language, t.segments_json "
        "from calls c join transcripts t on t.call_id = c.id "
        "where t.segments_json is not null order by c.created_at").fetchall()
    db.close()
    calls = []
    for call_id, org, agent_id, created_at, language, segments_json in rows:
        if only and call_id not in only:
            continue
        segments = sorted(json.loads(segments_json or "[]"), key=lambda s: s.get("start_ms") or 0)
        if not any(s.get("speaker") == "caller" and (s.get("text") or "").strip() for s in segments):
            continue
        calls.append({"id": call_id, "org": org, "agent": agent_id, "date": str(created_at)[:10],
                      "language": language or "en-IN", "segments": segments})
    return calls


def agent_config(cache: dict, org: str, agent_id: str) -> dict:
    if agent_id not in cache:
        try:
            cache[agent_id] = http_client.signed_post(
                CONTROL_PLANE_URL + "/internal/agents/runtime-config",
                {"organization_id": org, "agent_id": agent_id}, INTERNAL_SECRET.encode(), 5.0)
        except Exception as err:  # noqa: BLE001
            cache[agent_id] = {"_error": f"{type(err).__name__}: {err}"}
    return cache[agent_id]


def _joined_into_previous(segments: list[dict], i: int) -> bool:
    """Was caller line ``i`` already part of the utterance that started at an earlier caller line?"""
    start = i
    while start > 0 and segments[start - 1].get("speaker") == "caller":
        start -= 1
    return (i - start) % MERGE_MAX_MESSAGES != 0


def replay_call(call: dict, cfg: dict, knowledge: Knowledge) -> list[dict]:
    today = dt.date.fromisoformat(call["date"])
    tools = ReplayTools(today)
    P.reset_variation()
    engine = ConversationEngine(workflow_from_config(cfg.get("workflow")), language=call["language"],
                                today=today, run_tool=tools,
                                search=knowledge.for_call(call["org"], cfg.get("knowledge_base_id")),
                                ack_after_ms=400)
    turns: list[dict] = []
    segments = [s for s in call["segments"] if (s.get("text") or "").strip()]
    for i, seg in enumerate(segments):
        if seg.get("speaker") != "caller":
            continue
        if engine.state.closed:
            break
        # The worker hears the caller's lines since they last heard the agent as one utterance
        # (worker.llm_node): consecutive caller lines are joined, up to MERGE_MAX_MESSAGES.
        run = [seg]
        while (i + len(run) < len(segments) and segments[i + len(run)].get("speaker") == "caller"
               and len(run) < MERGE_MAX_MESSAGES):
            run.append(segments[i + len(run)])
        if i > 0 and segments[i - 1].get("speaker") == "caller" and _joined_into_previous(segments, i):
            continue
        text = " ".join(s["text"].strip() for s in run)
        before = len(tools.calls)
        language = seg.get("language") or call["language"]

        async def turn(text: str = text, lang: str = language) -> str:
            return " ".join([p async for p in engine.turn(text, language=lang)])
        said = asyncio.run(turn())
        d, st = engine.decision, engine.state
        i += len(run) - 1                   # the reply heard after this utterance follows its last line
        turns.append({
            "caller": text, "intent": d.intent, "goal": st.goal, "awaiting": st.awaiting,
            "kind": d.kind, "llm_task": d.llm_task, "conditional": bool(getattr(d, "conditional", False)),
            "followup": bool(getattr(d, "followup", False)),
            "tools": [name for name, _ in tools.calls[before:]], "end_call": bool(d.end_call),
            "closed": bool(st.closed), "said": said,
        })
        if d.kind == "llm":
            # What the caller actually heard from the model on the real call, recorded back as the
            # worker does, so later turns see the same conversation state. Only when that reply came
            # straight after this line: when the caller spoke again first, the reply to this line
            # was abandoned unheard, and the agent line further on answered a later one. Taking it
            # here armed offers "before" fragments they came after (46 of 149 calls; review of
            # 2026-09-25).
            nxt = next((s for s in segments[i + 1:] if (s.get("text") or "").strip()), None)
            if nxt is not None and nxt.get("speaker") == "agent":
                heard = nxt.get("text") or "(model reply)"
                # The worker follows a model reply with the engine's own line (worker.llm_node): the
                # offer after a promise, "I don't have that", or interest in buying.
                if not d.resume_question:
                    follow = engine.model_follow_up(heard, offer_after=d.offer_after)
                    if follow:
                        heard = f"{heard} {follow}"
                        turns[-1]["said"] = (turns[-1]["said"] + " [+] " + follow).strip()
                engine.note_spoken(heard)
    return turns


def snapshot(args) -> int:
    only = set(args.call) if args.call else None
    calls = load_calls(args.db, only)
    configs: dict = {}
    knowledge = Knowledge()
    out = {"built_from": args.db, "calls": {}}
    for n, call in enumerate(calls, 1):
        cfg = agent_config(configs, call["org"], call["agent"])
        if "_error" in cfg:
            out["calls"][call["id"]] = {"error": cfg["_error"]}
            continue
        try:
            turns = replay_call(call, cfg, knowledge)
        except Exception as err:  # noqa: BLE001 - one broken call must not stop the run
            out["calls"][call["id"]] = {"error": f"{type(err).__name__}: {err}"}
            continue
        out["calls"][call["id"]] = {"language": call["language"], "date": call["date"], "turns": turns}
        if n % 25 == 0:
            print(f"  {n}/{len(calls)} calls replayed", file=sys.stderr)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"{len(out['calls'])} calls -> {args.out}")
    print_summary(out)
    return 0


def summarise(snap: dict) -> Counter:
    c: Counter = Counter()
    for call in snap["calls"].values():
        for t in call.get("turns", []):
            c["turns"] += 1
            c[f"kind:{t['kind']}"] += 1
            if t["said"].lstrip().startswith(tuple(h.split("{question}")[0].strip()
                                                   for lang in ("en-IN", "hi-IN", "te-IN")
                                                   for h in P.variants(lang, "reask"))):
                c["re-asks"] += 1
            for name in t["tools"]:
                c[f"tool:{name}"] += 1
            if t["end_call"]:
                c["hung up"] += 1
        c["errors"] += "error" in call
    return c


def print_summary(snap: dict) -> None:
    for key, value in sorted(summarise(snap).items()):
        print(f"  {key:<32} {value}")


def signature(turn: dict) -> tuple:
    return tuple(json.dumps(turn.get(f), sort_keys=True) for f in DECISION_FIELDS)


def compare(args) -> int:
    with open(args.before, encoding="utf-8") as fh:
        before = json.load(fh)
    with open(args.after, encoding="utf-8") as fh:
        after = json.load(fh)
    changed = worded = 0
    for call_id, old in before["calls"].items():
        new = after["calls"].get(call_id)
        if new is None or "turns" not in old or "turns" not in new:
            continue
        # Turn counts may differ (a call that now ends earlier); compare the shared prefix.
        for i, (a, b) in enumerate(zip(old["turns"], new["turns"], strict=False)):
            if signature(a) != signature(b):
                changed += 1
                diff = {f: (a.get(f), b.get(f)) for f in DECISION_FIELDS if a.get(f) != b.get(f)}
                print(f"\n{call_id} ({old.get('language')}) turn {i + 1}: {a['caller'][:90]}")
                for f, (x, y) in diff.items():
                    print(f"    {f:<12} {x!s:<28} -> {y}")
                print(f"    before said: {a['said'][:140]}")
                print(f"    after said : {b['said'][:140]}")
                break
            if a["said"] != b["said"]:
                worded += 1
                if args.wording:
                    print(f"\n{call_id} turn {i + 1} WORDING: {a['said'][:100]!r} -> {b['said'][:100]!r}")
                break
    print(f"\n{changed} calls decided differently, {worded} only worded differently, "
          f"of {len(before['calls'])} replayed")
    print("\nbefore:")
    print_summary(before)
    print("after:")
    print_summary(after)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--out", required=True)
    s.add_argument("--db", default=os.environ.get("REPLAY_DB", DEFAULT_DB))
    s.add_argument("--call", action="append", help="replay only this call id (repeatable)")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    c.add_argument("--wording", action="store_true", help="also list calls that changed only in wording")
    args = ap.parse_args()
    return snapshot(args) if args.cmd == "snapshot" else compare(args)


if __name__ == "__main__":
    sys.exit(main())
