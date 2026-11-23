"""Central configuration: objective weights, protocol timings and paths."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
RUNS_DIR = PROJECT_ROOT / "runs"


@dataclass
class ObjectiveWeights:
    """Weights for J(R) = l1*N_stranded + l2*sum(Delay) + l3*Cost + l4*Fairness + l5*GroupSplit + l6*ConnRisk.

    The stranded-passenger term carries the largest weight so that cost
    minimisation cannot lead the system to abandon expensive travellers.
    """

    stranded: float = 1000.0
    delay: float = 1.0
    cost: float = 0.05
    fairness: float = 50.0
    group_split: float = 300.0
    connection_risk: float = 100.0

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


PRESET_WEIGHTS: dict[str, ObjectiveWeights] = {
    "passenger_first": ObjectiveWeights(),
    "cost_control": ObjectiveWeights(cost=0.5, delay=0.5),
    "resilience": ObjectiveWeights(connection_risk=400.0),
}


@dataclass
class ProtocolConfig:
    hold_ttl_seconds: float = 45.0
    max_rounds: int = 5
    message_delay_seconds: float = 0.0  # >0 simulates delayed messages
    human_approval_cost_threshold: float = 2000.0


@dataclass
class Settings:
    weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    protocol: ProtocolConfig = field(default_factory=ProtocolConfig)
    host: str = os.getenv("FLIGHTRESCUE_HOST", "127.0.0.1")
    port: int = int(os.getenv("FLIGHTRESCUE_PORT", "8000"))
    # Relative paths are resolved against project/. ":memory:" gives a throwaway database.
    db_path: str = os.getenv("FLIGHTRESCUE_DB", "runs/flightrescue.db")

    def __post_init__(self) -> None:
        if self.db_path != ":memory:" and not Path(self.db_path).is_absolute():
            self.db_path = str(PROJECT_ROOT / self.db_path)
    # Optional: only used for policy interpretation and explanations, never for feasibility.
    llm_api_key: str | None = os.getenv("LLM_API_KEY") or None


settings = Settings()
