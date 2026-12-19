# Held-out prediction evaluation

Does Delphic predict what actually happened? Eight cases from the case base were held out, rewritten
as decisions as they looked before the choice was made, analysed once each, and scored against the
recorded outcome by a rule fixed before the first model call.

| Run | Commit | Direction | Loser overlap | One benefit and one disadvantage |
| --- | --- | --- | --- | --- |
| 1 | c568686 | 5 of 8 | 5 of 7 | 21 of 24 |
| 2 | 37bf099 | 5 of 8 | 6 of 7 | 19 of 24 |
| 3 | b22469e | 5 of 8 | 7 of 7 | 25 of 39 |

Direction is the pre-registered headline: does the forecast's net effect on the case's main affected
group match the recorded outcome. It did not move across the three runs; the composition of the five
did (run 3 gains the bank's customers and loses Kurzarbeit's skilled workers). Loser overlap and the
hedging count both improved. From run 3 the app also states its own `net_direction` per group, which
matched the record in 7 of 8 cases; the blind rater was written before that field existed and does not
see it, so the headline stays on the rater.

A mechanical cross-check scores 1 of 8, because 21 of the 24 group entries carry exactly one benefit
and one disadvantage: the app states both sides for almost every group, so the headline number reads
emphasis as much as forecast. That is a property of the output format, not a second opinion on the
forecast.

## Files

| File | What it holds |
| --- | --- |
| `PREREGISTRATION.md` | The selection rule, the scenario-construction rule, the scoring rule and the run configuration, written before the first call. Do not edit it after a run. |
| `scenarios.json` | The eight scenarios (title, decision, context), plus each case's main affected group, recorded direction, recorded outcome and recorded losers. Frozen before the first run. |
| `cases_heldout.jsonl` | The corpus each run retrieves from: the full case base minus the eight. |
| `matching.json` | Which predicted entry denotes the case's main affected group, and which predicted group denotes each recorded loser. Judgement, written once, applied to every run. |
| `run_eval.py` | Runs the app's own pipeline on the eight scenarios and writes the analyses. |
| `rate.py` | The blind direction rater: one call per group entry, seeing only that entry, never the outcome. |
| `score.py` | Applies the pre-registered rule to a run and writes `score_table*.json`. |
| `TRANSFER-EXPERIMENT.md` | Whether a lesson learned from one decision moves a different decision: five cross-city and cross-domain pairs, each analysed with memory off and on. States the rule before the results, publishes what ran and what did not, and records the retrieval gate that decides whether a lesson can transfer at all. |
| `run_transfer.py` | Runs those pairs through the app's own pipeline and writes `transfer/<pair>.json`. |
| `runs/`, `ratings.json`, `score_table.json` | Run 1's analyses, ratings and score. Each later run writes `runs-<label>/`, `ratings-<label>.json`, `score_table-<label>.json` and, where actor names moved, `matching-<label>.json`. |

## Reproduce

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...            # or EVAL_KEY_FILE=/path/to/key
python3 eval/run_eval.py             # eight analyses, ~12 s between provider calls
python3 eval/rate.py                 # 24 blind ratings, same pacing
python3 eval/score.py                # prints the aggregate, writes score_table.json
```

A second run after a code change: `python3 eval/run_eval.py --label run2`, then `rate.py --label run2`,
then `score.py --label run2`. Scenarios, corpus, prompts, matching and the rule stay untouched between
runs; only the code under test changes.

Run configuration: Gemini `gemini-3.5-flash-lite` (the app's default), `LLM_MIN_INTERVAL_S=12`,
`MEMORY_BACKEND=dev` with an empty store (a cold run: no prior analyses, no lessons), one case at a
time, fresh database per label.

## Provenance and one known leak

The held-out snapshot was taken from the 71-entry dataset of 18 Dec 2026. The dataset has since merged
three duplicate records (MGNREGA, London congestion charge, Stockholm congestion charge) and now holds 68
distinct decisions. The surviving ids are `in-mgnrega-2005`, `uk-london-congestion-charge-2003` and
`se-stockholm-congestion-2006`; `ind-mngrega-2005`, `gbr-congestion-charge-2003` and
`swe-stockholm-congestion-2006` no longer exist in the live dataset but are still referenced by the
frozen snapshot, which is deliberately not updated so the four runs stay comparable. A score table row
naming one of those three ids therefore refers to a case the current dataset no longer carries.

The snapshot contains both MGNREGA entries, `in-mgnrega-2005` and `ind-mgnrega-2005`. Neither was held
out in runs 1 to 3, so those numbers are unaffected. The extension holds out `in-mgnrega-2005`, and its
twin stays in the 47-case retrieval corpus (the frozen snapshot keeps it even though the live dataset is
deleting it): the corpus contains the same decision with its recorded outcome. That case's result therefore cannot be read as a blind prediction. It is kept in the extended
set and flagged, and the extended number is also reported without it, because dropping a case after
seeing its result would be worse than disclosing it. No other held-out case has a close relative in the
corpus: the nearest by title-and-decision overlap are France's 35-hour week against South Korea's
52-hour week (0.31) and Kellogg's six-hour day against Gothenburg's six-hour trial (0.25), both different
countries and different decisions, which is ordinary analogue retrieval rather than an answer in the
corpus.

## What the number does and does not show

It shows that on eight cases drawn from its own corpus, with the answers withheld, the app's forecast
about the main affected group matched the recorded direction five times. It does not show that the app
predicts decisions it has not seen: all eight are historical and well documented, so the model may know
them from training. Eight cases support no significance claim. Nothing here tests calibration.

Two failure modes are worth more than the aggregate:

- **A group can fall off the panel.** In 2 of 8 cases the impact panel carried no entry for the group the
  outcome is about (customers at the bank, investors in the startup). The understand stage names three
  actors and the impact stage copies them.
- **The output rarely commits.** 21 of 24 group entries carry exactly one benefit and one disadvantage,
  so direction has to be read from emphasis rather than from what the entry lists.

## Memory transfer

`TRANSFER-EXPERIMENT.md` is a separate, smaller experiment: not whether the app predicts the held-out
cases, but whether a lesson retained from one decision changes the call on a different one. Its finding so
far is negative and mechanical, and it is published there rather than in the README: the app admits a
verified lesson only when its text shares at least three non-stopword words with the decision, which
refused three of the five hand-picked pairs before any model was called.
