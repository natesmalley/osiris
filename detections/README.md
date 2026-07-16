# Writing a Detection

A detection is a pure Python function — typically 25–40 lines — that
inspects the current request window and returns waste findings. This
directory is where community-contributed detections live before they
are upstreamed into `osiris/detections.py`.

---

## Anatomy of a detection

```python
def detect_model_sprawl(requests, samples, config):
    """Models loaded in VRAM with negligible traffic — deadweight GPU hours.

    Signal: a model has been loaded for N minutes but received fewer than
    ``sprawl_min_requests`` (default: 5) requests in the window.

    Logic: count requests per (model) in the window. Cross-reference with
    the loaded model list from OllamaPoller samples. Flag any model that
    is loaded but below the activity threshold.
    """
    findings = []
    min_req = config.get("sprawl_min_requests", 5)
    ok_samples = [s for s in samples if s.get("ok")]
    if not ok_samples:
        return []

    from collections import Counter
    req_by_model = Counter(r["model"] for r in requests)

    # In a real implementation you'd cross-reference the loaded_models list.
    # This skeleton shows the pattern.
    for model, count in req_by_model.items():
        if count < min_req:
            findings.append({
                "detection": "model_sprawl",
                "fingerprint": f"sprawl:{model}",
                "severity": "low",
                "monthly_waste_usd": None,   # hard to quantify without VRAM cost
                "summary": (f"{model} received only {count} request(s) in the "
                            f"observation window but may still be occupying VRAM."),
                "fix": ("Consider unloading low-traffic models to free VRAM for "
                        "active models, or consolidate to a smaller model set."),
                "evidence": {"model": model, "request_count": count},
            })
    return findings
```

---

## Design checklist

- [ ] Function name follows `detect_<snake_case_pattern>` convention
- [ ] Docstring explains: signal, logic, example finding
- [ ] Returns `[]` fast when there's not enough data to fire
- [ ] `fingerprint` is stable for the same underlying pattern (same input →
      same fingerprint; different scrape of same waste → same dedup key)
- [ ] Dollar estimate is clearly labeled as approximate (or `None` if
      genuinely impossible to compute)
- [ ] O(n²) loops have a cap with a config key + sensible default
- [ ] Tested end-to-end with a synthetic case in `gen_synthetic.py`

---

## Config conventions

Add detection-specific thresholds as config keys with defaults in your
function:

```python
min_req = config.get("sprawl_min_requests", 5)
```

Document them in the function docstring. Users set them in `config.json`.

---

## Testing your detection locally

```bash
# Add your test case to gen_synthetic.py, then:
python3 scripts/gen_synthetic.py > sample/requests.jsonl
python3 -m osiris.daemon --config config.example.json --once
cat out/report-*.md
```

To keep the sample clean after testing:

```bash
python3 scripts/gen_synthetic.py > sample/requests.jsonl
```

---

See [`CONTRIBUTING.md`](../CONTRIBUTING.md) for the full PR process.
