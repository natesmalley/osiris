"""Osiris daemon: scrape loop -> detections -> ledger -> report emission.

Usage
-----
# Single scrape (quickstart / CI):
  python3 -m osiris.daemon --config config.example.json --once

# Continuous loop (production):
  python3 -m osiris.daemon --config config.json

# Privacy mode (never store raw prompts):
  python3 -m osiris.daemon --config config.json --hash-prompts
"""

import argparse
import glob as _glob
import json
import os
import time

from .collectors import JsonlRequestLog, OllamaPoller
from .detections import ALL_DETECTIONS
from .ledger import Ledger
from .report import render_markdown

DEFAULTS = {
    "interval_s": 300,               # 5-minute scrape interval
    "cost_per_hour": 0.014,          # set to your host's hourly cost
    "host_tokens_per_hour": 1_800_000,
    "prefix_min_group": 3,
    "dupe_similarity": 0.92,
    "idle_threshold": 0.80,
    "hash_prompts": False,
    "request_log": "sample/requests.jsonl",
    "ollama_url": None,              # e.g. "http://127.0.0.1:11434"
    "ledger_path": "out/osiris.db",
    "report_dir": "out",
    "report_keep": 20,               # number of report files to retain; 0 = unlimited
}


def load_config(path):
    cfg = dict(DEFAULTS)
    if path:
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


def scrape_once(cfg, log, poller, ledger, window):
    new_requests = log.collect()
    window.extend(new_requests)
    # keep a rolling window (last hour of traffic max)
    cutoff = time.time() - 3600
    window[:] = [r for r in window if r["ts"] >= cutoff] or window[-2000:]
    samples = [poller.sample()] if poller else []

    n_new = n_upd = 0
    for detect in ALL_DETECTIONS:
        for f in detect(window, samples, cfg):
            result = ledger.upsert_finding(
                f["detection"], f["fingerprint"], f["severity"],
                f["monthly_waste_usd"], f["summary"], f["fix"], f["evidence"])
            if result == "new":
                n_new += 1
            else:
                n_upd += 1
    ledger.record_scrape(len(new_requests), n_new, n_upd)
    return len(new_requests), n_new, n_upd


def emit_report(cfg, ledger):
    findings = ledger.all_findings()
    md = render_markdown(findings, cfg)
    os.makedirs(cfg["report_dir"], exist_ok=True)
    path = os.path.join(cfg["report_dir"],
                        f"report-{time.strftime('%Y%m%d-%H%M%S')}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md)
    return path, findings


def prune_reports(cfg):
    """Delete oldest report files beyond ``report_keep`` limit."""
    keep = int(cfg.get("report_keep", 20))
    if keep <= 0:
        return
    pattern = os.path.join(cfg["report_dir"], "report-*.md")
    files = sorted(_glob.glob(pattern))
    for old in files[:-keep] if len(files) > keep else []:
        try:
            os.remove(old)
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser(description="Osiris inference waste daemon")
    ap.add_argument("--config", default=None)
    ap.add_argument("--once", action="store_true",
                    help="single scrape + report, then exit")
    ap.add_argument("--hash-prompts", action="store_true",
                    help="never keep raw prompt text (privacy mode)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.hash_prompts:
        cfg["hash_prompts"] = True

    os.makedirs(os.path.dirname(cfg["ledger_path"]) or ".", exist_ok=True)
    ledger = Ledger(cfg["ledger_path"])
    log = JsonlRequestLog(cfg["request_log"], hash_prompts=cfg["hash_prompts"])
    poller = OllamaPoller(cfg["ollama_url"]) if cfg.get("ollama_url") else None
    window = []

    try:
        while True:
            seen, n_new, n_upd = scrape_once(cfg, log, poller, ledger, window)
            path, findings = emit_report(cfg, ledger)
            prune_reports(cfg)
            total = sum(f["monthly_waste_usd"] or 0 for f in findings)
            print(f"[osiris] scrape: {seen} req | findings +{n_new}/~{n_upd} "
                  f"| est waste ${total:,.2f}/mo | report {path}")
            if args.once:
                break
            time.sleep(cfg["interval_s"])
    except KeyboardInterrupt:
        pass
    finally:
        ledger.close()


if __name__ == "__main__":
    main()
