# Extension to 24 held-out cases: rule fixed before any of the new cases was read

Written 2026-12-18 09:54 IST, before any analysis of a new case and before reading any of their
`documented_outcomes`. The eight cases of runs 1 to 3 and their results are untouched.

## Why

Eight cases cannot separate a real direction call from chance. This extends the held-out set to
twenty-four: the original eight plus sixteen new ones, drawn from the same case base, scored with the
same rule, and reported beside the original number rather than replacing it.

## Selection rule, fixed before looking

Pool: the 63 cases in `eval/cases_heldout.jsonl` (the 71-case base minus the eight already used).

1. **Eligibility, mechanical.** `evidence_quality == "high"`; non-empty `context` and `decision`; at
   least three `groups`; at least one `documented_outcomes` entry. No reading of the outcomes was
   needed for this test.
2. **Duplicates removed.** Four eligible cases restate a case already in the base and would let a run
   retrieve the answer as a twin: `gbr-congestion-charge-2003` (twins `uk-london-congestion-charge-2003`),
   `swe-stockholm-congestion-2006` (twins `se-stockholm-congestion-2006`), `ind-mgnrega-2005` (twins
   `in-mgnrega-2005`) and `us-quibi-pricing-lesson-2021` (a post-mortem of `us-quibi-2020`). All four are
   excluded. 33 cases remain eligible.
3. **Order, mechanical.** Group the eligible cases by exact `domain`. Sort the domain strings
   alphabetically. Take one case per domain, the lowest `case_id` in that domain, in that order, until
   sixteen are taken. No domain repeats, so a domain with eight eligible cases contributes one.
4. **Result**, fixed by that procedure before any outcome was read:

   `cn-household-responsibility-1978`, `in-operation-flood-1970`, `in-green-revolution-punjab-1966`,
   `us-401k-auto-enrolment-2000`, `usa-prohibition-1920`, `vn-doi-moi-1986`, `id-inpres-schools-1973`,
   `aus-compulsory-voting-1924`, `in-mgnrega-2005`, `mex-sugar-tax-2014`, `th-uhc-2002`,
   `us-nummi-1984`, `us-kellogg-six-hour-1930`, `ind-demonetisation-2016`, `fr-35-hour-week-1998`,
   `in-pulse-polio-1994`.

5. **Unusable cases.** A case is unscoreable if its `documented_outcomes` name no direction for any
   group. Such a case is reported with the reason before the rest are scored, counted as a miss in the
   headline, and excluded in a second figure. No case is swapped for another, and the sixteen stand.

## What is held fixed

Scenario construction, the scoring rule, the blind-rater prompt, the rater's blindness, the model,
the pacing and the matching procedure are exactly those of runs 1 to 3, recorded in
`PREREGISTRATION.md` and `matching*.json`. Nothing about the original eight changes.

## What differs, and only this

- **Corpus.** Each extension run retrieves from the 71-case base minus all twenty-four held out: 47
  cases. The original eight are withheld here too, so no run can retrieve any held-out answer.
- **Recorded labels.** Written after the sixteen were fixed, from `documented_outcomes` only, before
  any analysis was run.
- **Reporting.** The extended set is reported as its own number beside the original 5 of 8, and the
  app's own `net_direction` is reported as a separate figure, not as the headline.
