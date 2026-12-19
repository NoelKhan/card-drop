import pytest
from conftest import STUB

from card_drop import cli, db, metrics, offload, pipeline
from card_drop.offload import Faults


def test_offload_then_transcribe(media_card, tmp_path):
    dest = tmp_path / "drive"
    assert offload.offload(media_card, dest, name="A001", faults=Faults()).status == "verified"
    s = pipeline.process(dest, "A001", forge=STUB, log=lambda *_: None)
    assert s["review_ready"] and s["clips"] == 5 and s["flagged"] == 1  # the truncated MVI_0004
    assert abs(s["footage_seconds"] - 9.0) < 0.3
    index = (dest / "_review/A001/index.md").read_text()
    assert "Slate MVI_0001, take one." in index
    assert "skipped: no audio" in index and "unreadable" in index
    reg = metrics.registry(dest)
    assert reg.get_sample_value("carddrop_offloads_total", {"result": "verified"}) == 1
    assert reg.get_sample_value("carddrop_card_to_review_ratio_count") == 1
    assert reg.get_sample_value("carddrop_card_to_review_ratio_bucket", {"le": "2.0"}) == 1
    assert reg.get_sample_value("carddrop_jobs_total", {"stage": "transcribe", "result": "done"}) == 3


def test_resume_after_transcriber_crash(media_card, tmp_path, monkeypatch):
    dest = tmp_path / "drive"
    offload.offload(media_card, dest, name="A001", faults=Faults())
    monkeypatch.setenv("STUB_FORGE_FAIL_ONCE", str(tmp_path / "failed"))
    s1 = pipeline.process(dest, "A001", forge=STUB, log=lambda *_: None)
    assert not s1["review_ready"] and s1["pending"] == 1
    con = db.connect(dest)
    done_before = {
        (r["clip"], r["stage"]): r["finished_at"] for r in con.execute("SELECT * FROM jobs WHERE status='done'")
    }
    s2 = pipeline.process(dest, "A001", forge=STUB, log=lambda *_: None)
    assert s2["review_ready"] and s2["pending"] == 0 and s2["card_to_review_seconds"] > 0
    after = {(r["clip"], r["stage"]): r["finished_at"] for r in con.execute("SELECT * FROM jobs WHERE status='done'")}
    assert all(after[k] == v for k, v in done_before.items())  # finished jobs were not redone


def test_refuses_unverified_and_unknown(media_card, tmp_path):
    dest = tmp_path / "drive"
    offload.offload(media_card, dest, name="A001", faults=Faults(flip="MISC/CARD.XML"))
    with pytest.raises(RuntimeError, match="not verified"):
        pipeline.process(dest, "A001", forge=STUB)
    with pytest.raises(KeyError):
        pipeline.process(dest, "nope", forge=STUB)


def test_missing_forge_is_a_failure_not_a_pass(media_card, tmp_path):
    dest = tmp_path / "drive"
    offload.offload(media_card, dest, name="A001", faults=Faults())
    s = pipeline.process(dest, "A001", forge=[], log=lambda *_: None)
    assert not s["review_ready"]


def test_cli_run_and_exit_codes(media_card, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("CARD_DROP_FORGE", " ".join(STUB))
    dest = str(tmp_path / "drive")
    assert cli.main(["run", str(media_card), dest, "--name", "A001"]) == 0
    out = capsys.readouterr().out
    assert "SAFE TO FORMAT" in out and "REVIEW READY" in out
    assert cli.main(["verify", dest + "/A001"]) == 0
    assert cli.main(["status", dest]) == 0
    monkeypatch.setenv("CARD_DROP_FAULT", "enospc_after=1000")
    assert cli.main(["offload", str(media_card), dest, "--name", "A002"]) == 2
    assert "NOT SAFE TO FORMAT" in capsys.readouterr().out
    assert (tmp_path / "drive/.carddrop/metrics.prom").exists()
