Demo video for Subnet Pulse, reused from the longtail v2 capture / TTS / render pipeline.

1. `node capture.cjs` — Playwright + system Chrome, 3× screenshots of the live site and element boxes.
2. `vo.json` → `python3 tts2.py` — edge-tts (en-US-AndrewNeural, +7%).
3. `./render_all.sh` then `./final.sh` — 1080p30 film, muxed under 15 MB.

Every number in the voice-over was on the dashboard at capture time (block 9,641,587). The finished file is `subnet-pulse-demo.mp4` and is hosted at https://subnet-pulse.surge.sh/demo.mp4.
