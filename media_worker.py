#!/usr/bin/env python3
"""Transcription worker — run under the ingest venv (faster-whisper).
Usage: media_worker.py <wav16k> [--model small] [--language en]
Prints one JSON document: {model, language, segments:[{start,end,text}], words:[...], rtf_hint}
"""
import argparse
import json
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("--model", default="small")
    ap.add_argument("--language", default=None)
    a = ap.parse_args()
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        print(json.dumps({"error": f"faster_whisper unavailable: {e}"}))
        return 1
    t0 = time.time()
    model = WhisperModel(a.model, device="cpu", compute_type="int8")
    # Feed waveform array directly: faster-whisper 1.2.1's av-based decode_audio
    # is incompatible with the installed PyAV (metadata_errors kwarg).
    import wave as _wave
    import numpy as _np
    with _wave.open(a.wav, "rb") as wf:
        frames = wf.readframes(wf.getnframes())
        audio = _np.frombuffer(frames, dtype=_np.int16).astype(_np.float32) / 32768.0
    segs, words = model.transcribe(audio, language=a.language, beam_size=1,
                                   word_timestamps=True, vad_filter=True)
    segments, all_words = [], []
    lang = a.language
    for s in segs:
        lang = lang or getattr(s, "language", None)
        segments.append({"start": round(float(s.start), 3), "end": round(float(s.end), 3),
                         "text": s.text.strip()})
        for w in (s.words or []):
            all_words.append({"word": w.word.strip(), "start": round(float(w.start), 3),
                              "end": round(float(w.end), 3)})
    audio_dur = segments[-1]["end"] if segments else 0.0
    print(json.dumps({
        "model": a.model, "language": lang,
        "segments": segments, "words": all_words,
        "elapsed_s": round(time.time() - t0, 2),
        "rtf": round((time.time() - t0) / audio_dur, 3) if audio_dur else None,
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
