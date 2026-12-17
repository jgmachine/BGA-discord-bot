"""Build the emoji-character art: Twemoji faces in every skin tone, hair styles (drawn in
grey, tinted by the bot), and hats, as PNGs in src/dungeon/art/avatar/.

    python tools/build_avatars.py <folder of Twemoji SVGs, named by codepoint>

Needs resvg-py (dev only: the bot just reads the PNGs). Twemoji graphics are by Twitter
and contributors (jdecked/twemoji), CC-BY 4.0: see src/dungeon/art/avatar/CREDITS.md.

Everything is drawn on one 48-unit canvas, so the layers stack without any fitting:
the face is the Twemoji circle (36 units) at (6, 10), hair goes behind and over it, and
a hat sits on top.
"""
import io
import re
import sys
from pathlib import Path

import resvg_py
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.dungeon import avatar  # noqa: E402

PX = avatar.CANVAS            # pixels for the 48-unit canvas
OUT = avatar.ART


def render(svg, size=PX):
    png = resvg_py.svg_to_bytes(svg_string=svg, width=size, height=size)
    return Image.open(io.BytesIO(bytes(png))).convert("RGBA")


def on_canvas(inner, viewbox="0 0 36 36", x=6, y=10, w=36, h=36):
    """An SVG (its inner markup) placed at (x, y) with size w x h on the 48-unit canvas."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">'
            f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{viewbox}">{inner}</svg></svg>')


def inner_of(svg):
    return re.sub(r"^<svg[^>]*>|</svg>\s*$", "", svg.strip())


def face_svg(src, tone):
    """A Twemoji face with its yellow swapped for a skin tone (and its features darkened
    on the darker tones, so they still read)."""
    if not avatar.TONES[tone]["svg"]:
        return src
    skin, shade, features = avatar.TONES[tone]["svg"]
    svg = re.sub("#FFCC4D", skin, src, flags=re.I)
    svg = re.sub("#FFAC33|#F4900C", shade, svg, flags=re.I)  # the yellow's own shading
    if features:
        svg = re.sub("#664500", features, svg, flags=re.I)
    return svg


# Hair, in grey (tinted later): (behind the face, over the face). 48-unit canvas,
# head circle centred (24, 28), radius 18 (top of the head at y = 10).
G, D = "#FFFFFF", "#C8C8C8"   # light and shadow greys
HAIR = {
    "short": ("",
              f'<path fill="{G}" d="M6.6 26C5 14 13 7.6 24 7.6S43 14 41.4 26c-1.6-5-5-8.6-10-9.8'
              f'-4 2-10 2.4-15.4.4-3.4 1.8-7.4 4.8-9.4 9.4z"/>'
              f'<path fill="{D}" d="M15.6 16.2c5.4 2 11.4 1.6 15.4-.4 1.6.4 3 1 4.2 1.8-6 2.6-13.6 2.6-19.6-1.4z"/>'),
    "long": (f'<path fill="{D}" d="M5.4 26C4.4 13 13 6.8 24 6.8S43.6 13 42.6 26L44 45.5c-3 1.8-7 1.6-9.4-.6'
             f'L33 40H15l-1.6 4.9c-2.4 2.2-6.4 2.4-9.4.6z"/>',
             f'<path fill="{G}" d="M6.4 27C5 14 13 7.4 24 7.4S43 14 41.6 27c-2.4-6-6-9.8-11-10.8'
             f'C28 19 26 20.5 24 21c-2-.5-4-2-6.6-4.8-5 1-8.6 4.8-11 10.8z"/>'),
    "curly": (f'<g fill="{D}">' + "".join(
                  f'<circle cx="{x}" cy="{y}" r="5"/>' for x, y in
                  ((6, 22), (5, 30), (7, 37), (42, 22), (43, 30), (41, 37))) + "</g>",
              f'<g fill="{G}">' + "".join(
                  f'<circle cx="{x}" cy="{y}" r="5.2"/>' for x, y in
                  ((8, 18), (12, 12), (18, 8.5), (24, 7.5), (30, 8.5), (36, 12), (40, 18))) + "</g>"),
    "spiky": ("",
              f'<path fill="{G}" d="M6.8 25 5 13l6 3 1-10 6 6 6-9 6 9 6-6 1 10 6-3-1.8 12c-2-5-5.6-8.4-10.6-9.4'
              f'-4.6 1.8-11 1.8-15.2 0C12.4 16.6 8.8 20 6.8 25z"/>'),
    "bun": (f'<circle fill="{D}" cx="24" cy="5.4" r="5.4"/>',
            f'<path fill="{G}" d="M6.8 25C5.6 14.4 13.4 8.4 24 8.4S42.4 14.4 41.2 25c-2-6-7.4-10-17.2-10'
            f'S8.8 19 6.8 25z"/>'),
    "mohawk": ("",
               f'<path fill="{G}" d="M19.6 12 18 2.6l3.4 2.6L24 .6l2.6 4.6 3.4-2.6L28.4 12c-2.8 1-6 1-8.8 0z"/>'),
    "bob": (f'<path fill="{D}" d="M5.6 26C4.6 14 13 7 24 7s19.4 7 18.4 19l.6 12.6c-3 1.6-6.6 1.6-9 0V30H14v8.6'
            f'c-2.4 1.6-6 1.6-9 0z"/>',
            f'<path fill="{G}" d="M7 23C7 13.4 14.6 8.2 24 8.2S41 13.4 41 23l-3.4-2.4-3.2 2-3.4-2.2-3.4 2.2'
            f'-3.6-2.2-3.6 2.2-3.4-2.2-3.4 2.2-3.2-2-3.4 2.4z"/>'),
    "beard": ("",
              f'<path fill="{G}" d="M8.6 33c1.4 7.4 7.6 12.6 15.4 12.6S38 40.4 39.4 33c-2.6 2.4-5.4 2.6-7.6.8'
              f'-2.2 2.2-5 2.8-7.8 2.8s-5.6-.6-7.8-2.8c-2.2 1.8-5 1.6-7.6-.8z"/>'),
}

# Hats: earned, not picked. From Twemoji (codepoint, x, y, w) or drawn here (svg).
SANTA = ('<path fill="#DD2E44" d="M9 17C10 8 17 2.4 26 2.4c6.4 0 12 3.8 14.6 10 1 2.4 1.4 5 1 7.6'
         '-1.4-3.2-3.6-6-6.8-7.4 1.4 2 2.2 4 2.4 6.4z"/>'
         '<path fill="#BE1931" d="M34.8 12.6c3.2 1.4 5.4 4.2 6.8 7.4.4-2.6 0-5.2-1-7.6-2-1.4-4-1.4-5.8.2z"/>'
         '<rect fill="#E1E8ED" x="6.4" y="14" width="35" height="6.4" rx="3.2"/>'
         '<circle fill="#E1E8ED" cx="41.4" cy="21.6" r="3.8"/>'
         '<circle fill="#FFFFFF" cx="40.4" cy="20.6" r="1.6"/>')
WIZARD = ('<path fill="#553788" d="M8 18 22.4 1.6c1-.8 2.4-.2 2.6 1L40 18z"/>'
          '<path fill="#744EAA" d="M5 17.4h38c1.4 0 2 1.8.8 2.6C39 22.6 32 24 24 24S9 22.6 4.2 20c-1.2-.8-.6-2.6.8-2.6z"/>'
          '<path fill="#FFAC33" d="m24 8.4 1.2 2.6 2.8.3-2.1 1.9.6 2.8-2.5-1.4-2.5 1.4.6-2.8-2.1-1.9 2.8-.3z"/>')
HATS = {
    "santa": {"svg": SANTA},
    "wizard": {"svg": WIZARD},
    "tophat": {"code": "1f3a9", "x": 11, "y": -6, "w": 26},
    "crown": {"code": "1f451", "x": 12, "y": -3, "w": 24},
    "grad": {"code": "1f393", "x": 9, "y": -5, "w": 30},
    "cap": {"code": "1f9e2", "x": 8, "y": -3, "w": 30},
    "helmet": {"code": "1fa96", "x": 8, "y": -2, "w": 32},
    "rescue": {"code": "26d1", "x": 9, "y": -3, "w": 30},
    "sunhat": {"code": "1f452", "x": 4, "y": -4, "w": 40},
}


def main(src):
    src = Path(src)
    for sub in ("faces", "hair", "hats"):
        (OUT / sub).mkdir(parents=True, exist_ok=True)
    codes = {f["code"] for f in avatar.FACES.values()} | {m for m in avatar.MOODS.values()}
    for code in sorted(codes):
        svg = (src / f"{code}.svg").read_text()
        for tone in avatar.TONES:
            render(on_canvas(inner_of(face_svg(svg, tone)))).save(OUT / "faces" / f"{code}-{tone}.png")
    for style, (back, front) in HAIR.items():
        for layer, inner in (("back", back), ("front", front)):
            if inner:
                render(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">{inner}</svg>').save(
                    OUT / "hair" / f"{style}-{layer}.png")
    for key, hat in HATS.items():
        if "svg" in hat:
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">{hat["svg"]}</svg>'
        else:
            raw = (src / f"{hat['code']}.svg").read_text()
            svg = on_canvas(inner_of(raw), x=hat["x"], y=hat["y"], w=hat["w"], h=hat["w"])
        render(svg).save(OUT / "hats" / f"{key}.png")
    for extra in ("1f4ab", "1f4a4"):  # 💫 dazed and 💤 idle, floating beside the head
        render((src / f"{extra}.svg").read_text(), size=PX // 3).save(OUT / f"{extra}.png")
    print(f"Built the avatar art in {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])
