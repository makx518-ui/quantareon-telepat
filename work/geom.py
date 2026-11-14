"""Mapping from the 1920x1080 greeting-still coordinates to the screenshot of the live page."""
W, H = 1584, 993                       # stage design size
PULL = dict(ox=49.4697, oy=56.9688, s=0.408)   # home mode (ru.html)
STILL = dict(l=-5.7235, t=0.0, w=111.447)
# stage placement inside the user's 1920x1200 screenshot (fitted below)
STAGE_X, STAGE_Y, STAGE_W = 1.0, 252.0, 1898.0

def still_to_stage(x, y):
    iw = STILL['w'] / 100 * W
    k = iw / 1920
    px = STILL['l'] / 100 * W + x * k
    py = STILL['t'] / 100 * H + y * k
    ox, oy = PULL['ox'] / 100 * W, PULL['oy'] / 100 * H
    return ox + PULL['s'] * (px - ox), oy + PULL['s'] * (py - oy)

def still_scale():
    return STILL['w'] / 100 * W / 1920 * PULL['s']

def stage_to_shot(x, y):
    k = STAGE_W / W
    return STAGE_X + x * k, STAGE_Y + y * k

def still_to_shot(x, y):
    return stage_to_shot(*still_to_stage(x, y))

def still_scale_shot():
    return still_scale() * STAGE_W / W
