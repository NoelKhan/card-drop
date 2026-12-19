"""Gameday-style drills for the failures a set really has. Each drill builds a fixture card,
injects one fault, checks that card-drop refuses to call the card safe, then recovers."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Dict, List

from . import fixtures, metrics, offload, pipeline


def _check(findings: List[dict], name: str, ok: bool, detail: str) -> None:
    findings.append({"check": name, "ok": bool(ok), "detail": detail})


def disk_full(work: Path, forge=None) -> dict:
    card = fixtures.make_card(work / "card")
    dest = work / "drive"
    total = sum(p.stat().st_size for p in offload.list_card(card))
    f: List[dict] = []
    t0 = time.monotonic()
    r = offload.offload(card, dest, name="A001", faults=offload.Faults(enospc_after=total // 2))
    ttd = time.monotonic() - t0
    _check(f, "offload stops as incomplete", r.status == "incomplete", r.detail)
    _check(f, "card not marked safe to format", not r.safe_to_format, f"safe_to_format={r.safe_to_format}")
    _check(f, "no MHL written", not (r.card_dir / "ascmhl").exists(), "ascmhl/ absent")
    _check(f, "no .part files left", not list(dest.rglob("*.part")), "clean")
    t1 = time.monotonic()
    r2 = offload.offload(card, dest, name="A001", faults=offload.Faults())
    ttr = time.monotonic() - t1
    _check(f, "retry verifies", r2.status == "verified", r2.detail)
    _check(f, "verify re-hash is clean", not offload.verify(r2.card_dir), "verify() found no problems")
    m = metrics.registry(dest)
    inc = m.get_sample_value("carddrop_offloads_total", {"result": "incomplete"})
    _check(f, "metrics count the failed offload", inc == 1, f"carddrop_offloads_total{{result=incomplete}}={inc}")
    return {
        "drill": "disk-full",
        "injected": f"ENOSPC after {total // 2} of {total} bytes",
        "ttd_s": round(ttd, 3),
        "ttr_s": round(ttr, 3),
        "checks": f,
    }


def corrupt_clip(work: Path, forge=None) -> dict:
    card = fixtures.make_card(work / "card", corrupt=True)
    dest = work / "drive"
    f: List[dict] = []
    target = fixtures.CLIPS[1][0]
    t0 = time.monotonic()
    r = offload.offload(card, dest, name="A002", faults=offload.Faults(flip=target))
    ttd = time.monotonic() - t0
    _check(
        f,
        "bit flip in the copy is caught",
        r.status == "mismatch" and r.mismatches == [target],
        f"{r.status}: {r.mismatches}",
    )
    _check(f, "card not marked safe to format", not r.safe_to_format, f"safe_to_format={r.safe_to_format}")
    _check(f, "no MHL written", not (r.card_dir / "ascmhl").exists(), "ascmhl/ absent")
    try:
        pipeline.process(dest, "A002", forge=forge, transcribe=forge is not None, log=lambda *_: None)
        refused = False
    except RuntimeError:
        refused = True
    _check(f, "pipeline refuses an unverified card", refused, "process() raised")
    t1 = time.monotonic()
    r2 = offload.offload(card, dest, name="A002", faults=offload.Faults())
    s = pipeline.process(dest, "A002", forge=forge, transcribe=forge is not None, log=lambda *_: None)
    ttr = time.monotonic() - t1
    _check(f, "retry verifies", r2.status == "verified", r2.detail)
    _check(
        f,
        "unreadable clip is flagged, not fatal",
        s["flagged"] >= 1 and s["review_ready"],
        f"flagged={s['flagged']} review_ready={s['review_ready']}",
    )
    return {
        "drill": "corrupt-clip",
        "injected": f"1 flipped byte in the copy of {target}; a truncated MVI_0004.MP4",
        "ttd_s": round(ttd, 3),
        "ttr_s": round(ttr, 3),
        "checks": f,
    }


DRILLS: Dict[str, Callable[..., dict]] = {"disk-full": disk_full, "corrupt-clip": corrupt_clip}


def table(results: List[dict]) -> str:
    rows = ["| drill | injected | detected in | recovered in | checks |", "|---|---|---|---|---|"]
    for r in results:
        ok = sum(c["ok"] for c in r["checks"])
        rows.append(f"| {r['drill']} | {r['injected']} | {r['ttd_s']}s | {r['ttr_s']}s | {ok}/{len(r['checks'])} |")
    for r in results:
        for c in r["checks"]:
            if not c["ok"]:
                rows.append(f"\nFAIL {r['drill']}: {c['check']} ({c['detail']})")
    return "\n".join(rows)
