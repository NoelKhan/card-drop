import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
STUB = [sys.executable, str(ROOT / "tests" / "stub_forge.py")]

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")


def make_plain_card(root: Path) -> Path:
    """A card of plain files (no ffmpeg needed) for offload and MHL tests."""
    files = {
        "DCIM/100CANON/MVI_0001.MP4": b"A" * 300_000,
        "DCIM/100CANON/MVI_0002.MP4": bytes(range(256)) * 1000,
        "MISC/CARD.XML": b"<card/>\n",
        "odd name & <x>.txt": b"escape me\n",
        ".DS_Store": b"ignored",
        "._MVI_0001.MP4": b"ignored",
    }
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


@pytest.fixture
def plain_card(tmp_path):
    return make_plain_card(tmp_path / "card")


@pytest.fixture(scope="session")
def media_card(tmp_path_factory):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("needs ffmpeg")
    from card_drop import fixtures

    return fixtures.make_card(tmp_path_factory.mktemp("media") / "card", corrupt=True)
