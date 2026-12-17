import { test } from "node:test";
import assert from "node:assert/strict";
import { adaptationCard } from "../src/adaptation.mjs";

test("an empty change leads with the rationale and does not print a bare Why label", () => {
  const card = adaptationCard({ change: "", rationale: "Mitigates political risk.", expected_effect: "", risk: "" });
  assert.equal(card.lead, "Mitigates political risk.");
  assert.equal(card.why, "");
});

test("a normal adaptation keeps its change as the lead and its rationale as the why", () => {
  const card = adaptationCard({ change: "Earmark the revenue.", rationale: "Buys political cover.", risk: "Slow." });
  assert.equal(card.lead, "Earmark the revenue.");
  assert.equal(card.why, "Buys political cover.");
});

test("an adaptation with no text at all produces no card", () => {
  assert.equal(adaptationCard({ change: "  ", rationale: "", expected_effect: "", risk: "" }), null);
  assert.equal(adaptationCard({}), null);
  assert.equal(adaptationCard(null), null);
});

test("an evidence label is stripped and cannot be the whole lead", () => {
  const card = adaptationCard({ change: "(verified)", rationale: "Learned from Singapore.", risk: "" });
  assert.equal(card.lead, "Learned from Singapore.");
  assert.equal(card.why, "");
});
