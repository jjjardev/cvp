# CVP, Agent Rules (The Artifact Method)

The specification file `spec/spec.md` (FROZEN revision 2) is the source of truth. Read it before any
implementation work. If reality contradicts it, stop and ask, spec amendments
are deliberate and attributed, never silent.

## Non-negotiables

- **Analyzer loop.** Run the Analyze command below after every few files. Zero issues
  before continuing. Report analyzer output verbatim, never summarized away.
- **Tests before push.** Run the Test command below fully green before any push. Never
  push a red tree.
- **Never push without being asked.** Commit locally at stage completion;
  pushing, tagging, and releasing are human gates.
- **Never commit secrets.** No signing material, keys, tokens, or config with credentials.
  Verify with a secret/ignore audit before push.
- **Fix, don't feature-add.** During defect rounds, change only what the defect
  requires. Scope changes go back to the spec and the human.
- **Claims need receipts.** Every "done" or "fixed" carries evidence: command
  output, test results, screenshots, checksums. A claim about a produced video
  needs ffprobe output plus the stage receipts in `evidence/`.
- **No machine render-verification.** The Oracle verifies videos by watching preview packs (spec D3/D6). Perceptual compare exists only as resume-cache sameness (§3.3.3), never as a gate.

## Commands

- Analyze: `python3 -m py_compile cvp.py research.py && node --check templates/capture.js && node --check templates/assemble.js`
- Test: `python3 -m unittest discover -s tests`
- Build: `python3 cvp.py selftest && python3 cvp.py make examples/tiny` (smoke build; outputs under examples/tiny/build/)
- Run/lint/format: `python3 cvp.py --help` · `python3 cvp.py benchmark` · `python3 cvp.py publish <build-dir>`

## Workflow expectations

- Follow the stage order: correctness before design, design before deploy,
  deploy before device test, device test before release.
- Topology: parallel read-only subagents for audits; single context for
  sequential, stateful, or irreversible work (deployments, releases, secrets).
- Freeze the contract before Stage 2 and before release. Never build from a
  DRAFT spec or with OPEN questions outstanding unless the Oracle has recorded
  an explicit waiver. If reality contradicts a frozen spec, record a deliberate
  amendment decision; never change it silently.
- Stage 0/1 artifacts live at `spec/spec.md`, `spec/decisions.md`, and
  `spec/open-questions.md`. The decision log is append-only; never rewrite it.
- Keep prompts as pointers. Context belongs in files: this spec, this AGENTS.md,
  committed docs, not in chat.
- Prefer small, honest commits with conventional messages.

## This project (CVP)

- One build root per video = the spec folder passed to `cvp make`; outputs in `<spec-dir>/build/`, receipts in `<spec-dir>/build/evidence/`.
- Capture is benchmark-selected (spec §3.3); never hardcode a method without a benchmark receipt.
- Research patterns come from HoardCore (patterns only — no code/CLI dependency, spec D16).
- Keep prompts as pointers; the per-video spec folder is the agent's complete context (D17).

## Open loops

Maintain a short honest list in the README or release notes: what was not
tested, not metered, or not secured yet. Do not silently drop known gaps.
