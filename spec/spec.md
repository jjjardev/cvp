# CVP — Normative Specification

| Field | Value |
|---|---|
| Artifact | CVP: a fast, spec-driven YouTube video maker for AI agents, with human verification |
| Date | 2026-12-10 |
| Status | FROZEN (revision 3) |
| Decisions | 62 (D1 to D62), 0 OPEN |
| Completeness at draft | 100% |
| Skill version | 0.6.13 |
| Author | jjjarder |

## 0. How to Read This Spec

Written for the AI Builder that will implement this artifact. The human (Oracle) reads to verify intent and personally verifies finished videos. (D7)

- Status FROZEN means this spec is the single source of truth. Implementation MUST conform or raise a spec query citing a decision number. (D18)
- Lines beginning `NOTE:` are Oracle review annotations placed directly beneath the annotated statement. The Scribe enumerates every NOTE and revises; the human does not edit normative text directly.
- OPEN markers are unresolved. Do not implement affected areas while OPEN items exist unless the Oracle records a waiver.
- MUST, SHOULD, MAY follow RFC 2119.
- This is a NEW project salvaging only the best parts of the previous tool; prior-project constraints do not carry over, lessons learned do. (D2) (D40)
- Terms: Oracle = the human owner/verifier. Builder = the implementing agent. "Make" = the one-command build flow (3.5). (D12) (D45)

## 1. Goals and Non-Goals

### 1.1 Goals

- G-1. An agent SHALL produce a complete YouTube-ready video (MP4, thumbnail, captions, metadata) from a per-video spec folder via one `make` command that stops before publish. (D12)
- G-2. Render-pipeline wall-clock for a 4-minute 720p narrated video SHALL meet PT-1, with research time budgeted and reported separately. (D43)
- G-3. The per-video spec folder SHALL be the agent's complete context — intent, researched facts with provenance, script, technical parameters — sufficient to regenerate the video without chat history. (D4) (D17)
- G-4. Every quantitative or uniquely identifying factual claim in a script SHALL trace verbatim to a cited source or be demoted/removed before rendering. (D30) (D49)
- G-5. Generated scenes SHALL be the primary source model, with raw footage optionally interleaved in the same timeline. (D11) (D19)
- G-6. The Oracle SHALL personally verify the finished video via preview pack; no machine render-verification verb SHALL exist. (D3) (D6) (D45)
- G-7. The Oracle SHALL direct the video before production: no TTS or rendering SHALL start before the director checkpoint approval (3.2.4). (D58)

### 1.2 Non-Goals

- NG-1. No machine render verification (re-render/hash gate) in the default flow — the Oracle verifies by watching and inspecting the preview pack. (D3) (D6)
- NG-2. No YouTube upload or credential handling in v1; publish copies a ready-to-upload handoff folder. (D26)
- NG-3. No Windows support in v1. (D25)
- NG-4. No stock-media downloads by default; web access is for factual sources only. (D20)
- NG-5. No byte-determinism guarantee; the same spec regenerates a visually equivalent video. (D10)
- NG-6. No live filming, multi-camera, cloud, or multi-user features in v1. (D41)

## 2. Data Model

### 2.1 Spec folder layout (per video)

- 2.1.1 Each video SHALL live in a spec folder with this layout: `spec.md` (director brief per 2.1.3, creative intent, research outline, tagged canonical script, source links), `pipeline.json` (technical config, 2.2), `scenes/<nn>_<slug>.txt` (per-scene stripped script, 2.7), `audio/` (narration WAVs, optional user music), `research/grounding-<topic>.md` (2.6), and build outputs plus `evidence/` receipts under a build root the config names. (D17) (D48) (D59)
- 2.1.2 The spec folder SHALL include one worked example packet (a tiny complete fixture video spec) in the project repo, and Builders SHALL treat it as the format authority. (D48)

### 2.2 Technical config (`pipeline.json`, JSON)

- 2.2.1 Fields: `width` (int, default 1280), `height` (int, default 720), `fps` (int, default 24), `output` (leaf filename, default `video.mp4`), `assets` (ordered list, 2.3), `narration` (list of WAV paths aligned by asset index, default []), `music` (path or null, default null), `audio` (`{narration: bool default false, target_lufs: number default -14}`), `deliverables` (`{thumbnail: path default "thumbnail.png", metadata: path default "metadata.md", required: bool default true}`). Absent fields take defaults; present fields win over defaults and over tool presets. (D11) (D18) (D48)
- 2.2.2 Field types SHALL be validated strictly (ints not booleans, strings non-empty, paths as in 2.3/2.4); invalid config SHALL be rejected before any write or execution. (D48) (D53)

### 2.3 Assets

- 2.3.1 A generated asset is `{"id": "<scene-id>", "seconds": <number>}` or `"id:seconds"`; scene ids SHALL match `^[A-Za-z0-9][A-Za-z0-9_-]*$`, be unique, and seconds SHALL be > 0. (D19) (D48)
- 2.3.2 A raw asset is `{"file": "<path>", "source": "raw"}` with no `id` and no `seconds` in v1; paths resolve relative to the build root or absolute (operator-authored config), and SHALL exist as files at assembly time. (D19) (D48)
- 2.3.3 Effective scene duration SHALL be derived as: if a narration WAV exists for that asset index, `ceil(wav_duration + 1.5s)`; otherwise the configured `seconds`. A WAV longer than configured seconds SHALL extend the scene, never be truncated. (D52)

### 2.4 Narration and music

- 2.4.1 Narration WAVs align by asset index; assets without a WAV are silent; a WAV list longer than the asset list SHALL be a config error. (D48) (D52)
- 2.4.2 Default narration SHALL be synthesized per scene with flite TTS from the stripped per-scene script when no WAV is provided for that index. (D13)
- 2.4.3 `music`, when set, SHALL be a user-supplied audio file mixed per 3.4.4. (D14)

### 2.5 Research vault

- 2.5.1 Vaults SHALL live at `<project>/research/vaults/<topic-slug>/vault.db` (SQLite), one per topic; topic slug derives from the spec title. (D31) (D50)
- 2.5.2 Memory-first: a live hunt SHALL be skipped only when vault recall returns a high-confidence hit that is also an all-term (AND) hit, per HoardCore's gate; otherwise the hunt runs. (D16) (D50)
- 2.5.3 Vault entries older than 90 days SHALL be revalidated (re-fetched) before grounding a new video on them. (D50)

### 2.6 Grounding artifact

- 2.6.1 Each video's research SHALL emit `research/grounding-<topic>.md` containing: source list (numbered, URL per source), verbatim passages per front, pass/source budget spent, and the depth preset used. (D16) (D50)
- 2.6.2 Source numbering in the grounding artifact SHALL be the numbering used by `[V#N]` tags in the script, stable within a video. (D49) (D50)

### 2.7 Script and provenance

- 2.7.1 The canonical tagged script SHALL live in `spec.md` (Research outline, then Script with tags). Per-scene `.txt` files SHALL be derived stripped copies (tags removed) used for TTS, on-screen text, and captions. (D48) (D49)
- 2.7.2 Provenance grammar (restated from HoardCore): `[V#N]` appears only immediately after a verbatim double-quoted passage of at least 24 normalized characters in body prose, and only those tags are machine-audited (verbatim + mapped + present in cited source). Quantitative or uniquely identifying claims without a passing `[V#N]` SHALL be demoted to `[E]` or removed. `[H]` marks hypothesis/framing. Normalization folds whitespace, dashes, smart quotes, and case; word identity/order is strict. (D30) (D49)
- 2.7.3 The spec SHALL close its script section with a `Source Links` block: one `[#N] <url>` line per source, last in the script section. (D49)

### 2.8 Receipts

- 2.8.1 Every stage SHALL write a JSON receipt: `{stage, ok, details, evidence[], config_sha256, resume_command}`. The `resume_command` names the exact command that resumes after this stage. (D23) (D53)
- 2.8.2 Receipts SHALL bind inputs they attest: config hash for every stage; per-scene script-file hashes for render stages; raw/narration/music file hashes for assembly; spec hash for accept. (D5) (D53)

### 2.9 Retention and invalidation

- 2.9.1 After successful encode, intermediate frames MAY be deleted; manifest, spec, receipts, and final outputs SHALL be retained. (D22)
- 2.9.2 Invalidation map: editing `pipeline.json` invalidates from capture; editing a scene script invalidates that scene from render; changing a raw/narration/music file's bytes invalidates assembly onward. The driver SHALL print affected stages when it detects such a change. (D53)

## 3. Normative Behavior

### 3.1 Research loop (HoardCore patterns, adapted)

- 3.1.1 Research SHALL run as bounded passes of DISCOVER → INGEST → RECALL → EMIT over the per-topic vault, with the memory-first gate of 2.5.2 before any live hunt. (D16) (D50)
- 3.1.2 Depth SHALL map by planned runtime: under 2 minutes → 3 passes, at least 5 distinct sources total; 2 minutes to 6 minutes inclusive → 6 passes, at least 8 sources; over 6 minutes or spec-marked deep → up to 10 passes, at least 15 sources. Each front SHALL additionally saturate at at least 2 distinct sources. (D29) (D50)
- 3.1.3 Before hunting, the agent SHALL write a research outline in `spec.md` (one front per planned segment/fact). A front is saturated when its per-front quota (3.1.2) is met or the pass budget ends. (D32) (D50)
- 3.1.4 The loop SHALL stop on answer saturation, source quota, diminishing returns, pass budget, per-pass timeout (PT-4), or Oracle interrupt, whichever comes first; research time and budget spent SHALL be recorded in the grounding artifact and reported separately from PT-1. (D43)
- 3.1.5 The implementation SHALL reuse HoardCore's patterns only (loop, presets, provenance, audit); it SHALL NOT depend on HoardCore code or CLI at runtime. (D16)

### 3.2 Script, provenance audit, and director checkpoint (added rev 3)

- 3.2.4 Director brief: `spec.md` SHALL contain a `## Director brief` section with fields audience, tone, pacing, visual style tokens, narration/music direction, and thumbnail concept before the checkpoint can pass. (D59)
- 3.2.5 After audit, `make` SHALL write the storyboard plan (`build/storyboard.md`: per scene — duration, script, visual, beats) and STOP with a director receipt (`awaiting_approval`) before any TTS or rendering. Resuming requires `--director-approved` with the presented input hash unchanged (D61); changed inputs re-present instead of rendering. (D58) (D60) (D61)

- 3.2.1 The agent SHALL draft the tagged canonical script (2.7.1) from grounding; quantitative or uniquely identifying claims SHALL carry `[V#N]` or be demoted/removed per 2.7.2. (D15) (D49)
- 3.2.2 A script audit (verbatim, mapping, in-source checks per 2.7.2) SHALL pass before any rendering of that script; failures SHALL be reworded to source wording, demoted, or removed, then re-audited. (D30)
- 3.2.3 A segment whose front cannot saturate SHALL be dropped or explicitly labeled uncertain on screen (the label wording sits in the spec's script for that scene); it SHALL NOT be asserted as fact. This is the exception to 3.1.3. (D33) (D50)
- 3.2.4 Sources SHALL be carried into the video metadata description and the outro card. (D15)

### 3.3 Rendering engine

- 3.3.1 Before building the capture engine, the Builder SHALL benchmark CDP screencast, parallel screenshot processes, and in-page canvas export (where the scene substrate supports it) on the representative scene of 3.3.2, recording per method: median ms/frame over 3 runs after a 24-frame warmup, aggregate throughput including workers, delivered-vs-expected frame count, duplicate-frame count, worker count, and machine/load data (hostname, CPU, load average). (D9) (D46)
- 3.3.2 The representative scene SHALL be a salvaged-template scene at 1280×720/24fps containing animated elements and at least three text beats. The shipped method SHALL be the fastest measured candidate satisfying frame integrity (delivered count equals expected; duplicates/drops count as failures of that method). (D46) (D51)
- 3.3.3 Scene animation SHALL be a pure function of an explicit frame-time clock (no wall-clock pacing, no infinite CSS animations); capture SHALL pin every frame in sequence, including frames served from resume cache, so resumed and uninterrupted captures match perceptually. (D21) (D51)
- 3.3.4 Capture SHALL checkpoint per scene (manifest written after each completed scene); a checkpointed scene SHALL be reusable only after its encode receipt exists. (D21) (D51)

### 3.4 Assembly, narration, music

- 3.4.1 Assembly SHALL place generated scene videos and raw media interleaved in declared order at their probed durations (full clips in v1). (D19)
- 3.4.2 Narration SHALL be placed concurrently, aligned to asset index starts on the audio track, using effective durations from 2.3.3. (D13) (D52)
- 3.4.3 When `music` is set, it SHALL be gained −18 dB relative to its own integrated loudness, ducked under narration, with 0.5s fades at scene edges (and at file start/end). (D14) (D37) (D52)
- 3.4.4 The final mix SHALL be loudness-normalized after ducking to −14 LUFS integrated (±1 LUFS tolerance) with a −1 dBTP true-peak ceiling, using a two-pass loudnorm measurement. (D36) (D52)

### 3.5 Make flow, deliverables, publish

- 3.5.1 Invocation SHALL be `cvp make <spec-dir>` (building into `<spec-dir>/build/` unless `--output-dir` is given); it SHALL run research (unless grounding already saturates), script audit, the director checkpoint (3.2.5; resume with `--director-approved`), render, encode, assemble, loudnorm, thumbnail, captions, metadata, and the container-facts check — then STOP and emit a preview pack. (D12) (D55) (D58)
- 3.5.2 Progress SHALL be printed per stage and per scene (`[render] scene 3/7 …`) to stderr, with JSON receipts (2.8.1) as the record. (D55)
- 3.5.3 Machine checks SHALL be layered: (a) script audit gate (3.2.2) before render; (b) container facts + loudness (3.4.4) at accept; (c) human preview-pack verification before publish. Perceptual frame comparison SHALL NOT gate the default flow (it exists only as resume-cache sameness, 3.3.3). (D6) (D24) (D54)
- 3.5.4 Captions SHALL be generated from stripped per-scene scripts, sentence-timed proportionally within each scene's effective duration. (D39) (D52)
- 3.5.5 The thumbnail SHALL use the frame at the first fact segment's first fully-revealed beat (default: segment start + 4s, overridable in spec) with the title overlaid. (D38) (D55)
- 3.5.6 The preview pack SHALL contain the master MP4, thumbnail, captions, and metadata, listed with their hashes in `evidence/preview-pack.json`. (D45) (D55)
- 3.5.7 Publish SHALL be `cvp publish <build-dir>`: it SHALL display the preview-pack hashes, require Oracle confirmation, verify the files still match those hashes, and copy the pack to `handoff/`. It SHALL NOT upload. (D26) (D44) (D45)

### 3.6 Feedback loop (rejection and redo)

- 3.6.1 Oracle rejection SHALL be recorded by the agent as an amendment entry in the video spec (what to change, per scene or whole video) before any re-make. (D55)
- 3.6.2 Re-make after rejection SHALL reuse checkpointed scenes whose script/config inputs are unchanged (2.9.2 invalidation map decides), recapturing only affected scenes. (D21) (D53) (D55)

## 4. Error-Handling Matrix

| Condition | Required behavior | Decision |
|---|---|---|
| Research front cannot saturate within pass budget | Segment dropped or labeled uncertain on screen (3.2.3); never asserted | (D33) |
| Script claim fails provenance audit | Reword/demote/remove, re-audit; render blocked until pass | (D30) |
| Sources conflict or are inaccessible/paywalled | Retry via alternate fetch legs; if still thin, front treated as unsaturated (3.1.3 row) | (D16) (D50) |
| TTS synthesis fails for a scene | Stage fails with JSON receipt naming the scene + resume command; no silent scene | (D23) |
| Capture method drops/duplicates frames (benchmark or make) | Method recorded failed for that run; fall back to next benchmarked method; frame-integrity violation never shipped silently | (D46) (D51) |
| Encode fails mid-video | Resume re-encodes only scenes lacking encode receipts (3.3.4) | (D51) |
| Disk full / write failure | Fail stage with JSON receipt; checkpoint state remains resumable after freeing space | (D21) (D23) |
| Raw/narration/music missing, unprobeable, or wrong stream type | Preflight fails assembly before timeline work, JSON receipt naming file + reason | (D19) (D23) |
| Invalid config (schema, unsafe path, duplicate id) | Reject before any write/execution, JSON receipt, exit 2 | (D48) (D53) |
| External tool missing (browser, ffmpeg, Concat, flite) | Preflight reports it before work starts; no partial outputs presented as success | (D23) (D54) |
| Benchmark best misses PT-2 aggregate | Halt; amend PT-1/PT-2 by recorded decision (D47), then continue | (D34) (D47) |
| Oracle rejects preview pack | No publish; record amendment (3.6.1), re-make affected scenes only (3.6.2) | (D55) |
| Director not yet approved | Make stops at checkpoint with awaiting_approval receipt; no TTS/render started | (D58) (D61) |
| Spec changed after director presentation | Re-present checkpoint (hash mismatch); never render unapproved revision | (D61) |

## 5. Architecture

- 5.1 Components: (1) research module (3.1) with per-topic vault (2.5); (2) driver exposing `cvp make` / `cvp publish` (3.5); (3) capture engine selected by benchmark (3.3); (4) assembler — Concat-based, salvaged — placing generated + raw + narration + music (3.4); (5) deliverables module (thumbnail, captions, metadata, loudnorm); (6) scene template/design system. (D9) (D12) (D54)
- 5.2 Salvage inventory (predecessor `concat-video-pipeline/` paths, copied-as-is vs rewritten): copied-as-is — `skill/templates/scene.html` design system, `skill/templates/assemble.js` hybrid+narration placement logic, `skill/templates/encode.sh` manifest-hash re-verification, spec/contract document structure; rewritten — driver CLI/receipts, capture engine, research module (new, HoardCore patterns). (D40) (D56)
- 5.3 The driver and capture engine SHALL be rewritten, not forked, except where salvaged components are copied as-is per 5.2. (D5)
- 5.4 The research module SHALL be written new in HoardCore patterns; HoardCore itself SHALL remain external and unchanged, with no runtime dependency. (D16)
- 5.5 Data flow: spec folder → grounding + audited script → scene renders → encoded clips → assembled master (+narration/music/loudnorm) → preview pack → Oracle verification → publish handoff. (D12) (D17) (D45)

## 6. Locked Decisions Log

Index only; full entries in `decisions.md`.

- Setup: concern areas/weights (D1) · new project, salvage-only (D2) · human verifies (D3) · speed/ease/spec-as-context goals (D4)
- Round 1: salvage depth (D5) · no verify verb (D6) · verify at end only (D7) · <2min target (D8) · benchmark-first (D9) · best-effort reproducibility (D10) · 720p24 default (D11) · one-command make (D12) · flite voice (D13) · user music (D14) · agent drafts script (D15) · HoardCore-pattern loop (D16) · spec-folder context (D17) · spec wins (D18) · generated-primary (D19) · web for facts only (D20) · resume checkpoint (D21) · retention (D22) · JSON error receipts (D23) · container+loudness floor (D24) · Linux/macOS (D25) · no upload (D26) · sibling home (D27)
- Round 2: MIT public (D28) · depth by runtime (D29) · provenance audit gate (D30) · vault per topic (D31) · front per segment (D32) · low-evidence handling (D33) · benchmark <100ms acceptance (D34) · format set (D35) · −14LUFS (D36) · music duck (D37) · auto thumbnail (D38) · script captions (D39) · salvage list (D40) · non-goals (D41) · name CVP (D42)
- Round 3: split speed budgets (D43) · preview-pack publish (D44) · full verification set (D45) · benchmark protocol fixed (D46) · amend-on-miss (D47) · config schema (D48) · provenance grammar (D49) · vault/saturation fixes (D50) · benchmark/PT redefinitions (D51) · narration derivation + ducking definition (D52) · receipt/invalidation schema (D53) · check layers + Concat component + error rows (D54) · make invocation/progress/rejection loop (D55) · salvage paths (D56) · AC additions (D57)
- Round 4: pre-production director checkpoint (D58) · full director brief (D59) · storyboard plan (D60) · approval hash binding (D61) · PT-2 benchmark amendment (D62)

## 7. Acceptance Criteria

- AC-1. Given a frozen per-video spec, When the Oracle runs `cvp make <spec-dir>`, Then build outputs (master, thumbnail, captions, metadata) exist under the build dir and a preview pack with hashes is emitted, with no publish performed. (D12) (D44)
- AC-2. Given a 4-minute 720p spec, When the render pipeline (capture+encode+assemble+deliverables, excluding research) is measured on the benchmark reference machine, Then wall-clock meets PT-1 or its D47-amended recorded target. (D43) (D47)
- AC-3. Given a topic with no vault history at standard depth (2–6 min), When research runs, Then the grounding artifact cites at least 8 distinct sources, each front has at least 2, and the script passes the provenance audit or its claims are demoted/removed. (D29) (D30) (D50)
- AC-4. Given a kill during rendering, When `make` is re-run unchanged, Then completed+encoded scenes are reused (receipts prove it) and first new frame starts within PT-3. (D21) (D51)
- AC-5. Given a raw asset entry, When assembly runs, Then the master contains that clip interleaved at its declared position and probed duration. (D19)
- AC-6. Given narration WAVs, When assembly runs, Then each WAV starts at its asset index start (±0.5s) on the audio track and scenes extend per 2.3.3 when WAVs overrun. (D13) (D52)
- AC-7. Given a user music file, When the master is measured (two-pass loudnorm), Then integrated loudness is −14 LUFS ±1 with true-peak ≤ −1 dBTP, and the mix receipt records the −18 dB duck gain applied. (D36) (D37) (D52)
- AC-8. Given a completed build, When the Oracle is presented the preview pack, Then publish has not run, no verify command exists in the tool, and `cvp publish` refuses if any previewed file's hash changed since the pack. (D6) (D44) (D45)
- AC-9. Given an invalid config or missing asset, When any stage runs, Then it exits 2 with a JSON receipt (stage, reason, resume_command) and writes no partial master. (D23) (D53)
- AC-10. Given the benchmark evidence bundle, When reviewed, Then it contains per-method median ms/frame, aggregate throughput, frame-integrity results, worker counts, and machine/load data, and the shipped method is the fastest integrity-passing candidate. (D9) (D46)
- AC-11. Given a build with no music file, When loudness is measured, Then narration alone still meets −14 LUFS ±1 (3.4.4 applies with or without music). (D36) (D52) (D57)
- AC-12. Given the shipped codebase, When searched for HoardCore imports or CLI calls, Then none exist (patterns-only constraint held). (D16) (D57)
- AC-13. Given a successful build, When retention is checked, Then frames are deleted and manifest, spec, and receipts remain. (D22) (D57)
- AC-14. Given a spec without director approval, When `make` runs, Then it stops after audit at the director checkpoint having written storyboard.md and started no TTS/render; with `--director-approved` and unchanged inputs it proceeds. (D58) (D60) (D61)
- AC-15. Given a spec.md whose Director brief lacks a required field, When `make` reaches the checkpoint, Then it refuses with a receipt naming the missing fields. (D59)

## 8. Performance Targets

- PT-1. Render pipeline (capture+encode+assemble+deliverables, excluding research) for a 4-minute 720p video: target ≤180s wall-clock; floor ≤300s; exceeding the floor requires a D47 amendment before continuing. (D43) (D47)
- PT-2. Aggregate capture throughput including parallelism: ≤45 ms/frame on the representative scene, with delivered frame count equal to expected (amended from ≤20ms by D62 on benchmark evidence). (D46) (D51) (D62)
- PT-3. Resume overhead: ≤60s from process start to first newly rendered frame on an unchanged re-run. (D21) (D51)
- PT-4. Research budget: per-pass timeout 120s; total passes per 3.1.2; research time reported separately in the grounding artifact and receipts. (D43)

## 9. Design Conventions

- DC-1. Default frame is 1280×720 at 24 fps unless the spec states otherwise. (D11)
- DC-2. Scene text SHALL reveal in staged timed beats aligned to script sentences. (D52)
- DC-3. The thumbnail SHALL carry the video title as overlaid text over the frame defined in 3.5.5. (D38)
- DC-4. Metadata chapters SHALL be generated from scene boundaries, titled from segment titles in the research outline. (D50) (D57)
- DC-5. Sources SHALL appear in the metadata description and on the outro card. (D20)
- DC-6. Visual style belongs to the per-video spec; the tool imposes no house palette or genre. (D18)
- DC-7. `make` progress SHALL be shown per stage and per scene (3.5.2); silent long runs are defects. (D55)
- DC-8. The director brief (2.1.1) SHALL be presented verbatim at the checkpoint; Oracle edits it in `spec.md`, never in chat-only instructions. (D59)

## 10. Open Questions

- None. No open questions remain at draft.
