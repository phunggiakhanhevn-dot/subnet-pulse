# Subnet Pulse demo renderer, reused from the longtail v2 pipeline.
# Crisp 3x screenshots of the live app -> 1080p30. Every number on screen comes from the captures.
import json, math, os, re, subprocess, sys
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops
Image.MAX_IMAGE_PIXELS = None
W, H, FPS = 1920, 1080, 30
D = os.path.dirname(os.path.abspath(__file__)); CAP = D + '/cap/'
meta = json.load(open(CAP + 'meta.json'))
VO = {s['id']: s for s in json.load(open(D + '/tmp/vo_timed.json'))}
FONT = '/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf'
MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
GREEN = (103, 232, 249); VIOLET = (153, 69, 255); BG = (7, 12, 17)

@lru_cache(None)
def font(sz, wght=600):
    f = ImageFont.truetype(FONT, sz); f.set_variation_by_axes([max(14, min(32, sz)), wght]); return f

# ---------------------------------------------------------------- stage: background + browser window
WIN = (160, 64, 1760, 1016); BAR = 46
CR = (WIN[0], WIN[1] + BAR, WIN[2], WIN[3])      # content rect (1600 x 906) -> css 1280 x 724.8
K = (CR[2] - CR[0]) / 1280.0                     # stage px per css px = 1.25
VIEW_H = (CR[3] - CR[1]) / K                     # css px visible in the window

def make_bg(scale=2):
    w, h = W * scale, H * scale
    im = Image.new('RGB', (w, h), BG)
    glow = Image.new('RGB', (w // 8, h // 8), (0, 0, 0)); g = ImageDraw.Draw(glow)
    g.ellipse((-40, -60, 110, 70), fill=(10, 80, 60)); g.ellipse((150, 70, 300, 200), fill=(55, 22, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(30)).resize((w, h), Image.BICUBIC)
    im = ImageChops.add(im, glow)
    return im

def rr(d, box, r, **kw): d.rounded_rectangle(box, r, **kw)

def make_base():
    s = 2; im = make_bg(s)
    sh = Image.new('L', im.size, 0); ImageDraw.Draw(sh).rounded_rectangle([c * s for c in (WIN[0], WIN[1] + 18, WIN[2], WIN[3] + 26)], 22 * s, fill=200)
    sh = sh.filter(ImageFilter.GaussianBlur(28 * s))
    im.paste((0, 0, 0), (0, 0), sh)
    d = ImageDraw.Draw(im)
    rr(d, [c * s for c in WIN], 18 * s, fill=(11, 15, 23), outline=(44, 54, 76), width=2 * s)
    # title bar
    rr(d, [WIN[0] * s, WIN[1] * s, WIN[2] * s, (WIN[1] + BAR) * s], 18 * s, fill=(17, 22, 34))
    d.rectangle([WIN[0] * s + 2, (WIN[1] + BAR - 16) * s, WIN[2] * s - 2, (WIN[1] + BAR) * s], fill=(17, 22, 34))
    d.line([WIN[0] * s, (WIN[1] + BAR) * s, WIN[2] * s, (WIN[1] + BAR) * s], fill=(36, 44, 62), width=2)
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        cx, cy = WIN[0] + 28 + i * 22, WIN[1] + BAR / 2
        d.ellipse([(cx - 6.5) * s, (cy - 6.5) * s, (cx + 6.5) * s, (cy + 6.5) * s], fill=c)
    url = 'subnet-pulse.surge.sh'; f = font(17 * s, 500)
    tw = d.textlength(url, font=f); pw = tw + 70 * s; cx = (WIN[0] + WIN[2]) / 2 * s; cy = (WIN[1] + BAR / 2) * s
    rr(d, [cx - pw / 2, cy - 15 * s, cx + pw / 2, cy + 15 * s], 15 * s, fill=(10, 14, 22), outline=(40, 50, 70), width=s)
    lx = cx - pw / 2 + 22 * s  # lock icon
    d.rounded_rectangle([lx - 6 * s, cy - 2 * s, lx + 6 * s, cy + 8 * s], 2 * s, fill=(140, 150, 170))
    d.arc([lx - 4.5 * s, cy - 9 * s, lx + 4.5 * s, cy + 2 * s], 180, 360, fill=(140, 150, 170), width=2 * s)
    d.text((lx + 16 * s, cy), url, font=f, fill=(200, 208, 222), anchor='lm')
    return im

BASE = None; BGIMG = None
def base():
    global BASE
    if BASE is None:
        p = D + '/tmp/base2x.png'
        if os.path.exists(p): BASE = Image.open(p).convert('RGB')
        else: BASE = make_base(); BASE.save(p)
    return BASE
def bgimg():
    global BGIMG
    if BGIMG is None: BGIMG = make_bg(1)
    return BGIMG

# ---------------------------------------------------------------- page images (lazy, cropped)
_pages = {}
def page(name):
    if name not in _pages:
        if len(_pages) > 3: _pages.clear()
        im = Image.open(CAP + name + '.png').convert('RGB')
        _pages[name] = im
    return _pages[name]
def pinfo(name):
    m = meta.get(name, {}); oy = m.get('oy', 0)
    im = page(name); return oy, im.height / 3.0
def B(pg, key, pad=0):
    b = meta[pg]['boxes'][key]
    if b is None: raise KeyError(pg + ':' + key)
    return (b['x'] - pad, b['y'] - pad, b['w'] + 2 * pad, b['h'] + 2 * pad)
def union(*bs):
    x0 = min(b[0] for b in bs); y0 = min(b[1] for b in bs); x1 = max(b[0] + b[2] for b in bs); y1 = max(b[1] + b[3] for b in bs)
    return (x0, y0, x1 - x0, y1 - y0)

# ---------------------------------------------------------------- easing / camera
def ease(u): u = max(0.0, min(1.0, u)); return u * u * (3 - 2 * u) if u < 1 else 1.0
def ease2(u): u = max(0.0, min(1.0, u)); return 4 * u ** 3 if u < .5 else 1 - (-2 * u + 2) ** 3 / 2
def lerp(a, b, u): return a + (b - a) * u

def cam_from(pg, box, zoom):
    """box in css page coords -> (scrollY, focus stage point, zoom)"""
    oy, ph = pinfo(pg)
    x, y, w, h = box
    if zoom == 'fit':
        zoom = min(W * 0.84 / (w * K), H * 0.66 / (h * K)); zoom = max(1.0, min(2.35, zoom))
    top = max(oy, min(oy + ph - VIEW_H, y + h / 2 - VIEW_H / 2))
    fx = CR[0] + (x + w / 2) * K; fy = CR[1] + (y + h / 2 - top) * K
    return [top, fx, fy, zoom]

def cam_at(keys, t):
    """keys: list of (time, pg, box, zoom); returns (pg, scrollY, Cx, Cy, z) eased between keys"""
    pts = [(k[0], cam_from(k[1], k[2], k[3]) if k[2] is not None else [pinfo(k[1])[0], 960, (CR[1] + CR[3]) / 2, 1.0]) for k in keys]
    if t <= pts[0][0]: c = pts[0][1]
    elif t >= pts[-1][0]: c = pts[-1][1]
    else:
        for i in range(len(pts) - 1):
            if pts[i][0] <= t <= pts[i + 1][0]:
                u = ease2((t - pts[i][0]) / max(1e-6, pts[i + 1][0] - pts[i][0])); a, b = pts[i][1], pts[i + 1][1]
                c = [lerp(a[j], b[j], u) for j in range(4)]; break
    top, fx, fy, z = c
    m = min(1.0, max(0.0, (z - 1.0) / 0.5))
    cx = lerp(960, fx, m); cy = lerp(540, fy, m)
    cx = max(960 / z, min(W - 960 / z, cx)); cy = max(540 / z, min(H - 540 / z, cy))
    return top, cx, cy, z

def to_out(x, y, top, cx, cy, z):
    sx = CR[0] + x * K; sy = CR[1] + (y - top) * K
    return (sx - cx) * z + W / 2, (sy - cy) * z + H / 2

def render_window(pg, top, cx, cy, z, alpha_pages=None):
    vx0, vy0 = cx - W / 2 / z, cy - H / 2 / z; vx1, vy1 = cx + W / 2 / z, cy + H / 2 / z
    frame = base().resize((W, H), Image.BICUBIC, box=(vx0 * 2, vy0 * 2, vx1 * 2, vy1 * 2))
    paste_content(frame, pg, top, cx, cy, z)
    if alpha_pages:
        for (pg2, a) in alpha_pages:
            if a <= 0: continue
            f2 = frame.copy(); paste_content(f2, pg2, top, cx, cy, z); frame = Image.blend(frame, f2, a)
    return frame

def paste_content(frame, pg, top, cx, cy, z):
    oy, ph = pinfo(pg); im = page(pg)
    # content rect in output coords
    ox0, oy0 = to_out(0, top, top, cx, cy, z); ox1, oy1 = to_out(1280, top + VIEW_H, top, cx, cy, z)
    ix0, iy0, ix1, iy1 = max(0, ox0), max(0, oy0), min(W, ox1), min(H, oy1)
    if ix1 <= ix0 or iy1 <= iy0: return
    a = K * z
    # only the rows this image actually has (clipped captures start at oy)
    iy0 = max(iy0, oy0 + (oy - top) * a); iy1 = min(iy1, oy0 + (oy + ph - top) * a)
    if iy1 - iy0 < 1: return
    sx0 = (ix0 - ox0) / a; sy0 = top + (iy0 - oy0) / a; sx1 = (ix1 - ox0) / a; sy1 = top + (iy1 - oy0) / a
    ix0r, iy0r, ix1r, iy1r = int(round(ix0)), int(round(iy0)), int(round(ix1)), int(round(iy1))
    if iy1r <= iy0r or ix1r <= ix0r: return
    box = (sx0 * 3, max(0, (sy0 - oy) * 3), sx1 * 3, min(im.height, (sy1 - oy) * 3))
    crop = im.resize((ix1r - ix0r, iy1r - iy0r), Image.LANCZOS if a * 1 < 3 else Image.BICUBIC, box=box)
    r = 18 * z
    mask = Image.new('L', crop.size, 255); md = ImageDraw.Draw(mask)
    # round the bottom corners of the window content
    bx0, by1 = ox0 - ix0r, oy1 - iy0r; bx1 = ox1 - ix0r
    if by1 <= crop.size[1] + r:
        mm = Image.new('L', crop.size, 0); ImageDraw.Draw(mm).rounded_rectangle([bx0, -1000, bx1 - 1, by1 - 1], r, fill=255); mask = mm
    frame.paste(crop, (ix0r, iy0r), mask)

# ---------------------------------------------------------------- overlays
def spotlight(frame, rects, alpha):
    """rects: output-space boxes to keep bright; alpha 0..1"""
    if alpha <= 0.01 or not rects: return frame
    ov = Image.new('RGBA', (W, H), (3, 6, 12, int(150 * alpha)))
    m = Image.new('L', (W, H), 255); md = ImageDraw.Draw(m)
    for (x0, y0, x1, y1) in rects: md.rounded_rectangle([x0, y0, x1, y1], 14, fill=0)
    ov.putalpha(ImageChops.multiply(ov.getchannel('A'), m))
    frame = Image.alpha_composite(frame.convert('RGBA'), ov)
    d = ImageDraw.Draw(frame)
    for (x0, y0, x1, y1) in rects:
        for wdt, al in ((9, 40), (6, 70), (3, 255)):
            d.rounded_rectangle([x0 - wdt / 2 + 1.5, y0 - wdt / 2 + 1.5, x1 + wdt / 2 - 1.5, y1 + wdt / 2 - 1.5], 14 + wdt / 2, outline=GREEN + (int(al * alpha),), width=int(wdt) if wdt == 3 else 3)
    return frame.convert('RGB')

def box_out(pg, key, top, cx, cy, z, pad=8):
    x, y, w, h = B(pg, key) if isinstance(key, str) else key
    x0, y0 = to_out(x, y, top, cx, cy, z); x1, y1 = to_out(x + w, y + h, top, cx, cy, z)
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)

@lru_cache(None)
def text_pill(text, size=38, wght=560, maxw=1560):
    f = font(size, wght); d = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    words = text.split(); lines = []; cur = ''
    for w_ in words:
        tryl = (cur + ' ' + w_).strip()
        if d.textlength(tryl, font=f) > maxw and cur: lines.append(cur); cur = w_
        else: cur = tryl
    if cur: lines.append(cur)
    lh = int(size * 1.32); tw = int(max(d.textlength(l, font=f) for l in lines)); padx, pady = 30, 16
    im = Image.new('RGBA', (tw + 2 * padx, lh * len(lines) + 2 * pady), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
    dd.rounded_rectangle([0, 0, im.width - 1, im.height - 1], 18, fill=(6, 9, 16, 218), outline=(255, 255, 255, 26), width=1)
    for i, l in enumerate(lines):
        dd.text((im.width / 2, pady + lh * i + lh / 2), l, font=f, fill=(245, 248, 252), anchor='mm')
    return im

@lru_cache(None)
def chip_img(num, label):
    f = font(30, 650); fn = font(24, 800); d = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    tw = d.textlength(label, font=f); h = 58; nb = 40 if num else 0
    im = Image.new('RGBA', (int(tw + 52 + (nb + 14 if num else 0)), h), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
    dd.rounded_rectangle([0, 0, im.width - 1, h - 1], 29, fill=(6, 9, 16, 225), outline=GREEN + (90,), width=2)
    x = 22
    if num:
        dd.ellipse([12, 9, 12 + nb, 9 + nb], fill=GREEN); dd.text((12 + nb / 2, 9 + nb / 2), str(num), font=fn, fill=(4, 17, 11), anchor='mm'); x = 12 + nb + 14
    dd.text((x, h / 2), label, font=f, fill=(255, 255, 255), anchor='lm')
    return im

def put(frame, img, x, y, alpha=1.0):
    if alpha <= 0.01: return frame
    if alpha < 1:
        img = img.copy(); img.putalpha(img.getchannel('A').point(lambda v: int(v * alpha)))
    fr = frame.convert('RGBA'); fr.alpha_composite(img, (int(x), int(y))); return fr.convert('RGB')

CAPFIX = [(r'\bdong\b', 'đồng'), ('two trillion', '2 trillion'), ('About thirteen thousand', 'About ₫13,000'), ('ten percent', '10%'),
          ('one hundred fifty-one', '151'), ('point two nine SOL', '0.29 SOL'), ('sixty', '60'), ('taels of gold', 'taels (lượng) of gold'),
          ('VND Wallet Lens. Live now', 'VND Wallet Lens. Live now')]
def capfix(s):
    for a, b in CAPFIX: s = re.sub(a, b, s)
    return s

def cue_chunks(cues, maxc=64):
    out = []
    for a, b, text in cues:
        text = capfix(text); words = text.split(); parts = []; cur = []
        for w_ in words:
            cur.append(w_)
            if len(' '.join(cur)) > maxc or (w_.endswith((',', ':')) and len(' '.join(cur)) > 34): parts.append(' '.join(cur)); cur = []
        if cur:
            if parts and len(' '.join(cur)) < 14: parts[-1] += ' ' + ' '.join(cur)
            else: parts.append(' '.join(cur))
        tot = sum(len(p) for p in parts); t = a
        for p in parts:
            dd = (b - a) * len(p) / tot; out.append((t, t + dd, p)); t += dd
    return out

# ---------------------------------------------------------------- cards
LOGO = None
def logo(size):
    im = Image.new('RGBA', (size * 4, size * 4), (0, 0, 0, 0)); d = ImageDraw.Draw(im); s = size * 4 / 96
    pts = [(48, 6), (12, 20), (12, 46), (24, 74), (48, 90), (72, 74), (84, 46), (84, 20)]
    d.polygon([(x * s, y * s) for x, y in pts], fill=(32, 214, 160)); d.polygon([(48 * s, 6 * s), (84 * s, 20 * s), (84 * s, 46 * s), (72 * s, 74 * s), (48 * s, 90 * s)], fill=(26, 190, 150))
    d.line([(31 * s, 50 * s), (43 * s, 62 * s), (66 * s, 36 * s)], fill=(7, 12, 20), width=int(9 * s), joint='curve')
    return im.resize((size, size), Image.LANCZOS)

def card_frame(kind, t, T):
    frame = bgimg().copy()
    # slow drift of a soft glow
    d = ImageDraw.Draw(frame)
    def fade(t0, dur=0.5): return ease((t - t0) / dur)
    def ctext(img, y, a, dy=18):
        nonlocal frame
        frame = put(frame, img, (W - img.width) / 2, y + (1 - a) * dy, a)
    def timg(text, size, wght, fill=(255, 255, 255)):
        f = font(size, wght); d0 = ImageDraw.Draw(Image.new('RGB', (1, 1))); bb = d0.textbbox((0, 0), text, font=f, anchor='lt')
        im = Image.new('RGBA', (bb[2] + 8, bb[3] + 12), (0, 0, 0, 0)); ImageDraw.Draw(im).text((4, 2), text, font=f, fill=fill, anchor='lt'); return im
    if kind == 'title':
        ctext(logo(120), 176, fade(0.0))
        ctext(timg('Subnet Pulse', 104, 800), 318, fade(0.15))
        ctext(timg('A read-only health explorer for Bittensor subnets', 44, 500, (185, 245, 255)), 458, fade(0.35))
        pills = ['Emission share', 'Stake concentration', 'Weight-copy suspicion']
        f = font(30, 600); widths = [d.textlength(p, font=f) + 64 for p in pills]; gap = 22; x = (W - sum(widths) - gap * 2) / 2
        for i, p in enumerate(pills):
            a = fade(0.7 + i * 0.18)
            im = Image.new('RGBA', (int(widths[i]), 64), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
            dd.rounded_rectangle([0, 0, im.width - 1, 63], 32, fill=(14, 22, 34, 255), outline=GREEN + (120,), width=2); dd.text((im.width / 2, 32), p, font=f, fill=(235, 242, 250), anchor='mm')
            frame = put(frame, im, x, 590 + (1 - a) * 16, a); x += widths[i] + gap
        ctext(timg('Public finney chain  ·  No wallet, no keys  ·  2026 Bittensor Global Hackathon, Track 2', 28, 500, (150, 162, 184)), 760, fade(1.3))
        ctext(timg('VN Data Tools', 26, 600, (110, 122, 145)), 980, fade(1.5))
    elif kind == 'outro':
        ctext(logo(104), 120, fade(0.0))
        ctext(timg('Subnet Pulse', 88, 800), 246, fade(0.1))
        ctext(timg('Try it now', 34, 500, (170, 180, 200)), 380, fade(0.3))
        u = timg('subnet-pulse.surge.sh', 76, 750, GREEN); ctext(u, 430, fade(0.4))
        rows = [('Every number is from the chain', 'block-pinned finney RPC, documented formulas, published JSON'),
                ('Open source (MIT)', 'github.com/phunggiakhanhevn-dot/subnet-pulse')]
        y = 590
        for i, (k_, v) in enumerate(rows):
            a = fade(0.8 + i * 0.25); ctext(timg(k_, 36, 700), y, a); ctext(timg(v, 26, 450, (150, 162, 184)), y + 50, a); y += 120
        ctext(timg('VN Data Tools  ·  2026 Bittensor Global Hackathon, Track 2', 27, 500, (200, 208, 222)), 850, fade(1.4))
        ctext(timg('Read-only. Not financial advice. Similarity is a suspicion signal, not proof.', 24, 500, (110, 122, 145)), 985, fade(1.6))
    # gentle global fade-in from the previous scene handled by crossfade
    return frame

# ---------------------------------------------------------------- scenes
def S(id_, kind, keys=None, lights=(), chip=None, swaps=(), extra=None, pad=0.3, lead=0.12):
    return dict(id=id_, kind=kind, keys=keys or [], lights=list(lights), chip=chip, swaps=list(swaps), extra=extra, pad=pad, lead=lead)

# No typing sequence in this film.
scenes = []
scenes.append(S('title', 'card', pad=0.35))
scenes.append(S('home', 'page', keys=[(0, 'home', None, 1.0), (4.0, 'home', None, 1.0), (8.0, 'home', B('home', 'status', 20), 1.08), (12.0, 'home', B('home', 'kpis', 16), 1.05), (16.5, 'home', B('home', 'kpis', 16), 1.05)],
                lights=[(4.2, 10.5, ['status'], 'home'), (11.0, 16.5, ['kpis'], 'home')], chip=(1, 'Pinned to one public block')))
scenes.append(S('align', 'page', keys=[(0, 'home', B('home', 'kpis', 16), 1.05), (2.0, 'home', B('home', 'kpis', 16), 1.12), (10.0, 'home', B('home', 'kpis', 16), 1.12), (13.5, 'home', B('home', 'kpis', 16), 1.08)],
                lights=[(1.8, 12.8, ['kpi4', 'kpi5'], 'home')], chip=(2, 'Weight vectors, compared')))
scenes.append(S('digest', 'page', keys=[(0, 'digest', B('digest', 'list', 8), 1.05), (2.2, 'digest', B('digest', 'item0', 16), 1.22), (6.4, 'digest', B('digest', 'item5', 16), 1.22), (10.6, 'digest', B('digest', 'item10', 16), 1.22), (14.0, 'digest', B('digest', 'list', 8), 1.08)],
                lights=[(2.4, 6.2, ['item0'], 'digest'), (6.6, 10.4, ['item5'], 'digest'), (10.8, 13.8, ['item10'], 'digest')], chip=(3, 'Day-over-day, measured only')))
scenes.append(S('table', 'page', keys=[(0, 'table', B('table', 'thead', 4), 1.05), (2.0, 'table', union(B('table', 'row0'), B('table', 'row2')), 1.18), (10.0, 'table', union(B('table', 'row0'), B('table', 'row2')), 1.18), (15.0, 'table', B('table', 'tbody', 4), 1.08)],
                lights=[(2.0, 9.6, ['row0'], 'table'), (9.8, 14.5, ['row1', 'row2'], 'table')], chip=(4, 'Every subnet, sortable')))
scenes.append(S('detail', 'page', keys=[(0, 'detail_lium', B('detail_lium', 'sheet', 8), 'fit'), (2.0, 'detail_lium', B('detail_lium', 'grid', 8), 1.25), (6.5, 'detail_lium', B('detail_lium', 'm6', 14), 1.8), (10.5, 'detail_pairs', B('detail_pairs', 'pairs', 10), 1.35), (16.0, 'detail_pairs', B('detail_pairs', 'pairs', 10), 1.38)],
                swaps=[(10.0, 'detail_pairs', 0.25)],
                lights=[(2.2, 6.2, ['grid'], 'detail_lium'), (6.7, 9.8, ['m6'], 'detail_lium'), (10.8, 15.8, ['pairs'], 'detail_pairs')], chip=(5, 'Similar validator pairs')))
scenes.append(S('method', 'page', keys=[(0, 'method', B('method', 'box', 8), 1.15), (2.4, 'method', B('method', 'pCopy', 12), 1.45), (10.0, 'method', B('method', 'pCopy', 12), 1.48)],
                lights=[(2.6, 9.8, ['hCopy', 'pCopy'], 'method')], chip=(6, 'Documented, reproducible')))
scenes.append(S('outro', 'card', pad=0.8))

# timing
t = 0.0
for s in scenes:
    s['start'] = t; s['vo'] = VO[s['id']]; s['T'] = s['lead'] + s['vo']['dur'] + s['pad']; t += s['T']
TOTAL = t
XF = 0.35  # crossfade between scenes

def light_rects(s, tt, top, cx, cy, z):
    rects = []; alpha = 0
    for (a, b, keys, pg) in s['lights']:
        if a - 0.3 <= tt <= b + 0.3:
            al = min(ease((tt - a + 0.3) / 0.3), ease((b + 0.3 - tt) / 0.3))
            if al > alpha: alpha = al; rects = [box_out(pg, k if isinstance(k, str) else k, top, cx, cy, z) for k in keys]
    return rects, alpha

def current_page(s, tt, default):
    pg = default; blend = None
    for (ts, p, dur) in s['swaps']:
        if tt >= ts + dur: pg = p; blend = None
        elif tt >= ts and dur > 0: blend = (p, (tt - ts) / dur)
    return pg, blend

PHONE = None
def phone_img():
    global PHONE
    if PHONE is None:
        scr = Image.open(CAP + 'phone_vi.png').convert('RGB'); h = 760; w = int(scr.width * h / scr.height)
        scr = scr.resize((w, h), Image.LANCZOS); bez = 16
        ph = Image.new('RGBA', (w + 2 * bez, h + 2 * bez), (0, 0, 0, 0)); d = ImageDraw.Draw(ph)
        d.rounded_rectangle([0, 0, ph.width - 1, ph.height - 1], 54, fill=(18, 20, 26, 255), outline=(70, 78, 96, 255), width=3)
        m = Image.new('L', scr.size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], 40, fill=255); ph.paste(scr, (bez, bez), m)
        d.rounded_rectangle([ph.width / 2 - 50, bez + 10, ph.width / 2 + 50, bez + 36], 13, fill=(0, 0, 0, 255))
        sh = Image.new('RGBA', (ph.width + 120, ph.height + 120), (0, 0, 0, 0)); ImageDraw.Draw(sh).rounded_rectangle([60, 70, ph.width + 60, ph.height + 70], 54, fill=(0, 0, 0, 170))
        sh = sh.filter(ImageFilter.GaussianBlur(26)); sh.alpha_composite(ph, (60, 60)); PHONE = sh
    return PHONE

def scene_frame(s, tt, with_caption=True):
    if s['kind'] == 'card':
        frame = card_frame(s['id'], tt, s['T'])
    else:
        top, cx, cy, z = cam_at(s['keys'], tt)
        default = s['keys'][0][1]
        pg, blend = current_page(s, tt, default)
        frame = render_window(pg, top, cx, cy, z, [(blend[0], ease(blend[1]))] if blend else None)
        rects, al = light_rects(s, tt, top, cx, cy, z)
        frame = spotlight(frame, rects, al)
        if s['extra'] == 'phone':
            k = ease((tt - 0.5) / 0.8) * (1 - ease((tt - 3.2) / 0.7))
            if k > 0.001:
                p = phone_img(); sc = 1 - 0.30 * k
                small = frame.resize((int(W * sc), int(H * sc)), Image.LANCZOS)
                comp = bgimg().copy(); comp.paste(small, (int(lerp(0, 40, k)), int((H - small.height) / 2)))
                frame = put(comp, p, W - p.width - 30 + (1 - k) * 700, (H - p.height) / 2 + 8, 1.0)
    if s['chip'] and s['kind'] == 'page':
        c = chip_img(*s['chip']); a = min(ease((tt - 0.25) / 0.4), ease((s['T'] - tt) / 0.3))
        frame = put(frame, c, 56 + (1 - a) * -20, 40, a)
    if with_caption and s['kind'] != 'card':
        for (a, b, text) in cue_chunks(s['vo']['cues']):
            a += s['lead']; b += s['lead']
            if a - 0.05 <= tt <= b + 0.12:
                im = text_pill(text, 46 if s['id'] == 'hook' else 38); al = min(1, ease((tt - a + 0.05) / 0.15))
                frame = put(frame, im, (W - im.width) / 2, H - 70 - im.height, al); break
    return frame

def frame_at(t):
    for i, s in enumerate(scenes):
        if s['start'] <= t < s['start'] + s['T'] or i == len(scenes) - 1:
            tt = t - s['start']; f = scene_frame(s, tt)
            if i > 0 and tt < XF:
                p = scenes[i - 1]; f0 = scene_frame(p, p['T'] - 1.0 / FPS, with_caption=False)
                f = Image.blend(f0, f, ease(tt / XF))
            if i == 0 and tt < 0.5: f = Image.blend(Image.new('RGB', (W, H), BG), f, ease(tt / 0.5))
            if i == len(scenes) - 1 and tt > s['T'] - 0.6: f = Image.blend(f, Image.new('RGB', (W, H), BG), ease((tt - (s['T'] - 0.6)) / 0.6))
            return f

if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'info':
        print('total', round(TOTAL, 2)); [print(s['id'], round(s['start'], 2), round(s['T'], 2)) for s in scenes]
    elif cmd == 'still':
        for x in sys.argv[2:]:
            t = float(x); frame_at(t).save(D + '/tmp/still_%05.1f.png' % t)
    elif cmd == 'chunk':
        i, n = int(sys.argv[2]), int(sys.argv[3]); N = int(math.ceil(TOTAL * FPS))
        a, b = N * i // n, N * (i + 1) // n
        base()
        p = subprocess.Popen(['ffmpeg', '-y', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                              '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '8', '-pix_fmt', 'yuv444p', D + f'/tmp/chunk_{i:02d}.mkv'], stdin=subprocess.PIPE)
        for k in range(a, b):
            p.stdin.write(frame_at(k / FPS).tobytes())
            if (k - a) % 150 == 0: print(i, k - a, '/', b - a, flush=True)
        p.stdin.close(); p.wait()
