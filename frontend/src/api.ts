export type EvidenceLabel = "verified" | "user_claim" | "hypothetical" | "hypothesis" | "inference";

export interface CaseMatch {
  case_id: string; title: string; domain: string; score: number;
  score_breakdown: Record<string, number>; retrieval_reasons: string[];
  shared_mechanisms: string[]; transferability: string; transferability_note: string;
  evidence_quality: string;
}
export interface CaseAnalysis {
  case_id: string; why_succeeded: string[]; why_failed: string[]; essential_conditions: string[];
  incidental_conditions: string[]; transferable_lessons: string[]; non_transferable: string[];
}
export interface ImpactItem {
  group: string; level: string; benefits: string[]; disadvantages: string[]; direct: string[];
  indirect: string[]; short_term: string[]; long_term: string[]; behavioural_responses: string[];
  adaptation_possibilities: string[]; likelihood: string; label: EvidenceLabel;
}
export interface Branch { name: string; description: string; conditions: string[]; likelihood: string; key_risks: string[] }
export interface MemoryRef { memory_id: string; backend: string; kind: string; text: string; score: number; source: string }
export interface MemoryAttribution { memory_id: string; text: string; source: string; changed: string[]; note: string }
export interface Stage { stage: string; label: string; status: string; latency_ms: number; detail: string; retries?: number; provider?: string; model?: string }
export interface Analysis {
  analysis_id: string; scenario_id: string; version: number; created_at: string; recorded?: boolean;
  situation: { summary: string; missing_information: string[]; circumstances: { dimension: string; statement: string; label: EvidenceLabel }[] };
  decision: { title: string; description: string; objective: string; decision_maker: string };
  mechanisms: { name: string; description: string; domain: string; why_it_matters: string }[];
  cases: CaseMatch[]; case_analyses: CaseAnalysis[];
  context_differences: { dimension: string; case_condition: string; current_condition: string; direction: string; note: string; affects: string[] }[];
  adaptations: { change: string; rationale: string; addresses_difference: string; expected_effect: string; risk: string }[];
  prediction: { behavioural_response: string; affected_groups: string[]; impacts: ImpactItem[]; branches: Branch[]; confidence: number; confidence_note: string; confidence_components?: Record<string, number>; confidence_baseline?: number | null; uncertainty_notes: string[]; what_would_change: string[] };
  memory_refs: MemoryRef[]; memory_notes: string[];
  guidance?: string; guidance_id?: string;
  revision: null | { from_version: number; to_version: number; changed_assumptions: string[]; dereanked_cases: string[]; promoted_cases: string[]; likelihood_shifts: Record<string,string>[]; groups_affected_differently: string[]; recommendation_status: string; recommendation_note: string; memory_attributions: MemoryAttribution[]; what_did_not_change: string[]; narrative: string };
  stages: Stage[]; provider: string; model: string; latency_ms: number;
}

const base = import.meta.env.VITE_API_BASE ?? "";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${base}${path}`, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail.slice(0, 400) || `${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => call<{ llm: { configured: boolean; provider: string; model: string }; memory: { backend: string; note?: string; reachable?: boolean; error?: string; version?: string; probe?: string }; cases: number }>("/api/health"),
  createScenario: (body: { title: string; decision: string; context: string }) =>
    call<{ scenario_id: string; title: string }>("/api/scenarios", { method: "POST", body: JSON.stringify(body) }),
  analyse: (id: string) => call<Analysis>(`/api/scenarios/${id}/analyse`, { method: "POST" }),
  revise: (id: string, new_information: string, label: EvidenceLabel) =>
    call<Analysis>(`/api/scenarios/${id}/revise`, { method: "POST", body: JSON.stringify({ new_information, label }) }),
  scenario: (id: string) => call<any>(`/api/scenarios/${id}`),
  versions: (id: string) => call<Analysis[]>(`/api/scenarios/${id}/analyses`),
  ablate: (id: string, new_information: string, label: EvidenceLabel) =>
    call<Analysis>(`/api/scenarios/${id}/ablate`, { method: "POST", body: JSON.stringify({ new_information, label }) }),
  cases: () => call<any[]>("/api/cases"),
  recordOutcome: (id: string, body: { outcome: string; source: string; verified: boolean }) =>
    call<{ outcome_id: string; memory_id: string | null; learned: boolean; note: string }>(
      `/api/scenarios/${id}/outcome`, { method: "POST", body: JSON.stringify(body) }),
  outcomes: (id: string) => call<any[]>(`/api/scenarios/${id}/outcomes`),
  memoryNote: (text: string, session_id: string) =>
    call<{ stored: boolean; recorded_at: string; document_id: string; session_id: string }>("/api/memory/note",
      { method: "POST", body: JSON.stringify({ text, session_id }) }),
  memoryNotes: () => call<{ count: number; notes: { memory_id: string; text: string; recorded_at: string; session_id: string }[] }>("/api/memory/notes"),
  memoryAsk: (question: string) =>
    call<{ answer: string | null; refs: any[]; note?: string; latency_ms?: number; provider?: string }>(
      "/api/memory/ask", { method: "POST", body: JSON.stringify({ question }) }),
};
