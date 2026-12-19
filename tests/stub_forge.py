"""Stand-in for `forge make CLIP -o SRT`: writes a one-cue SRT. Set STUB_FORGE_FAIL_ONCE=<file>
to fail the first call (the file records that it happened)."""

import os
import sys
from pathlib import Path

args = sys.argv[1:]
assert args[0] == "make", args
clip, srt = Path(args[1]), Path(args[args.index("-o") + 1])
marker = os.environ.get("STUB_FORGE_FAIL_ONCE")
if marker and not Path(marker).exists():
    Path(marker).write_text("failed once\n")
    print("stub: simulated Whisper crash", file=sys.stderr)
    sys.exit(1)
srt.write_text(f"1\n00:00:00,000 --> 00:00:01,500\nSlate {clip.stem}, take one.\n\n")
