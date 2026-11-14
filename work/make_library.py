"""Ghost library: raw Pavel FLAC -> GPT ghost filter -> trimmed mp3 + mouth envelope."""
import json, subprocess, wave, sys
from pathlib import Path
import numpy as np
RAW = Path('/home/claude/handoff/raw'); OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
FILT = 'rubberband=tempo=0.94:pitch=1.50:formant=shifted,highpass=f=145,equalizer=f=350:t=q:w=0.8:g=-3,equalizer=f=2800:t=q:w=1:g=1.5,loudnorm=I=-18:TP=-2:LRA=7'
SR, FPS = 44100, 24
lib = []
for f in sorted(RAW.glob('*.flac')):
    pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(f), '-af', FILT, '-ar', str(SR), '-ac', '1', '-f', 's16le', '-'], capture_output=True, check=True).stdout
    a = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    w = 441; r = np.sqrt(np.convolve(a * a, np.ones(w) / w, 'same'))
    on = np.where(r > 10 ** (-45 / 20))[0]
    a = a[max(0, on[0] - int(.12 * SR)):min(len(a), on[-1] + int(.25 * SR))]
    peak = float(np.abs(a).max())
    tmp = OUT / (f.stem + '.wav')
    with wave.open(str(tmp), 'wb') as wv:
        wv.setparams((1, 2, SR, 0, 'NONE', 'not compressed')); wv.writeframes((np.clip(a, -1, 1) * 32767).astype('<i2').tobytes())
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(tmp), '-c:a', 'libmp3lame', '-b:a', '96k', str(OUT / (f.stem + '.mp3'))], check=True)
    tmp.unlink()
    n = int(len(a) / SR * FPS); env = np.zeros(n)
    for k in range(n):
        j = round(k / FPS * SR); win = a[max(0, j - 600):j + 1200]; env[k] = np.sqrt(np.mean(win ** 2))
    env[env < .006] = 0
    ref = np.percentile(env[env > .006], 85); env = np.clip(env / ref, 0, 1) ** .7
    for k in range(1, n): env[k] = .75 * env[k] + .25 * env[k - 1]
    lib.append({'id': f.stem, 'dur': round(len(a) / SR, 3), 'env': ''.join(str(int(round(7 * v))) for v in env)})
    print(f.stem, round(len(a) / SR, 2), 'peak', round(peak, 3), 'raw', round(len(np.frombuffer(open(f, 'rb').read(), np.uint8)) / 1, 0))
(OUT / 'library.json').write_text(json.dumps({'fps': FPS, 'items': lib}, ensure_ascii=False, separators=(',', ':')))
