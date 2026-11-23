import os
import sys
import tempfile
from pathlib import Path

# Tests never touch the real results database.
os.environ["FLIGHTRESCUE_DB"] = str(Path(tempfile.mkdtemp(prefix="flightrescue-test-")) / "test.db")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
