#!/usr/bin/env bash
# Live: a fixture card with real speech (`say`), offloaded and transcribed by the real
# subtitle-forge + faster-whisper. Skips cleanly when any piece is missing.
set -euo pipefail
OUT="$1/live"
cd "$(dirname "$0")/.."
ROOT=$PWD
FORGE="${CARD_DROP_FORGE_BIN:-$ROOT/../subtitle-forge/bin/forge}"
FPY="${CARD_DROP_FORGE_PYTHON:-$ROOT/.data/forge-venv/bin/python}"
command -v say >/dev/null || { echo "SKIP: no say (macOS only)"; exit 0; }
command -v ffmpeg >/dev/null || { echo "SKIP: ffmpeg not found"; exit 0; }
[ -x "$FORGE" ] || { echo "SKIP: subtitle-forge not found at $FORGE"; exit 0; }
"$FPY" -c 'import faster_whisper' 2>/dev/null \
  || { echo "SKIP: no faster-whisper (python3.13 -m venv .data/forge-venv && .data/forge-venv/bin/pip install faster-whisper)"; exit 0; }
rm -rf "$OUT"
mkdir -p "$OUT"
export HF_HOME="$ROOT/.data/hf" HF_HUB_DISABLE_XET=1 FORGE_PYTHON="$FPY" SUBTITLE_FORGE_DATA="$OUT/forge-data"
bin/card-drop fixture "$OUT/card" >/dev/null
LINE="Scene twelve, take three. The coffee is cold and the director wants another take."
say -o "$OUT/line.aiff" "$LINE"
ffmpeg -v error -y -f lavfi -i color=c=0x707070:s=320x180:r=25 -i "$OUT/line.aiff" -shortest \
  -c:v libx264 -pix_fmt yuv420p -c:a aac "$OUT/card/DCIM/100CANON/MVI_0005.MP4"
start=$(date +%s)
bin/card-drop run "$OUT/card" "$OUT/drive" --name LIVE01 --forge "$FORGE" --model base | tee "$OUT/run.txt"
echo "card-to-review wall time: $(( $(date +%s) - start ))s"
grep -q "REVIEW READY" "$OUT/run.txt"
srt="$OUT/drive/_review/LIVE01/DCIM/100CANON/MVI_0005.MP4.srt"
cat "$srt"
grep -qi "director wants another take" "$srt" || { echo "transcript missed the slate line"; exit 1; }
bin/card-drop metrics "$OUT/drive" | grep carddrop_card_to_review_ratio_sum
echo "live ok"
