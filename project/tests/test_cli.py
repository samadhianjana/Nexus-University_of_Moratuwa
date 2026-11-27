import json
import sys

import main as cli


def test_simulate_accepts_the_new_flags(monkeypatch, capsys):
    argv = [
        "main.py", "simulate", "--seed", "1", "--passengers", "30", "--cancellations", "2", "--seat-loss-events", "1",
        "--message-loss", "0.2", "--message-delay", "1.5", "--failed-airline", "UA", "--failed-airline-round", "2",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    out = capsys.readouterr().out
    metrics = json.loads(out[out.index("{"):])
    assert metrics["passengers_total"] == 30
    assert metrics["hard_constraint_violations"] == 0


def test_simulate_rejects_unknown_flags(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "simulate", "--no-such-flag"])
    try:
        cli.main()
    except SystemExit as e:
        assert e.code != 0
    else:
        raise AssertionError("expected argparse to exit")


def test_simulate_accepts_priority_economy_and_failed_passenger_flags(monkeypatch, capsys):
    argv = [
        "main.py", "simulate", "--seed", "1", "--passengers", "30", "--priority", "fifo", "--economy-seat-cap", "5",
        "--economy-price-cap", "400", "--failed-passengers", "0.1",
    ]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    out = capsys.readouterr().out
    assert json.loads(out[out.index("{"):])["passengers_total"] == 30


def test_simulate_rejects_unknown_priority(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py", "simulate", "--priority", "random"])
    try:
        cli.main()
    except SystemExit as e:
        assert e.code != 0
    else:
        raise AssertionError("expected argparse to exit")


def test_prepare_data_cuts_the_slices(monkeypatch, capsys, tmp_path):
    from sample_data import write_bts_csv, write_db1b_csv

    from flightrescue.data import loaders

    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    bts, db1b = write_bts_csv(tmp_path / "bts.csv"), write_db1b_csv(tmp_path / "db1b.csv")
    monkeypatch.setattr(sys, "argv", ["main.py", "prepare-data", "--bts", str(bts), "--date", "2024-01-16", "--db1b", str(db1b)])
    cli.main()
    out = capsys.readouterr().out
    assert "BTS:" in out and "2024-01-16" in out and "DB1B ORD-SFO" in out
    assert (tmp_path / "cache" / "bts_2024-01-16.csv").exists() and (tmp_path / "cache" / "db1b_ORD_SFO.json").exists()


def test_prepare_data_without_the_survey_says_so(monkeypatch, capsys, tmp_path):
    from sample_data import write_bts_csv

    from flightrescue.data import loaders

    monkeypatch.setattr(loaders, "PROCESSED_DATA_DIR", tmp_path / "cache")
    bts = write_bts_csv(tmp_path / "bts.csv")
    monkeypatch.setattr(sys, "argv", ["main.py", "prepare-data", "--bts", str(bts), "--date", "2024-01-16", "--db1b", str(tmp_path / "none.csv")])
    cli.main()
    assert "stay synthetic" in capsys.readouterr().out
