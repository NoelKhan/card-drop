"""card-drop command line."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from . import __version__, db, drills, fixtures, metrics, offload, pipeline


def _offload(args) -> int:
    r = offload.offload(Path(args.card), Path(args.dest), name=args.name)
    print(f"{r.status.upper()}  {r.card}: {r.detail}")
    for m in r.mismatches:
        print(f"  mismatch: {m}")
    metrics.write_textfile(Path(args.dest))
    if r.safe_to_format:
        print(f"SAFE TO FORMAT  manifest: {r.mhl}")
        return 0
    print("NOT SAFE TO FORMAT: keep the card and run the offload again.")
    return 2


def _process(args) -> int:
    forge = pipeline.find_forge(args.forge) if not args.no_transcribe else None
    s = pipeline.process(Path(args.dest), args.name, forge=forge, transcribe=not args.no_transcribe, model=args.model)
    metrics.write_textfile(Path(args.dest))
    _print_summary(s)
    return 0 if s["review_ready"] else 3


def _print_summary(s: dict) -> None:
    c2r = s["card_to_review_seconds"]
    ratio = (c2r / s["footage_seconds"]) if c2r and s["footage_seconds"] else None
    print(
        f"{s['card']}: {s['clips']} clips, {s['footage_seconds']:.1f}s footage, {s['flagged']} flagged, "
        f"{s['pending']} pending"
    )
    if s["review_ready"]:
        print(f"REVIEW READY in {c2r:.1f}s" + (f" ({ratio:.2f}x footage; SLO 2.0x)" if ratio else ""))
    print(f"index: {s['index']}")


def _run(args) -> int:
    rc = _offload(args)
    if rc:
        return rc
    args.name = args.name or offload_name(Path(args.dest))
    return _process(args)


def offload_name(dest: Path) -> str:
    con = db.connect(dest)
    row = con.execute("SELECT card FROM offloads ORDER BY id DESC LIMIT 1").fetchone()
    con.close()
    return row["card"]


def _verify(args) -> int:
    problems = offload.verify(Path(args.card_dir))
    for p in problems:
        print(p)
    print("OK: every file matches its ASC MHL hash" if not problems else f"FAIL: {len(problems)} problem(s)")
    return 0 if not problems else 2


def _status(args) -> int:
    con = db.connect(Path(args.dest))
    rows = con.execute("SELECT * FROM offloads ORDER BY id").fetchall()  # failed attempts included
    if args.json:
        print(json.dumps([dict(r) for r in rows], indent=2))
        return 0
    for r in rows:
        ready = f"review-ready {r['review_ready_at'] - r['started_at']:.0f}s" if r["review_ready_at"] else ""
        print(f"{r['card']:24} {r['status']:10} {r['files']:4} files  {ready}  {r['detail'] or ''}")
    return 0


def _metrics(args) -> int:
    dest = Path(args.dest)
    if args.serve:
        from http.server import BaseHTTPRequestHandler, HTTPServer

        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                body = generate_latest(metrics.registry(dest))
                self.send_response(200)
                self.send_header("Content-Type", CONTENT_TYPE_LATEST)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        print(f"serving http://127.0.0.1:{args.serve}/metrics")
        HTTPServer(("127.0.0.1", args.serve), H).serve_forever()
    sys.stdout.write(Path(metrics.write_textfile(dest)).read_text())
    return 0


def _drill(args) -> int:
    names = list(drills.DRILLS) if args.name == "all" else [args.name]
    forge = pipeline.find_forge(args.forge) if args.forge else None
    results = []
    for n in names:
        work = Path(tempfile.mkdtemp(prefix=f"card-drop-{n}-", dir=args.workdir))
        try:
            results.append(drills.DRILLS[n](work, forge=forge))
        finally:
            if not args.keep:
                shutil.rmtree(work, ignore_errors=True)
    print(drills.table(results))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2))
    return 0 if all(c["ok"] for r in results for c in r["checks"]) else 1


def _fixture(args) -> int:
    out = fixtures.make_card(Path(args.out), corrupt=args.corrupt)
    print(f"fixture card: {out}")
    return 0


def build() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="card-drop", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def proc_opts(p):
        p.add_argument("--forge", help="subtitle-forge command (default: forge on PATH or ../subtitle-forge)")
        p.add_argument("--model", default="base", help="Whisper model passed to forge make")
        p.add_argument("--no-transcribe", action="store_true")

    o = sub.add_parser("offload", help="copy and verify a card, write ASC MHL")
    o.add_argument("card")
    o.add_argument("dest")
    o.add_argument("--name", help="card/reel name (default: <card folder>_<date>)")
    o.set_defaults(fn=_offload)
    p = sub.add_parser("process", help="probe and transcribe a verified card, write the review index")
    p.add_argument("dest")
    p.add_argument("name")
    proc_opts(p)
    p.set_defaults(fn=_process)
    r = sub.add_parser("run", help="offload, then process")
    r.add_argument("card")
    r.add_argument("dest")
    r.add_argument("--name")
    proc_opts(r)
    r.set_defaults(fn=_run)
    v = sub.add_parser("verify", help="re-hash a copy against its ASC MHL history")
    v.add_argument("card_dir")
    v.set_defaults(fn=_verify)
    s = sub.add_parser("status", help="list offloads on a destination drive")
    s.add_argument("dest")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=_status)
    m = sub.add_parser("metrics", help="print or serve Prometheus metrics for a destination")
    m.add_argument("dest")
    m.add_argument("--serve", type=int, metavar="PORT")
    m.set_defaults(fn=_metrics)
    d = sub.add_parser("drill", help="run failure drills on fixture cards")
    d.add_argument("name", choices=[*drills.DRILLS, "all"])
    d.add_argument("--forge", help="also run transcripts with this subtitle-forge command")
    d.add_argument("--workdir", help="where fixture cards go (default: system temp)")
    d.add_argument("--keep", action="store_true")
    d.add_argument("--json")
    d.set_defaults(fn=_drill)
    f = sub.add_parser("fixture", help="make a fake camera card with ffmpeg")
    f.add_argument("out")
    f.add_argument("--corrupt", action="store_true")
    f.set_defaults(fn=_fixture)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build().parse_args(argv)
    try:
        return args.fn(args)
    except (FileNotFoundError, FileExistsError, KeyError, RuntimeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
