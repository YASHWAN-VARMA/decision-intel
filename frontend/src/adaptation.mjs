// An adaptation the model returns should lead with the change it proposes. Some runs come back with
// the change field empty and only a rationale, and printing the card anyway produced a paragraph
// that opened with "Why:" and nothing before it. The lead is the change, or the rationale when the
// change is missing; a card with no text at all is not rendered.

const LABEL_PAREN = /\s*\((?:verified|inference|user claim|hypothesis)[^)]*\)\.?\s*$/i;
const LABEL_BRACKET = /\s*\[(?:verified|inference|user claim|hypothesis)[^\]]*\]/gi;

function clean(text) {
  return String(text ?? "")
    .replace(LABEL_PAREN, "")
    .replace(LABEL_BRACKET, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

export function adaptationCard(adaptation) {
  const a = adaptation ?? {};
  const change = clean(a.change);
  const rationale = clean(a.rationale);
  const effect = clean(a.expected_effect);
  const risk = clean(a.risk);
  // the change leads; with no change, the rationale leads and is not repeated as the "why"
  const lead = change || rationale;
  const why = change ? rationale : "";
  if (!lead && !effect && !risk) return null;
  return { lead, why, effect, risk };
}
