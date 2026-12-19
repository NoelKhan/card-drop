from pathlib import Path

import yaml

from conftest import needs_ffmpeg

from card_drop import drills, metrics, offload
from card_drop.offload import Faults

ROOT = Path(__file__).resolve().parents[1]


@needs_ffmpeg
def test_drills_pass(tmp_path):
    results = [drills.disk_full(tmp_path / "a"), drills.corrupt_clip(tmp_path / "b")]
    failed = [(r["drill"], c) for r in results for c in r["checks"] if not c["ok"]]
    assert not failed, drills.table(results)


def test_slo_file_matches_exported_metrics(plain_card, tmp_path):
    offload.offload(plain_card, tmp_path / "d", name="A1", faults=Faults())
    exported = {m.name for m in metrics.registry(tmp_path / "d").collect()}
    docs = list(yaml.safe_load_all((ROOT / "slo/card-drop.yaml").read_text()))
    lat = docs[0]["spec"]["indicator"]["latencyMetric"]
    assert lat["histogram"] in exported and float(lat["threshold"]) in metrics.RATIO_BUCKETS
    ratio = docs[1]["spec"]["indicator"]["ratioMetric"]
    assert ratio["total"].split("{")[0].removesuffix("_total") in exported
    assert (ROOT / "slo/compiled/rules/card-drop-card-to-review.rules.yml").exists()
