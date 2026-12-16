"""Render dungeon art with OpenAI's image API. Run it locally, not on the bot.

Every image is the locked style block from src/dungeon/art/prompts.json plus
that image's subject, so the whole dungeon shares one art style. Only images
without a file yet are rendered; delete a file (or pass --force) to redo it.

    python tools/render_art.py                    # render everything missing
    python tools/render_art.py monsters/krampus   # just these (prefix match)
    python tools/render_art.py --dry-run          # list what would render

State variants (a monster hurt, winding up, stunned...) are made by editing the
monster's own portrait, so it stays the same creature: prompts.json "states" lists
which portraits get them and what each state changes. They're saved next to the
portrait as <folder>/states/<name>-<state>.webp, rendered once the portrait exists.

Needs OPENAI_API_KEY in the environment or in .env, and Pillow.
"""
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ART_DIR = ROOT / "src" / "dungeon" / "art"
PROMPTS = ART_DIR / "prompts.json"
API_URL = "https://api.openai.com/v1/images/generations"
EDIT_URL = "https://api.openai.com/v1/images/edits"
OUTPUT_PRICE_PER_TOKEN = 30 / 1_000_000  # image output tokens, Dec 2026


def api_key():
    if os.getenv("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("OPENAI_API_KEY="):
                return line.split("=", 1)[1].strip()
    sys.exit("OPENAI_API_KEY is not set (environment or .env)")


def state_name(base, state):
    """'monsters/feral-teddy' + 'hurt' -> 'monsters/states/feral-teddy-hurt'."""
    folder, _, name = base.rpartition("/")
    return f"{folder}/states/{name}-{state}"


def _multipart(fields, files):
    boundary = uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (filename, data, ctype) in files.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{filename}"\r\n'
                  f"Content-Type: {ctype}\r\n\r\n".encode())
        out.write(data + b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


def render_state(key, cfg, name, job):
    """A state variant: the portrait edited into that state."""
    base, change = job
    png = io.BytesIO()
    Image.open(ART_DIR / f"{base}.webp").convert("RGB").save(png, "PNG")
    subject = cfg["images"][base].split(": ", 1)[-1]
    prompt = f"{cfg['style']}\n\n{cfg['states']['keep'].format(subject=subject)}{change}"
    body, ctype = _multipart({"model": cfg["model"], "prompt": prompt, "size": cfg["size"],
                              "quality": cfg["quality"], "n": "1"},
                             {"image": ("portrait.png", png.getvalue(), "image/png")})
    return _send(EDIT_URL, key, body, ctype, name)


def render(key, cfg, name, subject):
    if isinstance(subject, tuple):
        return render_state(key, cfg, name, subject)
    body = json.dumps({
        "model": cfg["model"],
        "prompt": f"{cfg['style']}\n\n{subject}",
        "size": cfg.get("sizes", {}).get(name, cfg["size"]),  # a few images (maps) are wide
        "quality": cfg["quality"],
        "n": 1,
    }).encode()
    return _send(API_URL, key, body, "application/json", name)


def _send(url, key, body, ctype, name):
    request = urllib.request.Request(url, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": ctype})
    started = time.time()
    try:
        data = json.load(urllib.request.urlopen(request, timeout=300))
    except urllib.error.HTTPError as e:
        return name, f"failed: HTTP {e.code} {e.read().decode()[:200]}", 0
    except (urllib.error.URLError, TimeoutError) as e:
        return name, f"failed: {e}", 0
    image = Image.open(io.BytesIO(base64.b64decode(data["data"][0]["b64_json"])))
    out = ART_DIR / f"{name}.webp"
    out.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(out, "WEBP", quality=86, method=6)
    tokens = data.get("usage", {}).get("output_tokens") or 0
    return name, f"ok in {time.time() - started:.0f}s", tokens


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("only", nargs="*", help="image names or prefixes to render")
    parser.add_argument("--force", action="store_true", help="re-render existing images")
    parser.add_argument("--dry-run", action="store_true", help="list, don't render")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()

    cfg = json.loads(PROMPTS.read_text())
    jobs = dict(cfg["images"])
    states = cfg.get("states", {})
    for base in states.get("of", []):
        if (ART_DIR / f"{base}.webp").exists():  # variants are edits of the portrait
            for state, change in states["changes"].items():
                jobs[state_name(base, state)] = (base, change)
    todo = {
        name: subject for name, subject in jobs.items()
        if (not args.only or any(name.startswith(p) for p in args.only))
        and (args.force or not (ART_DIR / f"{name}.webp").exists())
    }
    if not todo:
        print("Nothing to render.")
        return
    print(f"{len(todo)} image(s) with {cfg['model']} ({cfg['quality']}):")
    for name in todo:
        print(f"  {name}")
    if args.dry_run:
        return

    key = api_key()
    total = 0
    with ThreadPoolExecutor(args.workers) as pool:
        for name, status, tokens in pool.map(
                lambda item: render(key, cfg, *item), todo.items()):
            total += tokens
            print(f"{name}: {status}", flush=True)
    print(f"About ${total * OUTPUT_PRICE_PER_TOKEN:.2f} in image output tokens.")


if __name__ == "__main__":
    main()
