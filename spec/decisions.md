# Decisions — CVP (new fast YouTube video tool)

Project: CVP (NEW project; salvage-only from concat-video-pipeline)
Started: 2026-12-10
Skill version: 0.6.13
Completeness history: Round 0 (seed): n/a; Round 1: 85%; Round 2: 100%; Round 3 (swarm review): 100%; Round 4 (directing amendment): 100%; Round 5 (universal amendment): 100%
Status: FROZEN
Decisions: 76 total, 0 OPEN

## Setup / seed

- D01 [INHERITED] Concern areas and fixed weights for this project: Spec/context model 1.4, Verification ownership 1.4, Capture architecture 1.3, Performance 1.3, Usage/one-command flow 1.2, Error/failure & resume 1.1, File behavior 1.0, Platform 1.0, Security/secrets 0.9, Distribution & non-goals 0.7 (software-adapted set) — source: setup, round 0
- D02 [INFERRED] This is a NEW project, not an overhaul/version of concat-video-pipeline; only the best parts of the previous tool are salvaged, prior constraints do not carry over — source: seed
- D03 [INFERRED] Machine verification (render re-check) is removed; the Oracle personally verifies the finished video — source: seed
- D04 [INFERRED] Primary goals: fast and easy YouTube video creation; the per-video spec is the AI agent's complete context; output target is YouTube — source: seed

## Round 1

- D05 [DELEGATED] Salvage depth: concepts + best parts only (spec-driven checks-lite, receipts, hybrid assemble, narration alignment, scene design system); driver/capture rewritten — rationale: keeps what demonstrably worked in the octopus build, drops the slow capture core; source: Q1, round 1
- D06 [DELEGATED] No verify/check verb in the new tool; machine checks container facts only, Oracle watches the video — rationale: verification ownership moved to human per seed; source: Q2, round 1
- D07 [DELEGATED] Human verification point: end only — preview final MP4 + thumbnail, then publish — rationale: fastest path; source: Q3, round 1
- D08 [DELEGATED] Speed target: 4-minute 720p narrated video in < 2 minutes end-to-end — rationale: screencast/parallel capture should reach it; baseline today ~35 min; source: Q4, round 1
- D09 [DELEGATED] Capture architecture decided benchmark-first: measure CDP screencast vs parallel screenshots vs in-page canvas export on one real scene, build the measured winner — rationale: baselines measured (blank 109ms, real scene ~300ms/frame); source: Q5, round 1
- D10 [DELEGATED] Reproducibility: best-effort — same spec/assets regenerates a visually equivalent video; no byte-determinism promise — rationale: human verifies visually, pixel-identity buys nothing; source: Q6, round 1
- D11 [DELEGATED] Default preset: 1280x720, 24fps, narrated generated scenes — rationale: fastest professional-looking; source: Q7, round 1
- D12 [DELEGATED] One-command entry: single `make` flow spec → capture → encode → assemble → thumbnail/captions/metadata, stops before publish — rationale: ease is the product; source: Q8, round 1
- D13 [DELEGATED] Voice: built-in flite TTS per-scene WAVs auto-aligned by default — rationale: works offline today; source: Q9, round 1
- D14 [DECIDED] Music: user-supplied music file mixed under narration when spec provides one (Q10 option b) — source: Q10, round 1
- D15 [DELEGATED] Script/facts: agent researches and drafts, sources cited in spec, no pre-render approval (Q11 option a) — rationale: mostly-default confirmed by Oracle, amended by D16; source: Q11, round 1
- D16 [DECIDED] Research workflow modeled on HoardCore (per-topic vault, DISCOVER→INGEST→RECALL→EMIT loop, depth presets, [V]/[E]/[H] provenance, adversarial audit of script claims) adapted into a research-loop toolkit optimized for CVP; integration = patterns only, no dependency on HoardCore code/CLI — source: Q11 + integration question, round 1
- D17 [DELEGATED] Context packet per video: spec folder (spec.md creative + sources/script, technical config, per-scene script files) — rationale: proven in octopus build; source: Q12, round 1
- D18 [DELEGATED] Spec wins over tool defaults on conflict; defaults fill gaps only — rationale: spec is agent's authority; source: Q13, round 1
- D19 [DELEGATED] Source model: generated scenes primary; raw footage optional hybrid interleaving — rationale: keeps salvage hybrid value without making default complex; source: Q14, round 1
- D20 [DELEGATED] Web access: agent fetches sources for facts and cites them; no stock-media downloads by default — rationale: provenance without media-rights surface; source: Q15, round 1
- D21 [DELEGATED] Mid-render failure: resume from last completed scene (per-scene checkpoint) — rationale: already proven; source: Q16, round 1
- D22 [DELEGATED] Retention: final MP4 + spec + receipts kept; intermediate frames deleted — rationale: regenerable from spec; source: Q17, round 1
- D23 [DELEGATED] Error surface: JSON receipt per failure with stage, reason, exact resume command — rationale: agent-consumable; source: Q17b, round 1
- D24 [DELEGATED] Machine quality floor: container facts (resolution/fps/duration/audio present) + loudness normalization to target — rationale: basics without render verification; source: Q18, round 1
- D25 [DELEGATED] Platform: Linux primary, macOS documented, Windows non-goal — rationale: current environment reality; source: Q19, round 1
- D26 [DELEGATED] No YouTube upload in v1; publish = ready-to-upload handoff folder — rationale: zero credentials surface; source: Q20, round 1
- D27 [DECIDED] Project home: new standalone sibling folder beside concat-video-pipeline (working slug cvp-fast; rename in Round 2) — source: Q21, round 1

## Round 2

- D28 [DELEGATED] License/distribution: MIT, public repo — rationale: matches HoardCore and previous CVP posture; source: R2, round 2
- D29 [DELEGATED] Research depth by runtime: <2min → 3 passes/≥5 sources; 2–6min → 6/≥8; >6min or spec deep → ≤10/≥15 (HoardCore presets mapped to video length) — source: R3, round 2
- D30 [DELEGATED] Provenance strictness: every factual script claim tagged [V#N] verbatim or demoted [E]; script audit must pass before render (claims audit, not pixel verify) — source: R4, round 2
- D31 [DELEGATED] Vault scope: one vault per video topic, memory-first reuse across videos on same topic/channel — source: R5, round 2
- D32 [DELEGATED] Front decomposition: one research front per planned segment/fact; segment written only when its front saturates — source: R6, round 2
- D33 [DELEGATED] Low-evidence segment: dropped or explicitly labeled uncertain on screen, never asserted — source: R7, round 2
- D34 [DELEGATED] Benchmark acceptance: capture winner must measure <100ms/frame on a real scene; if none does, D08 speed target revises to benchmark-best — source: R8, round 2
- D35 [DELEGATED] Output formats: MP4 (H.264+AAC), WAV narration, SRT captions, PNG thumbnail — source: R9, round 2
- D36 [DELEGATED] Loudness: normalize to −14 LUFS integrated — rationale: YouTube playback normalization reference; source: R10, round 2
- D37 [DELEGATED] User music mix: ducked −18 dB under narration with fades at scene edges (implements D14) — source: R11, round 2
- D38 [DELEGATED] Thumbnail: auto-generated from best scene frame + title text overlay — source: R12, round 2
- D39 [DELEGATED] Captions: auto-generated from script sentences, proportionally timed per scene — source: R13, round 2
- D40 [DELEGATED] Salvage list approved: scene design system/templates, hybrid assemble + narration alignment, receipts-lite container checks, per-scene checkpoint/resume, perceptual-compare concept, spec/contract structure; driver+capture rewritten, research module new — source: R14, round 2
- D41 [DELEGATED] Non-goals v1 approved: no YouTube upload, no Windows, no stock downloads, no byte-determinism, no live filming/multi-camera, no cloud/multi-user, no verify verb — source: R15, round 2
- D42 [DECIDED] Project name: CVP (folder renamed cvp-fast → cvp) — source: Oracle naming answer, round 2

## Round 3 (swarm review resolutions)

- D43 [DECIDED] Speed budget split: PT-1 covers render pipeline only (capture+encode+assemble+deliverables); research budgeted separately per-pass with timeouts and reported separately — source: Oracle Round-3 answer, round 3
- D44 [DECIDED] Publish flow: make produces build outputs + preview pack; publish copies exact previewed hashes to handoff only after Oracle confirmation — source: Oracle Round-3 answer, round 3
- D45 [DECIDED] Verification set: full preview pack (MP4 + thumbnail + captions + metadata) reviewed by Oracle; publish binds their hashes — source: Oracle Round-3 answer, round 3
- D46 [DECIDED] Benchmark protocol fixed in spec: representative scene, 3-run median, aggregate throughput incl. workers, frame-integrity (count + duplicate detection), machine/load recorded — source: Oracle Round-3 answer, round 3
- D47 [DECIDED] If benchmark best misses speed floor: halt, amend spec targets by recorded decision, then continue — source: Oracle Round-3 answer, round 3
- D48 [DECIDED] Scribe revision: concrete config schema (pipeline.json fields/types/defaults/precedence), spec-folder layout, and example packet requirements added to spec §2 — swarm fixes C11/U1; source: review loop, round 3
- D49 [DECIDED] Scribe revision: provenance grammar restated (scope = quantitative/unique claims, verbatim tolerance, mapping, canonical tagged script, tag stripping for TTS/on-screen/captions) — swarm fixes C7/U4; source: review loop, round 3
- D50 [DECIDED] Scribe revision: vault location/topic key/staleness and memory-first high+AND-hit gate specified; saturation quota scope and depth boundaries fixed — swarm fixes C8/C9/C10/U5/U6; source: review loop, round 3
- D51 [DECIDED] Scribe revision: benchmark acceptance redefined on aggregate throughput (PT-2) with frame-integrity requirement; PT-3 resume metric redefined to first-new-frame — swarm fixes C2/C4/F4/F6/F7; source: review loop, round 3
- D52 [DECIDED] Scribe revision: narration derivation rule (scene seconds derived from WAV durations), partial-list semantics, and ducking definition (static −18 dB vs music integrated loudness, 0.5s fades, loudnorm after mix, −1 dBTP ceiling) specified — swarm fixes C12/C13/C14/F8/U2; source: review loop, round 3
- D53 [DECIDED] Scribe revision: receipt schema gains resume_command; field→affected-stages invalidation map incl. script/raw/WAV hash binding specified — swarm fixes C15/U11/U12; source: review loop, round 3
- D54 [DECIDED] Scribe revision: machine-check layers clarified (script audit gate, container+loudness gate, perceptual compare excluded from default flow); Concat assembler named as architecture component; error matrix extended (TTS/encode/disk/source access/kill-in-encode/screencast integrity) — swarm fixes C5/C6/C17/C18/U14; source: review loop, round 3
- D55 [DECIDED] Scribe revision: `make` invocation + progress surface specified; rejection/redo granularity (per-scene reuse via checkpoint hashes, spec amendment on reject) and publish confirmation/hash binding specified; preview pack defined as verification set — swarm fixes C1/U7/U8/U9/U10 (with D44/D45); source: review loop, round 3
- D56 [DECIDED] Scribe revision: salvage inventory enumerated with predecessor source paths and copied-vs-rewritten ruling per component — swarm fixes C21/U13; source: review loop, round 3
- D57 [DECIDED] Scribe revision: acceptance criteria added/corrected (preset counts, no-dependency, retention, loudness without music, publish hash binding, benchmark evidence) — swarm fixes C19/C22/C24; source: review loop, round 3

## Round 4 (Stage 3 feedback amendment)

- D58 [DECIDED] Directing checkpoint: the make flow SHALL stop after research + script audit and present script + storyboard plan for Oracle approval before TTS/render; supersedes the end-only approval part of D7 and the no-pre-render-approval part of D15 (final preview verification D7/D45 retained) — source: Oracle MVP feedback + Round-4 answer
- D59 [DECIDED] Every video spec SHALL contain a full director brief (audience, tone, pacing, visual style tokens, narration/music direction, thumbnail concept), agent-drafted, Oracle-approved/edited at the checkpoint — source: Oracle Round-4 answer
- D60 [DECIDED] Storyboard plan: per-scene visual, beats, and duration presented at the checkpoint, derived from outline/script/config — source: Oracle Round-4 answer
- D61 [DECIDED] Approval binding: resume requires --director-approved with input hash matching the presented plan; spec/script/config changes after presentation force re-presentation — source: review loop, round 4
- D62 [DECIDED] PT-2 amendment (D47 process): aggregate capture target revised ≤20ms/frame → ≤45ms/frame, based on benchmark receipt 2026-12-10 (parallel screenshots 39.9ms/frame aggregate, integrity-passing; screencast rejected on real-scene evidence) — source: benchmark receipt + Oracle resume direction, round 4

## Round 5 (universal system amendment)

- D63 [DECIDED] Primary render engine: ffmpeg EDL renderer behind a render(input,ctx) adapter; Concat retained as optional interactive/preview adapter only — source: Oracle Round-5 answer
- D64 [DECIDED] Alpha overlay path v1: RGBA PNG-sequence capture (omitBackground) baked onto raw segments via ffmpeg overlay; VP9-alpha WebM and Concat-native alpha deferred as gated spikes — source: Oracle Round-5 answer
- D65 [DECIDED] Transcription: faster-whisper int8 (small default, model pinned in receipts) in the ingest stage — source: Oracle Round-5 answer
- D66 [DECIDED] Proceed by drafting spec revision 4 (universal system) before building — source: Oracle Round-5 answer
- D67 [DELEGATED] Bundle schema: bundle.json (schema_version 2) is the single machine-readable render contract (brief/catalog/timeline/overlays/audio/deliverables); pipeline.json becomes a derived projection; strict unknown-key rejection; defaults cascade profile<brief<segment<asset — roadmap Uni1 adopted; source: review loop, round 5
- D68 [DELEGATED] Ingest stage: deep-probe manifest, faster-whisper transcription with word timestamps, scene/silence detection, proxies, separate media vault, select ranking per spec section — roadmap Uni2 adopted; source: review loop, round 5
- D69 [DELEGATED] EDL: agent-authored versioned edl.json (segments with source in/out, speed, layout, overlays, audio, transitions), deterministic executor, validate + post-build reconciliation gates, director approves EDL hash — roadmap Uni3 adopted; source: review loop, round 5
- D70 [DELEGATED] HTML asset system: typed assets (lower-third/title/stat/chart/diagram/end-card) with validated data bindings, transcript-cue sync, alpha capture gates, fallback policy (bake default) — roadmap Uni4 adopted; source: review loop, round 5
- D71 [DELEGATED] Render pipeline: streaming frame pipe + scene-parallel workers + optional VAAPI encode, fingerprint-keyed cache, benchmark hash-sequence integrity — roadmap Uni5 adopted; source: review loop, round 5
- D72 [DELEGATED] Audio intelligence: per-clip cleanup derivatives, measured-relative gain + sidechain ducking option, sentence-level synth timing feeding captions, single timeline source for chapters — roadmap Uni7 adopted; source: review loop, round 5
- D73 [DELEGATED] Research depth: SSRF validator on direct legs, optional FlareSolverr terminal leg (env endpoint), independent-text dedup counting, tension detection, source quality tiers — roadmap Uni8 adopted as patterns; source: review loop, round 5
- D74 [DELEGATED] Director UX: animatic checkpoint (cheap EDL preview) before full render, per-scene verdicts with anchored comments, preview review sheet in pack — roadmap Uni9 adopted; source: review loop, round 5
- D75 [DELEGATED] Quality/CI: EDL integrity checks inside accept (frame counts, cut boundaries), golden-frame perceptual tests in CI only, tiered CI (unit hosted / smoke hosted / full self-hosted) — roadmap Uni10 adopted; source: review loop, round 5
- D76 [DELEGATED] Packaging fixes adopted from Uni10/PKG: segment-relative thumbnail with short text rule, chapter labels from segment titles with <10s merge, description template with titled sources, caption cue limits (≤42 chars/line, ≤2 lines, ≤7s) — source: review loop, round 5
