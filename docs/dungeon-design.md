# The Workshop Below: a Discord dungeon crawler

*Design doc, draft 1 (Dec 13, 2026). Numbers are starting points to tune in playtesting.*

## The pitch

Something went wrong beneath the North Pole. In **#the-dungeon**, anyone can drop
into a shared expedition at any moment, fight alongside whoever else is down
there, grab loot, and climb back out before the cold gets them. No classes: your
gear and how you spend your stats decide how you play. It's a roguelite: the
floors are random and runs are risky, but your level and stash carry over.

**Tone:** silly, serious and horrifying, often on different floors. The deeper
you go, the darker it gets.

**Season 1** is Christmas-themed. The engine is theme-agnostic, so later seasons
can reskin it.

## Zones

| Floors | Zone | Tone | Inhabitants |
|---|---|---|---|
| 1–3 | **The Toy Workshop** | Silly | Feral wind-up soldiers, the Gingerbread Gang, the Nutcracker Sentry |
| 4–6 | **The Frozen Caverns** | Serious | Frost wolves, the Yeti, feral reindeer with too-long antlers |
| 7–9 | **The Wrapping Depths** | Horror | The Present That Breathes, carolers who won't stop, the Elf on the Shelf (always watching) |
| 10 | **The Coal Pit** | Boss | Krampus |

Zones unlock as **content drops** ("the next floor has opened…") so the channel
has moments to look forward to.

## How a session plays

### The shared expedition (the main mode)

- There is **one expedition at a time** in #the-dungeon, shown as a single
  message the bot keeps updating: the room's art, its situation, everyone's
  health, and a short story feed.
- **Anyone can join or leave at any moment. There's no cap and no turn order.**
- **Rooms are scenes with several problems at once.** Example: a Nutcracker
  Sentry, a locked toy chest and a ticking jack-in-the-box. Each player picks
  what to work on with buttons: fight a monster, pick the lock, disarm, heal
  someone, scout ahead.
- **The room ticks every 5 minutes**, but only if someone acted since the last
  tick, so an empty room is frozen. On a tick, monsters attack the players who
  acted during it, and timed problems advance (the jack-in-the-box gets closer
  to popping). **Lurking is safe; acting makes you a target.**
- **Clearing a room:** when every problem is solved or skipped, the bot opens the
  next room. Each floor has 3–5 rooms, then the stairs.
- **The expedition ends** when everyone is down, the floor's boss falls, or the
  floor sits empty for 24 hours. A new one starts at floor 1, or at the deepest
  floor the server has cleared (open question).

### Solo runs (later)

The same engine on a private thread: one player, smaller rooms. These are a way
to grind gear between busy group nights, and they cost Warmth.

## Scaling with no cap

Difficulty scales on **active players** (anyone who acted in the last two ticks),
not on who has joined.

- **Monster HP** × `active ^ 0.6`. With 2 players that's ×1.5, with 5 it's ×2.6,
  and with 10 it's ×4. Crowds feel strong rather than punished.
- **Extra problems:** +1 problem per 4 active players (another monster, a trap, a
  fire spreading through the wrapping paper).
- **Monster damage** is split across the players it targets, so crowds soak it
  up and a lone adventurer feels the danger.
- **Level sync:** in the shared expedition, players above the floor's
  recommended level fight at about halfway between their real level and the
  floor's. Veterans stay strong, but the floor doesn't become trivial for the
  newcomers next to them.
- **Personal loot:** everyone who contributed to a room gets their own loot roll.
  There's nothing to squabble over.

## Characters: no classes

### Stats

Everyone starts with 5 in each stat and gets **3 points per level** to spend
freely.

| Stat | Does |
|---|---|
| **Might** | Melee damage, breaking armor and doors, carry weight |
| **Agility** | Dodge, crits, acting first, sneaking past problems |
| **Wits** | Spells (tomes), picking locks, spotting and disarming traps |
| **Vitality** | Max HP (20 + 4 per point), max Warmth, resisting the cold |

### Levels

- **XP to the next level** is `100 × level`.
- You earn XP from problems you helped solve, scaled by your share of the work.
- Level cap: 20 for Season 1.

### Gear decides your playstyle

**Slots:** weapon, off-hand, armor, two trinkets, and a bag with limited space,
so you have to choose what to keep.

Weapons come in families, and each family gives its own actions:

| Family | Plays like | Season 1 example |
|---|---|---|
| Dagger | Fast and crit-heavy, strikes twice | Candy Cane Shiv |
| Hammer | Slow and stuns | Nutcracker's Mallet |
| Whip | Reach, can hit several targets | Tinsel Whip |
| Spear | Strikes first, keeps enemies back | Icicle Pike |
| Tome | Spells powered by Wits | Naughty List (curses), Carol Book (buffs) |
| Shield (off-hand) | Draws attacks, blocks | Cookie-Tin Lid |
| Lantern (off-hand) | Reveals traps, scouts | Hollow Bulb Lantern |
| Flask (off-hand) | Heals others | Eggnog Flask |

Groups sort themselves into roles through what they carry. Anyone can attempt
anything; the right gear makes you much better at it.

### Rarity and bonuses (rolled when an item drops)

An item is a **base item + rarity + random bonuses** drawn from tables:

- **Common**: 0 bonuses. **Uncommon**: 1. **Rare**: 2. **Legendary**: 3 + a
  unique effect.
- Bonuses come as prefixes and suffixes: *Frostbitten* (slows), *Gilded* (more
  coins), *of the Goose* (honks on a crit, scaring the target), *Cursed* (big
  upside, weird downside).
- Example drop: **Gilded Candy Cane Shiv of Haste** (rare).
- Joke armor is allowed: **Ugly Sweater** (+armor, −dignity, which does nothing
  and is listed proudly).

### Consumables

| Item | Effect |
|---|---|
| Eggnog | Heals |
| Hot Cocoa | Restores Warmth (and can be given to a friend) |
| Fruitcake | Heavy, so it doesn't stack. Throw it for big damage |
| Peppermint Bark | Cures being frozen |

## Warmth 🔥 (pacing)

The dungeon is cold, and going in wears you out.

- **Max Warmth** is 10, + 1 per 2 Vitality.
- **It refills by 1 every 20 minutes**, from empty to full in about 3–4 hours.
- **Every action in a room costs 1 Warmth.** Watching costs nothing.
- **Ways to refill:** Hot Cocoa (found, bought, or **gifted by a friend**) or
  resting at the hearth in town.
- **At 0 Warmth you trudge back to town** with your loot. It's not death, just
  being done for now.

## Death is gentle

- When your HP hits 0, you **wake up in Mrs. Claus's infirmary**. You keep your
  level, your stash and your equipped gear. You lose the loot you were carrying
  on this expedition and 10% of the coins you had on you.
- **Ghost of Christmas Past 👻:** until the expedition moves to the next floor,
  you can keep playing as a ghost. You can whisper (reveal a trap or a weak
  spot), haunt a monster (it misses its next attack), or play a prank (harmless
  chaos). Ghost actions are free.
- **Gravestones:** your grave stays on that floor for later expeditions ("Here
  lies bouncyshroomz, slain by a Goose Knight"). Whoever finds it can take one
  item from your lost loot.

## Loot, banking and town

- **Loot you find is carried** until you choose **Head Back to Town**, which
  banks it into your stash. Dying loses what you carry. Pushing deeper versus
  heading back is the central gamble.
- **Town** is a menu that only you can see: your stash, gear, stats and level-up
  choices, the hearth (rest to refill Warmth), and a merchant who sells cocoa and
  eggnog and buys junk.
- **Coins** drop in rooms and come from selling at the merchant.

## Social features

- **The story feed** in #the-dungeon: deaths, legendary drops, new depth records,
  bosses felled.
- **Gifting:** hand Hot Cocoa or items to another player.
- **The weekly Krampus raid (later):** a boss with one HP pool that everyone
  chips away at all week. Everyone who contributed gets rewards.
- **Leaderboards:** deepest floor, most rooms cleared, most generous gifter.

## How it lives in Discord

- **A lobby message** in #the-dungeon with **⚔️ Enter the Dungeon** and **🏠 Town**
  buttons.
- **Buttons, not typed commands.** Actions are buttons on the expedition message.
  The bot uses **persistent views** (like `/bga_lfg`), so the buttons survive
  restarts.
- **Private results:** each player's action results, inventory, loot and town
  menus are ephemeral (only that player sees them).
- **Batched edits:** with many players clicking, the shared message is re-rendered
  at most every few seconds, to stay under Discord's rate limits.
- **Art:** each room and monster shows its pre-rendered image as an attachment on
  the embed.

## Architecture

```
src/dungeon/
  engine/     plain Python: rules, combat, loot rolls, scaling. No Discord code,
              so whole expeditions can be tested offline.
  content/    YAML: monsters, items, bonuses, rooms, events, zones
  art/        pre-rendered WebP images + prompts.json (the locked style)
  cog.py      the Discord layer: lobby, buttons, embeds, the tick loop
  db.py       SQLite tables in the bot's existing database
tools/render_art.py   renders missing art with OpenAI (run locally)
```

**Database tables (draft):**

- `dungeon_players`: level, XP, stats, coins, Warmth and when it was last
  updated, ghost state
- `dungeon_items`: every item instance (owner, base, rarity, bonuses, where it is:
  equipped, stash or carried)
- `dungeon_expedition`: the current expedition, floor, room state as JSON, and
  the tick clock
- `dungeon_graves`: floor, player, message, lootable items
- `dungeon_feed`: recent story events

**Randomness** is seeded per expedition and room, so bugs can be reproduced.

## Content and art pipeline

1. Content is written in advance as YAML: names, stats, flavor text, and an art
   subject line. AI may help draft it; you approve it.
2. Each art subject goes into `src/dungeon/art/prompts.json`.
3. `python tools/render_art.py` renders whatever is missing with
   **gpt-image-2.6-sunburst** at high quality (about 6¢ per image) and saves it
   as WebP (about 250 KB).

**The locked art style** (it's in `prompts.json`; never change it per image):

> Dark fairytale storybook illustration in textured gouache with loose ink
> linework. Wintry muted palette of deep blues, slate greys and bone white, cut
> by warm candlelight reds and golds. Slightly exaggerated, whimsical
> proportions; dramatic chiaroscuro lighting; soft painted vignette at the edges.
> Unsettling rather than gory: menace comes from shadow, posture and implication.
> Square composition, single clear focal subject, readable at small size. No
> text, letters, logos, borders or watermarks.

**Art naming:** `zones/<id>`, `rooms/<id>`, `monsters/<id>`, `bosses/<id>`,
`items/<id>`, `events/<id>`. The style test produced `zones/toy-workshop`,
`zones/frozen-caverns`, `monsters/nutcracker-sentry`,
`monsters/breathing-present` and `bosses/krampus`.

**Estimated art budget:** Season 1 needs about 150 images, roughly $8–10.

## Roadmap

| Phase | Target | Contents |
|---|---|---|
| **1. The Toy Workshop** | ~Dec 23 | The engine, the shared expedition, floors 1–3, about 12 monsters, about 40 base items plus bonuses, leveling, inventory, gear, Warmth, gentle death, the town menu, art for all of it |
| **2. The Frozen Caverns** | ~Dec 27 | Floors 4–6, ghosts, gravestones, the merchant, gifting |
| **3. The Wrapping Depths** | ~Dec 31 | Floors 7–9, solo runs, leaderboards |
| **4. The Coal Pit** | New Year | Krampus as floor 10 and the weekly raid |

## Open questions

1. When an expedition ends, does the next one restart at floor 1 or at the
   deepest floor the server has cleared?
2. Is a 5-minute tick right? It may need to be faster when lots of people are
   active and slower when it's quiet.
3. Should item bonuses ever affect other players (auras, for example)? That's
   great for a crowd but harder to balance.
4. Is level sync in the shared expedition fair enough, or should veterans keep
   their full power?
5. What happens to Season 1 gear when Season 2 starts? Keep it, retire it to a
   trophy case, or something else?
