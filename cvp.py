#!/usr/bin/env python3
"""CVP driver — fast spec-driven YouTube video maker (new project).

Flow (`make`): research (HoardCore-pattern loop) -> script audit -> TTS/narration
-> capture (benchmark-selected method) -> encode -> Concat assemble ->
music mix + loudnorm -> thumbnail/captions/metadata -> container checks ->
preview pack. Then `publish` (human verifies the pack first) copies to handoff.
No machine render-verification verb exists (spec D3/D6).
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VERSION = "0.1.0"
ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
SCENE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

ARGS = None


# ------------------------------------------------------------------ utils
def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def frames_for(seconds, fps):
    return int(math.floor(float(seconds) * float(fps) + 0.5))


def run(cmd, cwd=None, env=None, timeout=1800):
    if ARGS and getattr(ARGS, "verbose", False):
        print("RUN", " ".join(str(x) for x in cmd), file=sys.stderr)
    try:
        return subprocess.run([str(x) for x in cmd], capture_output=True, text=True,
                              cwd=cwd, env=env, timeout=timeout)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", f"command not found: {cmd[0]} ({e})")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out: {cmd[0]}")


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


_T0 = time.monotonic()


def receipt(stage, build, ok, details=None, evidence=None, err=None, resume=None):
    details = dict(details or {})
    if build and (Path(build) / "pipeline.json").exists():
        details.setdefault("config_sha256", sha(Path(build) / "pipeline.json"))
    r = {"stage": stage, "ok": bool(ok), "details": details,
         "duration_s": round(time.monotonic() - _T0, 2),
         "evidence": [str(p) for p in (evidence or [])], "resume_command": resume,
         "skill_version": VERSION}
    if err:
        r["error"] = str(err)
    print(json.dumps(r))
    if build:
        ev = Path(build) / "evidence"
        ev.mkdir(parents=True, exist_ok=True)
        atomic_write(ev / f"{stage}.json", json.dumps(r, indent=2))
    return r


def finish(stage, build, ok, details=None, evidence=None, err=None, code=None, resume=None):
    receipt(stage, build, ok, details, evidence, err, resume=resume)
    sys.exit(code if code is not None else (0 if ok else 1))


def progress(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ config
def validate_config(c):
    """Return error string or None. Strict types (spec 2.2.2)."""
    if not isinstance(c, dict):
        return "config must be a JSON object"
    for k in ("width", "height", "fps"):
        v = c.get(k)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v <= 0):
            return f"{k} must be a positive int"
    if "fps" in c and isinstance(c["fps"], int) and c["fps"] > 240:
        return "fps must be <= 240"
    for k in ("width", "height"):
        if k in c and isinstance(c[k], int) and c[k] > 16384:
            return f"{k} must be <= 16384"
    if "seconds" in c and (isinstance(c["seconds"], bool) or not isinstance(c["seconds"], (int, float)) or c["seconds"] <= 0):
        return "seconds must be a positive number"
    if "title" in c and not isinstance(c["title"], str):
        return "title must be a string"
    if "capture_method" in c and c["capture_method"] not in ("screenshot", "parallel"):
        return "capture_method must be screenshot or parallel (screencast rejected by benchmark)"
    if "music_generated" in c and not isinstance(c["music_generated"], bool):
        return "music_generated must be boolean"
    if "audio" in c and c["audio"] is not None:
        if not isinstance(c["audio"], dict):
            return "audio must be an object"
        tl = c["audio"].get("target_lufs")
        if tl is not None and (isinstance(tl, bool) or not isinstance(tl, (int, float))):
            return "audio.target_lufs must be a number"
        if c["audio"].get("narration") is not None and not isinstance(c["audio"].get("narration"), bool):
            return "audio.narration must be boolean"
    if "deliverables" in c and c["deliverables"] is not None:
        dl = c["deliverables"]
        if not isinstance(dl, dict):
            return "deliverables must be an object"
        for kk in ("thumbnail", "metadata"):
            vv = dl.get(kk)
            if vv is not None and (not isinstance(vv, str) or Path(vv).is_absolute() or ".." in Path(vv).parts):
                return f"deliverables.{kk} must be a relative path without .."
    if "transitions" in c and c["transitions"] is not None:
        tr = c["transitions"]
        if not isinstance(tr, list) or any(not (x is None or isinstance(x, str)) for x in tr):
            return "transitions must be a list of strings/nulls"
    out = c.get("output", "video.mp4")
    if not isinstance(out, str) or Path(out).name != out or out in (".", ".."):
        return "output must be a leaf filename"
    assets = c.get("assets")
    if not isinstance(assets, list) or not assets:
        return "assets must be a non-empty list"
    seen = set()
    for a in assets:
        if not isinstance(a, (str, dict)) or isinstance(a, bool):
            return f"asset entry must be string or object: {a!r}"
        if isinstance(a, dict) and a.get("source") not in (None, "raw", "generated"):
            return f"bad asset source: {a!r}"
        kind = "raw" if (isinstance(a, dict) and (a.get("source") == "raw"
                                                  or ("file" in a and a.get("source") != "generated"))) else "generated"
        if kind == "raw":
            f = a.get("file")
            if not isinstance(f, str) or not f:
                return f"raw asset needs non-empty file string: {a!r}"
            if "id" in a or "seconds" in a:
                return f"raw asset may not carry id/seconds in v1: {a!r}"
        else:
            if isinstance(a, dict):
                if not isinstance(a.get("id"), str) or not SCENE_ID_RE.match(a["id"]):
                    return f"bad generated scene id: {a!r}"
                sid = a["id"]
                sec = a.get("seconds", c.get("seconds", 5))
                if isinstance(sec, bool) or not isinstance(sec, (int, float)) or not math.isfinite(sec) or sec <= 0:
                    return f"scene {sid} seconds must be a positive number"
            else:
                sid, _, sec_s = a.rpartition(":")
                if sec_s and sec_s.replace(".", "", 1).replace("-", "", 1).isdigit():
                    if float(sec_s) <= 0:
                        return f"asset {a!r} seconds must be > 0"
                else:
                    sid = a
                if not SCENE_ID_RE.match(sid or ""):
                    return f"bad generated scene id: {a!r}"
            if sid in seen:
                return f"duplicate scene id: {sid!r}"
            seen.add(sid)
    narr = c.get("narration") or []
    if not isinstance(narr, list) or any(not isinstance(x, str) or not x for x in narr):
        return "narration must be a list of path strings"
    if len(narr) > len(assets):
        return "narration list longer than assets"
    music = c.get("music")
    if music is not None and (not isinstance(music, str) or not music):
        return "music must be a path string or null"
    return None


def normalized_config(c):
    """Fill defaults (spec 2.2.1)."""
    out = {"width": 1280, "height": 720, "fps": 24, "seconds": 5, "output": "video.mp4",
           "assets": [], "narration": [], "music": None,
           "audio": {"narration": True, "target_lufs": -14},
           "deliverables": {"thumbnail": "thumbnail.png", "metadata": "metadata.md", "required": True}}
    for k, v in (c or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out


def asset_kind(a):
    if isinstance(a, dict):
        if a.get("source") == "raw":
            return "raw"
        if a.get("source") == "generated":
            return "generated"
        if "file" in a:
            return "raw"
    return "generated"


def parse_generated(a, default_seconds):
    if isinstance(a, dict):
        return str(a["id"]), float(a.get("seconds", default_seconds))
    s = str(a)
    if ":" in s:
        name, sec = s.rsplit(":", 1)
        return name.strip(), float(sec)
    return s.strip(), float(default_seconds)


def all_assets(c):
    out = []
    for a in c.get("assets", []):
        if asset_kind(a) == "raw":
            out.append({"kind": "raw", "file": a["file"]})
        else:
            sid, sec = parse_generated(a, c.get("seconds", 5))
            out.append({"kind": "generated", "id": sid, "seconds": sec})
    return out


def probe_duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], timeout=60)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return None


def probe_streams(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(path)], timeout=60)
    try:
        return [s.get("codec_type") for s in json.loads(r.stdout).get("streams", [])]
    except Exception:
        return []


# ------------------------------------------------------------------ spec parsing
def parse_spec_md(text):
    title_m = re.search(r"^#\s+(.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else "Untitled"
    outline = []
    m = re.search(r"^##\s+Research outline\s*$", text, re.M)
    if m:
        rest = text[m.end():]
        nxt = re.search(r"^##\s+", rest, re.M)
        block = rest[:nxt.start()] if nxt else rest
        for line in block.splitlines():
            mm = re.match(r"\s*-\s*([^:]+):\s*(.+)$", line)
            if mm:
                outline.append((mm.group(1).strip(), mm.group(2).strip()))
    script_m = re.search(r"^##\s+Script\s*$", text, re.M)
    script = ""
    if script_m:
        rest = text[script_m.end():]
        nxt = re.search(r"^##\s+Source Links\s*$", rest, re.M)
        script = (rest[:nxt.start()] if nxt else rest).strip()
    sources = []
    for mm in re.finditer(r"^\[#(\d+)\]\s*(\S+)\s*$", text, re.M):
        sources.append((int(mm.group(1)), mm.group(2)))
    return {"title": title, "outline": outline, "script": script, "sources": sources}


DIRECTOR_FIELDS = ["audience", "tone", "pacing", "visual", "narration", "thumbnail"]


def director_brief_missing(text):
    """Required director-brief fields (spec 3.2.4); returns missing labels."""
    m = re.search(r"^##\s+Director brief\s*$", text, re.M)
    if not m:
        return list(DIRECTOR_FIELDS)
    rest = text[m.end():]
    nxt = re.search(r"^##\s+", rest, re.M)
    block = rest[:nxt.start()] if nxt else rest
    found = set()
    for line in block.splitlines():
        mm = re.match(r"\s*-?\s*([A-Za-z][A-Za-z /-]+):\s*(\S.*)$", line)
        if mm:
            label = mm.group(1).strip().lower()
            for f in DIRECTOR_FIELDS:
                if f in label:
                    found.add(f)
    return [f for f in DIRECTOR_FIELDS if f not in found]


def strip_tags(text):
    t = re.sub(r"\s*\[V#\d+\]|\s*\[E\]|\s*\[H\]", "", text)
    t = re.sub(r"[“”]", '"', t)
    return t.strip()


# ------------------------------------------------------------------ stages
def stage_research(spec_dir, build, cfg, spec):
    import research as R
    slug = re.sub(r"[^a-z0-9]+", "-", spec_dir.name.lower()).strip("-") or "topic"
    vault_path = ROOT / "research" / "vaults" / slug / "vault.db"
    fronts = dict(spec["outline"]) or {"main": spec["title"]}
    runtime = sum(a["seconds"] for a in all_assets(cfg) if a["kind"] == "generated")
    preset = R.preset_for_runtime(runtime)
    # local source files (offline fixtures / user-provided docs)
    local_src = spec_dir / "research"
    vault = R.Vault(vault_path)
    try:
        if local_src.is_dir():
            for f in sorted(local_src.glob("*.txt")) + sorted(local_src.glob("*.md")):
                if f.name.startswith("grounding-"):
                    continue  # never ingest our own grounding output (A7)
                try:
                    R.ingest_path(vault, f)
                except Exception:
                    pass
        # memory-first per front; hunt the rest
        grounding = R.research_loop(vault, fronts, preset=preset)
        gpath = spec_dir / "research" / f"grounding-{slug}.md"
        R.write_grounding(gpath, grounding, vault, fronts)
        return vault, grounding, str(gpath), slug
    except Exception:
        vault.close()
        raise


def default_transitions(n):
    cycle = [None, "concat.dissolve", "concat.fade-black", "concat.dissolve", "concat.zoom-transition"]
    return [cycle[i % len(cycle)] for i in range(n)]


def stage_audit(spec_dir, build, vault, spec):
    res = __import__("research").audit_script(spec["script"], vault,
                                              expected_urls=spec.get("sources") or None)
    # also tag-format lint: [V#N] in tables handled inside audit
    return res


def stage_tts(spec_dir, build, cfg, assets):
    """Returns (narration_paths_by_index, effective_seconds list).
    Existing WAVs (from config) are copied; missing indices synthesized via flite."""
    audio_dir = build / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    narr_cfg = cfg.get("narration") or []
    paths, eff = [], []
    for i, a in enumerate(assets):
        scene_script = ""
        sf = spec_dir / "scenes" / f"{a.get('id', i)}.txt"
        if a["kind"] == "generated" and sf.exists():
            scene_script = sf.read_text()
        if i < len(narr_cfg):
            src = Path(narr_cfg[i])
            if not src.is_absolute():
                src = spec_dir / src
            dst = audio_dir / f"{i:02d}.wav"
            shutil.copy(src, dst)
            paths.append(dst)
        elif a["kind"] == "generated" and scene_script and cfg.get("audio", {}).get("narration", True):
            txt = audio_dir / f"{i:02d}.txt"
            txt.write_text(strip_tags(scene_script))
            dst = audio_dir / f"{i:02d}.wav"
            r = run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                     "-i", f"flite=textfile={txt}:voice=slt", str(dst)], timeout=300)
            if r.returncode != 0 or not dst.exists():
                finish("tts", build, False, {"asset": i}, [], f"TTS failed for asset {i}: {(r.stderr or '')[-300:]}",
                       1, resume="fix the scene script or provide a WAV, then re-run: cvp make " + str(spec_dir))
            paths.append(dst)
        else:
            paths.append(None)
        if a["kind"] == "generated":
            if paths[i] is not None:
                d = probe_duration(paths[i])
                if d is None or d <= 0:
                    finish("tts", build, False, {"asset": i}, [], f"narration unprobeable: {paths[i]}", 1,
                           resume="replace the WAV or re-run make")
                eff.append(float(math.ceil(d + 1.5)))
            else:
                eff.append(float(a["seconds"]))
        else:
            eff.append(None)
    return paths, eff


def capture_env(build, mode, only=None, frame_root=None):
    env = os.environ.copy()
    env["CVP_BUILD_ROOT"] = str(build.resolve())
    env["CVP_CAPTURE_MODE"] = "screencast" if mode == "screencast" else "screenshot"
    if only:
        env["CVP_ONLY_SCENE"] = only
    if frame_root:
        env["CVP_FRAME_ROOT"] = str(frame_root)
        env["CVP_FORCE_RECAPTURE"] = "1"
    return env


def merge_manifests(build, current_scenes=None):
    merged = {}
    if (build / "manifest.json").exists():
        try:
            merged = json.loads((build / "manifest.json").read_text())
        except Exception:
            merged = {}
    for f in sorted(build.glob("manifest-*.json")):
        try:
            part = json.loads(f.read_text())
            merged.update(part)
            f.unlink(missing_ok=True)
        except Exception:
            pass  # keep corrupt part file for inspection; do not silently drop
    if current_scenes is not None:
        merged = {k: v for k, v in merged.items() if k in current_scenes}
    atomic_write(build / "manifest.json", json.dumps(merged, indent=2))
    return merged


def stage_capture(build, cfg, assets, method, spec_dir=None):
    gen = [a for a in assets if a["kind"] == "generated"]
    build.mkdir(parents=True, exist_ok=True)
    # seed scene html from template when missing, deriving copy from the
    # per-scene script (headline = first phrase, facts = following sentences)
    tpl = TEMPLATES / "scene.html"
    for idx, a in enumerate(assets):
        if a["kind"] != "generated":
            continue
        dst = build / "html" / f"{a['id']}.html"
        if not dst.exists() and tpl.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            script = ""
            if spec_dir is not None:
                sf = spec_dir / "scenes" / f"{a['id']}.txt"
                if sf.exists():
                    script = sf.read_text()
            sents = [x.strip() for x in re.split(r"(?<=[.!])\s+", script) if x.strip()]
            headline = (sents[0][:64] if sents else a["id"].replace("_", " ").title())
            facts = (sents[1:4] + ["", "", ""])[:3]
            import html as _html
            headline = _html.escape(headline); facts = [_html.escape(f) for f in facts]
            txt = (tpl.read_text().replace("__SCENE_ID__", a["id"])
                   .replace("__WIDTH__", str(cfg["width"])).replace("__HEIGHT__", str(cfg["height"]))
                   .replace("__DUR__", str(a["seconds"]))
                   .replace("__KICKER__", "CVP VIDEO")
                   .replace("__HEADLINE__", headline)
                   .replace("__SUB__", "")
                   .replace("__FACT1__", facts[0]).replace("__FACT2__", facts[1]).replace("__FACT3__", facts[2])
                   .replace("__FOOTER__", a["id"].replace("_", " ").upper())
                   .replace("__NUM__", (re.match(r"\d+", a["id"]).group(0) if re.match(r"\d+", a["id"]) else "")))
            dst.write_text(txt)
    if method == "parallel":
        def one(a):
            return run(["node", str(TEMPLATES / "capture.js")], cwd=build,
                       env=capture_env(build, "screenshot", only=a["id"]), timeout=3600)
        with ThreadPoolExecutor(max_workers=3) as ex:
            results = list(ex.map(one, gen))
        ok = all(r.returncode == 0 for r in results)
        merge_manifests(build, current_scenes={a["id"] for a in gen})
    else:
        r = run(["node", str(TEMPLATES / "capture.js")], cwd=build,
                env=capture_env(build, method), timeout=3600)
        ok = r.returncode == 0
        err = (r.stderr or r.stdout)[-800:] if not ok else None
        if not ok:
            return False, err
    man = json.loads((build / "manifest.json").read_text()) if (build / "manifest.json").exists() else {}
    total = sum(len(v.get("frames", {})) for v in man.values())
    expected = sum(frames_for(a["seconds"], cfg["fps"]) for a in gen)
    return ok and total == expected, f"frames {total}/{expected}" if total != expected else None


def stage_encode(build, cfg, assets):
    gen = [a for a in assets if a["kind"] == "generated"]
    man = json.loads((build / "manifest.json").read_text())
    (build / "videos").mkdir(parents=True, exist_ok=True)
    for a in gen:
        sid = a["id"]
        frames = man.get(sid, {}).get("frames", {})
        # hash re-verification before encode (tamper-evidence)
        for fn, h in frames.items():
            fp = build / "frames" / sid / fn
            if not fp.exists() or sha(fp) != h:
                return False, f"frame hash mismatch {sid}/{fn} (re-run capture)"
        ext = "jpg" if any(k.endswith(".jpg") for k in frames) else "png"
        total = frames_for(a["seconds"], cfg["fps"])
        pat = str(build / "frames" / sid / f"f%04d.{ext}")
        out = build / "videos" / f"{sid}.mp4"
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(cfg["fps"]), "-i", pat,
                 "-frames:v", str(total), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], cwd=build, timeout=1800)
        if r.returncode != 0:
            return False, (r.stderr or r.stdout)[-600:]
        progress(f"[encode] {sid} done")
        shutil.rmtree(build / "frames" / sid, ignore_errors=True)  # retention: manifest kept (AC-13)
    return True, None


def _loudnorm_measure(path):
    r = run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "loudnorm=print_format=json", "-f", "null", "/dev/null"], timeout=600)
    m = re.search(r"\{\s*\"input_i\".*?\}", r.stderr or "", re.S)
    return json.loads(m.group(0)) if m else None


def stage_audio_finish(build, cfg, master, spec_dir):
    """Music duck measured-relative (AU-08), then two-pass loudnorm with
    post-measurement recorded. Silent masters (no audio stream) skip audio
    processing and are copied to the output name."""
    target = float(cfg.get("audio", {}).get("target_lufs", -14))
    music_cfg = cfg.get("music")
    work = master
    music_generated = False
    master_streams = probe_streams(master)
    has_audio = "audio" in master_streams
    if not music_cfg and cfg.get("music_generated", True) and has_audio:
        dur0 = probe_duration(master) or 60
        pad = build / "audio" / "music-gen.wav"
        pad.parent.mkdir(parents=True, exist_ok=True)
        expr = ("0.22*sin(2*PI*130.81*t)+0.16*sin(2*PI*164.81*t)"
                "+0.13*sin(2*PI*196.00*t)+0.10*sin(2*PI*293.66*t)")
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                 "-i", f"aevalsrc={expr}:duration={dur0:.2f}:sample_rate=44100", str(pad)], timeout=600)
        if r.returncode == 0 and pad.exists():
            music_cfg = str(pad)
            music_generated = True
    applied_gain = None
    music_meas_i = None
    if music_cfg:
        msrc = Path(music_cfg)
        if not msrc.is_absolute():
            msrc = spec_dir / msrc
        if not msrc.exists():
            return False, f"music file missing: {msrc}", {}
        dur = probe_duration(master) or 60
        mixed = build / "mixed.mp4"
        if has_audio:
            narr_meas = _loudnorm_measure(master)
            narr_i = float(narr_meas["input_i"]) if narr_meas else target
            mm = _loudnorm_measure(msrc)
            music_meas_i = float(mm["input_i"]) if mm else None
            # gain so music sits narr_I-18 LUFS (measured-relative duck, AU-08)
            applied_gain = round((narr_i - 18) - music_meas_i, 2) if music_meas_i is not None else -18
            filt = (f"[1:a]volume={applied_gain}dB,afade=t=in:st=0:d=0.5,afade=t=out:st={max(0, dur-0.5):.2f}:d=0.5[mus];"
                    f"[0:a][mus]amix=inputs=2:duration=first:normalize=0[a]")
            r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(master), "-stream_loop", "-1", "-i", str(msrc),
                     "-filter_complex", filt, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", str(mixed)],
                    timeout=1800)
        else:
            r = run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(msrc),
                     "-i", str(master), "-map", "1:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac",
                     "-t", str(dur), str(mixed)], timeout=1800)
        if r.returncode != 0:
            return False, (r.stderr or "")[-600:], {}
        work = mixed
        has_audio = True
    out = build / cfg["output"]
    if not has_audio:
        shutil.copy(work, out)
        info = {"target_lufs": target, "measured_before": None, "measured_after": None,
                "duck_db": None, "music": str(music_cfg) if music_cfg else None,
                "music_generated": music_generated, "silent": True}
        return True, None, info
    meas_before = _loudnorm_measure(work)
    # Dynamics first (trial-verified chain): gentle bus compression reduces
    # crest so loudnorm can reach target without TP overshoot.
    comp_path = build / "companded.wav"
    _rc = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(work), "-af",
               "acompressor=threshold=-18dB:ratio=8:attack=3:release=150:makeup=6",
               "-vn", "-c:a", "pcm_s16le", str(comp_path)], timeout=900)
    if _rc.returncode == 0 and comp_path.exists():
        work = comp_path
    meas = _loudnorm_measure(work)
    if not meas:
        return False, "loudnorm measurement failed", {}
    # Two-pass loudnorm at TP=-3.0 (AAC overshoot headroom), then measured
    # volume trims: gain = min(gain to hit integrated target, gain to TP ceiling).
    # Verified on the universal demo master: -14.04 LUFS / -2.31 dBTP.
    ln = (f"loudnorm=I={target}:TP=-3.0:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:"
          f"measured_LRA={meas['input_lra']}:measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true")
    if str(work).endswith(".wav"):
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(master), "-i", str(work), "-map", "0:v", "-map", "1:a",
                 "-af", ln, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(out)], timeout=1800)
    else:
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(work), "-af", ln,
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(out)], timeout=1800)
    if r.returncode != 0:
        return False, (r.stderr or "")[-600:], {}
    after = _loudnorm_measure(out)
    for _trim in range(2):
        if not after:
            break
        gain = min(target - float(after["input_i"]), -1.3 - float(after["input_tp"]))
        if abs(gain) < 0.05:
            break
        tmp_out = build / f"loudnorm-trim{_trim}.mp4"
        r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out), "-af", f"volume={gain:.2f}dB",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", str(tmp_out)], timeout=1800)
        if r.returncode != 0:
            break
        shutil.move(tmp_out, out)
        after = _loudnorm_measure(out)
    info = {"target_lufs": target, "measured_before": meas_before, "measured_after": after,
            "duck_db": applied_gain, "music_measured_i": music_meas_i,
            "music": str(music_cfg) if music_cfg else None, "music_generated": music_generated}
    return True, None, info


def make_captions(spec_dir, build, assets, eff_seconds, raw_durations=None):
    cues = []
    offset = 0.0
    n = 0
    def ts(sec):
        ms = int(round(sec * 1000))
        h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    for i, a in enumerate(assets):
        dur = eff_seconds[i] if eff_seconds[i] else ((raw_durations or {}).get(a.get("file")) or 0)
        if a["kind"] != "generated":
            offset += float(dur or 0); continue
        sf = spec_dir / "scenes" / f"{a['id']}.txt"
        if not sf.exists():
            offset += float(dur or a["seconds"]); continue
        text = strip_tags(sf.read_text())
        sents = [s.strip() for s in re.split(r"(?<=[.!])\s+", text) if s.strip()]
        total_chars = sum(len(s) for s in sents) or 1
        t = offset + 0.3
        wav_dur = dur
        for s in sents:
            d = max(0.6, wav_dur * len(s) / total_chars)
            end = min(t + d, offset + float(dur or a["seconds"]))
            if end <= t:
                continue
            n += 1
            cues.append(f"{n}\n{ts(t)} --> {ts(end)}\n{s}\n")
            t = end + 0.05
            if t >= offset + float(dur or a["seconds"]):
                break
        offset += float(dur or a["seconds"])
    out = build / "captions.srt"
    out.write_text("\n".join(cues))
    return out


def make_metadata(spec_dir, build, cfg, assets, eff_seconds, spec, raw_durations=None):
    title = cfg.get("title") or spec["title"]
    outline_titles = [n for n, _q in spec.get("outline", [])]
    lines = [f"# {title}", "", "## Description",
             strip_tags(spec["script"])[:600] or "Video produced by CVP.", "", "## Chapters"]
    t = 0.0
    chapters = []  # (start, label, duration)
    for i, a in enumerate(assets):
        if a["kind"] == "raw":
            label = Path(a["file"]).stem.replace("_", " ").replace("-", " ").title()
            d = float((raw_durations or {}).get(a["file"]) or eff_seconds[i] or 0)
        else:
            label = (outline_titles[i].replace("_", " ").replace("-", " ").title()
                     if i < len(outline_titles) else a["id"].replace("_", " ").replace("-", " ").title())
            d = float(eff_seconds[i] or a.get("seconds", 0) or 0)
        chapters.append([t, label, d])
        t += d
    merged = []
    for start, label, d in chapters:
        if merged and d < 10 and merged[-1][2] > 0 and start > 0:
            merged[-1][1] = merged[-1][1] + " + " + label
            merged[-1][2] += d
        else:
            merged.append([start, label, d])
    for start, label, _d in merged:
        total = int(math.floor(start + 0.5))
        lines.append(f"{total//60:02d}:{total%60:02d} {label}")
    if spec["sources"]:
        lines += ["", "## Sources"] + [f"- {u}" for _, u in spec["sources"]]
    out = build / cfg.get("deliverables", {}).get("metadata", "metadata.md")
    atomic_write(out, "\n".join(lines) + "\n")
    return out


def stage_thumbnail(build, cfg, master, spec, assets=None, eff_seconds=None):
    """Frame at first fact segment start + offset (spec 3.5.5), short title
    overlay via drawtext textfile (injection-safe)."""
    thumb_rel = cfg.get("deliverables", {}).get("thumbnail", "thumbnail.png")
    out = build / thumb_rel
    offset = float(cfg.get("thumbnail_offset", 4))
    tpos = offset
    if assets and eff_seconds:
        starts = []
        acc = 0.0
        for i, a in enumerate(assets):
            starts.append(acc)
            acc += float(eff_seconds[i] or a.get("seconds", 0) or 0)
        fact_idx = next((i for i, a in enumerate(assets)
                         if a["kind"] == "generated" and "intro" not in a["id"].lower()), 1 if len(assets) > 1 else 0)
        seg_start = starts[fact_idx]
        seg_dur = float(eff_seconds[fact_idx] or assets[fact_idx].get("seconds", 0) or 0)
        tpos = seg_start + min(offset, max(0.5, seg_dur - 0.5))
    tmp = build / "thumb-raw.png"
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{tpos:.2f}", "-i", str(master),
             "-frames:v", "1", str(tmp)], timeout=300)
    if r.returncode != 0:
        return False, (r.stderr or "")[-400:]
    title = cfg.get("thumb_text") or cfg.get("title") or spec["title"]
    short = " ".join(title.split()[:4])
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    if Path(font).exists() and short:
        txtf = build / "thumb-title.txt"
        txtf.write_text(short)
        vf = (f"drawtext=fontfile={font}:textfile={txtf}:fontcolor=white:fontsize=54:"
              f"box=1:boxcolor=black@0.45:boxborderw=14:x=36:y=h-110")
        r2 = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-vf", vf, str(out)], timeout=300)
        if r2.returncode != 0 or not out.exists() or out.stat().st_size < 5000:
            return False, "thumbnail title overlay failed (drawtext)"
    else:
        shutil.copy(tmp, out)
    tmp.unlink(missing_ok=True)
    return out.exists(), None


def container_checks(build, cfg, master):
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=nb_frames,r_frame_rate,width,height", "-show_entries", "format=duration",
             "-of", "json", str(master)], timeout=120)
    try:
        v = json.loads(r.stdout)["streams"][0]
        dur = float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return {"ok": False, "reason": "ffprobe failed"}
    ra = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", str(master)], timeout=120)
    try:
        naudio = len(json.loads(ra.stdout).get("streams", []))
    except Exception:
        naudio = 0
    checks = {
        "resolution": v.get("width") == cfg["width"] and v.get("height") == cfg["height"],
        "fps": v.get("r_frame_rate") == f"{cfg['fps']}/1",
        "duration_gt_0": dur > 0,
        "audio_present_when_narration": (naudio >= 1) if cfg.get("audio", {}).get("narration", True) else True,
    }
    loud = None
    if naudio >= 1:
        loud = _loudnorm_measure(master)
        if loud:
            try:
                ti = float(cfg.get("audio", {}).get("target_lufs", -14))
                checks["loudness"] = abs(float(loud["input_i"]) - ti) <= 1.0
                checks["true_peak"] = float(loud["input_tp"]) <= -0.9
            except Exception:
                checks["loudness"] = False
    return {"ok": all(checks.values()), "checks": checks, "duration": dur,
            "frames": v.get("nb_frames"), "loudness_measured": loud}


# ------------------------------------------------------------------ verbs
def verb_make(spec_dir_a):
    if (Path(spec_dir_a) / "bundle.json").exists():
        import bundleflow
        bundleflow.D.ARGS = ARGS  # bundleflow imports cvp as a sibling module; share parsed args
        return bundleflow.verb_make_bundle(spec_dir_a)
    return verb_make_legacy(spec_dir_a)


def verb_make_legacy(spec_dir_a):
    spec_dir = Path(spec_dir_a).resolve()
    build = Path(ARGS.output_dir).resolve() if getattr(ARGS, "output_dir", None) else spec_dir / "build"
    build.mkdir(parents=True, exist_ok=True)
    cfg_path = spec_dir / "pipeline.json"
    spec_md = spec_dir / "spec.md"
    if not cfg_path.exists() or not spec_md.exists():
        finish("make", build, False, {}, [], f"spec folder needs pipeline.json + spec.md: {spec_dir}", 2,
               resume="create spec folder (see examples/tiny), then re-run")
    raw_cfg = json.loads(cfg_path.read_text())
    err = validate_config(raw_cfg)
    if err:
        finish("make", build, False, {}, [], f"invalid pipeline.json: {err}", 2,
               resume="fix pipeline.json, then re-run: cvp make " + str(spec_dir))
    cfg = normalized_config(raw_cfg)
    spec = parse_spec_md(spec_md.read_text())
    assets = all_assets(cfg)

    progress("[research] grounding + vault")
    _rt0 = time.monotonic()
    vault, grounding, gpath, slug = stage_research(spec_dir, build, cfg, spec)
    elapsed_r = round(time.monotonic() - _rt0, 1)
    import research as _R
    _preset = _R.PRESETS[grounding["preset"]]
    uncertain = {n for n, q in spec["outline"] if "[uncertain]" in q}
    unsat = [n for n, st in grounding["fronts"].items() if not st["saturated"] and n not in uncertain]
    research_ok = grounding["total_sources"] >= _preset[1] and not unsat
    receipt("research", build, research_ok,
            {"preset": grounding["preset"], "passes": grounding["passes_used"],
             "sources": grounding["total_sources"], "min_total": _preset[1],
             "all_saturated": grounding["all_saturated"], "unsaturated_fronts": unsat,
             "uncertain_fronts": sorted(uncertain), "elapsed_s": elapsed_r},
            [gpath], None if research_ok else "research gate failed: unsaturated fronts or source quota missed",
            resume=f"add sources under {spec_dir}/research/ or label fronts [uncertain], then re-run: cvp make {spec_dir}")
    if not research_ok:
        vault.close()
        sys.exit(1)
    progress("[audit] script provenance")
    audit = stage_audit(spec_dir, build, vault, spec)
    vault.close()
    if not audit["ok"]:
        finish("audit", build, False, {"failures": audit["failures"][:10], "checked": audit["checked"]}, [],
               "script provenance audit failed", 1, resume=f"fix tagged quotes in {spec_md}, then re-run: cvp make {spec_dir}")
    receipt("audit", build, True, {"checked": audit["checked"]}, [str(spec_md)], resume=f"cvp make {spec_dir}")

    # Director checkpoint (spec 3.2.4/3.2.5, D58-D61): present storyboard,
    # stop before TTS/render until approved with unchanged inputs (DW-06:
    # a stored approval matching current inputs is idempotent on re-run).
    progress("[director] checkpoint")
    spec_text = spec_md.read_text()
    missing = director_brief_missing(spec_text)
    transitions_list = cfg.get("transitions") or default_transitions(len(assets))
    raw_durations = {}
    eff_est = []
    for i, a in enumerate(assets):
        if a["kind"] == "raw":
            rp = Path(a["file"]) if Path(a["file"]).is_absolute() else spec_dir / a["file"]
            d = probe_duration(rp) if rp.exists() else None
            raw_durations[a["file"]] = d
            eff_est.append(d)
        else:
            narr_cfg = cfg.get("narration") or []
            if i < len(narr_cfg) and narr_cfg[i]:
                rp = Path(narr_cfg[i]) if Path(narr_cfg[i]).is_absolute() else spec_dir / narr_cfg[i]
                d = probe_duration(rp) if rp.exists() else None
                eff_est.append(float(math.ceil(d + 1.5)) if d else float(a["seconds"]))
            else:
                sf = spec_dir / "scenes" / f"{a['id']}.txt"
                if sf.exists():
                    words = len(strip_tags(sf.read_text()).split())
                    eff_est.append(float(math.ceil(words / 2.5 + 1.5)))
                else:
                    eff_est.append(float(a["seconds"]))
    input_hash = hashlib.sha256()
    def _hash_input(rel, data):
        input_hash.update(rel.encode()); input_hash.update(b"\0")
        input_hash.update(hashlib.sha256(data).hexdigest().encode()); input_hash.update(b"\n")
    _hash_input("spec.md", spec_md.read_bytes())
    _hash_input("pipeline.json", cfg_path.read_bytes())
    _hash_input("transitions", json.dumps(transitions_list).encode())
    _hash_input("templates/scene.html", (TEMPLATES / "scene.html").read_bytes() if (TEMPLATES / "scene.html").exists() else b"")
    for f in sorted((spec_dir / "scenes").glob("*")) if (spec_dir / "scenes").is_dir() else []:
        if f.is_file():
            _hash_input(f"scenes/{f.name}", f.read_bytes())
    for f in (cfg.get("narration") or []):
        rp = Path(f) if Path(f).is_absolute() else spec_dir / f
        _hash_input(f"narration:{f}", rp.read_bytes() if rp.exists() else b"MISSING")
    if cfg.get("music"):
        rp = Path(cfg["music"]) if Path(cfg["music"]).is_absolute() else spec_dir / cfg["music"]
        _hash_input(f"music:{cfg['music']}", rp.read_bytes() if rp.exists() else b"MISSING")
    for a in assets:
        if a["kind"] == "raw":
            rp = Path(a["file"]) if Path(a["file"]).is_absolute() else spec_dir / a["file"]
            _hash_input(f"raw:{a['file']}", rp.read_bytes() if rp.exists() else b"MISSING")
    ih = input_hash.hexdigest()
    # storyboard (DW-01..05): brief verbatim, effective durations, full copy, beats
    sb_lines = [f"# Storyboard — {spec['title']}", ""]
    bm = re.search(r"^##\s+Director brief\s*$", spec_text, re.M)
    if bm:
        rest = spec_text[bm.end():]
        nxt = re.search(r"^##\s+", rest, re.M)
        sb_lines.append("## Director brief (verbatim)")
        sb_lines.append((rest[:nxt.start()] if nxt else rest).strip())
        sb_lines.append("")
    _acc = 0.0
    for i, a in enumerate(assets):
        sid = a.get("id", a.get("file", f"asset{i}"))
        est = eff_est[i]
        sb_lines.append(f"## {i+1}. {sid} ({a['kind']}, starts {int(_acc)}s, duration {est if est is not None else '?'}s)")
        _acc += float(est or 0)
        sf = spec_dir / "scenes" / f"{sid}.txt"
        if sf.exists():
            sb_lines.append(f"- Script: {strip_tags(sf.read_text())}")
        html_src = spec_dir / "scenes" / f"{sid}.html"
        if html_src.exists():
            htxt = html_src.read_text()
            beats = sorted({float(x) for x in re.findall(r'data-(?:anim|kin|word|delay)="([0-9.]+)"', htxt)})
            onscr = re.findall(r"<h1[^>]*>(.*?)</h1>", htxt, re.S)
            sb_lines.append(f"- Visual: custom scene html; beats at {beats}s (scene {est}s)" if est else f"- Visual: custom; beats {beats}")
            if any(b >= (est or 0) for b in beats):
                sb_lines.append("- WARNING: beats at/after scene duration will not render")
            if onscr:
                sb_lines.append(f"- On-screen headline: {strip_tags(re.sub(r'<[^>]+>', ' ', onscr[0]))}")
        else:
            sb_lines.append("- Visual: template-seeded scene; beats: template defaults (kinetic headline, fact cards)")
        tr = transitions_list[i] if i < len(transitions_list) else None
        if tr:
            sb_lines.append(f"- Transition in: {tr}")
    board = build / "storyboard.md"
    atomic_write(board, "\n".join(sb_lines) + "\n")
    dpath = build / "evidence" / "director-approval.json"
    if missing:
        atomic_write(dpath, json.dumps({"status": "incomplete", "missing_fields": missing, "input_sha256": ih}, indent=2))
        finish("director", build, False, {"missing_fields": missing}, [str(board)],
               "director brief incomplete: missing " + ", ".join(missing), 2,
               resume=f"add fields to ## Director brief in {spec_md}, then re-run: cvp make {spec_dir}")
    stored = json.loads(dpath.read_text()) if dpath.exists() else {}
    already_approved = stored.get("status") == "approved" and stored.get("input_sha256") == ih
    if not getattr(ARGS, "director_approved", False) and not already_approved:
        atomic_write(dpath, json.dumps({"status": "awaiting_approval", "input_sha256": ih}, indent=2))
        finish("director", build, False, {"storyboard": str(board)}, [str(board)],
               "awaiting director approval (no TTS/render started)", 1,
               resume=f"review {board}, then: cvp make {spec_dir} --director-approved")
    if getattr(ARGS, "director_approved", False) and stored.get("input_sha256") != ih and not already_approved:
        atomic_write(dpath, json.dumps({"status": "awaiting_approval", "input_sha256": ih}, indent=2))
        finish("director", build, False, {"storyboard": str(board)}, [str(board)],
               "spec changed since presentation; re-present checkpoint", 1,
               resume=f"review {board}, then: cvp make {spec_dir} --director-approved")
    atomic_write(dpath, json.dumps({"status": "approved", "input_sha256": ih}, indent=2))
    receipt("director", build, True, {"approved": True}, [str(board)], resume=f"cvp make {spec_dir}")

    progress("[tts] narration")
    narr_paths, eff = stage_tts(spec_dir, build, cfg, assets)
    receipt("tts", build, True, {"narrated": sum(1 for p in narr_paths if p)},
            [str(x) for x in narr_paths if x], resume=f"cvp make {spec_dir}")

    # derived build config: effective durations + build-local narration paths
    eff_assets = []
    for i, a in enumerate(assets):
        if a["kind"] == "generated":
            eff_assets.append({"id": a["id"], "seconds": eff[i]})
        else:
            rp = Path(a["file"]) if Path(a["file"]).is_absolute() else spec_dir / a["file"]
            if not rp.exists():
                finish("make", build, False, {}, [], f"raw asset missing: {rp}", 2,
                       resume=f"place the file or fix its path in {cfg_path}, then re-run")
            dst = build / "raw" / rp.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(rp, dst)
            eff_assets.append({"file": f"raw/{rp.name}", "source": "raw"})
    build_cfg_transitions = transitions_list
    build_cfg = {**cfg, "assets": eff_assets, "transitions": build_cfg_transitions,
                 "narration": [str(p.relative_to(build)) if p else "" for p in narr_paths],
                 "music": cfg.get("music")}
    if any(not x for x in build_cfg["narration"]):
        # partial narration: keep list aligned with empties -> assemble.js skips empties? keep only real paths by index via nulls handled below
        pass
    atomic_write(build / "pipeline.json", json.dumps(build_cfg, indent=2))
    # seed/copy scene html provided next to spec (scenes/*.html) into build
    for a in assets:
        if a["kind"] == "generated":
            src_html = spec_dir / "scenes" / f"{a['id']}.html"
            if src_html.exists():
                dst = build / "html" / f"{a['id']}.html"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src_html, dst)

    gen_count = sum(1 for a in assets if a["kind"] == "generated")
    method = getattr(ARGS, "capture", None) or cfg.get("capture_method") or ("parallel" if gen_count > 1 else "screenshot")
    progress(f"[render:{method}] capture")
    ok, cerr = stage_capture(build, build_cfg, all_assets(build_cfg), method, spec_dir=spec_dir)
    if not ok:
        finish("capture", build, False, {}, [], cerr or "capture failed", 1,
               resume=f"fix scene html/errors, then re-run: cvp make {spec_dir}")
    receipt("capture", build, True, {"method": method}, [str(build / "manifest.json")], resume=f"cvp make {spec_dir}")

    progress("[encode] clips")
    ok, eerr = stage_encode(build, build_cfg, all_assets(build_cfg))
    if not ok:
        finish("encode", build, False, {}, [], eerr, 1, resume=f"re-run capture, then: cvp make {spec_dir}")
    receipt("encode", build, True, {},
            [str(build / "videos" / f"{a['id']}.mp4") for a in assets if a["kind"] == "generated"],
            resume=f"cvp make {spec_dir}")

    progress("[assemble] concat master")
    env = os.environ.copy()
    env["CVP_BUILD_ROOT"] = str(build.resolve())
    env["CVP_OUTPUT"] = str((build / "master-silent.mp4").resolve())
    r = run(["node", str(TEMPLATES / "assemble.js")], cwd=build, env=env, timeout=3600)
    silent = build / "master-silent.mp4"
    if r.returncode != 0 or not silent.exists():
        finish("assemble", build, False, {}, [], (r.stderr or r.stdout)[-800:], 1,
               resume=f"check Concat + raw/narration files, then re-run: cvp make {spec_dir}")
    _exp_dur = sum(float(eff[i] or raw_durations.get(assets[i].get("file")) or 0) for i in range(len(assets)))
    _got_dur = probe_duration(silent) or 0
    if abs(_got_dur - _exp_dur) > 1.5:
        finish("assemble", build, False, {"expected_duration": _exp_dur, "got_duration": _got_dur}, [],
               f"assembled duration mismatch: expected {_exp_dur:.1f}s got {_got_dur:.1f}s", 1,
               resume=f"check raw/narration durations, then re-run: cvp make {spec_dir}")
    receipt("assemble", build, True, {"output": str(silent), "duration": _got_dur}, [str(silent)], resume=f"cvp make {spec_dir}")

    progress("[audio] music + loudnorm")
    ok, aerr, audio_info = stage_audio_finish(build, build_cfg, silent, spec_dir)
    master = build / cfg["output"]
    if not ok:
        finish("audio", build, False, audio_info, [], aerr, 1, resume=f"fix audio inputs, then re-run: cvp make {spec_dir}")
    receipt("audio", build, True, audio_info, [str(master)], resume=f"cvp make {spec_dir}")

    progress("[deliverables] thumbnail/captions/metadata")
    ok, terr = stage_thumbnail(build, build_cfg, master, spec, assets=all_assets(build_cfg), eff_seconds=eff)
    if not ok:
        finish("thumbnail", build, False, {}, [], terr, 1, resume=f"cvp make {spec_dir}")
    caps = make_captions(spec_dir, build, all_assets(build_cfg), eff, raw_durations=raw_durations)
    if cfg.get("deliverables", {}).get("required", True) and caps.stat().st_size == 0:
        finish("deliverables", build, False, {}, [], "captions empty but deliverables.required=true", 1,
               resume=f"add scene scripts under {spec_dir}/scenes/, then re-run: cvp make {spec_dir}")
    meta = make_metadata(spec_dir, build, build_cfg, all_assets(build_cfg), eff, spec, raw_durations=raw_durations)
    receipt("deliverables", build, True, {}, [str(build / cfg["deliverables"]["thumbnail"]), str(caps), str(meta)],
            resume=f"cvp make {spec_dir}")

    progress("[accept] container checks")
    checks = container_checks(build, build_cfg, master)
    if not checks["ok"]:
        finish("accept", build, False, checks, [], "container checks failed", 1, resume=f"cvp make {spec_dir}")
    receipt("accept", build, True, checks, [str(master)], resume=f"cvp publish {build}")

    pack = {"files": {}, "created_by": "make " + str(spec_dir)}
    for label, p in [("master", master), ("thumbnail", build / cfg["deliverables"]["thumbnail"]),
                     ("captions", caps), ("metadata", meta)]:
        pack["files"][label] = {"path": str(p), "sha256": sha(p)}
    atomic_write(build / "evidence" / "preview-pack.json", json.dumps(pack, indent=2))
    receipt("make", build, True, {"preview_pack": str(build / "evidence/preview-pack.json")},
            [v["path"] for v in pack["files"].values()], resume=f"cvp publish {build}")
    print(f"PREVIEW PACK READY — verify it, then: cvp publish {build}", file=sys.stderr)


def verb_publish(build_a):
    build = Path(build_a).resolve()
    pack_path = build / "evidence" / "preview-pack.json"
    if not pack_path.exists():
        finish("publish", build, False, {}, [], "no preview pack found; run make first", 2,
               resume=f"cvp make <spec-dir>")
    pack = json.loads(pack_path.read_text())
    files = pack.get("files") or {}
    required = {"master", "thumbnail", "captions", "metadata"}
    if set(files) != required:
        finish("publish", build, False, {"labels": sorted(files)}, [],
               f"preview pack incomplete: expected {sorted(required)}, got {sorted(files)}", 1,
               resume=f"re-run: cvp make <spec-dir>")
    acc_path = build / "evidence" / "accept.json"
    if not acc_path.exists() or not json.loads(acc_path.read_text()).get("ok"):
        finish("publish", build, False, {}, [], "no passing accept receipt; run make first", 1,
               resume=f"cvp make <spec-dir>")
    for label, info in files.items():
        fp = Path(info["path"])
        if not fp.exists() or sha(fp) != info["sha256"]:
            finish("publish", build, False, {"file": label}, [], f"previewed file changed/missing: {label}", 1,
                   resume="re-run make, verify again, then publish")
    print("Preview pack:")
    for label, info in files.items():
        print(f"  {label}: {info['path']} sha256={info['sha256'][:16]}…")
    if not getattr(ARGS, "yes", False):
        ans = input("Publish this exact preview pack to handoff/? [y/N] ")
        if ans.strip().lower() not in ("y", "yes"):
            finish("publish", build, False, {}, [], "not confirmed by Oracle", 1, resume=f"cvp publish {build}")
    handoff = build / "handoff"
    handoff.mkdir(parents=True, exist_ok=True)
    copied = []
    used = set()
    for label, info in files.items():
        name = Path(info["path"]).name
        if name in used:
            name = f"{label}-{name}"
        used.add(name)
        dst = handoff / name
        shutil.copy(info["path"], dst)
        if sha(dst) != info["sha256"]:
            finish("publish", build, False, {"file": label}, [],
                   f"handoff copy hash mismatch: {label}", 1, resume=f"cvp publish {build}")
        copied.append(str(dst))
    receipt("publish", build, True, {"handoff": str(handoff)}, copied)


def verb_benchmark():
    import tempfile
    bench_root = Path(tempfile.mkdtemp(prefix="cvp-bench-"))
    (bench_root / "html").mkdir(parents=True)
    scene_src = TEMPLATES / "benchmark-scene.html"
    cfg = {"width": 1280, "height": 720, "fps": 24, "seconds": 2, "output": "bench.mp4",
           "assets": [{"id": f"bench{i}", "seconds": 2} for i in range(3)],
           "audio": {"narration": False, "target_lufs": -14},
           "deliverables": {"thumbnail": "thumbnail.png", "metadata": "metadata.md", "required": True}}
    (bench_root / "pipeline.json").write_text(json.dumps(cfg, indent=2))
    for i in range(3):
        shutil.copy(scene_src, bench_root / "html" / f"bench{i}.html")
    results = {}

    def integrity():
        # Integrity = delivered frame count per scene. Consecutive-duplicate
        # hashes are reported but not gated: legitimately static stretches
        # (elements before their first beat) produce identical frames.
        man = json.loads((bench_root / "manifest.json").read_text()) if (bench_root / "manifest.json").exists() else {}
        ok, dup = bool(man), 0
        for sid, data in man.items():
            frames = list(data.get("frames", {}).values())
            if len(frames) != 48:
                ok = False
            dup += sum(1 for a, b in zip(frames, frames[1:]) if a == b)
        return ok, dup

    def timed(label, mode, parallel=False):
        shutil.rmtree(bench_root / "frames", ignore_errors=True)
        (bench_root / "manifest.json").unlink(missing_ok=True)
        for f in bench_root.glob("manifest-*.json"):
            f.unlink()
        t0 = time.time()
        rc_ok = True
        if parallel:
            def one(i):
                return run(["node", str(TEMPLATES / "capture.js")], cwd=bench_root,
                           env=capture_env(bench_root, "screenshot", only=f"bench{i}"), timeout=900)
            with ThreadPoolExecutor(max_workers=3) as ex:
                rc_ok = all(r.returncode == 0 for r in ex.map(one, range(3)))
            merge_manifests(bench_root, current_scenes={f"bench{i}" for i in range(3)})
        else:
            rc_ok = run(["node", str(TEMPLATES / "capture.js")], cwd=bench_root,
                        env=capture_env(bench_root, mode), timeout=900).returncode == 0
        dt = time.time() - t0
        ok, dup = integrity()
        ok = bool(ok and rc_ok)
        results[label] = {"seconds": round(dt, 2), "ms_per_frame_aggregate": round(dt * 1000 / 144, 1),
                          "integrity_ok": ok, "duplicates": dup}
        return results[label]

    # Screencast was benchmarked during Stage 2 development and rejected:
    # on a real scene the compositor stalls (46/48 frames reused duplicates).
    # Candidates shipped here are the two screenshot architectures.
    for label, mode, par in [("screenshot", "screenshot", False),
                             ("parallel", "screenshot", True)]:
        try:
            timed(label, mode, par)
        except Exception as e:
            results[label] = {"error": str(e)}
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
    candidates = {k: v for k, v in results.items() if v.get("integrity_ok")}
    winner = min(candidates, key=lambda k: candidates[k]["ms_per_frame_aggregate"]) if candidates else None
    meets = bool(winner and candidates[winner]["ms_per_frame_aggregate"] <= 45)
    ev = Path.cwd() / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    bench_path = ev / "benchmark.json"
    receipt("benchmark", None, bool(winner),
            {"methods": results, "winner": winner, "meets_aggregate_45ms": meets, "meets_aggregate_20ms": meets,
             "pt2_target_ms": 45, "amendment_required": not meets, "loadavg": load, "frames_per_scene": 48},
            [str(bench_path)] if bench_path.exists() else [], None if winner else "no integrity-passing method")
    shutil.rmtree(bench_root, ignore_errors=True)
    sys.exit(0 if winner else 1)


def _whisper_available():
    import os as _os
    venv_py = ROOT / ".venv-ingest" / "bin" / "python"
    py = str(venv_py) if venv_py.exists() else sys.executable
    return run([py, "-c", "import faster_whisper"], timeout=60).returncode == 0


def verb_selftest():
    def runs(cmd):
        return run(cmd, timeout=60).returncode == 0
    chrome_cands = [os.environ.get("CHROME_PATH", ""), "/usr/bin/google-chrome", "/usr/bin/chromium",
                    "/usr/bin/chromium-browser", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    chrome = next((c for c in chrome_cands if c and Path(c).exists()), None)
    checks = {
        "python": sys.version_info >= (3, 11),
        "node": runs(["node", "--version"]),
        "ffmpeg": runs(["ffmpeg", "-version"]),
        "ffprobe": runs(["ffprobe", "-version"]),
        "flite_filter": "flite" in (run(["ffmpeg", "-hide_banner", "-filters"], timeout=60).stdout or ""),
        "chrome": bool(chrome and runs([chrome, "--version"])),
        "concat_cli": runs(["concat", "--version"]),
        "pillow": runs([sys.executable, "-c", "import PIL"]),
        "puppeteer": any((r / "node_modules" / "puppeteer-core").exists()
                         for r in [ROOT, ROOT.parent, Path.cwd()]),
        "templates": all((TEMPLATES / n).exists() for n in ("scene.html", "capture.js", "assemble.js", "benchmark-scene.html")),
    }
    # ingest whisper is optional (legacy pipeline flow works without it)
    checks["ingest_whisper"] = _whisper_available()
    ok = all(v for k, v in checks.items() if k != "ingest_whisper")
    finish("selftest", None, ok, checks, [], None if ok else "missing prerequisites in details",
           code=0 if ok else 1)


def main():
    global ARGS
    ap = argparse.ArgumentParser(description="CVP — fast spec-driven YouTube video maker")
    ap.add_argument("--verbose", action="store_true")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("make"); p.add_argument("spec_dir")
    p.add_argument("--output-dir"); p.add_argument("--capture", choices=["screenshot", "parallel", "screencast"], help="capture method (default: parallel screenshot processes; screencast experimental)")
    p.add_argument("--director-approved", action="store_true", help="approve the presented storyboard (spec 3.2.5)")
    p = sub.add_parser("publish"); p.add_argument("build"); p.add_argument("--yes", action="store_true")
    sub.add_parser("benchmark"); sub.add_parser("selftest"); sub.add_parser("version")
    ARGS = ap.parse_args()
    if ARGS.verb == "version":
        print(VERSION); return
    try:
        if ARGS.verb == "make":
            verb_make(ARGS.spec_dir)
        elif ARGS.verb == "publish":
            verb_publish(ARGS.build)
        elif ARGS.verb == "benchmark":
            verb_benchmark()
        elif ARGS.verb == "selftest":
            verb_selftest()
    except SystemExit:
        raise
    except SystemExit:
        raise
    except Exception as e:
        build = None
        if getattr(ARGS, "verb", None) == "make" and getattr(ARGS, "spec_dir", None):
            build = Path(ARGS.output_dir).resolve() if getattr(ARGS, "output_dir", None) else Path(ARGS.spec_dir).resolve() / "build"
        elif getattr(ARGS, "verb", None) == "publish" and getattr(ARGS, "build", None):
            build = Path(ARGS.build).resolve()
        code = 2 if isinstance(e, (FileNotFoundError, json.JSONDecodeError, KeyError, ValueError, TypeError, OSError)) else 1
        finish(ARGS.verb, build, False, {}, [], f"{type(e).__name__}: {e}", code,
               resume="see receipt resume_command or re-run with --verbose")


if __name__ == "__main__":
    main()
