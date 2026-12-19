"""Verified offload: copy a card, hash the source while reading, re-read and hash the copy,
and write an ASC MHL generation only when every file matches."""

from __future__ import annotations

import errno
import fnmatch
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import xxhash

from . import db, mhl

SKIP = [".DS_Store", "._*", ".Spotlight-V100", ".Trashes", ".fseventsd", "System Volume Information", "ascmhl"]
MEDIA = {".mp4", ".mov", ".mxf", ".mts", ".m2ts", ".avi", ".mkv", ".braw", ".r3d", ".crm", ".wav", ".insv"}
RESERVE = 16 * 1024 * 1024  # keep this much free on the destination


@dataclass
class Faults:
    """Failure injection for drills: stop with ENOSPC after N bytes, or flip a byte in one copy."""

    enospc_after: Optional[int] = None
    flip: Optional[str] = None

    @classmethod
    def from_env(cls) -> "Faults":
        f = cls()
        for part in filter(None, os.environ.get("CARD_DROP_FAULT", "").split(",")):
            k, _, v = part.partition("=")
            if k == "enospc_after":
                f.enospc_after = int(v)
            elif k == "flip":
                f.flip = v
        return f


@dataclass
class Result:
    status: str  # verified | mismatch | incomplete
    card: str
    card_dir: Path
    offload_id: int
    detail: str = ""
    mismatches: List[str] = field(default_factory=list)
    mhl: Optional[Path] = None

    @property
    def safe_to_format(self) -> bool:
        return self.status == "verified"


def _skipped(name: str) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in SKIP)


def list_card(src: Path) -> List[Path]:
    out = []
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if not _skipped(d))
        for n in sorted(filenames):
            if not _skipped(n):
                out.append(Path(dirpath) / n)
    return out


class _DiskFull(OSError):
    pass


def _copy(src: Path, dst: Path, budget: List[Optional[int]]) -> str:
    """Copy src to dst via a .part file; return the xxh64 of the bytes read from src."""
    h = xxhash.xxh64()
    tmp = dst.with_name(dst.name + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(src, "rb") as fi, open(tmp, "wb") as fo:
            for block in iter(lambda: fi.read(mhl.CHUNK), b""):
                h.update(block)
                if budget[0] is not None:
                    if len(block) > budget[0]:
                        fo.write(block[: budget[0]])
                        raise _DiskFull(errno.ENOSPC, "No space left on device (injected)")
                    budget[0] -= len(block)
                fo.write(block)
            fo.flush()
            os.fsync(fo.fileno())
        st = src.stat()
        os.utime(tmp, (st.st_atime, st.st_mtime))
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return h.hexdigest()


def _flip_byte(path: Path) -> None:
    size = path.stat().st_size
    if not size:
        return
    with open(path, "r+b") as f:
        f.seek(size // 2)
        b = f.read(1)
        f.seek(size // 2)
        f.write(bytes([b[0] ^ 0x01]))


def _claim(con, card: str, card_dir: Path) -> None:
    old = con.execute("SELECT id, status FROM offloads WHERE card=? ORDER BY id DESC LIMIT 1", (card,)).fetchone()
    if old and old["status"] == "verified":
        raise FileExistsError(f"{card} is already offloaded and verified; pick another --name")
    if old:  # a failed earlier attempt (kept as history for the metrics): copy again from scratch
        shutil.rmtree(card_dir, ignore_errors=True)
    elif card_dir.exists():
        raise FileExistsError(f"{card_dir} exists and is not a card-drop offload")


def offload(src: Path, dest: Path, name: Optional[str] = None, faults: Optional[Faults] = None) -> Result:
    src, dest = Path(src).resolve(), Path(dest).resolve()
    faults = faults or Faults.from_env()
    if not src.is_dir():
        raise FileNotFoundError(f"card not found: {src}")
    if dest == src or src in dest.parents:
        raise ValueError("destination must not be on the card itself")
    dest.mkdir(parents=True, exist_ok=True)
    card = name or f"{src.name}_{time.strftime('%Y%m%d-%H%M%S')}"
    card_dir = dest / card
    con = db.connect(dest)
    _claim(con, card, card_dir)

    files = list_card(src)
    total = sum(p.stat().st_size for p in files)
    cur = con.execute(
        "INSERT INTO offloads(card, source, dest, started_at, status, files) VALUES (?,?,?,?,?,?)",
        (card, str(src), str(dest), db.now(), "running", len(files)),
    )
    oid = cur.lastrowid
    con.commit()

    def finish(status: str, detail: str, mismatches=(), mhl_path=None) -> Result:
        con.execute(
            "UPDATE offloads SET status=?, detail=?, finished_at=?, mhl=? WHERE id=?",
            (status, detail, db.now(), str(mhl_path) if mhl_path else None, oid),
        )
        con.commit()
        con.close()
        return Result(status, card, card_dir, oid, detail, list(mismatches), mhl_path)

    free = shutil.disk_usage(dest).free
    if total + RESERVE > free:
        return finish("incomplete", f"not enough space: card needs {total} bytes, destination has {free} free")

    budget: List[Optional[int]] = [faults.enospc_after]
    entries, mismatches, copied = [], [], 0
    for p in files:
        rel = p.relative_to(src).as_posix()
        out = card_dir / rel
        try:
            src_hash = _copy(p, out, budget)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                con.execute("UPDATE offloads SET bytes=? WHERE id=?", (copied, oid))
                return finish("incomplete", f"disk full while copying {rel} after {copied} bytes")
            raise
        if faults.flip == rel:
            _flip_byte(out)
        dest_hash = mhl.xxh64_file(out)
        st = p.stat()
        ok = dest_hash == src_hash
        con.execute(
            "INSERT INTO clips(offload_id, path, size, mtime, source_xxh64, dest_xxh64, status, is_media)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                oid,
                rel,
                st.st_size,
                st.st_mtime,
                src_hash,
                dest_hash,
                "verified" if ok else "mismatch",
                int(p.suffix.lower() in MEDIA),
            ),
        )
        copied += st.st_size
        if ok:
            entries.append(mhl.Entry(rel, st.st_size, st.st_mtime, src_hash, hashdate=time.time()))
        else:
            mismatches.append(rel)
    con.execute("UPDATE offloads SET bytes=? WHERE id=?", (copied, oid))
    if mismatches:
        return finish("mismatch", f"{len(mismatches)} file(s) differ from the card after copy", mismatches)
    path = mhl.write_generation(card_dir, entries)
    return finish("verified", f"{len(entries)} files, {copied} bytes verified", mhl_path=path)


def verify(card_dir: Path) -> List[str]:
    """Re-hash a finished offload against its MHL history. Returns problems (empty = all good)."""
    card_dir = Path(card_dir)
    try:
        known = mhl.read_hashes(card_dir)
    except (OSError, ValueError) as e:
        return [str(e)]
    if not known:
        return ["no ASC MHL history: this copy was never verified"]
    problems = []
    for rel, h in sorted(known.items()):
        p = card_dir / rel
        if not p.exists():
            problems.append(f"missing: {rel}")
        elif mhl.xxh64_file(p) != h:
            problems.append(f"hash mismatch: {rel}")
    on_disk = {p.relative_to(card_dir).as_posix() for p in list_card(card_dir)}
    problems += [f"not in manifest: {r}" for r in sorted(on_disk - set(known))]
    return problems
