# Recorded mode on Railway: the commands you run

Railway's Free plan is the one host I found that runs a container with a public URL, a persistent volume
and **no credit card**. Recorded mode serves the stored two-run demo with no API key and no model calls,
and the evidence panel labels it "recorded run".

You do not need Docker on your laptop: `railway up` uploads the source and Railway builds it on its own
builders. Run everything from the repository root, the folder holding `Dockerfile` and `fly.toml`.

## Six commands

**1. Sign in or create the account.**
```bash
railway login
```
Opens the browser. A new account is created on the spot if you do not have one. No card is asked for on
the Free plan. You should see the terminal report the account it signed in as.

**2. Create the project.**
```bash
railway init
```
Creates a project and links this directory to it. You should see the project name and a note that the
directory is linked.

**3. Deploy once, so the service exists.**
```bash
railway up
```
Uploads the source and builds the Dockerfile on Railway's builders. The first build installs Node, the
Python app and Hindsight's venv, so expect several minutes. You should see the build log end with a
deployment URL and `Deploy complete`.

**4. Give it a disk.**
```bash
railway volume add --mount-path /data
```
Adds the 0.5 GB volume the Free plan allows and mounts it at `/data`, which is where the container keeps
its SQLite file. Without it the disk is wiped on every restart and the seeded scenario gets a new id each
time, which breaks a shared link.

**5. Put it in recorded mode.**
```bash
railway variable set DELPHIC_MODE=recorded
```
Sets the mode and redeploys the service with the volume attached. No `GEMINI_API_KEY` is set, so nothing
can call a model. You should see the variable staged and a new deployment start.

**6. Get the public URL.**
```bash
railway domain
```
Generates the `*.up.railway.app` address and prints it. That is the link you share.

## Check that it serves the seeded run

```bash
curl -s https://<your-domain>/api/health | jq -c '{mem: .memory.backend, cases}'
```
You should see `{"mem":"dev","cases":68}`. `dev` is the recorded-mode signature: no memory service, no
model.

Then find the scenario id and open it:
```bash
curl -s https://<your-domain>/api/scenarios | jq -c '.[] | {id: .scenario_id, title}'
```
It returns one scenario, "A statutory four-day week in a manufacturing-heavy economy". Open
`https://<your-domain>/?scenario=<that id>`: the evidence panel shows the "recorded run" badge, two
versions and the recorded outcome. The link stays valid across restarts because the volume keeps the
database.

## What a judge sees on a cold start

The service sleeps after 5 to 10 minutes without outbound traffic, and the next request wakes it. Measured
on this checkout in recorded mode, on an empty disk: seeding the recorded run takes 7.4 seconds and the
first HTTP answer arrives 24.6 seconds after the process starts, at 74 MB of memory. So a judge clicking a
cold link waits roughly half a minute: the wake, the seed, then the page.

## If something goes wrong

- `railway logs` shows the container's boot lines, including `seeding the recorded demo run` and the
  scenario id the seed prints.
- If the page answers but `cases` is 0, the volume is not mounted at `/data`; re-run step 4.
- Take the whole thing down: `railway down` stops the deployment; deleting the project in the dashboard
  removes the service, the volume and all usage.

## What it costs

Prices and limits from Railway's own Free plan page, checked 18 December 2026.

| Item | Value |
|---|---|
| Monthly fee | $0 |
| Included usage | $5 of resource usage each month, resets each cycle, does not roll over |
| Card | not required |
| Limits | 1 project, up to 3 services, each 1 vCPU and 0.5 GB RAM, 1 volume of 0.5 GB, 1 GB ephemeral disk |
| Sleep | after 5 to 10 minutes without outbound traffic; a sleeping service incurs no compute charges |
| What $5 buys | about 500 MB of RAM around the clock, or 0.25 vCPU around the clock, or 100 GB of egress |

At 74 MB resident, this app sits far inside that allowance even if it never slept. If the $5 is ever
spent, the service stops until the next cycle rather than billing you; volumes are kept.

## Two things I could not verify from here

- The image has never been built in a container on this machine (there is no container runtime here), so
  its size is unchecked against Railway's 4 GB image limit. The build in step 3 is where that would fail,
  and it fails loudly.
- Railway's Free plan has changed shape more than once in 2026. The numbers above are from its docs on the
  date shown; the dashboard shows your own usage and limits.
