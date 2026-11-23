"""Single AI agent with tools (required single-agent comparison).

One agent with central information calls routing and optimiser tools
(e.g. `candidate_itineraries`, `oracle.solve`) to produce a plan.

TODO: implement the tool-calling loop. Any LLM provider and model used must be
listed in docs/PROJECT_DETAILS.md, and API keys are read from the environment only.
"""

from __future__ import annotations

from ..data.generator import Scenario


def solve(sc: Scenario) -> dict:
    raise NotImplementedError("Single-agent baseline not implemented yet")
