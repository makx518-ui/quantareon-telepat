"""Preview: donation window -> the ghost waits for the transfer (shakes the jar, peeks in, speech bubble) -> thanks.
Built on render_full.py (same room, same ghost). Output: out/ghost-wait-preview.mp4"""
import sys, math, wave, subprocess, os
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.argv = ['x', '/home/claude/handoff/src/outputs', '/home/claude/handoff/work/sprites-solid.png',
            '/home/claude/handoff/work/shot.png', '/home/claude/handoff/out', '--frames']
sys.path.insert(0, str(Path(__file__).resolve().parent))
import runpy
ns = runpy.run_path(str(Path(__file__).resolve().parent / 'render_full.py'))
S, smooth, lerp = ns['S'], ns['smooth'], ns['lerp']
shot, K, GW = ns['shot'], ns['K'], 375
JW, JH, JAR_X, JAR_B = ns['JW'], ns['JH'], ns['JAR_FINAL'][0], ns['JAR_FINAL'][1]
jar_img = ns['jar_img']; mask = ns['mask_desk_np']
FPS, SR, OW, OH, CROP = 24, 44100, 1600, 748, (1, 252, 1899, 1140)
LIVE = Path('/home/claude/handoff/live'); OUT = Path('/home/claude/handoff/out')
boxes = [Image.open(LIVE / f'box{i}.png').convert('RGBA') for i in (1, 2, 3)]
BOX_XY = (1330, 520)
FB = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 26)
PHRASES = ['Ну что, перевёл?', 'Жду…', 'Банк не завис?', 'Жду-жду…']
CYCLE = 20.0

T1, T2 = 4.0, 44.0                    # step 1 -> step 2 (pressed «Поддержать»), money arrives
Tdon = ns['times']('donation'); a_don = ns['build_audio']('donation')
env_don = ns['envelope'](a_don, ns['speech_windows']('donation'), int(len(a_don) / SR * FPS))
TAIL0 = Tdon['resp'] - 0.6; TAIL_LEN = 9.0
DUR = T2 + TAIL_LEN

def wait_pose(w):
    """ghost (still coords) and jar state while waiting; w = seconds since the transfer window opened."""
    c = w % CYCLE; k = int(w // CYCLE)
    x, y, rot = 772.5, 299 + math.sin(w * 2) * .8, 3 * math.sin(w * .9)
    jx, jdy, jrot = 0.0, 0.0, 0.0
    if 7 <= c < 7.8:
        u = smooth((c - 7) / .8); x += 60 * u; rot = -14 * u; y += 10 * u
    elif 7.8 <= c < 9.3:
        s = c - 7.8; x += 60 + 3 * math.sin(s * 40); rot = -14; y += 10
        jdy = -22 * smooth(min(1, s / .2)) * smooth(min(1, (1.5 - s) / .2))
        jx = 9 * math.sin(s * 40); jrot = 10 * math.sin(s * 40 + 1)
    elif 9.3 <= c < 10.3:
        u = smooth(c - 9.3); x += 60 + 25 * u; rot = -14 - 10 * u; y += 10 + 15 * u
    elif 10.3 <= c < 11.5:
        u = smooth((c - 10.3) / 1.2); x += 85 * (1 - u); rot = -24 * (1 - u); y += 25 * (1 - u)
    bubble = None
    for st, idx in ((0.5, 2 * k), (13.0, 2 * k + 1)):
        if st <= c < st + 4:
            a = min(1, (c - st) / .3, (st + 4 - c) / .3)
            bubble = (PHRASES[idx % len(PHRASES)], a)
    blink = any(abs(c - b) < .12 for b in (2.5, 5.6, 12.2, 18.4))
    return x, y, rot, (jx, jdy, jrot), bubble, blink

def draw_bubble(im, text, a):
    if a <= 0: return
    hx, hy = S(1000, 300); bx, by = S(1150, 175)
    lay = Image.new('RGBA', im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    tb = d.textbbox((0, 0), text, font=FB); tw, th = tb[2] - tb[0], tb[3] - tb[1]
    w, h = tw + 36, th + 26
    x0, y0 = bx - w / 2, by - h / 2
    al = int(245 * a)
    d.polygon([(x0 + 26, y0 + h - 4), (x0 + 56, y0 + h - 4), (hx + 8, hy - 12)], fill=(255, 250, 238, al))
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=h / 2, fill=(255, 250, 238, al), outline=(150, 120, 60, al), width=2)
    d.text((x0 + 18 - tb[0], y0 + 13 - tb[1]), text, font=FB, fill=(40, 30, 60, int(255 * a)))
    im.alpha_composite(lay)

def frame(t):
    if t >= T2 + 1.0:                     # the thanks (donation tail), no old mock window
        tt = TAIL0 + (t - (T2 + 1.0)) + 0.6
        im = ns['frame'](tt, 'preview', Tdon, env_don).resize((OW, OH))
        im = im.convert('RGBA')
        if t < T2 + 3.0:
            bx = (BOX_XY[0] - CROP[0]) * OW / (CROP[2] - CROP[0]); by = (BOX_XY[1] - CROP[1]) * OH / (CROP[3] - CROP[1])
            b = boxes[2].resize((round(boxes[2].width * OW / 1898), round(boxes[2].height * OW / 1898)))
            im.alpha_composite(b, (round(bx), round(by)))
        return im.convert('RGB')
    im = shot.copy()
    w = t - T1 if t >= T1 else -1
    if w >= 0:
        x, y, rot, (jx, jdy, jrot), bubble, blink = wait_pose(w)
    else:
        x, y, rot, (jx, jdy, jrot), bubble, blink = 772.5, 299 + math.sin(t * 2) * .8, 0, (0, 0, 0), None, abs(t - 2.2) < .12
    g = ns['ghost_img'](GW * K, 0, 1 if blink else 0, rot)
    layer = Image.new('RGBA', shot.size, (0, 0, 0, 0))
    cx, cy = S(x + 187.5, y + 156)
    layer.paste(g, (round(cx - g.width / 2), round(cy - g.height / 2)), g)
    layer = ns['apply_mask'](layer, mask)
    im.alpha_composite(layer)
    # jar on the desk (front), lifted and shaken while he shakes it
    jcx, jby = S(JAR_X + jx, JAR_B + jdy)
    j = jar_img.rotate(jrot, Image.Resampling.BICUBIC, expand=True) if jrot else jar_img
    if abs(jdy) < 1:
        sd = ImageDraw.Draw(im); sd.ellipse((jcx - JW * .5, jby - 5, jcx + JW * .5, jby + 3), fill=(0, 0, 0, 90))
    im.alpha_composite(j, (round(jcx - j.width / 2), round(jby - JH - (j.height - JH) / 2)))
    if bubble: draw_bubble(im, *bubble)
    box = boxes[0] if t < T1 else (boxes[1] if t < T2 else boxes[2])
    im.alpha_composite(box, BOX_XY)
    return im.crop(CROP).convert('RGB').resize((OW, OH), Image.Resampling.LANCZOS)

def audio():
    n = round(DUR * SR); a = np.zeros(n)
    rng = np.random.default_rng(3)
    def jingle(st):
        for i in range(9):
            t0 = st + i * .15 + rng.uniform(-.03, .03); m = round(.35 * SR); tt = np.arange(m) / SR
            f = rng.uniform(2600, 5200); sig = (np.sin(2 * np.pi * f * tt) + .5 * np.sin(2 * np.pi * f * 1.51 * tt)) * np.exp(-tt * 18) * .06
            j = round(t0 * SR); a[j:j + m] += sig[:max(0, min(m, n - j))]
    w = 0.0
    while T1 + w < T2:
        c0 = T1 + w
        if c0 + 7.9 < T2: jingle(c0 + 7.9)
        w += CYCLE
    # payment arrived: soft chime, then the ghost's own thanks (donation tail)
    tt = np.arange(round(.5 * SR)) / SR; ch = .07 * np.sin(2 * np.pi * 990 * tt) * np.exp(-tt * 6)
    j = round(T2 * SR); a[j:j + len(ch)] += ch
    tail = a_don[round(TAIL0 * SR):round((TAIL0 + TAIL_LEN) * SR)]
    j = round((T2 + 1.0 - 0.6) * SR); a[j:j + len(tail)] += tail[:n - j]
    return np.clip(a, -1, 1)

if __name__ == '__main__':
    wav = OUT / 'wait.wav'
    with wave.open(str(wav), 'wb') as w:
        w.setparams((1, 2, SR, 0, 'NONE', 'not compressed')); w.writeframes((audio() * 32767).astype('<i2').tobytes())
    if '--check' in sys.argv:
        for t in [2, 8, 13, 15, 16, 25, 40, 45, 47.5, 50]:
            frame(t).save(f'/home/claude/handoff/frames/w_{t}.jpg')
        sys.exit()
    mp4 = OUT / 'ghost-wait-preview.mp4'
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{OW}x{OH}', '-r', str(FPS),
                          '-i', '-', '-i', str(wav), '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast',
                          '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', str(mp4)],
                         stdin=subprocess.PIPE)
    for k in range(round(DUR * FPS)): p.stdin.write(frame(k / FPS).tobytes())
    p.stdin.close(); assert p.wait() == 0; print('done', mp4, DUR)
