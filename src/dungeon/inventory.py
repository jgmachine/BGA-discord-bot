"""A handheld equipment board. Numbered wells correspond to the Discord item picker."""
import io
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import avatar, scene
from .engine import characters as ch
from .engine.content import ART_DIR

GOLD, PAPER, INK = "#e7b45d", "#ffedc5", "#17121a"
BRASS, RED, ICE, FIR = "#a36434", "#d54846", "#bddfeb", "#359981"
RIMS = dict(common="#bbb9ae", uncommon="#73d58e", rare="#67bdff", legendary="#ff9f43", unique="#d697ff")
PAGE_SIZE = 12


def shelves(player, store, capacity, page):
    items = player.bag() if store == "bag" else player.stash()
    pages = max(1, math.ceil(max(len(items), capacity) / PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    start = page * PAGE_SIZE
    size = min(PAGE_SIZE, max(capacity, len(items)) - start)
    return page, pages, [(start + i + 1, items[start + i] if start + i < len(items) else None)
                         for i in range(size)]


@lru_cache(maxsize=96)
def icon(base, kind):
    """Original miniature item illustrations. Families share shapes across tiers."""
    image = Image.new("RGBA", (128, 128))
    pen = ImageDraw.Draw(image)

    def line(points, color, width=7):
        pen.line(points, fill=color, width=width, joint="curve")

    def box(rect, color, radius=6):
        pen.rounded_rectangle(rect, radius, fill=color, outline=INK, width=4)

    def disc(rect, color):
        pen.ellipse(rect, fill=color, outline=INK, width=4)

    def shape(points, color):
        pen.polygon(points, fill=color, outline=INK, width=4)

    def gem(x, y, r=13, color=RED):
        shape([(x, y-r), (x+r, y), (x, y+r), (x-r, y)], color)
        line([(x-4, y), (x, y-5)], PAPER, 3)

    if kind in ("hammer", "dagger", "spear") or base in ("befana-broom", "krampus-switch"):
        box((54, 31, 74, 121), BRASS)
        for y in range(70, 113, 13):
            line([(58, y), (70, y+5)], GOLD, 4)
        if base in ("befana-broom", "krampus-switch"):
            shape([(37, 16), (91, 16), (72, 66), (56, 66)], GOLD)
            line([(43, 40), (85, 40)], RED)
        elif base == "rolling-pin":
            box((43, 23, 85, 106), GOLD)
        elif kind == "hammer":
            box((12, 18, 116, 63), ICE, 10)
            box((27, 17, 101, 64), "#607b94")
            box((45, 10, 83, 70), GOLD)
            gem(64, 40)
        else:
            shape([(64, 4), (85, 50), (72, 77), (56, 77), (43, 50)], ICE)
            line([(64, 19), (64, 68)], "#698fb4", 5)
            if kind == "dagger":
                box((30, 70, 98, 84), GOLD)
        image = image.rotate(-38, resample=Image.BICUBIC)
    elif kind == "whip":
        pen.arc((13, 12, 98, 94), 110, 421, GOLD, 12)
        pen.arc((34, 35, 79, 79), 0, 315, RED, 9)
        line([(77, 84), (111, 115)], BRASS, 17)
        gem(79, 84)
    elif kind == "tome":
        box((22, 19, 103, 115), PAPER)
        box((19, 11, 102, 101), "#87466d")
        line([(33, 15), (33, 98)], GOLD)
        gem(66, 55, 23, ICE)
        image = image.rotate(-12, resample=Image.BICUBIC)
    elif kind == "shield":
        shape([(64, 7), (116, 24), (105, 82), (64, 120), (23, 82), (12, 24)], GOLD)
        shape([(64, 20), (102, 33), (93, 76), (64, 103), (35, 76), (26, 33)], FIR)
        gem(64, 58, 23)
    elif kind == "lantern":
        disc((43, 6, 85, 44), BRASS)
        box((32, 37, 96, 104), GOLD)
        box((44, 49, 84, 94), PAPER)
        box((23, 95, 105, 113), BRASS)
        shape([(21, 44), (64, 13), (107, 44)], RED)
    elif kind == "armor":
        color = FIR if base == "elf-apron" else "#7296af" if "breastplate" in base else RED
        shape([(11, 43), (33, 16), (48, 11), (64, 30), (80, 11), (95, 16), (117, 43),
               (102, 62), (94, 56), (100, 112), (28, 112), (34, 56), (26, 62)], color)
        line([(31, 87), (97, 87)], INK, 12)
        box((51, 77, 77, 96), GOLD, 2)
        line([(35, 104), (93, 104)], PAPER)
        gem(64, 49, 13, GOLD)
    elif base == "fruitcake":
        box((12, 49, 116, 102), BRASS)
        box((10, 36, 118, 69), PAPER, 14)
        for x in (28, 64, 100):
            disc((x-10, 24, x+10, 44), RED)
        line([(28, 84), (100, 84)], GOLD)
    elif kind in ("flask", "consumable"):
        box((45, 10, 83, 38), BRASS)
        box((39, 24, 89, 46), ICE)
        disc((22, 36, 106, 120), ICE)
        color = {"eggnog": GOLD, "hot-cocoa": BRASS}.get(base, FIR)
        pen.chord((30, 43, 98, 111), 212, 328, fill=PAPER)
        pen.chord((30, 43, 98, 111), -16, 196, fill=color)
        line([(48, 82), (80, 82)], PAPER)
        line([(64, 66), (64, 98)], PAPER)
    elif base in ("golden-ring", "elf-ear-cuff", "sleigh-bell-collar"):
        pen.ellipse((24, 31, 104, 114), outline=GOLD, width=15)
        gem(64, 31, 24, ICE)
    elif base == "peppermint-bark":
        disc((15, 15, 113, 113), PAPER)
        for i in range(0, 360, 60):
            pen.pieslice((19, 19, 109, 109), i, i+30, fill=RED)
    elif base == "lucky-wishbone":
        line([(23, 106), (34, 68), (64, 36), (94, 68), (105, 106)], PAPER, 14)
        line([(64, 12), (64, 39)], PAPER, 16)
    elif base == "goose-feather":
        shape([(20, 91), (31, 44), (69, 15), (110, 14), (96, 52), (72, 81)], PAPER)
        line([(11, 113), (85, 36)], GOLD)
    elif base == "mistletoe-sprig":
        shape([(62, 65), (12, 47), (14, 14), (48, 25)], FIR)
        shape([(65, 65), (113, 48), (114, 14), (78, 24)], FIR)
        for x, y in [(48, 70), (80, 70), (64, 93)]:
            disc((x-17, y-17, x+17, y+17), RED)
    elif base == "festive-banner":
        shape([(29, 22), (99, 22), (99, 85), (64, 115), (29, 85)], RED)
        box((12, 11, 116, 27), GOLD)
        gem(64, 60, 22, GOLD)
    elif base == "lamplighters-wick":
        box((42, 49, 86, 109), PAPER)
        shape([(64, 5), (82, 33), (64, 49), (46, 33)], GOLD)
        box((20, 103, 108, 116), BRASS)
    elif base in ("jingle-bell", "tiny-snow-globe", "lump-of-coal", "candy-button"):
        disc((18, 17, 110, 109), {"tiny-snow-globe": ICE, "lump-of-coal": "#6f7284",
                                  "candy-button": RED}.get(base, GOLD))
        pen.arc((31, 30, 97, 94), 190, 263, PAPER, 8)
        if base == "tiny-snow-globe":
            shape([(64, 36), (93, 87), (35, 87)], FIR)
            box((25, 91, 103, 115), BRASS)
        elif base == "jingle-bell":
            line([(18, 68), (110, 68)], INK)
            disc((53, 76, 75, 97), INK)
    elif base == "belsnickels-sack":
        disc((21, 34, 107, 116), RED)
        shape([(37, 10), (91, 10), (73, 44), (55, 44)], RED)
        line([(38, 39), (90, 39)], GOLD, 11)
        gem(64, 79, 19, GOLD)
    else:
        points = [(64 + math.cos(i * math.pi / 5 - math.pi / 2) * (54 if i % 2 == 0 else 27),
                   65 + math.sin(i * math.pi / 5 - math.pi / 2) * (54 if i % 2 == 0 else 27))
                  for i in range(10)]
        shape(points, ICE if base in ("snowflake-pin", "north-star-shard") else GOLD)
        gem(64, 65, 19, FIR if base in ("mistletoe-sprig", "festive-banner") else RED)
    return image


@lru_cache(maxsize=1)
def backdrop():
    room = Image.open(ART_DIR / "rooms/assembly-hall.webp").convert("RGB").resize((960, 960))
    room = room.crop((0, 180, 960, 780)).filter(ImageFilter.GaussianBlur(5))
    return Image.blend(room, Image.new("RGB", room.size, "#10282a"), .64)


@lru_cache(maxsize=16)
def font(size):
    return ImageFont.load_default(size=size)


def draw(content, player, store, capacity, page=0, selected=None):
    page, pages, cells = shelves(player, store, capacity, page)
    height = 705 + math.ceil(len(cells) / 4) * 148
    sheet = Image.new("RGBA", (960, height), "#15141b")
    sheet.paste(backdrop(), (0, 0))
    pen = ImageDraw.Draw(sheet)

    def label(x, y, text, size=30, color=PAPER, anchor="mm"):
        pen.text((x, y), text, font=font(size), fill=color, anchor=anchor, stroke_width=1, stroke_fill=INK)

    def well(x, y, item, width, number=None, hat=None):
        focus = item and item.id == selected
        rim = RIMS[item.rarity] if item else GOLD if hat else "#76644f"
        rect = (x-width//2, y-62, x+width//2, y+62)
        pen.rounded_rectangle(rect, 17, fill="#0e1016", outline=PAPER if focus else rim, width=6 if focus else 3)
        if item or hat:
            fill = Image.blend(Image.new("RGB", (1, 1), "#13121c"), Image.new("RGB", (1, 1), rim),
                               .38 if focus else .16).getpixel((0, 0))
            pen.rounded_rectangle((rect[0]+8, y-54, rect[2]-8, y+54), 11, fill=fill, outline=rim, width=2)
            if item:
                base = content.items[item.base]
                sprite = icon(item.base, base.family or base.slot)
            else:
                sprite = Image.open(avatar.ART / f"hats/{hat}.png").convert("RGBA")
                sprite = sprite.crop(sprite.getbbox())
            sprite = sprite.copy()
            sprite.thumbnail((112, 110), Image.LANCZOS)
            sheet.alpha_composite(sprite, (x-sprite.width//2, y-sprite.height//2))
        else:
            label(x, y, "+", 40, "#605849")
        if number:
            label(rect[0]+14, y-47, str(number), 26, PAPER if item else "#98896e", "lt")

    for radius, color in ((211, BRASS), (201, GOLD), (183, BRASS)):
        pen.ellipse((480-radius, 287-radius, 480+radius, 287+radius), outline=color, width=3)
    look = avatar.look_for(player.look, player.user_id)
    pawn = scene._pawn(dict(id=player.user_id, name="", look=look, hp=1, max_hp=1), False)
    pawn = pawn.crop((0, 0, 200, 210)).resize((336, 353), Image.LANCZOS)
    sheet.alpha_composite(pawn, (312, 102))
    for slot, x, y in (("weapon", 292, 230), ("offhand", 514, 268)):
        held = player.equipped(slot)
        if held:
            sprite = icon(held.base, content.items[held.base].family)
            if slot == "weapon":
                sprite = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            sheet.alpha_composite(sprite.resize((150, 150), Image.LANCZOS), (x, y))
    label(480, 52, "E Q U I P M E N T", 30, GOLD)
    label(480, 543, f"LEVEL  {player.level}", 33)
    for x, slots in [(142, ("weapon", "armor", "trinket1")), (818, ("offhand", "hat", "trinket2"))]:
        for i, slot in enumerate(slots):
            y = 100 + i * 184
            well(x, y, player.equipped(slot), 174, hat=look.get("hat") if slot == "hat" else None)
            label(x, y+86, ch.SLOT_NAMES.get(slot, "Hat · style"), 31)
    pen.rectangle((0, 598, 960, 684), fill="#302023")
    pen.line((0, 598, 960, 598), fill=GOLD, width=3)
    used = len(player.bag() if store == "bag" else player.stash())
    label(50, 641, ch.STORES[store].upper(), 34, GOLD, "lm")
    if pages > 1:
        label(480, 641, f"Page {page+1} / {pages}", 30)
    label(909, 641, f"{used} / {capacity}", 35, "#ff9481" if used >= capacity else PAPER, "rm")
    for k, (number, item) in enumerate(cells):
        well(144 + 224 * (k % 4), 763 + (k // 4) * 148, item, 205, number)
    pen.rounded_rectangle((9, 9, 950, height-10), 18, outline=GOLD, width=3)
    out = io.BytesIO()
    sheet.convert("RGB").save(out, "PNG")
    return out.getvalue()
