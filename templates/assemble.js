// Reproducible Concat MCP driver. Speaks JSON-RPC over stdio to `concat --mcp headless`.
// Usage via vdriver: node assemble.js with CVP_BUILD_ROOT + CVP_OUTPUT set.
// The Concat project is a SIBLING of the build root (see pipeline-contract.md).
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const readline = require("readline");

const BUILD = path.resolve(process.env.CVP_BUILD_ROOT || __dirname);
const WORKSPACE = path.dirname(BUILD);
const CFG = JSON.parse(fs.readFileSync(path.join(BUILD, "pipeline.json"), "utf8"));
function framesFor(seconds, fps) { return Math.floor(Number(seconds) * Number(fps) + 0.5); }
function parseAsset(a, defSeconds) {
  if (a && typeof a === "object") return { id: String(a.id), seconds: a.seconds !== undefined ? Number(a.seconds) : Number(defSeconds) };
  const s = String(a); const i = s.lastIndexOf(":");
  if (i > 0) { const sec = Number(s.slice(i + 1)); if (Number.isNaN(sec)) throw new Error(`invalid asset entry (bad seconds): ${a}`);
    return { id: s.slice(0, i).trim(), seconds: sec }; }
  return { id: s.trim(), seconds: Number(defSeconds) };
}
const DEFAULT_SECONDS = CFG.seconds !== undefined ? CFG.seconds : 5;
// Project containment: the sibling project dir must be a DIRECT child of the
// workspace. A config-derived name can never delete ROOT/WORKSPACE/elsewhere.
function resolveProject() {
  const raw = CFG.project || (path.basename(CFG.output || "video", ".mp4") + "-project");
  const resolved = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(WORKSPACE, raw);
  if (path.dirname(resolved) !== WORKSPACE || resolved === WORKSPACE || resolved === BUILD)
    throw new Error(`refusing unsafe Concat project path: ${raw} (must be a direct child of ${WORKSPACE})`);
  if (path.basename(resolved) !== path.basename(raw) && !path.isAbsolute(raw))
    throw new Error(`refusing unsafe Concat project name: ${raw}`);
  return resolved;
}
const PROJECT = resolveProject();
const PROJECT_NAME = path.basename(PROJECT);
// vdriver sets CVP_OUTPUT to the workspace-root master path; fallback derives
// the same sibling semantics for manual runs.
const OUTPUT = process.env.CVP_OUTPUT || path.join(WORKSPACE, path.basename(CFG.output || "video.mp4"));

let nextId = 1;
const pending = new Map();
const child = spawn("concat", ["--mcp", "headless"], { stdio: ["pipe", "pipe", "inherit"], cwd: WORKSPACE });
function failAll(err) {
  for (const [id, p] of pending) { clearTimeout(p.timer); p.reject(err); }
  pending.clear();
}
child.on("error", failAll);
child.on("exit", (code) => failAll(new Error(`concat exited (${code})`)));
const rl = readline.createInterface({ input: child.stdout });
rl.on("line", line => {
  let msg; try { msg = JSON.parse(line); } catch (e) { return; }
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject, timer } = pending.get(msg.id); pending.delete(msg.id); clearTimeout(timer);
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
  }
});
function call(method, params, timeoutMs = 300000) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`concat call timed out: ${method}`)); }, timeoutMs);
    pending.set(id, { resolve, reject, timer });
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
  });
}
async function tool(name, args) {
  const r = await call("tools/call", { name, arguments: args }, name === "export_wait" ? 660000 : 300000);
  if (r.isError) throw new Error(`${name}: ${JSON.stringify(r.content)}`);
  const text = r.content && r.content[0] && r.content[0].text;
  try { return JSON.parse(text); } catch (e) { return text; }
}

(async () => {
  await call("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "cvp", version: "0.4.2" } });
  try { child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized", params: {} }) + "\n"); } catch (e) {}
  // Only ever delete a previous assemble-created project (concat.json marker);
  // refuse to touch an unrelated directory that happens to share the name.
  if (fs.existsSync(PROJECT)) {
    if (!fs.existsSync(path.join(PROJECT, "concat.json")))
      throw new Error(`refusing to delete ${PROJECT}: no concat.json marker (not an assemble-created project)`);
    fs.rmSync(PROJECT, { recursive: true, force: true });
  }
  console.log("creating project");
  await tool("project_create", { location: WORKSPACE, name: PROJECT_NAME,
    video: { width: CFG.width, height: CFG.height, rateNum: CFG.fps, rateDen: 1 } });
  // Hybrid assets: generated scenes (videos/<id>.mp4) interleaved with raw
  // media files ({file, source:"raw"}) in declared order. Raw clips are placed
  // at their full probed duration in v1 (trim afterwards with clip-trim).
  const assets = (CFG.assets || []).map(a => {
    if (a && typeof a === "object" && a.source !== "generated" && (a.source === "raw" || a.file !== undefined))
      return { kind: "raw", file: String(a.file) };
    const g = parseAsset(a, DEFAULT_SECONDS);
    return { kind: "generated", id: g.id, seconds: g.seconds };
  });
  const ids = [];
  const durations = [];
  for (const a of assets) {
    if (a.kind === "raw") {
      const filePath = path.isAbsolute(a.file) ? a.file : path.join(BUILD, a.file);
      const probe = await tool("media_probe", { path: filePath });
      const dur = probe && typeof probe.duration === "number" ? probe.duration
                : probe && probe.format ? Number(probe.format.duration) : NaN;
      if (!Number.isFinite(dur) || dur <= 0)
        throw new Error(`raw asset has no probed duration (hybrid v1 supports raw video/audio files, not stills): ${a.file}`);
      durations.push(framesFor(dur, CFG.fps) / CFG.fps); // quantized like generated clips
      const m = await tool("media_import", { file: filePath, path: PROJECT });
      ids.push(m.createdId);
    } else {
      durations.push(framesFor(a.seconds, CFG.fps) / CFG.fps);
      const m = await tool("media_import", { file: path.join(BUILD, "videos", a.id + ".mp4"), path: PROJECT });
      ids.push(m.createdId);
    }
  }
  // Transitions are OPT-IN via pipeline.json "transitions": ["concat.fade-black", ...]
  // (one per clip; null/absent = none). Style belongs to the spec, not the driver.
  const transitions = Array.isArray(CFG.transitions) ? CFG.transitions : [];
  let t = 0;
  const starts = [];
  for (let i = 0; i < ids.length; i++) {
    starts.push(t);
    const c = await tool("clip_add", { mediaId: ids[i], path: PROJECT, start: t, trackId: "T1" });
    t += durations[i];
    if (transitions[i]) await tool("clip_update", { clipId: c.createdId, path: PROJECT,
      patch: { transitionIn: { id: transitions[i], duration: 0.5 } } });
  }
  // Concurrent narration: CFG.narration[i] aligns to asset i's start on the
  // audio track T2 (does not advance the video timeline).
  const narration = Array.isArray(CFG.narration) ? CFG.narration : [];
  for (let i = 0; i < narration.length; i++) {
    if (!narration[i]) continue; // silent asset (no WAV for this index)
    if (i >= starts.length) throw new Error(`narration[${i}] has no matching asset (only ${starts.length} assets)`);
    const f = narration[i];
    const filePath = path.isAbsolute(f) ? f : path.join(BUILD, f);
    const m = await tool("media_import", { file: filePath, path: PROJECT });
    await tool("clip_add", { mediaId: m.createdId, path: PROJECT, start: starts[i], trackId: "T2" });
  }
  await tool("project_save", { path: PROJECT });
  console.log("starting export");
  const e = await tool("export_start", { path: PROJECT, output: OUTPUT, crf: 18, preset: "medium", codec: "h264" });
  const status = await tool("export_wait", { job: e.job, timeoutSeconds: 600 });
  if (!status || status.state !== "done") throw new Error("export failed: " + JSON.stringify(status));
  console.log(`export done: ${OUTPUT} (${status.frame}/${status.total} frames)`);
  child.stdin.end();
})().catch(e => { console.error(e); child.stdin.end(); process.exit(1); });
