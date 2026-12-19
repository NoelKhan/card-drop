# card-drop

Plug in a camera card, get a verified copy you can trust and a review page for every clip.
card-drop copies a card with xxHash checksums, writes an ASC MHL manifest only when every file
matches, then probes each clip and writes a rough transcript with
[subtitle-forge](https://github.com/NoelKhan/subtitle-forge). Each stage exports Prometheus metrics, and two SLOs
(card-to-review time and zero unverified offloads) are compiled into alert rules.

## Why

On a set, the card that gets formatted before its copy was checked is the one that held the
best take. A digital imaging technician (DIT) checks every copy against its checksums and keeps
a manifest. card-drop does that job for small shoots, and treats it as an SRE workload: a job
table that resumes, metrics, an SLO and drills for the failures a set really has.

## Quick start

```bash
bash ci/run.sh --fast                 # Python 3.10+ and ffmpeg/ffprobe on PATH; creates .venv
bin/card-drop fixture /tmp/card       # a fake DCIM card made with ffmpeg
bin/card-drop run /tmp/card /tmp/drive --name A001 --no-transcribe
bin/card-drop verify /tmp/drive/A001  # re-hash the copy against its ASC MHL history
bin/card-drop status /tmp/drive
bin/card-drop drill all               # disk-full and corrupt-clip drills
```

`offload` exits 2 and prints `NOT SAFE TO FORMAT` unless every file was copied, re-read and
matched. For transcripts, point `--forge` at subtitle-forge (`forge` on PATH and
`../subtitle-forge/bin/forge` are found automatically) and give it a Python with
faster-whisper through `FORGE_PYTHON`.

Commands: `offload`, `process`, `run` (offload then process), `verify`, `status`, `metrics`
(node_exporter textfile, or `--serve PORT`), `drill`, `fixture`.

## What lands on the drive

```text
<dest>/
  A001/                      the copied card, byte for byte
    ascmhl/0001_A001_<time>Z.mhl, ascmhl_chain.xml
  _review/A001/index.md      one row per clip: duration, flags, first line of dialogue
  _review/A001/.../*.srt     per-clip transcripts
  .carddrop/card-drop.sqlite job table (offloads, failed attempts kept as history)
  .carddrop/metrics.prom     Prometheus textfile
```

## Architecture

- `offload.py` hashes the source while copying to `.part` files, re-reads every copy, and
  writes an MHL generation (`mhl.py`, ASC MHL v2.0 with the C4 chain) only when all match.
  It keeps 16 MiB free on the destination and stops cleanly on ENOSPC.
- `pipeline.py` runs per-clip jobs from SQLite: ffprobe, then `forge make` as a subprocess
  (so the two Python environments never mix), then the review index. A killed run resumes;
  a job gives up after 3 attempts.
- `metrics.py` rebuilds counters and histograms from the job table, so they survive restarts.
- `slo/card-drop.yaml` is compiled by [slo-compiler](https://github.com/NoelKhan/slo-compiler) into `slo/compiled/`;
  `slo/extra.rules.yml` pages on the first unverified offload. See
  [docs/runbook.md](docs/runbook.md).
- `drills.py` injects faults into fixture cards and checks that card-drop refuses to call the
  card safe, then recovers.

The ASC reference tool (`ascmhl`, pip) reads and verifies card-drop's manifests and catches a
tampered file (`tests/test_interop.py`).

## Drills

From `bin/card-drop drill all` on fixture cards:

| drill        | injected                                                             | detected in | recovered in | checks |
| ------------ | -------------------------------------------------------------------- | ----------- | ------------ | ------ |
| disk-full    | ENOSPC after 39922 of 79845 bytes                                    | 0.003s      | 0.003s       | 7/7    |
| corrupt-clip | 1 flipped byte in the copy of MVI_0002.MP4; a truncated MVI_0004.MP4 | 0.004s      | 0.205s       | 6/6    |

## CI

`bash ci/run.sh` runs preflight, static, unit (22 tests), e2e (fixture card, both drills),
slo (compile and byte-diff, promtool rule tests) and live (a fixture clip with speech from
`say`, transcribed by real faster-whisper). `--fast` stops after e2e. slo and live skip
cleanly when slo-compiler, promtool, `say` or faster-whisper are missing. Reports go to
`.data/ci/<run-id>/report.md`.

## Honest limits

- Tested on generated fixture cards only; real camera formats have not been through it yet.
- The live run misses the card-to-review SLO on short clips: 13.7 s of footage took 37 s
  (2.7x against a 2.0x target), because subtitle-forge loads Whisper again for every clip
  (about 8 s each). Real clips are minutes long, so this should amortise; v2 loads the model
  once per card.
- No watch mode: you run it by hand after the card mounts.
- BRAW, R3D and ProRes RAW are copied and verified but not probed or transcribed (ffmpeg cannot
  decode them); they are flagged in the index.
- MHL generations are "transfer" only, with no root or directory hashes.
- macOS-tested; Linux runs the fast CI.

## License

MIT, see [LICENSE](LICENSE).
