"""Draws a round as one picture: the room behind, each foe in its own frame (its painting
picked by its state: calm, hurt, battered, winding up, attacking, stunned, defeated), the
people who hit it gathered underneath with the damage they did, and everyone else along the
bottom. Drawn from the round's scene data alone (Dungeon._scene), so it can be drawn any time."""
import io
from functools import cache, lru_cache

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from . import avatar
from .engine.content import ART_DIR

W = 1280
K = 1.7              # how much bigger than "1280-wide" everything is drawn: Discord shows the picture
                     # around 550 wide, so boxes, faces and words need to be big to read there


def s(v):
    """A size, scaled up by K."""
    return round(v * K)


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
HEAD = s(58)         # a person's portrait, in pixels
HEAD_W = s(96)       # the room each person takes in a row
HEAD_H = s(132)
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
    """Text at a size given in 1280-wide units (scaled by K here)."""
    draw.text(xy, text, font=_font(s(size)), fill=fill, anchor=anchor, stroke_width=s(stroke), stroke_fill=INK)


def _fit(text, size, width):
    """Shorten text with … until it fits in width (pixels) at this size (1280-wide units)."""
    font = _font(s(size))
    if font.getlength(text) <= width:
        return text
    while len(text) > 1 and font.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _shrink(text, size, width, smallest):
    """The biggest size (1280-wide units) from size down to smallest at which text fits in width."""
    while size > smallest and _font(s(size)).getlength(text) > width:
        size -= 1
    return size


def _bar(draw, box, frac, color):
    x0, y0, x1, y1 = box
    r = (y1 - y0) // 2
    b = s(2)
    draw.rounded_rectangle(box, r, fill=(50, 40, 36), outline=INK, width=b)
    if frac > 0:
        draw.rounded_rectangle((x0 + b, y0 + b, x0 + b + max(2 * r - 2 * b, (x1 - x0 - 2 * b) * min(1, frac)), y1 - b),
                               max(1, r - b), fill=color)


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


FOE_PAD = s(16)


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
    pad = FOE_PAD
    box = Image.new("RGBA", (size + 2 * pad, size + 2 * pad), (0, 0, 0, 0))
    if state == "winding":  # a hot glow: something big is coming
        glow = Image.new("RGBA", box.size, (0, 0, 0, 0))
        ImageDraw.Draw(glow).rounded_rectangle((0, 0, box.width - 1, box.height - 1), s(26), fill=(255, 40, 20, 210))
        box.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s(6))))
    d = ImageDraw.Draw(box)
    frame = GREY if state == "defeated" else (255, 210, 90) if foe.get("boss") else GOLD
    e = s(8)
    d.rounded_rectangle((pad - e, pad - e, size + pad + e - 1, size + pad + e - 1), s(18), fill=frame,
                        outline=INK, width=s(3))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), s(12), fill=255)
    box.paste(art, (pad, pad), mask)
    d = ImageDraw.Draw(box)
    word, color = STATE_WORDS.get(state, ("", CREAM))
    if word:
        _text(d, (box.width // 2, box.height - pad - s(24)), word, max(18, size // s(9)), color)
    if state == "defeated" and not painted:
        m = s(20)
        d.line((pad + m, pad + m, size + pad - m, size + pad - m), fill=RED, width=s(10))
        d.line((size + pad - m, pad + m, pad + m, size + pad - m), fill=RED, width=s(10))
    return box


def _color(uid):
    return PALETTE[uid % len(PALETTE)]


def _head(person, label, label_color, mvp=False, size=HEAD, best=0):
    """A person: their emoji character (or, without one, a disc with their initial) ringed
    by their HP, and a label."""
    pad = s(12)
    w = HEAD_W
    t = Image.new("RGBA", (w, HEAD_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(t)
    cx, cy = w // 2, pad + size // 2
    g = s(6)
    ring = (cx - size // 2 - g, cy - size // 2 - g, cx + size // 2 + g, cy + size // 2 + g)
    d.ellipse(ring, fill=(40, 34, 30), outline=INK, width=s(2))
    frac = person["hp"] / person["max_hp"] if person["max_hp"] else 0
    if frac > 0:
        d.arc(ring, -90, -90 + 360 * frac, fill=GREEN if frac > 0.35 else RED, width=g)
    fell = person.get("fell")
    if "look" in person:  # their character, its face showing how the round went
        d.ellipse((cx - size // 2, cy - size // 2, cx + size // 2, cy + size // 2), fill=(58, 48, 42))
        big = round(size * 1.3)  # the canvas has room for hair and a hat around the face
        look = avatar.look_for(person["look"], person["id"])
        pic = avatar.draw(look, big, avatar.mood_for(person, best))
        if fell:
            pic = ImageEnhance.Color(pic).enhance(0.35)
        top = cy - round(big * 0.58)  # the face sits a little below the canvas's middle
        t.alpha_composite(pic, (cx - big // 2, max(0, top)), (0, max(0, -top)))
    else:
        d.ellipse((cx - size // 2, cy - size // 2, cx + size // 2, cy + size // 2),
                  fill=(80, 80, 80) if fell else _color(person["id"]), outline=INK, width=s(2))
        initial = next((c for c in person["name"] if c.isalnum()), "?").upper()
        _text(d, (cx, cy), initial, int(size * 0.55 / K))
        if fell:
            _text(d, (cx, cy), "X", int(size * 0.85 / K), RED)
    if mvp:
        _text(d, (cx, s(7)), "MVP", 15, HOT, stroke=2)
    _text(d, (cx, pad + size + s(18)), label, _shrink(label, 20, w - s(6), 13), label_color)
    nsize = _shrink(person["name"], 18, w - s(4), 14)
    _text(d, (cx, pad + size + s(41)), _fit(person["name"], nsize, w - s(4)), nsize, stroke=2)
    return t


def _layout(n):
    """How big each foe's frame is, by how many share the stage."""
    return s({1: 330, 2: 290, 3: 240, 4: 210}.get(n, 170))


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
    size = min(_layout(n), col - 2 * FOE_PAD - s(8))
    per_row = max(1, (col - s(16)) // HEAD_W)
    rows = max((_people_rows(g, per_row) for g in groups.values()), default=0)
    stage_top = s(66)
    bar_y = stage_top + size + 2 * FOE_PAD + s(6)
    heads_top = bar_y + s(100)
    others_top = heads_top + rows * HEAD_H + (s(10) if rows else 0)
    across = (W - s(40)) // HEAD_W
    other_rows = min(3, -(-len(others) // across)) if others else 0
    height = others_top + (other_rows * HEAD_H + s(44) if others else 0) + s(12)

    img = _backdrop(scene.get("art", ""), height).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, s(54)), fill=(20, 14, 12, 235))
    lives, lives_max = (scene.get("lives") or [0, 0])[:2]
    right = f"{len(people)} fighting · lives {lives}/{lives_max}" if lives_max else f"{len(people)} fighting"
    _text(d, (W - s(16), s(28)), right, 22, (255, 200, 120), anchor="rm")
    room = W - s(32) - _font(s(22)).getlength(right) - s(24)
    title = scene.get("title", "")
    tsize = _shrink(title, 26, room, 19)
    _text(d, (s(16), s(28)), _fit(title, tsize, room), tsize, anchor="lm")

    for i, foe in enumerate(foes):
        cx = col * i + col // 2
        box = _foe_box(foe, size)
        img.alpha_composite(box, (cx - box.width // 2, stage_top))
        d = ImageDraw.Draw(img)
        y = bar_y
        half = min(col // 2 - s(14), size // 2 + s(20))
        left, need = foe.get("left", 0), foe.get("size", 1) or 1
        _bar(d, (cx - half, y, cx + half, y + s(24)), left / need, RED if foe.get("kind") == "monster" else GOLD)
        _text(d, (cx, y + s(12)), f"{left}/{need}", 16, stroke=2)
        name = foe.get("name", "")
        nsize = _shrink(name, 20, col - s(16), 15)
        _text(d, (cx, y + s(44)), _fit(name, nsize, col - s(16)), nsize)
        nxt = "Defeated!" if foe.get("state") == "defeated" else (f"Next: {foe['next']}" if foe.get("next") else "")
        if nxt:
            wide = min(col // 2 - s(6), half + s(10))
            d.rounded_rectangle((cx - wide, y + s(62), cx + wide, y + s(92)), s(12),
                                fill=(40, 40, 40, 235) if foe.get("state") == "defeated" else (70, 16, 12, 235),
                                outline=GOLD, width=s(2))
            _text(d, (cx, y + s(77)), _fit(nxt, 16, 2 * wide - s(12)), 16, stroke=2)
        group = groups[foe["pid"]]
        shown = group if len(group) <= per_row * MAX_ROWS else group[:per_row * MAX_ROWS - 1]
        slots = len(shown) + (1 if len(shown) < len(group) else 0)  # the last slot says "+N more"

        def spot(k, cx=cx, slots=slots):
            r, c = divmod(k, per_row)
            in_row = min(per_row, slots - r * per_row)
            return cx - (in_row * HEAD_W) // 2 + c * HEAD_W, heads_top + r * HEAD_H

        for k, p in enumerate(shown):
            amount = total[p["id"]]
            img.alpha_composite(_head(p, f"-{amount}", HOT if amount == best else SOFT_RED, mvp=amount == best,
                                      best=best), spot(k))
        if len(shown) < len(group):
            x, y = spot(len(shown))
            d = ImageDraw.Draw(img)
            _text(d, (x + HEAD_W // 2, y + s(40)), f"+{len(group) - len(shown)}", 30)
            _text(d, (x + HEAD_W // 2, y + s(72)), "more", 16)

    if others:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((s(10), others_top, W - s(10), height - s(10)), s(18), fill=(20, 14, 12, 220),
                            outline=GOLD, width=s(2))
        _text(d, (s(28), others_top + s(20)), scene.get("strip", "Also this round:"), 18, anchor="lm")
        fit = across * other_rows
        shown = others[:fit] if len(others) <= fit else others[:fit - 1]
        x0 = (W - across * HEAD_W) // 2
        for k, p in enumerate(shown):
            r, c = divmod(k, across)
            word = "fell" if p.get("fell") else MOVE_WORDS.get(p.get("move"), p.get("move", ""))
            hp_change = p["hp"] - p.get("was", p["hp"])
            if hp_change > 0 and not p.get("fell"):
                word = f"+{hp_change} HP"
            if p.get("move") == "hp":  # the board: just how everyone's doing
                word = f"{p['hp']}/{p['max_hp']}"
            col_w = RED if p.get("fell") else CREAM
            img.alpha_composite(_head(p, word, col_w), (x0 + c * HEAD_W, others_top + s(34) + r * HEAD_H))
        if len(shown) < len(others):
            r, c = divmod(len(shown), across)
            x, y = x0 + c * HEAD_W + HEAD_W // 2, others_top + s(34) + r * HEAD_H
            d = ImageDraw.Draw(img)
            _text(d, (x, y + s(40)), f"+{len(others) - len(shown)}", 30)
            _text(d, (x, y + s(72)), "more", 16)

    out = io.BytesIO()
    img.convert("RGB").save(out, "WEBP", quality=82, method=4)
    return out.getvalue()



def _pawn(person, danger):
    """Paint a little winter coat and boots under the player's existing face and hat."""
    tile = Image.new("RGBA", (200, 260))
    pen = ImageDraw.Draw(tile)
    coat = _color(person["id"])
    trim = tuple(int(c * .58) for c in coat)
    pen.ellipse((29, 187, 171, 213), fill=(27, 10, 15, 110))
    for x in (65, 107):
        pen.rounded_rectangle((x, 168, x + 30, 200), 9, fill=(64, 34, 31), outline=INK, width=4)
    for x in (43, 128):
        pen.rounded_rectangle((x, 117, x + 29, 163), 13, fill=trim, outline=INK, width=3)
        pen.ellipse((x, 148, x + 29, 177), fill=CREAM, outline=INK, width=3)
    pen.rounded_rectangle((59, 106, 141, 182), 20, fill=coat, outline=INK, width=4)
    pen.rounded_rectangle((58, 167, 142, 182), 7, fill=CREAM, outline=INK, width=3)
    for y in (141, 155):
        pen.ellipse((95, y - 5, 105, y + 5), fill=GOLD, outline=INK, width=2)
    pen.rounded_rectangle((51, 106, 149, 132), 12, fill=trim, outline=INK, width=3)
    look = avatar.look_for(person.get("look"), person["id"])
    tile.alpha_composite(avatar.draw(look, 144, "low" if danger else avatar.mood_for(person)), (28, -8))
    if danger:
        pen.ellipse((138, 56, 187, 105), fill=RED, outline=CREAM, width=4)
        _text(pen, (163, 81), "!", 22, stroke=0)
    _text(pen, (100, 215), _fit(person["name"], 18, 186), 18, stroke=2)
    frac = person["hp"] / max(1, person["max_hp"])
    _bar(pen, (36, 237, 164, 253), frac, GREEN if frac > .35 else RED)
    return tile


def draw_stage(scene):
    """Wide live diorama. Feather full paintings together and reserve the foreground for the party."""
    foes = scene["foes"]
    people = scene["people"]
    if len(foes) > 4 or len(people) > 8:
        return draw_scene(scene)
    stage = _art(scene["art"], W).crop((0, 230, W, 1050)).convert("RGBA")
    pen = ImageDraw.Draw(stage)
    n = len(foes)
    for i, foe in enumerate(foes):
        cx = (2 * i + 1) * W // (2 * n)
        size = min(640, W // n + 48)
        top = (536 - size) // 2
        art = state_art(foe["art"], foe["state"])
        if art and (ART_DIR / f"{art}.webp").exists():
            mask = Image.new("L", (size, size))
            edge = size // 11
            ImageDraw.Draw(mask).rounded_rectangle((edge, edge, size - edge, size - edge), size // 5, fill=255)
            stage.paste(_art(art, size), (cx - size // 2, top), mask.filter(ImageFilter.GaussianBlur(edge * .71)))
        else:
            _text(pen, (cx, 265), _fit(foe["name"], 22, size - 80), 22)
        width = min(220, W // (2 * n) - 28)
        _bar(pen, (cx - width, 519, cx + width, 539), foe["left"] / max(1, foe["size"]),
             RED if foe["kind"] == "monster" else GOLD)
    shade = Image.new("RGBA", stage.size)
    pen = ImageDraw.Draw(shade)
    for y in range(215):
        pen.line((0, 819 - y, W, 819 - y), fill=(22, 11, 20, 232 - y))
    stage.alpha_composite(shade)
    pen = ImageDraw.Draw(stage)
    remaining, total = scene["lives"]
    for i in range(min(total, 12)):
        x = 42 + i * 36
        lit = i < remaining
        pen.rounded_rectangle((x - 12, 58, x + 12, 100), 6, fill=CREAM if lit else GREY, outline=INK, width=3)
        pen.line((x, 50, x, 60), fill=INK, width=4)
        if lit:
            pen.ellipse((x - 11, 24, x + 11, 54), fill=(255, 147, 34), outline=INK, width=2)
            pen.ellipse((x - 6, 33, x + 6, 52), fill=HOT)
    targets = {f["target"] for f in foes if f.get("target")}
    count = len(people)
    step = min(210, W // max(1, count))
    for i, person in enumerate(people):
        pawn = _pawn(person, person["id"] in targets)
        if step < 200:
            pawn = pawn.resize((step, round(step * 1.3)), Image.LANCZOS)
        stage.alpha_composite(pawn, ((W - step * count) // 2 + i * step + (step - pawn.width) // 2,
                                     811 - pawn.height))
    out = io.BytesIO()
    frames = [stage.convert("RGB")]
    if targets:
        # A slow pulse around the threatened pawn. The first frame also works as a still.
        for radius in (30, 37, 43):
            frame = frames[0].copy()
            pen = ImageDraw.Draw(frame, "RGBA")
            for i, person in enumerate(people):
                if person["id"] in targets:
                    scale = min(step / 200, 1)
                    x = (W - step * count) // 2 + i * step + step // 2 + round(63 * scale)
                    y = 811 - round(179 * scale)
                    r = round(radius * scale)
                    pen.ellipse((x - r, y - r, x + r, y + r), outline=(255, 234, 162, (46 - radius) * 14), width=5)
            frames.append(frame)
        frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:], duration=[960, 200, 200, 260],
                       loop=0, quality=86, method=3)
    else:
        frames[0].save(out, "WEBP", quality=86)
    return out.getvalue()


def postcard(card):
    """First victory photograph, using only the looks and names saved at the time."""
    photo = Image.new("RGBA", (1280, 920), (250, 232, 187))
    photo.paste(_art(card["art"], 1232).crop((0, 185, 1232, 935)), (24, 24))
    boss = _art(state_art(card["boss"], "defeated"), 524)
    mask = Image.new("L", boss.size)
    ImageDraw.Draw(mask).ellipse((32, 32, 492, 492), fill=255)
    photo.paste(boss, (378, 30), mask.filter(ImageFilter.GaussianBlur(25)))
    party = card["party"]
    step = min(202, 1200 // max(1, len(party)))
    for i, p in enumerate(party):
        size = min(200, step)
        pawn = _pawn(dict(p, hp=1, max_hp=1, mood="mvp"), False).crop((0, 0, 200, 235))
        pawn = pawn.resize((size, round(size * 1.175)), Image.LANCZOS)
        photo.alpha_composite(pawn, ((1280 - len(party) * step) // 2 + i * step, 763 - pawn.height))
    pen = ImageDraw.Draw(photo)
    _text(pen, (640, 820), card["zone"], 32, fill=INK, stroke=0)
    _text(pen, (640, 875), f"RUN {card['run']}    /    {card['name']} defeated", 19,
          fill=(118, 56, 33), stroke=0)
    out = io.BytesIO()
    photo.convert("RGB").save(out, "WEBP", quality=88)
    return out.getvalue()
