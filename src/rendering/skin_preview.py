"""Still previews of cube skins for the customization page.

A small software rasterizer draws an isometric cube (3x3 unless another size is asked for)
with numpy, evaluating the same
sticker patterns as the cube shader (Renderer._CUBE_FRAG) at time zero, so a preview looks
like the cube in game without needing the OpenGL context.
"""
import math

import numpy as np
import pygame

from src import cube_skins
from src.rubiks_cube import RubiksCube

# Facelet color indices shown on the preview (top, left, right faces; 9 each): a scrambled
# looking cube that shows every color
_FACELETS = [0, 5, 2, 1, 0, 4, 3, 0, 2,
             4, 4, 1, 5, 4, 0, 2, 3, 4,
             2, 1, 2, 3, 2, 5, 0, 2, 4]
_FACE_LIGHT = (1.0, 0.84, 0.68)   # top, left, right
_STICKER_HALF = 0.42              # sticker half size in cell units
_PATTERN_SCALE = 1.28             # cell units to the shader's plate units

_cache = {}


# ---------------------------------------------------------------- shader helpers (numpy)
def _fract(x):
    return x - np.floor(x)


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _step(edge, x):
    return (np.asarray(x) >= edge).astype(np.float64)


def _fill(d, aa):
    return 1.0 - _smoothstep(-aa, aa, d)


def _hash21(x, y):
    return _fract(np.sin(x * 127.1 + y * 311.7) * 43758.5453)


def _box2(px, py, bx, by):
    dx, dy = np.abs(px) - bx, np.abs(py) - by
    return np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0)


def _rrect(px, py, half, r):
    qx, qy = np.abs(px) - half + r, np.abs(py) - half + r
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


def _hsv2rgb(h, s, v):
    k = np.clip(np.abs(np.mod(h[:, None] * 6.0 + np.array([0.0, 4.0, 2.0]), 6.0) - 3.0) - 1.0, 0.0, 1.0)
    return v * (1.0 + (k - 1.0) * s)


def _wob(px, py, seed):
    return (np.sin(px * 7.1 + seed) * 0.5 + np.sin(py * 9.3 + px * 3.7 + seed * 1.7) * 0.35
            + np.sin((px - py) * 13.0 + seed * 2.3) * 0.2)


def _ell(px, py, cx, cy, rx, ry):
    return (np.hypot((px - cx) / rx, (py - cy) / ry) - 1.0) * min(rx, ry)


def _glyph_raw(ids, px, py):
    """Hieroglyphs (ankh, eye of Horus, scarab, feather, cobra, sun disk), like glyph() in the shader."""
    r = np.hypot
    ankh = np.minimum(np.abs(r(px, py - 0.17) - 0.09) - 0.04,
                      np.minimum(_box2(px, py + 0.1, 0.04, 0.2), _box2(px, py, 0.15, 0.04)))
    a = np.abs(py) - 0.13 * np.maximum(0.0, 1.0 - px * px / 0.09)
    outline = np.maximum(np.abs(a) - 0.027, np.abs(px) - 0.31)
    eye = np.minimum(np.minimum(outline, r(px - 0.03, py) - 0.065),
                     np.minimum(_box2(px, py - 0.22, 0.3, 0.027),
                                np.minimum(_box2(px - 0.12, py + 0.2, 0.027, 0.065),
                                           np.abs(r(px + 0.08, py + 0.24) - 0.045) - 0.022)))
    body = np.maximum(_ell(px, py, 0.0, -0.03, 0.15, 0.19), 0.012 - np.abs(px))
    head = _ell(px, py, 0.0, 0.2, 0.09, 0.05)
    qx = np.abs(px) - 0.2
    legs = np.minimum(_box2(qx, py + 0.1, 0.07, 0.016),
                      np.minimum(_box2(qx, py + 0.01, 0.07, 0.016), _box2(qx, py - 0.08, 0.07, 0.016)))
    scarab = np.minimum(np.minimum(body, head), legs)
    feather = np.minimum(np.abs(_ell(px, py, 0.0, 0.05, 0.13, 0.25)) - 0.022, _box2(px, py + 0.02, 0.02, 0.3))
    hood = np.maximum(_ell(px, py, 0.0, 0.12, 0.14, 0.17), 0.022 - r(px - 0.05, py - 0.2))
    tail = np.maximum(np.abs(px - 0.07 * np.sin(py * 16.0)) - 0.045, np.maximum(py, -py - 0.3))
    cobra = np.minimum(hood, tail)
    sun = np.minimum(np.abs(r(px, py) - 0.26) - 0.038, r(px, py) - 0.075)
    out = sun
    for i, shape in enumerate((ankh, eye, scarab, feather, cobra)):
        out = np.where(ids == i, shape, out)
    return out


def _glyph(ids, px, py):
    return _glyph_raw(ids, px * 0.72, py * 0.72) / 0.72


def _mix(a, b, t):
    return a + (b - a) * t[:, None]


def _ink_for(base, light, dark):
    """Light ink on dark sticker colors, dark ink on light ones, like inkFor() in the shader."""
    light = np.broadcast_to(np.asarray(light, dtype=np.float64), base.shape)
    dark = np.broadcast_to(np.asarray(dark, dtype=np.float64), base.shape)
    return _mix(light, dark, (base @ np.array([0.299, 0.587, 0.114]) >= 0.62).astype(np.float64))


def _rot2(x, y, a):
    c, s = np.cos(a), np.sin(a)
    return x * c - y * s, x * s + y * c


def _heart(x, y):
    x = np.abs(x)
    far = np.hypot(x - 0.25, y - 0.75) - 0.353553
    m = 0.5 * np.maximum(x + y, 0.0)
    near = np.sqrt(np.minimum(x * x + (y - 1.0) ** 2, (x - m) ** 2 + (y - m) ** 2)) * np.sign(x - y)
    return np.where(x + y > 1.0, far, near)


def _star5(x, y, r, rf):
    k1x, k1y = 0.809017, -0.587785
    k2x, k2y = -k1x, k1y
    x = np.abs(x)
    d = 2.0 * np.maximum(k1x * x + k1y * y, 0.0)
    x, y = x - d * k1x, y - d * k1y
    d = 2.0 * np.maximum(k2x * x + k2y * y, 0.0)
    x, y = x - d * k2x, y - d * k2y
    x = np.abs(x)
    y = y - r
    bax, bay = rf * -k1y, rf * k1x - 1.0
    h = np.clip((x * bax + y * bay) / (bax * bax + bay * bay), 0.0, r)
    return np.hypot(x - bax * h, y - bay * h) * np.sign(y * bax - x * bay)


def _suit(ids, x, y):
    """Star, spade, heart, diamond, club, crescent moon, like suit() in the shader."""
    star = _star5(x, y - 0.02, 0.3, 0.45)
    spade = np.minimum(_heart(x / 0.4, (0.17 - y) / 0.4) * 0.4,
                       np.minimum(_box2(x, y + 0.22, 0.028, 0.09), _box2(x, y + 0.3, 0.09, 0.024)))
    heart = _heart(x / 0.46, (y + 0.25) / 0.46) * 0.46
    diamond = (np.abs(x) * 0.3 + np.abs(y) * 0.21 - 0.063) / 0.3662
    leaves = np.minimum(np.hypot(x, y - 0.11) - 0.105,
                        np.minimum(np.hypot(x + 0.12, y + 0.05) - 0.105, np.hypot(x - 0.12, y + 0.05) - 0.105))
    club = np.minimum(np.minimum(leaves, np.hypot(x, y) - 0.07),
                      np.minimum(_box2(x, y + 0.17, 0.028, 0.1), _box2(x, y + 0.27, 0.09, 0.024)))
    moon = np.maximum(np.hypot(x, y) - 0.27, -(np.hypot(x - 0.12, y - 0.08) - 0.23))
    out = moon
    for i, shape in enumerate((star, spade, heart, diamond, club)):
        out = np.where(ids == i, shape, out)
    return out


_SEG_MASKS = np.array([63, 6, 91, 79, 102, 109, 125, 7, 127, 111])
# Segments a..g of a seven-segment digit: center and half extent (capsules), like sevenSeg() in the shader
_SEGMENTS = [((0.0, 0.08), (0.042, 0.0)), ((0.05, 0.04), (0.0, 0.034)), ((0.05, -0.04), (0.0, 0.034)),
             ((0.0, -0.08), (0.042, 0.0)), ((-0.05, -0.04), (0.0, 0.034)), ((-0.05, 0.04), (0.0, 0.034)),
             ((0.0, 0.0), (0.042, 0.0))]


def _seven_seg(v, x, y):
    """Distance to the lit segments and to every segment of digits v."""
    mask = _SEG_MASKS[np.clip(v, 0, 9).astype(int)]
    on = np.full(x.shape, 9.0)
    full = np.full(x.shape, 9.0)
    for i, ((cx, cy), (hx, hy)) in enumerate(_SEGMENTS):
        d = _box2(x - cx, y - cy, hx, hy) - 0.013
        full = np.minimum(full, d)
        on = np.where((mask >> i) & 1, np.minimum(on, d), on)
    return on, full


def _topo_height(x, y, seed):
    return (np.sin(x * 3.1 + seed) * 0.5 + np.sin(y * 2.7 + x * 1.3 + seed * 1.7) * 0.4
            + np.sin((x + y) * 4.3 + seed * 2.3) * 0.25)


def _voronoi_border(x, y, seed):
    """Distance to the nearest Voronoi border and the cell id, like voronoiBorder() in the shader."""
    nx, ny = np.floor(x), np.floor(y)
    fx, fy = x - nx, y - ny

    def point(gx, gy):
        ox = _hash21(nx + gx + seed, ny + gy + seed) * 0.8 + 0.1
        oy = _hash21(nx + gx + seed + 17.0, ny + gy + seed + 17.0) * 0.8 + 0.1
        return gx + ox - fx, gy + oy - fy

    md = np.full(x.shape, 8.0)
    mgx, mgy, mrx, mry = (np.zeros_like(x) for _ in range(4))
    for j in (-1, 0, 1):
        for i in (-1, 0, 1):
            rx, ry = point(float(i), float(j))
            d = rx * rx + ry * ry
            closer = d < md
            md = np.where(closer, d, md)
            mrx, mry = np.where(closer, rx, mrx), np.where(closer, ry, mry)
            mgx, mgy = np.where(closer, float(i), mgx), np.where(closer, float(j), mgy)
    md = np.full(x.shape, 8.0)
    for j in range(-2, 3):
        for i in range(-2, 3):
            rx, ry = point(mgx + i, mgy + j)
            ex, ey = rx - mrx, ry - mry
            el = np.hypot(ex, ey)
            ok = el * el > 0.00001
            border = ((mrx + rx) * 0.5 * ex + (mry + ry) * 0.5 * ey) / np.where(ok, el, 1.0)
            md = np.where(ok, np.minimum(md, border), md)
    return md, nx + mgx, ny + mgy


def _pattern(pid, px, py, base, ids, seed, accent, aa):
    """Sticker color and glow, like skinColor() in the cube shader (time 0, viewed head on)."""
    accent = np.asarray(accent, dtype=np.float64)
    emis = np.zeros_like(base)
    diff = base
    if pid == cube_skins.PATTERNS["stripes"]:
        u = (px + py) * 2.5
        diff = _mix(base, accent, _fill((np.abs(_fract(u) - 0.5) - 0.25) / 2.5, aa))
    elif pid == cube_skins.PATTERNS["checker"]:
        tx = np.abs(np.mod(px * 4.0 + 0.5, 2.0) - 1.0) - 0.5
        ty = np.abs(np.mod(py * 4.0 + 0.5, 2.0) - 1.0) - 0.5
        w = max(4.0 * aa, 1e-4)
        diff = _mix(base, accent, 0.5 + 0.5 * np.clip(tx / w, -1.0, 1.0) * np.clip(ty / w, -1.0, 1.0))
    elif pid == cube_skins.PATTERNS["dots"]:
        gx, gy = _fract(px * 3.0 + 0.5) - 0.5, _fract(py * 3.0 + 0.5) - 0.5
        diff = _mix(base, accent, _fill((np.hypot(gx, gy) - 0.28) / 3.0, aa))
    elif pid == cube_skins.PATTERNS["glyphs"]:
        fine = 1.0 - float(_smoothstep(0.4, 1.0, aa * 90.0))
        grain = 0.5 + (_hash21(np.floor(px * 90.0) + seed, np.floor(py * 90.0) + seed) - 0.5) * fine
        coarse = 0.5 + (_hash21(np.floor(px * 38.0) + seed * 1.9, np.floor(py * 38.0) + seed * 1.9) - 0.5) * fine
        stone = base * ((0.86 + 0.16 * grain + 0.14 * coarse) * (0.94 + 0.08 * _wob(px * 1.5, py * 1.5, seed)))[:, None]
        ripple = 1.0 + 0.045 * fine * np.sin((px * 0.45 + py) * 46.0 + _wob(px * 2.0, py * 2.0, seed) * 5.0)
        stone = stone * ripple[:, None]
        pale = np.broadcast_to(np.array([0.85, 0.72, 0.5]), stone.shape)
        stone = _mix(stone, pale, 0.25 * _smoothstep(0.35, 0.8, _wob(px * 2.7 + 5.0, py * 2.7 + 5.0, seed * 1.7) + 0.3))
        glint = np.where(_hash21(np.floor(px * 90.0) + seed * 3.3, np.floor(py * 90.0) + seed * 3.3) > 0.975, fine, 0.0)
        stone = stone + np.array([0.1, 0.09, 0.06]) * glint[:, None]
        pits = np.where(_hash21(np.floor(px * 55.0) + seed * 1.3, np.floor(py * 55.0) + seed * 1.3) > 0.985, 0.25 * fine, 0.0)
        stone = stone * (1.0 - pits)[:, None]
        chip = np.where(_hash21(np.floor(px * 18.0) + seed * 0.4, np.floor(py * 18.0) + seed * 0.4) >= 0.9, 0.03, 0.0)
        d = (_glyph(ids, px, py) + _wob(px * 3.0, py * 3.0, seed + ids) * 0.014 + chip * fine
             + (_hash21(np.floor(px * 45.0) + seed * 0.7, np.floor(py * 45.0) + seed * 0.7) - 0.5) * 0.016 * fine)
        inside = _fill(d, aa)
        edge = 1.0 - _smoothstep(0.0, 0.03, -d)
        wear = (0.5 + 0.5 * _wob(px * 3.4 + ids, py * 3.4 + ids, seed * 1.3)
                + (_hash21(np.floor(px * 40.0) + seed * 2.1, np.floor(py * 40.0) + seed * 2.1) - 0.5) * 0.5 * fine
                + (_hash21(np.floor(px * 90.0) + seed * 4.7, np.floor(py * 90.0) + seed * 4.7) - 0.5) * 0.3 * fine
                + 0.22 * edge)
        speck = np.where(_hash21(np.floor(px * 70.0) + seed * 5.9, np.floor(py * 70.0) + seed * 5.9) >= 0.82, 0.45 * fine, 0.0)
        paint = (1.0 - _smoothstep(0.66, 0.78, wear)) * (1.0 - speck)
        crack = (1.0 - _smoothstep(0.0, 0.09, np.abs(np.sin((px * 0.7 - py) * 35.0 + _wob(px * 4.0, py * 4.0, seed) * 6.0)))) * fine
        teal = np.array([0.09, 0.4, 0.41]) * (0.8 + 0.4 * grain)[:, None]
        teal = _mix(teal, np.broadcast_to(np.array([0.2, 0.5, 0.45]), teal.shape),
                    0.4 * (0.5 + 0.5 * _wob(px * 5.0, py * 5.0, seed * 0.9)))
        teal = teal * (1.0 - 0.45 * crack)[:, None]
        plaster = np.array([0.84, 0.79, 0.67]) * (0.9 + 0.2 * grain)[:, None]
        bare = _mix(stone * 0.6, plaster, 0.7 * edge)
        paint = paint * _fill(d + 0.009, aa)   # paint stays inside the carved edge, with a thin bare rim
        groove = _mix(bare, teal, paint)
        shadow = inside * (1.0 - _fill(_glyph(ids, px - 0.018, py + 0.018), aa))
        lit = inside * (1.0 - _fill(_glyph(ids, px + 0.018, py - 0.018), aa))
        groove = groove * ((1.0 - 0.55 * shadow) * (1.0 + 0.35 * lit))[:, None]
        diff = _mix(stone, groove, inside)
    elif pid == cube_skins.PATTERNS["neon"]:
        line = np.abs(_rrect(px, py, 0.36, 0.12))
        core = _fill(line - 0.025, aa)
        glow = np.exp(-line * 26.0)
        pulse = (0.78 + 0.22 * np.sin(seed))[:, None]
        diff = base * 0.06
        emis = (base * (core * 1.1 + glow * 0.55)[:, None] + (core * 0.35)[:, None]) * pulse
    elif pid == cube_skins.PATTERNS["psychedelic"]:
        wx = px + 0.1 * np.sin(py * 3.0 + seed)
        wy = py + 0.1 * np.cos(px * 3.0 + seed)
        swirl = 0.5 + 0.5 * np.sin((wx + wy) * 4.0 + seed)
        haze = 0.5 + 0.5 * np.sin(np.hypot(wx, wy) * 5.0 + seed * 0.7)
        light = base + (1.0 - base) * 0.4
        diff = base * 0.82 + (light - base * 0.82) * (0.35 * swirl + 0.3 * haze)[:, None]
    elif pid == cube_skins.PATTERNS["marble"]:
        n = _wob(px, py, seed)
        v = np.abs(np.sin((px * 2.0 + py) * 6.0 + n * 3.0))
        vein = 1.0 - _smoothstep(0.0, 0.18, v)
        vein_col = np.array(accent) if base.mean() >= 0.7 else np.array([0.98, 0.97, 0.94])
        diff = _mix(base, vein_col, vein * 0.95) * (0.92 + 0.08 * n)[:, None]
    elif pid == cube_skins.PATTERNS["lava"]:
        n = _wob(px, py, seed)
        crack = np.abs(np.sin(px * 8.0 + n * 4.0 + seed) * np.sin(py * 7.0 - n * 3.0 + seed * 0.7))
        glow = 1.0 - _smoothstep(0.0, 0.22, crack)
        pulse = 0.7 + 0.3 * np.sin(seed + n * 3.0)
        diff = accent * (0.8 + 0.4 * n)[:, None] + base * 0.12
        emis = base * (glow * pulse * 1.3)[:, None] + np.array([1.0, 0.9, 0.6]) * (glow ** 4 * 0.4 * pulse)[:, None]
    elif pid == cube_skins.PATTERNS["feathers"]:
        qx, qy = px * 4.5 + seed * 0.37, py * 4.5 + seed * 0.61
        d1 = np.full(qx.shape, 9.0)
        d2 = np.full(qx.shape, 9.0)
        lx, ly = np.zeros_like(qx), np.zeros_like(qx)
        cx1, cy1 = np.zeros_like(qx), np.zeros_like(qx)
        for j in (-1, 0, 1):
            cy = np.floor(qy) + j
            sh = 0.5 * np.mod(cy, 2.0)
            for i in (-1, 0, 1):
                cx = np.floor(qx - sh) + i + 0.5 + sh
                dx, dy = qx - cx, qy - (cy + 0.5)
                dist = np.hypot(dx, dy * 0.8)
                nearest = dist < d1
                second = ~nearest & (dist < d2)
                d2 = np.where(nearest, d1, np.where(second, dist, d2))
                lx, ly = np.where(nearest, dx, lx), np.where(nearest, dy, ly)
                cx1, cy1 = np.where(nearest, cx, cx1), np.where(nearest, cy + 0.5, cy1)
                d1 = np.where(nearest, dist, d1)
        h = _hash21(cx1, cy1)
        seam = 1.0 - _smoothstep(0.0, 0.14, d2 - d1)
        shaft = (1.0 - _smoothstep(0.02, 0.06, np.abs(lx))) * _smoothstep(-0.35, -0.1, ly)
        bar = 1.0 - _smoothstep(0.03, 0.09, np.abs(ly + np.abs(lx) * 0.7 - 0.12))
        f = base * ((0.7 + 0.35 * h) * (0.85 + 0.35 * (ly + 0.5)))[:, None]
        f = _mix(f, np.broadcast_to(accent, f.shape), 0.35 * bar + 0.45 * shaft)
        diff = f * (1.0 - 0.55 * seam)[:, None]
    elif pid == cube_skins.PATTERNS["holo"]:
        phase = np.array([0.0, 0.33, 0.67]) + ((px - py) * 0.9 + 1.6)[:, None]
        rainbow = 0.5 + 0.5 * np.cos(6.2832 * phase)
        diff = base + (rainbow - base) * 0.2
        s = _hash21(np.floor(px * 28.0) + seed, np.floor(py * 28.0) + seed)
        emis = np.repeat((np.where(s > 0.97, 0.5, 0.0) * 0.5)[:, None], 3, axis=1)
    elif pid == cube_skins.PATTERNS["static"]:
        n = _hash21(np.floor(px * 22.0) + seed, np.floor(py * 22.0) + seed)
        scan = 0.85 + 0.15 * np.sin(py * 90.0)
        diff = base * ((0.45 + 0.75 * n) * scan)[:, None]
        emis = base * (0.15 * n)[:, None]
    elif pid == cube_skins.PATTERNS["pixel"]:
        qx, qy = (px + 0.5) * 6.0, (py + 0.5) * 6.0
        lx, ly = _fract(qx) - 0.5, _fract(qy) - 0.5
        inner = _fill((np.maximum(np.abs(lx), np.abs(ly)) - 0.40) / 6.0, aa)
        bright = 0.78 + 0.3 * _hash21(np.floor(qx) + seed, np.floor(qy) + seed)
        diff = _mix(base * 0.35, base * bright[:, None], inner)
    elif pid == cube_skins.PATTERNS["gems"]:
        a = np.arctan2(py, px)
        sector = np.floor((a + 3.14159) / 0.785398)
        table = _fill(np.abs(px) + np.abs(py) - 0.22, aa)
        fb = 0.55 + 0.6 * _hash21(sector, ids * 3.1)
        fb = fb + (1.25 - fb) * table
        diff = base * fb[:, None]
    elif pid == cube_skins.PATTERNS["circuit"]:
        cx, cy = np.floor(px * 5.0 + 2.5), np.floor(py * 5.0 + 2.5)
        lx, ly = px * 5.0 + 2.5 - cx - 0.5, py * 5.0 + 2.5 - cy - 0.5
        er = _step(0.45, _hash21(cx + 0.5 + seed, cy + seed))
        el = _step(0.45, _hash21(cx - 0.5 + seed, cy + seed))
        eu = _step(0.45, _hash21(cx + seed, cy + 0.5 + seed))
        ed = _step(0.45, _hash21(cx + seed, cy - 0.5 + seed))
        d = np.full(px.shape, 9.0)
        for on, sx, sy, bx, by in ((er, 0.25, 0.0, 0.25, 0.0), (el, -0.25, 0.0, 0.25, 0.0),
                                   (eu, 0.0, 0.25, 0.0, 0.25), (ed, 0.0, -0.25, 0.0, 0.25)):
            d = np.minimum(d, 9.0 + (_box2(lx - sx, ly - sy, bx, by) - 9.0) * on)
        deg = er + el + eu + ed
        w = aa * 5.0
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 9.0))
        trace = _fill(d - 0.11, w)
        ends = _step(0.5, deg) * _step(deg, 1.5)
        r = np.hypot(lx, ly)
        pad = ends * _fill(r - 0.23, w)
        hole = ends * _fill(r - 0.09, w) * fine
        via = _step(2.5, deg) * _fill(r - 0.17, w)
        metal = 0.3 + (np.maximum(trace, via) - 0.3) * fine
        board = base * (0.26 + 0.06 * _hash21(np.floor(px * 60.0) + seed, np.floor(py * 60.0) + seed) * fine)[:, None]
        copper = (base + (1.0 - base) * 0.4) * 1.1
        diff = _mix(board, copper, metal)
        diff = _mix(diff, np.broadcast_to(accent, diff.shape), pad * fine)
        diff = _mix(diff, board * 0.4, hole)
        s = _fract((px - py) * 0.7 + _hash21(seed, 3.0))
        pulse = np.maximum(0.0, 1.0 - np.abs(s - 0.5) * 2.0) ** 10
        emis = base * (np.maximum(trace, via) * fine * pulse * 1.1)[:, None]
    elif pid == cube_skins.PATTERNS["cosmos"]:
        n1 = 0.5 + 0.5 * np.sin(px * 3.1 + seed) * np.sin(py * 2.6 - seed * 0.7)
        n2 = 0.5 + 0.5 * np.sin((px + py) * 4.7 + n1 * 3.0 + seed * 1.9)
        neb = _smoothstep(0.3, 0.95, n1 * 0.75 + n2 * 0.35)
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 40.0))
        scx, scy = np.floor(px * 40.0), np.floor(py * 40.0)
        h = _hash21(scx + seed, scy + seed)
        slx = _fract(px * 40.0) - 0.5 - (_hash21(scx + 3.1, scy + 3.1) - 0.5) * 0.6
        sly = _fract(py * 40.0) - 0.5 - (_hash21(scx + 7.7, scy + 7.7) - 0.5) * 0.6
        tw = 0.55 + 0.45 * np.sin(h * 50.0)
        small = _step(0.9, h) * np.exp(-(slx * slx + sly * sly) * 40.0) * tw * fine
        bcx, bcy = np.floor(px * 7.0), np.floor(py * 7.0)
        bh = _hash21(bcx + seed * 1.3, bcy + seed * 1.3)
        blx = _fract(px * 7.0) - 0.5 - (_hash21(bcx + 5.3, bcy + 5.3) - 0.5) * 0.5
        bly = _fract(py * 7.0) - 0.5 - (_hash21(bcx + 9.1, bcy + 9.1) - 0.5) * 0.5
        flare = (np.exp(-np.abs(blx) * 60.0) * np.exp(-np.abs(bly) * 10.0)
                 + np.exp(-np.abs(bly) * 60.0) * np.exp(-np.abs(blx) * 10.0))
        big = (_step(0.62, bh) * (np.exp(-(blx * blx + bly * bly) * 300.0) + 0.5 * flare)
               * (0.75 + 0.25 * np.sin(bh * 40.0)))
        diff = base * (0.06 + 0.3 * neb)[:, None]
        stars = (small + big)[:, None] * (1.0 + (base - 1.0) * 0.25)
        emis = base * (0.05 + 0.55 * neb * neb)[:, None] + stars
    elif pid == cube_skins.PATTERNS["topo"]:
        h = _topo_height(px, py, seed)
        e = 0.01
        gx = (_topo_height(px + e, py, seed) - h) / e
        gy = (_topo_height(px, py + e, seed) - h) / e
        v = h * 5.0
        slope = np.maximum(np.hypot(gx, gy) * 5.0, 0.01)
        dist = np.abs(_fract(v + 0.5) - 0.5) / slope
        major = _step(np.abs(np.mod(np.floor(v + 0.5), 5.0)), 0.5)
        wd = 0.006 + 0.006 * major
        line = (1.0 - _smoothstep(wd - aa, wd + aa, dist)) * (1.0 - _smoothstep(0.3, 0.8, aa * slope * 2.0))
        paper = base * (0.86 + 0.2 * _smoothstep(-0.8, 0.8, h))[:, None]
        ink = base * 0.3 + (accent - base * 0.3) * 0.5
        diff = _mix(paper, ink, line * (0.6 + 0.35 * major))
    elif pid == cube_skins.PATTERNS["blueprint"]:
        ink = _ink_for(base, base + (1.0 - base) * 0.82, base * 0.28)
        paper = base * 0.8
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 16.0))
        g1 = np.minimum(np.abs(_fract(px * 16.0 + 0.5) - 0.5), np.abs(_fract(py * 16.0 + 0.5) - 0.5)) / 16.0
        g2 = np.minimum(np.abs(_fract(px * 4.0 + 0.5) - 0.5), np.abs(_fract(py * 4.0 + 0.5) - 0.5)) / 4.0
        minor = (1.0 - _smoothstep(0.0, 0.0015 + aa, g1)) * fine
        major = 1.0 - _smoothstep(0.0, 0.0025 + aa, g2)
        r = np.hypot(px, py)
        dd = np.minimum(np.abs(r - 0.27), np.abs(r - 0.1))
        dd = np.minimum(dd, np.abs(np.hypot(np.abs(px) - 0.13, np.abs(py) - 0.13) - 0.035))
        dash = _step(0.4, _fract((px + py) * 14.0))
        centre = (np.minimum(np.abs(px), np.abs(py)) + (1.0 - dash) * 0.05
                  + _step(0.36, np.maximum(np.abs(px), np.abs(py))))
        dim = np.maximum(np.abs(py + 0.37), np.abs(px) - 0.27)
        dim = np.minimum(dim, np.maximum(np.abs(np.abs(px) - 0.27), np.abs(py + 0.37) - 0.035))
        draw = 1.0 - _smoothstep(0.006 - aa, 0.006 + aa, np.minimum(dd, dim))
        draw = np.maximum(draw, (1.0 - _smoothstep(0.003 - aa, 0.003 + aa, centre)) * 0.8)
        diff = _mix(paper, ink, np.maximum(np.maximum(minor * 0.22, major * 0.4), draw * 0.95))
    elif pid == cube_skins.PATTERNS["terrazzo"]:
        cx, cy = np.floor(px * 4.0 + 2.0), np.floor(py * 4.0 + 2.0)
        lx, ly = px * 4.0 + 2.0 - cx - 0.5, py * 4.0 + 2.0 - cy - 0.5

        def h_at(k):
            return _hash21(cx + k + seed, cy + k + seed)
        h = h_at(0.0)
        ox, oy = (h_at(1.3) - 0.5) * 0.16, (h_at(2.9) - 0.5) * 0.16
        rx, ry = _rot2(lx - ox, ly - oy, h * 6.2832)
        a = np.arctan2(ry, rx)
        sz = 0.14 + 0.16 * h_at(4.1)
        rad = sz * (1.0 + 0.25 * np.sin(a * 3.0 + h * 20.0) + 0.12 * np.sin(a * 5.0 + h * 9.0))
        d = (np.hypot(rx, ry * 1.4) - rad) / 4.0
        chip = _step(0.25, h_at(6.7)) * _fill(d, aa)
        k = h_at(5.7)
        chip_col = _hsv2rgb(h_at(8.3), 0.55, 0.85)
        chip_col = _mix(chip_col, np.broadcast_to([0.94, 0.93, 0.89], chip_col.shape), _step(k, 0.25))
        chip_col = _mix(chip_col, np.broadcast_to([0.14, 0.14, 0.15], chip_col.shape), _step(k, 0.4) * _step(0.25, k))
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 45.0))
        hs = _hash21(np.floor(px * 45.0) + seed * 1.7, np.floor(py * 45.0) + seed * 1.7)
        grain = _hash21(np.floor(px * 90.0) + seed, np.floor(py * 90.0) + seed)
        bg = (base + (1.0 - base) * 0.1) * (0.95 + 0.06 * grain * fine)[:, None]
        bg = _mix(bg, np.full(bg.shape, 0.15), _step(0.94, hs) * fine * 0.8)
        bg = _mix(bg, np.full(bg.shape, 0.97), _step(hs, 0.05) * fine * 0.8)
        diff = _mix(bg, chip_col, chip)
    elif pid == cube_skins.PATTERNS["carbon"]:
        qx, qy = px * 10.0, py * 10.0
        cx, cy = np.floor(qx), np.floor(qy)
        fx, fy = qx - cx, qy - cy
        direction = _step(2.0, np.mod(cx + cy, 4.0))
        across = fy + (fx - fy) * direction
        along = fx + (fy - fx) * direction
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 14.0))
        shape = np.sin(3.14159 * across) ** 0.6 * _smoothstep(0.0, 0.1, along) * _smoothstep(1.0, 0.9, along)
        tow = 0.62 + (shape - 0.62) * fine
        sheen = 0.55   # head on: no tow catches the light more than the other
        diff = base * (0.16 + 0.5 * tow * sheen)[:, None]
        emis = base * (0.12 * tow * sheen * sheen)[:, None]
    elif pid == cube_skins.PATTERNS["bubbles"]:
        col = np.floor(px * 6.0 + 3.0)
        hc = _hash21(col, seed)
        y = py * 6.0 + hc * 10.0
        cell = np.floor(y)
        lx, ly = _fract(px * 6.0 + 3.0) - 0.5, _fract(y) - 0.5
        hb = _hash21(cell + seed, col + seed)
        ox = (_hash21(cell + 3.3 + seed, col + seed) - 0.5) * 0.3 + 0.06 * np.sin(y * 2.0 + col)
        rad = 0.1 + 0.18 * _hash21(cell + 5.9 + seed, col + seed)
        present = _step(0.35, hb)
        w = aa * 6.0
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 10.0))
        d = np.hypot(lx - ox, ly) - rad
        inside = present * _fill(d, w) * fine
        rim = present * (1.0 - _smoothstep(0.0, 0.06 + w, np.abs(d))) * fine
        glint = present * _fill(np.hypot(lx - ox + 0.35 * rad, ly - 0.35 * rad) - rad * 0.28, w) * fine
        liquid = base * (0.72 + 0.35 * (py + 0.5))[:, None]
        fizz = _ink_for(base, base + (1.0 - base) * 0.7, base * 0.55)
        diff = _mix(liquid, base + (1.0 - base) * 0.35, inside * 0.4)
        diff = _mix(diff, fizz, rim * 0.85)
        emis = np.repeat((glint * 0.55)[:, None], 3, axis=1)
    elif pid == cube_skins.PATTERNS["filigree"]:
        qx, qy = np.abs(px), np.abs(py)
        d = np.abs(_rrect(px, py, 0.41, 0.08)) - 0.012
        d = np.minimum(d, np.abs(qx + qy - 0.25) - 0.012)
        d = np.minimum(d, np.abs(np.hypot(qx - 0.27, qy - 0.27) - 0.06) - 0.011)
        d = np.minimum(d, np.hypot(qx, qy - 0.33) - 0.024)
        d = np.minimum(d, np.hypot(qx - 0.33, qy) - 0.024)
        d = np.minimum(d, np.maximum(np.abs(qx - qy) - 0.011, np.maximum(qx + qy - 0.43, 0.27 - qx - qy)))
        gold = _fill(d, aa)
        edge = _fill(d - 0.018, aa)
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 60.0))
        nap = _hash21(np.floor(px * 120.0) + seed, np.floor(py * 120.0) + seed)
        velvet = base * (0.6 * (0.93 + 0.1 * nap * fine))[:, None]   # head on: no grazing sheen
        metal = accent * (0.75 + 0.45 * _smoothstep(-0.4, 0.4, px - py))[:, None]
        sector = np.floor((np.arctan2(py, px) + 3.14159) / 0.785398)
        jewel = _fill(np.abs(px) + np.abs(py) - 0.1, aa)
        facet = 0.7 + 0.6 * _hash21(sector, ids * 3.1)
        tw = np.maximum(0.0, np.sin(sector * 1.7 + seed)) ** 20
        diff = _mix(velvet, velvet * 0.35, edge * (1.0 - gold))
        diff = _mix(diff, metal, gold)
        diff = _mix(diff, (base + (1.0 - base) * 0.15) * facet[:, None], jewel)
        emis = (base * 0.35 + 0.5) * (tw * jewel)[:, None] + accent * (0.12 * gold * tw)[:, None]
    elif pid == cube_skins.PATTERNS["suits"]:
        ink = _ink_for(base, (0.97, 0.95, 0.9), (0.07, 0.07, 0.09))
        inside = _fill(_suit(ids, px, py), aa)
        shadow = _fill(_suit(ids, px - 0.014, py + 0.014), aa)
        border = _fill(np.abs(_rrect(px, py, 0.4, 0.07)) - 0.007, aa)
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 60.0))
        card = base * (0.96 + 0.06 * np.sin(px * 180.0) * np.sin(py * 180.0) * fine)[:, None]
        diff = _mix(card * (1.0 - 0.3 * shadow)[:, None], ink, np.maximum(inside, border * 0.55))
    elif pid == cube_skins.PATTERNS["confetti"]:
        cx, cy = np.floor(px * 4.0 + 2.0), np.floor(py * 4.0 + 2.0)
        lx, ly = px * 4.0 + 2.0 - cx - 0.5, py * 4.0 + 2.0 - cy - 0.5

        def h_at(k):
            return _hash21(cx + k + seed, cy + k + seed)
        h = h_at(0.0)
        ox, oy = (h_at(1.3) - 0.5) * 0.24, (h_at(3.7) - 0.5) * 0.24
        rx, ry = _rot2(lx - ox, ly - oy, h * 6.2832)
        flip = np.cos(h * 30.0)
        sx = np.maximum(np.abs(flip), 0.2)
        strip = _box2(rx / sx, ry, 0.25, 0.09) * sx
        disc = np.hypot(rx / sx, ry) * sx - 0.14
        d = (strip + (disc - strip) * _step(0.7, h_at(9.4))) / 4.0
        piece = _step(0.3, h_at(6.1)) * _fill(d, aa)
        foil = _step(0.85, h_at(4.8))
        paper = _mix(_hsv2rgb(h_at(4.4), 0.7, 1.0), np.broadcast_to([1.0, 0.8, 0.35], base.shape), foil)
        paper = paper * (0.7 + 0.3 * _step(0.0, flip))[:, None]
        diff = _mix(base, paper, piece)
        emis = np.array([1.0, 0.85, 0.5]) * (piece * foil * np.maximum(0.0, flip) ** 8 * 0.5)[:, None]
    elif pid == cube_skins.PATTERNS["waves"]:
        r = np.hypot(px, py)
        wave = np.abs(_fract(r * 9.0 + _hash21(seed, 1.0) * 3.0) - 0.5)
        w = aa * 9.0
        crest = 1.0 - _smoothstep(0.07 - w, 0.07 + w, wave)
        fade = 1.0 - _smoothstep(0.12, 0.56, r)
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 9.0))
        crest = (0.25 + (crest - 0.25) * fine) * fade
        mast = _fill(r - 0.05, aa)
        beat = 0.8 + 0.2 * np.sin(seed)
        diff = base * (0.38 + 0.2 * fade + crest * 0.35)[:, None]
        emis = base * ((crest * 1.1 + mast) * beat)[:, None] + (mast * 0.3)[:, None]
    elif pid == cube_skins.PATTERNS["stained_glass"]:
        md, cell_x, cell_y = _voronoi_border(px * 3.2 + seed * 0.37, py * 3.2 + seed * 0.61, seed)
        hc = _hash21(cell_x + seed, cell_y + seed)
        w = aa * 3.2
        lead = 1.0 - _smoothstep(0.035 - w, 0.035 + w, md)
        frame = _smoothstep(-aa, aa, np.maximum(np.abs(px), np.abs(py)) - 0.455)
        lead = np.maximum(lead, frame)
        glass = base * ((0.72 + 0.45 * hc) * (0.95 + 0.06 * _wob(px * 6.0, py * 6.0, seed)))[:, None]
        tint = _hsv2rgb(_hash21(cell_x + 3.3, cell_y + 3.3), 0.6, 1.0) * base.mean(axis=1)[:, None]
        glass = glass + (tint - glass) * 0.12
        metal = accent * (0.8 + 0.5 * _smoothstep(0.0, 0.035, md) * (1.0 - frame))[:, None]
        diff = _mix(glass * 0.55, metal, lead)
        emis = glass * ((0.28 + 0.3 * hc) * (1.0 - lead))[:, None]   # head on: fully lit from behind
    elif pid == cube_skins.PATTERNS["spiral"]:
        cx, cy = px - 0.03, py - 0.02
        r = np.maximum(np.hypot(cx, cy), 0.003)
        a = np.arctan2(cy, cx)
        s = (np.log(r) / 0.18 - a) / 6.2832
        f = _fract(s)
        dens = aa / (r * 0.18 * 6.2832)
        fine = 1.0 - _smoothstep(0.2, 0.6, dens)
        tube = 0.6 + (np.sin(3.14159 * f) ** 0.6 - 0.6) * fine
        suture = (1.0 - _smoothstep(0.0, 0.07, np.minimum(f, 1.0 - f))) * fine
        gfine = 1.0 - _smoothstep(0.2, 0.6, aa * 40.0 / (r * 6.2832))
        growth = (1.0 - _smoothstep(0.0, 0.35, np.abs(np.sin(a * 20.0 + s * 3.0)))) * gfine
        shell = base * ((0.5 + 0.6 * tube) * (1.0 - 0.12 * growth))[:, None]
        diff = _mix(shell, np.broadcast_to(accent, shell.shape), suture * 0.85)
    elif pid == cube_skins.PATTERNS["sunrise"]:
        horizon = -0.12
        dy = horizon - py
        below = _smoothstep(-aa, aa, dy)
        r = np.hypot(px, py - horizon)
        sun = _fill(r - 0.3, aa) * (1.0 - below)
        k = np.clip((py - horizon) / 0.3, 0.0, 1.0)
        edge = (0.5 - np.abs(_fract(k * 6.0) - 0.5)) / 6.0 * 0.3
        gap = np.maximum(0.0, 0.55 - k) * 0.07
        sun = sun * np.where(gap > 1e-4, _smoothstep(gap - aa, gap + aa, edge), 1.0)
        sun_col = base + (1.0 - base) * (0.35 * k)[:, None]
        sky = base * (0.12 + 0.25 * _smoothstep(0.5, 0.0, py - horizon))[:, None]
        halo = np.exp(-np.maximum(r - 0.3, 0.0) * 14.0) * (1.0 - below)
        g = np.maximum(dy, 1e-3)
        row_span = g * g / 0.9
        rows = ((1.0 - _smoothstep(0.004, 0.004 + aa, np.abs(_fract(0.9 / g + 0.5) - 0.5) * row_span))
                * _smoothstep(aa * 2.0, aa * 6.0, row_span))
        col_span = g / 0.95
        cols = ((1.0 - _smoothstep(0.004, 0.004 + aa, np.abs(_fract(px / col_span + 0.5) - 0.5) * col_span))
                * _smoothstep(aa * 2.0, aa * 6.0, col_span))
        grid = np.maximum(rows, cols) * below
        mist = (1.0 - _smoothstep(0.0, 0.12, dy)) * below
        diff = _mix(_mix(sky, sun_col, sun), base * 0.1, below)
        emis = sun_col * (sun * 0.45)[:, None] + base * (halo * 0.35 + grid * 0.95 + mist * 0.3)[:, None]
    elif pid == cube_skins.PATTERNS["digits"]:
        cx, cy = np.floor(px * 4.0 + 2.0), np.floor(py * 4.0 + 2.0)
        qx, qy = (_fract(px * 4.0 + 2.0) - 0.5) * 0.25, (_fract(py * 4.0 + 2.0) - 0.5) * 0.25
        qx = qx + qy * 0.18
        hc = _hash21(cx, seed)
        tick = np.floor(hc * 7.0)
        v = np.floor(_hash21(cx + seed + tick * 0.37, cy + seed + tick * 0.37) * 10.0)
        on, full = _seven_seg(v, qx, qy)
        lit, ghost = _fill(on, aa), _fill(full, aa)
        behind = _fract(hc - (3.5 - cy) / 4.0)
        glow = 0.35 + 0.65 * np.exp(-behind * 5.0)
        diff = _mix(base * 0.32, base * 0.5, ghost * 0.6)
        diff = _mix(diff, base + (1.0 - base) * 0.15, lit)
        emis = base * (lit * glow * 0.7)[:, None]
    elif pid == cube_skins.PATTERNS["zen"]:
        s1x, s1y = (_hash21(seed, 1.0) - 0.5) * 0.36, (_hash21(seed, 2.0) - 0.5) * 0.36
        r1 = 0.09 + 0.05 * _hash21(seed, 3.0)
        s2x, s2y = (_hash21(seed, 4.0) - 0.5) * 0.6, (_hash21(seed, 5.0) - 0.5) * 0.6
        r2 = 0.05 + 0.03 * _hash21(seed, 6.0)
        two = _step(0.5, _hash21(seed, 7.0)) * _step(r1 + r2 + 0.12, np.hypot(s2x - s1x, s2y - s1y))
        d1 = np.hypot(px - s1x, py - s1y) - r1
        d2 = 9.0 + (np.hypot(px - s2x, py - s2y) - r2 - 9.0) * two
        dst = np.minimum(d1, d2)
        ring = 0.06
        near = 1.0 - _smoothstep(0.15, 0.24, dst)
        phase = (py + (dst - py) * near) / ring
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa / ring * 1.2))
        groove = 0.5 + (0.5 * np.cos(phase * 6.2832)) * fine
        sh1 = np.hypot(px - s1x - 0.022, py - s1y + 0.026) - r1
        sh2 = 9.0 + (np.hypot(px - s2x - 0.022, py - s2y + 0.026) - r2 - 9.0) * two
        shadow = 1.0 - _smoothstep(0.0, 0.05, np.minimum(sh1, sh2))
        sand = base * ((0.74 + 0.34 * groove) * (1.0 - 0.3 * shadow))[:, None]
        first = d1 < d2
        sr = np.where(first, r1, r2)
        lx, ly = (px - np.where(first, s1x, s2x)) / sr, (py - np.where(first, s1y, s2y)) / sr
        lz = np.sqrt(np.maximum(0.0, 1.0 - lx * lx - ly * ly))
        light_dir = np.array([-0.5, 0.6, 0.7]) / np.linalg.norm([-0.5, 0.6, 0.7])
        light = np.clip((lx * light_dir[0] + ly * light_dir[1] + lz * light_dir[2])
                        / np.sqrt(lx * lx + ly * ly + lz * lz + 1e-9), 0.0, 1.0)
        stone = accent * (0.45 + 0.75 * light)[:, None] + (light ** 24 * 0.35)[:, None]
        diff = _mix(sand, stone, _fill(dst, aa))
    elif pid == cube_skins.PATTERNS["tiger"]:
        v = px * 4.2 + 0.35 * np.sin(py * 4.5 + seed) + 0.12 * np.sin(py * 10.0 + seed * 2.1) + seed * 0.13
        k = np.floor(v)
        hw = 0.3 * np.cos(py * 2.6 + k * 1.7 + seed) - 0.04 + 0.05 * np.sin(py * 9.0 + k * 2.3)
        wv = aa * 5.0
        stripe = 1.0 - _smoothstep(hw - wv, hw + wv, np.abs(_fract(v) - 0.5))
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 60.0))
        hair = _hash21(np.floor(px * 90.0) + seed, np.floor(py * 18.0 + px * 2.0) + seed)
        fur = base * (0.88 + 0.3 * (0.5 - np.abs(px)) + 0.12 * (hair - 0.5) * fine)[:, None]
        diff = _mix(fur, accent + (base * 0.15 - accent) * 0.3, stripe * 0.92)
    elif pid == cube_skins.PATTERNS["lunar"]:
        R = 0.42
        qx, qy = px / R, py / R
        disk = _fill(np.hypot(px, py) - R, aa)
        nz = np.sqrt(np.maximum(0.0, 1.0 - qx * qx - qy * qy))
        ph = (ids - 2.5) * 0.55 + 0.25 * np.sin(seed)
        lx, ly, lz = np.sin(ph), np.full(ph.shape, 0.25), np.cos(ph)
        ln = np.sqrt(lx * lx + ly * ly + lz * lz)
        lit = _smoothstep(-0.08, 0.12, (qx * lx + qy * ly + nz * lz) / ln)
        surf = 1.0 - 0.25 * _smoothstep(0.55, 0.8, 0.5 + 0.5 * _wob(qx * 0.9 + seed, qy * 0.9 + seed, seed))
        for i in range(6):
            ccx = (_hash21(seed + i, 1.3) - 0.5) * 1.3
            ccy = (_hash21(seed + i, 2.7) - 0.5) * 1.3
            cr = 0.08 + 0.12 * _hash21(seed + i, 4.1)
            d = np.hypot(qx - ccx, qy - ccy)
            surf = surf * (1.0 - 0.22 * (1.0 - _smoothstep(cr * 0.75, cr, d)))
            surf = surf + 0.15 * (1.0 - _smoothstep(0.0, 0.05, np.abs(d - cr)))
        moon = _mix(base * 0.3, base * (surf * 1.05)[:, None], lit) * (0.75 + 0.25 * nz)[:, None]
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 30.0))
        scx, scy = np.floor(px * 30.0), np.floor(py * 30.0)
        slx, sly = _fract(px * 30.0) - 0.5, _fract(py * 30.0) - 0.5
        star = (_step(0.94, _hash21(scx + seed, scy + seed)) * np.exp(-(slx * slx + sly * sly) * 50.0)
                * fine * (1.0 - disk))
        diff = _mix(base * 0.22, moon, disk)
        emis = base * (0.25 * lit * disk)[:, None] + (star * 0.8)[:, None]
    elif pid == cube_skins.PATTERNS["hyperdrive"]:
        r = np.hypot(px, py)
        a = np.arctan2(py, px)
        streaks = np.zeros_like(r)
        for i in range(2):
            lanes = 36.0 + 28.0 * i
            la = a / 6.2832 * lanes + i * 0.5
            lane = np.floor(la)
            h = _hash21(lane + i * 91.0, seed)
            across = np.abs(_fract(la) - 0.5) * r * 6.2832 / lanes
            head = _fract(h * 7.0)
            hr = head * head * 0.8
            along = _smoothstep(hr - 0.05 - 0.25 * head, hr, r) * (1.0 - _smoothstep(hr, hr + 0.01, r))
            wd = 0.002 + 0.006 * head
            streaks = np.maximum(streaks, along * (1.0 - _smoothstep(wd, wd + aa, across))
                                 * _step(0.35, _hash21(lane, seed + 5.0)))
        core = 1.0 - _smoothstep(0.0, 0.16, r)
        diff = base * (0.45 + 0.5 * _smoothstep(0.0, 0.6, r))[:, None]
        emis = (base + (1.0 - base) * 0.6) * streaks[:, None] + (base + (1.0 - base) * 0.5) * (core * 0.45)[:, None]
    elif pid == cube_skins.PATTERNS["ice"]:
        md, cell_x, cell_y = _voronoi_border(px * 2.4 + seed * 0.41, py * 2.4 + seed * 0.29, seed)
        w = aa * 2.4
        crack = 1.0 - _smoothstep(0.012 - w, 0.012 + w, md)
        hc = _hash21(cell_x + seed, cell_y + seed)
        ice = _mix(base * (0.85 + 0.2 * hc)[:, None], np.broadcast_to([0.82, 0.92, 1.0], base.shape),
                   0.18 + 0.1 * (1.0 - hc))
        ice = ice * (1.0 - 0.22 * (1.0 - _smoothstep(0.012, 0.06, md)) * (1.0 - crack))[:, None]
        edge = (np.maximum(np.abs(px), np.abs(py)) + 0.07 * _wob(px * 4.0, py * 4.0, seed)
                + 0.04 * _wob(px * 9.0, py * 9.0, seed * 1.3))
        frost = _smoothstep(0.36, 0.53, edge)
        fine = 1.0 - float(_smoothstep(0.3, 0.8, aa * 50.0))
        s = _hash21(np.floor(px * 50.0) + seed, np.floor(py * 50.0) + seed)
        glint = _step(0.96, s) * np.maximum(0.0, np.sin(s * 60.0)) ** 12 * fine
        diff = _mix(ice, np.broadcast_to([0.93, 0.97, 1.0], ice.shape), crack * 0.8)
        diff = _mix(diff, np.broadcast_to([0.9, 0.95, 1.0], diff.shape), frost * 0.75)
        emis = np.array([0.8, 0.9, 1.0]) * glint[:, None] + base * (0.08 * (1.0 - frost))[:, None]
    return diff, emis


# ---------------------------------------------------------------- rasterizer
_CUBIE_HALF = 0.475    # cubie face half size in cell units (the rest is the seam between cubies)
_CUBIE_RADIUS = 0.2    # rounded cubie corners, in cell units
_BEVEL = 0.12          # width of the darker rounded bevel along each cubie's edge, in cell units
_OUTLINE_RADIUS = 0.1  # rounded corners of the whole cube's outline, in cube edge lengths


def _convex_sdf(x, y, verts):
    """Signed distance (negative inside) to a convex polygon."""
    cx = sum(v[0] for v in verts) / len(verts)
    cy = sum(v[1] for v in verts) / len(verts)
    dist = np.full(x.shape, np.inf)
    inside = np.ones(x.shape, dtype=bool)
    for (ax, ay), (bx, by) in zip(verts, verts[1:] + verts[:1]):
        ex, ey = bx - ax, by - ay
        wx, wy = x - ax, y - ay
        h = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0.0, 1.0)
        dist = np.minimum(dist, np.hypot(wx - ex * h, wy - ey * h))
        side = np.sign(ex * (cy - ay) - ey * (cx - ax))  # which side of this edge is inside
        inside &= (ex * wy - ey * wx) * side >= 0
    return np.where(inside, -dist, dist)


_geometry_cache = {}


def _geometry(n, grid=3):
    """Everything about the preview that does not depend on the skin, for an n x n image of a
    grid x grid cube: the outline's coverage and, per cube face, its pixels and their cell
    coordinates."""
    geo = _geometry_cache.get((n, grid))
    if geo is not None:
        return geo
    a = n * 0.45
    cx = cy = n / 2.0
    cos30 = math.cos(math.radians(30))
    dx, dy = a * cos30, a / 2.0
    top, right, left = (cx, cy - a), (cx + dx, cy - dy), (cx - dx, cy - dy)
    mid, bottom, bl = (cx, cy), (cx, cy + a), (cx - dx, cy + dy)

    def vec(p, q):
        return (q[0] - p[0], q[1] - p[1])

    faces = [(left, vec(left, top), vec(left, mid)),
             (left, vec(left, mid), vec(left, bl)),
             (mid, vec(mid, right), vec(mid, bottom))]
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float64) + 0.5
    cell_px = grid / a  # one pixel in cell units

    # Outline: the hexagon around the cube with rounded corners
    r_out = a * _OUTLINE_RADIUS
    radius = a - r_out / cos30  # hexagon shrunk by r_out, then grown back round
    hexagon = [(cx + radius * math.cos(math.radians(ang)), cy + radius * math.sin(math.radians(ang)))
               for ang in (-90, -30, 30, 90, 150, 210)]
    alpha = _fill(_convex_sdf(xs, ys, hexagon) - r_out, 1.0)

    claimed = np.zeros((n, n), dtype=bool)
    pad = 0.05
    parts = []
    for f, (o, u, v) in enumerate(faces):
        det = u[0] * v[1] - u[1] * v[0]
        rx, ry = xs - o[0], ys - o[1]
        s = (rx * v[1] - ry * v[0]) / det
        t = (u[0] * ry - u[1] * rx) / det
        inside = (s >= -pad) & (s <= 1 + pad) & (t >= -pad) & (t <= 1 + pad) & (alpha > 0) & ~claimed
        claimed |= inside
        s, t = s[inside], t[inside]
        i, j = np.clip(np.floor(s * grid), 0, grid - 1), np.clip(np.floor(t * grid), 0, grid - 1)
        lx, ly = s * grid - i - 0.5, t * grid - j - 0.5
        d_cubie = _rrect(lx, ly, _CUBIE_HALF, _CUBIE_RADIUS)
        parts.append({
            "mask": inside, "lx": lx, "ly": ly, "k": (f * grid * grid + j * grid + i).astype(int),
            "tile": _fill(_rrect(lx, ly, _STICKER_HALF, 0.12), cell_px)[:, None],
            "cubie": _fill(d_cubie, cell_px)[:, None],
            # Rounded cubie: its plastic darkens towards the edge like the bevel of the real one
            "bevel": _smoothstep(-_BEVEL, 0.0, d_cubie)[:, None],
        })
    geo = {"alpha": alpha, "faces": parts, "aa": cell_px * _PATTERN_SCALE}
    _geometry_cache[(n, grid)] = geo
    return geo


def _facelets(grid):
    """Facelet color indices for the three visible faces of a grid x grid preview."""
    if grid == 3:
        return np.array(_FACELETS)
    # The same scrambled look for other sizes: a fixed random draw that uses every color
    return (np.arange(3 * grid * grid) + np.random.default_rng(grid).integers(0, 6, 3 * grid * grid)) % 6


def render(skin, size, grid=3):
    """Surface (size x size, transparent background) showing the skin on an isometric
    grid x grid cube built like the real one: rounded cubies with seams between them,
    stickers on top."""
    key = (skin["id"], int(size), grid,
           tuple(map(tuple, RubiksCube.color_map.values())) if not skin["colors"] else None)
    surf = _cache.get(key)
    if surf is not None:
        return surf

    n = int(size) * 2  # supersampled
    geo = _geometry(n, grid)
    palette = skin["colors"] or RubiksCube.color_map
    colors = np.array([palette[i] for i in range(6)], dtype=np.float64)
    body = np.asarray(skin["body"], dtype=np.float64)
    facelets = _facelets(grid)

    # Anything inside the outline that no face claims is seam (the dark gaps between cubies)
    rgb = np.empty((n, n, 3))
    rgb[:] = body * 0.25
    for f, part in enumerate(geo["faces"]):
        if not part["k"].size:
            continue
        k = part["k"]
        ids = facelets[k]
        # Cell rows run down the screen; the shader's sticker frame points up
        px, py = part["lx"] * _PATTERN_SCALE, -part["ly"] * _PATTERN_SCALE
        diff, emis = _pattern(skin["pattern_id"], px, py, colors[ids], ids.astype(np.float64),
                              k * 7.31, skin["accent"], geo["aa"])
        light = _FACE_LIGHT[f]
        sticker = np.clip(diff * light + emis, 0.0, 1.0)
        tile, cubie = part["tile"], part["cubie"]
        plastic = body * light * (1.0 - 0.45 * part["bevel"])
        face_rgb = plastic * (1 - tile) + sticker * tile
        rgb[part["mask"]] = body * light * 0.25 * (1 - cubie) + face_rgb * cubie

    data = np.dstack([np.clip(rgb, 0, 1) * 255.0, geo["alpha"] * 255.0]).astype(np.uint8)
    big = pygame.image.frombuffer(data.tobytes(), (n, n), "RGBA")
    surf = pygame.transform.smoothscale(big, (int(size), int(size)))
    _cache[key] = surf
    return surf
