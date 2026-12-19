# Transfer experiment: does a lesson move a different decision the right way?

The demo shows one lesson, from one recorded outcome, moving one prediction. This experiment asks whether
that works when the lesson and the decision are not the same episode: a lesson learned from case A, then a
different decision B, in a different city or a different domain, where the lesson genuinely applies.

## The question, stated before any run

For each pair, does giving the analysis of B the lesson from A move the app's predicted direction for B's
main affected group **toward what actually happened in B**, compared with the identical analysis of B with
memory switched off?

## The rule, fixed before the first call

1. **Pairs.** Five pairs, chosen by hand before any run, each a lesson from one documented case and a target
   decision in a different country, and in three of the five a different domain. The target decisions and
   their recorded directions are the extension set already frozen in `eval/scenarios-ext.json`, so nothing
   about the target was chosen after seeing a result.
2. **What "the lesson" is.** The source case's own documented outcomes, joined, with its first source's
   title and year. It is retained through the app's normal path (`Pipeline.remember_lesson`), the same call
   the app makes when a verified outcome is recorded, including its reflection.
3. **Isolation.** Before each pair, the lessons bank and the scenarios bank are cleared, so the only lesson
   available to B is the one just learned from A. The case bank is left as it is in normal use.
4. **Two runs, identical inputs.** The same scenario object for B is analysed twice: once with
   `memory_off=True` (the app's own ablation: no case base, no lesson bank, no reflection) and once with
   memory on. Same model, same prompts, same pacing.
5. **Predicted direction.** The app's own `net_direction` on the impact whose group best matches the
   target's recorded main affected group by word overlap. No human reads the prediction.
6. **Hit.** A run hits when that direction equals the recorded direction for B's main group
   (`favourable`, `unfavourable` or `mixed`). The app's own vocabulary is mapped onto those three:
   `net_positive` counts as favourable, `net_negative` as unfavourable, `mixed` as mixed. This is the
   app's own direction call, not the frozen judge in `eval/rate.py`, which is a different and stricter
   rule; where the two disagree the judge is the one the held-out score uses, so the aggregate below is
   a proxy for it, not a substitute.
7. **Reported per pair:** the off direction, the on direction, the recorded direction, whether each run hit,
   whether the lesson was cited in the on run (a memory ref whose text begins "Verified outcome"), the
   confidence and its baseline in each run, and the stage list.
8. **Aggregate:** hits with memory off, hits with memory on, pairs that moved toward the recorded direction
   (off missed, on hit), pairs that moved away (off hit, on missed), and how many on runs cited the lesson.
   Split by same-domain and cross-domain pairs.
9. **Null results are published.** If the lesson does not move the direction, or moves it the wrong way,
   that is the finding and it is reported with the same weight as a positive one.

## The pairs

| id | lesson from (A) | target decision (B) | why the lesson applies |
|---|---|---|---|
| london-to-sugar-tax | London congestion charge, 2003 | Mexico's sugary-drink tax, 2014 | a price on the behaviour cut it, and the harm predicted for the taxed market did not appear |
| hoy-to-demonetisation | Mexico City's Hoy No Circula, 1989 | India's demonetisation, 2016 | a blunt overnight restriction is gamed, and the people it targets absorb the damage |
| kurzarbeit-to-35-hour | Germany's short-time work, 2008 | France's 35-hour week, 1998 | working-time rules land differently depending on whether employers adjust hours or headcount |
| flood-to-uhc | India's Operation Flood dairy cooperatives, 1970 | Thailand's universal health coverage, 2002 | delivery through trusted local institutions is what reaches informal workers |
| basic-income-to-mgnrega | Finland's basic income experiment, 2017 | India's MGNREGA, 2005 | a cash-like guarantee raises welfare more than it changes employment |

Three of the five cross domains (transport pricing to public health; transport restriction to monetary
policy; agricultural marketing to health financing). All five cross countries.

## Results

Run on 19 December 2026, live Hindsight, `gemini-3.5-flash-lite`, the 68-case dataset.

### Did the lesson reach the decision at all?

This check came after the first run, not before it: it is deterministic, needs no model calls, and it
uses the app's own tokeniser and its own gate. `Pipeline._verified_lessons` keeps a lesson only when its
text shares at least three non-stopword tokens with the decision query, and keeps at most two lessons.

| pair | shared words | reaches B? |
|---|---|---|
| london-to-sugar-tax | 1 (`people`) | no |
| hoy-to-demonetisation | 2 (`circulation`, `high`) | no |
| kurzarbeit-to-35-hour | 6 (`cost`, `firms`, `protected`, `time`, `unemployment`, `work`) | yes |
| flood-to-uhc | 3 (`households`, `public`, `through`) | yes |
| basic-income-to-mgnrega | 2 (`scheme`, `small`) | no |

Three of the five pairs cannot transfer in this build for a mechanical reason: the lesson never enters the
context. That is a property of the retrieval gate, not of the lesson.

### The one pair that ran end to end

`london-to-sugar-tax`: the congestion charge's outcome, then Mexico's 2014 sugary-drink tax.

| run | direction for low-income households | confidence | baseline | memories | cases | lesson cited |
|---|---|---|---|---|---|---|
| memory off | net_negative | 0.35 | 0.35 | 0 | 0 | — |
| memory on | net_negative | 0.52 | 0.36 | 0 | 3 | no |

The target's recorded direction for its main group is `favourable`. Both runs missed, in the same
direction, and the on run retrieved no memory at all: the lesson was retained in the lessons bank (its
guidance document is 1,067 characters) and then excluded by the three-word gate. So this pair measures
what the case base does on its own, not what the lesson does.

### What is outstanding

`kurzarbeit-to-35-hour` and `flood-to-uhc` clear the gate and are the only two pairs that would actually
test transfer. Their runs were started and did not finish: Hindsight, the memory service the app talks to,
runs on the same 2 GB machine as the analysis and died twice mid-run (retain succeeded, then the lesson
read failed with a refused connection, then the service was gone). Both pairs are therefore unscored.
No transfer claim is made in either direction. The honest state of the aggregate is: one pair run, zero
pairs that actually carried the lesson, two pairs blocked by the memory service, two pairs that cannot
carry it under the current gate.

## The fix this points at, not attempted

The gate should admit a lesson on either signal, not only on word overlap: the token test it uses now, or a
shared mechanism slug. Cases would carry a small controlled vocabulary of mechanisms (`price-elasticity`,
`gaming-of-a-blunt-rule`, `delivery-through-local-institutions`), a lesson would inherit the slugs of the case
it was learned from, and a decision would be matched on the slugs the retriever already infers for it. That
admits the London lesson into the sugar-tax decision on `price-elasticity` even though the two share almost
no words, without widening the gate for everything. It is deliberately not attempted here: it changes what
the demo's own analysis retrieves, and therefore every frozen number the README and the video quote.

## What it does and does not show

The measurement that matters is the one the outstanding runs would produce. As it stands this experiment
has shown something narrower but real: the retrieval gate, not the lesson's content, decides whether a
lesson transfers at all, and on hand-picked cross-domain pairs it refused three of five. Once those two
runs land, the experiment shows whether a lesson that does reach the context changes the direction call
on a decision it was not learned from. It does not show that the app
generalises: five pairs chosen by hand are a demonstration, not a sample, and the pairs were picked because
the transfer looked plausible to a human, which is the friendliest possible selection. It also cannot
separate the lesson's effect from the reflection the same call produces, because the app's path produces
both together. A null result here would mean the mechanism does not work even on hand-picked pairs, which
is the strongest form of a negative finding; a positive result means the mechanism works on friendly cases
and says nothing yet about unfriendly ones.

## Reproduce

```bash
cd /workspace/decision-intel
python3 eval/run_transfer.py            # all pairs, writes eval/transfer/<pair>.json
python3 eval/run_transfer.py london-to-sugar-tax
```
Needs Hindsight running on `http://127.0.0.1:8888` and a Gemini key, the same two things the app needs.
