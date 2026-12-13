"""Render dungeon art with OpenAI's image API. Run it locally, not on the bot.

Every image is the locked style block from src/dungeon/art/prompts.json plus
that image's subject, so the whole dungeon shares one art style. Only images
without a file yet are rendered; delete a file (or pass --force) to redo it.

    python tools/render_art.py                    # render everything missing
    python tools/render_art.py monsters/krampus   # just these (prefix match)
    python tools/render_art.py --dry-run          # list what would render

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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ART_DIR = ROOT / "src" / "dungeon" / "art"
PROMPTS = ART_DIR / "prompts.json"
API_URL = "https://api.openai.com/v1/images/generations"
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


def render(key, cfg, name, subject):
    body = json.dumps({
        "model": cfg["model"],
        "prompt": f"{cfg['style']}\n\n{subject}",
        "size": cfg.get("sizes", {}).get(name, cfg["size"]),  # a few images (maps) are wide
        "quality": cfg["quality"],
        "n": 1,
    }).encode()
    request = urllib.request.Request(API_URL, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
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
    todo = {
        name: subject for name, subject in cfg["images"].items()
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
