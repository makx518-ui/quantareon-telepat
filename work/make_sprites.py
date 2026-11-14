"""Rebuild the talking sprite sheet with a clearly visible mouth.
Level 0 keeps the original smile; levels 1..7 get a drawn open mouth of growing size."""
import sys
from pathlib import Path
import numpy as np, cv2
from PIL import Image, ImageDraw

src = Path(sys.argv[1]); out = Path(sys.argv[2])
sheet = Image.open(src).convert('RGBA')
CW, CH = 344, 286
CX, TOP = 172.5, 101.5          # mouth centre x, top line y inside a cell
new = Image.new('RGBA', sheet.size, (0, 0, 0, 0))

for row in (0, 1):
    base = sheet.crop((0, row * CH, CW, (row + 1) * CH))
    # clean copy without the smile (for open-mouth frames)
    arr = np.array(base)
    mask = np.zeros(arr.shape[:2], np.uint8)
    reg = arr[96:113, 148:198, :3].astype(int)
    m = (reg.sum(-1) < 520).astype(np.uint8) * 255
    m = cv2.dilate(m, np.ones((5, 5), np.uint8))
    mask[96:113, 148:198] = m
    clean_rgb = cv2.inpaint(arr[:, :, :3], mask, 6, cv2.INPAINT_TELEA)
    clean = arr.copy(); clean[:, :, :3] = clean_rgb
    clean = Image.fromarray(clean)
    for lvl in range(8):
        if lvl == 0:
            cell = base.copy()
        else:
            cell = clean.copy()
            S = 6  # supersample for smooth edges
            w = 20 + 2.0 * lvl
            h = 4 + 2.4 * lvl
            lay = Image.new('RGBA', (CW * S, CH * S), (0, 0, 0, 0))
            d = ImageDraw.Draw(lay)
            x0, x1 = (CX - w / 2) * S, (CX + w / 2) * S
            y0, y1 = TOP * S, (TOP + h) * S
            # D-shaped cartoon mouth: flat-ish top, round bottom
            d.chord((x0, y0 - h * 0.35 * S, x1, y1), 0, 180, fill=(98, 26, 48, 255))
            d.rectangle((x0, y0 - 0.5 * S, x1, y0 + 0.6 * S), fill=(98, 26, 48, 255))
            if h > 7:  # pink tongue
                tw = w * 0.55
                d.chord(((CX - tw / 2) * S, (TOP + h * 0.45) * S, (CX + tw / 2) * S, (TOP + h * 1.05) * S),
                        180, 360, fill=(240, 92, 108, 255))
            # re-clip tongue to mouth shape
            mm = Image.new('L', lay.size, 0)
            dm = ImageDraw.Draw(mm)
            dm.chord((x0, y0 - h * 0.35 * S, x1, y1), 0, 180, fill=255)
            dm.rectangle((x0, y0 - 0.5 * S, x1, y0 + 0.6 * S), fill=255)
            a = np.minimum(np.array(lay)[:, :, 3], np.array(mm))
            la = np.array(lay); la[:, :, 3] = a; lay = Image.fromarray(la)
            # thin outline
            o = Image.new('RGBA', lay.size, (0, 0, 0, 0)); do = ImageDraw.Draw(o)
            do.chord((x0, y0 - h * 0.35 * S, x1, y1), 0, 180, outline=(84, 30, 52, 255), width=int(1.3 * S))
            oa = np.array(o); oa[:, :, 3] = np.minimum(oa[:, :, 3], np.where(np.arange(lay.size[1])[:, None] >= y0 - S, 255, 0)); o = Image.fromarray(oa.astype(np.uint8))
            lay.alpha_composite(o)
            lay = lay.resize((CW, CH), Image.Resampling.LANCZOS)
            cell.alpha_composite(lay)
        # make the body fully solid (no see-through), keep soft outer edge
        ca = np.array(cell)
        al = ca[:, :, 3].astype(float)
        body = cv2.dilate((al >= 128).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        al[~body] = 0                      # drop stray faint specks around the outline
        al[al >= 200] = 255                # solid body
        ca[:, :, 3] = al.astype(np.uint8)
        new.paste(Image.fromarray(ca), (lvl * CW, row * CH))

new.save(out)
print('saved', out, new.size)
