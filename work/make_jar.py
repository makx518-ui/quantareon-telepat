"""Donation jar v3: bigger, readable label, golden lid with a coin slot, pile of coins. Output RGBA 480x600."""
import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

S = 4                                   # supersample
W, H = 480 * S, 600 * S
out = sys.argv[1]
im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
def R(*v): return tuple(round(x * S) for x in v)

GOLD = (226, 178, 82, 255); GOLD_L = (255, 226, 150, 255); GOLD_D = (150, 104, 40, 255)
CREAM = (255, 240, 196, 255); NAVY = (14, 24, 48, 250)

# glass body (slightly blue), soft rim
d.rounded_rectangle(R(28, 96, 452, 584), radius=70 * S, fill=(120, 185, 210, 70), outline=(214, 238, 240, 230), width=6 * S)
# coin pile inside (bottom)
coins = [(120, 548), (200, 556), (285, 552), (365, 546), (160, 528), (245, 532), (330, 526), (205, 508), (290, 506), (250, 486)]
for cx, cy in coins:
    d.ellipse(R(cx - 44, cy - 15, cx + 44, cy + 17), fill=(150, 92, 26, 255))
    d.ellipse(R(cx - 44, cy - 21, cx + 44, cy + 9), fill=(246, 192, 66, 255), outline=GOLD_L, width=3 * S)
    d.arc(R(cx - 30, cy - 16, cx + 30, cy + 4), 190, 340, fill=(255, 236, 170, 255), width=3 * S)
# glass bottom
d.ellipse(R(40, 560, 440, 592), outline=(220, 240, 238, 200), width=4 * S)
# golden lid with a coin slot
d.rounded_rectangle(R(52, 40, 428, 104), radius=16 * S, fill=GOLD, outline=GOLD_D, width=4 * S)
for y in (58, 74, 90):
    d.line(R(62, y, 418, y), fill=(196, 146, 60, 255), width=3 * S)
d.rounded_rectangle(R(64, 30, 416, 54), radius=12 * S, fill=GOLD_L, outline=GOLD_D, width=3 * S)
d.rounded_rectangle(R(170, 36, 310, 48), radius=6 * S, fill=(40, 26, 10, 255))         # slot
# a coin going into the slot
d.ellipse(R(212, 2, 268, 46), fill=(246, 192, 66, 255), outline=GOLD_L, width=3 * S)
d.ellipse(R(226, 14, 254, 36), outline=(200, 140, 40, 255), width=2 * S)

# big label: navy enamel with a double gold frame, almost the full width
d.rounded_rectangle(R(36, 150, 444, 470), radius=22 * S, fill=NAVY, outline=GOLD, width=7 * S)
d.rounded_rectangle(R(50, 164, 430, 456), radius=16 * S, outline=GOLD_D, width=3 * S)

def fit_text(text, font_path, box_w, box_h):
    size = 400
    while size > 10:
        f = ImageFont.truetype(font_path, size * S)
        b = f.getbbox(text)
        if b[2] - b[0] <= box_w * S and b[3] - b[1] <= box_h * S: return f
        size -= 2
    return f

def put(text, cx, cy, f, fill):
    tl = Image.new('RGBA', (W, H), (0, 0, 0, 0)); td = ImageDraw.Draw(tl)
    td.text((cx * S, cy * S), text, font=f, anchor='mm', fill=fill, stroke_width=3 * S, stroke_fill=(5, 10, 24, 255))
    im.alpha_composite(tl)

BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf'
f1 = fit_text('ДОНАТЫ', BOLD, 360, 118)
put('ДОНАТЫ', 240, 236, f1, CREAM)
f2 = ImageFont.truetype(BOLD, 50 * S)
d.line(R(80, 318, 176, 318), fill=GOLD, width=3 * S); d.line(R(304, 318, 400, 318), fill=GOLD, width=3 * S)
put('для', 240, 316, f2, GOLD_L)
f3 = fit_text('ПРИВИДЕНИЯ', BOLD, 366, 92)
put('ПРИВИДЕНИЯ', 240, 392, f3, CREAM)

# glass highlights over everything
hl = Image.new('RGBA', (W, H), (0, 0, 0, 0)); hd = ImageDraw.Draw(hl)
hd.rounded_rectangle(R(44, 120, 62, 540), radius=9 * S, fill=(255, 255, 255, 70))
hd.rounded_rectangle(R(420, 140, 432, 520), radius=6 * S, fill=(255, 255, 255, 45))
hl = hl.filter(ImageFilter.GaussianBlur(2 * S))
im.alpha_composite(hl)

im = im.resize((480, 600), Image.Resampling.LANCZOS)
im.save(out)
print('saved', out)
