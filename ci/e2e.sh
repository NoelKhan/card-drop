#!/usr/bin/env bash
# End to end through the CLI: a fixture card from ffmpeg, offload + process with a stub
# transcriber, verify, metrics, both drills, and the safe-to-format refusals.
set -euo pipefail
PY="$1"
OUT="$2/e2e"
cd "$(dirname "$0")/.."
command -v ffmpeg >/dev/null || { echo "ffmpeg not found (apt-get install ffmpeg / brew install ffmpeg)"; exit 1; }
rm -rf "$OUT"
mkdir -p "$OUT"
export CARD_DROP_PYTHON="$PY" CARD_DROP_FORGE="$PY $PWD/tests/stub_forge.py"
cd_() { bin/card-drop "$@"; }

cd_ fixture "$OUT/card" --corrupt
cd_ run "$OUT/card" "$OUT/drive" --name A001 | tee "$OUT/run.txt"
grep -q "SAFE TO FORMAT" "$OUT/run.txt"
grep -q "REVIEW READY" "$OUT/run.txt"
grep -q "Slate MVI_0001, take one." "$OUT/drive/_review/A001/index.md"
cd_ verify "$OUT/drive/A001"

# A damaged copy must fail verify.
cp -R "$OUT/drive/A001" "$OUT/damaged"
printf 'x' >>"$OUT/damaged/MISC/CARD.XML"
if cd_ verify "$OUT/damaged"; then echo "verify passed a damaged copy"; exit 1; fi

# Disk full mid-offload: exit 2, not safe, no manifest.
rc=0
CARD_DROP_FAULT=enospc_after=40000 cd_ offload "$OUT/card" "$OUT/drive" --name A002 || rc=$?
[ "$rc" = 2 ] || { echo "expected exit 2 on disk full, got $rc"; exit 1; }
[ ! -d "$OUT/drive/A002/ascmhl" ]
if cd_ process "$OUT/drive" A002 --no-transcribe; then echo "processed an unverified card"; exit 1; fi

cd_ status "$OUT/drive"
cd_ metrics "$OUT/drive" >"$OUT/metrics.prom"
grep -q 'carddrop_offloads_total{result="incomplete"} 1.0' "$OUT/metrics.prom"
grep -q 'carddrop_card_to_review_ratio_bucket{le="2.0"} 1.0' "$OUT/metrics.prom"

cd_ drill all --workdir "$OUT" --json "$OUT/drills.json" | tee "$OUT/drills.md"
echo "e2e ok"
