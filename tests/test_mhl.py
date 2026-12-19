import xml.etree.ElementTree as ET

import pytest

from card_drop import mhl

NS = {"m": mhl.NS}


def test_render_is_ascmhl_shaped(tmp_path):
    e = mhl.Entry("DCIM/A & B.MOV", 12, 1_700_000_000.0, "0123456789abcdef", hashdate=1_700_000_001.5)
    xml = mhl.render([e], now=1_700_000_002.0)
    root = ET.fromstring(xml.encode())
    assert root.tag == f"{{{mhl.NS}}}hashlist" and root.get("version") == "2.0"
    assert root.find("m:processinfo/m:process", NS).text == "transfer"
    path = root.find("m:hashes/m:hash/m:path", NS)
    assert path.text == "DCIM/A & B.MOV" and path.get("size") == "12"
    h = root.find("m:hashes/m:hash/m:xxh64", NS)
    assert h.get("action") == "original" and h.text == "0123456789abcdef"
    assert "." in h.get("hashdate")  # microseconds, as ascmhl writes them


def test_generations_chain_and_names(tmp_path):
    root = tmp_path / "A001"
    root.mkdir()
    p1 = mhl.write_generation(root, [mhl.Entry("a", 1, 0.0, "00" * 8)], now=1_700_000_000)
    p2 = mhl.write_generation(root, [mhl.Entry("a", 1, 0.0, "00" * 8, action="verified")], now=1_700_000_100)
    assert p1.name == "0001_A001_2023-11-14_221320Z.mhl"
    assert p2.name.startswith("0002_A001_") and mhl.is_generation_name(p2.name)
    chain = mhl.read_chain(root)
    assert [c["seq"] for c in chain] == [1, 2]
    assert chain[0]["c4"] == mhl.c4_id(p1.read_bytes()) and len(chain[0]["c4"]) == 90


def test_tampered_manifest_is_rejected(tmp_path):
    root = tmp_path / "A001"
    root.mkdir()
    p = mhl.write_generation(root, [mhl.Entry("a", 1, 0.0, "11" * 8)])
    assert mhl.read_hashes(root) == {"a": "11" * 8}
    p.write_text(p.read_text().replace("11" * 8, "22" * 8))
    with pytest.raises(ValueError, match="C4"):
        mhl.read_hashes(root)


def test_c4_matches_reference():
    ascmhl = pytest.importorskip("ascmhl.hasher")
    for data in (b"", b"hello", bytes(range(256)) * 9):
        h = ascmhl.C4()
        h.update(data)
        assert mhl.c4_id(data) == h.string_digest()


def test_xxh64_file(tmp_path):
    import xxhash

    p = tmp_path / "f"
    p.write_bytes(b"x" * (mhl.CHUNK + 7))
    assert mhl.xxh64_file(p) == xxhash.xxh64(b"x" * (mhl.CHUNK + 7)).hexdigest()
