r"""How good is retrieval, really?

Retrieval decides whether the receptionist answers a question or reads back something that merely
shares a word with it. This scores a fixed set of questions against a fixed set of passages, for
each embedding provider, and reports whether the RIGHT passage came first.

The questions are the ones that failed on real calls: "what services do you provide" (which used to
return the tenant's sentence about what a receptionist can tell you, because it contains the word
"services"), the same question in Hindi and Telugu, and prices, hours and policies in all three.

    python scripts/retrieval_bench.py                      # mock vs local
    python scripts/retrieval_bench.py --providers mock,gemini,local

Reports per provider: how often the right passage ranked first, how often it appeared at all in the
top 3, how many questions returned nothing, and the time to embed a query.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.knowledge.embeddings import cosine_similarity, provider_from_name  # noqa: E402

# A small clinic's knowledge base, as a tenant would actually write it.
PASSAGES = {
    "services": "We offer general dentistry, teeth cleaning, tooth fillings, root canal treatment, "
                "braces and dental implants.",
    "prices": "A consultation costs 400 rupees. Teeth cleaning costs 1200 rupees and a root canal "
              "starts at 6000 rupees.",
    "hours": "We are open Monday to Saturday from 10 AM to 7 PM, and closed on Sundays.",
    "location": "The clinic is at 12 Jubilee Hills Road, Hyderabad, opposite the Apollo pharmacy.",
    "insurance": "We accept UPI, cards and Star Health insurance. Please bring your policy card.",
    # The passage that kept winning. It is about what a receptionist can tell you, not an answer.
    "meta": "The clinic maintains patient confidentiality and does not provide medical diagnosis "
            "over the phone. The receptionist can provide information about doctors, services, "
            "appointment availability, timings, and consultation fees.",
}

# question -> the passage that actually answers it
QUESTIONS = [
    ("what services do you provide", "services"),
    ("which treatments do you offer", "services"),
    ("how much does a cleaning cost", "prices"),
    ("what are your timings", "hours"),
    ("where are you located", "location"),
    ("do you take insurance", "insurance"),
    # Hindi
    ("आप कौन सी सेवाएं देते हैं", "services"),
    ("सफाई का कितना खर्च है", "prices"),
    ("आपका समय क्या है", "hours"),
    # Telugu
    ("మీరు ఏ సర్వీసెస్ ఇస్తారు", "services"),
    ("క్లీనింగ్ ధర ఎంత", "prices"),
    ("మీ సమయాలు ఏమిటి", "hours"),
]

MIN_SCORE = 0.05          # the production threshold
TOP_K = 3


def score_provider(name: str) -> dict:
    provider = provider_from_name(name)
    t0 = time.perf_counter()
    vectors = {key: provider.embed(text) for key, text in PASSAGES.items()}
    index_ms = (time.perf_counter() - t0) * 1000

    first = top3 = empty = 0
    query_ms: list[float] = []
    misses: list[tuple[str, str, str]] = []
    for question, expected in QUESTIONS:
        t1 = time.perf_counter()
        qv = provider.embed(question)
        query_ms.append((time.perf_counter() - t1) * 1000)
        ranked = sorted(
            ((cosine_similarity(qv, v), k) for k, v in vectors.items()), reverse=True)
        kept = [(s, k) for s, k in ranked if s >= MIN_SCORE][:TOP_K]
        if not kept:
            empty += 1
            misses.append((question, expected, "(nothing returned)"))
            continue
        if kept[0][1] == expected:
            first += 1
        else:
            misses.append((question, expected, kept[0][1]))
        if any(k == expected for _, k in kept):
            top3 += 1
    return {"provider": name, "first": first, "top3": top3, "empty": empty,
            "n": len(QUESTIONS), "query_ms": statistics.median(query_ms),
            "index_ms": index_ms, "misses": misses}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--providers", default="mock,local")
    ap.add_argument("--verbose", action="store_true", help="list every question that missed")
    args = ap.parse_args()

    rows = []
    for name in [p.strip() for p in args.providers.split(",") if p.strip()]:
        try:
            rows.append(score_provider(name))
        except Exception as err:  # noqa: BLE001 - a missing provider is a result, not a crash
            print(f"{name}: unavailable ({type(err).__name__}: {str(err)[:120]})")

    print(f"\n{len(QUESTIONS)} questions, {len(PASSAGES)} passages, "
          f"{sum(1 for q, _ in QUESTIONS if not q.isascii())} of them not in English\n")
    print(f"{'provider':10} {'right first':>12} {'in top 3':>10} {'no answer':>11} {'query':>9}")
    print("-" * 56)
    for r in rows:
        print(f"{r['provider']:10} {r['first']}/{r['n']:<10} {r['top3']}/{r['n']:<8} "
              f"{r['empty']}/{r['n']:<9} {r['query_ms']:6.1f} ms")
    print("-" * 56)
    print('"no answer" means every passage scored below the production threshold: the caller is')
    print("told we do not have that information, however well the knowledge base covers it.")

    if args.verbose:
        for r in rows:
            if not r["misses"]:
                continue
            print(f"\n{r['provider']} missed:")
            for question, expected, got in r["misses"]:
                print(f"  {question[:40]:42} wanted {expected:10} got {got}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
