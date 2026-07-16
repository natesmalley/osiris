"""Findings ledger: SQLite-backed memory of everything Osiris has seen."""

import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    detection TEXT NOT NULL,
    fingerprint TEXT NOT NULL,      -- stable id for dedupe across scrapes
    severity TEXT NOT NULL,         -- info | low | med | high
    monthly_waste_usd REAL,
    summary TEXT NOT NULL,
    fix TEXT,
    evidence TEXT,                  -- JSON blob
    UNIQUE(detection, fingerprint)
);
CREATE TABLE IF NOT EXISTS scrapes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    requests_seen INTEGER,
    findings_new INTEGER,
    findings_updated INTEGER
);
"""


class Ledger:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def upsert_finding(self, detection, fingerprint, severity, monthly_waste_usd,
                       summary, fix, evidence):
        """Insert new finding or refresh an existing one. Returns 'new'|'updated'."""
        cur = self.conn.execute(
            "SELECT id FROM findings WHERE detection=? AND fingerprint=?",
            (detection, fingerprint))
        row = cur.fetchone()
        ev = json.dumps(evidence, default=str)
        if row:
            self.conn.execute(
                "UPDATE findings SET ts=?, severity=?, monthly_waste_usd=?,"
                " summary=?, fix=?, evidence=? WHERE id=?",
                (time.time(), severity, monthly_waste_usd, summary, fix, ev, row[0]))
            self.conn.commit()
            return "updated"
        self.conn.execute(
            "INSERT INTO findings (ts, detection, fingerprint, severity,"
            " monthly_waste_usd, summary, fix, evidence) VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), detection, fingerprint, severity, monthly_waste_usd,
             summary, fix, ev))
        self.conn.commit()
        return "new"

    def record_scrape(self, requests_seen, findings_new, findings_updated):
        self.conn.execute(
            "INSERT INTO scrapes (ts, requests_seen, findings_new, findings_updated)"
            " VALUES (?,?,?,?)",
            (time.time(), requests_seen, findings_new, findings_updated))
        self.conn.commit()

    def all_findings(self):
        cur = self.conn.execute(
            "SELECT ts, detection, fingerprint, severity, monthly_waste_usd,"
            " summary, fix, evidence FROM findings"
            " ORDER BY monthly_waste_usd DESC NULLS LAST, ts DESC")
        cols = ["ts", "detection", "fingerprint", "severity",
                "monthly_waste_usd", "summary", "fix", "evidence"]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def close(self):
        self.conn.close()
