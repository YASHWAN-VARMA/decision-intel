# Deploying Delphic

One image holds everything: the built frontend, the FastAPI app, and Hindsight's memory service with
its embedded Postgres. The only stateful thing is `/data`, which must be a volume.

```
/data/app/decision_intel.db     scenarios, analyses, outcomes, guidance
/data/hindsight/                Hindsight's Postgres, its case-ingest log, its ONNX model cache
```

Two boot modes, chosen with `DELPHIC_MODE`:

| | `live` | `recorded` |
|---|---|---|
| Memory service | Hindsight starts inside the container | not started |
| Key needed | `GEMINI_API_KEY` in the environment | none |
| What a visitor gets | analyses run against the model and the banks | the stored two-version run, labelled "recorded run" |
| RAM that actually works | 1 GB | 256 MB |

`live` falls back to `recorded` by itself when `GEMINI_API_KEY` is missing, so a misconfigured deploy
still serves something honest rather than a 500.

## Build and run it locally

```bash
docker build -t delphic:local .
docker run --rm -p 8010:8010 -v delphic_data:/data \
  -e GEMINI_API_KEY="$GEMINI_API_KEY" delphic:local
curl -s localhost:8010/api/health | jq -c '{commit, reachable: .memory.reachable, probe: .memory.probe, cases}'
```

The key is passed as an environment variable only. It is not in the image, not in a `.env` inside it,
and not in this repository.

Recorded mode, no key at all:

```bash
docker run --rm -p 8010:8010 -v delphic_data:/data -e DELPHIC_MODE=recorded delphic:local
```

The boot log prints the scenario URL to open, and the seeded analyses carry `recorded: true`, which the
UI shows as a badge and a note.

## The host I would pick: Fly.io

It is the only host I found where a long-lived Python service **with a persistent disk** comes in under
a free allowance, and it runs a Dockerfile as-is.

### Cost, on the Free plan

| Item | Price |
|---|---|
| Machine, `shared-cpu-1x`, 1 GB (`fly.toml` as written) | $6.70 / month |
| Volume, 1 GB | $0.15 / month |
| **Total** | **$6.85 / month** |
| Free plan allowance | the first **$5 of usage each month is covered** |
| **Out of pocket** | **about $1.85 / month** |

A card is required: Fly's Free plan is "$5 of usage (with a card)", and usage beyond the $5 is billed
rather than stopped. There is no card-free path to an always-on machine with a volume.

If Yash wants strictly zero, run it in recorded mode on a 256 MB machine: $2.19 + $0.15 = **$2.34/month,
entirely inside the $5 allowance**, so nothing is charged. That is the configuration I would use tonight
if the full live deploy is not done: it needs no key, and every click in the flow works.

A 512 MB machine ($3.69 + $0.15 = $3.84, inside the allowance) is also offered by Fly, but I would not
trust it with embedded Postgres plus the ONNX embedding model; 1 GB is the honest minimum for `live`.

### What Yash has to click

For a key-free deploy, `deploy/RUNBOOK-recorded.md` is the same steps written as six commands to run
and the output each should print. The steps below are the full live deploy.

He has no Fly account, and I did not create one. He does this himself:

1. `curl -L https://fly.io/install.sh | sh` then `fly auth signup` (or `fly auth login`). Signing up asks
   for a card before the Free plan is active.
2. From the repository root: `fly launch --no-deploy --copy-config --name delphic` — it reads
   `fly.toml`, and because that file exists it will not create a second config.
3. `fly volumes create delphic_data --region bom --size 1`
4. `fly secrets set GEMINI_API_KEY=<his key>` — this is the only place the key is written, and Fly stores
   it encrypted. For a second key just for the memory service: `fly secrets set HINDSIGHT_API_LLM_API_KEY=<key>`.
5. `fly deploy`
6. `fly open` gives the public URL; `curl -s https://<app>.fly.dev/api/health | jq` should show
   `"reachable": true` and `"probe": "live"`.

First boot takes a few minutes: Hindsight starts, its embedding model downloads once into the volume,
and the 68 cases are retained in the background. The health check has a 300-second grace period for
exactly this. Later boots reuse the volume and skip both.

For the key-free instance instead: `fly secrets unset GEMINI_API_KEY` and
`fly secrets set DELPHIC_MODE=recorded`, then scale to a 256 MB machine with `fly scale memory 256`.

## The alternatives, and why not

**Vercel** cannot run this. It has no long-lived process for Hindsight, no persistent disk, and no way
to keep an embedded Postgres between requests. A static frontend could be served there, but the app's
whole argument is the memory layer behind it.

**Render** would work on a paid instance and not on a free one. Its own documentation says free web
services have an ephemeral filesystem, that "paid services can preserve local filesystem changes by
attaching a persistent disk, but Free web services cannot", and that a free service spins down after 15
minutes idle and loses local files on redeploy. Paid: $7/month for the smallest web service plus
$0.25/GB/month for the disk, so about $7.25 with a 1 GB disk, and a card for the paid plan.

**Railway, Heroku** both start around $5–7/month with a card and no meaningful free allowance for a
disk-backed service.

## What is still impossible for free

- **A key-free live deploy**: the app needs a Gemini key for live analyses, and the key is Yash's. No
  host removes that.
- **$0 without a card, live mode**: Fly's allowance needs a card on file; Render's free tier has no
  disk; nothing else I found offers both a long-lived process and a volume for nothing.
- **An always-on free instance that never cold-starts**: Render's free tier sleeps after 15 minutes.
  Fly keeps the machine running because `auto_stop_machines = false`, which is why it costs money.
