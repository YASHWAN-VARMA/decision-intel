# Delphic — decision intelligence for policy work

Delphic is built for the person in a minister's office, a city administration or a campaign team who has to
recommend a policy on thin evidence, and defend it in a room where someone will ask what it is based on and
what happened last time it was tried somewhere else.

The name is the argument. The Delphic oracle answered in ambiguities, so this reports a confidence rather than
a verdict: a number, the components behind it, and the baseline it has to beat. **That number is the system's own
assessment of its evidence** - how much of the case is verified against a cited source, how well the precedents
support the call, how much of the situation is characterised - **not a calibrated probability that the policy
will succeed.** Nothing in this repository has been calibrated against outcomes of decisions it made, so it
should not be read as one, and the UI labels it "confidence" for that reason, never "probability". You describe
the decision and the client's circumstances; Delphic retrieves the
documented cases that share its causal mechanism, says which parts of the comparison transfer and which do
not, and predicts what each affected group is likely to do. Memory is the spine: every analysis is retrieved
memory plus new evidence, and the evolution view names the exact memory that moved the call.

## Check this yourself

A fresh clone needs one thing this repository does not have: a Gemini key. Put it in `.env` as
`GEMINI_API_KEY=...` and in `.hindsight.env` as `HINDSIGHT_API_LLM_API_KEY=...` (one key can serve both).
Everything below then runs as written; the ids are the ones this section was run against, and `./start.sh`
prints the scenario URL it opened.

```bash
./start.sh
```

```
== 5/7 starting the memory service on http://127.0.0.1:8888
   ok   memory service healthy after 118s (pid 1882)

== 6/7 starting the app on http://127.0.0.1:8010
   ok   the app answers after 12s (pid 2113)

== 7/7 ready

Delphic is running.
URL:     http://127.0.0.1:8010/?scenario=sc-0a4e921656
health:  memory hindsight | reachable True | probe live | model gemini-3.5-flash-lite | cases 71 | commit 6bcaea3
```

```bash
curl -s localhost:8010/api/health | jq -c '{commit, mem: .memory.backend, reachable: .memory.reachable, probe: .memory.probe, cases}'
```

```
{"commit":"6bcaea3","mem":"hindsight","reachable":true,"probe":"live","cases":71}
```

Both captures are from commit `6bcaea3`, when the base held 71 cases. Three duplicate records have since been
merged, so a fresh run at the current commit prints `cases 68`.

```bash
curl -s localhost:8010/api/scenarios/sc-11cafa0f81/analyses | jq -c '.[] | {version, confidence: .prediction.confidence, baseline: .prediction.confidence_baseline, lessons: .prediction.confidence_components.verified_lessons, memories: (.memory_refs|length), ablation}'
```

```
{"version":1,"confidence":0.53,"baseline":0.37,"lessons":0,"memories":4,"ablation":""}
{"version":2,"confidence":0.66,"baseline":0.36,"lessons":0.75,"memories":7,"ablation":""}
{"version":3,"confidence":0.27,"baseline":0.27,"lessons":0,"memories":0,"ablation":"memory-off"}
```

Measured on 18 December 2026 on scenario `sc-11cafa0f81`, commit `c6f9075`. Version 1 is the scenario on a
cold bank, before any outcome was recorded; version 2 is the same scenario after the verified outcome:
`lessons` goes 0 to 0.75 on the same decision, and the guidance card goes from empty to 913 characters, opening
with the decision, the place and the report it came from.
The third row is the memory-off comparison, and `ablation: "memory-off"` is the field that keeps it out of
the scenario bank so it can never be recalled by a later run.

```bash
curl -s localhost:8010/api/scenarios/sc-d50f4775d6/analyses | jq -c '.[0] | {version, confidence: .prediction.confidence, lessons: .prediction.confidence_components.verified_lessons, memories: (.memory_refs|length), cited: [.memory_refs[] | select((.source // "") | test("London"; "i")) | .source]}'
```

```
{"version":1,"confidence":0.31,"lessons":0.75,"memories":7,"cited":["Transport for London congestion charging monitoring report, 2004"]}
```

A different decision on the same bank: a low-emission zone in a different city, not a cordon, and the
London lesson is the one it cites.

```bash
./stop.sh
```

```
ports 8010 and 8888 are free
stopped.
```

## The claim, measured

Memory is not a feature bolted on beside the prediction; it is where the prediction comes from. The
comparison below is the same scenario and the same constraint run twice, with one difference.

![Memory on against memory off, and the five-step path](docs/screenshots/11-ablation-and-path.png)

| | Memory on | Memory off |
|---|---|---|
| Banks queried | case, lesson and scenario banks | none at all, and no stored reflection |
| Cases retrieved | 3 | 0 |
| Memories cited | 7 | 0 |
| Confidence | 66% | 27% |
| The baseline it is scored against | 36% | 27% |

Measured on 18 December 2026 on scenario `sc-11cafa0f81`, commit `c6f9075`; the paragraph below gives all
three runs in full.

Measured on 18 December 2026 against a cold bank: the curated cases retained, and the lesson, scenario and
notes banks emptied, so the first prediction had no lessons of its own to draw on. The first analysis came back at
0.53 against a 0.37 baseline, with four memories cited and no guidance. Recording the verified outcome (traffic
into the zone down 21 percent, bus journey times down 12 percent, retail sales unchanged, from the Transport for
London congestion charging monitoring report, 2004) wrote its memories and a 913-character reflection. The same
scenario analysed again came back at 0.66 against a 0.36 baseline, seven memories cited, the verified-lessons
component at 0.75, that reflection carried in. The memory-off run, on the same scenario and the same constraint
with every bank switched off and the stored reflection withheld as well, scored 0.27, which is exactly its own
baseline of 0.27, with no memories, no cases and no guidance. That equality is the point worth quoting: a run with no comparable case and no
lesson to consult falls back to the prior, so the gap between the two numbers is the memory layer's own
contribution rather than a difference in how the model was asked.

A reflection is memory, so the ablation does not receive it either: without that condition the memory-off run still
carried the guidance block, which is the one thing it is meant to be without. An ablation run is never written to the
scenario bank, so a prediction made without memory can never be recalled by a later run that has it (the analysis is still stored for display and carries `ablation: "memory-off"`). The
memory-off figure does move between runs, because it is the model's own claim about a situation it has no precedent
for; runs on an earlier, warm bank produced 0.15, 0.24, 0.32 and 0.36 as well as this one. The direction and the counts
have held every time: memory on cites memories and cases, memory off cites none of either, and memory on scores
above it. Quote the pair as a direction, and take the numbers off the screen you are showing.

## Deploying it

`deploy/DEPLOY.md` has the container build, the two boot modes (`live` with Hindsight inside the image,
`recorded` with no key at all), the host I would pick and exactly what it costs on the tier, including
whether a card is required. Short version: one image, one volume at `/data`, the Gemini key only ever as
an environment variable, and a recorded mode that needs no key so a judge can click the whole flow even
if nothing else works.

## See it without a key

```bash
git clone https://github.com/YASHWAN-VARMA/decision-intel.git
cd decision-intel
./scripts/demo.sh
```

One command, no key, no signup, no node: it creates a virtual environment, installs `requirements.txt`,
seeds the recorded two-version analysis, starts the app on the development memory adapter, stores two notes
so the memory panel has something in it, and prints the URL. The recorded run is real output from an earlier
live run of this pipeline, and every screen carrying it says so.

## See it with the real memory service

```bash
./scripts/demo_real.sh
```

The same one command, but on Hindsight itself instead of the development adapter: it checks for `uv`,
installs the memory service into `.hindsight-venv` with Python 3.13, writes `.hindsight.env`, starts it on
embedded Postgres, retains the 68 curated cases into its case bank, starts the app against it, and prints
one line read from `/api/health` saying whether memory is really Hindsight. Safe to re-run: every step
checks before it acts, so an interrupted run continues instead of starting over.

It needs a Gemini key in `.hindsight.env` first, and it will not ask for one at a prompt. On a clean
checkout the first run writes the file and stops, telling you which line to fill in; run it again.
`PORT=9000 ./scripts/demo_real.sh` moves the app, `HINDSIGHT_PORT=8899` moves the memory service.

**If the port is already held, the start is refused, not half-done.** A backend left running from before
a `git pull` keeps answering on 8010 while a second one fails to bind, so the start looks successful and
every answer comes from the old code. Both start scripts call `scripts/port_guard.sh`, which names the
process holding the port and when it started, and stops there:

```
CANNOT START: port 8010 is already in use by pid 1116 (started Thu Dec 17 17:24:08 2026), so the backend cannot start.
Stop it and start again:   kill 1116
Or let this script do it:  REPLACE=1 bash backend.sh
```

`REPLACE=1` stops the holder, says so, and then starts. To confirm what is actually running, `/api/health`
reports the commit the process was started from:

```bash
curl -s http://127.0.0.1:8010/api/health | jq -c '{commit, mem: .memory.backend}'
# {"commit":"af1c982","mem":"hindsight"}
```

If `commit` is older than `git log --oneline -1`, or missing, the process predates your last pull; if `mem`
says `dev`, it started before Hindsight was up and is answering from the labelled development adapter.

**Hindsight can die mid-demo, and the app now says so.** A Hindsight process can exit while its port stays in a
zombie's hands, so the app keeps answering with no memory behind it. `/api/health` probes it on every call rather
than repeating what it found at startup: `"probe":"live"` means the answer came from a check made just now, and
`"reachable":false` with an `error` means it is down. On screen the header dot turns red and a banner reads "Memory
is unreachable, so nothing on this page is being retrieved from it", instead of a green dot over stale data.

```bash
curl -s http://127.0.0.1:8010/api/health | jq -c '{reachable: .memory.reachable, probe: .memory.probe, err: .memory.error}'
# {"reachable":true,"probe":"live","err":null}
```

To bring it back:

```bash
cd <the checkout that holds the memory service>
(setsid nohup bash -c 'set -a; . .hindsight.env; set +a; exec .hindsight-venv/bin/hindsight-api' \
  > /tmp/hindsight.log 2>&1 < /dev/null &)
for i in $(seq 1 20); do sleep 2; [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8888/health)" = 200 ] && break; done
```

It takes about fifteen seconds to answer `/health` again, and the banks survive a restart: nothing has to be
re-ingested. The header returns to green on the next health poll without reloading the page.

![First load: a filled sample scenario and the memory panel](docs/screenshots/10-first-load.png)

![The memory-on against memory-off comparison and the five-step path](docs/screenshots/11-ablation-and-path.png)

| | |
|---|---|
| ![Evidence: the situation, the adaptations and the cases](docs/screenshots/12-evidence.png) | ![The revision: before and after, and the memory behind the change](docs/screenshots/13-evolution.png) |

![Comparable cases, impacts, the confidence with its baseline, and the memory panel](docs/screenshots/14-cases-and-memory.png)

A live run with your own key is the next section.

## What is actually implemented

- **Curated case base** — 68 documented decisions with sources, documented outcomes, success and failure
  factors, transferable mechanisms, limits on transfer, and an evidence-quality grade
  (`backend/app/dataset/cases.jsonl`). Add a case by appending one JSON line. The base is weighted toward
  government and political decisions because that is the demo's subject: 13 of 68 cases are Indian,
  the rest are mostly European, Latin American, African and Australian policy episodes, plus a handful of
  firm-level cases that show the same mechanisms outside government. Every case carries a source with a
  publisher and a year; where no stable public URL was verified the link is left null rather than guessed.
  Three duplicate records were merged on 18 December 2026, so a count quoted before that date is three higher:
  the MGNREGA employment guarantee (`ind-mgnrega-2005` merged into `in-mgnrega-2005`), the London congestion
  charge (`gbr-congestion-charge-2003` merged into `uk-london-congestion-charge-2003`) and the Stockholm
  congestion charge (`swe-stockholm-congestion-2006` merged into `se-stockholm-congestion-2006`). Each
  survivor keeps the other record's sources, mechanisms and groups; the id kept is the one the retrieval
  bench and the unit tests already reference, so nothing was rewritten to fit a deletion.
- **Hybrid retrieval** (`retrieval.py`, `embedder.py`) — three deterministic channels fused by reciprocal
  rank: shared causal mechanisms (weighted by how rare each is in the case base), lexical overlap over the
  title, tags, decision and outcomes (stemmed, with a synonym map so "wage guarantee" reaches "employment
  guarantee"), and embedding similarity from multilingual-e5-small over ONNX Runtime. Relevance is gated on
  absolute signals, so a query with no relevant precedent returns nothing rather than the least-bad case. A
  title/tag overlap bonus breaks ties. Every channel's score is in the breakdown the UI shows, and if the
  embedding model is not installed that channel reports itself unavailable instead of scoring zero.
- **Retrieval benchmark** (`backend/tests/retrieval_bench.json`) — 41 queries with the cases an analyst
  would expect, plus three nonsense queries that must return nothing. `python -m app.evaluation` reports
  hit@1, hit@3 and recall@3 for it; `backend/tests/test_regressions.py` fails the build if hit@3 drops
  below 0.90 or a nonsense query starts returning cases.
- **Three-call reasoning pipeline** (`pipeline.py`) — read the situation and decision; analyse comparable
  cases and derive adaptations; predict impacts and branches. A fourth call explains a revision. The model
  does language work only: retrieval, scoring, revision arithmetic and memory-id validation are Python.
- **Typed contracts everywhere** (`schemas.py`) — every stage is validated against a Pydantic model, with a
  tolerant coercion layer because models drift. Every claim carries a label: verified, user_claim,
  hypothetical, hypothesis, inference.
- **Hindsight memory** (`memory/hindsight_backend.py`) — banks `decision-intel-cases`, `-lessons`,
  `-scenarios`. Cases are retained as documents, predictions retained per analysis, verified outcomes
  retained as lessons. Recall is balanced across banks so case evidence is not crowded out.
- **Degradation that is visible** — a stage that fails is marked `degraded` (or `error`) in the run trace
  with its reason and timing, and the analysis continues with a labelled fallback. Nothing pretends.
- **Five panels** (React 19 + TypeScript + Vite): workspace with new-information injection and a per-stage
  run trace, evidence with the confidence and its components, the suggested adaptations, and why each case
  was selected, prediction evolution with the memory behind each change, a panel for recording the real
  outcome so a verified lesson goes back into memory, and a memory panel for asking the store a question
  directly. The memory-on/memory-off ablation sits above them.

## The morning of the demo

Three steps, in this order. Each one is a single command or a single screen.

### 1. Check the machine: `./scripts/preflight.sh`

```bash
./scripts/preflight.sh
```

It stops stale backend and Hindsight processes from earlier runs (a leftover `uvicorn` holding a few
hundred MB is enough to make Hindsight hang while it loads its embedding model), starts Hindsight and
waits for its `/health`, starts the backend and waits for `/api/health`, refuses to run if another
program already holds either port, fails if the memory backend is not Hindsight, then runs one real
analysis end to end and prints every pipeline stage with its status, timing, retry count and provider.

- Exit 0: the demo will work. Open `http://127.0.0.1:8010`.
- Exit 1: the message names the step that failed and tails the relevant log.
- Exit 2: the stack is up but a stage came back degraded. That usually means the model is rate-limiting
  or slow. Wait a minute and run it again before you start.

Overrides: `API_PORT`, `HINDSIGHT_PORT`, `HINDSIGHT_TIMEOUT`, `API_TIMEOUT`, and for a non-standard
layout `HINDSIGHT_BIN`, `HINDSIGHT_ENV`, `APP_ENV`, `LOG_DIR`.

### 2. Then run the demo live

Open `http://127.0.0.1:8010`, type a scenario in panel 1 (scenario, decision, context), press
**Analyse**, then add one piece of new information and press **Recompute prediction**. That is the whole
flow: retrieval, the prediction, the revision, the memory behind the change, and the outcome panel where
a verified result goes back into memory. `?demo=2` runs the same sequence automatically with a fixed
scenario if you would rather not type on stage.

### 3. If the network or the keys fail: the recorded run

```bash
.venv/bin/python scripts/seed_demo.py
```

That inserts a real analysis pair (two versions, a revision, retrieved memory, a verified outcome) from
`backend/app/dataset/recorded_run.json` into the SQLite store, so every panel can be walked through with
no model calls and no Hindsight. The analyses carry `recorded: true`, so the evidence panel shows a
"recorded run" badge and a note that it is a replay of an earlier live run. It is its own scenario:
anything analysed on it afterwards is a new live version, labelled as live. `--print` shows what the
recording contains and when it was made, without touching the database. Run it before you need it, so
the scenario is already in the list when the wifi dies.

## The three-step learning curve

The point of the memory is that a recorded outcome changes the next decision, not just the next
recall. The demo walks it in this order, and each step is visible on screen:

1. **Initial analysis.** The scenario is analysed with the 68 curated cases and whatever the memory
   banks hold. Measured: the confidence and its component breakdown (`confidence_components`,
   `confidence_baseline`), the cases retrieved, and the memory ids cited. Nothing is claimed about
   whether the answer is right; the number is the system's own stated confidence.
2. **New evidence and the revision.** New information is added and the decision is revised. Measured:
   the new confidence, the delta, which cases were promoted or de-ranked, and which memories the
   model credits for the change (`revision.memory_attributions`).
3. **Outcome recorded, and Hindsight reflects.** A verified outcome with a source is recorded; the
   lesson is retained, then Hindsight reflects over the lessons bank and returns guidance for the next
   decision of that kind. Measured: that the lesson was retained (its document id), and that the
   reflection was stored as its own tagged memory (`reflection:<outcome_id>`).
4. **The next decision is informed by that guidance.** The next analysis carries the reflection as a
   labelled guidance block in the prompt and in `guidance` on the analysis, separate from recalled
   evidence, so a reader can tell an instruction distilled from outcomes apart from a cited case.

What is measured at each step is the system's own numbers and ids. What is **not** measured is the
effect of the reflection on the next answer's quality: there is no counterfactual run without
guidance, so no figure is quoted for it. The honest statement is that the guidance is produced,
stored, and carried into the next run, and that its contribution to confidence is not separable from
the rest of the run with what is built today.

Four measurements of the loop, each from empty memory and a fresh database (17 December 2026): the same
scenario analysed with no outcomes recorded, one verified outcome recorded, then analysed again.

| Run | Before | After | Lesson component | Case support | Memories cited |
|---|---|---|---|---|---|
| 1 | 0.38 | 0.64 | 0.00 to 0.75 | 0.50 to 1.00 | 4 to 6 |
| 2 | 0.51 | 0.64 | 0.00 to 0.75 | 1.00 to 1.00 | 4 to 6 |
| 3 | 0.51 | 0.66 | 0.00 to 0.75 | 1.00 to 1.00 | 4 to 6 |
| 4 | 0.53 | 0.66 | 0.00 to 0.75 | 1.00 to 1.00 | 4 to 6 |

The lesson component landed at exactly 0.75 in all four runs, and the confidence after the outcome landed
between 0.64 and 0.66. What bounces is the starting point: 0.38 to 0.53, driven by the model's own claim
labelling and, once, by it rating a retrieved case less directly transferable (case support 0.50 instead
of 1.00). So the gain is +0.13 to +0.15 when nothing else moves, and the lesson is 0.14 x 0.75 = 0.105 of
the numerator in every run; the realised confidence change is that share divided by the sum of the weights
that apply. The old figure of 0.51 to 0.66 reproduces exactly (run 3). What is not stable is the number you
start from, so the pair is best read as a direction with a measured range rather than two fixed figures.

## The demo, in four beats

1. **Cold analysis.** The cordon-charge scenario is analysed against the case bank with no outcomes
   recorded. The confidence is computed in Python from the nine components, each of which is shown.
2. **New information, then Recompute.** The revision panel names what changed, which cases moved, and
   which memory the model credits for the change, by id and with the outcome it was learned from.
3. **Outcome recorded.** The real outcome is recorded with its source as verified. Hindsight writes the
   lesson, reflects over the lessons bank and returns guidance; the evidence panel shows that guidance
   tagged GUIDANCE, apart from any cited case, opening with the decision it was learned from, the place
   and the report that recorded it.
4. **A second decision of the same kind.** Its analysis opens with that guidance already carried in,
   still kept apart from the recalled evidence.

Then the Band room, where the agent answers from the same backend and cites the memory ids in its reply.

## Check the implementation rather than the prose

Four places carry the learning loop. Each is a few dozen lines and says what it does in its own comment.

| File | Function | What it does | Called from |
| --- | --- | --- | --- |
| `backend/app/memory/hindsight_backend.py` | `areflect` | POSTs to Hindsight's `reflect` endpoint and returns its `text` as the guidance | `pipeline.remember_lesson`, under `REFLECT_TIMEOUT_S` |
| `backend/app/pipeline.py` | `remember_lesson` | retains the lesson as a document, then reflects over the lessons bank; keeps the lesson when the reflection fails or times out | `POST /api/scenarios/{id}/outcome` |
| `backend/app/pipeline.py` | `_guidance_block` | renders the guidance as its own labelled prompt block, never as another recalled passage | the transfer and prediction stages of every analysis |
| `backend/app/retrieval.py` | the relevance gate in `retrieve` | decides whether a case may enter at all: a shared mechanism needs wording or title support, and wording alone needs a shared dimension | every analysis and the offline bench |

The guidance is stored twice on purpose: as a tagged Hindsight document (`reflection:<outcome_id>`) and
in the app's own `guidance` table, because a short reflection does not reliably surface in a recall.

## Putting the case base into memory

```bash
.venv/bin/python scripts/ingest_memory.py --status     # what the log and Hindsight each say
.venv/bin/python scripts/ingest_memory.py              # retain whatever is missing, in slices
```

Hindsight derives memories from each retained case, which normally costs LLM calls. For the demo the
Hindsight instance runs with `HINDSIGHT_API_RETAIN_EXTRACTION_MODE=chunks`, so a case is stored and
embedded as verbatim chunks with no LLM call at all: the last 14 cases took well under a minute, and it
works with every provider key exhausted. Set that variable in `.hindsight.env`. Ingestion is resumable
and idempotent - each case is recorded in the ingest log only after Hindsight accepted it - so a
re-run picks up where the last one stopped. `--reset` starts the log over, `--force` re-retains
everything.

Before trusting the log, both the ingest script and the analysis path ask Hindsight what the bank
actually holds, and clear the log if the store came back empty. A run whose memory calls fail now says
so in the evidence panel ("Memory is degraded in this run") instead of quietly returning no memories.

## Run it from a clean checkout

Prerequisites: Python 3.11+ (Hindsight's server needs it), Node 20+, and `uv`.

One key, two files: the same Gemini API key goes in `.hindsight.env` (Hindsight's own LLM for fact
extraction) and in `.env` (the app's reasoning). Get it from aistudio.google.com -> Get API key. Put it
in both before starting anything.

```bash
# 1. Hindsight (persistent memory), embedded Postgres, no Docker
uv python install 3.13
uv venv --python 3.13 .hindsight-venv
uv pip install --python .hindsight-venv/bin/python "hindsight-api-slim[embedded-db,local-onnx]==1.3.2"
# The extras above (embedded-db, local-onnx) carry the whole dependency set. If the install is
# interrupted, the venv looks installed but the server dies on a missing import (frozenlist, numpy,
# asyncpg, ...): re-run the line and wait for it to finish. Verified 2026-12-16: clean install,
# boot in ~12-20s, first start runs migrations, /health 200, /v1/version 1.3.2.
cat > .hindsight.env <<'ENV'
HINDSIGHT_API_LLM_PROVIDER=gemini
HINDSIGHT_API_LLM_MODEL=gemini-3.5-flash-lite
HINDSIGHT_API_LLM_API_KEY=your-key
HINDSIGHT_API_EMBEDDINGS_PROVIDER=onnx
HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_ID=intfloat/multilingual-e5-small
HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS=384
HINDSIGHT_API_RERANKER_PROVIDER=rrf
HINDSIGHT_API_DATABASE_URL=pg0
HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false
ENV
set -a && . ./.hindsight.env && set +a
.hindsight-venv/bin/hindsight-api &          # http://localhost:8888, first start runs migrations (~25s)

# 2. Backend. `bash backend.sh` does the venv step below and then starts it on :8010, and it refuses
#    to start when the model key is missing, naming the variable, instead of answering 503 later.
# 2. Backend (after the frontend build if the API should serve the UI)
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python fastapi "uvicorn[standard]" pydantic httpx python-dotenv
cp .env.example .env      # then put your keys in it; the file lists every variable the app reads
cat > .env <<'ENV'
LLM_PROVIDER=gemini
LLM_MODEL=gemini-3.5-flash-lite
GEMINI_API_KEY=your-key
MEMORY_BACKEND=hindsight
HINDSIGHT_BASE_URL=http://127.0.0.1:8888
ENV
```

The backend reads `.env` in the repository root (and `backend/.env` if one exists). The model key is
`GEMINI_API_KEY` when `LLM_PROVIDER=gemini`, `GROQ_API_KEY` when it is `groq`; Hindsight's own key lives
in `.hindsight.env` and is a separate file. With the key empty the backend now refuses to start and
prints the line to add, unless `MEMORY_BACKEND=dev`, where the recorded run needs no key and it only
warns.

```bash
bash backend.sh              # only the backend, port 8010 (PORT=... moves it)
ENV
.venv/bin/uvicorn app.main:app --port 8010 --app-dir backend

# 3. Frontend. Build it before starting the backend if you want the API to serve it.
cd frontend && npm install && npm run build   # then open http://localhost:8010
# or for development with hot reload: npm run dev  -> http://localhost:5173 (it proxies /api to :8010)

# 4. Optional but recommended: the embedding channel of retrieval
.venv/bin/pip install onnxruntime tokenizers numpy
mkdir -p .models/e5-small
curl -L -o .models/e5-small/model.onnx \
  https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/onnx/model_quantized.onnx
curl -L -o .models/e5-small/tokenizer.json \
  https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/tokenizer.json
# 118 MB quantized. Measured 2026-12-18 on the bundled bench with the quantized file: hit@1 0.951,
# hit@3 1.000, recall@3 0.988, nonsense empty 3/3. The fp32 file is 470 MB (same URL without model_quantized); a
# directory holding only model.onnx and no tokenizer.json does not load at all, which is what the
# .models/e5-small-fp32 directory in this checkout is, so the fp32 comparison cannot be reproduced here.
# Set EMBEDDING_MODEL_DIR to load the files from somewhere else. Without them retrieval runs on the
# mechanism and lexical channels and the breakdown says the embedding channel is unavailable.

# 5. Evaluation suite and regression tests
.venv/bin/python -m app.evaluation --quick      # from backend/
.venv/bin/python -m unittest discover -s tests -v
```

`?demo=1` on the app URL runs one analysis automatically; `?demo=2` also adds the new information and
produces the revision, so a screenshot or a rehearsal lands on a populated screen.

## Configuration

| Variable | Meaning |
| --- | --- |
| `LLM_PROVIDER` | `gemini` (default) or `groq`; both use an OpenAI-compatible endpoint |
| `LLM_MODEL` | resolved from the provider's model list when possible, else this value |
| `LLM_FALLBACK_PROVIDER` | optional second provider, tried once when the primary still returns 429 or 5xx after its two retries. `groq` for the demo; empty disables it |
| `LLM_FALLBACK_MODEL` | model for the fallback provider; `openai/gpt-oss-20b` on Groq |
| `GEMINI_API_KEY` / `GROQ_API_KEY` | provider credentials; the server keeps its own copy |
| `MEMORY_BACKEND` | `hindsight` or `dev` (the labelled development adapter) |
| `HINDSIGHT_BASE_URL` | default `http://127.0.0.1:8888`; set to the cloud URL for a hosted instance |
| `HINDSIGHT_API_KEY` | optional bearer token, sent as `Authorization: Bearer <key>`; empty for a local server |
| `DB_PATH` | SQLite file for scenarios, analysis versions, outcomes |

## Splitting the app and the memory service onto two keys

The app paces its own provider calls (`LLM_MIN_INTERVAL_S`, default 10 seconds, process-wide), but
Hindsight makes its own calls and does not know about that pace. On one free key the two draw on the same
per-minute budget, and a paced run can still collide with a recall.

Set `HINDSIGHT_API_LLM_API_KEY` to a second free key and generate the memory service's env from it:

```bash
.venv/bin/python scripts/hindsight_env.py        # writes ./.hindsight.env, mode 600
set -a && . ./.hindsight.env && set +a
.hindsight-venv/bin/hindsight-api &
```

Leave it unset and the script falls back to the app's `GEMINI_API_KEY`, so a single-key setup behaves
exactly as before. With the two split, a full two-version run at the default pace is seven provider calls
(three for the first version, four for the revision): about 60 seconds of pacing plus call latency, so
roughly two minutes end to end, and 2.5 minutes if one call has to wait out a per-minute window.

## Running the memory layer against Hindsight Cloud

Nothing in the app needs a local server if the cloud instance is reachable. The only variables are:

```bash
MEMORY_BACKEND=hindsight
HINDSIGHT_BASE_URL=https://<your-cloud-instance>   # no trailing slash, no /v1
HINDSIGHT_API_KEY=<key>                            # sent as Authorization: Bearer <key>
```

The server-side variables in step 1 (`HINDSIGHT_API_*`: LLM provider, embeddings, database URL) belong to a
self-hosted instance only; a cloud instance already has them. `/api/health` reports the memory backend, the
base URL and whether a key is in use (never the key itself), so a misconfigured cloud URL is visible on the
first request instead of surfacing as an empty memory panel.

## How an answer is assembled

A question put to the memory goes through four steps. Each one is there because of a failure that was
measured on a running stack, not because it sounded sensible.

1. **The case base's own retriever chooses which cases an answer may use.** Hindsight holds the same 68
   case documents, but its recall is not a semantic index: asked what happened when cities introduced
   congestion charges, it returned China's household responsibility system and Sweden's six-hour working
   day, and put the London congestion charge tenth. The curated retriever picks the cases; their documents
   are then fetched from the bank by id.
2. **Hindsight supplies the lessons, scenarios and notes** - recorded outcomes, earlier analyses, and
   anything the user typed. Each bank is recalled separately, because the banks are not on one score scale
   and one merged list lets a single typed note outrank the lesson that answers the question.
3. **Candidates are re-ranked against the question** with the app's own lexical scoring, and a memory that
   shares no word with the question is dropped rather than offered to the model as an answer.
4. **The case bank is recalled a second time on the question's own content words**, because a sentence and
   a keyword list are different searches, and the question's phrasing should not decide whether the right
   case is found.

What this memory can answer: from the case base, from recorded outcomes, from earlier analyses stored as
scenario memories, and from notes typed into the app. What it cannot: it does not replay the conversation,
so "what did I ask you before" is not a question it can serve; and when the recalled memories do not
contain the answer it says so instead of answering from an unrelated one. A thin answer is the design, not
a fault.

## Answering in Band

The hackathon requires the agent to live in Band, so `band_agent.py` connects one there. It uses
Band's no-model LangGraph pattern: a single node replies through the `band_send_message` room tool, so no
model provider key is needed inside the agent. That node strips the leading @mention, forwards the question to
this app's memory-chat endpoint, and posts back the answer with the memory ids it cited, or a readable sentence
when the backend is not running.

Both commands run from the repository root, where `band_agent.py` and `requirements-band.txt` live.
The Band path needs Python 3.11 or later, because `band-sdk` requires it; `uv` fetches one if your system
Python is older, which is why the first command goes through `uv`.

Register the agent at app.band.ai as **Delphic Memory** (Agents -> Connect remote agent), then create
`agent_config.yaml` in the repository root. It is gitignored, so the key never enters the repo. Copy the
committed example and fill in the two values:

```bash
cp agent_config.example.yaml agent_config.yaml
```

```yaml
delphic_memory:
  agent_id: "<ID>"
  api_key: "<API Key>"
```

The name is the top-level key and the two fields are indented under it. Band's loader looks the name up
with `--agent-key` (default `delphic_memory`), and falls back to a flat file only when `agent_id` sits at
the top level, so a name with nothing indented under it fails with "Agent 'delphic_memory' not found".
This prints exactly what the loader sees if it still complains:

```bash
python -c "import yaml;print(yaml.safe_load(open('agent_config.yaml')))"
```

Run it with one short command from the repository root, which resolves `uv`, clears any stale
virtualenv and starts the agent:

```bash
bash band.sh
```

The long form it wraps, if you want to see it:

```bash
uv run --with-requirements requirements-band.txt python band_agent.py

# the same backend call without Band, to check the path this script uses
python band_agent.py --ask "what do we know about the four-day week?"
```

The backend URL comes from `PRAXIS_BACKEND_URL` (default `http://127.0.0.1:8010`). Band's SDK is imported only
on the Band path, so `--ask` runs in the app's own environment with nothing extra installed.

What a room answer looks like, asked plainly in the room:

> What happened when cities introduced congestion charges on vehicles entering the city centre?

comes back as: *"When cities introduced congestion charges, traffic volumes and entering vehicles fell,
speeds and travel times improved, and revenue was used to fund transport investments"*, citing the Central
London Congestion Charging monitoring report and the Singapore road-pricing case, with their memory ids.

The first question after a start answers in about two seconds. Asked back to back, questions take ten to
eighteen seconds, because the pipeline paces its own model calls ten seconds apart and the ask path now
recalls each bank twice; that is pacing, not a hang. If the room answers with "I have nothing stored about
that yet", check `/api/health` first: it names the memory backend and the commit the process was started
from.

## Who else this is for

The engine is not specific to government. The same five panels answer a founder's version of the question, on
the same case base with a startup pack added: launch a connected kitchen device on a $30 a month subscription
with the hardware included, or sell it outright at $299. Retrieval returned the Quibi subscription post-mortem,
Segway's launch and ClassPass's repricing; confidence came out at 37% from the same nine components, and the
impact panel named the consumer base, existing device owners and the manufacturing partner as the affected
groups. No component was changed for this domain. The startup cases are twelve documented failures and pivots
(Quibi, Juicero, MoviePass, Zume, WeWork, Vine, Google+, Segway, Friendster, Qwikster, ClassPass) with sources
and years, in the same file as the rest.

## Phrasing stability, measured

The same decision, worded two ways, everything else identical. Two framings is a smoke test, not a calibration
set; it is here because an unmeasured claim of stability is worth nothing.

| Retrieval | Framing | Confidence | Cases retrieved |
|---|---|---|---|
| raw wording (before) | "Introduce a statutory four-day working week at full pay for all employees" | 0.59 | France 35-hour week, Iceland shorter-week trials, South Korea 52-hour week |
| raw wording (before) | "Cut standard working hours to 32 per week without reducing pay" | 0.51 | the same three cases |
| canonical structure + rank fusion (after) | framing A above | 0.57 | France 35-hour week, South Korea 52-hour week, Iceland shorter-week trials |
| canonical structure + rank fusion (after) | framing B above | 0.61 | France 35-hour week, South Korea 52-hour week, Germany Kurzarbeit |

Before: a gap of 8 confidence points with 3 of 3 cases shared. After: a gap of 4 points with 2 of 4 cases
shared. Both after-runs had every stage ok, and each was run on a different free key so the two did not contend
for one per-minute budget.

Read that honestly: the confidence gap halved, and case agreement fell, because each framing now contributes its
own canonical form to the fused query and the fourth slot differs (Iceland against Kurzarbeit). Retrieval on
structure did not make the two runs identical; it made the score less dependent on which words were typed. Treat
a difference of under ten points between two runs of the same decision as within phrasing noise.

Two further caveats a reviewer should weigh. A run whose understand stage degrades produces a different case set
and a lower score regardless of phrasing; one such run was discarded rather than published here. And the case
base, the weights and the fusion constant were not tuned against this pair, which is why the pair is reported as
a measurement rather than as a result.

## Held-out evaluation

Twenty-four cases were drawn from the curated set and rewritten as decisions as they looked before the
choice was made, each analysed once and scored against what the case record says happened. The rule was
fixed before any outcome was read: the direction of the net effect on the case's main affected group, read
by a blind rater that sees one predicted group entry at a time and never the outcome.

**The direction call landed on 11 of 24. That is not better than chance.** Eleven of twenty-four is what a
coin produces (one-sided p = 0.42 for eleven or fewer), and the sixteen cases added after the first eight
scored worse than the first eight: 6 of 16 against 5 of 8. The earlier 5 of 8 was very likely luck, and it
is not the result of this project. This section replaces it.

| | value |
|---|---|
| Direction of the main affected group, 24 cases | 11 of 24 (46 per cent) |
| First eight cases, runs 1 to 3 | 5 of 8 |
| Sixteen added later | 6 of 16 |
| Without the one case flagged below | 10 of 23 |
| Recorded losers named among the predicted losers | 14 of 15 |
| The app's own stated net direction | 18 of 24 |

**What does hold up is who loses.** The app named a recorded loser in 14 of the 15 cases that have one,
across both halves of the set. Fifteen cases carry a recorded loser and nine carry none, so that denominator
is 15, not 24.

**The app's own direction agrees with the record in 18 of 24, and that number is not a result.** The
pre-registered instrument is the blind rater, and it was written before the app had a `net_direction` field
at all. The app's own claim is post hoc: the field was added after runs 1 to 3, no rule was pre-registered
against it, and it is the app grading itself. The gap between 11 and 18 is better read as an instrument
problem than as a second forecast: a group entry that states one benefit and one disadvantage reads as
"mixed" to the rater even when the app has a clear net direction. Until a run pre-registers the app's own
stated direction as the headline and keeps the rater as the cross-check, neither 11 nor 18 is the accuracy of
the app.

**What the number does not show.** All twenty-four cases are historical and well documented, so the model
may know them from training; what is measured is retrieval, reasoning and formatting on familiar episodes,
not forecasting novel ones. One case is not a blind test at all: `in-mgnrega-2005` is the same decision as
`ind-mngrega-2005`, which stayed in the 47-case retrieval corpus and was retrieved as its closest
comparable. It is kept in the set and flagged rather than dropped after its result was seen, and the numbers
are given with and without it, 11 of 24 and 10 of 23. A mechanical cross-check also scores 1 of 8 on the
first eight, because 21 of the 24 group entries carry exactly one benefit and one disadvantage: the app
states both sides for almost every group, so the rater's headline reads emphasis as much as forecast.

The three earlier runs on the original eight cases are kept here as history, not as the result:

| run | commit | pipeline | direction hits | loser coverage | entries hedged |
|---|---|---|---|---|---|
| 1 | c568686 | as first scored | 5 of 8 | 5 of 7 | 21 of 24 |
| 2 | 37bf099 | after the group-fill and net-direction fixes | 5 of 8 | 6 of 7 | 19 of 24 |
| 3 | b22469e | after actors are enumerated by role | 5 of 8 | 7 of 7 | 25 of 39 (64%) |
| 4 | 6fceb03 | same rule, widened to 24 cases | 11 of 24 | 14 of 15 | not scored for this set |

The eight cases were drawn once by a rule written before any run, and every run retrieves from a corpus of
63 cases, the full set at freeze time minus those eight, so no run can retrieve its own answer. The live case
base has since merged three duplicate records, from 71 to 68, and the frozen corpus is deliberately not
updated, so every run stays comparable to the ones before it. The extension draws its 24 cases from that same
frozen snapshot and a 47-case corpus derived from it; its preregistration amendments are in
`eval/PREREGISTRATION-EXTENSION.md` and `eval/PREREGISTRATION-EXTENSION-AMENDMENT-2.md`, including the
MGNREGA flag above, which was written before the extension was scored.

`eval/` holds the preregistration, the scenarios, the held-out corpora, the runner, the rater, the scorer,
the second instrument's rule (`SECOND-INSTRUMENT.md`) and every run's analyses and score table
(`score_table.json`, `-run2.json`, `-run3.json`, `-ext.json`), so each number above can be re-derived from the
files rather than taken on trust. Nothing in it is tuned against the results.

## Honest status

- Working: case base, hybrid retrieval, three-call pipeline, revisions with memory attribution, Hindsight
  retain/recall, the five panels and the memory-on/memory-off ablation, `/api/health` reporting the live
  provider and memory backend.
- `reflect` runs on every verified outcome, bounded at 45 seconds (`REFLECT_TIMEOUT_S`). If it fails or
  times out, the lesson is still kept and the run reports that the guidance can be produced later.
- The evaluation suite covers the seven test types but is a development harness, not a published benchmark.
- Retrieval numbers on the bundled 41-query bench, measured 2026-12-18 on this checkout with the quantized
  model the setup instructions download: hit@1 0.951, hit@3 1.000, recall@3 0.988, nonsense queries empty 3/3.
  With no embedding model at all: hit@1 0.927, hit@3 0.951, recall@3 0.939, nonsense empty 3/3. Earlier figures
  in this file were measured before the duplicate records were merged: 0.902 with the model and 0.878 without
  on the 71-case base, then 0.927 and 0.902 on the 70-case base. The fp32 numbers this file quoted
  before (hit@1 0.951) cannot be reproduced here: `.models/e5-small-fp32` holds `model.onnx` and no
  tokenizer, so the embedder refuses to load it and retrieval silently runs without that channel.
- The domain gate (`retrieval._query_domains`, added 2026-12-17) was measured against itself in the same
  process. With the quantized model: hit@1 0.951 and hit@3 1.000 both with the gate on and with it off,
  so no measured loss. Without any embedding model: hit@1 0.927 with the gate and 0.878 without it, hit@3
  0.951 both ways, so the gate helps there and costs nothing measurable. What it does change is
  composition: across the 41 queries it fills 204 case slots instead of 214, 19 queries get a different top
  six, and the off-domain cases that used to ride in on wording (a sugar tax and a flat tax on a cordon
  charge) no longer appear. The replacements are not always better cases, only more in-domain ones.
- Memory needs headroom: Hindsight loads an ONNX embedding model (about 1.2 GB resident) and the
  backend loads its own for retrieval, so on a 2 GB machine the two together get one of them
  OOM-killed, and the run then reports degraded memory. On 8 GB there is no problem; on a small box
  set `EMBEDDING_MODEL_DIR` to an empty directory for the backend so only Hindsight holds a model.
- Hindsight's recall over the case bank is not semantic enough to be the retriever. Asked for the cordon
  charge it returns Quibi, a rent freeze, Prohibition and an anti-corruption commission, and never the
  London congestion charge that is sitting in the bank. So case retrieval is the curated retriever plus a
  keyword pass over the same bank, and Hindsight's contribution to the learning is the outcome lesson it
  writes and the guidance it returns afterwards. That is why the second analysis moves on the
  `verified_lessons` component and the guidance card rather than on a longer list of cited cases.
- Not built: authentication, multi-user isolation, and streaming progress (the UI shows a busy state, then
  the finished analysis).
- A case can still enter on one rare shared mechanism, which the domain gate does not police: the mechanism
  channel is a hypothesis about how the world works and is deliberately allowed across domains. The score
  breakdown and the shared mechanisms are shown so the weak link is visible, but there is no manual veto yet.
  The case this used to happen with, Wells Fargo on a cordon charge via `measurement-gaming`, no longer enters:
  the cordon query's top six are now all road-pricing cases.
- The case base holds 68 documented decisions drawing on 111 source entries from 95 distinct publishers, 76 of them with a link
  that was checked to resolve on 2026-12-16; the rest are cited by title and publisher.
- The evaluation harness asserts on observable behaviour, and several of its assertions are weak by design
  (a confidence change counts as "the prediction moved"). It is a smoke test, not a benchmark.
