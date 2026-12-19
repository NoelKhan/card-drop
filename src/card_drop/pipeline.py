"""Per-clip job pipeline after a verified offload: probe -> transcribe -> review index.

Each job is a row in the SQLite job table, so a killed run picks up where it stopped.
Tools run as subprocesses (ffprobe, subtitle-forge) so their Python environments never mix.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from . import db

MAX_ATTEMPTS = 3


def find_forge(explicit: Optional[str] = None) -> Optional[List[str]]:
    cmd = explicit or os.environ.get("CARD_DROP_FORGE")
    if cmd:
        return shlex.split(cmd)
    if shutil.which("forge"):
        return ["forge"]
    sibling = Path(__file__).resolve().parents[3] / "subtitle-forge" / "bin" / "forge"
    return [str(sibling)] if sibling.exists() else None


def probe(path: Path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r.returncode != 0:
        msg = (r.stderr.strip().splitlines() or ["ffprobe failed"])[-1]
        raise RuntimeError(msg.replace(f"{path}: ", ""))
    info = json.loads(r.stdout or "{}")
    streams = info.get("streams", [])
    if not any(s.get("codec_type") == "video" for s in streams) and path.suffix.lower() != ".wav":
        raise RuntimeError("no video stream")
    dur = float(info.get("format", {}).get("duration") or 0)
    if dur <= 0:
        raise RuntimeError("zero duration")
    return {"duration": dur, "has_audio": any(s.get("codec_type") == "audio" for s in streams)}


def first_line(srt: Path) -> str:
    try:
        for line in srt.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s and not s.isdigit() and "-->" not in s:
                return s
    except OSError:
        pass
    return ""


def review_dir(dest: Path, card: str) -> Path:
    return Path(dest) / "_review" / card


def _job(con, oid, clip, stage):
    row = con.execute("SELECT * FROM jobs WHERE offload_id=? AND clip=? AND stage=?", (oid, clip, stage)).fetchone()
    if row is None:
        con.execute("INSERT INTO jobs(offload_id, clip, stage, status) VALUES (?,?,?,'pending')", (oid, clip, stage))
        row = con.execute("SELECT * FROM jobs WHERE offload_id=? AND clip=? AND stage=?", (oid, clip, stage)).fetchone()
    return row


def _set(con, oid, clip, stage, status, detail="", started=None):
    con.execute(
        "UPDATE jobs SET status=?, detail=?, attempts=attempts+1, started_at=?, finished_at=?"
        " WHERE offload_id=? AND clip=? AND stage=?",
        (status, detail, started, db.now(), oid, clip, stage),
    )
    con.commit()


def _runnable(row) -> bool:
    return row["status"] == "pending" or (row["status"] == "failed" and row["attempts"] < MAX_ATTEMPTS)


def _probe_one(con, oid, card_dir: Path, c, log) -> None:
    if not _runnable(_job(con, oid, c["path"], "probe")):
        return
    t0 = db.now()
    try:
        info = probe(card_dir / c["path"])
        con.execute(
            "UPDATE clips SET duration=?, has_audio=? WHERE offload_id=? AND path=?",
            (info["duration"], int(info["has_audio"]), oid, c["path"]),
        )
        _set(con, oid, c["path"], "probe", "done", started=t0)
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        # A clip ffprobe cannot read is a finding to review, not a transient failure.
        _set(con, oid, c["path"], "probe", "flagged", f"unreadable: {e}", started=t0)
        log(f"flag  {c['path']}: unreadable ({e})")


def _skip_reason(probed: str, c, transcribe: bool):
    if probed != "done":
        return "skipped: clip unreadable"
    if not c["has_audio"]:
        return "skipped: no audio"
    if not transcribe:
        return "skipped: --no-transcribe"
    return None


def _transcribe_one(con, oid, card_dir: Path, out: Path, c, forge, transcribe: bool, model: str, log) -> None:
    probed = con.execute(
        "SELECT status FROM jobs WHERE offload_id=? AND clip=? AND stage='probe'", (oid, c["path"])
    ).fetchone()["status"]
    if not _runnable(_job(con, oid, c["path"], "transcribe")):
        return
    t0 = db.now()
    skip = _skip_reason(probed, c, transcribe)
    if skip:
        _set(con, oid, c["path"], "transcribe", "flagged", skip, started=t0)
        return
    if not forge:
        _set(con, oid, c["path"], "transcribe", "failed", "subtitle-forge not found (set CARD_DROP_FORGE)", started=t0)
        return
    srt = out / (c["path"] + ".srt")
    srt.parent.mkdir(parents=True, exist_ok=True)
    cmd = [*forge, "make", str(card_dir / c["path"]), "-o", str(srt), "--model", model]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=max(600, 10 * (c["duration"] or 0)))
        ok = r.returncode == 0 and srt.exists()
        detail = "" if ok else (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1][:300]
    except (OSError, subprocess.TimeoutExpired) as e:
        ok, detail = False, str(e)[:300]
    _set(con, oid, c["path"], "transcribe", "done" if ok else "failed", detail, started=t0)
    log(f"{'done' if ok else 'FAIL'}  transcribe {c['path']}" + (f": {detail}" if detail else ""))


def process(
    dest: Path, card: str, forge: Optional[List[str]] = None, transcribe: bool = True, model: str = "base", log=print
) -> dict:
    """Run every pending job for one verified card. Returns a summary dict."""
    dest = Path(dest).resolve()
    con = db.connect(dest)
    off = con.execute("SELECT * FROM offloads WHERE card=? ORDER BY id DESC LIMIT 1", (card,)).fetchone()
    if off is None:
        raise KeyError(f"no offload named {card} in {dest}")
    if off["status"] != "verified":
        raise RuntimeError(f"{card} is {off['status']}, not verified: refusing to process an unverified copy")
    oid, card_dir, out = off["id"], dest / card, review_dir(dest, card)
    out.mkdir(parents=True, exist_ok=True)
    clips = con.execute("SELECT * FROM clips WHERE offload_id=? AND is_media=1 ORDER BY path", (oid,)).fetchall()
    forge = forge if forge is not None else (find_forge() if transcribe else None)

    for c in clips:
        _probe_one(con, oid, card_dir, c, log)
    for c in con.execute("SELECT * FROM clips WHERE offload_id=? AND is_media=1 ORDER BY path", (oid,)).fetchall():
        _transcribe_one(con, oid, card_dir, out, c, forge, transcribe, model, log)

    summary = _review(con, oid, dest, card)
    con.close()
    return summary


def _review(con, oid, dest: Path, card: str) -> dict:
    """Write the review index; mark the card review-ready once no job can still run."""
    rows = con.execute(
        "SELECT c.path, c.duration, c.has_audio, p.status AS ps, p.detail AS pd, t.status AS ts, t.detail AS td,"
        " t.attempts AS ta FROM clips c"
        " LEFT JOIN jobs p ON p.offload_id=c.offload_id AND p.clip=c.path AND p.stage='probe'"
        " LEFT JOIN jobs t ON t.offload_id=c.offload_id AND t.clip=c.path AND t.stage='transcribe'"
        " WHERE c.offload_id=? AND c.is_media=1 ORDER BY c.path",
        (oid,),
    ).fetchall()
    out = review_dir(dest, card)
    lines = [f"# {card}: review", "", "| clip | duration | flags | first line |", "|---|---|---|---|"]
    pending = 0
    for r in rows:
        flags = [d for d in (r["pd"], r["td"]) if d]
        if r["ts"] == "failed" and r["ta"] < MAX_ATTEMPTS:
            pending += 1
        dur = f"{r['duration']:.1f}s" if r["duration"] else "?"
        text = first_line(out / (r["path"] + ".srt")) if r["ts"] == "done" else ""
        lines.append(f"| {r['path']} | {dur} | {'; '.join(flags)} | {text.replace('|', '/')} |")
    footage = sum(r["duration"] or 0 for r in rows)
    lines += ["", f"{len(rows)} clips, {footage:.1f}s of footage."]
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    off = con.execute("SELECT started_at, review_ready_at FROM offloads WHERE id=?", (oid,)).fetchone()
    ready = off["review_ready_at"]
    if pending == 0 and ready is None:
        ready = db.now()
        con.execute("UPDATE offloads SET review_ready_at=?, footage_seconds=? WHERE id=?", (ready, footage, oid))
        con.commit()
    flagged = sum(1 for r in rows if r["ps"] == "flagged" or r["ts"] == "failed")
    return {
        "card": card,
        "clips": len(rows),
        "footage_seconds": footage,
        "flagged": flagged,
        "pending": pending,
        "review_ready": ready is not None,
        "card_to_review_seconds": (ready - off["started_at"]) if ready else None,
        "index": str(out / "index.md"),
    }
