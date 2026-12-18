# Recorded mode on Fly: the commands you run

Recorded mode serves the stored two-version run ("A statutory four-day week in a manufacturing-heavy
economy") with no API key and no model calls. The evidence panel labels it "recorded run".

You do not need Docker on your laptop. `fly deploy` sends the source to Fly's own builders: their docs
say flyctl "builds the source directory on a remote builder or with local Docker", and building there is
free. Run everything from the repository root, the folder holding `fly.toml` and `Dockerfile`.

## Six commands

**1. Install flyctl and create the account.**
```bash
curl -L https://fly.io/install.sh | sh && fly auth signup
```
Installs `flyctl`, then opens the sign-up page in your browser and waits until you finish.
You should see the installer print the `PATH` line for `flyctl`, then the browser flow end with you
logged in. Signup asks for a card; that card is what puts the account on the Free plan, which includes
$5 of usage a month. Already have an account? Use `fly auth login` instead.

**2. Create the app from this repo's config, without deploying.**
```bash
fly launch --no-deploy --copy-config --name delphic
```
Registers the app `delphic` on your account and reads `fly.toml` as written. Decline any offer of
Postgres, Redis or Upstash. You should see a short plan summary, then `App 'delphic' created`. If the
name is taken, pick another and change `app = "delphic"` in `fly.toml`.

**3. Create the disk.**
```bash
fly volumes create delphic_data --region bom --size 1 --yes
```
Creates the 1 GB volume that `fly.toml` mounts at `/data`, which is where the SQLite file lives.
You should see a table with the volume id, the name `delphic_data`, region `bom`, 1 GB.

**4. Put it in recorded mode.**
```bash
fly secrets set DELPHIC_MODE=recorded
```
Overrides `DELPHIC_MODE = "live"` in `fly.toml` for this app, and no `GEMINI_API_KEY` is set, so nothing
can call a model. You should see `Secrets are being staged` (or a short release log). Nothing is running
yet. A live-mode boot with no key already falls back to recorded; this makes it explicit.

**5. Build and start it.**
```bash
fly deploy --vm-memory 256
```
Builds the image on Fly's builder, creates one machine and attaches the volume. `--vm-memory 256`
overrides the 1 GB in `fly.toml`, which recorded mode does not need. You should see the Docker build log,
a release, then `Visit your newly deployed app at https://delphic.fly.dev/`.

**6. Check that it serves the seeded run, not a live one.**
```bash
curl -s https://delphic.fly.dev/api/health | jq -c '{commit, mem: .memory.backend, cases, llm: .llm.configured}'; curl -s https://delphic.fly.dev/api/scenarios | jq -c '.[] | {id: .scenario_id, title}'
```
You should see:
```
{"commit":"<sha>","mem":"dev","cases":70,"llm":false}
{"id":"sc-...","title":"A statutory four-day week in a manufacturing-heavy economy"}
```
`mem: "dev"` and `llm.configured: false` are the recorded-mode signature; `cases: 70` is the case base.
Then open `https://delphic.fly.dev/?scenario=<that id>`: the evidence panel shows the "recorded run"
badge, two versions, and the recorded outcome.

## If something goes wrong

- `fly logs` prints the boot log: `seeding the recorded demo run` and `serving on 0.0.0.0:8010 (recorded)`.
- A health check failing in the first minutes is a cold image pull; the check has a 300-second grace period.
- Take the whole thing down: `fly apps destroy delphic --yes`. That deletes the machine and the volume and
  stops all billing. Stopping the machine alone does not: a stopped machine still bills its root disk, and
  the volume bills whether it is attached or not.

## What it costs

Prices from Fly's resource pricing page, checked 18 December 2026.

| Item | Price |
|---|---|
| Machine, `shared-cpu-1x`, 256 MB, always on | $2.19 / month |
| Volume, 1 GB | $0.15 / month |
| **Total** | **$2.34 / month** |
| Free plan allowance | $5 of usage each month, with a card |
| **Charged while it runs** | **$0.00** |

If usage passes $5, the account moves to the Developer plan automatically and everything above $5 is
billed to the card. The 1 GB default in `fly.toml` would do exactly that: $6.70 + $0.15 = $6.85 a month,
so about $1.85 charged. That is why step 5 passes `--vm-memory 256`.

Free plan limits that matter here: 3 machines, 5 GB of volumes, a personal organization. Building images
on Fly's builders and storing them in its registry are free, and the app needs no dedicated IPv4 (shared
IPv4 and IPv6 are free; a dedicated one would add $2 a month).
