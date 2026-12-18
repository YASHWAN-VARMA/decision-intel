# Submission, final

Delphic: an adaptive decision-intelligence app that predicts what happens when a policy or business
decision is made, and gets better when the real outcome is recorded. One page, ready to paste.

## The repository

https://github.com/YASHWAN-VARMA/decision-intel — branch `main`, commit `f57bea4`.

## The four published pages

| Page | Link |
|---|---|
| Article: why historical analogy fails in policy | https://files.instinct.com/uogeve18u8ef-why-historical-analogy-fails-in-policy |
| Social post: the post for LinkedIn | https://files.instinct.com/xswomfnf7oft-praxis-the-post-for-linkedin-and |
| Demo script, 75 seconds | https://files.instinct.com/4klndi9ea4et-praxis-demo-script-75-seconds |
| How the app uses Hindsight memory | https://files.instinct.com/k93njtcg46ff-how-praxis-uses-hindsight-memory |

## The video

`<video link — Yash to fill>`

## Run it

```bash
./start.sh
```
Starts Hindsight's memory service, then the app, and prints the URL and a health line. It needs a Gemini key
in `.env` (the app) and `.hindsight.env` (the memory service); nothing else. On a 2 GB machine start Hindsight
first, which `start.sh` does. `./stop.sh` stops both.

## The demo numbers

One scenario, `sc-11cafa0f81`, commit `c6f9075`:

| Run | Confidence | Baseline | Memories | Cases | Guidance |
|---|---|---|---|---|---|
| First analysis, cold bank | 53% | 37% | 4 | 3 | none |
| Analysed again after the London outcome | 66% | 36% | 7 | 3 | 913 characters, naming the decision, London and the Transport for London report |
| Same scenario, memory off | 27% | 27% | 0 | 0 | none |

The memory-off run equals its own baseline exactly: with no case, no lesson and no reflection, the
prediction falls back to the prior. The gap between 66% and 27% is what the memory layer contributes.

## The held-out evaluation

Twenty-four cases, drawn and rewritten before any run, each scored against the recorded outcome by a rule
fixed in advance.

- **Direction of the main affected group: 11 of 24.** That is not better than chance (one-sided p 0.42 for
  eleven or fewer), and the sixteen cases added after the first eight scored worse than the first eight,
  6 of 16 against 5 of 8.
- **Recorded losers named: 14 of 15.** This is what does hold up.
- **The app's own stated direction: 18 of 24.** Post hoc: the field was added after the first three runs and
  no rule was pre-registered against it, so it is not the headline.
- **One case is not blind:** `in-mgnrega-2005` has a twin in the retrieval corpus. It is flagged, and the
  result is 10 of 23 without it.
- All twenty-four are historical and well documented, so the model may know them from training.

Every number is re-derivable from `eval/` (`score_table-ext.json`, `ratings-ext.json`, `runs-ext/`,
`PREREGISTRATION-EXTENSION.md`).

## How Hindsight is used

Hindsight is the persistent memory, not a vector store bolted on:

- **Retained:** the 68 curated cases as documents in a case bank; every verified outcome as a lesson in a
  lessons bank; every analysis as a scenario memory; every reflection as a guidance document.
- **Recalled:** each analysis reads the banks and cites what it used by memory id and source in the
  evolution view, so a reader can see which memory moved which part of the prediction.
- **Learned:** recording a verified outcome retains the lesson, then Hindsight reflects over the lessons
  bank and returns guidance for the next decision of that kind. That guidance is stored, carried into the
  next analysis as its own labelled block, and shown as a GUIDANCE card apart from any cited case.
- **Proven:** the memory-off run is a real ablation, not a mocked answer. No bank is queried, no case is
  retrieved, no reflection is read, and it lands exactly on its own baseline.

## What is not built

Authentication, multi-user isolation and streaming progress. The held-out direction call is at chance on
twenty-four cases, and the submission says so rather than quoting the earlier 5 of 8.
