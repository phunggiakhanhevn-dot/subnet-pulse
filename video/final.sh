#!/bin/bash
# concat rendered chunks + voice-over -> final mp4 (<15 MB)
set -e
cd "$(dirname "$0")"
OUT=subnet-pulse-demo.mp4
ls tmp/chunk_*.mkv | sort | sed "s#^#file '$PWD/#; s#\$#'#" > tmp/concat.txt
python3 - <<'PY'
import json, importlib.util, sys
sys.argv = ['x', 'info']
spec = importlib.util.spec_from_file_location('r', 'render.py'); r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
ins, filt = [], []
for i, s in enumerate(r.scenes):
    ms = int((s['start'] + s['lead']) * 1000)
    ins += ['-i', f"tmp/vo_{s['id']}.mp3"]; filt.append(f"[{i}:a]aresample=48000,adelay={ms}|{ms}[a{i}]")
n = len(r.scenes)
filt.append(''.join(f'[a{i}]' for i in range(n)) + f"amix=inputs={n}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,apad,atrim=0:{r.TOTAL:.3f}[aout]")
json.dump({'ins': ins, 'filt': ';'.join(filt), 'total': r.TOTAL}, open('tmp/audio.json', 'w'))
print('total', r.TOTAL)
PY
ARGS=$(python3 -c "import json;d=json.load(open('tmp/audio.json'));print(' '.join(d['ins']))")
FILT=$(python3 -c "import json;print(json.load(open('tmp/audio.json'))['filt'])")
ffmpeg -y -v error $ARGS -filter_complex "$FILT" -map "[aout]" -c:a pcm_s16le tmp/vo_full.wav
ffmpeg -y -v error -f concat -safe 0 -i tmp/concat.txt -i tmp/vo_full.wav -map 0:v -map 1:a \
  -c:v libx264 -preset slow -profile:v high -pix_fmt yuv420p -crf 20 -maxrate 850k -bufsize 1700k -g 60 \
  -c:a aac -b:a 160k -ar 48000 -movflags +faststart -shortest "$OUT"
ffprobe -v error -show_entries format=duration,size:stream=codec_name,width,height,r_frame_rate -of compact "$OUT"
ls -la "$OUT"
