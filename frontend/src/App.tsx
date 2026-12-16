import { useEffect, useMemo, useState } from "react";
import { api, type Analysis, type EvidenceLabel } from "./api";
import "./index.css";

const LABELS: { key: EvidenceLabel; text: string }[] = [
  { key: "hypothetical", text: "Hypothetical assumption" },
  { key: "user_claim", text: "User-provided claim" },
  { key: "verified", text: "Verified evidence" },
];

export default function App() {
  const [health, setHealth] = useState<{ llm: { configured: boolean; provider: string; model: string }; memory: { backend: string; note: string }; cases: number } | null>(null);
  const [caseIndex, setCaseIndex] = useState<Record<string, any>>({});
  const [outcomeText, setOutcomeText] = useState("");
  const [outcomeSource, setOutcomeSource] = useState("");
  const [outcomeVerified, setOutcomeVerified] = useState(true);
  const [outcomes, setOutcomes] = useState<any[]>([]);
  const [title, setTitle] = useState("Four-day week in a manufacturing-heavy economy");
  const [decision, setDecision] = useState("Introduce a statutory four-day working week at full pay for all employees.");
  const [context, setContext] = useState("A middle-income country whose capital is services-heavy, with a large industrial base and a statutory 48-hour week.");
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [versions, setVersions] = useState<Analysis[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newInfo, setNewInfo] = useState("70% of the workforce is in manufacturing and other industries requiring continuous physical operations.");
  const [label, setLabel] = useState<EvidenceLabel>("hypothetical");

  const latest = versions.length ? versions[versions.length - 1] : null;
  const prior = versions.length > 1 ? versions[versions.length - 2] : null;

  useEffect(() => { api.health().then(setHealth).catch((e) => setError(String(e))); }, []);
  useEffect(() => {
    if (!scenarioId) return;
    api.outcomes(scenarioId).then(setOutcomes).catch(() => {});
  }, [scenarioId]);

  useEffect(() => {
    api.cases().then((cs: any[]) => setCaseIndex(Object.fromEntries(cs.map((c) => [c.case_id, c])))).catch(() => {});
  }, []);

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
    (async () => {
      setBusy("analysing");
      try {
        const sc = await api.createScenario({ title, decision, context });
        setScenarioId(sc.scenario_id);
        const first = await api.analyse(sc.scenario_id);
        setVersions([first]);
        if (mode === "2") {
          setBusy("revising");
          const next = await api.revise(sc.scenario_id, newInfo, label);
          setVersions([first, next]);
        }
      } catch (e) { setError(String(e)); } finally { setBusy(null); }
    })();
  }, []);

  async function run() {
    setBusy("analysing"); setError(null);
    try {
      const sc = scenarioId ? { scenario_id: scenarioId } : await api.createScenario({ title, decision, context });
      setScenarioId(sc.scenario_id);
      const first = await api.analyse(sc.scenario_id);
      setVersions([first]);
    } catch (e) { setError(String(e)); } finally { setBusy(null); }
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
    setBusy("revising"); setError(null);
    try {
      const next = await api.revise(scenarioId, newInfo, label);
      setVersions((v) => [...v, next]);
    } catch (e) { setError(String(e)); } finally { setBusy(null); }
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
          <button onClick={run} disabled={!!busy}>{busy === "analysing" ? "Analysing…" : "Analyse"}</button>

          <h3>Introduce new information</h3>
          <p className="hint">The prediction is recomputed, and the change is explained against the previous version.</p>
          <textarea rows={3} value={newInfo} onChange={(e) => setNewInfo(e.target.value)} />
          <select value={label} onChange={(e) => setLabel(e.target.value as EvidenceLabel)}>
            {LABELS.map((l) => <option key={l.key} value={l.key}>{l.text}</option>)}
          </select>
          <button onClick={revise} disabled={!!busy || !scenarioId}>{busy === "revising" ? "Recomputing…" : "Recompute prediction"}</button>

          {latest && (
            <div className="stages">
              <h3>Run trace</h3>
              {latest.stages.map((s) => (
                <div key={s.stage} className={`stage ${s.status}`}>
                  <span>{s.label}</span><span>{s.status} · {s.latency_ms}ms</span>
                </div>
              ))}
              {degraded.length > 0 && <p className="hint warnText">Degraded: {degraded.map((d) => d.stage).join(", ")}</p>}
            </div>
          )}
        </section>

        <section className="panel">
          <h2>2 · Evidence</h2>
          {!latest && <p className="hint">No analysis yet. Enter the client's decision and circumstances, then run it to see which comparisons transfer, which do not, and on what evidence.</p>}
          {latest && (
            <>
              <p className="summary">{latest.situation.summary}</p>
              <div className="conf">confidence {(latest.prediction.confidence * 100).toFixed(0)}%</div>
              {(() => {
                const note = latest.prediction.confidence_note ?? "";
                const reading = note.includes("Model's own reading:")
                  ? note.split("Model's own reading:")[1].trim()
                  : note;
                return reading ? <p className="meta reading">Model's own reading: {reading}</p> : null;
              })()}
              {latest.prediction.confidence_components && (
                <div className="meta comps">
                  {Object.entries(latest.prediction.confidence_components).map(([k, v]) => (
                    <span key={k} className="comp">
                      <span className="comp-label">{k.replace(/_/g, " ")}</span>
                      <span className="comp-value">{Number(v).toFixed(2)}</span>
                    </span>
                  ))}
                </div>
              )}
              {latest.cases.map((c) => {
                const analysis = latest.case_analyses.find((a) => a.case_id === c.case_id);
                return (
                  <article key={c.case_id} className="case">
                    <div className="caseHead">
                      <strong>{c.title}</strong>
                      <span className="score">{c.score.toFixed(2)}</span>
                    </div>
                    <div className="meta">{c.domain} · transfer {c.transferability} · evidence {c.evidence_quality}</div>
                    {(caseIndex[c.case_id]?.sources ?? []).length > 0 && (
                      <div className="meta sources">
                        Source{caseIndex[c.case_id].sources.length > 1 ? "s" : ""}:{" "}
                        {caseIndex[c.case_id].sources.map((s: any, i: number) => (
                          <span key={i}>
                            {i > 0 && "; "}
                            {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a> : s.title}
                            {s.publisher ? `, ${s.publisher}` : ""}{s.year ? ` (${s.year})` : ""}
                          </span>
                        ))}
                      </div>
                    )}
                    <ul>{c.retrieval_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                    {analysis && (
                      <div className="caseBody">
                        {analysis.transferable_lessons.length > 0 && <p><em>Transfers:</em> {analysis.transferable_lessons.join("; ")}</p>}
                        {analysis.non_transferable.length > 0 && <p><em>Does not transfer:</em> {analysis.non_transferable.join("; ")}</p>}
                      </div>
                    )}
                  </article>
                );
              })}
              <h3>Impacts</h3>
              {latest.prediction.impacts.map((i) => (
                <div key={i.group} className="impact">
                  <strong>{i.group}</strong> <span className="meta">{i.level} · {i.likelihood}</span>
                  <p><em>Benefits:</em> {i.benefits.join("; ") || "—"}</p>
                  <p><em>Disadvantages:</em> {i.disadvantages.join("; ") || "—"}</p>
                </div>
              ))}
            </>
          )}
        </section>

        <section className="panel">
          <h2>3 · Prediction evolution</h2>
          {!latest?.revision && <p className="hint">Add new information to see what changed, why, and which memory moved the call.</p>}
          {latest?.revision && prior && (
            <>
              <div className="delta">
                <div>
                  <h3>v{prior.version}</h3>
                  <p>{prior.prediction.behavioural_response}</p>
                  <div className="conf">confidence {(prior.prediction.confidence * 100).toFixed(0)}%</div>
                </div>
                <div>
                  <h3>v{latest.version}</h3>
                  <p>{latest.prediction.behavioural_response}</p>
                  <div className="conf">confidence {(latest.prediction.confidence * 100).toFixed(0)}%</div>
                </div>
              </div>
              <p className={`verdict ${latest.revision.recommendation_status}`}>
                {latest.revision.recommendation_status.replace("_", " ")} — {latest.revision.recommendation_note}
              </p>
              <h3>What changed</h3>
              <ul>{latest.revision.changed_assumptions.map((c) => <li key={c}>{c}</li>)}</ul>
              {latest.revision.dereanked_cases.length > 0 && <p><em>De-ranked:</em> {latest.revision.dereanked_cases.join(", ")}</p>}
              {latest.revision.promoted_cases.length > 0 && <p><em>Promoted:</em> {latest.revision.promoted_cases.join(", ")}</p>}
              <h3>Memory behind the change</h3>
              {latest.revision.memory_attributions.length === 0 && <p className="hint">No retrieved memory was credited with this change.</p>}
              {latest.revision.memory_attributions.map((m) => (
                <div key={m.memory_id} className="memory">
                  <code>{m.memory_id}</code>
                  <p>{m.text}</p>
                  <div className="meta">source: {m.source || "—"} · changed: {m.changed.join(", ") || "—"}</div>
                </div>
              ))}
              <h3>Retrieved memory</h3>
              {latest.memory_refs.map((m) => (
                <div key={m.memory_id} className="memory small">
                  <code>{m.memory_id}</code> <span className="meta">{m.backend} · {m.kind} · {m.score.toFixed(2)}</span>
                  <p>{m.text}</p>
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
                    {o.memory_id ? <> · memory <code>{o.memory_id}</code></> : null}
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
