"""Example / skeleton detection for contributors.

Copy this file, rename it, fill in the logic, and add your function to
``ALL_DETECTIONS`` in ``osiris/detections.py``.

See detections/README.md for the full design guide.
"""

# Import helpers from the core detection module
from osiris.detections import _dollars_per_token, _window_hours, HOURS_PER_MONTH


def detect_my_pattern(requests, samples, config):
    """Short description of the waste pattern this detection catches.

    Signal
    ------
    Describe what observable signal indicates waste is occurring.

    Logic
    -----
    Describe the algorithm: what you group/filter/compare, what threshold
    triggers a finding, how you compute the dollar estimate.

    Example finding
    ---------------
    Show what the emitted summary and fix text look like.
    """
    findings = []

    # --- Guard: return early if there's not enough data to fire ---
    if len(requests) < 2:
        return []

    # --- Pull any detection-specific config with a sensible default ---
    my_threshold = config.get("my_pattern_threshold", 10)

    # --- Core detection logic ---
    # dpt = cost_per_hour / host_tokens_per_hour ($/token)
    dpt = _dollars_per_token(config)
    hours = _window_hours(requests)

    # Example: find something wasteful
    wasted_tokens = 0  # replace with your computation
    if wasted_tokens == 0:
        return []

    monthly = wasted_tokens * dpt * (HOURS_PER_MONTH / hours)
    sev = "high" if monthly > 50 else "med" if monthly > 5 else "low"

    findings.append({
        "detection": "my_pattern",                    # snake_case, no spaces
        "fingerprint": "my_pattern:stable-key",       # stable for same waste instance
        "severity": sev,
        "monthly_waste_usd": round(monthly, 2),
        "summary": (f"Describe what was found and the scale of waste "
                    f"({wasted_tokens} wasted tokens in window)."),
        "fix": "One specific, actionable remediation step.",
        "evidence": {
            "wasted_tokens": wasted_tokens,
            "window_hours": round(hours, 3),
            # add any other raw numbers useful for debugging
        },
    })
    return findings


# When your detection is ready, add it to ALL_DETECTIONS in osiris/detections.py:
#
#   from osiris.detections import ALL_DETECTIONS
#   ALL_DETECTIONS.append(detect_my_pattern)
#
# Or directly edit the list at the bottom of osiris/detections.py.
