"""Prometheus metrics, rebuilt from the job table so counters survive across runs.

Written as a node_exporter textfile (<dest>/.carddrop/metrics.prom) or served with
`card-drop metrics --serve`. The SLOs in slo/card-drop.yaml are written against these names.
"""

from __future__ import annotations

from pathlib import Path

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from . import db

RATIO_BUCKETS = (0.25, 0.5, 1.0, 2.0, 4.0, 8.0)  # card-to-review seconds per second of footage
STAGE_BUCKETS = (0.5, 1, 5, 15, 60, 300, 900, 3600)


def registry(dest: Path) -> CollectorRegistry:
    reg = CollectorRegistry()
    offloads = Counter("carddrop_offloads", "Finished offloads by result", ["result"], registry=reg)
    bytes_ = Counter("carddrop_offload_bytes", "Bytes copied and verified", registry=reg)
    jobs = Counter("carddrop_jobs", "Pipeline jobs by stage and result", ["stage", "result"], registry=reg)
    ratio = Histogram(
        "carddrop_card_to_review_ratio",
        "Card-to-review time divided by footage duration (SLO: p95 under 2.0)",
        buckets=RATIO_BUCKETS,
        registry=reg,
    )
    c2r = Histogram(
        "carddrop_card_to_review_seconds",
        "Seconds from offload start to review-ready",
        buckets=STAGE_BUCKETS,
        registry=reg,
    )
    stage = Histogram("carddrop_stage_seconds", "Wall time per job", ["stage"], buckets=STAGE_BUCKETS, registry=reg)
    running = Gauge("carddrop_offloads_running", "Offloads in progress", registry=reg)
    for r in ("verified", "mismatch", "incomplete"):
        offloads.labels(r)  # export zeros so rate() works from the first scrape
    con = db.connect(dest)
    for row in con.execute("SELECT * FROM offloads"):
        if row["status"] == "running":
            running.inc()
            continue
        offloads.labels(row["status"]).inc()
        if row["status"] == "verified":
            bytes_.inc(row["bytes"] or 0)
        if row["review_ready_at"] and row["footage_seconds"]:
            secs = row["review_ready_at"] - row["started_at"]
            c2r.observe(secs)
            ratio.observe(secs / row["footage_seconds"])
    for row in con.execute("SELECT stage, status, started_at, finished_at FROM jobs WHERE status != 'pending'"):
        jobs.labels(row["stage"], row["status"]).inc()
        if row["started_at"] and row["finished_at"]:
            stage.labels(row["stage"]).observe(max(0.0, row["finished_at"] - row["started_at"]))
    con.close()
    return reg


def write_textfile(dest: Path) -> Path:
    out = Path(dest) / ".carddrop" / "metrics.prom"
    tmp = out.with_suffix(".prom.part")
    tmp.write_bytes(generate_latest(registry(dest)))
    tmp.replace(out)
    return out
