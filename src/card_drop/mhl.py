"""ASC MHL v2.0 writer and reader (xxh64 only).

The layout matches the ASC reference tool (`ascmhl`, pip package): each generation is
`<root>/ascmhl/NNNN_<rootname>_<YYYY-MM-DD_HHMMSS>Z.mhl` and `ascmhl_chain.xml` lists every
generation with the C4 id of its file. card-drop writes "transfer" generations without the
optional root and directory hashes; `ascmhl create` reads and verifies them (tests/test_interop.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import socket
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional
from xml.sax.saxutils import escape

import xxhash

from . import __version__

NS = "urn:ASC:MHL:v2.0"
CHAIN_NS = "urn:ASC:MHL:DIRECTORY:v2.0"
IGNORE = [".DS_Store", "ascmhl", "ascmhl/"]
_C4_CHARSET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
CHUNK = 4 * 1024 * 1024


def xxh64_file(path: Path) -> str:
    h = xxhash.xxh64()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def c4_id(data: bytes) -> str:
    """C4 id (SMPTE ST 2114): base58 of the SHA-512, padded to 90 chars with a c4 prefix."""
    n = int.from_bytes(hashlib.sha512(data).digest(), "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _C4_CHARSET[r] + out
    return "c4" + out.rjust(88, "1")


def _iso(t: dt.datetime, micro: bool = False) -> str:
    return t.isoformat(timespec="microseconds" if micro else "seconds")


def _local(ts: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ts).astimezone()


@dataclass
class Entry:
    path: str  # POSIX, relative to the MHL root
    size: int
    mtime: float
    xxh64: str
    action: str = "original"  # original | verified | failed
    hashdate: Optional[float] = None


def render(entries: Iterable[Entry], process: str = "transfer", now: Optional[float] = None) -> str:
    now_dt = _local(now if now is not None else dt.datetime.now().timestamp())
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<hashlist version="2.0" xmlns="{NS}">',
        "  <creatorinfo>",
        f"    <creationdate>{_iso(now_dt)}</creationdate>",
        f"    <hostname>{escape(socket.gethostname())}</hostname>",
        f'    <tool version="{__version__}">card-drop</tool>',
        "  </creatorinfo>",
        "  <processinfo>",
        f"    <process>{process}</process>",
        "    <ignore>",
        *[f"      <pattern>{escape(p)}</pattern>" for p in IGNORE],
        "    </ignore>",
        "  </processinfo>",
        "  <hashes>",
    ]
    for e in entries:
        hd = _local(e.hashdate) if e.hashdate is not None else now_dt
        lines += [
            "    <hash>",
            f'      <path size="{e.size}" lastmodificationdate="{_iso(_local(e.mtime))}">{escape(e.path)}</path>',
            f'      <xxh64 action="{e.action}" hashdate="{_iso(hd, micro=True)}">{e.xxh64}</xxh64>',
            "    </hash>",
        ]
    lines += ["  </hashes>", "</hashlist>", ""]
    return "\n".join(lines)


def _chain_path(root: Path) -> Path:
    return root / "ascmhl" / "ascmhl_chain.xml"


def read_chain(root: Path) -> List[dict]:
    p = _chain_path(root)
    if not p.exists():
        return []
    tree = ET.parse(p)
    out = []
    for hl in tree.getroot().findall(f"{{{CHAIN_NS}}}hashlist"):
        out.append(
            {
                "seq": int(hl.get("sequencenr")),
                "path": hl.findtext(f"{{{CHAIN_NS}}}path"),
                "c4": hl.findtext(f"{{{CHAIN_NS}}}c4"),
            }
        )
    return out


def write_generation(root: Path, entries: List[Entry], process: str = "transfer", now: Optional[float] = None) -> Path:
    """Write the next generation and append it to the chain. Returns the .mhl path."""
    now = now if now is not None else dt.datetime.now().timestamp()
    d = root / "ascmhl"
    d.mkdir(parents=True, exist_ok=True)
    chain = read_chain(root)
    seq = (max(c["seq"] for c in chain) + 1) if chain else 1
    stamp = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%d_%H%M%SZ")
    name = f"{seq:04d}_{root.name}_{stamp}.mhl"
    data = render(entries, process=process, now=now).encode("utf-8")
    _atomic_write(d / name, data)
    chain.append({"seq": seq, "path": name, "c4": c4_id(data)})
    body = ['<?xml version="1.0" encoding="UTF-8"?>', f'<ascmhldirectory xmlns="{CHAIN_NS}">']
    for c in chain:
        body += [
            f'  <hashlist sequencenr="{c["seq"]}">',
            f"    <path>{escape(c['path'])}</path>",
            f"    <c4>{c['c4']}</c4>",
            "  </hashlist>",
        ]
    body += ["</ascmhldirectory>", ""]
    _atomic_write(_chain_path(root), "\n".join(body).encode("utf-8"))
    return d / name


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_hashes(root: Path) -> dict:
    """Latest known xxh64 per path across all generations, after checking each file's C4 id."""
    known: dict = {}
    for c in sorted(read_chain(root), key=lambda c: c["seq"]):
        p = root / "ascmhl" / c["path"]
        data = p.read_bytes()
        if c4_id(data) != c["c4"]:
            raise ValueError(f"{p.name}: C4 id does not match ascmhl_chain.xml (manifest altered)")
        tree = ET.fromstring(data)
        for h in tree.iter(f"{{{NS}}}hash"):
            path = h.findtext(f"{{{NS}}}path")
            x = h.find(f"{{{NS}}}xxh64")
            if path is not None and x is not None and x.get("action") != "failed":
                known[path] = x.text
    return known


_NAME = re.compile(r"^\d{4}_.+_\d{4}-\d{2}-\d{2}_\d{6}Z\.mhl$")


def is_generation_name(name: str) -> bool:
    return bool(_NAME.match(name))
