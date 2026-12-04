# Lucky V2.6 reproducible acceptance

The fixed banks contain 20 development and 12 held-out synthetic tasks. Expected endings are **workflow contracts**, not independently approved medical reference answers. All health suitability and reference-answer review remain `pending`. Record the first held-out result separately from any repair/recovery run; never replace it with the latest pass rate. `quality-summary.json` separates these numbers.

All paid runners share one existing `usage.json`: CNY 15, 150 actual HTTP model requests, at most two in flight, SDK/HTTP transport retries zero, output at most 4096 tokens (chat 1600; planner 4000). Unknown usage/authentication stops further calls. Responses, failed attempts and source hashes remain available. No Demo fallback. Never reset the ledger to continue a run.

Use Linux with bubblewrap, the application `.venv-2`, cached BGE/reranker models and an **isolated public-only** built knowledge index. The evidence bundle contains the exact public index. To build another outside product data, set `LUCKY_SYNTHETIC=1 LUCKY_RAG_INDEX_DIR=/tmp/your-public-index` and run `.venv-2/bin/python -B scripts/build-knowledge.py` after preparing the pinned model weights. Never copy a directory containing user health, conversations or Memory.

```bash
cd .
RUN_ROOT=$(mktemp -d /tmp/lucky24-live-v26-XXXXXX)
export LUCKY26_ALLOW_PAID=1
.venv-2/bin/python -B -m scripts.acceptance.v26_live --root "$RUN_ROOT" --rag-index /tmp/your-public-index --split development --price-checked 2026-11-14
# Freeze the implementation before the first held-out run.
.venv-2/bin/python -B -m scripts.acceptance.v26_live --root "$RUN_ROOT" --split holdout
.venv-2/bin/python -B -m scripts.acceptance.v26_history_followup --root "$RUN_ROOT"
.venv-2/bin/python -B -m scripts.acceptance.v26_reopen --root "$RUN_ROOT"
.venv-2/bin/python -B -m scripts.acceptance.v26_summarize --root "$RUN_ROOT"
```

`Settings.from_env()` reads the existing server configuration without changing it. API credentials never enter the evidence files. The fixture clock starts 2026-11-14 and advances by file, not by changing the server clock. Pricing was verified on 2026-11-14; on a later date verify the official prices and update the pricing/check-date guard before making new paid calls. These are usage-based estimates, not provider billing statements.

For a specific explicit recovery, use `--cases H10 --split holdout --purpose recovery`; this does not change the first held-out score. Synthetic operator approval is used only to exercise completed fictional weeks; Agents never acquire approval tools, and final candidates remain unpublished. Free research traffic uses PubMed/Europe PMC directly, not paid built-in Search/Fetch tools.

The mobile runner requires a writable **temporary frontend copy** including node_modules, e2e and configs (build there; keep the product build untouched):

```bash
.venv-2/bin/python -B -m scripts.acceptance.v26_browser --root "$RUN_ROOT" --frontend /tmp/your-ui/frontend
```

It starts the real application and a separate durable Worker on dedicated loopback ports, then runs `frontend/e2e/planning-v26.spec.ts`. Failed attempts and screenshots are retained. The regression config `playwright.v26-regression.config.ts` uses the existing offline chat fixture and real local BGE/Chroma/reranker; set `LUCKY26_REGRESSION_ROOT` to a fresh `/tmp/lucky26-regression-*` containing the public-only `rag` index. Two legacy live-browser tests intentionally stay skipped because their paid traffic bypasses this ledger; V2.6 has its own metered real-browser test.

Offline checks: `.venv-2/bin/python -B -m pytest tests -q`, then `vitest run`, `tsc -b`, `vite build` in the temporary frontend. Also run existing `playwright.lucky2.config.ts`, `playwright.v21.config.ts`, `playwright.v22.config.ts` against fresh synthetic directories; their demo fixtures are offline regressions only and never replace paid acceptance.

Food rebuilding: `scripts/data/build_foods_v26.py --help` takes the official Foundation archive and exact selection. Raw selected records, archive hash, units, release, record dates and CC0 provenance are versioned under `knowledge/v26`. No personal intake is inferred from food references.
