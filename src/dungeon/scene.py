"""Draws a round as one picture: the room behind, each foe in its own frame (its painting
picked by its state: calm, hurt, battered, winding up, attacking, stunned, defeated), the
people who hit it gathered underneath with the damage they did, and everyone else along the
bottom. Drawn from the round's scene data alone (Dungeon._scene), so it can be drawn any time."""
import io
from functools import cache, lru_cache

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .engine.content import ART_DIR

W = 1280
GOLD = (222, 172, 58)
INK = (24, 18, 14)
RED = (210, 48, 40)
GREEN = (86, 190, 96)
CREAM = (245, 232, 205)
HOT = (255, 225, 80)
SOFT_RED = (255, 150, 110)
GREY = (120, 120, 120)
PALETTE = [(196, 70, 64), (214, 176, 62), (72, 124, 196), (92, 166, 96), (160, 92, 190), (222, 120, 60),
           (70, 170, 170), (200, 90, 150), (150, 150, 160), (150, 110, 70), (110, 150, 220), (190, 200, 90)]
HEAD = 58            # a person's portrait, in pixels
HEAD_W = 96          # the room each person takes in a row
HEAD_H = 132
MAX_ROWS = 3         # rows of people under a foe before "+N more"
STATE_WORDS = {"stunned": ("STUNNED", HOT), "winding": ("WINDING UP!", (255, 120, 90)),
               "attacking": ("", CREAM), "defeated": ("", CREAM)}
MOVE_WORDS = {"guard": "guarding", "heal": "bandaging", "special": "special", "idle": "idle",
              "give": "giving", "use": "using an item", "attack": "missed", "go": "voting"}


@cache
def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # an old Pillow without scalable default fonts
        return ImageFont.load_default()


def _text(draw, xy, text, size, fill=CREAM, anchor="mm", stroke=3):
    draw.text(xy, text, font=_font(size), fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=INK)


def _fit(text, size, width):
    """Shorten text with … until it fits in width at this size."""
    if _font(size).getlength(text) <= width:
        return text
    while len(text) > 1 and _font(size).getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _bar(draw, box, frac, color):
    x0, y0, x1, y1 = box
    r = (y1 - y0) // 2
    draw.rounded_rectangle(box, r, fill=(50, 40, 36), outline=INK, width=2)
    if frac > 0:
        draw.rounded_rectangle((x0 + 2, y0 + 2, x0 + 2 + max(2 * r - 2, (x1 - x0 - 4) * min(1, frac)), y1 - 2),
                               max(1, r - 2), fill=color)


def state_art(name, state):
    """'monsters/feral-teddy' in state 'hurt' -> 'monsters/states/feral-teddy-hurt', if painted."""
    if not name or state == "calm":
        return name
    folder, _, base = name.rpartition("/")
    variant = f"{folder}/states/{base}-{state}"
    return variant if (ART_DIR / f"{variant}.webp").exists() else name


@lru_cache(maxsize=64)
def _art(name, size):
    path = ART_DIR / f"{name}.webp"
    if name and path.exists():
        return Image.open(path).convert("RGB").resize((size, size), Image.LANCZOS)
    return Image.new("RGB", (size, size), (70, 56, 44))


@lru_cache(maxsize=16)
def _backdrop(name, height):
    art = _art(name, W) if name else Image.new("RGB", (W, W), (30, 24, 20))
    top = max(0, (W - height) // 2)
    art = art.crop((0, top, W, top + height)) if height <= W else art.resize((W, height))
    return ImageEnhance.Brightness(art.filter(ImageFilter.GaussianBlur(7))).enhance(0.42)


def _foe_box(foe, size):
    """A foe's framed painting, in the picture for its state."""
    state = foe.get("state", "calm")
    name = state_art(foe.get("art", ""), state)
    art = _art(name, size).copy()
    painted = name != foe.get("art", "")
    if not painted:  # no painting for this state yet: hint at it
        if state in ("stunned", "defeated"):
            art = ImageEnhance.Color(art).enhance(0.25 if state == "stunned" else 0)
        if state == "defeated":
            art = ImageEnhance.Brightness(art).enhance(0.5)
    pad = 16
    box = Image.new("RGBA", (size + 2 * pad, size + 2 * pad), (0, 0, 0, 0))
    if state == "winding":  # a hot glow: something big is coming
        glow = Image.new("RGBA", box.size, (0, 0, 0, 0))
        ImageDraw.Draw(glow).rounded_rectangle((0, 0, box.width - 1, box.height - 1), 26, fill=(255, 40, 20, 210))
        box.alpha_composite(glow.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(box)
    frame = GREY if state == "defeated" else (255, 210, 90) if foe.get("boss") else GOLD
    d.rounded_rectangle((pad - 8, pad - 8, size + pad + 7, size + pad + 7), 18, fill=frame, outline=INK, width=3)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), 12, fill=255)
    box.paste(art, (pad, pad), mask)
    d = ImageDraw.Draw(box)
    word, color = STATE_WORDS.get(state, ("", CREAM))
    if word:
        _text(d, (box.width // 2, box.height - pad - 24), word, max(18, size // 9), color)
    if state == "defeated" and not painted:
        d.line((pad + 20, pad + 20, size + pad - 20, size + pad - 20), fill=RED, width=10)
        d.line((size + pad - 20, pad + 20, pad + 20, size + pad - 20), fill=RED, width=10)
    return box


def _color(uid):
    return PALETTE[uid % len(PALETTE)]


def _head(person, label, label_color, mvp=False, size=HEAD):
    """A person: portrait disc (their initial, for now) ringed by their HP, and a label."""
    pad = 12
    w = HEAD_W
    t = Image.new("RGBA", (w, HEAD_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(t)
    cx, cy = w // 2, pad + size // 2
    ring = (cx - size // 2 - 6, cy - size // 2 - 6, cx + size // 2 + 6, cy + size // 2 + 6)
    d.ellipse(ring, fill=(40, 34, 30), outline=INK, width=2)
    frac = person["hp"] / person["max_hp"] if person["max_hp"] else 0
    if frac > 0:
        d.arc(ring, -90, -90 + 360 * frac, fill=GREEN if frac > 0.35 else RED, width=6)
    fell = person.get("fell")
    d.ellipse((cx - size // 2, cy - size // 2, cx + size // 2, cy + size // 2),
              fill=(80, 80, 80) if fell else _color(person["id"]), outline=INK, width=2)
    initial = next((c for c in person["name"] if c.isalnum()), "?").upper()
    _text(d, (cx, cy), initial, int(size * 0.55))
    if fell:
        _text(d, (cx, cy), "X", int(size * 0.85), RED)
    if mvp:
        _text(d, (cx, 7), "MVP", 15, HOT, stroke=2)
    _text(d, (cx, pad + size + 18), label, 20, label_color)
    _text(d, (cx, pad + size + 40), _fit(person["name"], 14, w - 6), 14, stroke=2)
    return t


def _layout(n):
    """How big each foe's frame is, by how many share the stage."""
    return {1: 330, 2: 290, 3: 240, 4: 210}.get(n, 170)


def _people_rows(group, per_row):
    return min(MAX_ROWS, -(-len(group) // per_row)) if group else 0


def draw_scene(scene):
    """The round's picture, as PNG bytes."""
    foes = scene.get("foes", [])[:6] or []
    people = scene.get("people", [])
    total = {p["id"]: sum(p.get("dealt", {}).values()) for p in people}
    best = max(total.values(), default=0)
    groups = {f["pid"]: [] for f in foes}
    others = []
    for p in people:
        dealt = {int(k): v for k, v in p.get("dealt", {}).items() if int(k) in groups}
        if dealt:
            groups[max(dealt, key=dealt.get)].append(p)
        else:
            others.append(p)
    for g in groups.values():
        g.sort(key=lambda p: -total[p["id"]])
    n = max(1, len(foes))
    col = W // n
    size = _layout(n)
    per_row = max(1, (col - 16) // HEAD_W)
    rows = max((_people_rows(g, per_row) for g in groups.values()), default=0)
    stage_top = 66
    heads_top = stage_top + size + 32 + 108
    others_top = heads_top + rows * HEAD_H + (10 if rows else 0)
    other_rows = -(-len(others) // ((W - 40) // HEAD_W)) if others else 0
    other_rows = min(2, other_rows)
    height = others_top + (other_rows * HEAD_H + 44 if others else 0) + 12
    height = max(height, 560)

    img = _backdrop(scene.get("art", ""), height).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 54), fill=(20, 14, 12, 235))
    lives, lives_max = (scene.get("lives") or [0, 0])[:2]
    right = f"{len(people)} fighting   ·   lives {lives}/{lives_max}" if lives_max else f"{len(people)} fighting"
    _text(d, (W - 24, 28), right, 22, (255, 200, 120), anchor="rm")
    _text(d, (24, 28), _fit(scene.get("title", ""), 28, W - 48 - _font(22).getlength(right) - 30), 28, anchor="lm")

    for i, foe in enumerate(foes):
        cx = col * i + col // 2
        box = _foe_box(foe, size)
        img.alpha_composite(box, (cx - box.width // 2, stage_top))
        d = ImageDraw.Draw(img)
        y = stage_top + box.height + 6
        half = min(col // 2 - 14, 160)
        left, need = foe.get("left", 0), foe.get("size", 1) or 1
        _bar(d, (cx - half, y, cx + half, y + 24), left / need, RED if foe.get("kind") == "monster" else GOLD)
        _text(d, (cx, y + 12), f"{left}/{need}", 16, stroke=2)
        _text(d, (cx, y + 44), _fit(foe.get("name", ""), 20, col - 16), 20)
        nxt = "Defeated!" if foe.get("state") == "defeated" else (f"Next: {foe['next']}" if foe.get("next") else "")
        if nxt:
            d.rounded_rectangle((cx - half - 10, y + 62, cx + half + 10, y + 92), 12,
                                fill=(40, 40, 40, 235) if foe.get("state") == "defeated" else (70, 16, 12, 235),
                                outline=GOLD, width=2)
            _text(d, (cx, y + 77), _fit(nxt, 16, 2 * half + 4), 16, stroke=2)
        group = groups[foe["pid"]]
        shown = group if len(group) <= per_row * MAX_ROWS else group[:per_row * MAX_ROWS - 1]
        slots = len(shown) + (1 if len(shown) < len(group) else 0)  # the last slot says "+N more"

        def spot(k, cx=cx, slots=slots):
            r, c = divmod(k, per_row)
            in_row = min(per_row, slots - r * per_row)
            return cx - (in_row * HEAD_W) // 2 + c * HEAD_W, heads_top + r * HEAD_H

        for k, p in enumerate(shown):
            amount = total[p["id"]]
            img.alpha_composite(_head(p, f"-{amount}", HOT if amount == best else SOFT_RED, mvp=amount == best),
                                spot(k))
        if len(shown) < len(group):
            x, y = spot(len(shown))
            d = ImageDraw.Draw(img)
            _text(d, (x + HEAD_W // 2, y + 40), f"+{len(group) - len(shown)}", 30)
            _text(d, (x + HEAD_W // 2, y + 72), "more", 16)

    if others:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((16, others_top, W - 16, height - 10), 18, fill=(20, 14, 12, 220), outline=GOLD, width=2)
        _text(d, (36, others_top + 20), scene.get("strip", "Also this round:"), 18, anchor="lm")
        fit = (W - 40) // HEAD_W * other_rows
        shown = others[:fit] if len(others) <= fit else others[:fit - 1]
        for k, p in enumerate(shown):
            r, c = divmod(k, (W - 40) // HEAD_W)
            word = "fell" if p.get("fell") else MOVE_WORDS.get(p.get("move"), p.get("move", ""))
            hp_change = p["hp"] - p.get("was", p["hp"])
            if hp_change > 0 and not p.get("fell"):
                word = f"+{hp_change} HP"
            if p.get("move") == "hp":  # the board: just how everyone's doing
                word = f"{p['hp']}/{p['max_hp']}"
            col_w = RED if p.get("fell") else CREAM
            img.alpha_composite(_head(p, word, col_w), (24 + c * HEAD_W, others_top + 34 + r * HEAD_H))
        if len(shown) < len(others):
            k = len(shown)
            r, c = divmod(k, (W - 40) // HEAD_W)
            x, y = 24 + c * HEAD_W + HEAD_W // 2, others_top + 34 + r * HEAD_H
            d = ImageDraw.Draw(img)
            _text(d, (x, y + 40), f"+{len(others) - len(shown)}", 30)
            _text(d, (x, y + 72), "more", 16)

    out = io.BytesIO()
    img.convert("RGB").save(out, "WEBP", quality=82, method=4)
    return out.getvalue()

