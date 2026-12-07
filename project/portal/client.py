"""HTTP client for the FlightRescue exchange's passenger self-service API."""

from __future__ import annotations

from typing import Any

import httpx


class ExchangeError(Exception):
    """The exchange refused a request (status code and its reason)."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class FlightRescueClient:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            r = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ExchangeError(503, f"the FlightRescue exchange is not reachable ({exc.__class__.__name__})") from exc
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ExchangeError(r.status_code, str(detail))
        return r.json()

    # --- runs (demo control)
    def health(self) -> dict:
        return self._call("GET", "/api/health")

    def start_run(self, options: dict) -> str:
        return self._call("POST", "/api/runs", json=options)["run_id"]

    def run(self, run_id: str) -> dict:
        return self._call("GET", f"/api/runs/{run_id}")

    def bookings(self, run_id: str) -> list[dict]:
        return self._call("GET", f"/api/runs/{run_id}/passengers")

    # --- one booking
    def booking(self, run_id: str, pnr: str) -> dict:
        return self._call("GET", f"/api/runs/{run_id}/passengers/{pnr}")

    def set_preferences(self, run_id: str, pnr: str, prefs: dict) -> dict:
        return self._call("POST", f"/api/runs/{run_id}/passengers/{pnr}/preferences", json=prefs)

    def options(self, run_id: str, pnr: str, limit: int = 3) -> list[dict]:
        return self._call("GET", f"/api/runs/{run_id}/passengers/{pnr}/options", params={"limit": limit})["options"]

    def choose(self, run_id: str, pnr: str, flight_ids: list[str], actor: str) -> dict:
        return self._call("POST", f"/api/runs/{run_id}/passengers/{pnr}/choose", json={"flight_ids": flight_ids, "actor": actor})

    def refund(self, run_id: str, pnr: str) -> dict:
        return self._call("POST", f"/api/runs/{run_id}/passengers/{pnr}/refund")
