"""Passenger self-service on the exchange, and the Nexus Air portal service that calls it."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from flightrescue.api.app import app as exchange_app
from portal.chat import Assistant, Session, find_booking_ref, parse_clock
from portal.client import FlightRescueClient
from portal.server import create_app

exchange = TestClient(exchange_app)


def _finished_run(seed: int = 3, passengers: int = 30) -> str:
    run_id = exchange.post("/api/runs", json={"seed": seed, "passengers": passengers}).json()["run_id"]
    for _ in range(100):
        if exchange.get(f"/api/runs/{run_id}").json()["status"] == "finished":
            return run_id
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def _rebooked_with_options(run_id: str) -> tuple[str, list[dict]]:
    for b in exchange.get(f"/api/runs/{run_id}/passengers").json():
        if b["status"] == "rebooked":
            opts = exchange.get(f"/api/runs/{run_id}/passengers/{b['pnr']}/options").json()["options"]
            if any(not o["needs_approval"] for o in opts):
                return b["pnr"], opts
    pytest.skip("no rebooked booking with an alternative in this scenario")


# ---------------------------------------------------------------- exchange self-service API


def test_booking_view_and_unknown_booking():
    run_id = _finished_run()
    b = exchange.get(f"/api/runs/{run_id}/passengers/PNR0001").json()
    assert b["pnr"] == "PNR0001" and b["original_flight"]["cancelled"]
    assert exchange.get(f"/api/runs/{run_id}/passengers/PNR9999").status_code == 404


def test_options_are_verified_and_exclude_the_current_plan():
    run_id = _finished_run()
    pnr, opts = _rebooked_with_options(run_id)
    current = exchange.get(f"/api/runs/{run_id}/passengers/{pnr}").json()["assignment"]["itinerary"]["flight_ids"]
    assert opts and all(o["flight_ids"] != current for o in opts)
    assert all(not leg["cancelled"] for o in opts for leg in o["legs"])


def test_choose_switches_the_plan_and_keeps_the_rules():
    run_id = _finished_run()
    pnr, opts = _rebooked_with_options(run_id)
    pick = next(o for o in opts if not o["needs_approval"])
    r = exchange.post(f"/api/runs/{run_id}/passengers/{pnr}/choose", json={"flight_ids": pick["flight_ids"]})
    assert r.status_code == 200 and r.json()["status"] == "rebooked"
    assert r.json()["booking"]["assignment"]["itinerary"]["flight_ids"] == pick["flight_ids"]
    assert exchange.get(f"/api/runs/{run_id}").json()["metrics"]["hard_constraint_violations"] == 0
    events = exchange.get(f"/api/runs/{run_id}/trace").text.splitlines()
    assert any(json.loads(e)["type"] == "PASSENGER_REQUEST" for e in events)


def test_choice_waiting_for_approval_keeps_the_current_booking():
    """A refused or pending choice must never cost the passenger the booking they already had."""
    from flightrescue.api.app import RUNS

    run_id = _finished_run()
    pnr, opts = _rebooked_with_options(run_id)
    coord = RUNS[run_id].coordinator
    coord.protocol.human_approval_cost_threshold = 0  # every choice now goes to the controller
    url = f"/api/runs/{run_id}/passengers/{pnr}"
    before = exchange.get(url).json()["assignment"]
    old_flights = before["itinerary"]["flight_ids"]
    size = coord.passengers[pnr].group.size
    free_before = {f: coord.holds.free_seats(f) for f in old_flights}

    def choose_and_get_approval(pick):
        r = exchange.post(f"{url}/choose", json={"flight_ids": pick["flight_ids"]})
        assert r.status_code == 200 and r.json()["status"] == "pending_approval"
        pending = [a for a in exchange.get(f"/api/runs/{run_id}/approvals").json() if a["pnr"] == pnr and a["status"] == "pending"]
        assert len(pending) == 1 and pending[0]["context"]["keeps_if_rejected"] == old_flights
        return pending[0]["approval_id"]

    # Rejected: the passenger keeps the old booking, and its seats were never given away.
    approval = choose_and_get_approval(opts[0])
    untouched = set(old_flights) - set(opts[0]["flight_ids"])  # legs the new plan does not also hold
    assert all(coord.holds.free_seats(f) == free_before[f] for f in untouched)
    assert exchange.post(f"/api/runs/{run_id}/approvals/{approval}", json={"approve": False}).status_code == 200
    after = exchange.get(url).json()["assignment"]
    assert after["status"] == "rebooked" and after["itinerary"]["flight_ids"] == old_flights
    assert {f: coord.holds.free_seats(f) for f in old_flights} == free_before

    # Approved: the new plan is booked and only then are the old seats given back.
    pick = exchange.get(f"{url}/options").json()["options"][0]
    approval = choose_and_get_approval(pick)
    assert exchange.post(f"/api/runs/{run_id}/approvals/{approval}", json={"approve": True}).status_code == 200
    after = exchange.get(url).json()["assignment"]
    assert after["status"] == "rebooked" and after["itinerary"]["flight_ids"] == pick["flight_ids"]
    for f in set(old_flights) - set(pick["flight_ids"]):
        assert coord.holds.free_seats(f) == free_before[f] + size
    assert exchange.get(f"/api/runs/{run_id}").json()["metrics"]["hard_constraint_violations"] == 0


def test_choose_refuses_an_unknown_or_unquoted_flight():
    run_id = _finished_run()
    r = exchange.post(f"/api/runs/{run_id}/passengers/PNR0001/choose", json={"flight_ids": ["XX999"]})
    assert r.status_code == 409


def test_preferences_and_refund():
    run_id = _finished_run()
    b = exchange.post(f"/api/runs/{run_id}/passengers/PNR0002/preferences", json={"deadline": 900, "accessibility": True}).json()
    assert b["preferences"]["deadline"] == 900 and b["preferences"]["accessibility"]
    b = exchange.post(f"/api/runs/{run_id}/passengers/PNR0002/preferences", json={"clear_deadline": True}).json()
    assert b["preferences"]["deadline"] is None
    r = exchange.post(f"/api/runs/{run_id}/passengers/PNR0002/refund").json()
    assert r["booking"]["assignment"]["status"] == "refund"


# ---------------------------------------------------------------- portal service (guided mode)


def _portal(model=None):
    client = FlightRescueClient(exchange)  # the exchange's TestClient is an httpx.Client
    return TestClient(create_app(client, Assistant(client, model)))


def test_portal_guided_chat_switches_flight_after_confirmation():
    run_id = _finished_run()
    pnr, opts = _rebooked_with_options(run_id)
    portal = _portal()
    assert portal.post("/portal-api/demo/use", json={"run_id": run_id}).status_code == 200
    sid = portal.post("/portal-api/session").json()["session_id"]
    r = portal.post(f"/portal-api/session/{sid}/chat", json={"message": f"hello, my booking is {pnr}"}).json()
    assert r["booking"]["pnr"] == pnr and r["mode"] == "guided"
    r = portal.post(f"/portal-api/session/{sid}/chat", json={"message": "show me other flights"}).json()
    options = next(c for c in r["cards"] if c["type"] == "options")["options"]
    target = next(o for o in options if not o["needs_check"])
    r = portal.post(f"/portal-api/session/{sid}/select", json={"option_id": target["option_id"]}).json()
    assert r["cards"][0]["type"] == "confirm"
    r = portal.post(f"/portal-api/session/{sid}/confirm").json()
    assert r["booking"]["status"] == "rebooked" and r["booking"]["itinerary"]["refs"] == target["refs"]


def test_portal_passenger_view_hides_prices_and_real_carrier_names():
    run_id = _finished_run()
    portal = _portal()
    portal.post("/portal-api/demo/use", json={"run_id": run_id})
    sid = portal.post("/portal-api/session").json()["session_id"]
    b = portal.post(f"/portal-api/session/{sid}/login", json={"booking_ref": "PNR0001"}).json()["booking"]
    text = json.dumps(b)
    assert "price" not in text
    assert b["original"]["airline"] == "Nexus Air" and b["original"]["flight"].startswith("NX")


def test_portal_needs_an_active_run():
    portal = _portal()
    sid = portal.post("/portal-api/session").json()["session_id"]
    assert portal.post(f"/portal-api/session/{sid}/login", json={"booking_ref": "PNR0001"}).status_code == 409


# ---------------------------------------------------------------- model mode (scripted fake model)


class ScriptedModel:
    """Returns pre-written assistant messages, as a model behind OpenRouter would."""

    def __init__(self, script):
        self.script = list(script)
        self.seen: list[list[dict]] = []

    def complete(self, messages, tools):
        self.seen.append(messages)
        return self.script.pop(0)


def _call(name, args=None, cid="c1"):
    return {"content": None, "tool_calls": [{"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args or {})}}]}


def test_model_cannot_book_without_a_later_confirmation():
    run_id = _finished_run()
    pnr, opts = _rebooked_with_options(run_id)
    client = FlightRescueClient(exchange)
    model = ScriptedModel(
        [
            _call("retrieve_booking", {"booking_reference": pnr}, "a"),
            _call("find_alternative_flights", {}, "b"),
            _call("propose_option", {"option_id": "opt1"}, "c"),
            _call("confirm_pending", {}, "d"),  # same turn: must be refused
            {"content": "Shall I switch you to that flight?", "tool_calls": None},
            _call("confirm_pending", {}, "e"),  # next turn, after the passenger's yes
            {"content": "Done, you're confirmed.", "tool_calls": None},
        ]
    )
    bot = Assistant(client, model)
    s = Session("s1", run_id)
    bot.chat(s, f"Booking {pnr}, can I get an earlier flight? Book the first one.")
    refused = [m for m in s.history if m["role"] == "tool" and "has not confirmed" in m["content"]]
    assert refused, "confirm in the same turn must be refused"
    assert s.pending is not None
    before = exchange.get(f"/api/runs/{run_id}/passengers/{pnr}").json()["assignment"]["itinerary"]["flight_ids"]
    out = bot.chat(s, "yes please")
    after = exchange.get(f"/api/runs/{run_id}/passengers/{pnr}").json()["assignment"]
    assert out.text == "Done, you're confirmed."
    if s.options == {} and after["status"] in ("rebooked", "pending_approval"):
        assert after["itinerary"]["flight_ids"] != before


def test_model_only_books_option_ids_it_was_given():
    run_id = _finished_run()
    client = FlightRescueClient(exchange)
    model = ScriptedModel(
        [
            _call("retrieve_booking", {"booking_reference": "PNR0001"}, "a"),
            _call("propose_option", {"option_id": "opt7"}, "b"),
            {"content": "I need to search first.", "tool_calls": None},
        ]
    )
    s = Session("s2", run_id)
    Assistant(client, model).chat(s, "PNR0001 put me on opt7")
    assert s.pending is None
    assert any("unknown option" in m["content"] for m in s.history if m["role"] == "tool")


def test_time_and_reference_parsing():
    assert parse_clock("7pm") == 19 * 60
    assert parse_clock("6:30 pm") == 18 * 60 + 30
    assert parse_clock("18:00") == 18 * 60
    assert parse_clock("12 am") == 0
    assert parse_clock("noon-ish") is None
    assert find_booking_ref("my ref is pnr 7") == "PNR0007"
    assert find_booking_ref("PNR0042 please") == "PNR0042"
