"""Draws the run's map for the current floor: the painted parchment (art/maps), each room as
one of the painted medallions (art/icons), the paths between them in ink, the way the party
came in red, what's been cleared stamped, the doors open for a vote ringed in gold, and the
candle along the top. The layout is procedural; every run's map is different."""
import io
import math
from functools import cache, lru_cache

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .engine.content import ART_DIR

W, H = 1200, 800
AREA = (215, 300, 1010, 620)      # where rooms go on the parchment (left, top, right, bottom)
ICON = 104                        # a room's medallion, in pixels
INK = (74, 50, 30)
RED_INK = (150, 28, 22)
GOLD = (222, 172, 58)
PAPER = (232, 214, 178)
ICON_ART = {"fight": "fight", "elite": "elite", "treasure": "treasure", "hearth": "hearth", "odd": "odd",
            "boss": "boss", "hidden": "unknown"}


@cache
def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # an old Pillow without scalable default fonts
        return ImageFont.load_default()


@lru_cache(maxsize=1)
def _background():
    path = ART_DIR / "maps" / "workshop.webp"
    if path.exists():
        return Image.open(path).convert("RGB").resize((W, H), Image.LANCZOS)
    return Image.new("RGB", (W, H), PAPER)


@cache
def _medallion(name, size, faded=False):
    """A painted medallion cut out of its black square, as RGBA."""
    path = ART_DIR / "icons" / f"{name}.webp"
    if path.exists():
        art = Image.open(path).convert("RGB").resize((size, size), Image.LANCZOS)
    else:
        art = Image.new("RGB", (size, size), (120, 90, 50))
    if faded:
        art = ImageEnhance.Color(art).enhance(0.15)
        art = Image.blend(art, Image.new("RGB", art.size, PAPER), 0.55)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((10, 10, size * 4 - 10, size * 4 - 10), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    art.putalpha(mask)
    return art


def _positions(d, floor):
    """node id -> (x, y): steps run left to right, each step's rooms spread top to bottom."""
    nodes = {nid: n for nid, n in d.exp.nodes.items() if n["floor"] == floor}
    steps = d.floor_steps(floor)
    left, top, right, bottom = AREA
    start = left + 30
    gap = (right - start) / max(1, steps)
    pos = {}
    for nid, n in nodes.items():
        x = start + gap * (n["layer"] + 1) - (gap * 0.15 if n["layer"] == steps - 1 else 0)
        rows = n["of"]
        y = (top + bottom) / 2 if rows == 1 else top + (bottom - top) * n["slot"] / (rows - 1)
        # a little hand-drawn wobble, the same every time for this room
        h = sum(ord(c) * (i + 3) for i, c in enumerate(nid)) + d.exp.number * 7
        pos[nid] = (x + (h % 23) - 11, y + (h // 23 % 19) - 9)
    pos["start"] = (start - 25, (top + bottom) / 2)
    pos["down"] = (right + 40, (top + bottom) / 2)
    return pos


def _reachable(d, floor):
    """The rooms the party can still get to on this floor."""
    exp = d.exp
    if exp.room.floor != floor:
        return set(nid for nid, n in exp.nodes.items() if n["floor"] == floor)
    if exp.phase == "crossroads":
        todo = list(exp.choices)
    elif exp.room.node:
        todo = list(exp.nodes[exp.room.node]["links"])
    else:
        todo = [nid for nid, n in exp.nodes.items() if n["floor"] == floor and n["layer"] == 0]
    seen = set()
    while todo:
        nid = todo.pop()
        if nid not in seen:
            seen.add(nid)
            todo += exp.nodes[nid]["links"]
    return seen


def _dashed(draw, a, b, color, width, dash=14, gap=10):
    (x1, y1), (x2, y2) = a, b
    length = math.hypot(x2 - x1, y2 - y1)
    if length == 0:
        return
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    t = 0.0
    while t < length:
        e = min(t + dash, length)
        draw.line((x1 + ux * t, y1 + uy * t, x1 + ux * e, y1 + uy * e), fill=color, width=width)
        t = e + gap


def _trim(a, b, r):
    """The segment from a to b, pulled back r pixels at each end (so lines meet the medallion's rim)."""
    (x1, y1), (x2, y2) = a, b
    length = math.hypot(x2 - x1, y2 - y1) or 1
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    return (x1 + ux * r, y1 + uy * r), (x2 - ux * r, y2 - uy * r)


def _flame(draw, x, y, lit, s=1.0):
    """A small candle flame (or a grey wisp, once it's out)."""
    pts = [(x, y - 13 * s), (x + 6 * s, y - 2 * s), (x + 5 * s, y + 5 * s), (x, y + 8 * s),
           (x - 5 * s, y + 5 * s), (x - 6 * s, y - 2 * s)]
    if lit:
        draw.polygon(pts, fill=(236, 120, 30), outline=(150, 60, 20))
        draw.ellipse((x - 2.5 * s, y - 1 * s, x + 2.5 * s, y + 6 * s), fill=(255, 226, 120))
    else:
        draw.polygon(pts, fill=(170, 160, 145), outline=(120, 110, 100))


def _check(draw, x, y, s=1.0):
    """A red-ink tick stamped over a cleared room."""
    draw.line([(x - 18 * s, y), (x - 5 * s, y + 14 * s), (x + 22 * s, y - 20 * s)], fill=RED_INK,
              width=int(9 * s), joint="curve")


def _plaque(draw, box, alpha_img):
    shade = ImageDraw.Draw(alpha_img)
    shade.rounded_rectangle(box, radius=14, fill=PAPER + (215,), outline=INK + (255,), width=3)


def _text(draw, xy, text, size, fill=INK, anchor="mm"):
    draw.text(xy, text, font=_font(size), fill=fill, anchor=anchor)


def draw_map(d, floor=None):
    """The current floor of the run, as JPEG bytes."""
    exp = d.exp
    floor = floor or exp.room.floor
    img = _background().copy().convert("RGBA")
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(over)
    pos = _positions(d, floor)
    nodes = {nid: n for nid, n in exp.nodes.items() if n["floor"] == floor}
    trail = [nid for nid in exp.trail if nid in nodes]
    taken = set(zip(["start"] + trail, trail))
    r = ICON / 2
    ahead = _reachable(d, floor)

    def dim(nid):
        n = nodes.get(nid)
        return bool(n) and (n["state"] == "passed" or (n["state"] == "new" and nid not in ahead))

    # the paths: ink for all of them, red for the way the party came
    firsts = [nid for nid, n in nodes.items() if n["layer"] == 0]
    edges = [("start", nid) for nid in firsts] + [(a, b) for a, n in nodes.items() for b in n["links"]]
    if floor + 1 in d.content.floors:  # the last rooms lead down to the next floor
        edges += [(nid, "down") for nid, n in nodes.items() if not n["links"]]
    for a, b in edges:
        if (a, b) in taken:
            continue
        p = _trim(pos[a], pos[b], 16 if a == "start" else r + 4)[0]
        q = _trim(pos[a], pos[b], 16 if b == "down" else r + 4)[1]
        faded = dim(a) or dim(b)
        _dashed(draw, p, q, INK + ((90,) if faded else (210,)), 4)
    for a, b in taken:
        p = _trim(pos[a], pos[b], 16 if a == "start" else r + 4)[0]
        q = _trim(pos[a], pos[b], r + 4)[1]
        draw.line((p, q), fill=RED_INK + (235,), width=7)

    # the way in: a small ring where the floor starts
    sx, sy = pos["start"]
    draw.ellipse((sx - 14, sy - 14, sx + 14, sy + 14), fill=PAPER + (230,), outline=INK + (255,), width=4)
    _text(draw, (sx, sy + 32), "in", 20)
    if floor + 1 in d.content.floors:
        dx, dy = pos["down"]
        draw.ellipse((dx - 16, dy - 16, dx + 16, dy + 16), fill=PAPER + (230,), outline=INK + (255,), width=4)
        draw.polygon([(dx - 7, dy - 4), (dx + 7, dy - 4), (dx, dy + 7)], fill=INK + (255,))
        _text(draw, (dx, dy + 34), f"floor {floor + 1}", 20)

    img = Image.alpha_composite(img, over)
    over = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(over)

    # the doors open for a vote glow gold
    votes = d.votes() if exp.phase == "crossroads" and exp.room.floor == floor else {}
    for nid in votes:
        x, y = pos[nid]
        glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse((x - r - 16, y - r - 16, x + r + 16, y + r + 16), fill=GOLD + (190,))
        img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(9)))

    # the rooms (the ones the party can't reach any more are faded)
    for nid, n in sorted(nodes.items()):
        x, y = pos[nid]
        kind = d.node_kind(nid)
        faded = dim(nid)
        medal = _medallion(ICON_ART[kind], ICON if kind != "boss" else ICON + 26, faded)
        mr = medal.size[0] // 2
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).ellipse((x - mr + 4, y - mr + 7, x + mr + 4, y + mr + 7), fill=(30, 18, 8, 110))
        img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(5)))
        img.alpha_composite(medal, (int(x - mr), int(y - mr)))
        if n["state"] == "cleared":
            stamp = Image.new("RGBA", img.size, (0, 0, 0, 0))
            _check(ImageDraw.Draw(stamp), x + mr * 0.45, y + mr * 0.35, 1.1)
            img = Image.alpha_composite(img, stamp)

    draw = ImageDraw.Draw(img)
    # where the party is: the candle medallion beside the room
    here = exp.room.node if exp.room.floor == floor else ""
    if here in pos or (exp.room.floor == floor and exp.room.kind == "entrance"):
        x, y = pos[here] if here in pos else pos["start"]
        off = (r * 0.62, -r * 0.78) if here in pos else (0, -46)
        badge = _medallion("party", 60)
        ring = Image.new("RGBA", img.size, (0, 0, 0, 0))
        bx, by = x + off[0], y + off[1]
        ImageDraw.Draw(ring).ellipse((bx - 36, by - 36, bx + 36, by + 36), fill=(255, 210, 120, 170))
        img = Image.alpha_composite(img, ring.filter(ImageFilter.GaussianBlur(7)))
        img.alpha_composite(badge, (int(bx - 30), int(by - 30)))
        draw = ImageDraw.Draw(img)
    for nid, names in votes.items():
        x, y = pos[nid]
        if names:
            label = f"{len(names)} vote{'s' if len(names) != 1 else ''}"
            box = (x - 52, y + r + 10, x + 52, y + r + 42)
            draw.rounded_rectangle(box, radius=10, fill=GOLD, outline=INK, width=2)
            _text(draw, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), label, 21)

    # the title and the candle, on a plaque along the top
    plaque = Image.new("RGBA", img.size, (0, 0, 0, 0))
    flames = max(exp.candle_max, 1)
    fw = 20 if flames <= 18 else 14
    width = max(430, 60 + flames * fw)
    cx = (AREA[0] + AREA[2]) / 2 + 10
    box = (cx - width / 2, 150, cx + width / 2, 236)
    _plaque(None, box, plaque)
    img = Image.alpha_composite(img, plaque)
    draw = ImageDraw.Draw(img)
    floors = d.content.last_floor
    _text(draw, (cx, box[1] + 24), f"Run #{exp.number}  ·  Floor {floor} of {floors}", 28)
    fx = cx - (flames - 1) * fw / 2
    for i in range(flames):
        _flame(draw, fx + i * fw, box[1] + 62, i < exp.candle, 0.95 if fw == 20 else 0.75)

    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=86, optimize=True)
    return out.getvalue()
