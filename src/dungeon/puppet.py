"""Layered felt puppets. All lighting, stitches and yarn are rendered locally."""
import math
import random
from functools import lru_cache

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageOps

from . import gear_art

SKINS = {"yellow": "#e9a568", "light": "#ffc9a4", "medium-light": "#e7ab7c",
         "medium": "#bd8056", "medium-dark": "#915438", "dark": "#683b31"}
INK, CREAM, RUBY, GOLD = "#301c22", "#fff3d4", "#cd3440", "#ffc45a"


def mix(color, other, amount):
    return tuple(round(a * (1 - amount) + b * amount) for a, b in zip(
        ImageColor.getrgb(color) if isinstance(color, str) else color,
        ImageColor.getrgb(other) if isinstance(other, str) else other))


@lru_cache(maxsize=1)
def light():
    """Light from upper left, with a soft rim at the bottom."""
    data = []
    for j in range(192):
        for i in range(192):
            x, y = (i-96)/96, (j-96)/96
            z = math.sqrt(max(0, 1-x*x-y*y))
            data.append(round(55+194*max(0, .87*z-.24*x-.39*y)))
    field = Image.new("L", (192, 192))
    field.putdata(data)
    return field


@lru_cache(maxsize=192)
def orb(w, h, color):
    surface = ImageOps.colorize(light().resize((w, h)), mix(color, "#1b0a14", .68),
                                mix(color, "#fff7db", .21), color, midpoint=205)
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).ellipse((0, 0, w-1, h-1), fill=255)
    surface.putalpha(mask)
    return surface


@lru_cache(maxsize=3)
def grain(size):
    rng = random.Random(842)
    layer = Image.frombytes("L", size, rng.randbytes(size[0] * size[1])).point(lambda v: 110 + v*.14)
    pen = ImageDraw.Draw(layer)
    for _ in range(size[0]*size[1]//35):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        pen.line((x, y, x+rng.randrange(-5, 6), y+rng.randrange(2, 6)), fill=rng.choice((101, 151)))
    return layer.convert("RGB")


def fabric(img):
    result = ImageChops.add(img.convert("RGB"), grain(img.size), offset=-128)
    result.putalpha(img.getchannel("A"))
    return result


def tuft(img, x, y, rx, ry, color, angle=0):
    piece = orb(rx*2, ry*2, color)
    if angle:
        piece = piece.rotate(angle, resample=Image.BICUBIC, expand=True)
    img.alpha_composite(piece, (x-piece.width//2, y-piece.height//2))


@lru_cache(maxsize=128)
def head(style, tone, hair, color, hat, mood):
    img = Image.new("RGBA", (400, 400))
    pen = ImageDraw.Draw(img)
    skin = SKINS[tone]
    blush = mix(skin, "#d64848", .46)
    brow = mix(color, INK, .48)
    face = mood or style
    sad = face in ("hit", "low", "fallen", "burning", "dazed")
    if hair != "none":
        tuft(img, 200, 201, 143, 142, color)
    if hair in ("bob", "long", "curly"):
        for side in (-1, 1):
            for j in range(6):
                tuft(img, 200+side*(126+j%2*9), 196+j*(32 if hair == "long" else 24), 35, 48, color, side*15)
    for side in (-1, 1):
        tuft(img, 200+side*138, 245, 36, 49, skin, -side*38)
        tuft(img, 200+side*141, 249, 19, 29, blush, -side*38)
    tuft(img, 200, 230, 135, 147, skin)
    tuft(img, 200, 289, 123, 91, skin)
    if hair == "beard":
        for j in range(13):
            x = (j-6)*18
            tuft(img, 200+x, 362-round(x*x/146), 26, 34, color, -x/3)
    for side in (-1, 1):
        x = 200+side*88
        tuft(img, x, 284, 31, 19, blush)
        for u, v in [(-13, -2), (1, 5), (10, -5)]:
            pen.ellipse((x+u-3, 284+v-3, x+u+3, 284+v+3), fill=mix(skin, INK, .5))
        x = 200+side*56
        raised = style in ("skeptic", "smirk", "monocle") and side == -1
        tilt = side*(-26 if sad else 17 if face in ("cool", "smirk", "unamused") else 6)
        tuft(img, x, 184 if raised else 195, 29, 8, brow, tilt)
        if face in ("fallen", "dazed"):
            for k in (-1, 1):
                pen.line((x-14, 235+k*14, x+14, 235-k*14), fill=INK, width=8)
        elif face in ("idle", "calm", "hit", "laugh") or (side == 1 and face in ("wink", "zany")):
            y = 214 if face in ("idle", "calm") else 231
            start = 15 if y == 214 else 195
            pen.arc((x-21, y, x+21, y+28), start, start+150, fill=INK, width=8)
        elif face == "cool":
            pen.rounded_rectangle((x-44, 212, x+43, 261), 19, fill="#202233", outline=INK, width=5)
            pen.line((x-27, 237, x-9, 220), fill="#8799aa", width=7)
            pen.line((183, 222, 217, 222), fill=INK, width=8)
        else:
            tuft(img, x, 236, 23, 30, "#fff7e4")
            x -= side*4
            y = 224 if face == "eyeroll" else 237
            tuft(img, x, y, 17, 23, "#623a21" if face != "mvp" else "#268579")
            tuft(img, x, y, 12, 18, "#190f15")
            pen.ellipse((x-9, y-13, x, y-3), fill="white")
            if face == "money":
                pen.ellipse((x-9, y-13, x+9, y+13), outline=GOLD, width=5)
            if face == "nerd" or (face == "monocle" and side == -1):
                pen.ellipse((x-41, 195, x+41, 277), outline=INK if face == "nerd" else GOLD, width=7)
                if face == "nerd":
                    pen.line((184, 233, 216, 233), fill=INK, width=8)
    if face in ("grin", "beam", "happy", "laugh", "mvp", "zany", "tongue", "money"):
        pen.chord((151, 273, 249, 344), 0, 180, fill=INK)
        if face in ("beam", "grin", "mvp", "money"):
            pen.rounded_rectangle((162, 308, 238, 319 if face != "beam" else 326), 6, fill=CREAM)
        if face in ("tongue", "laugh", "zany"):
            tuft(img, 207, 337, 19, 14, "#ed6879")
    elif face == "grimace":
        pen.rounded_rectangle((165, 307, 235, 329), 9, fill=CREAM, outline=INK, width=5)
    elif sad or face == "unamused":
        pen.arc((167, 312, 233, 352), 200, 340, fill=INK, width=7)
    elif face in ("neutral", "skeptic", "idle"):
        tuft(img, 200, 318, 20 if face != "idle" else 11, 4 if face != "idle" else 13, INK)
    else:
        pen.arc((159, 283, 241, 329), 5 if face == "smirk" else 15, 136 if face == "smirk" else 165,
                fill=INK, width=7)
    tuft(img, 200, 274, 32, 25, mix(blush, skin, .3))
    if hair != "none":
        if hair == "bun":
            tuft(img, 200, 73, 63, 59, color)
        for side in (-1, 1):
            tuft(img, 200+side*118, 178, 23, 51, color, side*12)
        if hair == "mohawk":
            for i in range(5):
                tuft(img, 155+i*22, 95+abs(2-i)*14, 22, 70, color, 19-i*11)
        elif hair == "curly":
            for row in range(2):
                for i in range(9):
                    tuft(img, 80+i*30, 92+row*35+(i-4)**2*3, 32, 35, color, i*13)
        elif hair in ("spiky", "bob"):
            for i in range(9):
                tuft(img, 95+i*26, 107+(i-4)**2*3, 22, 65 if hair == "spiky" else 53, color,
                     36-i*9 if hair == "spiky" else 6)
        else:
            for i in range(6):
                tuft(img, 252+i*9, 93+i*11, 19, 50, color, 60-i*6)
            for i in range(7):
                tuft(img, 130+i*11, 147-i*10, 78, 22, color, 27-i*3)
    if face == "halo" and not hat:
        pen.ellipse((101, 13, 299, 53), outline=GOLD, width=10)
    if hat:
        layer = Image.new("RGBA", img.size)
        cap(layer, hat)
        img.alpha_composite(layer)
    if face == "blush":
        for x in (112, 288):
            tuft(img, x, 285, 26, 13, "#e26867")
    return fabric(img)


def cap(img, hat):
    """All existing earned hats fit the same brow line."""
    pen = ImageDraw.Draw(img)
    if hat in ("crown", "grad", "wizard"):
        if hat == "crown":
            pen.polygon([(74, 65), (146, 102), (200, 28), (251, 102), (326, 65),
                         (310, 158), (90, 158)], fill=GOLD, outline="#91512d", width=6)
            tuft(img, 200, 110, 17, 23, RUBY)
            for x, y in ((74, 65), (200, 28), (326, 65)):
                tuft(img, x, y, 13, 13, GOLD)
        elif hat == "wizard":
            pen.polygon([(72, 159), (159, 25), (249, 9), (217, 46), (321, 159)], fill="#504388")
            for x, y in [(171, 81), (233, 118), (195, 48)]:
                tuft(img, x, y, 9, 9, GOLD)
        else:
            pen.polygon([(28, 89), (200, 19), (372, 89), (200, 156)], fill="#242644")
            pen.line((200, 80, 345, 103, 345, 220), fill=GOLD, width=7)
            tuft(img, 345, 216, 13, 24, GOLD)
        tuft(img, 200, 153, 137, 17, GOLD if hat != "grad" else "#34344c")
    elif hat == "tophat":
        pen.rounded_rectangle((98, 17, 302, 151), 12, fill="#242235")
        pen.rectangle((98, 109, 302, 149), fill=RUBY)
        tuft(img, 200, 23, 103, 17, "#504554")
        tuft(img, 200, 151, 156, 22, "#302e45")
    else:
        color = {"helmet": "#657854", "cap": "#416db4", "sunhat": "#e7a440"}.get(hat, RUBY)
        tuft(img, 200, 121, 135, 97, color)
        img.paste((0, 0, 0, 0), (0, 153, 400, 400))
        if hat == "santa":
            tuft(img, 283, 98, 87, 48, RUBY, -40)
            tuft(img, 200, 151, 148, 31, CREAM)
            tuft(img, 350, 153, 36, 36, CREAM)
        else:
            tuft(img, 200, 154, 182 if hat == "sunhat" else 154, 25, color)
            if hat == "rescue":
                for w, h in ((58, 19), (19, 58)):
                    pen.rectangle((200-w//2, 91-h//2, 200+w//2, 91+h//2), fill=CREAM)


def figure(face, coat, gear, width):
    img = Image.new("RGBA", (480, 500))
    pen = ImageDraw.Draw(img)
    tuft(img, 240, 462, 151, 26, (35, 15, 14))
    for side in (-1, 1):
        tuft(img, 240+side*49, 414, 39, 60, "#412c2b")
        tuft(img, 240+side*60, 448, 54, 33, "#603824")
        tuft(img, 240+side*97, 335, 38, 65, coat, side*29)
        tuft(img, 240+side*119, 371, 38, 23, CREAM, side*25)
        tuft(img, 240+side*126, 393, 35, 35, "#92452b")
    tuft(img, 240, 346, 106, 102, coat)
    tuft(img, 240, 414, 101, 20, CREAM)
    pen.rounded_rectangle((141, 374, 339, 394), 7, fill="#522e24")
    pen.rounded_rectangle((219, 367, 261, 400), 6, fill="#43251b", outline=GOLD, width=7)
    for y in (332, 357):
        tuft(img, 240, y, 10, 10, GOLD)
    for x in (185, 295):
        for y in range(332, 368, 12):
            pen.line((x, y, x, y+5), fill=CREAM, width=3)
    tuft(img, 240, 302, 121, 36, RUBY)
    tuft(img, 321, 353, 22, 67, RUBY, 9)
    img = fabric(img)
    img.alpha_composite(face.resize((330, 330), Image.LANCZOS), (75, -3))
    for slot, x, y in (("weapon", -3, 211), ("offhand", 306, 277)):
        if gear.get(slot):
            sprite = gear_art.icon(*gear[slot])
            if slot == "weapon":
                sprite = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            img.alpha_composite(sprite.resize((177, 177), Image.LANCZOS), (x, y))
    return img.resize((width, round(width * 500 / 480)), Image.LANCZOS)
