"""Jurisdiction policy module.

Produces recommendations and policy checks, not legal rulings. Values are simplified
for the simulation; no real compensation amounts are calculated.
"""

from __future__ import annotations

from .models import PassengerGroup

ACTION_SETS = {
    # EU Regulation 261/2004: reimbursement, earliest rerouting, or later rerouting
    "EU261": ["reimbursement", "reroute_earliest", "reroute_later"],
    # US DOT: automatic refund for qualifying cancellations; rebooking on another carrier not generally required
    "US_DOT": ["refund", "reroute_same_carrier", "reroute_partner_if_agreed"],
}


def allowed_actions(jurisdiction: str) -> list[str]:
    return ACTION_SETS.get(jurisdiction, [])


def recommend(group: PassengerGroup, jurisdiction: str = "US_DOT") -> dict:
    """TODO: optionally use an LLM to interpret policy text and draft explanations only."""
    actions = allowed_actions(jurisdiction)
    preferred = actions[0] if group.prefers_refund and actions else (actions[1] if len(actions) > 1 else None)
    return {"jurisdiction": jurisdiction, "actions": actions, "recommended": preferred, "binding": False}
