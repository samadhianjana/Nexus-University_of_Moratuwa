import os
import sys
import tempfile
from pathlib import Path

# Tests never touch the real results database, traces or benchmark.json.
_tmp = Path(tempfile.mkdtemp(prefix="flightrescue-test-"))
os.environ["FLIGHTRESCUE_DB"] = str(_tmp / "test.db")
os.environ["FLIGHTRESCUE_RUNS_DIR"] = str(_tmp / "runs")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
