import json, os, subprocess, sys
import numpy as np
from faster_whisper import WhisperModel
m = WhisperModel("medium", device="cpu", compute_type="int8", cpu_threads=4)
res = {}
for f in sorted(os.listdir(sys.argv[1])):
    if not f.endswith((".wav", ".mp3")): continue
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(sys.argv[1], f), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    segs, _ = m.transcribe(audio, language="ru", beam_size=5)
    res[f.rsplit(".",1)[0]] = " ".join(s.text.strip() for s in segs)
    print("TR", f, res[f.rsplit(".",1)[0]], flush=True)
json.dump(res, open("transcripts.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
