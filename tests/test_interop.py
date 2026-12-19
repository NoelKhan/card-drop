"""The ASC reference tool must read and verify what card-drop writes."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from card_drop import offload
from card_drop.offload import Faults

ASCMHL = Path(sys.executable).parent / "ascmhl"
pytestmark = pytest.mark.skipif(not ASCMHL.exists(), reason="pip install ascmhl to run the interop check")


def _ascmhl_create(root: Path) -> int:
    return subprocess.run(
        [str(ASCMHL), "create", "-h", "xxh64", str(root)], capture_output=True, timeout=120
    ).returncode


def test_reference_tool_verifies_our_manifest(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "d", name="A001", faults=Faults())
    assert _ascmhl_create(r.card_dir) == 0
    assert len(list((r.card_dir / "ascmhl").glob("*.mhl"))) == 2
    assert offload.verify(r.card_dir) == []  # and we read its generation back


def test_reference_tool_catches_damage(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "d", name="A001", faults=Faults())
    copy = tmp_path / "copy"
    shutil.copytree(r.card_dir, copy)
    (copy / "MISC/CARD.XML").write_bytes(b"<tampered/>\n")
    assert _ascmhl_create(copy) != 0
