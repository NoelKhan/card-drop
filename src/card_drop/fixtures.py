"""Fake camera cards made with ffmpeg: a DCIM layout of short clips, plus a corrupt clip."""

from __future__ import annotations

import subprocess
from pathlib import Path

# (file, seconds, luma, tone Hz or None)
CLIPS = [
    ("DCIM/100CANON/MVI_0001.MP4", 3, "0x303030", 440),
    ("DCIM/100CANON/MVI_0002.MP4", 2, "0x808080", 660),
    ("DCIM/100CANON/MVI_0003.MP4", 2, "0xc0c0c0", None),
    ("DCIM/101CANON/MVI_0101.MOV", 2, "0x606060", 550),
]


def _ffmpeg(args) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def make_card(out: Path, corrupt: bool = False, size: str = "320x180") -> Path:
    """Write a card at `out`. With corrupt=True, add a clip whose moov atom is cut off."""
    out = Path(out)
    for rel, secs, luma, tone in CLIPS:
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        args = ["-f", "lavfi", "-i", f"color=c={luma}:s={size}:r=25:d={secs}"]
        if tone:
            args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:duration={secs}", "-c:a", "aac", "-shortest"]
        _ffmpeg([*args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(p)])
    misc = out / "MISC"
    misc.mkdir(exist_ok=True)
    (misc / "CARD.XML").write_text('<?xml version="1.0"?><card model="fixture"/>\n')
    (out / ".DS_Store").write_bytes(b"\0" * 16)  # must be ignored
    if corrupt:
        good = out / CLIPS[0][0]
        bad = out / "DCIM/100CANON/MVI_0004.MP4"
        data = good.read_bytes()
        # Zeroed header and missing tail: what a card pulled mid-write looks like to ffprobe.
        bad.write_bytes(b"\0" * 64 + data[64 : len(data) // 3])
    return out
