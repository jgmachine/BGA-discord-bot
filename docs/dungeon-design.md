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

## How a session plays: built for drop-in, asynchronous play

Most visits are short and alone: someone sees the channel light up, plays for a
few minutes and leaves. Sometimes, mostly in the evening, a few people overlap.
The game works for the lone visitor and makes the overlaps feel special, and it
never makes anyone wait for anyone.

**Principles**

1. **Nothing happens to you while you're away.** Time only moves when someone
   acts, and only the person acting takes risks.
2. **Every click is a whole turn.** You act and the room answers at once.
3. **Cooperation lasts in real time**, not in a shared 90-second window.
4. **Overlapping is a bonus, never a requirement.**
5. **Risk is personal push-your-luck:** "8 HP and a rare in my bag. One more swing?"

### The shared front line

- There is **one expedition at a time**. Each room is a message in the dungeon
  channel showing its art, its problems with their buttons, who's here now,
  what's in effect and the story feed.
- **Everyone's work adds up.** Monsters have one shared health pool; hits from
  people an hour apart all count. When a room is cleared, **the next room opens
  by itself**, and the old room's message shrinks to a one-line summary.
- **Your private panel:** any button on the room message opens your own panel
  (only you see it) with what just happened to you, your HP, and your moves.
  Clicking there updates the same panel.
- **The room message stays at the bottom.** If chat pushes it up, the next
  update moves it back down (at most every 20 seconds).

### A turn

- **Attack:** you hit, and the monster you hit strikes back at once.
- **Other actions** (pick a lock, disarm, wrangle, guard, patch up): there's a
  50% chance some monster strikes back.
- **Traps** have a 30% chance to catch whoever acts, until someone disarms them.
- **Hazards count actions, not minutes.** The Jack-in-the-Box goes off after so
  many actions in the room, on whoever is acting and anyone nearby (acted in the
  last 2 minutes).

### Teamwork over time

- **🛡️ Guard** raises a shield wall for 10 minutes that soaks part of every hit
  anyone in the room takes. It can't take its owner below 1 HP.
- **🩹 Patch up** heals whoever is most hurt, even someone who's away: they get
  "Adam left you a bandage" on their next visit.
- **🎶 In harmony:** people acting in the same room within 10 minutes of each
  other get +15% damage and progress per other person (up to 4).
- **Aura gear** helps everyone who's here now (acted in the last 15 minutes).
- **Rewards while you're away:** everyone who helped with a room gets their
  share when it's cleared, even after going home (into their stash), with a
  "while you were away" note on their next visit.

### Health, death and endings

- **HP rests back over time**, in the dungeon or out: empty to full in an hour.
- **Falling is personal:** you lose your bag (not consumables) and carried coins,
  and wake in the infirmary. The expedition carries on for everyone else.
- **Victory:** the boss falls, everyone inside is carried home with a bonus, and
  **the next expedition opens after a 3-minute countdown**, starting at floor 1.
- **Abandoned:** after 48 hours with no actions, everyone inside is carried home
  with their loot, and the next expedition counts down the same way.

### Solo runs (later)

The same engine on a private thread: one player, smaller rooms. These are a way
to grind gear between busy group nights, and they cost Warmth.

## Scaling with no cap

- **Monster health** in a new room scales with the square root of how many
  different people played in the last 6 hours. A busy server progresses at a
  similar pace to a quiet one; a lone visitor faces normal monsters.
- **Rookie's luck:** a newcomer below a floor's level fights as if they were
  closer to it (+1 damage and +8 HP per level of difference), so anyone can help.
- **Veterans keep full power but earn less.** Each floor has a level (floor 1:
  1, floor 2: 3, floor 3: 5). Players more than 2 levels above it earn 20% less
  XP and loot chance per extra level, down to 25%.
- **Personal loot:** everyone who contributed to a room gets their own roll.

**Balance, from simulated drop-in play** (bots visiting about 4 times a day for
6–15 actions, retreating when hurt): 3 players win about every 5 days, 8 players
about every 2.5 days, 20 players about once a day. Falls run 1–2% of visits for
these cautious bots; real players who push their luck will fall more.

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

### Group gear (auras)

A few items help **everyone in the expedition** while their owner is inside.
The strongest of each bonus applies; two banners don't stack.

| Item | Slot | Party bonus |
|---|---|---|
| Caroler's Lantern | off-hand | +2 Wits |
| Yule-Log Cloak | armor | +1 armor |
| Star Topper | trinket | +1 damage |
| Festive Banner | trinket | +4% crit |
| Sleigh-Bell Collar | trinket | +10% XP |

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

- **The room message is the lobby.** Each room is a new message in the dungeon
  channel (set with the `DUNGEON_CHANNEL_ID` variable), built with Discord's
  Components V2 layout. Picking any action joins you; the first time, you pick
  a starting weapon.
- **Buttons, not typed commands.** Each problem has its button beside it, plus
  Guard, Patch up, 🎒 Character and 🏠 Back to town. Buttons are routed by
  their IDs, so they survive restarts. `/dungeon` opens your character anywhere.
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
  cog.py      the Discord layer: room message, private turn panels, housekeeping loop
  render.py   embeds for the expedition and characters
  db.py       SQLite tables in the bot's existing database
tools/render_art.py   renders missing art with OpenAI (run locally)
```

**Database tables (Phase 1):**

- `dungeon_players`: one JSON document per player: level, XP, stats, coins,
  Warmth, and every item they own with where it is (equipped, bag or stash)
- `dungeon_state`: key/value JSON: the current expedition (room, problems,
  who acted when, shield walls, story feed, room history) and the room message's ID

Later phases add `dungeon_graves` (floor, player, message, lootable items).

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

Decided (Dec 12): expeditions restart at floor 1; a few aura items help the
whole group; veterans keep full power but earn less. Decided (Dec 13): play is
asynchronous (every click a whole turn, no rounds); rooms advance by themselves;
a short countdown between expeditions.

1. What happens to Season 1 gear when Season 2 starts? Keep it, retire it to a
   trophy case, or something else?
2. Is the danger right once real people play? `MONSTER_DAMAGE_SCALE` and
   `CROWD_EXPONENT` in `engine/expedition.py` are the knobs.
