# CVP

Fast, spec-driven YouTube video maker for AI agents. You give it a spec folder
(topic, researched facts, script, technical settings); it researches with a
HoardCore-pattern loop, audits script provenance, renders scenes, assembles
with narration, and stops at a **preview pack you verify yourself**. No
machine render-verification — you are the verifier (spec D3/D6).

Built under TAM from the frozen spec in `spec/spec.md` (revision 2).
Salvages the best of the previous tool (scene design system, hybrid assemble +
narration alignment, receipts, checkpoint/resume); driver and capture engine
rewritten. Research patterns adapted from
[HoardCore](https://github.com/jjjardev/HoardCore) — patterns only, no
dependency on its code.

## Quick start

```sh
npm ci                      # puppeteer-core (pinned)
pip install "Pillow>=9.0"
python3 cvp.py selftest     # toolchain check
python3 cvp.py make examples/tiny   # smoke build -> examples/tiny/build/ (preview pack)
python3 cvp.py publish examples/tiny/build   # after YOU watch the pack; copies to handoff/
python3 cvp.py benchmark    # capture-method benchmark (screenshot vs parallel)
```

## Making a video

A spec folder contains:

```
my-video/
  spec.md          # title, ## Research outline (fronts), ## Script (tagged
                   # [V#N]/[E]/[H]), ## Source Links
  pipeline.json    # width/height/fps/output/assets/narration/music/audio
  scenes/<id>.txt  # per-scene stripped script (TTS + captions source)
  scenes/<id>.html # optional custom scene design (else template-seeded)
  audio/           # optional recorded narration WAVs (else flite TTS)
  research/        # optional local source .txt/.md files to ingest offline
```

`cvp make my-video` runs: research (per-topic vault under
`research/vaults/<topic>/`, depth preset by runtime) → provenance audit of
the script → TTS/narration alignment → capture (parallel screenshot
processes by default) → encode → Concat assembly (generated scenes + raw
footage interleaved) → your music ducked −18 dB if configured → loudnorm to
−14 LUFS → thumbnail/captions/metadata → container checks → preview pack in
`build/evidence/preview-pack.json`. Then you watch the pack and run
`cvp publish`.

## Development

```sh
python3 -m unittest discover -s tests                    # unit tests (no network)
python3 cvp.py selftest                                  # toolchain
python3 cvp.py benchmark                                 # capture benchmark receipt
python3 cvp.py make examples/tiny                        # end-to-end smoke
```

## Open loops (honest)

- **PT-2 amendment pending:** benchmark aggregate is ~40ms/frame (parallel
  screenshots), above the spec's 20ms target; screencast capture was
  benchmarked, found unreliable on real scenes (compositor stalls,
  46/48 duplicated frames), and rejected. Per spec D47 the PT-1/PT-2
  targets need a recorded amendment at release time.
- Research saturation is reported in receipts; the make flow gates on the
  script provenance audit, not on saturation alone.
- Flite TTS voice is intelligible but robotic; supply WAVs for a human voice.
- Windows unsupported (spec NG-3). No YouTube upload (handoff folder only).
- Not metered: token/time spend per stage is in receipts' wall-clock where
  shown by the harness, not aggregated.

## Author

jjjarder

## License

MIT — see `LICENSE`.
