"""Gap 3 study: what airlines refusing partner passengers costs, and what the reciprocity ledger gives back.

Each case runs the federated system on the same seeds under several partner policies. Results go to
runs/refusal.json (the stored benchmark is not touched). Central baselines do not negotiate and ignore partner
policies, so they are not part of this study.
"""

from __future__ import annotations

import json
from statistics import mean

from ..config import RUNS_DIR
from .runner import Scenario, run_flightrescue

VARIANTS = [
    ("all_accept", {}),
    ("UA_own_first", {"airline_policies": {"UA": "own_first"}}),
    ("UA_refuses", {"airline_policies": {"UA": "refuse"}}),
    ("UA_refuses_owes_AA_40", {"airline_policies": {"UA": "refuse"}, "interline_ledger": {"UA->AA": 40}}),
]
# (name, passengers per cancelled flight, high load, extra RunOptions): seats are scarce in both, so a refusal bites
CASES = [
    ("n250_high", 250, True, {}),
    ("hub_3_high", 90, True, {"hub_cancellations": 3}),
]
COLUMNS = (
    "recovered_pct",
    "passengers_stranded_by_refusal",
    "passengers_blocked_by_refusal",
    "mean_delay_minutes",
    "partner_surplus",
    "hard_constraint_violations",
    "offers_breaking_reciprocity",
)


def refusal_study(seeds, cases=CASES, variants=VARIANTS, progress=None) -> list[dict]:
    rows = []
    for case, n, high_load, opts in cases:
        for name, extra in variants:
            sc = Scenario(f"{case}:{name}", n, high_load, options={**opts, **extra}, baselines=False)
            for seed in seeds:
                r = run_flightrescue(seed, n, sc=sc)  # a simulated controller approves escalated plans
                rows.append({"case": case, "variant": name, "seed": seed, **r})
            if progress:
                progress(f"{case} {name}: done")
    return rows


def summarise_refusal(rows: list[dict]) -> list[dict]:
    out = []
    for key in dict.fromkeys((r["case"], r["variant"]) for r in rows):
        group = [r for r in rows if (r["case"], r["variant"]) == key]
        out.append(
            {
                "case": key[0],
                "variant": key[1],
                "seeds": len(group),
                **{c: round(mean(float(r.get(c, 0) or 0) for r in group), 2) for c in COLUMNS},
            }
        )
    return out


def save_refusal(rows: list[dict], path=None):
    path = path or RUNS_DIR / "refusal.json"
    path.write_text(json.dumps({"rows": rows, "summary": summarise_refusal(rows)}, indent=2, default=str))
    return path


def table(summary: list[dict]) -> str:
    head = ["case", "variant", "seeds", *COLUMNS]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(s[h]) for h in head) + " |" for s in summary]
    return "\n".join(lines)
