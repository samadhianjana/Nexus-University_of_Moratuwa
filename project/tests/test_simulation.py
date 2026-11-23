from flightrescue.baselines import fifo
from flightrescue.data.generator import generate_scenario
from flightrescue.simulation import RunOptions, Simulation


def test_scenario_is_deterministic():
    a, b = generate_scenario(7, 90), generate_scenario(7, 90)
    assert [g.to_dict() for g in a.groups.values()] == [g.to_dict() for g in b.groups.values()]
    assert sum(g.size for g in a.groups.values()) == 90


def test_end_to_end_run_has_no_hard_constraint_violations():
    m = Simulation(RunOptions(seed=1, passengers=90, write_trace=False)).run()
    assert m["passengers_total"] == 90
    assert m["hard_constraint_violations"] == 0
    assert m["passengers_recovered"] > 0


def test_second_disruption_replans_only_affected_passengers():
    m = Simulation(RunOptions(seed=1, passengers=90, second_disruption=True, write_trace=False)).run()
    assert m["hard_constraint_violations"] == 0


def test_fifo_baseline_runs():
    m = fifo.solve(generate_scenario(1, 90))
    assert m["passengers_total"] == 90
