// Thin client for the FastAPI backend.

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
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
  benchmark: (seeds = 5, passengers = 90) => request(`/api/benchmark?seeds=${seeds}&passengers=${passengers}`),

  // Server-Sent Events stream of protocol messages. Returns a function that closes the stream.
  streamEvents(runId, onEvent, onEnd) {
    const es = new EventSource(`/api/runs/${runId}/events`);
    es.onmessage = (e) => onEvent(JSON.parse(e.data));
    es.addEventListener("end", () => {
      es.close();
      onEnd?.();
    });
    es.onerror = () => es.close();
    return () => es.close();
  },
};
