"""Gap 3, learning experiment: do airlines that are free to refuse partner passengers learn to accept them?

Each airline agent chooses its private partner policy ("accept", "own_first" or "refuse") before every disruption
with an epsilon-greedy multi-armed bandit, and learns only from its own money in that disruption:

    reward = partner revenue - displacement cost of the seats it gave      (what partners paid, net of seat value)
             - transfer prices it paid partners for its own passengers
             - CARE_COST x its own passengers left stranded                 (hotel, meals, compensation)

Every disruption is hub-wide (three carriers' flights cancelled at once), so each airline both gives and needs
partner seats. The experiment runs twice on the same seeds: once with the interline ledger carried from one
disruption to the next (an airline that owes seats may not refuse), once without (every disruption starts clean,
so refusing is free). Comparing the two shows whether reciprocity, not just price, changes what airlines learn.

This is offline evaluation: it never runs inside a recovery, and the recovery itself stays deterministic. Costs
and the care cost are synthetic, so the result is evidence about the mechanism, not a forecast for real airlines.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field

from ..agents.airline import PARTNER_POLICIES
from ..config import RUNS_DIR
from ..simulation import RunOptions, Simulation
from .economics import carrier_flows

CARE_COST = 400.0  # per own passenger left stranded (assumed): a hotel night, meals and compensation
CARRIERS = ("AA", "UA", "WN")


@dataclass
class Bandit:
    """Epsilon-greedy over the partner policies; exploration falls linearly from `eps_start` to `eps_end`."""

    rng: random.Random
    arms: tuple[str, ...] = PARTNER_POLICIES
    eps_start: float = 0.4
    eps_end: float = 0.05
    counts: dict[str, int] = field(default_factory=dict)
    means: dict[str, float] = field(default_factory=dict)

    def choose(self, t: int, horizon: int) -> str:
        untried = [a for a in self.arms if not self.counts.get(a)]
        if untried:
            return untried[0]  # try every policy once
        eps = self.eps_start + (self.eps_end - self.eps_start) * min(1.0, t / max(1, horizon - 1))
        if self.rng.random() < eps:
            return self.rng.choice(self.arms)
        return max(self.arms, key=lambda a: (self.means[a], -self.arms.index(a)))

    def update(self, arm: str, reward: float) -> None:
        n = self.counts.get(arm, 0) + 1
        self.counts[arm] = n
        self.means[arm] = self.means.get(arm, 0.0) + (reward - self.means.get(arm, 0.0)) / n


def net_ledger(ledger: dict[str, int]) -> dict[str, int]:
    """Settle each pair of carriers against each other: only the net debt is carried forward."""
    out = {}
    for key, n in ledger.items():
        a, _, b = key.partition("->")
        owed = n - ledger.get(f"{b}->{a}", 0)
        if owed > 0:
            out[key] = owed
    return out


def rewards(sim: Simulation, initial_free: dict[str, int]) -> dict[str, dict[str, float]]:
    """Each airline's money in one disruption (see the module docstring)."""
    c = sim.coordinator
    flows = carrier_flows(sim.scenario, c.assignments, initial_free)
    stranded = {k: 0 for k in sim.airlines}
    for pnr, a in c.assignments.items():
        if a.status not in ("rebooked", "refund"):
            stranded[c._carrier_of(pnr)] = stranded.get(c._carrier_of(pnr), 0) + sim.scenario.groups[pnr].size
    out = {}
    for k in sim.airlines:
        surplus = flows["revenue"].get(k, 0.0) - flows["displacement"].get(k, 0.0)
        out[k] = {
            "reward": round(surplus - flows["paid"].get(k, 0.0) - CARE_COST * stranded.get(k, 0), 2),
            "partner_surplus": round(surplus, 2),
            "paid_partners": round(flows["paid"].get(k, 0.0), 2),
            "own_stranded": stranded.get(k, 0),
        }
    return out


def learn(episodes: int = 40, with_ledger: bool = True, passengers: int = 90, seed: int = 0, progress=None) -> dict:
    """One learning run: `episodes` hub-wide disruptions (seed = episode number), the same for both conditions."""
    bandits = {k: Bandit(random.Random(seed * 1009 + i)) for i, k in enumerate(CARRIERS)}
    ledger: dict[str, int] = {}
    history = []
    for t in range(episodes):
        choice = {k: b.choose(t, episodes) for k, b in bandits.items()}
        sim = Simulation(
            RunOptions(
                seed=t,
                passengers=passengers,
                high_load=True,
                hub_cancellations=3,
                airline_policies=choice,
                interline_ledger=ledger if with_ledger else {},
                write_trace=False,
            )
        )
        initial_free = {fid: f.seats_free for fid, f in sim.scenario.flights.items()}
        sim.run()
        sim.resolve_approvals(approve=True)  # a simulated controller, as in the benchmark
        r = rewards(sim, initial_free)
        for k, b in bandits.items():
            if k in r:
                b.update(choice[k], r[k]["reward"])
        if with_ledger:
            ledger = net_ledger(sim.coordinator.ledger())
        history.append(
            {
                "episode": t,
                "policies": choice,
                "airlines": r,
                "recovered_pct": sim.metrics["recovered_pct"],
                "stranded_by_refusal": sim.metrics["passengers_stranded_by_refusal"],
                "ledger_after": dict(ledger),
            }
        )
        if progress:
            progress(f"{'ledger' if with_ledger else 'no ledger'} episode {t + 1}/{episodes}: {choice}")
    tail = history[len(history) // 2 :]  # second half: after most of the exploration
    return {
        "with_ledger": with_ledger,
        "episodes": episodes,
        "care_cost": CARE_COST,
        "learned": {k: max(b.arms, key=lambda a: (b.means.get(a, float("-inf")), -b.arms.index(a))) for k, b in bandits.items()},
        "mean_reward_by_policy": {k: {a: round(v, 2) for a, v in b.means.items()} for k, b in bandits.items()},
        "times_chosen": {k: dict(b.counts) for k, b in bandits.items()},
        "accept_share_second_half": {
            k: round(sum(h["policies"][k] == "accept" for h in tail) / max(1, len(tail)), 2) for k in CARRIERS
        },
        "recovered_pct_second_half": round(sum(h["recovered_pct"] for h in tail) / max(1, len(tail)), 2),
        "history": history,
    }


def experiment(episodes: int = 40, passengers: int = 90, progress=None) -> dict:
    return {
        "with_ledger": learn(episodes, True, passengers, progress=progress),
        "without_ledger": learn(episodes, False, passengers, progress=progress),
    }


def save(result: dict, out_dir=None) -> list:
    out_dir = out_dir or RUNS_DIR
    path = out_dir / "learn_policy.json"
    path.write_text(json.dumps(result, indent=2))
    paths = [path]
    try:
        paths.append(plot(result, out_dir / "learn_policy.png"))
    except ImportError:  # matplotlib is optional for this
        pass
    return paths


def plot(result: dict, path):
    """Each airline's average reward per policy, without and with the ledger (labels: times chosen)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = {"accept": "#0B2D4E", "own_first": "#7FA7C2", "refuse": "#E8643C"}
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=True)
    for ax, key, title in zip(axes, ("without_ledger", "with_ledger"), ("Without the ledger", "With the reciprocity ledger")):
        r = result[key]
        width = 0.26
        for j, arm in enumerate(PARTNER_POLICIES):
            xs = [i + (j - 1) * width for i in range(len(CARRIERS))]
            ys = [r["mean_reward_by_policy"][k].get(arm, 0.0) for k in CARRIERS]
            bars = ax.bar(xs, ys, width, label=arm, color=colours[arm])
            for b, k in zip(bars, CARRIERS):
                ax.annotate(f"{r['times_chosen'][k].get(arm, 0)}x", (b.get_x() + b.get_width() / 2, b.get_height()),
                            ha="center", va="bottom" if b.get_height() >= 0 else "top", fontsize=8)
        ax.set_xticks(range(len(CARRIERS)), [k + "\nlearned: " + r["learned"][k] for k in CARRIERS])
        ax.axhline(0, color="#999", linewidth=0.8)
        ax.set_title(f"{title} ({r['episodes']} disruptions)")
        ax.grid(axis="y", alpha=0.3)
    axes[0].set_ylabel("average reward per disruption")
    axes[1].legend(title="partner policy")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path
