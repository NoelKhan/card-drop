import os
import shutil
from collections import namedtuple

import pytest

from card_drop import db, mhl, offload
from card_drop.offload import Faults


def test_verified_offload_writes_mhl(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "drive", name="A001", faults=Faults())
    assert r.status == "verified" and r.safe_to_format and r.mhl.exists()
    known = mhl.read_hashes(r.card_dir)
    assert set(known) == {
        "DCIM/100CANON/MVI_0001.MP4",
        "DCIM/100CANON/MVI_0002.MP4",
        "MISC/CARD.XML",
        "odd name & <x>.txt",
    }
    src = plain_card / "DCIM/100CANON/MVI_0001.MP4"
    assert int(os.stat(r.card_dir / "DCIM/100CANON/MVI_0001.MP4").st_mtime) == int(src.stat().st_mtime)
    assert not (r.card_dir / ".DS_Store").exists()
    assert offload.verify(r.card_dir) == []
    assert not list((tmp_path / "drive").rglob("*.part"))


def test_bit_flip_refuses(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults(flip="DCIM/100CANON/MVI_0002.MP4"))
    assert r.status == "mismatch" and not r.safe_to_format
    assert r.mismatches == ["DCIM/100CANON/MVI_0002.MP4"]
    assert not (r.card_dir / "ascmhl").exists()


def test_disk_full_mid_copy(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults(enospc_after=350_000))
    assert r.status == "incomplete" and "disk full" in r.detail
    assert not (r.card_dir / "ascmhl").exists()
    assert not list((tmp_path / "d").rglob("*.part"))
    r2 = offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    assert r2.status == "verified"
    con = db.connect(tmp_path / "d")
    assert [row["status"] for row in con.execute("SELECT status FROM offloads ORDER BY id")] == [
        "incomplete",
        "verified",
    ]


def test_not_enough_space_up_front(plain_card, tmp_path, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(10, 9, 1000))
    r = offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    assert r.status == "incomplete" and "not enough space" in r.detail
    assert not r.card_dir.exists()


def test_refuses_second_offload_of_verified_name(plain_card, tmp_path):
    offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    with pytest.raises(FileExistsError):
        offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())


def test_refuses_foreign_folder_and_dest_on_card(plain_card, tmp_path):
    (tmp_path / "d" / "A1").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    with pytest.raises(ValueError):
        offload.offload(plain_card, plain_card / "backup", faults=Faults())


def test_verify_catches_later_damage(plain_card, tmp_path):
    r = offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    (r.card_dir / "MISC/CARD.XML").write_bytes(b"<card changed/>\n")
    (r.card_dir / "stray.txt").write_text("x")
    (r.card_dir / "odd name & <x>.txt").unlink()
    problems = offload.verify(r.card_dir)
    assert "hash mismatch: MISC/CARD.XML" in problems
    assert "missing: odd name & <x>.txt" in problems
    assert "not in manifest: stray.txt" in problems


def test_fault_env(monkeypatch):
    monkeypatch.setenv("CARD_DROP_FAULT", "enospc_after=10,flip=a/b.MP4")
    f = Faults.from_env()
    assert f.enospc_after == 10 and f.flip == "a/b.MP4"
