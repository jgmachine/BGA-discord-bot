"""A handheld equipment board. Numbered wells correspond to the Discord item picker."""
import io
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

from . import avatar, puppet, scene
from .engine import characters as ch
from .engine.content import ART_DIR
from .gear_art import BRASS, GOLD, INK, PAPER, font, icon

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


@lru_cache(maxsize=1)
def backdrop():
    room = Image.open(ART_DIR / "rooms/assembly-hall.webp").convert("RGB").resize((960, 960))
    room = room.crop((0, 180, 960, 780)).filter(ImageFilter.GaussianBlur(5))
    return Image.blend(room, Image.new("RGB", room.size, "#10282a"), .64)


def draw(content, player, store, capacity, page=0, selected=None):
    page, pages, cells = shelves(player, store, capacity, page)
    height = 705 + math.ceil(len(cells) / 4) * 148
    sheet = Image.new("RGBA", (960, height), "#101c22")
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
                sprite = Image.new("RGBA", (400, 400))
                puppet.cap(sprite, hat)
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
    pawn = scene.portrait(look, player.user_id, ch.outfit(content, player), 360)
    sheet.alpha_composite(pawn, (300, 88))
    label(480, 52, "EQUIPMENT", 34, GOLD)
    label(480, 543, f"LEVEL  {player.level}", 33)
    for x, slots in [(142, ("weapon", "armor", "trinket1")), (818, ("offhand", "hat", "trinket2"))]:
        for i, slot in enumerate(slots):
            y = 100 + i * 184
            well(x, y, player.equipped(slot), 174, hat=look.get("hat") if slot == "hat" else None)
            label(x, y+86, ch.SLOT_NAMES.get(slot, "Hat · style"), 29)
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
