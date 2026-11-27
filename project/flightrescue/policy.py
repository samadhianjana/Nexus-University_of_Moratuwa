"""Jurisdiction policy module.

Produces recommendations and policy checks, not legal rulings. The rules are simplified
for the simulation and no money amounts are calculated: compensation is reported only as
a distance band.

EU Regulation 261/2004 (simplified) for a cancellation:
* the passenger chooses between reimbursement, rerouting at the earliest opportunity, or
  rerouting at a later date of their choice (Art. 8);
* care while waiting (Art. 9): meals and refreshments plus two communications once the wait
  reaches 2 h (flights up to 1500 km), 3 h (1500-3500 km) or 4 h (over 3500 km), and a hotel
  with transfers when an overnight stay is needed;
* compensation may apply (Art. 7), by distance band, unless the passenger was told at least
  14 days ahead or the cause was an extraordinary circumstance.

US DOT (simplified, 2024 refund rule) for a cancellation:
* a passenger who declines the rebooking is owed an automatic refund;
* rebooking on another carrier is not required, only where the airline has agreed it;
* meals or hotels are not required by federal rule; they come from the airline's own
  customer service commitments, which usually cover delays it controls (meal at 3 h, hotel
  overnight).
"""

from __future__ import annotations

from .models import Itinerary, PassengerGroup

ACTION_SETS = {
    # EU Regulation 261/2004: reimbursement, earliest rerouting, or later rerouting
    "EU261": ["reimbursement", "reroute_earliest", "reroute_later"],
    # US DOT: automatic refund for qualifying cancellations; rebooking on another carrier not generally required
    "US_DOT": ["refund", "reroute_same_carrier", "reroute_partner_if_agreed"],
}

EU_SHORT_KM = 1500
EU_MEDIUM_KM = 3500
US_DOT_MEAL_DELAY_MIN = 180
OVERNIGHT_CUTOFF = 24 * 60


def allowed_actions(jurisdiction: str) -> list[str]:
    return list(ACTION_SETS.get(jurisdiction, []))


def eu261_band(distance_km: float) -> str:
    if distance_km <= EU_SHORT_KM:
        return "short"
    if distance_km <= EU_MEDIUM_KM:
        return "medium"
    return "long"


def eu261_care_threshold(distance_km: float) -> int:
    """Wait in minutes after which meals and refreshments are owed."""
    return {"short": 120, "medium": 180, "long": 240}[eu261_band(distance_km)]


def _care(meals: bool, hotel: bool) -> list[str]:
    care = []
    if meals:
        care += ["meals_refreshments", "communication"]
    if hotel:
        care += ["hotel", "hotel_transfer"]
    return care


def recommend(
    group: PassengerGroup,
    jurisdiction: str = "US_DOT",
    *,
    itinerary: Itinerary | None = None,
    delay_minutes: int | None = None,
    distance_km: float = 2960.0,  # ORD-SFO, the simulated route
    overnight: bool | None = None,
    airline_controllable: bool = True,
    extraordinary: bool = False,
    notice_days: int = 0,
    partner_agreed: bool = True,
) -> dict:
    """What a passenger group is owed after a cancellation, as a non-binding recommendation.

    The delay and overnight stay are taken from the itinerary when one is given.
    """
    actions = allowed_actions(jurisdiction)
    if itinerary is not None:
        delay = max(0, itinerary.arrival - group.scheduled_arrival)
        is_overnight = itinerary.arrival >= OVERNIGHT_CUTOFF
    else:
        delay = delay_minutes or 0
        is_overnight = False
    if overnight is not None:
        is_overnight = overnight

    reasons: list[str] = []
    result = {
        "jurisdiction": jurisdiction,
        "actions": actions,
        "recommended": None,
        "refund_eligible": False,
        "care": [],
        "compensation": None,
        "reasons": reasons,
        "binding": False,
    }

    if jurisdiction == "EU261":
        result["refund_eligible"] = True
        reasons.append("cancellation: passenger may choose reimbursement or rerouting (Art. 8)")
        if group.prefers_refund:
            result["recommended"] = "reimbursement"
        elif group.deadline is not None and itinerary is not None and itinerary.arrival > group.deadline:
            result["recommended"] = "reimbursement"
            reasons.append("rerouting misses the passenger's deadline")
        else:
            result["recommended"] = "reroute_earliest"
        threshold = eu261_care_threshold(distance_km)
        meals = delay >= threshold
        if meals:
            reasons.append(f"wait of {delay} min reaches the {threshold} min care threshold (Art. 9)")
        if is_overnight:
            reasons.append("overnight stay needed: hotel and transfers (Art. 9)")
        result["care"] = _care(meals, is_overnight)
        if extraordinary:
            reasons.append("extraordinary circumstances: no compensation")
        elif notice_days >= 14:
            reasons.append("notified at least 14 days ahead: no compensation")
        else:
            result["compensation"] = {"may_apply": True, "band": eu261_band(distance_km)}
            reasons.append(f"compensation may apply, {eu261_band(distance_km)}-haul band (Art. 7)")
        return result

    if jurisdiction == "US_DOT":
        result["refund_eligible"] = True
        reasons.append("cancelled flight: automatic refund if the passenger declines rebooking")
        if group.prefers_refund:
            result["recommended"] = "refund"
        elif group.deadline is not None and itinerary is not None and itinerary.arrival > group.deadline:
            result["recommended"] = "refund"
            reasons.append("rebooking misses the passenger's deadline")
        elif itinerary is not None and partner_agreed and _uses_partner(group, itinerary):
            result["recommended"] = "reroute_partner_if_agreed"
        else:
            result["recommended"] = "reroute_same_carrier"
        if not partner_agreed:
            result["actions"] = [a for a in actions if a != "reroute_partner_if_agreed"]
        if airline_controllable:
            meals = delay >= US_DOT_MEAL_DELAY_MIN
            result["care"] = _care(meals, is_overnight)
            if result["care"]:
                reasons.append("controllable disruption: care from the airline's customer service commitment")
        else:
            reasons.append("uncontrollable cause: no care commitment")
        return result

    reasons.append(f"unknown jurisdiction {jurisdiction!r}: no recommendation")
    return result


def _uses_partner(group: PassengerGroup, it: Itinerary) -> bool:
    """True if the itinerary flies on a carrier other than the one that sold the original flight."""
    original = "".join(ch for ch in group.original_flight if ch.isalpha())
    return bool(original) and any(c != original for c in it.carriers)
