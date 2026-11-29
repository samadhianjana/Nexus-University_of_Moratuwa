// Thin client for the FastAPI backend.

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

// The backend explains refusals in {"detail": "..."}; show that rather than the raw body.
async function errorMessage(res) {
  const text = await res.text();
  try {
    const detail = JSON.parse(text).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.join(".")}: ${d.msg}`).join("; ");
  } catch {
    /* not JSON */
  }
  return `${res.status} ${text}`;
}

export const api = {
  health: () => request("/api/health"),
  weightPresets: () => request("/api/weights/presets"),
  startRun: (body) => request("/api/runs", { method: "POST", body: JSON.stringify(body) }),
  getRun: (runId) => request(`/api/runs/${runId}`),
  approvals: (runId) => request(`/api/runs/${runId}/approvals`),
  decide: (runId, approvalId, approve, note = "") =>
    request(`/api/runs/${runId}/approvals/${approvalId}`, {
      method: "POST",
      body: JSON.stringify({ approve, note }),
    }),
  modify: (runId, approvalId, flightIds, note = "") =>
    request(`/api/runs/${runId}/approvals/${approvalId}/modify`, {
      method: "POST",
      body: JSON.stringify({ flight_ids: flightIds, note }),
    }),
  benchmark: (seeds = 5, passengers = 90) => request(`/api/benchmark?seeds=${seeds}&passengers=${passengers}`),
  latestBenchmark: () => request("/api/benchmark/latest"),
  listRuns: (limit = 50) => request(`/api/runs?limit=${limit}`),
  deleteRun: (runId) => request(`/api/runs/${runId}`, { method: "DELETE" }),
  traceUrl: (runId) => `/api/runs/${runId}/trace`,
  // The stored message log of a run (JSON Lines), parsed into events.
  async trace(runId) {
    const res = await fetch(`/api/runs/${runId}/trace`);
    if (!res.ok) throw new Error(await errorMessage(res));
    return (await res.text()).split("\n").filter(Boolean).map((l) => JSON.parse(l));
  },

  // Server-Sent Events stream of protocol messages. Returns a function that closes the stream.
  // `onEnd` runs once, when the run ends or the stream breaks (e.g. the backend restarted), so the
  // caller can always fetch the final result.
  streamEvents(runId, onEvent, onEnd) {
    const es = new EventSource(`/api/runs/${runId}/events`);
    let ended = false;
    const end = () => {
      es.close();
      if (!ended) {
        ended = true;
        onEnd?.();
      }
    };
    es.onmessage = (e) => onEvent(JSON.parse(e.data));
    es.addEventListener("end", end);
    es.onerror = end;
    return () => {
      ended = true; // closed on purpose: no final fetch
      es.close();
    };
  },
};
