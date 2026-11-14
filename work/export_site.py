"""Export everything the live layer needs into the site's /ghost/ folder."""
import sys, json, subprocess, shutil, wave
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.argv = ['x', '/home/claude/handoff/src/outputs', '/home/claude/handoff/work/sprites-solid.png',
            '/home/claude/handoff/work/shot.png', '/home/claude/handoff/out', '--frames']
import runpy
ns = runpy.run_path(str(Path(__file__).resolve().parent / 'render_full.py'))
DST = Path('/home/claude/quantareon-site/ghost'); DST.mkdir(exist_ok=True)
OUT = Path('/home/claude/handoff/out'); SR = 44100; FPS = 24

def read(p):
    with wave.open(str(p), 'rb') as w: return np.frombuffer(w.readframes(w.getnframes()), np.int16)

def mp3(samples, path):
    tmp = path.with_suffix('.wav')
    with wave.open(str(tmp), 'wb') as w:
        w.setparams((1, 2, SR, 0, 'NONE', 'not compressed')); w.writeframes(samples.astype('<i2').tobytes())
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(tmp), '-c:a', 'libmp3lame', '-b:a', '96k', str(path)], check=True)
    tmp.unlink()

T = {b: ns['times'](b) for b in ('no-donation', 'donation')}
popup, resp = T['no-donation']['popup'], T['no-donation']['resp']
assert abs(T['donation']['popup'] - popup) < 1e-6 and abs(T['donation']['resp'] - resp) < 1e-6
tail0 = resp - 0.6
nd, dn = read(OUT / 'no-donation.wav'), read(OUT / 'donation.wav')
assert np.array_equal(nd[:round(popup * SR)], dn[:round(popup * SR)]), 'common part differs'
assert np.abs(nd[round(popup * SR):round(tail0 * SR)]).max() < 30, 'wait is not silent'
HOLD = 3.5
assert np.abs(nd[:round(HOLD * SR)]).max() < 30, 'start is not silent'
mp3(nd[round(HOLD * SR):round(popup * SR)], DST / 'common.mp3')
mp3(nd[round(tail0 * SR):], DST / 'tail-no.mp3')
mp3(dn[round(tail0 * SR):], DST / 'tail-yes.mp3')

env = {}
for b, key in (('no-donation', 'no'), ('donation', 'yes')):
    a = ns['build_audio'](b); n = int(len(a) / SR * FPS)
    e = ns['envelope'](a, ns['speech_windows'](b), n)
    env[key] = ''.join(str(int(round(7 * v))) for v in e)

data = {
    'fps': FPS,
    'jumpStart': ns['live']['jump_start'], 'landing': ns['live']['landing'],
    'commonFrom': 3.5, 'jar': T['no-donation']['jar'], 'popup': popup, 'resp': resp, 'tail0': tail0,
    'no': {k: T['no-donation'][k] for k in ('depart', 'impact', 'dur', 'H')},
    'yes': {k: T['donation'][k] for k in ('depart', 'impact', 'dur', 'H')},
    'env': env,
}
(DST / 'ghost-data.json').write_text(json.dumps(data, separators=(',', ':')))
shutil.copy('/home/claude/handoff/work/sprites-solid.png', DST / 'sprites.png')
from PIL import Image
Image.open('/home/claude/handoff/work/jar-v3.png').resize((320, 400), Image.Resampling.LANCZOS).save(DST / 'jar.png', optimize=True)
for f in sorted(DST.iterdir()): print(f.name, f.stat().st_size)
print({k: v for k, v in data.items() if k != 'env'})
print('geometry K', ns['K'], 'S0', ns['SX0'], ns['SY0'])
