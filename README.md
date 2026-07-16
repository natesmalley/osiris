# Osiris

**Cost waste detection for self-hosted LLM inference.**

Osiris watches your self-hosted inference fleet, fires findings when it
detects waste patterns, and tells you how much each pattern is costing you
per month — with a specific, actionable fix for each one.

It is not a dashboard. Observability tools already track your spend. Osiris
*detects* why spend is higher than it needs to be.

---

## What it is

Most LLM cost-monitoring tools give you a running total. Osiris gives you
findings — named waste patterns with a price tag and a fix:

- **Severity rating** (`high` / `med` / `low`)
- **Dollar attribution** — estimated monthly waste per finding
- **Fix guidance** — one specific thing to change

The daemon runs a scrape loop (default: every 5 minutes), ingests your
request logs and optional Ollama capacity data, runs detection rules against
a sliding window, deduplicates findings in a SQLite ledger, and emits a
markdown report.

```
[osiris] scrape: 48 req | findings +2/~1 | est waste $12.40/mo | report out/report-20260716-120000.md
```

---

## 60-second quickstart (synthetic data)

```bash
git clone https://github.com/changeoptics/osiris
cd osiris

# Generate synthetic telemetry that triggers all three detections
python3 scripts/gen_synthetic.py > sample/requests.jsonl

# Run one scrape cycle
python3 -m osiris.daemon --config config.example.json --once

# Read the report
cat out/report-*.md
```

No external dependencies beyond Python 3.8+ stdlib.

---

## The three detections

### `duplicate_prefix` — prefix cache waste

**Signal:** Multiple requests share the same leading prompt bytes — a static
system prompt, context block, or few-shot template — but the serving layer
re-processes those bytes from scratch every time.

**Logic:** Osiris fingerprints the first 512 characters of each request's
prompt. When it finds a group of 3+ requests with the same fingerprint and
model, it computes how many tokens were re-processed unnecessarily and
extrapolates to a monthly dollar figure.

**Example finding:**

```
[HIGH] duplicate_prefix — $18.40/mo

40 requests to llama3:8b share an identical ~128-token prompt prefix;
prefill is recomputed each time (5,040 wasted tokens in window).

Fix: Enable/verify prefix caching, or restructure the prompt template so
static system/context blocks come first and dynamic fields (timestamps, ids)
come last.
```

---

### `semantic_dupe` — redundant completions

**Signal:** Multiple requests ask essentially the same thing in slightly
different words, each generating a full independent completion.

**Logic:** Osiris normalizes prompts (lowercase, whitespace-collapsed) and
computes pairwise `SequenceMatcher` similarity across the request window
(capped at 400 requests to bound the O(n²) cost). Pairs above the similarity
threshold (default: 0.92) are clustered. The wasted tokens are the prompt +
completion tokens for every duplicate beyond the first.

**Example finding:**

```
[LOW] semantic_dupe — $0.34/mo

8 near-identical prompts (similarity ≥0.92) each generated a full
completion (1,200 redundant tokens in window).

Fix: Add a semantic/response cache in front of the model. Exact-match
cache is safe; semantic cache needs a correctness review.
```

---

### `idle_capacity` — paid compute sitting empty

**Signal:** Your host is running and has models loaded (or is simply
reachable) but handles little or no actual inference traffic during the
observation window.

**Logic:** Busy time is approximated as the sum of all request latencies.
Idle fraction = 1 − (busy_seconds / window_seconds). If idle fraction
exceeds `idle_threshold` (default: 0.80), Osiris fires a finding scaled
by your `cost_per_hour`.

**Example finding:**

```
[HIGH] idle_capacity — $8.76/mo

Host is ~97% idle by wall-clock (48s busy over 600s). At $0.014/hr
that is idle spend, not throughput.

Fix: Consolidate workloads onto fewer/cheaper hosts, downshift instance
size, or route batch jobs to reclaim idle time.
```

---

## Collectors (pluggable inputs)

Osiris currently ships two collectors:

| Collector | What it does |
|---|---|
| `JsonlRequestLog` | Tails a JSONL file of request records. Tracks file offset between scrapes so it only reads new lines. |
| `OllamaPoller` | Polls Ollama `/api/ps` once per scrape for in-flight/loaded model state. |

**JSONL record shape** (extra fields are ignored):

```json
{
  "ts": 1700000000.0,
  "model": "llama3:8b",
  "prompt": "...",
  "prompt_tokens": 128,
  "completion_tokens": 64,
  "latency_ms": 1200
}
```

Adding a new collector (vLLM metrics endpoint, OpenAI-compatible proxy tap,
OpenTelemetry span receiver, etc.) is straightforward — see
[`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## Privacy guardrail

Run with `--hash-prompts` (or set `"hash_prompts": true` in config) to
prevent raw prompt text from ever being stored. In this mode Osiris keeps
only:
- A SHA-256 hash of the prompt's first 512 characters (for prefix grouping)
- A SHA-256 sketch of the normalized prompt text (for similarity clustering)

Dollar attribution and severity ratings work identically. The daemon never
phones home; all data stays local.

---

## Configuration

Copy `config.example.json` and edit:

```json
{
  "interval_s": 300,
  "cost_per_hour": 0.50,
  "host_tokens_per_hour": 4000000,
  "request_log": "/var/log/inference/requests.jsonl",
  "ollama_url": "http://127.0.0.1:11434",
  "ledger_path": "out/osiris.db",
  "report_dir": "out",
  "report_keep": 20,
  "hash_prompts": false
}
```

| Key | Default | Description |
|---|---|---|
| `interval_s` | `300` | Scrape interval in seconds. Minimum recommended: 300. |
| `cost_per_hour` | `0.014` | Host hourly cost in USD. Drive the dollar attribution. |
| `host_tokens_per_hour` | `1800000` | Sustainable token throughput ceiling. Used to compute $/token. |
| `ollama_url` | `null` | Enable Ollama polling for idle-capacity detection. |
| `report_keep` | `20` | Max report files to retain. Oldest deleted after each scrape. 0 = unlimited. |
| `hash_prompts` | `false` | Privacy mode: never store raw prompt text. |
| `prefix_min_group` | `3` | Min group size to fire a `duplicate_prefix` finding. |
| `dupe_similarity` | `0.92` | Similarity threshold for `semantic_dupe`. |
| `idle_threshold` | `0.80` | Idle fraction threshold for `idle_capacity`. |

---

## Roadmap

- [ ] vLLM metrics endpoint collector (exposes per-request latency natively)
- [ ] OpenAI-compatible proxy tap (instrument any OpenAI-API-compatible server)
- [ ] `wrong_placement` detection — latency/token baseline vs hardware spec
- [ ] `model_sprawl` detection — models loaded but receiving < N req/day
- [ ] OpenTelemetry GenAI span ingest path
- [ ] `--watch` mode: stream findings to stdout as they fire (no report file)

Contributions welcome — adding a detection is ~30 lines. See
[`CONTRIBUTING.md`](CONTRIBUTING.md) and [`detections/README.md`](detections/README.md).

---

## Status

v0.1 — early. The three detections are synthetic-verified and have been used
against real inference telemetry. Dollar attribution is order-of-magnitude
until you have multi-hour windows.

Built by [Change Optics AI](https://changeoptics.ai). Apache-2.0.
