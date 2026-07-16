"""Detections v0: each takes (requests, samples, config) -> list of findings.

Finding schema
--------------
Each detection returns a list of dicts::

    {
        "detection":         str,   # detection name (snake_case)
        "fingerprint":       str,   # stable ID for dedup across scrapes
        "severity":          str,   # "high" | "med" | "low" | "info"
        "monthly_waste_usd": float, # extrapolated monthly dollar waste
        "summary":           str,   # one-paragraph human-readable finding
        "fix":               str,   # actionable remediation guidance
        "evidence":          dict,  # raw numbers backing the finding
    }

Adding a detection
------------------
1. Write a function matching the signature below.
2. Append it to ``ALL_DETECTIONS``.
3. See ``detections/README.md`` for the full contribution guide.

Cost model
----------
Config carries ``cost_per_hour`` (whole-host cost) and
``host_tokens_per_hour`` (sustainable throughput ceiling).
Dollar-per-wasted-token = cost_per_hour / host_tokens_per_hour.
Monthly extrapolation assumes the observed window repeats continuously —
labeled as an estimate in every report.
"""

import difflib
from collections import defaultdict

HOURS_PER_MONTH = 730


def _dollars_per_token(config):
    return config["cost_per_hour"] / max(1.0, config.get("host_tokens_per_hour", 1e6))


def _window_hours(requests, floor_s=60.0):
    if len(requests) < 2:
        return floor_s / 3600.0
    span = max(r["ts"] for r in requests) - min(r["ts"] for r in requests)
    return max(span, floor_s) / 3600.0


def detect_duplicate_prefix(requests, samples, config):
    """Groups of requests re-processing the same long prompt prefix.

    Signal
    ------
    Multiple requests share the first 512 characters of their prompt
    (same ``prefix_hash``). Without prefix caching at the serving layer,
    every request in the group pays full prefill cost for tokens that are
    byte-identical across the group.

    Logic
    -----
    - Group requests by ``(model, prefix_hash)``.
    - Flag groups with >= ``prefix_min_group`` members (default: 3).
    - Wasted tokens = (group_size - 1) * prefix_token_count (first is legit).
    - Extrapolate wasted tokens to monthly cost.

    Example finding
    ---------------
    ``40 requests to llama3:8b share an identical ~128-token prompt prefix;
    prefill is recomputed each time (5,040 wasted tokens in window).``
    Fix: enable prefix caching, or restructure prompts so static context
    comes before dynamic fields.
    """
    findings = []
    groups = defaultdict(list)
    for r in requests:
        groups[(r["model"], r["prefix_hash"])].append(r)
    dpt = _dollars_per_token(config)
    hours = _window_hours(requests)
    for (model, phash), grp in groups.items():
        if len(grp) < config.get("prefix_min_group", 3):
            continue
        prefix_tokens = min(g["prompt_tokens"] for g in grp)
        wasted_tokens = (len(grp) - 1) * prefix_tokens  # first compute is legit
        monthly = wasted_tokens * dpt * (HOURS_PER_MONTH / hours)
        sev = "high" if monthly > 50 else "med" if monthly > 5 else "low"
        findings.append({
            "detection": "duplicate_prefix",
            "fingerprint": f"{model}:{phash}",
            "severity": sev,
            "monthly_waste_usd": round(monthly, 2),
            "summary": (f"{len(grp)} requests to {model} share an identical "
                        f"~{prefix_tokens}-token prompt prefix; prefill is "
                        f"recomputed each time ({wasted_tokens} wasted tokens "
                        f"in window)."),
            "fix": ("Enable/verify prefix caching, or restructure the prompt "
                    "template so static system/context blocks come first and "
                    "dynamic fields (timestamps, ids) come last."),
            "evidence": {"group_size": len(grp), "prefix_tokens": prefix_tokens,
                         "window_hours": round(hours, 3)},
        })
    return findings


def detect_semantic_dupe(requests, samples, config):
    """Near-identical prompts that each paid for a full completion.

    Signal
    ------
    Two or more requests have prompts with character-level similarity above
    ``dupe_similarity`` (default: 0.92), yet each generated an independent
    full completion.

    Logic
    -----
    - Pairwise ``difflib.SequenceMatcher`` on normalized (lowercase, whitespace-
      collapsed) prompts, capped at ``dupe_compare_cap`` requests (O(n²) guard).
    - Cluster requests that are mutually similar.
    - Wasted tokens = sum of (prompt + completion) tokens for all but the first
      in each cluster.

    Example finding
    ---------------
    ``8 near-identical prompts (similarity ≥0.92) each generated a full
    completion (1,264 redundant tokens in window).``
    Fix: add an exact-match or semantic response cache in front of the model.
    """
    findings = []
    threshold = config.get("dupe_similarity", 0.92)
    cap = config.get("dupe_compare_cap", 400)  # O(n^2) guard
    dpt = _dollars_per_token(config)
    hours = _window_hours(requests)
    pool = [r for r in requests if r.get("prompt")][:cap]
    seen = set()
    for i in range(len(pool)):
        if i in seen:
            continue
        cluster = [pool[i]]
        a = " ".join(pool[i]["prompt"].lower().split())
        for j in range(i + 1, len(pool)):
            if j in seen:
                continue
            b = " ".join(pool[j]["prompt"].lower().split())
            if difflib.SequenceMatcher(None, a, b).ratio() >= threshold:
                cluster.append(pool[j])
                seen.add(j)
        if len(cluster) < 2:
            continue
        wasted = sum(r["prompt_tokens"] + r["completion_tokens"]
                     for r in cluster[1:])
        monthly = wasted * dpt * (HOURS_PER_MONTH / hours)
        sev = "high" if monthly > 50 else "med" if monthly > 5 else "low"
        findings.append({
            "detection": "semantic_dupe",
            "fingerprint": f"{cluster[0]['model']}:{cluster[0]['prefix_hash']}:sem",
            "severity": sev,
            "monthly_waste_usd": round(monthly, 2),
            "summary": (f"{len(cluster)} near-identical prompts "
                        f"(similarity \u2265{threshold}) each generated a full "
                        f"completion ({wasted} redundant tokens in window)."),
            "fix": ("Add a semantic/response cache in front of the model "
                    "(report-only candidate: exact-match cache is safe; "
                    "semantic cache needs a correctness review)."),
            "evidence": {"cluster_size": len(cluster),
                         "window_hours": round(hours, 3)},
        })
    return findings


def detect_idle_capacity(requests, samples, config):
    """Paid-for host with models loaded but little/no in-flight work.

    Signal
    ------
    The fraction of the observation window not covered by active request
    latency exceeds ``idle_threshold`` (default: 0.80 = 80% idle).

    Logic
    -----
    - ``busy_s`` = sum of all request ``latency_ms`` / 1000.
    - ``idle_frac`` = 1 - (busy_s / window_seconds).
    - Monthly waste = cost_per_hour × 730 × idle_frac.

    Example finding
    ---------------
    ``Host is ~97% idle by wall-clock (48s busy over 600s). At $0.01/hr
    that is idle spend, not throughput.``
    Fix: consolidate workloads onto fewer/cheaper hosts, or route additional
    batch jobs to reclaim the idle time.
    """
    ok_samples = [s for s in samples if s.get("ok")]
    if not ok_samples and not requests:
        return []
    hours = _window_hours(requests) if requests else 1.0
    busy_s = sum(r["latency_ms"] for r in requests) / 1000.0
    idle_frac = max(0.0, 1.0 - busy_s / (hours * 3600.0))
    if idle_frac < config.get("idle_threshold", 0.80):
        return []
    monthly = config["cost_per_hour"] * HOURS_PER_MONTH * idle_frac
    return [{
        "detection": "idle_capacity",
        "fingerprint": "host",
        "severity": "high" if idle_frac > 0.95 else "med",
        "monthly_waste_usd": round(monthly, 2),
        "summary": (f"Host is ~{idle_frac:.0%} idle by wall-clock "
                    f"({busy_s:.0f}s busy over {hours * 3600:.0f}s). "
                    f"At ${config['cost_per_hour']:.4f}/hr that is idle spend, "
                    f"not throughput."),
        "fix": ("Consolidate workloads onto fewer/cheaper hosts, downshift "
                "instance size, or route batch jobs to reclaim idle time."),
        "evidence": {"idle_fraction": round(idle_frac, 4),
                     "busy_seconds": round(busy_s, 1),
                     "samples": len(ok_samples)},
    }]


ALL_DETECTIONS = [
    detect_duplicate_prefix,
    detect_semantic_dupe,
    detect_idle_capacity,
]
