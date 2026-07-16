"""Report emitter: renders findings to markdown."""

import time

SEV_ORDER = {"high": 0, "med": 1, "low": 2, "info": 3}


def render_markdown(findings, config):
    now = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    total = sum(f["monthly_waste_usd"] or 0 for f in findings)
    lines = [
        "# Osiris — Inference Waste Report",
        "",
        f"*Generated {now} · host cost ${config['cost_per_hour']:.4f}/hr "
        f"(~${config['cost_per_hour'] * 730:.2f}/mo) · "
        f"{len(findings)} findings*",
        "",
        f"## Estimated recoverable waste: **${total:,.2f}/mo**",
        "",
        "> Monthly figures extrapolate the observed window to 730 hrs/mo — "
        "treat as order-of-magnitude until windows are longer.",
        "",
    ]
    for f in sorted(findings,
                    key=lambda x: (SEV_ORDER.get(x["severity"], 9),
                                   -(x["monthly_waste_usd"] or 0))):
        usd = f["monthly_waste_usd"]
        heading = (f"### [{f['severity'].upper()}] {f['detection']} — "
                   f"${usd:,.2f}/mo") if usd is not None else (
                   f"### [{f['severity'].upper()}] {f['detection']}")
        lines += [
            heading,
            "",
            f['summary'],
            "",
            f"**Fix:** {f['fix']}",
            "",
        ]
    if not findings:
        lines.append("No waste detected in this window. Either the fleet is "
                     "running efficiently or the detections need more signal.")
    return "\n".join(lines) + "\n"
