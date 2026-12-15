# CVP — Resume Brief (2026-12-10 night)

Read this first tomorrow. Everything below is on disk; nothing needs re-deriving.

## Where things stand

**New project (active):** `/home/jjjarder/Desktop/PROJECTS/JJJARDEV/cvp/`
- Git: local commits only, **never pushed**. HEAD `42b8924` + universal build (see below).
  - `26cc2fa` feat: initial CVP from frozen spec rev2
  - `9b09d56` chore: ignore Concat sibling projects
  - `ecf369f` polish: motion template v2, default transitions, generated music bed
  - `5777fd6` feat: director checkpoint (spec rev3 draft)
- Spec: `spec/spec.md` — **FROZEN rev2**, amended to **DRAFT rev3** (director checkpoint, D58–D61). Verifier PASS. **Rev 3 FROZEN 2026-12-14** (commit `53125fe`, verifier PASS; D62 PT-2 amendment ≤45ms on benchmark evidence).
- Works today: `python3 cvp.py make examples/tiny` (stops at director checkpoint), `--director-approved` resumes to preview pack. `cvp publish <build>` hash-bound handoff. Tests 11/11 pass. Selftest ok.
- Benchmark verdict: parallel screenshot processes win (39.9ms/frame aggregate vs 82.6 sequential); **screencast tested and REJECTED** (compositor stalls on real scenes, 46/48 duplicated frames). PT-2 (20ms) NOT met → `amendment_required: true` in benchmark receipt (D47 process).

**Delivered video (previous tool):** `/home/jjjarder/octopus-fun-facts.mp4`
4:18, 720p24, narrated, all gates passed. Build: `$HOME/cvp-funfacts/`.
Old repo `/home/jjjarder/Desktop/PROJECTS/JJJARDEV/concat-video-pipeline` has the
pre-overhaul work as **uncommitted modifications** + hybrid mode — treat as
salvage archive only; do not build on it unless asked.

**HoardCore reference:** `/home/jjjarder/Desktop/PROJECTS/JJJARDEV/HoardCore`
(patterns only imported into CVP research module; no runtime dependency, D16).

## Decisions pending (Oracle, tomorrow)

1. **Freeze spec rev3?** (director checkpoint D58–D61) — say "freeze rev 3".
2. **Next build proof:** (a) re-render octopus video through new flow
   (director checkpoint → v2 template → parallel capture, ~10–15 min), or
   (b) Stage 4/5 audit+design swarms on new CVP code first, or
   (c) new topic with Oracle directing in spec phase.
3. **PT-2 amendment (D47):** accept benchmark-best (~40ms/frame) and revise
   PT-1/PT-2 targets at freeze/release time.

## Resume commands

```sh
cd /home/jjjarder/Desktop/PROJECTS/JJJARDEV/cvp
python3 -m unittest discover -s tests        # 11 tests, no network needed
python3 cvp.py selftest
python3 cvp.py make examples/tiny            # stops at director checkpoint
python3 cvp.py make examples/tiny --director-approved
python3 cvp.py benchmark                     # ~1 min, receipt to stdout
# watch the demo: examples/tiny/build/tiny.mp4
```

## Gotchas (learned the hard way)

- Concat headless only writes under `$HOME` — build dirs under /tmp fail assemble.
- Research hunts on a cold vault take ~90s (live DuckDuckGo/Bing); vault persists
  at `cvp/research/vaults/<topic>/vault.db`, memory-first helps on re-runs.
- Capture: pin every frame incl. cache hits (resume determinism, D51/Round-4);
  parallel = separate Chrome processes per scene (in-browser parallel pages stall).
- Machine is heavily loaded by user's Gradle/Kotlin daemons — timings vary 2–3×.
- `examples/tiny/build/` is gitignored; demo MP4 lives only there (+ handoff subdir).

## Stage state (TAM)

Stage 2 (build) ✅ → Stage 3 (hiccup/MVP acceptance) ✅ → rev3 frozen →
Stage 4/5 swarms + fix round ✅ → 10-axis universal swarm + HoardCore web
research → **rev4 FROZEN (D63-D76) + universal build ✅**: bundle.json flow,
ingest (faster-whisper in .venv-ingest, media vault), EDL validate/execute
(ffmpeg primary), RGBA alpha overlays baked, animatic director checkpoint,
examples/universal demo make complete (accept all true, -14.23 LUFS).
**Next: Oracle directs a real topic through the new flow (Stage 7), or
Tier-2 roadmap items (neural TTS AU-01, sidechain AU-07, template packs).**
