"""Offline preview of overlay.js: same geometry, cabinet reference as background, solid ghost."""
import sys, json, math, subprocess
from pathlib import Path
import numpy as np
from PIL import Image

live = Path(sys.argv[1]); sprites = Path(sys.argv[2]); out = Path(sys.argv[3])
ALPHA = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
FPS = 24; OW, OH = 1280, 720
bg = Image.open(live / 'cabinet-reference.png').convert('RGBA')
sheet = Image.open(sprites).convert('RGBA')
timing = json.load(open(live / 'timing.json'))
dur = timing['duration']; js, land = timing['jump_start'], timing['landing']
env = timing['envelope']

# visibility mask in 1920x1080 space (same as overlay.js clip)
vis = np.zeros((1080, 1920), np.uint8); vis[:580, :] = 255
vis[480:636, 778:1166] = 0      # laptop
vis[550:616, 1270:1400] = 0     # ashtray
vis_img = Image.fromarray(vis)

def smooth(v):
    v = max(0, min(1, v)); return v * v * (3 - 2 * v)

def pos(t):
    x, y, w, ang = 1110, 586, 375, 0.0
    if t < 3.15: y = 586 - 94 * smooth((t - .55) / 2.6)
    elif t < 4.6: y = 492
    elif t < 5.5: y = 492 - 55 * smooth((t - 4.6) / .9)
    elif t < js: y = 437
    elif t < land:
        u = (t - js) / (land - js)
        x = 1110 - 337.5 * smooth(u); y = 437 - 138 * smooth(u) - 190 * math.sin(math.pi * u)
        ang = -.12 * math.sin(math.pi * u)
    else:
        x = 772.5; y = 299 + math.sin((t - land) * 2) * 1.1
    return x, y, w, ang

def frame(t):
    x, y, w, ang = pos(t)
    level = round(7 * (env[min(int(t * 30), len(env) - 1)] or 0))
    blink = 1 if any(abs(t - v) < .12 for v in [3.75, 4.22, 12.4, 17.8, 22.5]) else 0
    cell = sheet.crop((level * 344, blink * 286, level * 344 + 344, blink * 286 + 286))
    h = w * 286 / 344
    cell = cell.resize((round(w), round(h)), Image.Resampling.LANCZOS)
    # pad so the pivot (w/2, 125) sits at the exact centre, then rotate about the centre
    pad = round(h - 250)  # extra top rows so pivot is centred vertically
    padded = Image.new('RGBA', (cell.width, cell.height + pad), (0, 0, 0, 0)); padded.paste(cell, (0, pad))
    side = int(math.hypot(padded.width, padded.height)) + 4
    sq = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    sq.paste(padded, ((side - padded.width) // 2, (side - padded.height) // 2))
    if ang: sq = sq.rotate(-math.degrees(ang), resample=Image.Resampling.BICUBIC)
    cell = sq
    if ALPHA < 1:
        a = np.array(cell); a[:, :, 3] = (a[:, :, 3] * ALPHA).astype(np.uint8); cell = Image.fromarray(a)
    cx, cy = x + w / 2, y + 125
    ox = round(cx - side / 2); oy = round(cy - side / 2)
    layer = Image.new('RGBA', bg.size, (0, 0, 0, 0)); layer.paste(cell, (ox, oy))
    la = np.array(layer); la[:, :, 3] = (la[:, :, 3].astype(int) * vis // 255).astype(np.uint8)
    im = bg.copy(); im.alpha_composite(Image.fromarray(la))
    return im.convert('RGB').resize((OW, OH), Image.Resampling.LANCZOS)

if __name__ == '__main__':
    n = math.floor(dur * FPS)
    tmp = out.with_suffix('.silent.mp4')
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{OW}x{OH}',
                          '-r', str(FPS), '-i', '-', '-i', str(live / 'greeting.wav'), '-map', '0:v', '-map', '1:a',
                          '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                          '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', str(out)], stdin=subprocess.PIPE)
    for k in range(n):
        p.stdin.write(frame(k / FPS).tobytes())
    p.stdin.close(); p.wait()
    print('done', out, n, 'frames')
