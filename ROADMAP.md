# Roadmap

## v1 (done)

Verified offload with ASC MHL, a resumable per-clip pipeline (ffprobe, subtitle-forge
transcripts, review index), Prometheus metrics, two compiled SLOs, and disk-full and
corrupt-clip drills.

## v2

1. One Whisper load per card (batch transcription) so short clips meet the 2.0x SLO.
2. tape-qc-style technical checks per clip (black frames, silence, clipping, loudness).
3. footage-finder indexing (`ff index`) after each verified offload.
4. Proxy rendering for formats ffmpeg cannot decode (BRAW, R3D), moved here from
   footage-finder so proxies are built once, at offload.
5. Watch mode: start an offload when a card mounts (also moved from footage-finder).
6. Publish to dailies-room and write a morning dailies report: clips, flags and the first
   searchable lines of dialogue.

## Later

- Copy to two destinations at once, verified against the same source hash.
- Root and directory hashes in MHL generations.
