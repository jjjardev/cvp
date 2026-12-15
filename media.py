"""CVP ingest/media module — probe, transcribe, detect, index raw footage.

Stdlib + ffmpeg/ffprobe subprocesses; transcription via media_worker.py run
under the ingest venv python (faster-whisper, int8 CPU). See spec rev4
§3.3 (D65, D68)."""
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(cmd, timeout=600):
    try:
        return subprocess.run([str(x) for x in cmd], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", f"command not found: {cmd[0]} ({e})")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timed out: {cmd[0]}")


def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,width,height,r_frame_rate,channels,sample_rate",
             "-show_entries", "format=duration", "-of", "json", str(path)], timeout=120)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return None
    streams = d.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration_s": float(d.get("format", {}).get("duration") or 0),
        "has_video": v is not None, "has_audio": a is not None,
        "width": v.get("width") if v else None, "height": v.get("height") if v else None,
        "fps": v.get("r_frame_rate") if v else None,
        "audio_channels": a.get("channels") if a else None,
        "streams": streams,
    }


def detect_scenes(path, threshold=0.4, min_shot_s=1.0, proxy=None):
    src = str(proxy or path)
    r = run(["ffmpeg", "-hide_banner", "-i", src, "-filter:v",
             f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-"], timeout=900)
    times = []
    for m in re.finditer(r"pts_time:([0-9.]+)", r.stderr or ""):
        t = float(m.group(1))
        if not times or t - times[-1] >= min_shot_s:
            times.append(t)
    return times


def detect_silences(wav_path, noise_db=-50, min_silence_s=0.5):
    r = run(["ffmpeg", "-hide_banner", "-i", str(wav_path), "-af",
             f"silencedetect=noise={noise_db}dB:d={min_silence_s}", "-f", "null", "-"], timeout=600)
    out = []
    starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", r.stderr or "")]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", r.stderr or "")]
    for s, e in zip(starts, ends):
        out.append({"start": s, "end": e, "duration": round(e - s, 3)})
    return out


def make_proxy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
             "-vf", "scale='min(854,iw)':-2", "-an", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "28", str(dst)], timeout=1800)
    return r.returncode == 0 and dst.exists()


def extract_wav(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(dst)],
            timeout=900)
    return r.returncode == 0 and dst.exists()


def ingest_python():
    import os
    env = os.environ.get("CVP_INGEST_PYTHON")
    if env:
        return env
    venv = ROOT / ".venv-ingest" / "bin" / "python"
    return str(venv) if venv.exists() else sys.executable


def transcribe(wav_path, model="small", language=None, timeout=1800):
    """Run media_worker.py under the ingest python. Returns dict or None."""
    py = ingest_python()
    cmd = [py, str(ROOT / "media_worker.py"), str(wav_path), "--model", model]
    if language:
        cmd += ["--language", language]
    r = run(cmd, timeout=timeout)
    if r.returncode != 0:
        return {"error": (r.stderr or r.stdout)[-800:]}
    try:
        return json.loads(r.stdout)
    except Exception as e:
        return {"error": f"worker output unparseable: {e}"}


class MediaVault:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS files(
                id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE NOT NULL,
                sha256 TEXT, duration_s REAL, width INTEGER, height INTEGER);
            CREATE TABLE IF NOT EXISTS chunks(
                id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER NOT NULL,
                start_s REAL, end_s REAL, text TEXT NOT NULL);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
            END;
        """)
        self.db.commit()

    def close(self):
        self.db.close()

    def add_file(self, path, sha256, meta):
        self.db.execute("DELETE FROM chunks WHERE file_id IN (SELECT id FROM files WHERE path=?)", (path,))
        self.db.execute("DELETE FROM files WHERE path=?", (path,))
        cur = self.db.execute(
            "INSERT INTO files(path,sha256,duration_s,width,height) VALUES(?,?,?,?,?)",
            (path, sha256, meta.get("duration_s"), meta.get("width"), meta.get("height")))
        self.db.commit()
        return cur.lastrowid

    def add_chunks(self, file_id, chunks):
        for c in chunks:
            self.db.execute("INSERT INTO chunks(file_id,start_s,end_s,text) VALUES(?,?,?,?)",
                            (file_id, c["start"], c["end"], c["text"]))
        self.db.commit()

    def search(self, query, limit=5):
        terms = re.findall(r"[A-Za-z0-9']+", query)
        if not terms:
            return []
        match = " AND ".join(f'"{t}"' for t in terms)
        try:
            rows = self.db.execute(
                "SELECT c.file_id,c.start_s,c.end_s,c.text,f.path FROM chunks_fts "
                "JOIN chunks c ON c.id=chunks_fts.rowid JOIN files f ON f.id=c.file_id "
                "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?",
                (match, limit)).fetchall()
        except sqlite3.Error:
            return []
        return [dict(r) for r in rows]


def srt_from_segments(segments):
    def ts(sec):
        ms = int(round(sec * 1000))
        h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    out = []
    for i, seg in enumerate(segments, 1):
        out.append(f"{i}\n{ts(seg['start'])} --> {ts(seg['end'])}\n{seg['text'].strip()}\n")
    return "\n".join(out)
