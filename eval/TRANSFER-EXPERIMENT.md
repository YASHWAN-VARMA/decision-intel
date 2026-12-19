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
   (`favourable`, `unfavourable` or `mixed`), exactly as the held-out scorer treats direction.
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

## What it does and does not show

It shows whether one lesson, retained through the app's own path and recalled without a hand-written
prompt, changes the direction call on a decision it was not learned from. It does not show that the app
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
