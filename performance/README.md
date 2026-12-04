# Lucky V2.4 performance and recovery experiments

All runners use synthetic SQLite and checkpoints under `/tmp/lucky24-*`. They bind loopback ports, blank model keys for load tests, and run services with the repository mounted read-only through Linux `bubblewrap`. They never migrate or restart the production deployment. Locust runs in a separate environment so its gevent patching cannot affect the FastAPI process.

## Install the load tool

```bash
python3 -m venv /tmp/lucky24-tools/venv
/tmp/lucky24-tools/venv/bin/pip install -r performance/requirements.txt
```

Use the existing application environment (`.venv-2` on this host). Supply a built **public-only** knowledge index; the evidence archive includes the exact public index used for these tests. Build the public index as shown in the repository README. Pass `--rag-index` or set `LUCKY24_PUBLIC_INDEX`.

```bash
.venv-2/bin/python -B -m performance.run_matrix --phase before --rag-index /tmp/public-lucky-index
.venv-2/bin/python -B -m performance.run_matrix --phase after --optimized --no-admission --rag-index /tmp/public-lucky-index
.venv-2/bin/python -B -m performance.run_matrix --phase bounded --optimized --rag-index /tmp/public-lucky-index
.venv-2/bin/python -B -m performance.run_matrix --phase durable --optimized --durable --workloads D --rag-index /tmp/public-lucky-index
.venv-2/bin/python -B -m performance.summarize /tmp/lucky24-before-PRINTED_DIRECTORY
.venv-2/bin/python -B -m performance.faults
.venv-2/bin/python -B -m performance.circuit_experiment
```

The A/B/C/D workloads and 1/5/10/20 users are separate cells, each starting from the same seed (730 health days, 100 conversations and 2000 messages). Default load duration is 12 seconds, with bounded drain time. This is a short capacity experiment, not a sustained production SLO. P99 with fewer than 1000 samples is unstable. C is an explicitly repeated public query with a warmed local BGE index: its cached rate is not uncached embedding capacity. D validates two tools and saved reply, not merely HTTP 200. Durable D records `TASK durable-chat-completion` independently of submission and polling HTTP traffic. Failed and aborted iterations remain in the evidence.

`--wal` is an explicit experiment; the default keeps the original journal mode and full durability. WAL did not solve this host's measured write contention. `--optimized --no-admission` isolates query/cache changes; `--optimized` additionally applies concurrency policy, which must not be presented as a throughput optimization.

Controlled fake faults: `LUCKY_FAKE_LLM_DELAY=0.08`, `LUCKY_FAKE_LLM_FAULTS='{"1":"429","2":"503","4":"timeout"}'`. These are synthetic-only adapters, never a fallback for real model failures.

## Enable the durable application on a synthetic database

The API and Worker must have the same environment, code and local DB path. Use one local filesystem; this is not a multi-host deployment. The existing `Settings.from_env()` loads credentials without writing them to configuration or output.

```bash
export LUCKY_DB_PATH=/tmp/lucky24-my-demo/synthetic.sqlite
export LUCKY_SYNTHETIC=1 LUCKY_SYNTHETIC_DATE=2026-11-13
export LUCKY_PLANNING_ENABLED=1 LUCKY_PLANNING_ROLLING_ENABLED=1 LUCKY_AGENT_PRODUCT_ENABLED=1
export LUCKY_TASKS_ENABLED=1 LUCKY_CONCURRENCY_ENABLED=1 LUCKY_PERFORMANCE_ENABLED=1
export LUCKY_DB_BATCH_READS=1 LUCKY_PUBLIC_CACHE_ENABLED=1 LUCKY_LLM_STREAM_METRICS=1
export LUCKY_PERFORMANCE_PATH=/tmp/lucky24-my-demo/metrics.jsonl
# Two separate terminals, same environment:
.venv-2/bin/python -m uvicorn backend.api.app:create_app --factory --host 127.0.0.1 --port 18124
.venv-2/bin/python -m backend.tasks.worker
```

The formal frontend enables durable submission when healthcheck returns `tasks_enabled`. `/api/tasks` accepts only declared existing business contracts; GET returns progress and trace ID. POST `/{id}/cancel` requests cancellation; `/{id}/resume` reuses the task and known Provider responses. Queues, global per-database Agent/Provider permits, finite deadlines and bounded backoff are configured in `Settings`. Default Agent limit 8, Provider 4, waiting tickets 12, durable queue 32, running jobs 2. API overload returns 429/503 with `Retry-After`; callers reuse the original idempotency key. No reliable web login exists, so this does not claim authenticated multi-tenant quotas. Each synthetic user in real acceptance has a separate database.

Graceful Worker shutdown drains accepted calls within the job deadline. A killed owner is replaced after its lease; every business write checks the durable fence in the same transaction. A completed response is replayed without a second request or token charge. An outcome-unknown request stops in `needs_review`, and cannot be resumed automatically. An expired or changed planning snapshot still requires a new reviewed candidate. Human approval remains outside the Agent tool set.

The task table, LangGraph checkpoint and business publication receipt have different responsibilities. A task becoming ready does not approve its plan. Publication receipts remain the authority if a checkpoint write fails after commit. Do not simply add Uvicorn workers and claim horizontal scaling.

## Paid acceptance (explicit authorization required)

```bash
.venv-2/bin/python -B -m performance.live
# Continue with the printed root and the SAME ledger:
.venv-2/bin/python -B -m performance.live_followup /tmp/lucky24-live-PRINTED_DIRECTORY
.venv-2/bin/python -B -m performance.run_browser --root /tmp/lucky24-live-PRINTED_DIRECTORY --frontend /tmp/isolated-frontend/frontend
.venv-2/bin/python -B -m performance.verify_live_state /tmp/lucky24-live-PRINTED_DIRECTORY mobile-final
```

Make the isolated frontend by copying `frontend/` and its dependencies into a new `/tmp` directory; build there. `run_browser --scenario mobile-final` runs the complete formal mobile UI with a separate real Worker. No production `dist` is written. The ledger caps cumulative spend at CNY 15, 120 actual POSTs, concurrency 3 and 4096 output tokens; SDK retries are zero. Search/Fetch billing endpoints are prohibited. Unknown usage, authentication errors or the cap stop further paid calls. Raw prompts/responses are synthetic only, with the existing key redacted. SSE capture handles identity/gzip/zstd. `reconcile_live` is a one-shot, offline exact-request-hash check against an actual saved SDK response; it refuses ambiguous or missing usage and never invents token counts.

## V2.5 write stability comparison

V2.5 keeps the same SQLite transactions and `synchronous=FULL`. It reuses idle
connections (16 per cache, exclusive thread-bound leases), uses a separate
read-only cache for Agent tools, and gives explicit `BEGIN IMMEDIATE` writes a
bounded FIFO admission order within each process. The 64 waiting tickets and
SQLite BEGIN acquisition share the original two-second wait deadline. SQLite
still arbitrates other processes. This does not provide distributed admission
or horizontal scaling. Implicit short writes still use SQLite's own locking.

`LUCKY_DB_CONNECTION_CACHE=1` and `LUCKY_DB_WRITE_FAIRNESS=1` enable the changes
(defaults in V2.5). Set both to `0` for the previous connection policy. WAL
remains opt-in; the V2.5 B comparison uses the original DELETE journal and FULL
synchronization. No production migration is required for these changes.

```bash
# Sequential B and D, both versions, identical seed, 1/5/10/20 VUs,
# 60 seconds per cell, three repetitions. No model API calls.
LUCKY24_PUBLIC_INDEX=/tmp/public-only-index \
.venv-2/bin/python -B -m performance.run_v25 \
  --baseline-archive performance/baselines/v24-source.tar.gz --duration 60 --repetitions 3

# Analyze existing raw matrices without rerunning requests:
.venv-2/bin/python -B -m performance.analyze_v25 /tmp/v25-analysis \
  /tmp/PRINTED_BEFORE_MATRIX /tmp/PRINTED_AFTER_MATRIX

# Separate-process failure injection, same non-WAL V2.5 connection policy:
LUCKY_DB_CONNECTION_CACHE=1 LUCKY_DB_WRITE_FAIRNESS=1 LUCKY_DB_WAL=0 \
.venv-2/bin/python -B -m performance.faults
```

The public baseline archive contains the source needed for the V2.4 side of the benchmark. `v25_baseline_probes.patch` adds only
the shared measurement and repetition harness to an exported copy, never to the
working checkout. Every cell starts with the same seed byte hash; writes then
naturally add different numbers of records according to achieved throughput.
Raw `requests.jsonl` includes completion during graceful drain; the final Locust
CSV may have been exported just before those last completions. The analysis
uses all raw completion events, counts 429/503 as failures, separates endpoints
and repeats, and marks P99 unstable below 1,000 successes per individual run.
D uses a 0.75-second fake response delay, two tools and persisted reply checks;
task throughput includes drain time and is separate from submission/poll RPS.

Single-change 15-second pilots are diagnostic evidence, not stability acceptance.
The final B/D runs are at least 60 seconds and three repeats. Synthetic services
must finish before fault, browser or paid acceptance runs begin.

V2.5 representative paid regression (existing DeepSeek key; do not run as a
load generator):

```bash
LUCKY25_ALLOW_PAID=1 .venv-2/bin/python -B -m performance.live_v25
# A restore-only retry cannot send model requests:
.venv-2/bin/python -B -m performance.live_v25 --reopen-only /tmp/lucky24-live-v25-PRINTED
# Verify archive/export/seed preparation without running the 48 load cells:
.venv-2/bin/python -B -m performance.run_v25 --prepare-only
```

The V2.5 paid wrapper caps its separate cross-process ledger at CNY 5, 40
requests and concurrency 3. It calls the existing real acceptance runners;
three synthetic users have separate databases, not an invented shared-user
identity. Plans remain unapproved. Do not interpret schema/constraint checks
as a scientific or medical suitability review. Recheck the official pricing
before future paid runs; the recorded price check is 2026-11-13.

`performance.verify_v25 --seed /tmp/lucky24-SEED --out /tmp/consistency.json
MATRIX_DIR ...` opens only synthetic databases in read-only mode. It checks
SQLite integrity and foreign keys, matches every successful meal/health write
to persisted meal/audit rows, verifies one unchanged approval receipt, and
matches completed tasks to exactly two saved messages and two journaled fake
Provider steps. Run it after stopping all load cells.
