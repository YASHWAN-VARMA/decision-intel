export interface AdaptationCard { lead: string; why: string; effect: string; risk: string }
export function adaptationCard(adaptation: {
  change?: string; rationale?: string; expected_effect?: string; risk?: string;
} | null | undefined): AdaptationCard | null;
