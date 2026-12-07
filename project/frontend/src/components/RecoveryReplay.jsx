import { useEffect, useMemo, useRef, useState } from "react";
import Icon from "./Icon.jsx";
import {
  KINDS,
  OUTCOME_TEXT,
  PAX_STATUS,
  SELF_SERVICE,
  arrowLabel,
  beatsOf,
  cast,
  clock,
  kindOf,
  legsOf,
  mins,
  narrate,
  noteOf,
  roundName,
  roundsOf,
  skeleton,
  stageOf,
  stateAt,
  stepInfo,
  stepOf,
} from "../lib/replay.js";

// Recovery replay: the run's protocol messages as a sequence diagram, one row per protocol step. Agents are the
// columns; each message travels along its step's arrow and the arrow counts what has passed this round. Below,
// the cabin of the cancelled flight shows where every passenger stands.

const W = 760;
const LEFT = 150; // step labels
const HEAD = 62; // agent headers
const ROW_GAP = 6;
const SETTLE_CAPTION = 24;
const BEATS_PER_SECOND = 6;
const STEP_PAUSE_BEATS = 1.5;
const SPEEDS = [0.5, 1, 2, 4, 8];
const FLASH_MS = 450;

const COLUMN_INFO = {
  ops: ["Flight ops", "status feed"],
  pax: ["Passengers", "one agent per group"],
  hub: ["Exchange", "coordinator"],
  verifier: ["Verifier", "rule checks"],
  human: ["Controller", "human"],
};

const keyOf = (step, from, to) => `${step}|${from}|${to}`;

export default function RecoveryReplay({ events }) {
  const [pos, setPos] = useState(0); // messages applied so far
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const [stepPause, setStepPause] = useState(true);
  const [pausedAt, setPausedAt] = useState(null); // index of the first message of the next step, while paused there
  const [focus, setFocus] = useState(null); // an agent column
  const [follow, setFollow] = useState(""); // a passenger group
  const [, setFrame] = useState(0);

  const rootRef = useRef(null);
  const clockRef = useRef(0);
  const posRef = useRef(0);
  const resumeRef = useRef(-1);
  const particlesRef = useRef([]);
  const flashRef = useRef(new Map());
  const lastTsRef = useRef(null);

  const people = useMemo(() => cast(events), [events]);
  const rounds = useMemo(() => roundsOf(events), [events]);
  const steps = useMemo(() => events.map(stepOf), [events]);

  // The first message of each step (steps 5 to 7 count as one), where the replay can pause.
  const boundary = useMemo(
    () =>
      events.map((_, i) => {
        if (i === 0 || steps[i - 1] === 0) return false;
        return rounds[i] !== rounds[i - 1] || stageOf(steps[i]) !== stageOf(steps[i - 1]);
      }),
    [events, rounds, steps]
  );
  const starts = useMemo(() => {
    let t = 0;
    return events.map((e, i) => {
      if (boundary[i]) t += STEP_PAUSE_BEATS;
      const s = t;
      t += beatsOf(e);
      return s;
    });
  }, [events, boundary]);

  // Columns and rows. The arrows of a row are the same in every round, so the diagram does not jump around.
  const columns = useMemo(() => {
    const ids = ["ops", "pax", "hub", ...people.airlines.map((c) => `airline:${c}`), "verifier", "human"];
    const x0 = LEFT + 40;
    const x1 = W - 42;
    const gap = (x1 - x0) / (ids.length - 1);
    return { ids, gap, x: new Map(ids.map((id, i) => [id, x0 + i * gap])) };
  }, [people.airlines]);

  const airlineIds = useMemo(() => people.airlines.map((c) => `airline:${c}`), [people.airlines]);
  const expand = (to) => (to === "airlines" ? airlineIds : [to]);

  const rows = useMemo(() => {
    const sk = skeleton(people.airlines);
    const arrows = {};
    for (let s = 1; s <= 7; s++) arrows[s] = (sk[s] || []).map(([f, t]) => keyOf(s, f, t));
    for (const e of events)
      for (const leg of legsOf(e))
        for (const to of expand(leg.to)) {
          const k = keyOf(leg.step, leg.from, to);
          if (leg.step >= 1 && leg.step <= 7 && columns.x.has(leg.from) && columns.x.has(to) && !arrows[leg.step].includes(k)) arrows[leg.step].push(k);
        }
    const out = [];
    const arrowY = new Map();
    let y = HEAD + 14;
    let settleTop = 0;
    for (let s = 1; s <= 7; s++) {
      if (s === 5) {
        settleTop = y;
        y += SETTLE_CAPTION;
      }
      const n = Math.max(1, arrows[s].length);
      const h = Math.max(50, 22 + 24 * n);
      arrows[s].forEach((k, j) => arrowY.set(k, y + 30 + 24 * j));
      out.push({ step: s, top: y, h, arrows: arrows[s] });
      y += h + ROW_GAP;
    }
    return { list: out, arrowY, settleTop, settleBottom: y + 2, height: y + 14 };
  }, [events, people.airlines, columns]); // eslint-disable-line react-hooks/exhaustive-deps

  const st = useMemo(() => stateAt(events, pos), [events, pos]);
  const last = pos > 0 ? events[pos - 1] : null;
  const round = pos > 0 ? rounds[pos - 1] : 1;
  // After the run, passengers may act through the portal: that phase plays like a round of its own.
  const selfService = round === SELF_SERVICE;
  const finished = !!st.finished && !selfService;
  const curStage = last ? stageOf(steps[pos - 1]) : 0;
  const roundList = useMemo(() => [...new Set(rounds)], [rounds]);

  // What has travelled along each arrow so far in the current round.
  const tallies = useMemo(() => {
    const m = new Map();
    for (let i = 0; i < pos; i++) {
      if (rounds[i] !== round) continue;
      const e = events[i];
      for (const leg of legsOf(e))
        for (const to of expand(leg.to)) {
          const k = keyOf(leg.step, leg.from, to);
          if (!m.has(k)) m.set(k, { n: 0, types: {}, seats: 0, ok: 0, bad: 0, notes: [], kind: leg.kind });
          const t = m.get(k);
          t.n += 1;
          t.types[e.type] = (t.types[e.type] || 0) + 1;
          t.seats += e.payload?.seats ?? 0;
          if (e.type === "CONSTRAINT_CHECK" && leg.from === "verifier") e.payload?.ok ? (t.ok += 1) : (t.bad += 1);
          const note = noteOf(e);
          if (note && !t.notes.includes(note)) t.notes.push(note);
          if (leg.kind === "commit" || leg.kind === "disruption") t.kind = leg.kind;
        }
    }
    return m;
  }, [events, pos, round, airlineIds]); // eslint-disable-line react-hooks/exhaustive-deps

  // The animation loop reads the latest values through refs.
  const live = useRef({});
  live.current = { events, starts, boundary, rows, columns, airlineIds, speed, stepPause, playing };

  const spawn = (e, now) => {
    const { rows: rs, columns: cs, airlineIds: aids, speed: sp } = live.current;
    const dur = Math.max(260, 750 / Math.sqrt(sp));
    for (const leg of legsOf(e)) {
      for (const to of leg.to === "airlines" ? aids : [leg.to]) {
        const k = keyOf(leg.step, leg.from, to);
        const y = rs.arrowY.get(k);
        const x1 = cs.x.get(leg.from);
        const x2 = cs.x.get(to);
        if (y == null || x1 == null || x2 == null) continue;
        particlesRef.current.push({
          k,
          x1,
          x2,
          y,
          color: KINDS[leg.kind].color,
          born: now + (leg.delay || 0) * dur,
          dur: leg.fast ? dur * 0.7 : dur,
          from: leg.from,
          to,
          pnr: e.payload?.pnr ?? null,
        });
      }
    }
  };

  const jumpTo = (p) => {
    const { events: evs, starts: ss } = live.current;
    const q = Math.max(0, Math.min(evs.length, p));
    posRef.current = q;
    clockRef.current = q < ss.length ? ss[q] - 0.001 : q > 0 ? ss[q - 1] + 0.001 : 0;
    resumeRef.current = q;
    particlesRef.current = [];
    setPausedAt(null);
    setPos(q);
  };

  // A new run, or a stored run opened from History, restarts the replay.
  const runKey = events.length ? `${events[0].run_id}:${events[0].seq}` : "";
  useEffect(() => {
    jumpTo(0);
    setFocus(null);
    setFollow("");
    setPlaying(true);
  }, [runKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let raf;
    const loop = (now) => {
      const dt = Math.min(0.1, (now - (lastTsRef.current ?? now)) / 1000);
      lastTsRef.current = now;
      const L = live.current;
      if (L.playing) {
        const evs = L.events;
        const ss = L.starts;
        const end = ss.length ? ss[ss.length - 1] + beatsOf(evs[evs.length - 1]) : 0;
        clockRef.current = Math.min(end, clockRef.current + dt * BEATS_PER_SECOND * L.speed);
        let p = posRef.current;
        while (p < evs.length && ss[p] <= clockRef.current) {
          if (L.stepPause && L.boundary[p] && resumeRef.current !== p) {
            clockRef.current = ss[p] - 0.001;
            resumeRef.current = p;
            setPlaying(false);
            setPausedAt(p);
            break;
          }
          spawn(evs[p++], now);
        }
        if (p !== posRef.current) {
          posRef.current = p;
          setPos(p);
        }
      }
      const keep = [];
      for (const q of particlesRef.current) {
        if (now - q.born >= q.dur) flashRef.current.set(q.k, now);
        else keep.push(q);
      }
      particlesRef.current = keep;
      let flashing = false;
      for (const t of flashRef.current.values()) if (now - t < FLASH_MS) flashing = true;
      if (L.playing || keep.length || flashing) setFrame((f) => (f + 1) % 1e6);
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Controls
  const stepStarts = useMemo(() => [0, ...boundary.flatMap((b, i) => (b ? [i] : []))], [boundary]);
  const play = () => {
    if (pos >= events.length) jumpTo(0);
    else if (pausedAt != null) resumeRef.current = pausedAt;
    setPausedAt(null);
    setPlaying(true);
  };
  const pause = () => setPlaying(false);
  const stopAt = (p) => {
    jumpTo(p);
    setPlaying(false);
    if (p < events.length) setPausedAt(p);
  };
  const nextStep = () => stopAt(stepStarts.find((b) => b > pos) ?? events.length);
  const prevStep = () => {
    const before = stepStarts.filter((b) => b < pos);
    stopAt(before.length ? before[before.length - 1] : 0);
  };
  const stepMessage = (d) => {
    setPlaying(false);
    setPausedAt(null);
    if (d > 0 && pos < events.length) {
      const e = events[pos];
      jumpTo(pos + 1);
      spawn(e, performance.now());
    } else if (d < 0) jumpTo(pos - 1);
  };
  const goRound = (r) => {
    const i = rounds.findIndex((x) => x === r);
    if (i >= 0) {
      jumpTo(i);
      resumeRef.current = i;
      setPlaying(true);
    }
  };
  const goOutcome = () => {
    const i = events.findIndex((e) => e.type === "RUN_FINISHED");
    if (i >= 0) {
      jumpTo(i);
      setPlaying(true);
    }
  };
  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen?.();
    else rootRef.current?.requestFullscreen?.();
  };
  const onFollow = (v) => {
    setFollow(v);
    const pnr = v.trim().toUpperCase();
    if (people.pnrs.has(pnr)) {
      setFollow(pnr);
      setFocus(null);
    }
  };
  const followPnr = people.pnrs.has(follow) ? follow : null;

  // Drawing
  const now = performance.now();
  const flashOf = (k) => {
    const t = flashRef.current.get(k);
    return t ? Math.max(0, 1 - (now - t) / FLASH_MS) : 0;
  };
  const touches = (from, to) => !focus || from === focus || to === focus;
  const nextStepNo = pausedAt != null ? steps[pausedAt] : null;
  const shownStep = pausedAt != null && nextStepNo >= 1 && nextStepNo <= 7 ? null : last ? steps[pos - 1] : 0;
  const settling = curStage === 5 && !finished && last?.payload?.pnr;
  // While paused between steps, the row about to play is marked "up" (only when it is in the round on screen).
  const upNext = pausedAt != null && rounds[pausedAt] === round ? stageOf(steps[pausedAt]) : null;
  const stepState = (s) => {
    if (finished || curStage > stageOf(s)) return "done";
    if (curStage === stageOf(s)) return pausedAt != null ? "done" : "now";
    if (upNext === stageOf(s)) return "up";
    return "next";
  };

  return (
    <section className="card rr" ref={rootRef} aria-labelledby="rr-title">
      <div className="card-head">
        <div className="title">
          <Icon name="radar" />
          <h2 id="rr-title">Recovery replay</h2>
          <span className="chip">
            #{last?.seq ?? 0} of {events.length ? events[events.length - 1].seq : 0}
          </span>
        </div>
        <div className="rr-tabs" role="group" aria-label="Jump to a round">
          {roundList
            .filter((r) => r !== SELF_SERVICE)
            .map((r) => (
              <button key={r} className={!finished && round === r ? "on" : ""} onClick={() => goRound(r)}>
                {roundName(r)}
              </button>
            ))}
          {events.some((e) => e.type === "RUN_FINISHED") && (
            <button className={finished ? "on" : ""} onClick={goOutcome}>
              Outcome
            </button>
          )}
          {roundList.includes(SELF_SERVICE) && (
            <button className={selfService ? "on" : ""} onClick={() => goRound(SELF_SERVICE)} title="Passengers acting through the airline's portal or chatbot after recovery">
              {roundName(SELF_SERVICE)}
            </button>
          )}
          <button className="rr-icon" onClick={toggleFullscreen} aria-label="Full screen" title="Full screen">
            <Icon name="maximize" size={16} />
          </button>
        </div>
      </div>

      <div className="rr-body">
        <div className="rr-main">
          <svg viewBox={`0 0 ${W} ${rows.height}`} className="rr-seq" role="img" aria-label={last ? narrate(last) : "Waiting for a run"}>
            {/* steps 5 to 7 run group by group */}
            <rect x="3" y={rows.settleTop} width={W - 6} height={rows.settleBottom - rows.settleTop} rx="10" className="rr-settle" />
            <text x="14" y={rows.settleTop + 16} className="rr-settle-cap">
              ↻ Steps 5 to 7 repeat for one group at a time
            </text>
            {settling && (
              <text x={W - 14} y={rows.settleTop + 16} textAnchor="end" className="rr-settle-now">
                now settling {last.payload.pnr}
              </text>
            )}

            {/* step rows */}
            {rows.list.map((row) => {
              const state = stepState(row.step);
              const title = stepInfo(row.step, round).title;
              return (
                <g key={row.step}>
                  <rect x="8" y={row.top} width={W - 16} height={row.h} rx="8" className={`rr-row ${state}`} />
                  <g transform={`translate(26 ${row.top + 22})`}>
                    <circle r="11" className={`rr-num ${state}`} />
                    <text y="4" textAnchor="middle" className={`rr-num-t ${state}`}>
                      {state === "done" ? "✓" : row.step}
                    </text>
                  </g>
                  <text x="44" y={row.top + 26} className={`rr-step ${state}`}>
                    {title}
                  </text>
                </g>
              );
            })}

            {/* agents and lifelines */}
            {columns.ids.map((id) => {
              const x = columns.x.get(id);
              const code = id.startsWith("airline:") ? id.slice(8) : null;
              const narrow = columns.gap < 82;
              const [name, sub] = code ? [narrow ? code : `Airline ${code}`, st.airlines.get(code)?.failed ? "not answering" : "agent"] : COLUMN_INFO[id];
              const bw = Math.min(100, columns.gap - 8);
              const on = focus === id;
              const failed = code && st.airlines.get(code)?.failed;
              return (
                <g key={id}>
                  <line x1={x} x2={x} y1={HEAD - 4} y2={rows.height - 6} className={`rr-life ${id === "hub" ? "hub" : ""}`} />
                  <g
                    className="rr-actor"
                    role="button"
                    tabIndex="0"
                    aria-pressed={on}
                    aria-label={`Focus on ${name}`}
                    onClick={() => setFocus(on ? null : id)}
                    onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), setFocus(on ? null : id))}
                  >
                    <rect x={x - bw / 2} y="8" width={bw} height="46" rx="8" className={`rr-actor-box ${on ? "on" : ""} ${id === "hub" ? "hub" : ""} ${failed ? "failed" : ""}`} />
                    <text x={x} y="28" textAnchor="middle" className="rr-actor-name">
                      {name}
                    </text>
                    <text x={x} y="43" textAnchor="middle" className="rr-actor-sub">
                      {id === "pax" && people.pnrs.size ? `${people.pnrs.size} groups` : narrow ? "" : sub}
                    </text>
                  </g>
                </g>
              );
            })}

            {/* arrows */}
            {rows.list.map((row) => {
              const usedKeys = row.arrows.filter((k) => tallies.get(k)?.n);
              return row.arrows.map((k) => {
                const [, from, to] = k.split("|");
                const y = rows.arrowY.get(k);
                const a = columns.x.get(from);
                const b = columns.x.get(to);
                const t = tallies.get(k);
                const used = !!t?.n;
                const dir = Math.sign(b - a);
                const color = used ? KINDS[t.kind].color : "#cbd5e1";
                const f = flashOf(k);
                // One "nothing" note per empty finished row, and the call for capacity labelled once, not per airline.
                const label = used
                  ? row.step === 2 && k !== usedKeys[0] && !t.types.DEMAND_REPORT
                    ? ""
                    : `${(row.step !== 2 || t.types.DEMAND_REPORT) && (from.startsWith("airline:") || to.startsWith("airline:")) ? `${(from.startsWith("airline:") ? from : to).slice(8)}: ` : ""}${arrowLabel(row.step, from, to, t)}`
                  : !usedKeys.length && k === row.arrows[0] && stepState(row.step) === "done"
                    ? "nothing this round"
                    : "";
                return (
                  <g key={k} opacity={touches(from, to) ? 1 : 0.18}>
                    <line
                      x1={a + dir * 4}
                      x2={b - dir * 9}
                      y1={y}
                      y2={y}
                      stroke={color}
                      strokeWidth={used ? 1.8 + f * 2 : 1.2}
                      strokeDasharray={used ? undefined : "4 4"}
                    />
                    <path d={`M${b - dir * 2},${y} L${b - dir * 11},${y - 4.5} L${b - dir * 11},${y + 4.5} Z`} fill={color} />
                    {label && (
                      <text x={(a + b) / 2} y={y - 6} textAnchor="middle" className={`rr-arrow-t ${used ? "" : "muted"}`}>
                        {label}
                      </text>
                    )}
                  </g>
                );
              });
            })}

            {/* messages in flight */}
            {particlesRef.current.map((q, i) => {
              const t = (now - q.born) / q.dur;
              if (t < 0) return null;
              const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
              const x = q.x1 + (q.x2 - q.x1) * e;
              const dir = Math.sign(q.x2 - q.x1);
              const dimmed = !touches(q.from, q.to) || (followPnr && q.pnr !== followPnr);
              return (
                <g key={i} opacity={dimmed ? 0.15 : 1}>
                  <line x1={x - dir * Math.min(26, Math.abs(x - q.x1))} x2={x} y1={q.y} y2={q.y} stroke={q.color} strokeWidth="4" strokeLinecap="round" opacity="0.3" />
                  <circle cx={x} cy={q.y} r="5" fill={q.color} stroke="#fff" strokeWidth="1.5" />
                </g>
              );
            })}
          </svg>

          {finished && (
            <div className="rr-outcome">
              <b>Outcome: {st.finished.recovered_pct}% recovered</b>
              <span className="chip good">{st.finished.passengers_rebooked} rebooked</span>
              <span className="chip human">{st.finished.passengers_pending_approval} with controller</span>
              <span className="chip">{st.finished.passengers_refund} refund</span>
              <span className="chip bad">{st.finished.passengers_stranded} stranded</span>
              <span className="muted">mean delay {mins(Math.round(st.finished.mean_delay_minutes ?? 0))}</span>
            </div>
          )}

          <Cabin people={people} st={st} follow={followPnr} onFollow={(p) => setFollow(followPnr === p ? "" : p)} />
        </div>

        <aside className="rr-side">
          <StepCard round={round} step={shownStep} nextStep={nextStepNo} nextRound={pausedAt != null ? rounds[pausedAt] : null} finished={finished} lastStep={last ? steps[pos - 1] : 0} />

          <div className="rr-latest">
            <div className="rr-eyebrow">Latest message</div>
            <p style={{ borderColor: last ? KINDS[kindOf(last)].color : "var(--border)" }}>{last ? narrate(last) : "The replay starts as soon as a run begins."}</p>
          </div>

          <div className="rr-follow">
            <label className="rr-eyebrow" htmlFor="rr-follow-input">
              Follow one passenger group
            </label>
            <input
              id="rr-follow-input"
              type="search"
              list="rr-pnrs"
              placeholder="e.g. PNR0035, or click a seat"
              value={follow}
              onChange={(e) => onFollow(e.target.value)}
            />
            <datalist id="rr-pnrs">
              {[...people.pnrs.keys()].map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
            <Details follow={followPnr} focus={focus} st={st} events={events} pos={pos} onJump={(i) => stopAt(i)} />
          </div>
        </aside>
      </div>

      <div className="rr-controls">
        <button className="rr-icon" onClick={prevStep} aria-label="Previous step" title="Previous step">
          <Icon name="skipBack" size={16} />
        </button>
        <button className="rr-icon" onClick={() => stepMessage(-1)} aria-label="Previous message" title="Previous message">
          <Icon name="back" size={16} />
        </button>
        <button className="rr-play" onClick={playing ? pause : play} aria-label={playing ? "Pause" : "Play"}>
          <Icon name={playing ? "pause" : "play"} size={18} />
        </button>
        <button className="rr-icon" onClick={() => stepMessage(1)} aria-label="Next message" title="Next message">
          <Icon name="chevron" size={16} />
        </button>
        <button className="rr-icon" onClick={nextStep} aria-label="Next step" title="Next step">
          <Icon name="skipForward" size={16} />
        </button>
        <input className="rr-scrub" type="range" min="0" max={events.length} value={pos} onChange={(e) => jumpTo(Number(e.target.value))} aria-label="Replay position" />
        <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} aria-label="Replay speed">
          {SPEEDS.map((s) => (
            <option key={s} value={s}>
              {s}×
            </option>
          ))}
        </select>
        <label className="rr-check">
          <input type="checkbox" checked={stepPause} onChange={(e) => setStepPause(e.target.checked)} />
          Pause after each step
        </label>
      </div>
    </section>
  );
}

function StepCard({ round, step, nextStep, nextRound, finished, lastStep }) {
  if (finished || lastStep === 8) {
    return (
      <div className="rr-stepcard">
        <div className="rr-eyebrow">Outcome</div>
        <h3>Recovery finished</h3>
        <p>{OUTCOME_TEXT}</p>
      </div>
    );
  }
  if (nextStep != null && nextStep >= 1 && nextStep <= 7) {
    const info = stepInfo(nextStep, nextRound);
    return (
      <div className="rr-stepcard paused">
        <div className="rr-eyebrow">
          Paused · next: {nextRound !== round ? `${roundName(nextRound).toLowerCase()}, ` : ""}step {nextStep} of 7
        </div>
        <h3>{info.title}</h3>
        <p>{info.text}</p>
        <div className="rr-hint">Press play to watch this step.</div>
      </div>
    );
  }
  if (!step) {
    return (
      <div className="rr-stepcard">
        <div className="rr-eyebrow">Ready</div>
        <h3>Waiting for a cancellation</h3>
        <p>Cancel a flight on the left. Each protocol step then plays here, one row at a time, and pauses between steps.</p>
      </div>
    );
  }
  const info = stepInfo(step, round);
  return (
    <div className="rr-stepcard">
      <div className="rr-eyebrow">
        {roundName(round)} · step {step} of 7
      </div>
      <h3>{info.title}</h3>
      <p>{info.text}</p>
    </div>
  );
}

// The cancelled flight's cabin: one seat per passenger, coloured by where that passenger's group stands now.
function Cabin({ people, st, follow, onFollow }) {
  const seats = useMemo(() => {
    const groups = [...people.pnrs.entries()];
    const total = people.started?.passengers_total ?? people.started?.passengers ?? 0;
    const known = groups.reduce((a, [, s]) => a + (s ?? 0), 0);
    const unknown = groups.filter(([, s]) => s == null).length;
    // Groups whose size no message gave share the passengers left, exactly (the first ones take the remainder).
    const rest = Math.max(0, total - known);
    const base = unknown ? Math.floor(rest / unknown) : 0;
    let extra = unknown ? rest % unknown : 0;
    const out = [];
    for (const [pnr, size] of groups) {
      let n = size;
      if (n == null) {
        n = Math.max(1, base + (extra > 0 ? 1 : 0));
        extra -= 1;
      }
      for (let k = 0; k < n; k++) out.push(pnr);
    }
    return out;
  }, [people]);
  if (!seats.length) return null;

  const rowsN = Math.ceil(seats.length / 6);
  const s = Math.max(7, Math.min(22, (W - 120) / rowsN - 3));
  const pitch = s + 3;
  const aisle = s * 0.9;
  const x0 = 64;
  const y0 = 22;
  const bodyH = 6 * pitch + aisle + 16;
  const bodyW = rowsN * pitch + 76;
  const counts = {};
  for (const pnr of new Set(seats)) {
    const g = st.pax.get(pnr);
    const status = g?.status ?? "waiting";
    counts[status] = (counts[status] || 0) + seats.filter((p) => p === pnr).length;
  }
  // One cancelled flight: its cabin. Several (hub-wide or weather): the passengers of all of them.
  const many = st.cancelled.length > 1;
  const title = many ? `Passengers of ${st.cancelled.length} cancelled flights` : `Cabin of ${st.disruption?.flight_id ?? "the cancelled flight"}`;
  const firstDep = many ? Math.min(...st.cancelled.map((d) => d.dep ?? 0)) : st.disruption?.dep ?? 0;

  return (
    <div className="rr-cabin">
      <div className="rr-cabin-head">
        <b>{title}</b>
        <span className="muted">
          {seats.length} passengers · each seat is one passenger, coloured by where their group stands now
          {st.disruption ? ` · ${many ? "the first was" : "was"} due out at ${clock(firstDep)}` : ""}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${bodyH + y0 + 6}`} role="img" aria-label={title}>
        <rect x={x0 - 40} y={y0 - 8} width={bodyW} height={bodyH} rx={bodyH / 2} className="rr-fuselage" />
        {seats.map((pnr, i) => {
          const r = Math.floor(i / 6);
          const c = i % 6;
          const g = st.pax.get(pnr);
          const status = g?.status ?? "waiting";
          const x = x0 + r * pitch;
          const y = y0 + c * pitch + (c >= 3 ? aisle : 0);
          const on = follow === pnr;
          return (
            <rect
              key={i}
              x={x}
              y={y}
              width={s}
              height={s}
              rx="2.5"
              fill={status === "refund" ? "#fff" : PAX_STATUS[status].color}
              stroke={on ? "#0a2540" : status === "refund" ? PAX_STATUS.refund.color : "none"}
              strokeWidth={on ? 2 : 1.2}
              opacity={follow && !on ? 0.35 : 1}
              className="rr-seat"
              onClick={() => onFollow(pnr)}
            >
              <title>{`${pnr} · ${g?.size ?? "?"} passengers · ${PAX_STATUS[status].label}${g?.flights?.length ? ` · ${g.flights.join(" → ")}` : ""}${g?.delay ? ` · ${mins(g.delay)} late` : ""}`}</title>
            </rect>
          );
        })}
      </svg>
      <div className="rr-legend">
        {Object.entries(PAX_STATUS)
          .filter(([k]) => counts[k] || ["waiting", "committed", "escalated", "stranded"].includes(k))
          .map(([k, v]) => (
            <span key={k}>
              <i style={{ background: k === "refund" ? "#fff" : v.color, borderColor: v.color }} />
              {v.label} <b>{counts[k] || 0}</b>
            </span>
          ))}
      </div>
    </div>
  );
}

// The side panel's detail for the followed group or the focused agent.
function Details({ follow, focus, st, events, pos, onJump }) {
  if (follow) {
    const g = st.pax.get(follow);
    const story = [];
    for (let i = 0; i < pos; i++) if (events[i].payload?.pnr === follow) story.push(i);
    return (
      <>
        <div className="rr-detail-head">
          <b>{follow}</b>
          <span>
            {g ? `${g.size} passengers · ${PAX_STATUS[g.status].label}` : "no messages yet"}
            {g?.flights?.length ? ` · ${g.flights.join(" → ")} (${g.flights.length > 1 ? "1 stop" : "direct"})` : ""}
          </span>
        </div>
        <Story items={story.slice(-14)} events={events} onJump={onJump} />
      </>
    );
  }
  if (focus?.startsWith("airline:")) {
    const code = focus.slice(8);
    const a = st.airlines.get(code);
    const flights = a ? [...a.flights.entries()].sort() : [];
    return (
      <>
        <div className="rr-detail-head">
          <b>Airline {code}</b>
          <span>{a ? `${a.offers} offers · ${a.seatsBooked} of ${a.seatsOffered} offered seats booked` : "no offers yet"}</span>
        </div>
        <ul className="rr-flights">
          {flights.map(([fid, f]) => (
            <li key={fid}>
              <span className="mono">{fid}</span>
              <span className="rr-meter" title={`${f.booked} booked, ${f.held} held, ${f.offered} offered`}>
                <i style={{ width: `${f.offered ? Math.min(100, (100 * f.booked) / f.offered) : 0}%` }} />
                <i className="held" style={{ width: `${f.offered ? Math.min(100, (100 * f.held) / f.offered) : 0}%` }} />
              </span>
              <span className="mono">
                {f.booked}/{f.offered}
              </span>
              <span className="mono muted">{f.price != null ? `$${Math.round(f.price)}` : ""}</span>
            </li>
          ))}
        </ul>
        <p className="rr-hint">Green: booked. Yellow: held while checked or waiting for the controller.</p>
      </>
    );
  }
  if (focus && focus !== "pax" && focus !== "hub") {
    const wanted = {
      verifier: (e) => e.type === "CONSTRAINT_CHECK" && !e.payload?.ok,
      human: (e) => ["ESCALATION", "HUMAN_DECISION", "PLAN_MODIFIED"].includes(e.type) && !String(e.payload?.by ?? "").startsWith("passenger"),
      ops: (e) => stepOf(e) === 1 && e.type !== "PASSENGER_REQUEST",
    }[focus];
    const items = [];
    for (let i = 0; i < pos; i++) if (wanted?.(events[i])) items.push(i);
    const empty = { verifier: "No itinerary blocked so far.", human: "Nothing sent to the controller yet.", ops: "No disruption yet." }[focus];
    return items.length ? <Story items={items.slice(-14)} events={events} onJump={onJump} /> : <p className="rr-hint">{empty}</p>;
  }
  return <p className="rr-hint">Type a booking reference or click a seat to follow one group through every step. Click an agent's name at the top of the diagram to fade out everything else.</p>;
}

function Story({ items, events, onJump }) {
  // The list scrolls; keep the newest message in view as the replay moves on.
  const ref = useRef(null);
  const newest = items[items.length - 1];
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [newest]);
  return (
    <ol className="rr-story" ref={ref}>
      {items.map((i) => (
        <li key={i}>
          <button onClick={() => onJump(i)} title="Replay from this message">
            <i style={{ background: KINDS[kindOf(events[i])].color }} />
            <span>
              <em>Step {stepOf(events[i]) || "–"}</em> {narrate(events[i])}
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}
