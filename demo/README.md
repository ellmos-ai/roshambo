# Roshambo demo web app (static archive)

The web app (`demo/app.py`, `demo/static/`) is a static archive
(`"mode": "archived-static-demo"`, `"agent_execution": false`). It renders fixed local
example data in the browser with a strict CSP (`connect-src 'none'`,
`form-action 'none'`); the former API routes return HTTP `410`. `/live` is a static
snapshot of the machine-panel view with example data. The former public address is no
longer maintained.

```bash
pip install -r demo/requirements.txt
python demo/serve.py --dev          # http://127.0.0.1:8000/
```

No cluster and no credentials are needed. `demo/serve.py` hard-codes no port and no bind
address:

| variable | meaning | default |
|---|---|---|
| `ROSHAMBO_DEMO_HOST` | bind address | `127.0.0.1` |
| `ROSHAMBO_DEMO_PORT` | port | `8000` |
| `PORT` | port, used if the above is unset (what managed hosts set) | — |
| `ROSHAMBO_DEMO_ROOT_PATH` | path prefix when behind a reverse proxy | `""` |

`demo/lambda_entry.py` adapts the same app to AWS Lambda Function URL events (Mangum),
covered by `tests/test_demo_lambda_entry.py`; `infra/deploy_demo_lambda.py` packages and
deploys the static archive.

The command-line scripts below (`run_collision_demo.py`, `run_story.py`, `multivendor/`)
are **not** archived stubs: they still connect to a real CockroachDB cluster and print to
the terminal. The web app does not reflect what they do.

```bash
pip install -e ".[aws]"             # or: PYTHONPATH=src
export ROSHAMBO_DSN="postgresql://<user>@<cluster-host>:26257/roshambo?sslmode=verify-full"
export ROSHAMBO_SWARM_ID="demo"
export ROSHAMBO_EMBEDDING_PROVIDER="placeholder"   # see "Which embedder" below
```

Branded "Roshambo" as of 2026-07-25 (the Python package/import path is unchanged --
still `roshambo`, see `docs/HANDOFF.md`).

## The collision demo

```bash
# after installing and exporting ROSHAMBO_DSN/ROSHAMBO_SWARM_ID (see above)
python demo/run_collision_demo.py \
    --resource "s3-prefix:<your-bucket>/agent-runs/demo-run/"
```

Races **two different agent runtimes** for one resource:

* the AWS side -- `roshambo.aws.worker.lambda_handler`, either invoked for real
  against an already-deployed `roshambo-worker` Lambda (`--lambda-mode invoke`,
  needs AWS credentials and `infra/deploy_lambda.py deploy` to have run
  first) or called in-process as a structural dry run
  (`--lambda-mode local-simulate`, the default -- prints a clear warning that
  this does **not** demonstrate a second machine).
* the non-AWS side -- `demo/local_agent_worker.py`, a separate script that
  never imports boto3 and registers under a different `framework`/`host` in
  the `agents` table (`schema/001_init.sql`), standing in for "some other
  agent system" rather than a second copy of the Lambda worker.

The resource defaults to an S3-*prefix*-shaped string
(`s3-prefix:<bucket>/agent-runs/<run-id>/`), not a filename -- Roshambo
coordinates arbitrary named resources, and a bucket prefix is a concrete
"not a file" example. Whichever side loses gets a `ClaimDenied` naming the
winner and its intent (printed to the terminal -- this is the "Absage" the
video is meant to show), and both workers' own code then writes an
`outcome="abandoned"` trail recording that, so the collision leaves a
permanent record in Roshambo's memory, not just console output.

Verified against a real, locally started CockroachDB v25.4.0 node in this
build environment (no AWS credentials were available in that same session,
so only `--lambda-mode local-simulate` was exercised end to end); see
`docs/EVIDENCE-aws.md` for the exact commands, output, and an honest account
of which side won in each run (it is not rigged -- both sides can win).

### Collisions between agents from different vendors

Everything above runs inside this repository's own processes. For the same
collision between **Claude Code, OpenAI's Codex and Google's Antigravity** --
separate processes, separate sessions, three different vendors, coordinating
through nothing but the database -- see [`multivendor/`](multivendor/). That run
needs accounts with three model vendors, so it is a demonstration rather than a
test you are expected to repeat; the measured result is in
`docs/EVIDENCE-multivendor.md`, counting rules committed before the agents ran.

### If the connection fails with a certificate error

`sslmode=verify-full` makes libpq verify the cluster's certificate, and on a fresh machine
there may be no root certificate where it looks (`%APPDATA%\postgresql\root.crt` on
Windows, `~/.postgresql/root.crt` elsewhere). Download the CA chain from the cluster
console and point the DSN at it with `&sslrootcert=/path/to/root.crt` rather than
installing it host-wide — and do **not** work around it with `sslmode=require`, which
simply switches the check off. Recorded in `docs/EVIDENCE-cloud.md` (2026-07-26).

### Which embedder

`ROSHAMBO_EMBEDDING_PROVIDER=placeholder` selects `roshambo.memory.PlaceholderEmbedder`,
which hashes word tokens and character trigrams — the only offline embedder with any
retrieval signal, and the one the test suite uses. Its ranking is **lexical overlap, not
semantic similarity**. The `local` provider (`DeterministicEmbedder`) hashes the whole text
into uncorrelated vectors and makes `recall()` rank arbitrarily; `bedrock` is the real
semantic path and needs AWS credentials.

One consequence to know about: `roshambo.embeddings.get_embedder()` accepts only
`bedrock`/`local` (CONTRACT.md) and raises on `placeholder`, so `roshambo.aws.worker` — and
with it `run_collision_demo.py --lambda-mode local-simulate` — cannot run in the same
environment. Run that demo with `ROSHAMBO_EMBEDDING_PROVIDER=local` in a separate shell.

If you do switch to `bedrock`, note that Bedrock calls go to a **different AWS region**
than everything else — see "Two AWS regions, on purpose" below.

## Two AWS regions, on purpose

The CockroachDB cluster, the Lambda functions, and S3 all run in `eu-central-1`
(`ROSHAMBO_AWS_REGION`) — that is the latency-sensitive path the demo's lease/claim
timing numbers measure, so it stays regional. Bedrock calls (`roshambo.embeddings.BedrockEmbedder`,
`roshambo.aws.worker`'s Claude call) use a **separate** `ROSHAMBO_BEDROCK_REGION`,
defaulting to `us-east-2` (Ohio): Bedrock model access is granted per region, and this
project's AWS account lists Titan Text Embeddings V2 in `eu-central-1` but has an
on-demand quota of **0** there — new accounts do not get usable Bedrock model access in
every region automatically. `us-east-2` is not a proven-reliable alternative either: one
real `InvokeModel` call succeeded there, but its on-demand quota also reads 0 on every
check made since (`aws service-quotas list-service-quotas`). See
`docs/EVIDENCE-bedrock.md` for exactly what was tried, the one real success on record,
and what AWS reports — this is not resolved, only diagnosed. The ~100 ms cross-region
cost, when it does work, lands only on
embedding/Converse calls, never on a lease transaction. See `roshambo.config`'s
`DEFAULT_BEDROCK_REGION` docstring for the same reasoning in code, and
`tests/test_core_recall.py::test_recall_with_the_real_embedder` for the one test that
would exercise this path end to end — it has not yet completed (see the evidence file).

## Historical: the hackathon deployment

From 2026-07-30 until it was retired, the web app (then connected to the CockroachDB Cloud
cluster) ran as a Lambda Function URL in `eu-central-1`. None of this applies to the
static archive. What was measured then:

* Cold start (CloudWatch `REPORT` line, first invocation after deploy):
  `Init Duration: 2177.33 ms` + `Duration: 131.94 ms`, about 2.3 s billed. Warm requests:
  2-13 ms. Package: 8.7 MiB zipped.
* Reserved concurrency (planned: 5) could not be set because the AWS account's own
  `ConcurrentExecutions` limit was 10 total, and AWS enforces a mandatory 10-execution
  unreserved floor. `deploy_demo_lambda.py deploy` treats that failure as a non-fatal
  warning.
* Never measured: load/soak behaviour and cost over time.
* mangum 0.21.0 calls `asyncio.get_event_loop()`, which warns on Python 3.12.

## Play the demo script

`demo/run_story.py` plays the four beats of MANIFEST.md section 7 against a real cluster.
Run them one at a time and follow the terminal output:

```bash
python demo/run_story.py --beat 1   # three agents collide; one lease, two informed refusals
python demo/run_story.py --beat 2   # the winner hits a dead end and records it
python demo/run_story.py --beat 3   # a new session finds that failure and picks another route
python demo/run_story.py --beat 4   # a holder goes silent; the lease lapses and is taken over
```

What happens, beat by beat:

1. One agent gets the lease, two are refused, both told the winner and its intent. The
   winner keeps its lease.
2. The winner fails, records the failure and hands the lease back.
3. A new session searches in different words (the script prints the query as
   `reworded_query`) and the ranked hit list, unfiltered and filtered, contains the
   earlier failure.
4. A holder goes silent, the lease lapses and a *different* runtime takes over.

`--beat N` carries the winner, its lease and the failure trail between runs in
`demo/.story-state.json` (gitignored). `--all` runs all four in memory and writes nothing.

```bash
python demo/run_story.py --measure --rounds 10
```

repeats beat 1 and judges each round against the phase-4 acceptance criterion — exactly one
winner, exactly two denials, every denial naming the actual winner. It runs in its own
swarm (`<swarm_id>-measure`) so it does not disturb the counters of the main swarm.
Measured results: `docs/EVIDENCE-demo.md`.

## Known gap (see docs/HANDOFF.md, 2026-07-25)

`demo/queries.py` reads the `claims` table directly via `roshambo.db`'s
generic SQL helpers, because `roshambo.memory.Roshambo` has no bulk
"list active claims" method (only `who_has(resource)` for one resource at a
time, and `status()` for a count). Its second function, `recent_denials`,
reads `trails` directly for the same reason: `recall()` searches by vector,
and "the last n abandoned trails, newest first" is an ordinary query, not a
similarity question. This is a read-only, demo-only
workaround -- a `Roshambo.list_active_claims()` convenience method would let
this file go away. It now also `LEFT JOIN`s the `agents` table to resolve
each claim's `framework`/`host` (see `run_local_worker`'s and
`run_collision_demo`'s docstrings for how the join key -- reusing
`register_agent()`'s returned id as the claim's `agent_id` -- is kept
consistent); a claim made with an arbitrary hand-picked `agent_id` simply
shows no origin system rather than being dropped from the list.

## Not built here

* ECS Fargate hosting (MANIFEST.md marks it optional; `infra/` has no
  Fargate task definition).
* Auth. The web app serves only static example data, but it is not a production
  surface.
