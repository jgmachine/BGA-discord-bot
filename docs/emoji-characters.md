# Emoji characters (sketch)

Status: **sketched, not wired in.** The art and the drawer exist; nobody can make a
character yet, and nothing in the live game changes until a player has a saved look.

## What a character is

A round Twemoji face, the same style Discord shows in chat, built from:

| Part | Choices | How you get it |
|---|---|---|
| Face (default look) | 21 round yellow faces: 🙂 😀 😁 😄 😆 😉 😊 😇 😎 🤓 🧐 😏 😒 🙄 😬 😌 🤨 😐 🤪 😛 🤑 | Pick in the creator |
| Skin tone | Classic yellow plus Twemoji's five skin tones | Pick in the creator |
| Hair | Bald, short, long, curly, spiky, top bun, mohawk, bob with bangs, beard | Pick in the creator |
| Hair colour | Black, brown, auburn, blonde, grey, white, blue, pink, green, purple | Pick in the creator |
| Hat | 🎅 Santa hat, 🧙 wizard hat, 🎩 top hat, 👑 crown, 🎓 scholar's cap, 🧢 cap, 🪖 helmet, ⛑️ rescue helmet, 👒 sun hat | **Found as loot**, then worn |

Faces with hands or hats of their own (🤠 🥳 🤔) are left out, and so is 🙃: hair would
sit on its chin.

## Moods

In the round picture, your face swaps for a mood when something happens to you, and
otherwise shows your own look:

😵 fell (greyed out) · 😰 nearly down (30% HP or less) · 🤩 MVP · 😴 idle (with 💤) ·
😣 a big hit (a quarter of your HP in one round) · 🥴 dazed (with 💫) · 🥵 burning

## The creator

Opened from **🎒 Character → 🎨 Look**, and offered the first time someone joins a run.
It's private (only you see it): a big preview, the five moods, menus for face, skin tone,
hair and hair colour, a row of the hats you've found, and **Save**, **🎲 Random** and
**Start over**. Discord menus show the real emoji next to each choice.

## How it's built

- `tools/build_avatars.py` turns the Twemoji SVGs into PNGs (each face in each tone,
  hair in grey for tinting, hats) in `src/dungeon/art/avatar/`, about 1.4 MB. Dev-time
  only: it needs `resvg-py`; the bot just stacks the PNGs.
- `src/dungeon/avatar.py` draws a look at any size, with a mood.
- `src/dungeon/scene.py` draws someone's character in place of their initial when
  their scene entry carries a `look`.
- Credits: `src/dungeon/art/avatar/CREDITS.md` (Twemoji is CC-BY 4.0).

## Still to decide

1. **Where hats drop.** Ideas: the 🎅 Santa hat from Krampus or a December treasure room;
   the crown from a floor boss; others as rare loot. Are hats only looks, or do they
   also carry a small bonus like other gear?
2. **The HP ring.** Big hair and hats cover part of the ring around the face. Keep it, or
   show HP as a small bar under the face?
3. **Nudging people to make one.** Offer the creator when someone joins a run, or post
   once in #dungeon?
4. **Later: emojis as the game.** Collecting unidentified emojis to use as attacks,
   identifying them, and a server-wide compendium where whoever donates a discovery
   gets their name on the page. Parked until characters are in.
