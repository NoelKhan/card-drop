#!/usr/bin/env bash
# shellcheck disable=SC2329  # stage_* functions are called indirectly
# card-drop local CI. Usage: ci/run.sh [--fast]   (STAGES=a,b to pick stages)
#   full : preflight, static, unit, e2e, slo, live
#   fast : preflight, static, unit, e2e (no Whisper, no network beyond pip)
#   e2e needs ffmpeg; slo skips without ../slo-compiler or promtool; live skips without a
#   Python that has faster-whisper (CARD_DROP_FORGE_PYTHON or .data/forge-venv) or without `say`.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
FAST=0
for a in "$@"; do
  case "$a" in
    --fast) FAST=1 ;;
    -h|--help) sed -n 2,4p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if [ -n "${STAGES:-}" ]; then
  IFS=',' read -r -a RUN_STAGES <<<"$STAGES"
elif [ "$FAST" = 1 ]; then
  RUN_STAGES=(preflight static unit e2e)
else
  RUN_STAGES=(preflight static unit e2e slo live)
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/.data/ci/$RUN_ID"
mkdir -p "$OUT"
PY="${CARD_DROP_PYTHON:-$ROOT/.venv/bin/python}"
BASE_PY="${CARD_DROP_BASE_PYTHON:-}"
if [ -z "$BASE_PY" ]; then
  for c in /usr/local/bin/python3.13 python3.13 python3.12 python3; do
    if command -v "$c" >/dev/null; then BASE_PY="$c"; break; fi
  done
fi
export PYTHONPYCACHEPREFIX="$ROOT/.data/pycache"
export PIP_CACHE_DIR="$ROOT/.data/pip-cache"
RESULTS=()
FAILED=0

stage_preflight() {
  if [ ! -x "$PY" ]; then
    echo "creating .venv from $BASE_PY"
    "$BASE_PY" -m venv "$ROOT/.venv" || return 1
    PY="$ROOT/.venv/bin/python"
  fi
  "$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(sys.version)' || return 1
  if ! "$PY" -c 'import xxhash, prometheus_client, pytest, pyflakes, yaml, ascmhl' 2>/dev/null; then
    "$PY" -m pip install -q -r requirements.txt -r requirements-dev.txt || return 1
  fi
  command -v ffmpeg >/dev/null && ffmpeg -version | head -n 1 || echo "ffmpeg not found: e2e will fail"
}

stage_static() {
  "$PY" -m compileall -q src tests || return 1
  "$PY" -m pyflakes src tests || return 1
  bash -n ci/*.sh bin/card-drop || return 1
  if command -v shellcheck >/dev/null; then shellcheck ci/*.sh bin/card-drop; else echo "shellcheck not installed; skipped"; fi
}

stage_unit() {
  "$PY" -m pytest -q -p no:cacheprovider
}

stage_e2e() {
  "$ROOT/ci/e2e.sh" "$PY" "$OUT"
}

stage_slo() {
  "$ROOT/ci/slo.sh" "$PY" "$OUT"
}

stage_live() {
  "$ROOT/ci/live.sh" "$OUT"
}

for s in "${RUN_STAGES[@]}"; do
  if ! declare -F "stage_$s" >/dev/null; then echo "unknown stage: $s" >&2; exit 64; fi
  printf '== %s\n' "$s"
  start=$(date +%s)
  stage_"$s" >"$OUT/$s.log" 2>&1
  rc=$?
  dur=$(( $(date +%s) - start ))
  status=pass
  if [ $rc -eq 0 ] && grep -q '^SKIP:' "$OUT/$s.log"; then status=skip; fi
  if [ $rc -ne 0 ]; then status=fail; FAILED=1; fi
  tail -n 3 "$OUT/$s.log" | sed 's/^/   /'
  printf '   -> %s (%ss)\n' "$status" "$dur"
  RESULTS+=("$s|$status|$dur")
  [ $rc -ne 0 ] && break
done

{
  echo "# card-drop CI $RUN_ID"
  echo
  echo "| stage | result | seconds |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; echo "| $n | $st | $d |"; done
} >"$OUT/report.md"
{
  printf '{"run":"%s","ok":%s,"stages":[' "$RUN_ID" "$([ $FAILED = 0 ] && echo true || echo false)"
  sep=""
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; printf '%s{"name":"%s","result":"%s","seconds":%s}' "$sep" "$n" "$st" "$d"; sep=","; done
  printf ']}\n'
} >"$OUT/report.json"
echo "report: $OUT/report.md"
exit $FAILED
