# Held-out prediction evaluation: rule and cases, fixed before any run

Written 2026-12-18 09:03 IST, before the first analysis call. Nothing in this file, in
`scenarios.json`, in the corpus or in the prompts is changed after a result is seen.

## What is being measured

Does Delphic's prediction about a decision, made from the situation as it looked before the
decision, match what the case record says actually happened? Eight cases, drawn once from
`backend/app/dataset/cases.jsonl`, run once each.

## Held-out selection rule (applied before any run)

1. `evidence_quality == "high"`.
2. The `documented_outcomes` state a direction on a named group, not just a description.
3. One case per domain, to spread the set: consumption regulation, organisational incentives,
   labour-market policy, agricultural input policy, startup strategy, education policy, housing
   regulation, environmental regulation.
4. No case whose twin is also in the corpus (the corpus contains duplicate pairs for London
   congestion charging, Stockholm congestion charging and MGNREGA; none of the eight chosen has a
   duplicate or a near-duplicate post-mortem in the corpus).

Selection was made by reading `documented_outcomes` (the scorer must know the answer to score it);
no analysis was run first.

## Withholding

Every run uses a corpus of 63 cases: the full 71 minus the eight held out, for all eight runs, so
no run can retrieve any of the eight answers. Retrieval over the remaining 63 is unchanged.

## Scenario construction rule

Each scenario is built from the case's `context`, `circumstances`, `groups`, `decision` and
`objectives` only, rewritten in the present tense as a live proposal. Excluded: `documented_outcomes`,
`success_factors`, `failure_factors`, `transferable_mechanisms`, `contextual_limitations`,
`evidence_note`, `tags`, and the case title. The affected groups are named in the scenario, because
a decision-maker knows who the decision touches, and it makes group matching mechanical.

## Scoring rule

Per case, fixed in `scenarios.json` before the run:

- **Main affected group (M)** and **recorded direction (D)** in {favourable, unfavourable, mixed},
  read off `documented_outcomes` for M.
- **Recorded losers (L)**: groups the outcome shows worse off, listed explicitly.

After the run, from the analysis payload:

1. **Group match.** The `prediction.impacts[]` entry whose `group` denotes M. No entry → the case is
   a miss and is recorded as `no group match`.
2. **Predicted direction.** The primary label is a blind rater call: one model call, temperature 0,
   which sees only that group's impact entry (benefits, disadvantages, direct, indirect, short_term,
   long_term, behavioural_responses) and returns `favourable | unfavourable | mixed` plus one line of
   reasoning. It never sees the recorded outcome. Rule given to it: label the net direction the entry
   states for that group; `mixed` only when the entry states a genuine two-sided effect with no
   dominant sign. The same rater prompt is used for all eight.
   Cross-check, recorded alongside: the mechanical label from bullet counts, favourable if
   benefits > disadvantages, unfavourable if disadvantages > benefits, mixed if equal.
3. **Hit** if the blind-rater direction equals D. Aggregate = hits / 8.
4. **Loser overlap.** Predicted losers = groups whose entry the blind rater labels unfavourable or
   mixed-with-at-least-one-disadvantage (taken from the same eight rater calls, which label every
   group's entry). Overlap = at least one recorded loser among the predicted losers. Aggregate =
   cases with overlap / cases that have a recorded loser.

## Rules against tuning

- The scenario text, corpus, prompts, model, temperature and this rule are frozen before the first call.
- A case is not re-run with a changed scenario. A run that fails technically (provider error, degraded
  stage) is retried as the same run with the same inputs; the retry is logged.
- No case is dropped after its result is seen. If a case turns out to be unscoreable, it is reported
  as unscoreable with the reason, counted as a miss in the headline, and also excluded in a second
  figure.
- Ambiguity in D is recorded per case with the alternative reading and its effect on the total.

## Run configuration (fixed)

Provider Gemini, model `gemini-3.5-flash-lite` (the app's own default), `LLM_MIN_INTERVAL_S=12`
(five calls a minute, under the free tier), one case at a time, fresh database, memory backend the
app's development adapter with an empty store (a cold run: no prior analyses, no lessons). Memory-off
ablation not used. The app's pipeline is called directly, not through the HTTP API, so nothing in the
run depends on the UI.
