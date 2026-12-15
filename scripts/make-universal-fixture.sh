#!/bin/sh
# Regenerate examples/universal/assets/raw/interview.mp4 (gitignored fixture):
# testsrc2 video + flite speech, so ingest/transcription has real dialogue.
set -eu
cd "$(dirname "$0")/.."
OUT=examples/universal/assets/raw/interview.mp4
mkdir -p "$(dirname "$OUT")"
SPEECH=$(mktemp)
cat > "$SPEECH" <<'TXT'
The octopus tastes with its arms. A female carries about two thousand two hundred and forty suction cups along eight arms. Those suckers taste and smell whatever they touch. Reach into a dark crevice, and the octopus can identify a hidden crab by touch alone.
TXT
ffmpeg -y -loglevel error -f lavfi -i "flite=textfile=$SPEECH:voice=slt" -af "apad=whole_dur=13" /tmp/cvp-fixture-speech.wav
ffmpeg -y -loglevel error -f lavfi -i "testsrc2=size=1280x720:rate=24:duration=14" -i /tmp/cvp-fixture-speech.wav \
  -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p -c:a aac -shortest "$OUT"
echo "fixture written: $OUT"
ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT"
