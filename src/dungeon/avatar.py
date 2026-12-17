"""Emoji characters: a round Twemoji face in a skin tone, a hair style tinted any colour,
and (once found) a hat. The face swaps for a mood when something happens to them:
😵 fallen, 🥴 dazed, 😰 nearly down, 🤩 MVP, 😴 idle.

A look is a small dict, kept on the player:
    {"face": "smile", "tone": "yellow", "hair": "short", "hair_color": "brown", "hat": None}

The art is built once by tools/build_avatars.py into art/avatar/; this only stacks PNGs.
"""
import io
import random
from functools import lru_cache

from PIL import Image, ImageChops

from .engine import characters as ch
from .engine.content import ART_DIR

ART = ART_DIR / "avatar"
CANVAS = 192                 # pixels for the whole 48-unit canvas (face, hair, hat)

# Default looks people pick from: round yellow faces with no hands or hats of their own
# (and none upside down: hair would end up on the chin).
FACES = {
    "smile": {"code": "1f642", "emoji": "🙂", "name": "Smile"},
    "grin": {"code": "1f600", "emoji": "😀", "name": "Grin"},
    "beam": {"code": "1f601", "emoji": "😁", "name": "Beam"},
    "happy": {"code": "1f604", "emoji": "😄", "name": "Happy"},
    "laugh": {"code": "1f606", "emoji": "😆", "name": "Laugh"},
    "wink": {"code": "1f609", "emoji": "😉", "name": "Wink"},
    "blush": {"code": "1f60a", "emoji": "😊", "name": "Blush"},
    "halo": {"code": "1f607", "emoji": "😇", "name": "Angel"},
    "cool": {"code": "1f60e", "emoji": "😎", "name": "Cool"},
    "nerd": {"code": "1f913", "emoji": "🤓", "name": "Nerd"},
    "monocle": {"code": "1f9d0", "emoji": "🧐", "name": "Monocle"},
    "smirk": {"code": "1f60f", "emoji": "😏", "name": "Smirk"},
    "unamused": {"code": "1f612", "emoji": "😒", "name": "Unamused"},
    "eyeroll": {"code": "1f644", "emoji": "🙄", "name": "Eye-roll"},
    "grimace": {"code": "1f62c", "emoji": "😬", "name": "Grimace"},
    "calm": {"code": "1f60c", "emoji": "😌", "name": "Calm"},
    "skeptic": {"code": "1f928", "emoji": "🤨", "name": "Skeptic"},
    "neutral": {"code": "1f610", "emoji": "😐", "name": "Deadpan"},
    "zany": {"code": "1f92a", "emoji": "🤪", "name": "Zany"},
    "tongue": {"code": "1f61b", "emoji": "😛", "name": "Cheeky"},
    "money": {"code": "1f911", "emoji": "🤑", "name": "Greedy"},
}

# Moods: the face something that just happened gives you, over your chosen look.
MOODS = {"fallen": "1f635", "dazed": "1f974", "low": "1f630", "mvp": "1f929", "idle": "1f634",
         "burning": "1f975", "hit": "1f623"}

# Skin tones: the picker swatch, and for the art builder (skin, its shading, darker
# features for the darker tones so eyes and mouths still read). Twemoji's own people tones.
TONES = {
    "yellow": {"swatch": "🟡", "name": "Classic yellow", "svg": None},
    "light": {"swatch": "🏻", "name": "Light", "svg": ("#F7DECE", "#EEC2AD", None)},
    "medium-light": {"swatch": "🏼", "name": "Medium-light", "svg": ("#F3D2A2", "#E2C196", None)},
    "medium": {"swatch": "🏽", "name": "Medium", "svg": ("#D4AB88", "#C1946F", None)},
    "medium-dark": {"swatch": "🏾", "name": "Medium-dark", "svg": ("#AF7E57", "#9B6A49", "#2A1A12")},
    "dark": {"swatch": "🏿", "name": "Dark", "svg": ("#7C533E", "#6A4535", "#1E120C")},
}

HAIR_STYLES = {"none": "Bald", "short": "Short", "long": "Long", "curly": "Curly", "spiky": "Spiky",
               "bun": "Top bun", "mohawk": "Mohawk", "bob": "Bob with bangs", "beard": "Beard"}
HAIR_COLORS = {"black": "#2B2F33", "brown": "#7A4A2A", "auburn": "#B5532F", "blonde": "#F2C14E",
               "grey": "#AEB8C2", "white": "#F2F5F7", "blue": "#4D9DE0", "pink": "#F08DB4",
               "green": "#6DBE45", "purple": "#9B6FD3"}

# Hats are found, not picked: loot to wear (the list lives with the rest of the loot).
HATS = ch.HATS

DEFAULT_LOOK = {"face": "smile", "tone": "yellow", "hair": "none", "hair_color": "brown", "hat": None}


def default_look(user_id):
    """Someone who hasn't made a character yet: classic yellow, with a face and hair picked
    from their id, so they look the same every round (and different from each other)."""
    rng = random.Random(user_id)
    return {"face": rng.choice(["smile", "grin", "beam", "happy", "blush", "cool", "nerd", "calm", "wink"]),
            "tone": "yellow", "hair": rng.choice(["none", "short", "long", "curly", "spiky", "bun", "bob"]),
            "hair_color": rng.choice(["black", "brown", "auburn", "blonde", "grey"]), "hat": None}


def made(raw):
    """Whether they've picked their own look yet (a found hat alone doesn't count)."""
    return "face" in (raw or {})


def look_for(raw, user_id):
    """Their look, with anything they haven't picked yet from the look they were given."""
    return look_of({**default_look(user_id), **(raw or {})})


def look_of(raw):
    """A stored look, with anything missing or unknown back to the default."""
    look = dict(DEFAULT_LOOK)
    for key, value in (raw or {}).items():
        if key in look:
            look[key] = value
    if look["face"] not in FACES:
        look["face"] = DEFAULT_LOOK["face"]
    if look["tone"] not in TONES:
        look["tone"] = "yellow"
    if look["hair"] not in HAIR_STYLES:
        look["hair"] = "none"
    if look["hair_color"] not in HAIR_COLORS:
        look["hair_color"] = DEFAULT_LOOK["hair_color"]
    if look["hat"] not in HATS:
        look["hat"] = None
    return look


@lru_cache(maxsize=256)
def _png(path):
    p = ART / path
    return Image.open(p).convert("RGBA") if p.exists() else None


@lru_cache(maxsize=128)
def _hair(style, layer, color):
    gray = _png(f"hair/{style}-{layer}.png")
    if gray is None:
        return None
    return ImageChops.multiply(Image.new("RGBA", gray.size, HAIR_COLORS[color]), gray)


def draw(raw_look=None, size=CANVAS, mood=None):
    """The character as an RGBA picture, size x size. mood: a key of MOODS, or None."""
    look = look_of(raw_look)
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    hair = look["hair"]
    if hair != "none":
        back = _hair(hair, "back", look["hair_color"])
        if back:
            img.alpha_composite(back)
    code = MOODS.get(mood) or FACES[look["face"]]["code"]
    face = _png(f"faces/{code}-{look['tone']}.png") or _png(f"faces/{code}-yellow.png")
    if face:
        img.alpha_composite(face)
    if hair != "none":
        front = _hair(hair, "front", look["hair_color"])
        if front:
            img.alpha_composite(front)
    if look["hat"]:
        hat = _png(f"hats/{look['hat']}.png")
        if hat:
            img.alpha_composite(hat)
    extra = {"dazed": "1f4ab", "idle": "1f4a4"}.get(mood)
    if extra and _png(f"{extra}.png"):
        img.alpha_composite(_png(f"{extra}.png"), (CANVAS - CANVAS // 3, 0))
    return img if size == CANVAS else img.resize((size, size), Image.LANCZOS)


def mood_for(person, best=0):
    """The mood a round gives someone in the scene: fallen, nearly down, MVP, idle or a big
    hit. Otherwise None, and they wear their own face."""
    if person.get("fell"):
        return "fallen"
    if person.get("mood"):
        return person["mood"]
    if person.get("max_hp") and person["hp"] / person["max_hp"] <= 0.3:
        return "low"
    if best and sum(person.get("dealt", {}).values()) == best:
        return "mvp"
    if person.get("move") == "idle":
        return "idle"
    if person.get("max_hp") and person.get("was", person["hp"]) - person["hp"] >= person["max_hp"] * 0.25:
        return "hit"  # a big hit: a quarter of their HP or more in one round
    return None


def preview_png(raw_look):
    """The creator's picture: the character big, and beside it how it reacts in a fight."""
    from PIL import ImageDraw, ImageFont
    W, H = 900, 380
    img = Image.new("RGBA", (W, H), (30, 26, 24, 255))
    img.alpha_composite(draw(raw_look, 340), (20, 20))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=22)
    d.text((395, 40), "In a fight:", font=font, fill=(245, 232, 205))
    for i, (mood, label) in enumerate((("mvp", "MVP"), ("hit", "big hit"), ("low", "nearly down"),
                                       ("idle", "idle"), ("fallen", "fell"))):
        x = 385 + (i % 3) * 170
        y = 80 + (i // 3) * 150
        img.alpha_composite(draw(raw_look, 120, mood), (x + 15, y))
        d.text((x + 75, y + 130), label, font=font, fill=(200, 190, 170), anchor="mm")
    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()


def portrait_png(raw_look, size=160):
    """Just the character, on a clear background, for the character panel's corner."""
    out = io.BytesIO()
    draw(raw_look, size).save(out, "PNG", optimize=True)
    return out.getvalue()
