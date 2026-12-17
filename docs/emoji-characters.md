# Emoji characters (sketch)

Status: **live** (Dec 16, 2026). Everyone appears as a character in the round picture:
the look they made, or until then one given from their id (classic yellow, a face and hair).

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

Opened from **🎒 Character → 🎨 Look** (the button is blue until you've made one; the
welcome note points to it). It's private: a big preview with the moods, menus for face,
skin tone, hair and hair colour (each pick saves at once), a hat button, **🎲 Random**
(keeps your skin tone and hat) and **↩️ Back**. The character panel shows your
character in its corner.

## How it's built

- `tools/build_avatars.py` turns the Twemoji SVGs into PNGs (each face in each tone,
  hair in grey for tinting, hats) in `src/dungeon/art/avatar/`, about 1.4 MB. Dev-time
  only: it needs `resvg-py`; the bot just stacks the PNGs.
- `src/dungeon/avatar.py` draws a look at any size, with a mood.
- `src/dungeon/scene.py` draws someone's character in place of their initial when
  their scene entry carries a `look`.
- Credits: `src/dungeon/art/avatar/CREDITS.md` (Twemoji is CC-BY 4.0).

## Hats

Looks only, no stats. When a room clears, each helper may find one they don't have:
every boss drops one (a 👑 crown first), elite and treasure rooms 30%, other rooms 8%.
In December the first hat anyone finds is the 🎅 Santa hat. A first hat goes straight
on; the 🎨 Look panel's hat button cycles through the ones they've found.

## Still to decide

1. **The HP ring.** Big hair and hats cover part of the ring around the face. Keep it, or
   show HP as a small bar under the face?
2. **Later: emojis as the game.** Collecting unidentified emojis to use as attacks,
   identifying them, and a server-wide compendium where whoever donates a discovery
   gets their name on the page. Parked until characters are in.
