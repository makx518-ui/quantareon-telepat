"""Full ghost story (two branches) rendered into the CURRENT cabinet (user's screenshot of quantareon.com/ru).

Positions near the desk are defined in the 1920x1080 greeting-still coordinates (as in overlay.js) and mapped
into the live stage with the site's own home-mode numbers (cabinet-greeting.js).  Flight beats are in
screenshot coordinates.  Audio = latest greeting (live preview) + GPT's finished branch soundtracks.
usage: render_full.py SRC_OUTPUTS SPRITES SHOT OUT_DIR [--frames]"""
import sys, json, math, wave, subprocess
from pathlib import Path
import numpy as np, cv2
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geom

SRC = Path(sys.argv[1]); SPR = Path(sys.argv[2]); SHOT = Path(sys.argv[3]); OUT = Path(sys.argv[4])
ONLY_FRAMES = '--frames' in sys.argv
FPS, SR = 24, 44100
CROP = (1, 252, 1899, 1140)            # visible stage area in the screenshot
OW, OH = 1600, 748
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
FONTB = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'

def smooth(v):
    v = max(0.0, min(1.0, v)); return v * v * (3 - 2 * v)
def lerp(a, b, u): return a + (b - a) * u

# ---------------------------------------------------------------- audio
def read_wav(p):
    with wave.open(str(p), 'rb') as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768

live = json.load(open(SRC / 'ghost-live-preview/timing.json'))
old = json.load(open(SRC / 'ghost-two-endings-v2/timeline.json'))
branches = json.load(open(SRC / 'ghost-two-endings-v2/branches.json'))
new7_end = live['lines'][7]['end']; old7_end = old['lines'][7]['end']
DELTA = old7_end - new7_end                     # old timeline is this much later
CUT = new7_end + 0.4
greet = read_wav(SRC / 'ghost-live-preview/greeting.wav')

def extra_len(i):
    a = read_wav(SRC / f'ghost-two-endings-v2/extra-processed-{i}.wav')
    inds = np.flatnonzero(abs(a) > .005)
    return (min(len(a), inds[-1] + 3528) - max(0, inds[0] - 3528)) / SR

def pause_point(branch):
    if branch != 'donation': return None, 0.0
    st, i = [l for l in branches[branch]['lines'] if l[1] == 3][0]
    return st - DELTA + extra_len(3) + .45, 1.0

def shift(branch, t):
    ti, p = pause_point(branch)
    return t + p if ti is not None and t > ti else t

def build_audio(branch):
    mix_old = read_wav(SRC / f'ghost-two-endings-v2/{branch}.wav')
    a = greet[:round(CUT * SR)]
    b = mix_old[round((CUT + DELTA) * SR):]
    f = round(.03 * SR)
    a = a.copy(); b = b.copy()
    a[-f:] *= np.linspace(1, 0, f); b[:f] *= np.linspace(0, 1, f)
    out = np.concatenate([a[:-f], a[-f:] + b[:f], b[f:]])
    ti, p = pause_point(branch)
    if ti is not None:
        j = round(ti * SR); out = np.concatenate([out[:j], np.zeros(round(p * SR)), out[j:]])
    return out

def speech_windows(branch):
    w = [(l['start'], l['end']) for l in live['lines']]
    w += [(l['start'] - DELTA, l['end'] - DELTA) for l in old['lines'][8:]]
    for st, i in branches[branch]['lines']:
        w.append((shift(branch, st - DELTA), shift(branch, st - DELTA) + extra_len(i)))
    return w

def envelope(audio, wins, n):
    env = np.zeros(n)
    for k in range(n):
        t = k / FPS; j = round(t * SR)
        if not any(s - .05 <= t <= e + .05 for s, e in wins): continue
        win = audio[max(0, j - 600):j + 1200]
        env[k] = np.sqrt(np.mean(win ** 2)) if len(win) else 0
    ref = np.percentile(env[env > .006], 85)
    env = np.clip(env / ref, 0, 1) ** .7
    for k in range(1, n): env[k] = .75 * env[k] + .25 * env[k - 1]
    return env

# ---------------------------------------------------------------- images
shot = Image.open(SHOT).convert('RGBA')
sheet = Image.open(SPR).convert('RGBA')
import os
jar_src = Image.open(os.environ.get('JAR_FILE', str(SRC / 'ghost-main-visual-v2/jar-design.png'))).convert('RGBA')
JAR_SCALE = float(os.environ.get('JAR_SCALE', '0.37'))
K = geom.still_scale_shot()                     # still px -> screenshot px
SX0, SY0 = geom.still_to_shot(0, 0)
def S(x, y): return (SX0 + x * K, SY0 + y * K)  # still -> shot

# behind-the-desk visibility mask (shot coordinates), built in still coords then mapped
m = Image.new('L', (1920, 1080), 255); d = ImageDraw.Draw(m)
d.rectangle((0, 580, 1920, 1080), fill=0)                          # desk top edge
d.rectangle((778, 480, 1166, 640), fill=0)                         # laptop
d.ellipse((1264, 549, 1398, 573), fill=0); d.rectangle((1264, 561, 1398, 614), fill=0)   # ashtray
d.polygon([(1365, 539), (1430, 530), (1472, 497), (1475, 402), (1650, 402), (1650, 700), (1365, 700)], fill=0)  # cigar box
m = m.filter(__import__('PIL.ImageFilter', fromlist=['x']).GaussianBlur(1.2))
mask_desk = Image.new('L', shot.size, 0)
mask_desk.paste(Image.new('L', (shot.width, round(S(0, 580)[1])), 255), (0, 0))   # above desk line outside still
mask_desk.paste(m.resize((round(1920 * K), round(1080 * K)), Image.Resampling.LANCZOS), (round(SX0), round(SY0)))
mask_desk_np = np.array(mask_desk)
# left bookcase hides him as he slips away
BOOK_X = 468
mask_book = np.full((shot.height, shot.width), 255, np.uint8); mask_book[:, :BOOK_X] = 0

GW_SEAT = 375 * K                               # ghost width at the desk (shot px)
CELL_W, CELL_H = 344, 286

def ghost_img(width, level, blink, rot_deg=0.0, sx=1.0, sy=1.0):
    c = sheet.crop((level * CELL_W, blink * CELL_H, (level + 1) * CELL_W, (blink + 1) * CELL_H))
    w = max(2, round(width * sx)); h = max(2, round(width * CELL_H / CELL_W * sy))
    c = c.resize((w, h), Image.Resampling.LANCZOS)
    if rot_deg: c = c.rotate(rot_deg, Image.Resampling.BICUBIC, expand=True)
    return c

def place(layer, img, cx, cy):
    layer.paste(img, (round(cx - img.width / 2), round(cy - img.height / 2)), img)

def apply_mask(layer, mask_np):
    a = np.array(layer); a[:, :, 3] = (a[:, :, 3].astype(np.uint16) * mask_np // 255).astype(np.uint8)
    return Image.fromarray(a)

JW = GW_SEAT * JAR_SCALE; JH = JW * 600 / 480
jar_img = jar_src.resize((round(JW), round(JH)), Image.Resampling.LANCZOS)
JAR_FINAL = (1215 + (JAR_SCALE - .37) * 160, 648)          # still: centre x, bottom y (on the desk, in front of the ashtray)
JAR_RISE_X = 1236 + (JAR_SCALE - .37) * 160

# seated pose (still coords of sprite box: left, top, width 375)
def seat_center(): return S(772.5 + 187.5, 299 + 156)

def peek_pose(t):
    """Greeting: peek from the right, hop into the chair (overlay.js), returns still box."""
    x, y, ang = 1110, 586, 0.0
    js, land = live['jump_start'], live['landing']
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
    return x, y, ang

# ---------------------------------------------------------------- timeline
def times(branch):
    b = branches[branch]
    jar_start = old['jar_start'] - DELTA
    return dict(jar=jar_start, popup=b['payment_popup'] - DELTA, resp=b['response_start'] - DELTA,
                depart=shift(branch, b['departure'] - DELTA), impact=shift(branch, b['impact'] - DELTA),
                dur=shift(branch, b['duration'] - DELTA),
                H=(b['impact'] - b['departure']) - 13)

FONT_T = ImageFont.truetype(FONTB, 24); FONT_S = ImageFont.truetype(FONT, 18); FONT_M = ImageFont.truetype(FONT, 22)

def frame(t, branch, T, env):
    lvl = int(round(7 * env[min(len(env) - 1, round(t * FPS))]))
    ghost_layer = Image.new('RGBA', shot.size, (0, 0, 0, 0))
    jar_back = Image.new('RGBA', shot.size, (0, 0, 0, 0))
    front = Image.new('RGBA', shot.size, (0, 0, 0, 0))
    behind = True; book = False
    blinks = [3.75, 4.22, 12.4, 17.8, 22.5, 33.1, 38.0]
    jt = t - T['jar']; e = t - T['depart']; H = T['H']
    gx = gy = None; width = GW_SEAT; rot = 0.0; sx = sy = 1.0
    jar_state = None          # ('back'|'front', cx_still, bottom_still)
    arm = None; stars = None

    seat_cx, seat_cy = seat_center()
    if t < T['jar']:
        x, y, ang = peek_pose(t)
        gx, gy = S(x + 187.5, y + 125); rot = -math.degrees(ang)
        piv = True
    elif t < T['depart']:
        piv = False
        x, y, r = 772.5, 299 + math.sin((t - T['jar']) * 2) * .8, 0.0
        if 1 <= jt < 2.5:
            u = smooth((jt - 1) / 1.5); x += 40 * u; r = -13 * u; y += 15 * u
        elif 2.5 <= jt < 3.2:
            x += 40; r = -13; y += 15 + math.sin((jt - 2.5) * 4) * 4
        elif 3.2 <= jt < 4.2:
            u = smooth(jt - 3.2); x += 40; r = -13 * (1 - u); y += 15 + 200 * u
        elif 4.2 <= jt < 5:
            x += 40; y += 215
        elif 5 <= jt < 6.6:
            u = smooth((jt - 5) / 1.6); x += 40 * (1 - u); y += 215 * (1 - u); r = 5 * math.sin(math.pi * u)
        gx, gy = S(x + 187.5, y + 156); rot = r
        if jt >= 5:
            if jt < 6.6:
                u = smooth((jt - 5) / 1.6); jar_state = ('back', JAR_RISE_X, lerp(780, 545, u))
            elif jt < 7.2:
                u = smooth((jt - 6.6) / .6)
                jar_state = ('front', lerp(JAR_RISE_X, JAR_FINAL[0], u), lerp(545, JAR_FINAL[1], u))
            else:
                jar_state = ('front', JAR_FINAL[0], JAR_FINAL[1])
        blinks += [T['jar'] + v for v in (.45, 2.7, 8.6)] + [T['popup'] + v for v in (1, 1.45, 3.3, 4.4)]
        blinks += [T['resp'] + v for v in (3.0, 7.5, 12.0, 17.0)]
    else:
        piv = False
        blinks += [T['depart'] + v for v in (-.4, 2.8, 8.7)] + [T['depart'] + H + v for v in (12.06, 12.3, 14.5)]
        x, y, r = 772.5, 299 + math.sin(e * 2) * .8, 0.0
        if e < 2:            # stow the jar: lean, dip behind the desk
            u = smooth(e / 2); x += 40 * u; y += 200 * u; r = -9 * math.sin(math.pi * u)
            if e < .8:
                v = smooth(e / .8); jar_state = ('front', JAR_FINAL[0], lerp(JAR_FINAL[1], 545, v))
            else:
                v = smooth((e - .8) / 1.2); jar_state = ('back', lerp(JAR_FINAL[0], JAR_RISE_X, v), lerp(545, 800, v))
            gx, gy = S(x + 187.5, y + 156)
        elif e < 3:
            u = smooth(e - 2); x += 40 * (1 - u); y += 200 * (1 - u)
            gx, gy = S(x + 187.5, y + 156)
        elif e < 6:
            gx, gy = S(x + 187.5, y + 156)
        elif e < 6.8:        # float up out of the chair, above the laptop
            u = smooth((e - 6) / .8); gx, gy = S(960, lerp(455, 300, u))
        else:
            behind = False
            up_cx, up_cy = S(960, 300)
            big_cx, big_cy = seat_cx, seat_cy - .15 * GW_SEAT
            ceil_y = 386                        # underside of the ceiling band (shot)
            if e < 9:
                u = smooth((e - 6.8) / 2.2); width = lerp(GW_SEAT, 2 * GW_SEAT, u)
                gx, gy = lerp(up_cx, big_cx, u), lerp(up_cy, big_cy, u)
            elif e < 11 + H:
                width = 2 * GW_SEAT; gx = big_cx; gy = big_cy + 3 * math.sin((e - 9) * 2)
                rot = 3 * math.sin((e - 9) * 2)
            else:
                w_top = 1.12 * GW_SEAT; h_top = w_top * CELL_H / CELL_W
                top_cy = ceil_y + h_top * .5 - 6
                f = e - H
                if f < 13:
                    u = smooth((f - 11) / 2); width = lerp(2 * GW_SEAT, w_top, u)
                    gx = big_cx; gy = lerp(big_cy, top_cy, u); rot = -8 * math.sin(math.pi * u)
                elif f < 14:
                    u = f - 13; width = w_top; gx = big_cx
                    gy = top_cy + .18 * w_top * smooth(u); rot = 7 * math.sin(u * 14) * math.exp(-3 * u)
                    if u < .45: stars = (big_cx, ceil_y, 1 - u / .45)
                elif f < 16.5:
                    width = w_top; gx = big_cx; gy = top_cy + .18 * w_top + 2 * math.sin((f - 14) * 2)
                    rot = 5 * math.sin((f - 14) * 1.2)
                    if f < 16.3: arm = (f - 14, min(1, (f - 14) / .25, (16.3 - f) / .25))
                else:
                    u = smooth((f - 16.5) / 2.7); book = True
                    width = lerp(w_top, .94 * GW_SEAT, u)
                    gx = lerp(big_cx, 250, u); gy = lerp(top_cy + .18 * w_top, top_cy + .18 * w_top + 1.0 * w_top, u)
                    rot = 15 * math.sin(math.pi * u)

    blink = 1 if any(abs(t - b) < .12 for b in blinks) else 0
    if t < T['jar']:
        # pivot like overlay.js: rotate about (w/2, 125) of the 375-wide box
        g = ghost_img(width, lvl, blink)
        h = g.height; pad = round(h - 2 * 125 * K)
        p = Image.new('RGBA', (g.width, g.height + max(0, pad)), (0, 0, 0, 0)); p.paste(g, (0, max(0, pad)))
        if rot: p = p.rotate(rot, Image.Resampling.BICUBIC, expand=True)
        place(ghost_layer, p, gx, gy)
    else:
        g = ghost_img(width, lvl, blink, rot, sx, sy); place(ghost_layer, g, gx, gy)
    if arm is not None:
        u, fade = arm; size = width
        bx, by = gx - size / 2, gy - size * CELL_H / CELL_W / 2
        ad = ImageDraw.Draw(ghost_layer)
        dx = 3 * math.sin(u * 15) * size / 182; hx = bx + size * .64 + dx; hy = by + size * .12
        col = (180, 228, 246, int(235 * fade))
        ad.line([(bx + size * .83, by + size * .36), (bx + size * .91, by + size * .19), (hx, hy)], fill=col,
                width=max(3, round(size * .07)), joint='curve')
        rr = size * .06; ad.ellipse((hx - rr, hy - rr * .8, hx + rr, hy + rr * .8), fill=(200, 240, 252, int(245 * fade)))
    if behind:
        ghost_layer = apply_mask(ghost_layer, mask_desk_np)
    if book:
        ghost_layer = apply_mask(ghost_layer, mask_book)
    if jar_state:
        kind, jcx, jb = jar_state
        cx, by = S(jcx, jb)
        tgt = jar_back if kind == 'back' else front
        if kind == 'front' and abs(jb - JAR_FINAL[1]) < 1:
            sd = ImageDraw.Draw(tgt); sd.ellipse((cx - JW * .5, by - 5, cx + JW * .5, by + 3), fill=(0, 0, 0, 90))
        tgt.alpha_composite(jar_img, (round(cx - JW / 2), round(by - JH)))
        if kind == 'back': jar_back = apply_mask(jar_back, mask_desk_np)
    im = shot.copy()
    im.alpha_composite(jar_back); im.alpha_composite(ghost_layer); im.alpha_composite(front)
    if stars:
        cx, cy, a = stars; dd = ImageDraw.Draw(im); al = round(240 * a); L = GW_SEAT * .12
        for dx, dy in [(-1, -.5), (0, -.8), (1, -.5), (-.6, -.2), (.6, -.2)]:
            dd.line((cx + dx * L * .6, cy + dy * L * .6 + 4, cx + dx * L * 1.4, cy + dy * L * 1.4 + 4), fill=(255, 222, 130, al), width=3)
    # mock payment window (real payment comes later from the site)
    if T['popup'] <= t < T['resp'] or (branch == 'donation' and T['resp'] - .6 <= t < T['resp'] + 1.3):
        dd = ImageDraw.Draw(im)
        bx, by = 1330, 640
        dd.rounded_rectangle((bx, by, bx + 440, by + 230), radius=18, fill=(12, 20, 39, 245), outline=(212, 168, 78), width=2)
        dd.text((bx + 24, by + 20), 'Пожертвования (донаты)', font=FONT_T, fill='#ffe7a3')
        dd.text((bx + 24, by + 62), 'По СБП · Телефон: …', font=FONT_M, fill='white')
        dd.rounded_rectangle((bx + 24, by + 104, bx + 416, by + 150), radius=10, fill='#705628')
        dd.text((bx + 220, by + 127), 'Поддержать привидение', font=FONT_M, fill='white', anchor='mm')
        if branch == 'donation' and t >= T['resp'] - .6:
            dd.rounded_rectangle((bx + 24, by + 186, bx + 416, by + 222), radius=10, fill='#193f32')
            dd.text((bx + 220, by + 204), 'Оплата подтверждена', font=FONT_M, fill='white', anchor='mm')
        else:
            dd.text((bx + 24, by + 172), 'Макет · настоящая оплата будет с сайта', font=FONT_S, fill='#aab6cc')
    return im.crop(CROP).convert('RGB').resize((OW, OH), Image.Resampling.LANCZOS)

def run(branch):
    T = times(branch)
    audio = build_audio(branch)
    dur = math.floor(min(T['dur'], len(audio) / SR) * FPS) / FPS
    n = round(dur * FPS)
    env = envelope(audio, speech_windows(branch), n)
    OUT.mkdir(parents=True, exist_ok=True)
    if ONLY_FRAMES:
        return T, (lambda t: frame(t, branch, T, env))
    wav = OUT / f'{branch}.wav'
    with wave.open(str(wav), 'wb') as w:
        w.setparams((1, 2, SR, 0, 'NONE', 'not compressed'))
        w.writeframes((np.clip(audio[:round(dur * SR)], -1, 1) * 32767).astype('<i2').tobytes())
    mp4 = OUT / f'ghost-{branch}.mp4'
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{OW}x{OH}',
                          '-r', str(FPS), '-i', '-', '-i', str(wav), '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
                          '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k',
                          '-shortest', '-movflags', '+faststart', str(mp4)], stdin=subprocess.PIPE)
    for k in range(n): p.stdin.write(frame(k / FPS, branch, T, env).tobytes())
    p.stdin.close(); assert p.wait() == 0
    json.dump({k: round(v, 3) for k, v in T.items()}, open(OUT / f'{branch}-times.json', 'w'), indent=1)
    print(branch, 'done', n, 'frames', dur, 's', T)

if __name__ == '__main__' and not ONLY_FRAMES:
    for br in sys.argv[5:] or ['no-donation', 'donation']:
        if br.startswith('--'): continue
        run(br)
