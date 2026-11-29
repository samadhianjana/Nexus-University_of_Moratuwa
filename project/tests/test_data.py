import json

import pandas as pd
import pytest
from sample_data import db1b_rows, write_bts_csv, write_bts_zip, write_db1b_csv

from flightrescue.baselines import fifo, oracle, single_agent, stale_central
from flightrescue.data import loaders
from flightrescue.data.generator import generate_bts_scenario, generate_scenario
from flightrescue.simulation import RunOptions, Simulation

DAY = "2024-01-16"


@pytest.fixture()
def bts(tmp_path):
    return write_bts_csv(tmp_path / "bts.csv"), tmp_path / "cache"


def test_read_day_drops_cancelled_diverted_and_other_days(bts):
    path, cache = bts
    day = loaders.read_bts_day(path, DAY, cache)
    assert set(day["FlightDate"]) == {DAY}
    assert 900 not in set(day["Flight_Number_Reporting_Airline"]) and 901 not in set(day["Flight_Number_Reporting_Airline"])
    assert (day["Cancelled"] == 0).all() and (day["Diverted"] == 0).all()


def test_read_day_caches_the_slice_and_uses_it(bts):
    path, cache = bts
    first = loaders.read_bts_day(path, DAY, cache)
    assert (cache / f"bts_{DAY}.csv").exists()
    path.unlink()  # the raw file is gone: the cached slice is enough
    again = loaders.read_bts_day(path, DAY, cache)
    assert len(again) == len(first)


def test_read_day_defaults_to_the_first_date_and_reads_zip_files(tmp_path):
    z = write_bts_zip(tmp_path / "month.zip")
    day = loaders.read_bts_day(z, None, tmp_path / "cache")
    assert set(day["FlightDate"]) == {DAY}  # 2024-01-16 sorts before 2024-01-17


def test_missing_and_empty_inputs_fail_clearly(tmp_path):
    with pytest.raises(FileNotFoundError, match="data/README.md"):
        loaders.read_bts_day(tmp_path / "nope.csv", DAY, tmp_path)
    path = write_bts_csv(tmp_path / "bts.csv")
    with pytest.raises(ValueError, match="no flights"):
        loaders.read_bts_day(path, "1999-01-01", tmp_path / "c")
    with pytest.raises(FileNotFoundError):
        loaders.load_airports(tmp_path / "nope.csv")


def test_timezone_offsets_are_recovered_from_the_data(bts):
    day = loaders.read_bts_day(*bts[:1], DAY, bts[1])
    off = loaders.timeline_offsets(day, "ORD")
    assert off == {"ORD": 0, "SFO": -120, "DEN": -60, "LAS": -120, "EWR": 60}


def test_legs_are_placed_on_one_timeline(bts):
    day = loaders.read_bts_day(bts[0], DAY, bts[1])
    off = loaders.timeline_offsets(day, "ORD")
    flights = {f.flight_id: f for f in loaders.flights_on_timeline(day, off)}
    nonstop = flights["UA101"]  # ORD-SFO, 06:00 Chicago time, 270 minutes
    assert (nonstop.dep, nonstop.arr) == (360, 630)
    # a Denver departure at 10:00 Mountain time is 11:00 on the Chicago timeline
    den = next(f for f in flights.values() if f.origin == "DEN")
    local = int(day[day["Flight_Number_Reporting_Airline"] == int(den.flight_id[2:])]["CRSDepTime"].iloc[0])
    assert den.dep == (local // 100) * 60 + local % 100 + 60
    assert all(f.arr > f.dep for f in flights.values())
    assert loaders.capacity_for(300) < loaders.capacity_for(700) < loaders.capacity_for(1500) < loaders.capacity_for(2500)




def test_distributions_from_survey_records(tmp_path):
    p = write_db1b_csv(tmp_path / "db1b.csv")
    d = loaders.load_od_distributions(p, "ORD", "SFO", cache_dir=tmp_path / "c")
    assert d["records"] == len(db1b_rows()) - 1  # the LAX-JFK record is another market
    assert 0 < d["nonstop_share"] < 1
    assert abs(sum(d["party_size_share"].values()) - 1) < 1e-9 and max(d["party_size_share"]) <= 9  # no bulk record
    q = d["fare_quantiles"]
    assert 200 <= q["0.1"] <= q["0.5"] <= q["0.9"] <= 750  # the $5 and bulk fares are gone
    assert d["carriers"]["UA"]["median_fare"] < d["carriers"]["AA"]["median_fare"] or "AA" not in d["carriers"]
    p.unlink()
    assert loaders.load_od_distributions(p, "ORD", "SFO", cache_dir=tmp_path / "c") == json.loads((tmp_path / "c" / "db1b_ORD_SFO.json").read_text())


def test_distributions_reject_an_empty_market(tmp_path):
    p = write_db1b_csv(tmp_path / "db1b.csv")
    with pytest.raises(ValueError, match="no ORD-JFK"):
        loaders.load_od_distributions(p, "ORD", "JFK", cache_dir=tmp_path / "c")


def test_distributions_from_records_directly():
    df = pd.DataFrame(db1b_rows(), columns=["Origin", "Dest", "MktCoupons", "Passengers", "MktFare", "BulkFare", "RPCarrier"])
    d = loaders.distributions_from_records(df[df["Origin"] == "ORD"])
    assert set(d["party_size_share"]) <= set(range(1, 10))


# ---------------------------------------------------------------------------- scenario from real flights


def _scenario(tmp_path, **kw):
    path = write_bts_csv(tmp_path / "bts.csv")
    return generate_bts_scenario(kw.pop("seed", 1), kw.pop("n", 60), bts_path=path, date=DAY, db1b_path=tmp_path / "none.csv", **kw)


def test_bts_scenario_structure(tmp_path, monkeypatch):
    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    sc = _scenario(tmp_path)
    assert sc.meta["source"] == "bts" and sc.meta["date"] == DAY
    assert set(sc.meta["carriers"]) == {"AA", "UA", "WN"}
    assert set(sc.meta["hubs"]) == {"DEN", "LAS"}  # EWR is a 'detour' of 1.8x the nonstop distance
    assert sc.airline_costs.keys() == set(sc.meta["carriers"])
    d = sc.flights[sc.disrupted_flight]
    assert (d.origin, d.dest) == ("ORD", "SFO") and 5 * 60 <= d.dep <= 13 * 60 and d.booked == d.capacity
    assert sum(g.size for g in sc.groups.values()) == 60
    assert all(g.original_flight == d.flight_id and g.scheduled_arrival == d.arr for g in sc.groups.values())
    assert all(0 <= f.booked <= f.capacity for f in sc.flights.values())
    assert all(f.arr > f.dep for f in sc.flights.values())
    assert {(f.origin, f.dest) for f in sc.flights.values()} <= {("ORD", "SFO"), ("ORD", "DEN"), ("DEN", "SFO"), ("ORD", "LAS"), ("LAS", "SFO")}
    partners = [c for c in sc.meta["carriers"] if c != d.carrier]
    assert any(sc.interline[(d.carrier, c)] != "none" for c in partners)


def test_bts_scenario_is_repeatable_and_seeds_differ(tmp_path, monkeypatch):
    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    a, b = _scenario(tmp_path, seed=3), _scenario(tmp_path, seed=3)
    assert [g.to_dict() for g in a.groups.values()] == [g.to_dict() for g in b.groups.values()]
    assert {k: f.to_dict() for k, f in a.flights.items()} == {k: f.to_dict() for k, f in b.flights.items()}
    assert any(_scenario(tmp_path, seed=s).disrupted_flight != a.disrupted_flight for s in range(4, 12))


def test_bts_scenario_uses_survey_party_sizes_and_fares_when_given(tmp_path, monkeypatch):
    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    path = write_bts_csv(tmp_path / "bts.csv")
    db1b = write_db1b_csv(tmp_path / "db1b.csv")
    sc = generate_bts_scenario(1, 200, bts_path=path, date=DAY, db1b_path=db1b)
    assert sc.meta["party_sizes_from_db1b"] is True
    assert max(g.size for g in sc.groups.values()) <= 6
    ua = sc.airline_costs["UA"]["base_transfer_price"]
    assert 100 <= ua <= 450 and abs(ua - 0.6 * 292.5) < 25  # 60% of UA's median fare in the sample


def test_bts_scenario_fails_clearly_without_the_route(tmp_path, monkeypatch):
    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    path = write_bts_csv(tmp_path / "bts.csv")
    with pytest.raises(ValueError, match="no ORD-JFK"):
        generate_bts_scenario(1, 30, bts_path=path, date=DAY, dest="JFK", db1b_path=tmp_path / "x.csv")


def test_every_method_runs_on_the_real_data_scenario(tmp_path, monkeypatch):
    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    path = write_bts_csv(tmp_path / "bts.csv")
    monkeypatch.setattr("flightrescue.data.generator.BTS_PATH", path)
    monkeypatch.setattr("flightrescue.data.generator.BTS_DATE", DAY)
    sim = Simulation(RunOptions(seed=2, passengers=60, data_source="bts", write_trace=False))
    m = sim.run()
    assert m["hard_constraint_violations"] == 0 and m["passengers_total"] == 60
    assert set(sim.airlines) == set(sim.scenario.meta["carriers"])  # agents follow the scenario's carriers
    for solve in (fifo.solve, single_agent.solve, lambda s: oracle.solve(s, time_limit_s=3), lambda s: stale_central.solve(s, time_limit_s=3)):
        r = solve(generate_scenario(2, 60, source="bts"))
        assert r["hard_constraint_violations"] == 0 and r["passengers_total"] == 60


def test_synthetic_stays_the_default_and_bad_sources_are_rejected():
    assert generate_scenario(1, 30).meta == {}
    assert generate_scenario(1, 30, source="synthetic").disrupted_flight == "AA100"
    with pytest.raises(ValueError, match="unknown data source"):
        generate_scenario(1, 30, source="faa")


def test_read_day_without_a_date_uses_the_one_cached_slice(bts):
    # data/README.md: prepare-data with --date, then simulate with no date set and no raw .csv
    path, cache = bts
    first = loaders.read_bts_day(path, DAY, cache)
    path.unlink()
    again = loaders.read_bts_day(path, None, cache)
    assert len(again) == len(first)
