# Amendment 1 to the extension: eight new cases, not sixteen

Written 2026-12-18 09:56 IST, before any model call on any new case and before any run of the
extension. The sixteen were already fixed by the rule in `PREREGISTRATION-EXTENSION.md`; this
amendment narrows the set for one reason only: the provider key's daily quota.

## Why

`gemini-3.5-flash-lite` is capped at 500 requests a day per key, and the key is shared with the demo
work. A sixteen-case extension costs about 64 analysis calls (four a case) plus about 70 blind-rating
calls, roughly 134 in total, which is more than the budget available and would put the live demo at
risk. An eight-case extension costs about 32 analysis calls plus about 40 rating calls, roughly 72,
leaving headroom for retries.

## What changes

The new cases are the first eight of the sixteen, in the order the original rule produced. No case is
chosen or dropped on any ground other than its position in that order:

1. `cn-household-responsibility-1978`
2. `in-operation-flood-1970`
3. `in-green-revolution-punjab-1966`
4. `us-401k-auto-enrolment-2000`
5. `usa-prohibition-1920`
6. `vn-doi-moi-1986`
7. `id-inpres-schools-1973`
8. `aus-compulsory-voting-1924`

The other eight (`in-mgnrega-2005`, `mex-sugar-tax-2014`, `th-uhc-2002`, `us-nummi-1984`,
`us-kellogg-six-hour-1930`, `ind-demonetisation-2016`, `fr-35-hour-week-1998`, `in-pulse-polio-1994`)
are reserved, not dropped for cause. Their scenarios and recorded labels are already written and stay
on file; they can be run after a later reset without touching anything else.

## What does not change

Selection rule, eligibility, duplicate handling, ordering, scenario construction, the scoring rule, the
blind-rater prompt and blindness, the model, the pacing, and the corpus rule (every held-out case
withheld). The extended sample becomes sixteen: the original eight plus these eight.

Scenarios for all sixteen were written at 09:53:58 from pre-decision fields only; the recorded
directions and losers were written at 09:54:05 from `documented_outcomes`, after the selection was
fixed. Both timestamps precede every model call of this extension.
