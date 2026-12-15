"""Universal bundle flow (rev4): bundle.json + raw footage -> finished video.

Stages: lint -> ingest (probe/transcribe/detect/index) -> research -> audit ->
EDL validate -> director checkpoint (storyboard + animatic) -> TTS -> capture
(generated scenes + RGBA overlays) -> ffmpeg EDL render -> audio finish ->
deliverables -> accept -> preview pack. Imports driver helpers from cvp.py.
"""
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

import cvp as D
import media as M
import research as R

TOP_KEYS = {"schema_version", "id", "title", "width", "height", "fps", "output",
            "brief", "catalog", "timeline", "overlays", "edit", "audio",
            "deliverables", "research", "external", "capture_method"}


def bundle_path(p, spec_dir):
    pp = Path(p)
    return pp if pp.is_absolute() else spec_dir / pp


def validate_bundle(bundle, spec_dir):
    errs = []
    if bundle.get("schema_version") != 2:
        errs.append("schema_version must be 2")
    for k in bundle:
        if k not in TOP_KEYS:
            errs.append(f"unknown top-level key: {k}")
    for req in ("id", "title"):
        if not isinstance(bundle.get(req), str) or not bundle.get(req):
            errs.append(f"{req} required (non-empty string)")
    cat_ids = set()
    for c in bundle.get("catalog", []):
        cid = c.get("id")
        if not cid or cid in cat_ids:
            errs.append(f"catalog id missing/duplicate: {c!r}")
        cat_ids.add(cid)
        f = bundle_path(c.get("file", ""), spec_dir)
        if not c.get("file") or not f.exists():
            errs.append(f"catalog file missing: {c.get('file')}")
    seg_ids = set()
    for seg in bundle.get("timeline", []):
        sid = seg.get("segment")
        if not sid or sid in seg_ids:
            errs.append(f"timeline segment missing/duplicate: {seg!r}")
        seg_ids.add(sid)
        if seg.get("kind") == "raw" and seg.get("ref") not in cat_ids:
            errs.append(f"segment {sid}: raw ref not in catalog: {seg.get('ref')}")
        ts, te = seg.get("trim_start_s"), seg.get("trim_end_s")
        if ts is not None and (not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts < 0):
            errs.append(f"segment {sid}: trim_start_s must be >= 0")
        if te is not None and ts is not None and not (te > ts):
            errs.append(f"segment {sid}: trim_end_s must exceed trim_start_s")
        if seg.get("speed") is not None and (not isinstance(seg["speed"], (int, float)) or seg["speed"] <= 0):
            errs.append(f"segment {sid}: speed must be > 0")
    for ov in bundle.get("overlays", []):
        if ov.get("segment") not in seg_ids:
            errs.append(f"overlay {ov.get('id')}: unknown segment {ov.get('segment')}")
        if ov.get("alpha") and not ov.get("html"):
            errs.append(f"overlay {ov.get('id')}: alpha overlay needs html source")
    return errs


def bundle_cfg(bundle):
    """Derived technical config (pipeline projection) for shared helpers."""
    assets = []
    for seg in bundle.get("timeline", []):
        if seg["kind"] == "generated":
            assets.append({"id": seg["ref"], "seconds": seg.get("seconds", 5)})
        else:
            assets.append({"file": seg["ref"], "source": "raw"})
    narr = []
    per = {e.get("segment"): e for e in (bundle.get("audio", {}).get("narration", {}) or {}).get("per_segment", [])}
    for seg in bundle.get("timeline", []):
        e = per.get(seg["segment"], {})
        narr.append(e.get("file", "") if e.get("file") else "")
    return {
        "width": bundle.get("width", 1280), "height": bundle.get("height", 720),
        "fps": bundle.get("fps", 24), "seconds": 5, "output": bundle.get("output", "video.mp4"),
        "title": bundle.get("title"), "assets": assets, "narration": narr,
        "music": (bundle.get("audio", {}).get("music", {}) or {}).get("file"),
        "audio": {"narration": True, "target_lufs": (bundle.get("audio", {}) or {}).get("target_lufs", -14)},
        "deliverables": bundle.get("deliverables", {"thumbnail": "thumbnail.png", "metadata": "metadata.md", "required": True}),
        "capture_method": bundle.get("capture_method"),
        "transitions": None,
    }


def stage_ingest(spec_dir, build, bundle):
    """Probe/transcribe/detect/index every catalog file. Returns manifest dict."""
    ing_dir = build / "ingest"
    ing_dir.mkdir(parents=True, exist_ok=True)
    vault = M.MediaVault(ing_dir / "media.db")
    manifest = {}
    model = (bundle.get("audio", {}).get("transcription", {}) or {}).get("model", "small")
    try:
        for c in bundle.get("catalog", []):
            cid = c["id"]
            src = bundle_path(c["file"], spec_dir)
            if not src.exists():
                vault.close()
                D.finish("ingest", build, False, {"catalog": cid}, [], f"catalog file missing: {src}", 2,
                         resume=f"place file or fix catalog path in bundle.json, then re-run make")
            meta = M.probe(src)
            if not meta or not meta["has_video"]:
                vault.close()
                D.finish("ingest", build, False, {"catalog": cid}, [], f"unprobeable or no video stream: {src}", 2,
                         resume="replace file with a playable video, then re-run make")
            entry = {"id": cid, "file": c["file"], "sha256": D.sha(src), "probe": meta}
            fid = vault.add_file(str(src), entry["sha256"], meta)
            # proxy for scene detection + thumbnails
            proxy = ing_dir / f"{cid}-proxy.mp4"
            if M.make_proxy(src, proxy):
                entry["proxy"] = str(proxy)
                entry["scenes"] = M.detect_scenes(src, proxy=proxy)
            # audio path: wav + transcript (dialogue roles) + silences
            if meta.get("has_audio"):
                wav = ing_dir / f"{cid}.wav"
                if M.extract_wav(src, wav):
                    entry["silences"] = M.detect_silences(wav)
                    tr = M.transcribe(wav, model=model)
                    if tr and "segments" in tr:
                        entry["transcript"] = tr
                        entry["rtf"] = tr.get("rtf")
                        tdir = spec_dir / "transcripts"
                        tdir.mkdir(parents=True, exist_ok=True)
                        (tdir / f"{cid}.json").write_text(json.dumps(tr, indent=2))
                        (tdir / f"{cid}.srt").write_text(M.srt_from_segments(tr["segments"]))
                        chunks = [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in tr["segments"]]
                        vault.add_chunks(fid, chunks)
                    else:
                        entry["transcript_error"] = (tr or {}).get("error", "transcription failed")
            manifest[cid] = entry
            D.progress(f"[ingest] {cid}: {meta['duration_s']:.1f}s, "
                       f"{len(entry.get('transcript', {}).get('segments', []))} transcript segments")
    finally:
        vault.close()
    atomic = D.atomic_write
    atomic(ing_dir / "manifest.json", json.dumps(manifest, indent=2, default=str))
    return manifest


def edl_draft(bundle, manifest):
    segs = []
    for i, t in enumerate(bundle.get("timeline", [])):
        dur = None
        if t["kind"] == "raw":
            full = manifest.get(t["ref"], {}).get("probe", {}).get("duration_s")
            ts = t.get("trim_start_s") or 0
            te = t.get("trim_end_s") or full
            dur = (te - ts) / (t.get("speed") or 1) if (full is not None or te) else None
        if t["kind"] == "generated":
            dur = float(t.get("seconds", 5))
        segs.append({
            "segId": t["segment"], "kind": t["kind"], "ref": t["ref"],
            "source_in": t.get("trim_start_s") or 0,
            "source_out": t.get("trim_end_s"),
            "speed": t.get("speed") or 1,
            "duration_s": dur,
            "transition_in": t.get("transition_in"),
        })
    return {"version": 1, "segments": segs,
            "overlays": bundle.get("overlays", [])}


def edl_validate(edl, manifest, bundle):
    errs = []
    total_frames = 0
    fps = bundle.get("fps", 24)
    for seg in edl["segments"]:
        if seg["kind"] == "raw":
            full = manifest.get(seg["ref"], {}).get("probe", {}).get("duration_s")
            if full is None:
                errs.append(f"{seg['segId']}: raw duration unknown")
                continue
            out = seg["source_out"] if seg["source_out"] is not None else full
            if seg["source_in"] < 0 or out > full + 0.05 or out <= seg["source_in"]:
                errs.append(f"{seg['segId']}: trim [{seg['source_in']}, {out}) outside media {full:.2f}s")
            dur = (out - seg["source_in"]) / seg["speed"]
        else:
            dur = seg.get("duration_s") or 0
        seg["duration_s"] = dur
        seg["frames"] = D.frames_for(dur, fps) if dur else 0
        total_frames += seg["frames"]
    seg_durs = {s["segId"]: s["duration_s"] for s in edl["segments"]}
    for ov in edl.get("overlays", []):
        sd = seg_durs.get(ov.get("segment"))
        if sd is None or (ov.get("at_s") or 0) < 0 or (ov.get("at_s") or 0) + (ov.get("duration_s") or 0) > sd + 0.05:
            errs.append(f"overlay {ov.get('id')}: outside segment bounds")
    return errs, total_frames


def stage_animatic(spec_dir, build, bundle, edl, manifest):
    """Cheap proxy cut: raw trims scaled down, generated = labelled color card."""
    fps = bundle.get("fps", 24)
    parts = []
    for i, seg in enumerate(edl["segments"]):
        out = build / "animatic-parts" / f"{i:02d}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        dur = seg.get("duration_s") or 3
        if seg["kind"] == "raw":
            srcp = bundle_path(next(c["file"] for c in bundle["catalog"] if c["id"] == seg["ref"]), spec_dir)
            r = D.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(seg["source_in"]), "-t", str(dur),
                       "-i", str(srcp), "-vf", "scale=640:-2,fps=12", "-an",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", str(out)], timeout=600)
        else:
            r = D.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                       "-i", f"color=c=0x0a2e4a:s=640x360:r=12:d={dur}",
                       "-vf", f"drawtext=text='{seg['segId']}':fontsize=42:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", str(out)], timeout=300)
        if r.returncode == 0 and out.exists():
            parts.append(out)
    if not parts:
        return None
    lst = build / "animatic-parts" / "list.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    out = build / "animatic.mp4"
    r = D.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", str(out)], timeout=900)
    return str(out) if r.returncode == 0 and out.exists() else None


def stage_capture_overlays(spec_dir, build, cfg, bundle, edl):
    """Capture each alpha overlay asset (RGBA PNG seq) + alpha gate."""
    results = {}
    for ov in edl.get("overlays", []):
        oid = ov["id"]
        mb = build / "overlays" / oid
        (mb / "html").mkdir(parents=True, exist_ok=True)
        html_src = bundle_path(ov["html"], spec_dir) if ov.get("html") else None
        if not html_src or not html_src.exists():
            D.finish("capture-overlay", build, False, {"overlay": oid}, [],
                     f"overlay html missing: {ov.get('html')}", 2,
                     resume="add the overlay html file to the bundle, then re-run make")
        shutil.copy(html_src, mb / "html" / f"{oid}.html")
        dur = float(ov.get("duration_s") or 3)
        mini = {"width": cfg["width"], "height": cfg["height"], "fps": cfg["fps"], "seconds": dur,
                "output": f"{oid}.mp4", "assets": [{"id": oid, "seconds": dur}], "accent": None}
        (mb / "pipeline.json").write_text(json.dumps(mini, indent=2))
        env = D.os.environ.copy()
        env["CVP_BUILD_ROOT"] = str(mb.resolve())
        env["CVP_CAPTURE_MODE"] = "screenshot"
        env["CVP_RGBA"] = "1"
        env["CVP_ONLY_SCENE"] = oid
        r = D.run(["node", str(D.TEMPLATES / "capture.js")], cwd=mb, env=env, timeout=1800)
        if r.returncode != 0:
            D.finish("capture-overlay", build, False, {"overlay": oid}, [],
                     (r.stderr or r.stdout)[-600:], 1, resume=f"fix overlay html, then re-run make")
        # alpha gate: corners transparent, content alpha present (mid frame)
        frames = sorted((mb / "frames" / oid).glob("f*.png"))
        gate_ok, gate_note = False, "no frames"
        if frames:
            try:
                from PIL import Image
                im = Image.open(frames[len(frames) // 2]).convert("RGBA")
                w, h = im.size
                corners = [im.getpixel((0, 0))[3], im.getpixel((w - 1, 0))[3],
                           im.getpixel((0, h - 1))[3], im.getpixel((w - 1, h - 1))[3]]
                alpha_max = im.getchannel("A").getextrema()[1]
                gate_ok = sum(1 for a in corners if a == 0) >= 3 and alpha_max > 100
                gate_note = f"corners={corners} alpha_max={alpha_max}"
            except Exception as e:
                gate_note = f"alpha check failed: {e}"
        if not gate_ok:
            D.finish("capture-overlay", build, False, {"overlay": oid}, [],
                     f"alpha gate failed ({gate_note}); refusing black-box overlay", 1,
                     resume="fix overlay transparency, then re-run make")
        results[oid] = {"dir": str(mb / "frames" / oid), "frames": len(frames), "alpha_gate": gate_note}
        D.progress(f"[overlay] {oid}: {len(frames)} RGBA frames, alpha gate pass")
    return results


def stage_edl_render(spec_dir, build, cfg, bundle, edl, narr_by_seg, overlays_cap):
    """Single ffmpeg filtergraph: trims, overlays (RGBA), narration, concat, one encode."""
    fps = cfg["fps"]
    inputs, seg_video, seg_audio = [], [], []
    filter_steps = []
    idx = 0
    narr_idx = {}
    for i, seg in enumerate(edl["segments"]):
        if seg["kind"] == "raw":
            src = bundle_path(next(c["file"] for c in bundle["catalog"] if c["id"] == seg["ref"]), spec_dir)
            inputs += ["-i", str(src)]
        else:
            src = build / "videos" / f"{seg['ref']}.mp4"
            inputs += ["-i", str(src)]
        vin = idx; idx += 1
        dur = seg["duration_s"]
        chain = (f"[{vin}:v]trim=start={seg['source_in']}:end={seg['source_in'] + dur * seg['speed']},"
                 f"setpts=(PTS-STARTPTS)/{seg['speed']},fps={fps},"
                 f"scale={cfg['width']}:{cfg['height']}:force_original_aspect_ratio=increase,"
                 f"crop={cfg['width']}:{cfg['height']},setsar=1")
        cur = f"v{i}"
        filter_steps.append(chain + f"[{cur}]")
        # overlays on this segment
        for ov in edl.get("overlays", []):
            if ov.get("segment") != seg["segId"] or ov["id"] not in overlays_cap:
                continue
            oidx = idx; idx += 1
            inputs += ["-framerate", str(fps), "-i", str(Path(overlays_cap[ov["id"]]["dir"]) / "f%04d.png")]
            odur = float(ov.get("duration_s") or dur)
            ostart = float(ov.get("at_s") or 0)
            filter_steps.append(f"[{oidx}:v]trim=end={odur},setpts=PTS-STARTPTS+{ostart}/TB,format=rgba[ov{oidx}]")
            filter_steps.append(f"[{cur}][ov{oidx}]overlay=0:0:eof_action=pass:enable='between(t,{ostart},{ostart + odur})'[v{i}o]")
            cur = f"v{i}o"
        seg_video.append(cur)
        # audio: segment source audio (raw) + narration wav at segment start handled after concat timing known below
        seg_audio.append((vin, seg))
    # narration inputs appended after all segment/overlay inputs
    seg_starts = []
    acc = 0.0
    for seg in edl["segments"]:
        seg_starts.append(acc)
        acc += float(seg["duration_s"] or 0)
    audio_chains = []
    for i, seg in enumerate(edl["segments"]):
        vin = i  # segment inputs were first, overlays interleaved after each seg — recompute below instead
        audio_chains.append(None)
    # NOTE: input indices for segment sources are 0..nseg-1 only if overlays appended after;
    # our loop interleaved overlays, so rebuild index map:
    seg_input_idx = {}
    cur_idx = 0
    # segments were added in order, each followed by its overlays
    pos = 0
    for seg in edl["segments"]:
        seg_input_idx[seg["segId"]] = pos
        pos += 1
        pos += sum(1 for ov in edl.get("overlays", []) if ov.get("segment") == seg["segId"] and ov["id"] in overlays_cap)
    # Base audio per segment (raw trimmed / silence), then narration delayed
    # tracks mixed over the concatenated base (avoids per-segment length bugs).
    audio_parts = []
    for i, seg in enumerate(edl["segments"]):
        vin = seg_input_idx[seg["segId"]]
        dur = float(seg["duration_s"] or 0)
        if seg["kind"] == "raw":
            filter_steps.append(f"[{vin}:a]atrim=start={seg['source_in']}:end={seg['source_in'] + dur * seg['speed']},asetpts=PTS-STARTPTS[a{i}]")
            audio_parts.append(f"a{i}")
        else:
            filter_steps.append(f"anullsrc=channel_layout=stereo:sample_rate=44100,atrim=end={dur},asetpts=PTS-STARTPTS[sa{i}]")
            audio_parts.append(f"sa{i}")
    base_in = "".join(f"[{a}]" for a in audio_parts)
    filter_steps.append(f"{base_in}concat=n={len(audio_parts)}:v=0:a=1[base]")
    mix_labels = ["[base]"]
    for i, seg in enumerate(edl["segments"]):
        wav = narr_by_seg.get(seg["segId"])
        if not wav:
            continue
        nidx = idx; idx += 1
        inputs += ["-i", str(wav)]
        delay_ms = int(seg_starts[i] * 1000)
        filter_steps.append(f"[{nidx}:a]adelay={delay_ms}|{delay_ms}[n{i}]")
        mix_labels.append(f"[n{i}]")
    if len(mix_labels) > 1:
        filter_steps.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0[aout]")
    else:
        filter_steps.append("[base]anull[aout]")
    concat_in = "".join(f"[{v}]" for v in seg_video)
    filter_steps.append(f"{concat_in}concat=n={len(seg_video)}:v=1:a=0[vout]")
    graph = build / "edl-filtergraph.txt"
    graph.write_text(";\n".join(filter_steps))
    out = build / "master-pre.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + inputs + [
        "-filter_complex_script", str(graph), "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    r = D.run(cmd, cwd=build, timeout=3600)
    if r.returncode != 0 or not out.exists():
        D.finish("edl-render", build, False, {"filtergraph": str(graph)}, [],
                 (r.stderr or "")[-1000:], 1, resume="see filtergraph + ffmpeg stderr, then re-run make")
    D.receipt("edl-render", build, True,
              {"output": str(out), "filtergraph_sha256": D.sha(graph), "segments": len(seg_video)},
              [str(out), str(graph)], resume=f"cvp make {spec_dir}")
    return out, seg_starts


def verb_make_bundle(spec_dir_a):
    spec_dir = Path(spec_dir_a).resolve()
    build = Path(D.ARGS.output_dir).resolve() if getattr(D.ARGS, "output_dir", None) else spec_dir / "build"
    build.mkdir(parents=True, exist_ok=True)
    bundle = json.loads((spec_dir / "bundle.json").read_text())
    errs = validate_bundle(bundle, spec_dir)
    spec_text = (spec_dir / "spec.md").read_text() if (spec_dir / "spec.md").exists() else ""
    spec = D.parse_spec_md(spec_text)
    cfg = _bundle_cfg(bundle)
    if errs:
        D.finish("lint", build, False, {"errors": errs}, [], "; ".join(errs[:5]), 2,
                 resume="fix bundle.json, then re-run: cvp make " + str(spec_dir))
    if cfg.get("audio", {}).get("narration", True):
        pass
    D.progress("[ingest] probe/transcribe/index")
    manifest = stage_ingest(spec_dir, build, bundle)
    nseg = sum(len(v.get("transcript", {}).get("segments", [])) for v in manifest.values())
    D.receipt("ingest", build, True,
              {"files": {k: {"duration_s": v["probe"]["duration_s"], "transcript_segments": len(v.get("transcript", {}).get("segments", []))} for k, v in manifest.items()},
               "total_transcript_segments": nseg},
              [str(build / "ingest" / "manifest.json")], resume=f"cvp make {spec_dir}")
    cap_ids = {c["id"] for c in bundle.get("catalog", [])}
    for seg in bundle.get("timeline", []):
        if seg["kind"] == "raw":
            e = manifest.get(seg["ref"], {})
            if e.get("transcript_error") and seg.get("ref") in cap_ids:
                D.progress(f"[ingest] WARNING transcript failed for {seg['ref']}: {e['transcript_error'][:120]}")
    D.progress("[research] grounding + vault")
    vault, grounding, gpath, slug = D.stage_research(spec_dir, build, cfg, spec)
    _preset = R.PRESETS[grounding["preset"]]
    uncertain = {n for n, q in spec["outline"] if "[uncertain]" in q}
    unsat = [n for n, st in grounding["fronts"].items() if not st["saturated"] and n not in uncertain]
    research_ok = grounding["total_sources"] >= _preset[1] and not unsat
    D.receipt("research", build, research_ok,
              {"preset": grounding["preset"], "passes": grounding["passes_used"],
               "sources": grounding["total_sources"], "min_total": _preset[1],
               "all_saturated": grounding["all_saturated"]},
              [gpath], None if research_ok else "research gate failed",
              resume=f"add sources or label fronts [uncertain], then re-run: cvp make {spec_dir}")
    if not research_ok:
        vault.close(); D.sys.exit(1)
    D.progress("[audit] script provenance")
    audit = D.stage_audit(spec_dir, build, vault, spec)
    vault.close()
    if not audit["ok"]:
        D.finish("audit", build, False, {"failures": audit["failures"][:10]}, [],
                 "script provenance audit failed", 1, resume=f"fix tagged quotes in spec.md, then re-run")
    D.receipt("audit", build, True, {"checked": audit["checked"]}, [], resume=f"cvp make {spec_dir}")
    # EDL draft/validate
    edl_path = spec_dir / "edl.json"
    edl = json.loads(edl_path.read_text()) if edl_path.exists() else edl_draft(bundle, manifest)
    errs, total_frames = edl_validate(edl, manifest, bundle)
    if errs:
        D.finish("edl-validate", build, False, {"errors": errs}, [], "; ".join(errs[:5]), 1,
                 resume="fix edl.json/timeline, then re-run make")
    D.receipt("edl-validate", build, True, {"total_frames": total_frames, "segments": len(edl["segments"])},
              [str(edl_path)] if edl_path.exists() else [], resume=f"cvp make {spec_dir}")
    # director checkpoint with animatic (reuse legacy storyboard writer shape)
    D.progress("[director] checkpoint")
    missing = D.director_brief_missing(spec_text)
    anim = stage_animatic(spec_dir, build, bundle, edl, manifest)
    sb = [f"# Storyboard — {spec['title']}", ""]
    acc = 0.0
    for seg in edl["segments"]:
        sb.append(f"## {seg['segId']} ({seg['kind']} {seg['ref']}, starts {int(acc)}s, duration {seg['duration_s']}s)")
        acc += float(seg["duration_s"] or 0)
    if anim:
        sb.append(f"\nAnimatic: {anim}")
    board = build / "storyboard.md"
    D.atomic_write(board, "\n".join(sb) + "\n")
    ih = hashlib.sha256()
    for rel, data in [("bundle.json", (spec_dir / "bundle.json").read_bytes()),
                      ("spec.md", spec_text.encode()),
                      ("edl.json", json.dumps(edl, sort_keys=True).encode())]:
        ih.update(rel.encode()); ih.update(hashlib.sha256(data).hexdigest().encode())
    for cid, e in manifest.items():
        ih.update(cid.encode()); ih.update(e["sha256"].encode())
    ih = ih.hexdigest()
    dpath = build / "evidence" / "director-approval.json"
    if missing:
        D.atomic_write(dpath, json.dumps({"status": "incomplete", "missing_fields": missing, "input_sha256": ih}, indent=2))
        D.finish("director", build, False, {"missing_fields": missing}, [str(board)],
                 "director brief incomplete: " + ", ".join(missing), 2, resume=f"cvp make {spec_dir}")
    stored = json.loads(dpath.read_text()) if dpath.exists() else {}
    already = stored.get("status") == "approved" and stored.get("input_sha256") == ih
    if not getattr(D.ARGS, "director_approved", False) and not already:
        D.atomic_write(dpath, json.dumps({"status": "awaiting_approval", "input_sha256": ih}, indent=2))
        D.finish("director", build, False, {"storyboard": str(board), "animatic": anim}, [str(board)],
                 "awaiting director approval (no render started)", 1,
                 resume=f"review {board}, then: cvp make {spec_dir} --director-approved")
    D.atomic_write(dpath, json.dumps({"status": "approved", "input_sha256": ih}, indent=2))
    D.receipt("director", build, True, {"approved": True, "animatic": anim}, [str(board)], resume=f"cvp make {spec_dir}")
    # TTS/narration resolution per segment
    narr_by_seg = {}
    audio_dir = build / "audio"; audio_dir.mkdir(parents=True, exist_ok=True)
    per = {e.get("segment"): e for e in (bundle.get("audio", {}).get("narration", {}) or {}).get("per_segment", [])}
    for seg in edl["segments"]:
        entry = per.get(seg["segId"], {})
        wav = None
        if entry.get("file"):
            srcp = bundle_path(entry["file"], spec_dir)
            wav = audio_dir / f"{seg['segId']}.wav"
            shutil.copy(srcp, wav)
        elif seg["kind"] == "generated" and (bundle.get("audio", {}).get("narration", {}) or {}).get("mode", "tts") == "tts":
            sf = spec_dir / "scenes" / f"{seg['ref']}.txt"
            if sf.exists():
                txt = audio_dir / f"{seg['segId']}.txt"; txt.write_text(D.strip_tags(sf.read_text()))
                wav = audio_dir / f"{seg['segId']}.wav"
                r = D.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                           "-i", f"flite=textfile={txt}:voice=slt", str(wav)], timeout=600)
                if r.returncode != 0:
                    D.finish("tts", build, False, {"segment": seg["segId"]}, [], "TTS failed", 1, resume=f"cvp make {spec_dir}")
        narr_by_seg[seg["segId"]] = wav
        if wav:
            d = D.probe_duration(wav)
            if seg["kind"] == "generated" and d:
                seg["duration_s"] = float(max(seg["duration_s"] or 0, math.ceil(d + 1.5))) if d > (seg["duration_s"] or 0) else seg["duration_s"]
    D.progress("[render] capture generated + overlays")
    gen_assets = [{"kind": "generated", "id": s["ref"], "seconds": s["duration_s"]} for s in edl["segments"] if s["kind"] == "generated"]
    bcfg = dict(cfg); bcfg["assets"] = gen_assets
    # copy raw files into build/raw for executor relative resolution
    for c in bundle.get("catalog", []):
        rp = bundle_path(c["file"], spec_dir)
        dst = build / "raw" / rp.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rp.resolve() != dst.resolve():
            shutil.copy(rp, dst)
    # seed custom scene html into build
    for s in edl["segments"]:
        if s["kind"] == "generated":
            src_html = spec_dir / "scenes" / f"{s['ref']}.html"
            if src_html.exists():
                dst = build / "html" / f"{s['ref']}.html"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(src_html, dst)
    D.atomic_write(build / "pipeline.json", json.dumps(bcfg, indent=2))
    method = getattr(D.ARGS, "capture", None) or cfg.get("capture_method") or ("parallel" if len(gen_assets) > 1 else "screenshot")
    if gen_assets:
        ok, cerr = D.stage_capture(build, bcfg, gen_assets, method, spec_dir=spec_dir)
        if not ok:
            D.finish("capture", build, False, {}, [], cerr or "capture failed", 1, resume=f"cvp make {spec_dir}")
    overlays_cap = stage_capture_overlays(spec_dir, build, cfg, bundle, edl) if edl.get("overlays") else {}
    # encode generated clips (hash-verified)
    if gen_assets:
        ok, eerr = D.stage_encode(build, bcfg, gen_assets)
        if not ok:
            D.finish("encode", build, False, {}, [], eerr, 1, resume=f"cvp make {spec_dir}")
    D.progress("[render] EDL render")
    pre, seg_starts = stage_edl_render(spec_dir, build, cfg, bundle, edl, narr_by_seg, overlays_cap)
    D.progress("[audio] music + loudnorm")
    ok, aerr, audio_info = D.stage_audio_finish(build, bcfg, pre, spec_dir)
    master = build / cfg["output"]
    if not ok:
        D.finish("audio", build, False, audio_info, [], aerr, 1, resume=f"cvp make {spec_dir}")
    D.receipt("audio", build, True, audio_info, [str(master)], resume=f"cvp make {spec_dir}")
    # deliverables: captions (transcript for raw segs + script for generated), metadata, thumbnail
    caps_path = _bundle_captions(spec_dir, build, bundle, edl, manifest, seg_starts)
    meta_path = _bundle_metadata(spec_dir, build, cfg, bundle, edl, seg_starts)
    # thumbnail via legacy helper shape: pseudo-assets from EDL
    pseudo = [{"kind": s["kind"], "id": s["ref"], "file": s["ref"], "seconds": s["duration_s"]} for s in edl["segments"]]
    effs = [s["duration_s"] for s in edl["segments"]]
    ok, terr = D.stage_thumbnail(build, bcfg, master, spec, assets=pseudo, eff_seconds=effs)
    if not ok:
        D.finish("thumbnail", build, False, {}, [], terr, 1, resume=f"cvp make {spec_dir}")
    D.receipt("deliverables", build, True, {}, [str(caps_path), str(meta_path)], resume=f"cvp make {spec_dir}")
    checks = D.container_checks(build, bcfg, master)
    if not checks["ok"]:
        D.finish("accept", build, False, checks, [], "container/loudness checks failed", 1, resume=f"cvp make {spec_dir}")
    checks["edl_total_frames"] = total_frames
    D.receipt("accept", build, True, checks, [str(master)], resume=f"cvp publish {build}")
    pack = {"files": {}, "created_by": "make(bundle) " + str(spec_dir), "extras": {"edl": str(edl_path) if edl_path.exists() else "auto-drafted", "animatic": anim}}
    for label, pp in [("master", master), ("thumbnail", build / cfg.get("deliverables", {}).get("thumbnail", "thumbnail.png")),
                      ("captions", caps_path), ("metadata", meta_path)]:
        pack["files"][label] = {"path": str(pp), "sha256": D.sha(pp)}
    D.atomic_write(build / "evidence" / "preview-pack.json", json.dumps(pack, indent=2))
    D.receipt("make", build, True, {"preview_pack": str(build / "evidence/preview-pack.json")},
              [v["path"] for v in pack["files"].values()], resume=f"cvp publish {build}")
    print(f"PREVIEW PACK READY — verify it, then: cvp publish {build}", file=D.sys.stderr)


def bundle_cfg(bundle):
    assets = []
    for seg in bundle.get("timeline", []):
        if seg["kind"] == "generated":
            assets.append({"id": seg["ref"], "seconds": seg.get("seconds", 5)})
        else:
            assets.append({"file": seg["ref"], "source": "raw"})
    narr = []
    per = {e.get("segment"): e for e in (bundle.get("audio", {}).get("narration", {}) or {}).get("per_segment", [])}
    for seg in bundle.get("timeline", []):
        e = per.get(seg["segment"], {})
        narr.append(e.get("file", "") if e.get("file") else "")
    return {
        "width": bundle.get("width", 1280), "height": bundle.get("height", 720),
        "fps": bundle.get("fps", 24), "seconds": 5, "output": bundle.get("output", "video.mp4"),
        "title": bundle.get("title"), "assets": assets, "narration": narr,
        "music": (bundle.get("audio", {}).get("music", {}) or {}).get("file"),
        "audio": {"narration": True, "target_lufs": (bundle.get("audio", {}) or {}).get("target_lufs", -14)},
        "deliverables": bundle.get("deliverables", {"thumbnail": "thumbnail.png", "metadata": "metadata.md", "required": True}),
        "capture_method": bundle.get("capture_method"),
    }


def _bundle_cfg(bundle):
    return D.normalized_config(bundle_cfg(bundle))


def _bundle_captions(spec_dir, build, bundle, edl, manifest, seg_starts):
    def ts(sec):
        ms = int(round(sec * 1000))
        h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    cues = []
    for i, seg in enumerate(edl["segments"]):
        start0 = seg_starts[i]
        dur = float(seg["duration_s"] or 0)
        if seg["kind"] == "raw":
            tr = manifest.get(seg["ref"], {}).get("transcript", {})
            for s in tr.get("segments", []):
                cs = start0 + (s["start"] - seg["source_in"])
                ce = start0 + (s["end"] - seg["source_in"])
                if ce <= start0 or cs >= start0 + dur:
                    continue
                cs, ce = max(cs, start0), min(ce, start0 + dur)
                # ≤42 chars/line, ≤2 lines: split long text at word boundary
                txt = s["text"].strip()
                if len(txt) > 84:
                    mid = txt.rfind(" ", 0, 60)
                    txt = txt[:mid] if mid > 20 else txt[:84]
                cues.append((cs, ce, txt))
        else:
            sf = spec_dir / "scenes" / f"{seg['ref']}.txt"
            if sf.exists():
                text = D.strip_tags(sf.read_text())
                sents = [x.strip() for x in re.split(r"(?<=[.!])\s+", text) if x.strip()]
                tot = sum(len(s) for s in sents) or 1
                t = start0 + 0.3
                for s in sents:
                    d = max(0.6, dur * len(s) / tot)
                    cues.append((t, min(t + d, start0 + dur), s))
                    t += d
    cues.sort()
    out = build / "captions.srt"
    lines = []
    for n, (cs, ce, txt) in enumerate(cues, 1):
        if ce > cs:
            lines.append(f"{n}\n{ts(cs)} --> {ts(ce)}\n{txt}\n")
    out.write_text("\n".join(lines))
    return out


def _bundle_metadata(spec_dir, build, cfg, bundle, edl, seg_starts):
    title = bundle.get("title", "Video")
    lines = [f"# {title}", "", "## Description",
             D.strip_tags(D.parse_spec_md((spec_dir / "spec.md").read_text())["script"])[:400], "", "## Chapters"]
    chapters = []
    for i, seg in enumerate(edl["segments"]):
        label = seg["segId"].replace("_", " ").replace("-", " ").title()
        chapters.append([seg_starts[i], label, float(seg["duration_s"] or 0)])
    merged = []
    for st, label, d in chapters:
        if merged and d < 10 and st > 0:
            merged[-1][1] += " + " + label; merged[-1][2] += d
        else:
            merged.append([st, label, d])
    for st, label, _d in merged:
        total = int(math.floor(st + 0.5))
        lines.append(f"{total//60:02d}:{total%60:02d} {label}")
    srcs = []
    sm = re.search(r"^##\s+Source Links\s*$", (spec_dir / "spec.md").read_text(), re.M)
    if sm:
        for mm in re.finditer(r"^\[#\d+\]\s*(\S+)", (spec_dir / "spec.md").read_text()[sm.end():], re.M):
            srcs.append(mm.group(1))
    if srcs:
        lines += ["", "## Sources"] + [f"- {u}" for u in srcs]
    out = build / cfg.get("deliverables", {}).get("metadata", "metadata.md")
    D.atomic_write(out, "\n".join(lines) + "\n")
    return out
