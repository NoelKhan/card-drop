#!/usr/bin/env bash
# SLOs: recompile slo/card-drop.yaml with slo-compiler and diff against slo/compiled/, run the
# generated promtool tests, and lint the rules and a real metrics scrape with promtool.
set -euo pipefail
PY="$1"
OUT="$2/slo"
cd "$(dirname "$0")/.."
mkdir -p "$OUT"
SC="${SLO_COMPILER_SRC:-../slo-compiler/src}"
PROMTOOL="${PROMTOOL:-$(command -v promtool || true)}"
# Self-made keeps a pinned promtool in .local-ci/tools/bin of the main checkout.
COMMON="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
for c in ../.local-ci/tools/bin/promtool "${COMMON%/.git}/.local-ci/tools/bin/promtool"; do
  if [ -z "$PROMTOOL" ] && [ -x "$c" ]; then PROMTOOL="$c"; fi
done
ran=0
if [ -d "$SC/slo_compiler" ] && "$PY" -c 'import pydantic, yaml' 2>/dev/null; then
  PYTHONPATH="$SC" "$PY" -m slo_compiler validate slo/card-drop.yaml
  PYTHONPATH="$SC" "$PY" -m slo_compiler compile slo/card-drop.yaml -o "$OUT/compiled" >/dev/null
  diff -r slo/compiled "$OUT/compiled" || { echo "slo/compiled is stale: recompile it"; exit 1; }
  echo "compiled rules match slo/compiled/"
  ran=1
else
  echo "slo-compiler not found at $SC (or no pydantic); compile check skipped"
fi
if [ -n "$PROMTOOL" ]; then
  "$PROMTOOL" check rules slo/compiled/rules/*.yml slo/extra.rules.yml
  (cd slo/compiled/tests && for t in *.test.yml; do "$PROMTOOL" test rules "$t"; done)
  "$PROMTOOL" test rules slo/extra.test.yml
  bin/card-drop fixture "$OUT/card" >/dev/null
  CARD_DROP_PYTHON="$PY" bin/card-drop run "$OUT/card" "$OUT/drive" --name A001 --no-transcribe >/dev/null
  CARD_DROP_PYTHON="$PY" bin/card-drop metrics "$OUT/drive" | "$PROMTOOL" check metrics
  ran=1
else
  echo "promtool not found; rule tests skipped"
fi
[ "$ran" = 1 ] || echo "SKIP: neither slo-compiler nor promtool available"
echo "slo ok"
