# Contributing

Thanks for your interest! Issues, ideas and pull requests are welcome; please follow the
[code of conduct](CODE_OF_CONDUCT.md).

You need Python 3.10+ and ffmpeg/ffprobe on PATH. `bash ci/run.sh --fast` creates `.venv` and
installs the dev tools (pytest, pyflakes, ascmhl) on first run.

1. `bash ci/run.sh --fast` must pass.
2. Any change to `offload.py` or `mhl.py` needs a test that fails without it. A wrong "verified"
   is worse than none, so keep `tests/test_interop.py` (the ASC reference tool) green.
3. If you add a failure mode, add a drill for it in `drills.py`.
4. Changed `slo/card-drop.yaml`? Recompile `slo/compiled/` with slo-compiler; `ci/slo.sh`
   byte-diffs it.

## Where changes land

This project is developed inside a larger monorepo (Self-made) and published as a copy. Pull
requests here are reviewed and applied upstream, then synced back, so the commit that lands may
look different from yours. You are credited as co-author.
