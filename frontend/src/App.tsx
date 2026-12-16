import { useEffect, useMemo, useState } from "react";
import { api, type Analysis, type EvidenceLabel } from "./api";
import "./index.css";

const LABELS: { key: EvidenceLabel; text: string }[] = [
  { key: "hypothetical", text: "Hypothetical assumption" },
  { key: "user_claim", text: "User-provided claim" },
  { key: "verified", text: "Verified evidence" },
];

const COMPONENT_LABELS: Record<string, string> = {
  mechanism: "mechanism match",
  lexical: "lexical match",
  keyword: "lexical match",
  embedding: "embedding match",
  fused: "fused rank score",
  dimensions: "dimension match",
  evidence_quality: "evidence quality",
  title: "title / tag bonus",
  rarity: "rarity",
};

const MEMORY_ID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g;

// the scripted demo path (?demo=1|2) uses a fixed scenario so a rehearsal always
// lands on a populated screen; a normal visit starts with empty fields
const DEMO = {
  title: "Four-day week in a manufacturing-heavy economy",
  decision: "Introduce a statutory four-day working week at full pay for all employees.",
  context: "A middle-income country whose capital is services-heavy, with a large industrial base and a statutory 48-hour week.",
  newInfo: "70% of the workforce is in manufacturing and other industries requiring continuous physical operations.",
};

export default function App() {
  const [health, setHealth] = useState<{ llm: { configured: boolean; provider: string; model: string }; memory: { backend: string; note: string }; cases: number } | null>(null);
  const [caseIndex, setCaseIndex] = useState<Record<string, any>>({});
  const [outcomeText, setOutcomeText] = useState("");
  const [outcomeSource, setOutcomeSource] = useState("");
  const [outcomeVerified, setOutcomeVerified] = useState(true);
  const [outcomes, setOutcomes] = useState<any[]>([]);
  const [title, setTitle] = useState("");
  const [decision, setDecision] = useState("");
  const [context, setContext] = useState("");
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [versions, setVersions] = useState<Analysis[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newInfo, setNewInfo] = useState("");
  const [label, setLabel] = useState<EvidenceLabel>("hypothetical");
  const [runStart, setRunStart] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  const [revealed, setRevealed] = useState(99);

  const latest = versions.length ? versions[versions.length - 1] : null;
  const prior = versions.length > 1 ? versions[versions.length - 2] : null;
  const running = busy === "analysing" || busy === "revising";
  const elapsed = runStart ? Math.max(0, (now - runStart) / 1000) : 0;

  useEffect(() => { api.health().then(setHealth).catch((e) => setError(String(e))); }, []);
  useEffect(() => {
    if (!scenarioId) return;
    api.outcomes(scenarioId).then(setOutcomes).catch(() => {});
  }, [scenarioId]);

  useEffect(() => {
    api.cases().then((cs: any[]) => setCaseIndex(Object.fromEntries(cs.map((c) => [c.case_id, c])))).catch(() => {});
  }, []);

  // a clock, so the run trace counts up while the pipeline is working
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => setNow(Date.now()), 200);
    return () => clearInterval(t);
  }, [busy]);

  // the pipeline reports every stage when the run returns; the rows appear in
  // order with their real status and timing rather than all at once
  useEffect(() => {
    if (!latest) return;
    const n = latest.stages.length;
    setRevealed(0);
    let i = 0;
    const t = setInterval(() => {
      i += 1;
      setRevealed(i);
      if (i >= n) clearInterval(t);
    }, 200);
    return () => clearInterval(t);
  }, [latest?.analysis_id]);

  // demo mode: ?demo=1 runs one analysis, ?demo=2 also adds new information, so a
  // screenshot or a rehearsed walkthrough lands on a populated screen.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const existing = params.get("scenario");
    if (existing) {
      api.scenario(existing).then((sc: any) => {
        if (sc?.title) setTitle(sc.title);
        if (sc?.decision) setDecision(sc.decision);
        if (sc?.context) setContext(sc.context);
      }).catch(() => {});
      api.versions(existing).then(setVersions).catch((e) => setError(String(e)));
      setScenarioId(existing);
      return;
    }
    const mode = params.get("demo");
    if (!mode) return;
    setTitle(DEMO.title); setDecision(DEMO.decision); setContext(DEMO.context); setNewInfo(DEMO.newInfo);
    (async () => {
      setBusy("analysing");
      setRunStart(Date.now());
      try {
        const sc = await api.createScenario({ title: DEMO.title, decision: DEMO.decision, context: DEMO.context });
        setScenarioId(sc.scenario_id);
        const first = await api.analyse(sc.scenario_id);
        setVersions([first]);
        if (mode === "2") {
          setBusy("revising");
          const next = await api.revise(sc.scenario_id, DEMO.newInfo, label);
          setVersions([first, next]);
        }
      } catch (e) { setError(String(e)); } finally { setBusy(null); setRunStart(null); }
    })();
  }, []);

  // a recorded run is a replay: it must not start a live run from the demo machine
  const replayMode = !!(latest?.recorded);
  const canRun = title.trim().length > 2 && decision.trim().length > 2 && context.trim().length > 2;

  async function run() {
    setBusy("analysing"); setError(null); setRunStart(Date.now());
    try {
      const sc = scenarioId ? { scenario_id: scenarioId } : await api.createScenario({ title, decision, context });
      setScenarioId(sc.scenario_id);
      const first = await api.analyse(sc.scenario_id);
      setVersions([first]);
    } catch (e) { setError(String(e)); } finally { setBusy(null); setRunStart(null); }
  }

  async function recordOutcome() {
    if (!scenarioId) return;
    setBusy("outcome"); setError(null);
    try {
      await api.recordOutcome(scenarioId, { outcome: outcomeText, source: outcomeSource, verified: outcomeVerified });
      setOutcomes(await api.outcomes(scenarioId));
      setOutcomeText("");
    } catch (e) { setError(String(e)); } finally { setBusy(null); }
  }

  async function revise() {
    if (!scenarioId) return;
    setBusy("revising"); setError(null); setRunStart(Date.now());
    try {
      const next = await api.revise(scenarioId, newInfo, label);
      setVersions((v) => [...v, next]);
    } catch (e) { setError(String(e)); } finally { setBusy(null); setRunStart(null); }
  }

  function useExample() {
    setTitle("Four-day week at a mid-sized logistics firm");
    setDecision("Move 240 warehouse and dispatch staff to a four-day week at full pay, keeping the same weekly output targets.");
    setContext("Two distribution centres run 24/5 with fixed shift handovers. About 60% of staff are on shift rosters and the rest are administrative. The firm is profitable but has had no hiring headroom for two years.");
  }

  // a case named inside the model's own text, resolved against the case index so
  // the reader sees the precedent's title rather than a slug
  function caseRefs(text: string) {
    return Object.keys(caseIndex)
      .filter((id) => text.includes(id))
      .map((id) => ({ id, title: caseIndex[id]?.title ?? id }));
  }

  const degraded = useMemo(() => latest?.stages.filter((s) => s.status !== "ok") ?? [], [latest]);

  return (
    <div className="shell">
      <header>
        <div>
          <h1>Praxis</h1>
          <p className="sub">Which historical comparison transfers to this client's situation, and which does not. Every prediction is retrieved memory plus new evidence.</p>
        </div>
        <div className="status">
          {health ? (
            <>
              <span className={health.memory.backend === "hindsight" ? "dot ok" : "dot warn"} />
              memory: {health.memory.backend} · model: {health.llm.model || "unresolved"} · cases: {health.cases}
            </>
          ) : "connecting…"}
        </div>
      </header>

      {health && health.memory.backend !== "hindsight" && (
        <div className="banner warn">Memory is running on the labelled development adapter. {health.memory.note}</div>
      )}
      {error && <div className="banner error">{error}</div>}

      <div className="grid">
        <section className="panel">
          <h2>1 · Workspace</h2>
          <label>Scenario<input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          <label>Decision<textarea rows={3} value={decision} onChange={(e) => setDecision(e.target.value)} /></label>
          <label>Context<textarea rows={4} value={context} onChange={(e) => setContext(e.target.value)} /></label>
          <button onClick={run} disabled={!!busy || !canRun || replayMode}>{busy === "analysing" ? "Analysing…" : "Analyse"}</button>
          {replayMode && (
            <p className="hint replayNote">This is a recorded run, so Analyse is inert. Restart without replay to analyse a new scenario.</p>
          )}

          {!latest && (
            <div className="empty">
              <p><strong>What to type.</strong> Praxis compares this decision against documented precedents, so it needs three things:</p>
              <ul>
                <li><strong>Scenario</strong>: one line naming the situation.</li>
                <li><strong>Decision</strong>: what is being decided, for whom, at what scale.</li>
                <li><strong>Context</strong>: the circumstances that could change the outcome - economy, workforce, constraints, timing.</li>
              </ul>
              <p className="hint">Every claim in the result is labelled verified, user claim or inference.</p>
              <button className="ghost" onClick={useExample}>Use an example scenario</button>
            </div>
          )}

          <h3>Introduce new information</h3>
          <p className="hint">The prediction is recomputed, and the change is explained against the previous version.</p>
          <textarea rows={3} value={newInfo} onChange={(e) => setNewInfo(e.target.value)}
            placeholder="A fact that changes the picture: a constraint, a number, a political reality" />
          <select value={label} onChange={(e) => setLabel(e.target.value as EvidenceLabel)}>
            {LABELS.map((l) => <option key={l.key} value={l.key}>{l.text}</option>)}
          </select>
          <button onClick={revise} disabled={!!busy || !scenarioId}>{busy === "revising" ? "Recomputing…" : "Recompute prediction"}</button>

          {running && (
            <div className="stages">
              <h3>Run trace <span className="meta">· working {elapsed.toFixed(1)}s</span></h3>
              <div className="progress"><span /></div>
              <p className="hint">The pipeline returns its stage timings when the run finishes; the rows fill in with the real status and latency.</p>
            </div>
          )}
          {latest && (
            <div className="stages">
              <h3>Run trace <span className="meta">· {latest.latency_ms} ms</span></h3>
              {latest.stages.slice(0, revealed).map((s) => (
                <div key={s.stage} className={`stage ${s.status}`}>
                  <span><span className="tick">{s.status === "ok" ? "✓" : s.status === "degraded" ? "!" : "×"}</span>{s.label}</span>
                  <span className="meta">
                    {s.provider && s.provider !== health?.llm.provider && (
                      <span className="fallbackBadge" title="a fallback provider answered this stage">
                        {s.provider}{s.model ? ` · ${s.model}` : ""}
                      </span>
                    )}
                    {(s.retries ?? 0) > 0 && (
                      <span className="retryBadge">{(s.retries ?? 0) === 1 ? "1 retry" : `${s.retries} retries`}</span>
                    )}
                    {s.status} · {s.latency_ms}ms
                  </span>
                </div>
              ))}
              {degraded.length > 0 && <p className="hint warnText">Degraded: {degraded.map((d) => d.stage).join(", ")}</p>}
            </div>
          )}
        </section>

        <section className="panel">
          <h2>2 · Evidence</h2>
          {!latest && (
            <div className="empty">
              <p><strong>Nothing to compare yet.</strong> Describe the decision in panel 1 and press Analyse.</p>
              <p className="hint">You will get the precedents that transfer and the ones that do not, the confidence and its nine components, the groups affected, and the adaptations that would make the idea work here.</p>
            </div>
          )}
          {latest && (() => {
            const status = latest.revision?.recommendation_status ?? "first_pass";
            const note = latest.prediction.confidence_note ?? "";
            const reading = note.includes("Model's own reading:") ? note.split("Model's own reading:")[1].trim() : note;
            return (
              <>
                <div className="hero">
                  <div className="confBig">{(latest.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
                  <div className="heroMeta">
                    <span className={`pill ${status}`}>{status.replace(/_/g, " ")}</span>
                    <span className="meta">confidence · v{latest.version}</span>
                    {latest.memory_notes && latest.memory_notes.length > 0 && (
                  <div className="banner warn memoryWarn">
                    <strong>Memory is degraded in this run.</strong> {latest.memory_notes.join(" · ")}
                  </div>
                )}
                {latest.recorded && (
                      <span className="recordedBadge" title="This analysis is a recording of an earlier live run, replayed from a bundled file. Nothing here was produced just now.">
                        recorded run
                      </span>
                    )}
                  </div>
                </div>
                {latest.recorded && (
                  <p className="hint recordedNote">
                    Recorded run: this is a replay of a real analysis captured earlier, stored so the demo works with
                    no network. The panels, the memory ids and the outcome are that run's own output.
                  </p>
                )}
                <p className="summary">{latest.situation.summary}</p>
                {reading && <p className="meta reading">Model's own reading: {reading}</p>}

                {latest.adaptations.length > 0 && (
                  <>
                    <h3>Suggested adaptations</h3>
                    <p className="hint">The precedent is not rejected. These are the changes that would let it work in this situation.</p>
                    {latest.adaptations.map((a, i) => {
                      const refs = caseRefs(a.change);
                      const mems = Array.from(new Set(a.change.match(MEMORY_ID) ?? []));
                      const body = a.change
                        .replace(/\s*\((?:verified|inference|user claim|hypothesis)[^)]*\)\.?\s*$/i, "")
                        .replace(/\s*\[(?:verified|inference|user claim|hypothesis)[^\]]*\]/gi, "")
                        .replace(/\s{2,}/g, " ")
                        .trim();
                      return (
                        <div key={i} className="adapt">
                          <p className="adaptChange">{body}</p>
                          {a.rationale && <p><em>Why:</em> {a.rationale}</p>}
                          {a.expected_effect && <p><em>Expected effect:</em> {a.expected_effect}</p>}
                          {a.risk && <p className="meta">Risk: {a.risk}</p>}
                          {(refs.length > 0 || mems.length > 0) && (
                            <div className="meta refs">
                              {refs.length > 0 && <span>from case: {refs.map((r) => r.title).join(", ")}</span>}
                              {refs.length > 0 && mems.length > 0 && <span> · </span>}
                              {mems.length > 0 && <span>memory {mems.map((m) => <code key={m}>{m.slice(0, 8)}</code>)}</span>}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </>
                )}

                <h3>Comparable cases</h3>
                <p className="hint">Open a case to see why it was retrieved and what it scored on.</p>
                {latest.cases.map((c, idx) => {
                  const analysis = latest.case_analyses.find((a) => a.case_id === c.case_id);
                  const sources = caseIndex[c.case_id]?.sources ?? [];
                  const breakdown = Object.entries(c.score_breakdown ?? {});
                  return (
                    <details key={c.case_id} className="case" open={idx === 0}>
                      <summary className="caseHead">
                        <strong>{c.title}</strong>
                        <span className="score">{c.score.toFixed(2)}</span>
                      </summary>
                      <div className="meta">{c.domain} · transfer {c.transferability} · evidence {c.evidence_quality}</div>
                      {breakdown.length > 0 && (
                        <div className="comps">
                          {breakdown.map(([k, v]) => (
                            <span key={k} className="comp">
                              <span className="comp-label">{COMPONENT_LABELS[k] ?? k.replace(/_/g, " ")}</span>
                              <span className="comp-value">
                                {typeof v === "number" ? (
                                  <>
                                    <span className="barMini"><span style={{ width: `${Math.max(0, Math.min(1, v)) * 100}%` }} /></span>
                                    {v.toFixed(2)}
                                  </>
                                ) : (
                                  <span className="channel-off">{String(v)}</span>
                                )}
                              </span>
                            </span>
                          ))}
                        </div>
                      )}
                      {c.retrieval_reasons.length > 0 && (
                        <p className="meta">Why this case: {c.retrieval_reasons.join("; ")}</p>
                      )}
                      {c.shared_mechanisms.length > 0 && (
                        <p className="meta">Shared mechanisms: {c.shared_mechanisms.join(", ")}</p>
                      )}
                      {analysis && (
                        <div className="caseBody">
                          {analysis.transferable_lessons.length > 0 && <p><em>Transfers:</em> {analysis.transferable_lessons.join("; ")}</p>}
                          {analysis.non_transferable.length > 0 && <p><em>Does not transfer:</em> {analysis.non_transferable.join("; ")}</p>}
                        </div>
                      )}
                      {c.transferability_note && <p className="meta">{c.transferability_note}</p>}
                      {sources.length > 0 && (
                        <div className="meta sources">
                          Source{sources.length > 1 ? "s" : ""}:{" "}
                          {sources.map((s: any, i: number) => (
                            <span key={i}>
                              {i > 0 && "; "}
                              {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a> : s.title}
                              {s.publisher ? `, ${s.publisher}` : ""}{s.year ? ` (${s.year})` : ""}
                            </span>
                          ))}
                        </div>
                      )}
                    </details>
                  );
                })}

                {latest.prediction.impacts.length > 0 && <h3>Impacts</h3>}
                {latest.prediction.impacts.map((i) => (
                  <div key={i.group} className="impact">
                    <strong>{i.group}</strong> <span className="meta">{i.level} · {i.likelihood}</span>
                    <p><em>Benefits:</em> {i.benefits.join("; ") || "—"}</p>
                    <p><em>Disadvantages:</em> {i.disadvantages.join("; ") || "—"}</p>
                  </div>
                ))}

                {latest.prediction.confidence_components && (
                  <>
                    <h3>How this confidence was computed</h3>
                    {(() => {
                      const cur = latest.prediction.confidence_components || {};
                      const prev = prior?.prediction.confidence_components || {};
                      if (!prior) return null;
                      const drops = Object.keys(cur)
                        .filter((k) => typeof prev[k] === "number" && (prev[k] as number) - cur[k] > 0.001)
                        .sort((a, b) => ((prev[b] as number) - cur[b]) - ((prev[a] as number) - cur[a]))
                        .slice(0, 3);
                      if (!drops.length) return null;
                      const pts = Math.round((prior.prediction.confidence - latest.prediction.confidence) * 100);
                      const unverified = Number(cur.new_unverified_information ?? 0) > Number(prev.new_unverified_information ?? 0);
                      return (
                        <p className="confWhy">
                          <strong>{pts > 0 ? `Down ${pts} points` : `Up ${Math.abs(pts)} points`} from v{prior.version}:</strong>{" "}
                          {drops.map((k) => `${k.replace(/_/g, " ")} ${(prev[k] as number).toFixed(2)} to ${cur[k].toFixed(2)}`).join(", ")}.{" "}
                          {unverified
                            ? "The new constraint is the reason: it arrives unverified, so it cannot count as support."
                            : "The new information is the reason: it changed which cases support the call."}
                        </p>
                      );
                    })()}
                    <div className="comps">
                      {Object.entries(latest.prediction.confidence_components).map(([k, v]) => (
                        <span key={k} className="comp">
                          <span className="comp-label">{k.replace(/_/g, " ")}</span>
                          <span className="comp-value">{Number(v).toFixed(2)}</span>
                        </span>
                      ))}
                    </div>
                  </>
                )}
              </>
            );
          })()}
        </section>

        <section className="panel">
          <h2>3 · Prediction evolution</h2>
          {!latest?.revision && <p className="hint">Add new information to see what changed, why, and which memory moved the call.</p>}
          {latest?.revision && prior && (
            <>
              <div className="delta">
                <div>
                  <h3>v{prior.version}</h3>
                  <div className="confHero">{(prior.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
                  <p>{prior.prediction.behavioural_response}</p>
                </div>
                <div>
                  <h3>v{latest.version}</h3>
                  <div className="confHero">{(latest.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
                  <p>{latest.prediction.behavioural_response}</p>
                </div>
              </div>
              <p className="callLine">
                <span className={`dotMark ${latest.revision.recommendation_status}`} />
                <span className="callLabel">{latest.revision.recommendation_status.replace(/_/g, " ")}</span>
                <span className="callNote">{latest.revision.recommendation_note}</span>
              </p>
              <h3>What changed</h3>
              <ul>{latest.revision.changed_assumptions.map((c) => <li key={c}>{c}</li>)}</ul>
              {latest.revision.dereanked_cases.length > 0 && <p><em>De-ranked:</em> {latest.revision.dereanked_cases.join(", ")}</p>}
              {latest.revision.promoted_cases.length > 0 && <p><em>Promoted:</em> {latest.revision.promoted_cases.join(", ")}</p>}
              <h3>Memory behind the change</h3>
              {latest.revision.memory_attributions.length === 0 && <p className="hint">No retrieved memory was credited with this change.</p>}
              {latest.revision.memory_attributions.map((m) => (
                <div key={m.memory_id} className="memory">
                  <p className="memSource">{m.source || "no source recorded"}</p>
                  <p className="memText">{m.text}</p>
                  <div className="memFoot">
                    <span className="meta">changed: {m.changed.join(", ") || "—"}</span>
                    <code className="memId">{m.memory_id}</code>
                  </div>
                </div>
              ))}
              <h3>Retrieved memory</h3>
              {latest.memory_refs.map((m) => (
                <div key={m.memory_id} className="memory small">
                  <p className="memSource">{m.source || "no source recorded"}</p>
                  <p className="memText">{m.text}</p>
                  <div className="memFoot">
                    <span className="meta">{m.backend} · {m.kind} · {m.score.toFixed(2)}</span>
                    <code className="memId">{m.memory_id}</code>
                  </div>
                </div>
              ))}
            </>
          )}
          {latest && versions.length === 1 && (
            <>
              <h3>Branches</h3>
              {latest.prediction.branches.map((b) => (
                <div key={b.name} className="branch">
                  <strong>{b.name}</strong> <span className="meta">{b.likelihood}</span>
                  <p>{b.description}</p>
                  {b.conditions.length > 0 && <p className="meta">if: {b.conditions.join("; ")}</p>}
                </div>
              ))}
            </>
          )}
        </section>

        <section className="panel">
          <h2>4 · What actually happened</h2>
          <p className="hint">Record the real outcome. A verified outcome is kept in memory as a lesson, with its source, and later analyses recall it.</p>
          <textarea rows={3} value={outcomeText} onChange={(e) => setOutcomeText(e.target.value)}
            placeholder="What actually happened, and when" />
          <input value={outcomeSource} onChange={(e) => setOutcomeSource(e.target.value)}
            placeholder="Source: report, authority, date" />
          <label className="inline">
            <input type="checkbox" checked={outcomeVerified} onChange={(e) => setOutcomeVerified(e.target.checked)} /> verified
          </label>
          <button onClick={recordOutcome} disabled={!!busy || !scenarioId || outcomeText.trim().length < 10 || outcomeSource.trim().length < 3}>
            {busy === "outcome" ? "Recording…" : "Record outcome"}
          </button>
          {outcomes.length > 0 && (
            <div className="outcomes">
              <h3>Recorded outcomes</h3>
              {outcomes.map((o) => (
                <div key={o.id} className="outcome">
                  <p>{o.outcome}</p>
                  <div className="meta">
                    source: {o.source} · {o.verified ? "verified" : "unverified"}
                    {o.memory_id ? <> · memory <code className="memId">{o.memory_id}</code></> : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
