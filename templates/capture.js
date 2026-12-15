// Deterministic frame capture.
// Every animation is pinned to an explicit virtual time = frameIndex / fps.
// No wall-clock pacing, no busy-wait, no rAF dependence for content.
const puppeteer = require("puppeteer-core");
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const ROOT = process.env.CVP_BUILD_ROOT ? path.resolve(process.env.CVP_BUILD_ROOT) : __dirname;
const CFG = JSON.parse(fs.readFileSync(path.join(ROOT, "pipeline.json"), "utf8"));
const HTML = path.join(ROOT, "html");
const VERIFY_ROOT = process.env.CVP_FRAME_ROOT;
const FRAMES = VERIFY_ROOT ? path.join(VERIFY_ROOT, "frames") : path.join(ROOT, "frames");
const MANIFEST = VERIFY_ROOT ? path.join(VERIFY_ROOT, "manifest.json") : path.join(ROOT, "manifest.json");
const FORCE = process.env.CVP_FORCE_RECAPTURE === "1";
const MODE = process.env.CVP_CAPTURE_MODE || "screenshot"; // screenshot | screencast
const ONLY = process.env.CVP_ONLY_SCENE || "";
// Single half-up rounding formula, shared with vdriver.py and encode.sh.
function framesFor(seconds, fps) { return Math.floor(Number(seconds) * Number(fps) + 0.5); }
// Shared asset parser: "id" | "id:seconds" | {id, seconds} -> {id, seconds}
function parseAsset(a, defSeconds) {
  if (a && typeof a === "object") return { id: String(a.id), seconds: a.seconds !== undefined ? Number(a.seconds) : Number(defSeconds) };
  const s = String(a);
  const i = s.lastIndexOf(":");
  if (i > 0) {
    const sec = Number(s.slice(i + 1));
    if (Number.isNaN(sec)) throw new Error(`invalid asset entry (bad seconds): ${a}`);
    return { id: s.slice(0, i).trim(), seconds: sec };
  }
  return { id: s.trim(), seconds: Number(defSeconds) };
}
const DEFAULT_SECONDS = CFG.seconds !== undefined ? CFG.seconds : 5;
function assetKind(a) { if (!a || typeof a !== "object") return "generated"; if (a.source === "raw") return "raw"; if (a.source === "generated") return "generated"; return a.file !== undefined ? "raw" : "generated"; }
const GEN_ASSETS = (CFG.assets || []).filter(a => assetKind(a) === "generated").map(a => parseAsset(a, DEFAULT_SECONDS));
function sceneTotal(name) {
  const a = GEN_ASSETS.find(x => x.id === name);
  return a ? framesFor(a.seconds, CFG.fps) : framesFor(DEFAULT_SECONDS, CFG.fps);
}

function sha(buf) { return crypto.createHash("sha256").update(buf).digest("hex"); }
function inputFingerprint(name) {
  const h = crypto.createHash("sha256");
  try { h.update(fs.readFileSync(path.join(HTML, name + ".html"))); } catch (e) { h.update("MISSING"); }
  h.update(JSON.stringify({width: CFG.width, height: CFG.height, fps: CFG.fps, accent: CFG.accent || null, mode: MODE}));
  return h.digest("hex");
}
function chromePath() {
  if (process.env.CHROME_PATH) return process.env.CHROME_PATH;
  for (const c of ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
                   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]) {
    if (fs.existsSync(c)) return c;
  }
  throw new Error("Chrome not found. Set CHROME_PATH.");
}
function readManifest() {
  return fs.existsSync(MANIFEST) ? JSON.parse(fs.readFileSync(MANIFEST, "utf8")) : {};
}
let CURRENT_SCENE = "";
function writeManifest(m) {
  // Per-scene workers (CVP_ONLY_SCENE) write manifest-<scene>.json so parallel
  // processes never race on the merged manifest; the driver merges them.
  const outPath = ONLY ? path.join(ROOT, `manifest-${CURRENT_SCENE}.json`) : MANIFEST;
  const payload = ONLY ? { [CURRENT_SCENE]: m[CURRENT_SCENE] } : m;
  const tmp = outPath + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(payload, null, 2));
  fs.renameSync(tmp, outPath);
}

// Pin every Web Animation (incl. subtree) and the JS clock to an exact virtual time.
async function pinTime(page, seconds) {
  await page.evaluate((t) => {
    window.__frameTime = t;
    if (window.__cvpSeedRandom) window.__cvpSeedRandom(t);
    if (window.__renderCounters) window.__renderCounters();
    if (window.__renderFrame) window.__renderFrame();
    if (window.__cvpDrainRaf) window.__cvpDrainRaf(t * 1000);
    document.getAnimations({ subtree: true }).forEach(a => {
      try { a.pause(); a.currentTime = t * 1000; } catch (e) { /* non-seekable animation */ }
    });
  }, seconds);
}

// Install virtual-clock overrides before any page script runs: performance.now,
// Date.now and requestAnimationFrame become pure functions of __frameTime, and
// Math.random becomes a seeded LCG reseeded per frame.
async function installVirtualClock(page) {
  await page.evaluateOnNewDocument(() => {
    let seed = 1;
    window.__cvpSeedRandom = (t) => { seed = (Math.floor(t * 1000) + 1) >>> 0; };
    Math.random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
    const now = () => (window.__frameTime || 0) * 1000;
    try { performance.now = now; } catch (e) {}
    try { Date.now = now; } catch (e) {}
    const rafQueue = [];
    window.__cvpDrainRaf = (tms) => { while (rafQueue.length) { const cb = rafQueue.shift(); try { cb(tms); } catch (e) {} } };
    window.requestAnimationFrame = (cb) => { rafQueue.push(cb); return rafQueue.length; };
    window.cancelAnimationFrame = (id) => { rafQueue.splice(0, id); };
  });
}

async function captureScreencastAsset(browser, name, manifest) {
  const dir = path.join(FRAMES, name);
  fs.mkdirSync(dir, { recursive: true });
  const total = sceneTotal(name);
  manifest[name] = manifest[name] || { frameCount: total, frames: {} };
  const page = await browser.newPage();
  await installVirtualClock(page);
  await page.goto("file://" + path.join(HTML, name + ".html"), { waitUntil: "load" });
  if (CFG.accent && /^#[0-9a-fA-F]{3,8}$/.test(String(CFG.accent)))
    await page.addStyleTag({ content: `:root{--accent:${CFG.accent};}` });
  await page.evaluate(() => document.fonts.ready);
  await pinTime(page, 0);
  const client = await page.createCDPSession();
  const waiters = [];
  const early = [];
  client.on("Page.screencastFrame", (e) => {
    client.send("Page.screencastFrameAck", { frameId: e.metadata.frameId }).catch(() => {});
    const buf = Buffer.from(e.data, "base64");
    if (waiters.length) waiters.shift()(buf); else early.push(buf);
  });
  await client.send("Page.startScreencast", { format: "jpeg", quality: 92, everyNthFrame: 1, maxWidth: CFG.width, maxHeight: CFG.height });
  const hashes = {};
  for (let i = 0; i < total; i++) {
    const file = `f${String(i).padStart(4, "0")}.jpg`;
    const out = path.join(dir, file);
    const expected = manifest[name].frames[file];
    let buf = null;
    if (!FORCE && manifest[name].input_sha === inputFingerprint(name) && expected && fs.existsSync(out)) {
      const cached = fs.readFileSync(out);
      if (sha(cached) === expected) buf = cached;
    }
    if (buf) { await pinTime(page, i / CFG.fps); }
    else {
      // drain any stale frames queued before this pin
      early.length = 0;
      await pinTime(page, i / CFG.fps);
      buf = await Promise.race([
        new Promise((res) => { if (early.length) res(early.shift()); else waiters.push(res); }),
        new Promise((_, rej) => setTimeout(() => rej(new Error("screencast frame timeout at i=" + i)), 5000)),
      ]);
      const tmp = out + ".tmp";
      fs.writeFileSync(tmp, buf);
      fs.renameSync(tmp, out);
    }
    hashes[file] = sha(buf);
  }
  try { await client.send("Page.stopScreencast"); } catch (e) {}
  for (const f of fs.readdirSync(dir)) {
    if (f.startsWith("f") && (f.endsWith(".png") || f.endsWith(".jpg")) && !(f in hashes)) fs.unlinkSync(path.join(dir, f));
  }
  manifest[name].frames = hashes;
  manifest[name].frameCount = total;
  manifest[name].input_sha = inputFingerprint(name);
  await page.close();
  console.log(`${name}: ${total} screencast frames`);
}

async function captureAsset(browser, name, manifest) {
  if (MODE === "screencast") return captureScreencastAsset(browser, name, manifest);
  const dir = path.join(FRAMES, name);
  fs.mkdirSync(dir, { recursive: true });
  const total = sceneTotal(name);
  manifest[name] = manifest[name] || { frameCount: total, frames: {} };
  const page = await browser.newPage();
  await installVirtualClock(page);
  await page.goto("file://" + path.join(HTML, name + ".html"), { waitUntil: "load" });
  // Inject design tokens from the single config (hex-validated; never raw CSS).
  if (CFG.accent && /^#[0-9a-fA-F]{3,8}$/.test(String(CFG.accent)))
    await page.addStyleTag({ content: `:root{--accent:${CFG.accent};}` });
  await page.evaluate(() => document.fonts.ready);
  // Warm-up: pin frame 0 once before capture so delayed animations settle into
  // a deterministic paused state (otherwise the first frame differs per load).
  await pinTime(page, 0);
  const hashes = {};
  for (let i = 0; i < total; i++) {
    const file = `f${String(i).padStart(4, "0")}.png`;
    const out = path.join(dir, file);
    const expected = manifest[name].frames[file];
    let buf = null;
    const fpOK = manifest[name].input_sha === inputFingerprint(name);
    if (!FORCE && fpOK && expected && fs.existsSync(out)) {
      const cached = fs.readFileSync(out);
      if (sha(cached) === expected) buf = cached; // valid cache: skip screenshot
    }
    if (buf) await pinTime(page, i / CFG.fps); // still pin: resumed runs must match verify's pin-every-frame raster history
    if (!buf) {
      for (let attempt = 0; attempt < 3; attempt++) {
        await pinTime(page, i / CFG.fps); // re-pin before EVERY attempt (never capture unpinned)
        try { buf = await page.screenshot({ type: "png", captureBeyondViewport: false,
          ...(process.env.CVP_RGBA === "1" ? { omitBackground: true } : {}) }); break; }
        catch (e) { if (attempt === 2) throw e; await new Promise(r => setTimeout(r, 80)); }
      }
      const tmp = out + ".tmp";
      fs.writeFileSync(tmp, buf);
      fs.renameSync(tmp, out); // atomic write
    }
    hashes[file] = sha(buf);
  }
  // Prune stale frames from longer previous captures (encode counts files on disk).
  for (const f of fs.readdirSync(dir)) {
    if (f.startsWith("f") && f.endsWith(".png") && !(f in hashes)) fs.unlinkSync(path.join(dir, f));
  }
  manifest[name].frames = hashes;
  manifest[name].frameCount = total;
  await page.close();
  console.log(`${name}: ${total} frames verified`);
}

(async () => {
  fs.mkdirSync(FRAMES, { recursive: true });
  const manifest = readManifest();
  const browser = await puppeteer.launch({
    executablePath: chromePath(), headless: true,
    args: ["--no-sandbox", "--hide-scrollbars", "--force-device-scale-factor=1", "--disable-dev-shm-usage",
           "--force-color-profile=srgb"],
    defaultViewport: { width: CFG.width, height: CFG.height, deviceScaleFactor: 1 },
  });
  try {
    // Sequential capture (parallel pages stall headless screenshots);
    // checkpoint the manifest after EACH scene so an interrupted run resumes.
    const todo = ONLY ? GEN_ASSETS.filter(a => a.id === ONLY) : GEN_ASSETS;
    for (const a of todo) {
      CURRENT_SCENE = a.id;
      await captureAsset(browser, a.id, manifest);
      writeManifest(manifest);
    }
  } finally { await browser.close(); }
  writeManifest(manifest);
  console.log(`Done. ${GEN_ASSETS.length} generated assets at ${CFG.fps}fps.`);
})().catch(e => { console.error(e); process.exit(1); });
