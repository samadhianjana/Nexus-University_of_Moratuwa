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
"""

from __future__ import annotations

from typing import Any

ABLATIONS = ("negotiation", "passenger_agents")


def apply_ablations(sim: Any, negotiation: bool = True, passenger_agents: bool = True) -> Any:
    for airline in sim.airlines.values():
        airline.negotiate = negotiation
    for passenger in sim.passengers.values():
        passenger.active = passenger_agents
    return sim
