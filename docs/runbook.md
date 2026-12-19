# card-drop runbook

## card-to-review

Alert: card-drop card-to-review time is burning its budget (more than 5% of cards took over
2x their footage duration to reach review).

1. `bin/card-drop status <dest>` shows review-ready time per card. Find the slow ones.
2. Many short clips? Each one reloads Whisper (about 8 s). Expected until v2 batches it.
3. Check `<dest>/.carddrop/` job rows for retries: a failing `forge make` is retried up to 3
   times. Run the same `forge make` by hand on one clip to see the error.
4. Transcripts are not needed to format the card. If the shoot is waiting, run
   `bin/card-drop process <dest> <card> --no-transcribe` to get the index now.

## unverified-offload

Alert: an offload ended mismatched or incomplete. **Do not format that card.**

1. `bin/card-drop status <dest>` names the card and why (disk full, mismatch, read error).
2. Disk full: free space or pick another drive, then run the same `offload` again. Failed
   attempts stay in the table as history.
3. Mismatch: run the offload again. If the same file mismatches twice, suspect the card reader
   or the card; try another reader, and keep the card out of rotation.
4. Only format after the run prints `SAFE TO FORMAT` and `bin/card-drop verify <dest>/<card>`
   prints `OK`.
