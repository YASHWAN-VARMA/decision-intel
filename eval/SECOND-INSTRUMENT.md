# Second instrument: the app's own stated direction

Written 2026-12-18 14:47 IST, before the per-case table for this instrument was produced. No case is
re-run, the blind rater is unchanged, and the primary figure stays the blind rater's.

## What it measures, and what it is not

The app's impact stage now states a `net_direction` for every affected group (`net_positive`,
`net_negative`, `mixed`) with a one-line reason. This instrument scores that claim for the case's
pre-registered main affected group against the recorded outcome.

It is **not an independent reading**. It is the app grading its own sentence, so it can be right where
a reader of its two bullet lists would say "mixed", and it can be wrong where the app commits and the
record says the effect was two-sided. It exists because the first instrument may be measuring the
output format rather than the forecast, and a second, cheaper check on the same runs is worth having.

## The rule, fixed here

- Unit: the entry whose group denotes the case's pre-registered main affected group, the same entry the
  blind rater scores.
- Mapping: `net_positive` → favourable, `net_negative` → unfavourable, `mixed` → mixed.
- Hit: the mapped label equals the recorded direction. Miss otherwise.
- No entry for the group, or an entry with no `net_direction`: recorded as **no claim** and counted as a
  miss in the headline, with the count of no-claim cases reported separately.
- Scope: all twenty-four held-out cases. For the original eight the field exists in the run 3 outputs;
  for the sixteen new cases, in the extension outputs. Nothing is re-run to obtain it.

## Disclosure

This is a post-hoc instrument, and the rule is written after the fact. The field was added to the app in
commit `37bf099`, after runs 1 to 3 were designed; the blind-rater rule predates it and could not see it.
The agreement figure had already been computed as a side number in earlier reporting before this file was
written, so this file fixes the mapping and the missing-claim rule for the per-case table rather than
pretending to predict a number already seen. The blind-rater figure (11 of 24) remains the primary
number; this one is reported beside it, labelled as the app's own claim.

## Result

18 of 24 for the app's own stated direction, against 11 of 24 for the blind rater. Where the rater said
mixed and the app committed, the app was right in 8 of 9 cases; the exception is Berlin's rent freeze,
where the app said net positive and the record is mixed.
