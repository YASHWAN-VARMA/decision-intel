# Amendment 2: the full sixteen new cases, superseding amendment 1

Written 2026-12-18 09:57 IST, before any model call of this extension. Amendment 1 cut the extension
from sixteen new cases to eight on a call-budget estimate of about a hundred calls. That estimate was
wrong about the limit: the provider's daily cap is 500 requests for this model, not 100. The budget is
therefore raised back to sixteen before anything has been run.

**No call of this extension has been made at the time of writing.** No result exists to react to, and
nothing here is a change made after seeing one. Amendment 1 is superseded; it stays on file as the
record of what was decided and when.

## What stands

- The sixteen cases fixed by the mechanical rule in `PREREGISTRATION-EXTENSION.md`: one per exact
  domain, domains alphabetically, lowest `case_id` within a domain.
- The scenarios (written 09:53:58, pre-decision fields only) and the recorded directions and losers
  (written 09:54:05, from `documented_outcomes`, after the list was fixed).
- Scenario construction, the scoring rule, the blind-rater prompt and blindness, the model, the pacing,
  and the corpus rule: the 71-case base minus all twenty-four held out, 47 cases, so every case under
  test stays withheld.

## The extended sample

Twenty-four held-out cases: the original eight of runs 1 to 3 plus these sixteen. The extended number
is reported beside the original 5 of 8, with the original eight and the new sixteen shown separately so
both are visible. The app's own `net_direction` stays a separate reported figure, not the headline.

## Run discipline

- Demo work on the same key comes first. The extension does not start until main says the demo is clear,
  even after the daily reset.
- Hard stop at 250 calls for the extension. If it approaches that, stop and report what is done rather
  than finishing the set.
- The first 429 stops the run and is reported; no retrying through the cap.
- A case interrupted mid-analysis is re-run from scratch and the interruption is reported.
- No case is dropped after its result is seen, and no case is swapped for another.
