import { useEffect, useMemo, useState } from "react";
import { api, type Analysis, type EvidenceLabel } from "./api";
import { adaptationCard } from "./adaptation.mjs";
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

// A reflection distils recorded outcomes into an instruction for the next decision. That is not a
// cited case and not a recalled passage, so it gets its own labelled block with its own container.
function Guidance({ text, id }: { text: string; id?: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > 200;
  return (
    <div className="guidance">
      <div className="guidHead">
        <span className="guidTag">Guidance</span>
        <span className="meta">distilled from recorded outcomes · not a cited case</span>
      </div>
      <p className={`guidText${long && !open ? " clamp2" : ""}`}>{text.replace(/\*\*/g, "")}</p>
      <div className="memFoot">
        <span className="meta">carried into this analysis · kept in the lessons bank</span>
        {id && <code className="memId">{id}</code>}
      </div>
      {long && (
        <button className="ghost moreBtn" onClick={() => setOpen(!open)}>
          {open ? "Show less" : `Show all ${text.length} characters`}
        </button>
      )}
    </div>
  );
}

export default function App() {
  const [health, setHealth] = useState<{ llm: { configured: boolean; provider: string; model: string }; memory: { backend: string; note?: string; reachable?: boolean; error?: string; version?: string; probe?: string }; cases: number } | null>(null);
  const [caseIndex, setCaseIndex] = useState<Record<string, any>>({});
  const [outcomeText, setOutcomeText] = useState("");
  const [outcomeSource, setOutcomeSource] = useState("");
  const [outcomeVerified, setOutcomeVerified] = useState(true);
  const [outcomes, setOutcomes] = useState<any[]>([]);
  // a retrieved lesson points at the outcome it was learned from, which may belong to another
  // scenario: fetch those once so the card can name the outcome, its date and its source
  const [lessonOutcomes, setLessonOutcomes] = useState<Record<string, any>>({});
  // memory chat: one sentence in, one receipt back, one question answered from memory
  const [noteText, setNoteText] = useState("");
  const [noteReceipt, setNoteReceipt] = useState<string | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [noteBusy, setNoteBusy] = useState(false);
  // one id per browser session: the bank is persistent, the label just says when it was said
  const [sessionId] = useState(() => {
    const key = "praxis-session";
    let v = localStorage.getItem(key);
    if (!v) { v = `s-${Math.random().toString(36).slice(2, 8)}`; localStorage.setItem(key, v); }
    return v;
  });
  const [storedNotes, setStoredNotes] = useState<any[]>([]);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<any>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [askBusy, setAskBusy] = useState(false);
  const [showAllCases, setShowAllCases] = useState(false);
  const [editingScenario, setEditingScenario] = useState(false);
  const [title, setTitle] = useState(DEMO.title);
  const [decision, setDecision] = useState(DEMO.decision);
  const [context, setContext] = useState(DEMO.context);
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [versions, setVersions] = useState<Analysis[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newInfo, setNewInfo] = useState("");
  const [label, setLabel] = useState<EvidenceLabel>("hypothetical");
  const [runStart, setRunStart] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  const [revealed, setRevealed] = useState(99);

  // an ablation run is evidence about memory, not a version of the analyst's prediction: keep it out
  // of the evolution and outcome panels and show it only in its own comparison
  const liveVersions = versions.filter((v) => !(v as any).ablation);
  const latest = liveVersions.length ? liveVersions[liveVersions.length - 1] : null;
  const prior = liveVersions.length > 1 ? liveVersions[liveVersions.length - 2] : null;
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

  useEffect(() => {
    const wanted = new Set<string>();
    const refs = [...(latest?.memory_refs || []), ...((latest?.revision?.memory_attributions as any[]) || [])];
    for (const m of refs as any[]) {
      const md = m?.metadata || {};
      if (md.outcome_id && md.scenario_id && !lessonOutcomes[md.outcome_id]) wanted.add(md.scenario_id);
    }
    if (wanted.size === 0) return;
    let cancelled = false;
    (async () => {
      const found: Record<string, any> = {};
      for (const sid of wanted) {
        try {
          const list = await api.outcomes(sid);
          for (const o of list as any[]) found[o.outcome_id || o.id] = o;
        } catch { /* provenance is a nicety; a missing fetch just hides the line */ }
      }
      if (!cancelled && Object.keys(found).length) setLessonOutcomes((prev) => ({ ...prev, ...found }));
    })();
    return () => { cancelled = true; };
  }, [latest?.analysis_id]);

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
  const remember = async () => {
    const text = noteText.trim();
    if (text.length < 3) return;
    setNoteBusy(true); setNoteError(null); setNoteReceipt(null);
    try {
      const r = await api.memoryNote(text, sessionId);
      const when = new Date(r.recorded_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      setNoteReceipt(`remembered at ${when} · ${r.session_id}`);
      setNoteText("");
      api.memoryNotes().then((d) => setStoredNotes(d.notes)).catch(() => {});
    } catch (e: any) {
      setNoteError(String(e?.message || e).slice(0, 240));
    } finally { setNoteBusy(false); }
  };

  const ask = async () => {
    const q = question.trim();
    if (q.length < 3) return;
    setAskBusy(true); setAskError(null); setAnswer(null);
    try {
      setAnswer(await api.memoryAsk(q));
    } catch (e: any) {
      setAskError(String(e?.message || e).slice(0, 240));
    } finally { setAskBusy(false); }
  };

  // the bank is persistent, so show it: everything stored, oldest first, with its time and session
  useEffect(() => { api.memoryNotes().then((d) => setStoredNotes(d.notes)).catch(() => {}); }, []);

  // "memory is the star" has to be visible: a lesson names the outcome it was learned from
  // attributions do not carry metadata; the same memory does in the retrieved list, so look it up there
  const metaById: Record<string, any> = {};
  for (const r of (latest?.memory_refs || []) as any[]) metaById[r.memory_id] = r.metadata || {};

  // one test decides both the tag and the provenance sentence, so the two can never disagree
  const isVerifiedOutcome = (m: any): boolean => {
    const md = m?.metadata || metaById[m?.memory_id] || {};
    return !!md.outcome_id && (String(md.verified) === "true" || String(md.verified) === "1");
  };

  const provenanceLine = (m: any): string | null => {
    const md = m?.metadata || metaById[m?.memory_id] || {};
    if (!isVerifiedOutcome(m)) return null;
    const o = lessonOutcomes[md.outcome_id];
    const source = o?.source || m?.source || md.source || "a source you recorded";
    const when = o?.created_at
      ? new Date(o.created_at).toLocaleDateString("en-GB", { day: "numeric", month: "long" })
      : null;
    const text = String(o?.outcome || m?.text || "").split(" | ")[0].split(". ")[0].replace(/\.$/, "");
    if (!text) return null;
    return `Learned from the outcome you recorded${when ? ` on ${when}` : ""} (${source}): ${text}. This is why the prediction moved.`;
  };

  const replayMode = !!(latest?.recorded);

  // the ablation: the same scenario and constraint, with the banks switched off
  // the most recent ablation, so the panel never shows a number from an older scorer
  const memoryOff = (versions as any[]).filter((v) => v.ablation === "memory-off").slice(-1)[0] || null;
  const memoryOn = (versions as any[]).filter((v) => !v.ablation && v.version > 1).slice(-1)[0]
    || (versions as any[]).filter((v) => !v.ablation).slice(-1)[0] || null;
  // a plain progress strip, not a tour: it names the next step and marks where you are
  const steps = [
    { key: "analyse", label: "Analyse the scenario", done: liveVersions.length > 0 },
    { key: "constraint", label: "Introduce a constraint", done: liveVersions.length > 1 },
    { key: "revision", label: "Read what changed", done: !!(latest?.revision) },
    { key: "outcome", label: "Record the outcome", done: outcomes.length > 0 },
    { key: "chat", label: "Ask the memory panel", done: !!answer },
  ];
  const nextStep = steps.find((x) => !x.done) || null;

  const firstSentence = (t: string) => {
    const clean = String(t || "").trim();
    const cut = clean.indexOf(". ");
    return cut > 40 ? clean.slice(0, cut + 1) : clean;
  };
  const canRun = title.trim().length > 2 && decision.trim().length > 2 && context.trim().length > 2;

  async function run() {
    setBusy("analysing"); setError(null); setRunStart(Date.now());
    try {
      const sc = scenarioId ? { scenario_id: scenarioId } : await api.createScenario({ title, decision, context });
      setScenarioId(sc.scenario_id);
      const first = await api.analyse(sc.scenario_id);
      // a second Analyse on an existing scenario is a new version, not a fresh start: append it so the
      // evolution panel keeps the earlier versions the demo is built on
      setVersions((v) => [...v.filter((x) => x.analysis_id !== first.analysis_id), first]);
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

  // the comparison used to need a curl; the demo needs it on the page, one click, same endpoint
  async function runAblation() {
    if (!scenarioId) return;
    setBusy("ablating"); setError(null); setRunStart(Date.now());
    try {
      const off = await api.ablate(scenarioId, newInfo, label);
      setVersions((v) => [...v.filter((x) => (x as any).ablation !== "memory-off"), off]);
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

  // The evidence panel leads once there is something to look at; the form leads before that.
  const workspacePanel = (
    <section className="panel">
      <h2>{latest ? "2" : "1"} · Workspace</h2>
      {latest && !editingScenario ? (
        <div className="scenarioLine">
          <p><strong>{title}</strong></p>
          <p className="meta">{decision.length > 150 ? decision.slice(0, 150) + "…" : decision}</p>
          <button onClick={run} disabled={!!busy || replayMode} title="The same action as Analyse in the expanded form: it re-runs this scenario">
            {busy === "analysing" ? "Analysing…" : "Analyse again"}
          </button>
          <button className="ghost" onClick={() => setEditingScenario(true)}>Edit the scenario</button>
          <p className="meta">Analyse again re-runs this scenario exactly as Analyse does, and adds a new version.</p>
        </div>
      ) : (
        <>
          <label>Scenario<input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          <label>Decision<textarea rows={3} value={decision} onChange={(e) => setDecision(e.target.value)} /></label>
          <label>Context<textarea rows={4} value={context} onChange={(e) => setContext(e.target.value)} /></label>
          <button onClick={run} disabled={!!busy || !canRun || replayMode} title="The same action as Analyse again in the collapsed view">{busy === "analysing" ? "Analysing…" : "Analyse"}</button>
          {!canRun && !busy && !replayMode && (
            <p className="needHint">Needs a scenario name, the decision and the context: three characters each.</p>
          )}
        </>
      )}
      {replayMode && (
        <p className="hint replayNote">This is a recorded run, so Analyse is inert. Restart without replay to analyse a new scenario.</p>
      )}

      {!latest && (
        <div className="empty">
          <p><strong>What to type.</strong> Delphic compares this decision against documented precedents, so it needs three things:</p>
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
      {!scenarioId && !busy && (
        <p className="needHint">Press Analyse once first: there is nothing to recompute against yet.</p>
      )}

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
  );

  const evidencePanel = (
    <>
    <section className="panel">
      <h2>{latest ? "1" : "2"} · Evidence</h2>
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
        // an adaptation with no text at all is dropped, not rendered as an empty card
        const adaptCards = latest.adaptations.flatMap((a) => {
          const card = adaptationCard(a);
          return card ? [{ a, card }] : [];
        });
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
            {memoryOn && memoryOff && (
              <p className="ablLine">
                With memory <strong>{(memoryOn.prediction.confidence * 100).toFixed(0)}%</strong>
                {" · "}without <strong>{(memoryOff.prediction.confidence * 100).toFixed(0)}%</strong>
                {" · "}{memoryOn.memory_refs.length} memories cited vs {memoryOff.memory_refs.length}
                {" · "}the same scenario with the banks switched off
              </p>
            )}
            {memoryOn && !memoryOff && (
              <p className="ablLine">
                <button className="ghost" onClick={runAblation} disabled={!!busy || !scenarioId}>
                  {busy === "ablating" ? "Running the comparison…" : "Run the memory-off comparison"}
                </button>
                <span className="meta"> the same scenario and constraint, with every memory bank switched off</span>
              </p>
            )}
            {latest.recorded && (
              <p className="hint recordedNote">
                Recorded run: this is a replay of a real analysis captured earlier, stored so the demo works with
                no network. The panels, the memory ids and the outcome are that run's own output.
              </p>
            )}
            {adaptCards.length > 0 && (
              <>
                <h3>Suggested adaptations</h3>
                <p className="hint">The precedent is not rejected. These are the changes that would let it work in this situation.</p>
                {adaptCards.map(({ a, card }, i) => {
                  const refs = caseRefs(a.change || "");
                  const mems = Array.from(new Set((a.change || "").match(MEMORY_ID) ?? []));
                  return (
                    <div key={i} className="adapt">
                      {card.lead && <p className="adaptChange">{card.lead}</p>}
                      {card.why && <p><em>Why:</em> {card.why}</p>}
                      {card.effect && <p><em>Expected effect:</em> {card.effect}</p>}
                      {card.risk && <p className="meta">Risk: {card.risk}</p>}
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

            <p className="summary">{latest.situation.summary}</p>
            {(latest.situation as any).main_effect_bearer && (
              <p className="meta mainBearer">Main effect falls on: {(latest.situation as any).main_effect_bearer}</p>
            )}
            {reading && <p className="meta reading">Model's own reading: {reading}</p>}
            {latest.guidance && <Guidance key={latest.analysis_id} text={latest.guidance} id={latest.guidance_id} />}


            <h3>Comparable cases</h3>
            <p className="hint">Open a case to see why it was retrieved and what it scored on.</p>
            {latest.cases.length > 1 && !showAllCases && (
              <button className="ghost moreBtn" onClick={() => setShowAllCases(true)}>
                Show {latest.cases.length - 1} more {latest.cases.length === 2 ? "case" : "cases"}
              </button>
            )}
            {latest.cases.slice(0, showAllCases ? latest.cases.length : 1).map((c, idx) => {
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
            {latest.prediction.impacts.map((i) => {
              const dir = (i as any).net_direction as string | undefined;
              const dirLabel = dir === "net_positive" ? "net positive" : dir === "net_negative" ? "net negative" : dir ? "genuinely mixed" : "";
              return (
              <div key={i.group} className="impact">
                <strong>{i.group}</strong> <span className="meta">{i.level} · {i.likelihood}</span>
                {dirLabel && <span className={`netChip ${dir}`}>{dirLabel}</span>}
                {(i as any).net_reason && <p className="netReason">{(i as any).net_reason}</p>}
                <p><em>Benefits:</em> {i.benefits.join("; ") || "—"}</p>
                <p><em>Disadvantages:</em> {i.disadvantages.join("; ") || "—"}</p>
              </div>
              );
            })}

            {latest.prediction.confidence_components && (
              <>
                <h3>How this confidence was computed</h3>
                {typeof latest.prediction.confidence_baseline === "number" && (
                  <p className="confWhy">
                    <strong>{(latest.prediction.confidence * 100).toFixed(0)}%</strong> against a{" "}
                    <strong>{(latest.prediction.confidence_baseline * 100).toFixed(0)}% baseline</strong> for the same
                    decision with no comparable case: the difference is what memory and precedent add.
                  </p>
                )}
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
                <details className="compsFold">
                  <summary>Show the nine components</summary>
                  <div className="comps">
                  {Object.entries(latest.prediction.confidence_components).map(([k, v]) => (
                    <span key={k} className="comp">
                      <span className="comp-label">{k.replace(/_/g, " ")}</span>
                      <span className="comp-value">{Number(v).toFixed(2)}</span>
                    </span>
                  ))}
                  </div>
                </details>
              </>
            )}
          </>
        );
      })()}
    </section>

    {memoryOn && memoryOff && (
      <section className="panel ablPanel">
        <h2>Memory on, memory off</h2>
        <p>
          <button className="ghost" onClick={runAblation} disabled={!!busy || !scenarioId}>
            {busy === "ablating" ? "Running the comparison…" : "Re-run the comparison"}
          </button>
        </p>
        <p className="ablSentence">
          Same scenario, same constraint, same model. With memory the answer cites{" "}
          {memoryOn.memory_refs.length} memories and holds at {(memoryOn.prediction.confidence * 100).toFixed(0)}%;
          with every bank switched off it cites nothing and falls to{" "}
          {(memoryOff.prediction.confidence * 100).toFixed(0)}%.
        </p>
        <div className="ablGrid">
          <div className="ablCol">
            <h3>Memory on</h3>
            <div className="confHero">{(memoryOn.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
            {typeof memoryOn.prediction.confidence_baseline === "number" && (
              <p className="baseLine">baseline {(memoryOn.prediction.confidence_baseline * 100).toFixed(0)}%</p>
            )}
            <p className="meta">{memoryOn.memory_refs.length} memories cited · {memoryOn.cases.length} cases matched · {(memoryOn.revision?.memory_attributions || []).length} credited with the change</p>
            <p className="ablQuote">{firstSentence(memoryOn.prediction.behavioural_response)}</p>
          </div>
          <div className="ablCol">
            <h3>Memory off</h3>
            <div className="confHero">{(memoryOff.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
            {typeof memoryOff.prediction.confidence_baseline === "number" && (
              <p className="baseLine">baseline {(memoryOff.prediction.confidence_baseline * 100).toFixed(0)}%</p>
            )}
            <p className="meta">{memoryOff.memory_refs.length} memories cited · {memoryOff.cases.length} cases matched · {(memoryOff.revision?.memory_attributions || []).length} credited with the change</p>
            <p className="ablQuote">{firstSentence(memoryOff.prediction.behavioural_response)}</p>
          </div>
        </div>
        <p className="ablConfig">
          Memory on: the case, lesson and scenario banks were queried, {memoryOn.cases.length} cases retrieved,
          confidence computed from the same nine components. Memory off: no bank was queried at all and no case
          was retrieved; the run carries ablation "memory-off", is never counted as a version of the
          prediction, and is not written to the scenario bank the memory-on side reads. Both runs used the
          same model, the same prompt shape and the same constraint.
        </p>
      </section>
    )}
    </>
  );

  return (
    <div className="shell">
      <header>
        <div>
          <h1>Delphic</h1>
          <p className="sub">Which historical comparison transfers to this client's situation, and which does not. Every prediction is retrieved memory plus new evidence.</p>
        </div>
        <div className="headRight">
        <button
          className="ghost newScenario"
          onClick={() => {
            setScenarioId(null); setVersions([]); setOutcomes([]); setError(null);
            setTitle(""); setDecision(""); setContext(""); setNewInfo("");
            setEditingScenario(true); setShowAllCases(false);
            window.history.replaceState({}, "", window.location.pathname);
          }}
        >
          New scenario
        </button>
        <div className="status">
          {health ? (
            <>
              <span className={health.memory.reachable === false ? "dot bad" : health.memory.backend === "hindsight" ? "dot ok" : "dot warn"} />
              memory: {health.memory.backend} · model: {health.llm.model || "unresolved"} · cases: {health.cases}
            </>
          ) : "connecting…"}
        </div>
        </div>
      </header>

      {health && health.memory.reachable === false && (
        <div className="banner error">
          Memory is unreachable, so nothing on this page is being retrieved from it. {health.memory.error || health.memory.note}
        </div>
      )}
      {health && health.memory.reachable !== false && health.memory.backend !== "hindsight" && (
        <div className="banner warn">Memory is running on the labelled development adapter. {health.memory.note}</div>
      )}
      {error && <div className="banner error">{error}</div>}

      <div className="strip" role="list" aria-label="Demo path">
        {steps.map((st, i) => (
          <span key={st.key} role="listitem" className={`step ${st.done ? "done" : ""} ${nextStep?.key === st.key ? "next" : ""}`}>
            <span className="stepNum">{st.done ? "✓" : i + 1}</span>{st.label}
          </span>
        ))}
        <span className="stripNext">{nextStep ? `Next: ${nextStep.label}` : "All five steps done"}</span>
      </div>

      <div className="grid">

        {latest ? (
          <>{evidencePanel}{workspacePanel}</>
        ) : (
          <>{workspacePanel}{evidencePanel}</>
        )}

        <section className="panel">
          <h2>3 · Prediction evolution</h2>
          {!latest?.revision && <p className="hint">Add new information to see what changed, why, and which memory moved the call.</p>}
          {latest?.revision && prior && (
            <>
              <div className="delta">
                <div>
                  <h3>Before <span className="meta">v{prior.version} · {prior.analysis_id}</span></h3>
                  <div className="confHero">{(prior.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
                  {typeof prior.prediction.confidence_baseline === "number" ? (
                    <p className="baseLine">baseline {(prior.prediction.confidence_baseline * 100).toFixed(0)}% with no comparable case</p>
                  ) : (
                    <p className="baseLine">recorded before the baseline existed</p>
                  )}
                  <p>{prior.prediction.behavioural_response}</p>
                </div>
                <div>
                  <h3>After <span className="meta">v{latest.version} · {latest.analysis_id}</span></h3>
                  <div className="confHero">{(latest.prediction.confidence * 100).toFixed(0)}<span className="pct">%</span></div>
                  {typeof latest.prediction.confidence_baseline === "number" && (
                    <p className="baseLine">baseline {(latest.prediction.confidence_baseline * 100).toFixed(0)}% with no comparable case</p>
                  )}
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
                  <p className="memSource">{m.source || "no source recorded"}<span className={isVerifiedOutcome(m) ? "memTag verified" : "memTag"}>{isVerifiedOutcome(m) ? "verified outcome" : "unverified"}</span></p>
                  <p className="memText clamp3">{m.text}</p>
                  {provenanceLine(m) && <p className="memProvenance">{provenanceLine(m)}</p>}
                  <div className="memFoot">
                    <span className="meta">changed: {m.changed.join(", ") || "—"}</span>
                    <code className="memId">{m.memory_id}</code>
                  </div>
                </div>
              ))}
              <h3>Retrieved memory</h3>
              {latest.memory_refs.map((m) => (
                <div key={m.memory_id} className="memory small">
                  <p className="memSource">{m.source || "no source recorded"}<span className={isVerifiedOutcome(m) ? "memTag verified" : "memTag"}>{isVerifiedOutcome(m) ? "verified outcome" : "unverified"}</span></p>
                  <p className="memText clamp3">{m.text}</p>
                  {provenanceLine(m) && <p className="memProvenance">{provenanceLine(m)}</p>}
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
          {!busy && (!scenarioId || outcomeText.trim().length < 10 || outcomeSource.trim().length < 3) && (
            <p className="needHint">
              Type what actually happened, and the source it is recorded in, then this becomes available.
              {!scenarioId ? " It also needs an analysis to attach the outcome to." : ""}
            </p>
          )}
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

        <section className="panel">
          <h2>5 · Memory, on demand</h2>
          <p className="hint">Anything you tell Delphic here is stored as a memory the moment you send it, and later answers are recalled from it. Storage costs no model call; only the answer does.</p>
          <label>Tell it something about your situation
            <textarea rows={2} value={noteText} onChange={(e) => setNoteText(e.target.value)}
              placeholder="A fact or a condition: a budget ceiling, a deadline, a political constraint" />
          </label>
          <button onClick={remember} disabled={noteBusy || noteText.trim().length < 3}>
            {noteBusy ? "Storing…" : "Remember this"}
          </button>
          {!noteBusy && noteText.trim().length < 3 && (
            <p className="needHint">Type the fact you want kept: three characters or more.</p>
          )}
          {noteReceipt && <p className="receipt">{noteReceipt}</p>}
          {storedNotes.length > 0 && (
            <div className="memList">
              <h3>What I remember <span className="meta">· {storedNotes.length} stored, oldest first</span></h3>
              {storedNotes.map((n) => (
                <p key={n.memory_id} className="memItem">
                  <span className="meta">{new Date(n.recorded_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })} · {n.session_id}</span>
                  {n.text}
                </p>
              ))}
            </div>
          )}
          {noteError && <p className="receipt bad">not stored: {noteError}</p>}

          <label>Ask what it knows
            <input value={question} onChange={(e) => setQuestion(e.target.value)}
              placeholder="What do we know that bears on this decision?" />
          </label>
          <button onClick={ask} disabled={askBusy || question.trim().length < 3}>
            {askBusy ? "Recalling…" : "Answer from memory"}
          </button>
          {!askBusy && question.trim().length < 3 && (
            <p className="needHint">Type a question first: three characters or more.</p>
          )}
          {askError && <p className="receipt bad">{askError}</p>}
          {answer && (
            <div className="answer">
              {answer.answer ? <p>{answer.answer}</p> : <p className="hint">{answer.note}</p>}
              {answer.refs?.length > 0 && (
                <div className="memFoot">
                  <span className="meta">from {answer.refs.length} memories{answer.latency_ms ? ` · ${(answer.latency_ms / 1000).toFixed(1)}s` : ""}</span>
                </div>
              )}
              {answer.refs?.slice(0, 4).map((r: any) => (
                <div key={r.memory_id} className="memory small">
                  <p className="memSource">{r.source || "no source recorded"}</p>
                  <p className="memText">{String(r.text).slice(0, 240)}</p>
                  <div className="memFoot"><code className="memId">{r.memory_id}</code></div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
