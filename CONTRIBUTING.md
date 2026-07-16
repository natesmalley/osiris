# Contributing to Osiris

The primary contribution hook is **adding a detection**. A detection is a
pure function — about 30 lines — that takes the current request window and
config and returns a list of findings.

---

## Adding a detection

### 1. The detection interface

```python
def detect_my_pattern(requests: list[dict], samples: list[dict], config: dict) -> list[dict]:
    """One-line description of what waste pattern this catches.

    Args:
        requests: Normalized request records in the current sliding window
                  (last hour of traffic, up to 2,000 records).
        samples:  Capacity samples from pollers (e.g. OllamaPoller.sample()).
                  Empty list if no poller is configured.
        config:   Merged daemon config dict. Keys include cost_per_hour,
                  host_tokens_per_hour, and any detection-specific keys
                  you add with sensible defaults.

    Returns:
        List of finding dicts. Return [] if no pattern is found.
    """
    findings = []
    # ... your logic ...
    return findings
```

### 2. Finding schema

Every item in the returned list must be a dict with these keys:

| Key | Type | Description |
|---|---|---|
| `detection` | `str` | Snake-case name matching your function suffix: `"my_pattern"` |
| `fingerprint` | `str` | Stable string ID — same pattern, same data → same fingerprint. Used for dedup across scrapes. |
| `severity` | `str` | `"high"` / `"med"` / `"low"` / `"info"` |
| `monthly_waste_usd` | `float` | Extrapolated monthly dollar waste. Use `HOURS_PER_MONTH = 730`. |
| `summary` | `str` | One-paragraph human-readable description of the finding. |
| `fix` | `str` | One specific actionable remediation step. |
| `evidence` | `dict` | Raw numbers that back the finding (group sizes, token counts, etc.) |

### 3. Dollar attribution

Use the helpers already in `detections.py`:

```python
from osiris.detections import _dollars_per_token, _window_hours, HOURS_PER_MONTH

dpt = _dollars_per_token(config)          # cost_per_hour / host_tokens_per_hour
hours = _window_hours(requests)            # span of the current window in hours
monthly = wasted_tokens * dpt * (HOURS_PER_MONTH / hours)
```

### 4. Register your detection

Add it to `ALL_DETECTIONS` in `osiris/detections.py`:

```python
ALL_DETECTIONS = [
    detect_duplicate_prefix,
    detect_semantic_dupe,
    detect_idle_capacity,
    detect_my_pattern,   # <-- add here
]
```

### 5. Test it

Add a synthetic case to `scripts/gen_synthetic.py` that exercises your
detection, regenerate the sample, and run `--once` to confirm it fires:

```bash
python3 scripts/gen_synthetic.py > sample/requests.jsonl
python3 -m osiris.daemon --config config.example.json --once
cat out/report-*.md | grep my_pattern
```

See `detections/README.md` for the annotated example and design notes.

---

## PR guidelines

- Keep detections focused — one waste pattern per function.
- No new runtime dependencies unless unavoidable.
- Include a synthetic test case in `gen_synthetic.py`.
- Dollar attribution must be labeled as an estimate; don't make precision
  claims the data can't support.
- If your detection has O(n²) or worse complexity, add a `cap` config key
  with a sensible default (see `dupe_compare_cap` in `detect_semantic_dupe`).

---

## Adding a collector

Collectors live in `osiris/collectors.py`. A collector needs:

- A constructor that accepts any relevant config (URL, path, credentials).
- A `collect()` method that returns a list of normalized request dicts,
  OR a `sample()` method that returns a single capacity sample dict.

Wire it up in `daemon.py` based on a new config key.

---

Questions? Open an issue or start a discussion on GitHub.
