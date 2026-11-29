"""Ablation switches for the benchmark runner.

Call `apply_ablations` on a Simulation after it is built and before `run()`:

    sim = Simulation(RunOptions(seed=s, passengers=90, write_trace=False))
    apply_ablations(sim, negotiation=False)
    metrics = sim.run()

* negotiation=False       airlines skip their local CP-SAT model and post every free seat
                          (minus their reserve) at the base transfer price
* passenger_agents=False  passenger agents express no preferences: every offered itinerary
                          is accepted, ranked by arrival time, and nobody opts for a refund.
                          Hard limits (deadlines, connection times) are still checked by the verifier.
* verifier=False          the coordinator skips CONSTRAINT_CHECK: every held plan is committed. The
                          benchmark then re-checks every delivered plan (`rule_violations`), which shows
                          what the deterministic verifier prevents (proposal 5.4).
"""

from __future__ import annotations

from typing import Any

ABLATIONS = ("negotiation", "passenger_agents", "verifier")


class _NoChecks:
    """The real verifier with its itinerary check switched off (interline tables etc. still readable)."""

    def __init__(self, verifier: Any) -> None:
        self._verifier = verifier

    def check_itinerary(self, *args: Any, **kwargs: Any) -> list:
        return []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._verifier, name)


def apply_ablations(sim: Any, negotiation: bool = True, passenger_agents: bool = True, verifier: bool = True) -> Any:
    for airline in sim.airlines.values():
        airline.negotiate = negotiation
    for passenger in sim.passengers.values():
        passenger.active = passenger_agents
    if not verifier:
        sim.coordinator.verifier = _NoChecks(sim.verifier)
    return sim
