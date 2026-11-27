from flightrescue.models import Itinerary, PassengerGroup
from flightrescue.policy import allowed_actions, eu261_band, eu261_care_threshold, recommend

ARR = 750


def _group(**kw):
    base = dict(pnr="PNR0001", size=1, origin="ORD", dest="SFO", original_flight="AA100", scheduled_arrival=ARR)
    base.update(kw)
    return PassengerGroup(**base)


def _it(arrival, carriers=("AA",)):
    return Itinerary("PNR0001", [f"F{i}" for i in range(len(carriers))], arrival, list(carriers), 200.0)


def test_action_sets():
    assert allowed_actions("EU261") == ["reimbursement", "reroute_earliest", "reroute_later"]
    assert allowed_actions("nowhere") == []


def test_eu261_distance_bands_and_care_thresholds():
    assert eu261_band(1000) == "short" and eu261_care_threshold(1000) == 120
    assert eu261_band(2960) == "medium" and eu261_care_threshold(2960) == 180
    assert eu261_band(6000) == "long" and eu261_care_threshold(6000) == 240


def test_eu261_short_wait_rerouting_with_compensation():
    r = recommend(_group(), "EU261", itinerary=_it(ARR + 60), distance_km=1000)
    assert r["recommended"] == "reroute_earliest"
    assert r["care"] == []
    assert r["compensation"] == {"may_apply": True, "band": "short"}
    assert r["binding"] is False and r["refund_eligible"] is True


def test_eu261_long_wait_overnight_gets_meals_and_hotel():
    r = recommend(_group(), "EU261", itinerary=_it(24 * 60 + 120), distance_km=2960)
    assert set(r["care"]) == {"meals_refreshments", "communication", "hotel", "hotel_transfer"}


def test_eu261_no_compensation_for_extraordinary_or_early_notice():
    assert recommend(_group(), "EU261", delay_minutes=300, extraordinary=True)["compensation"] is None
    assert recommend(_group(), "EU261", delay_minutes=300, notice_days=14)["compensation"] is None
    # care is still owed in extraordinary circumstances
    assert "meals_refreshments" in recommend(_group(), "EU261", delay_minutes=300, extraordinary=True)["care"]


def test_eu261_refund_preference_or_missed_deadline_means_reimbursement():
    assert recommend(_group(prefers_refund=True), "EU261")["recommended"] == "reimbursement"
    late = recommend(_group(deadline=ARR + 60), "EU261", itinerary=_it(ARR + 120))
    assert late["recommended"] == "reimbursement"


def test_us_dot_refund_and_rerouting():
    assert recommend(_group(prefers_refund=True))["recommended"] == "refund"
    assert recommend(_group(), itinerary=_it(ARR + 60))["recommended"] == "reroute_same_carrier"
    assert recommend(_group(), itinerary=_it(ARR + 60, ("UA",)))["recommended"] == "reroute_partner_if_agreed"
    assert recommend(_group(deadline=ARR + 30), itinerary=_it(ARR + 60))["recommended"] == "refund"
    r = recommend(_group(), itinerary=_it(ARR + 60, ("UA",)), partner_agreed=False)
    assert r["recommended"] == "reroute_same_carrier"
    assert "reroute_partner_if_agreed" not in r["actions"]
    assert r["compensation"] is None


def test_us_dot_care_only_for_controllable_delays():
    assert recommend(_group(), delay_minutes=200)["care"] == ["meals_refreshments", "communication"]
    assert recommend(_group(), delay_minutes=120)["care"] == []
    assert recommend(_group(), delay_minutes=200, overnight=True, airline_controllable=False)["care"] == []


def test_unknown_jurisdiction_gives_no_recommendation():
    r = recommend(_group(), "XX")
    assert r["recommended"] is None and r["actions"] == []
