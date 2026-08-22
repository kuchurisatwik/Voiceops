r"""Print the cost-simulator matrix (R4): 1/3/5/10-min x {te,hi,en-IN,mixed}.

Uses the production ProviderCostCalculator + configured rates (ADR-0005), so the
numbers reconcile with real accounting. Run from apps/api:
    .\.venv\Scripts\python.exe scripts\cost_sim.py
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.cost_sim import run_matrix  # noqa: E402

TARGET_HI = 4.0
HARD_LIMIT = 5.0


def main() -> int:
    rows = run_matrix()
    print(f"{'scenario':<16}{'total INR':>10}{'INR/min':>10}   band")
    print("-" * 52)
    within = 0
    for r in rows:
        cpm = r["cost_per_minute_inr"]
        band = "TARGET" if cpm <= TARGET_HI else ("WARN" if cpm <= HARD_LIMIT else "OVER")
        if cpm <= TARGET_HI:
            within += 1
        print(f"{r['name']:<16}{r['breakdown_inr']['total_estimated_cost']:>10.4f}{cpm:>10.4f}   {band}")
    print("-" * 52)
    print(f"{within}/{len(rows)} scenarios within the INR 3-4 target band "
          f"(hard limit {HARD_LIMIT}/min).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
