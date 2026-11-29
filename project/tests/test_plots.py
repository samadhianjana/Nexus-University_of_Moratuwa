import sys

import main as cli
from flightrescue.evaluation import plots, runner

PNG = b"\x89PNG\r\n\x1a\n"


def _rows():
    return runner.run_matrix([0, 1, 2], [runner.Scenario("n030_normal", 30), runner.Scenario("n030_high", 30, True)], ablations=True)


def test_summary_table_matches_the_rows():
    rows = _rows()
    t = {r["method"]: r for r in plots.summary_table(rows, "recovered_pct", "n030_high")}
    expected = [r["recovered_pct"] for r in rows if r["method"] == "oracle" and r["scenario"] == "n030_high"]
    assert t["oracle"]["mean"] == sum(expected) / len(expected) and t["oracle"]["n"] == 3
    assert list(t)[0] == "flightrescue"  # a fixed, readable order


def test_markdown_table_and_empty_input():
    md = plots.to_markdown([{"method": "a", "mean": 1.234567}, {"method": "b", "mean": 2.0}], ["method", "mean"])
    assert md.splitlines()[0] == "| method | mean |" and "| a | 1.23 |" in md
    assert plots.to_markdown([]) == "" and plots.summary_table([]) == []


def test_make_report_writes_tables_and_real_images(tmp_path):
    files = plots.make_report(_rows(), tmp_path)
    names = {f.name for f in files}
    assert {"results.md", "recovered_pct_n030_high.csv", "recovered_pct_by_scenario.png"} <= names
    assert any(n.startswith("flightrescue_vs_methods_") for n in names)
    for f in files:
        assert f.stat().st_size > 0
        if f.suffix == ".png":
            assert f.read_bytes()[:8] == PNG
    text = (tmp_path / "results.md").read_text()
    assert "oracle" in text and "p_value_holm" in text and "n030_high" in text


def test_make_report_with_no_rows_writes_nothing(tmp_path):
    assert plots.make_report([], tmp_path / "x") == []


def test_report_command(monkeypatch, capsys, tmp_path):
    from flightrescue.db import get_db

    runner.run_matrix([0, 1], [runner.Scenario("base", 30)], db=get_db())
    monkeypatch.setattr(sys, "argv", ["main.py", "report", "--out", str(tmp_path / "rep")])
    cli.main()
    assert (tmp_path / "rep" / "results.md").exists()
    assert "results.md" in capsys.readouterr().out
