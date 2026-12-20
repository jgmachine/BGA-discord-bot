# The Workshop Below: a Discord dungeon crawler

*Design doc, draft 3 (Dec 13, 2026): a slow MUD, in beta, with the combat overhaul (to-hit rolls, damage types and weaknesses, effects, minimum parties). Numbers are starting points to tune in playtesting.*

## The pitch

Something went wrong beneath the North Pole. In **#the-dungeon**, a shared expedition
fights its way down one round an hour, like an old MUD: you pick your move, the
hour strikes, and the channel gets the story of the round, every blow both ways. No classes: your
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

## How it plays: a slow MUD you have to show up for

The first version was instant: every click was a whole turn, so you could click
as fast as you liked. It didn't feel like a game. Now the world moves in hourly
rounds, and being there each hour is what matters.

**Principles**

1. **One round an hour, on the hour.** Nothing happens between rounds except
   drinking eggnog or throwing fruitcake.
2. **One move per round.** You pick it any time before the hour; it counts for
   that round only. Miss a round and your character stands around.
3. **Once you join a floor, you're in until it's done.** No running home. Idle
   people can still be hit, so teammates look after each other.
4. **Every round is posted in the channel**, blows both ways, so anyone can
   scroll back and read how the fight went.

### The room board

- There is **one expedition at a time**, and its **room board** sits at the
  bottom of the channel: the room's art, its problems, the countdown to the next
  round ("Round 8 in 23 minutes · 2 of 3 ready"), and who's in the fight with
  their HP and move (✅ picked, 💤 not yet).
- **Pick your move** opens your private panel: what happened to you since you
  last looked, your HP and bag, and the moves you can pick. Picking edits the
  same panel.
- After each round the bot posts that round's log and moves the board below it.
  If chat buries the board, it comes back down when something changes (or after
  10 minutes).

### Moves

- **Attack** a monster, **pick** a lock, **disarm** a trap, **wrangle** a hazard.
  If your target is already dealt with by the time the round runs, you fight
  wherever you're needed.
- **🛡️ Guard the party:** soak part of every hit anyone takes this round (a
  shield soaks much more). It can't take you below 1 HP.
- **🩹 Bandage** anyone in the fight (or yourself); an eggnog flask in your
  off-hand makes it a stronger patch-up. **🥛 Hand someone your eggnog** to give
  them a big heal from your bag.
- **Between rounds:** drink eggnog or throw a fruitcake at once.

### A round

1. Everyone who picked a move acts; everyone else stands around (and anyone
   dazed loses the round).
2. The room answers: each monster strikes whoever attacked it, or anyone in the
   fight at random, idle or not, once per 4 people in the fight. Traps may catch
   someone; hazards count down a round and go off on everyone.
3. Wounds bleed, fires burn, and effects wear off.
4. Anyone at 0 HP falls. **If everyone in the fight fell, the monsters recover
   to full.** If the room is clear, everyone who helped gets their share and the
   next room opens by itself. Everyone who acted earns a little XP.

### Combat that feels real

- **Every swing rolls to hit:** 75% against an average foe, +3% per point in
  your weapon's stat, minus the monster's evasion (nimble mice and porcelain
  dolls are hard to hit), minus 25% while blinded or 20% while tangled; never
  below 20% or above 95%. Monsters roll too: 80% minus your dodge.
- **Damage types.** Weapons do 🔪 slashing (daggers, whips), 🪡 piercing
  (spears), 🔨 crushing (hammers, fruitcake) or 🔥 flame (tomes; the Garland
  Chain). Every monster is made of a **material** (`content/materials.yaml`)
  that is weak to one type (×2) and resists another (×½). Monster armor takes
  half a point per point off each hit; a hit reduced to nothing glances off.
- **Discovery.** Weaknesses start hidden (❔ on the board). The first hit of a
  type that lands on a weakness or resistance announces it in the log, and from
  then on the board and the move buttons show it, for everyone, across
  expeditions (`Expedition.known`, wiped only by a reset).
- **Effects.** Hammers can daze (the monster skips its next strike), slashing
  hits can open a bleeding wound (1 a round for 2 rounds), flame can set a foe
  burning (1–2 a round for 2 rounds). Monsters inflict effects back
  (`inflicts` in `monsters.yaml`): bleed, daze (you lose your next move), blind
  (worse aim for 2 rounds), tangle (worse aim and no dodging for a round). A
  bandage stops bleeding and clears blind and tangle. Effects put on you during
  the room's answer start counting next round.
- **Every floor is built for a minimum party** (`party` in `world.yaml`: 2, 3,
  4). A room is sized for `max(that, people in the fight) ** 0.8`, so fewer
  people still face a full-size room and every extra person helps. When more
  join than a room was built for, what's left of it grows to match.
- **The numbers are a secret.** Players are only told that it gets tougher the
  deeper you go and that more people, and stronger ones, help. With too few in
  the fight the board hints "the monsters here look like a lot for so few";
  a wipe says "the deeper you go, the more hands it takes".
- **A party with a bit of everything does best:** floor 1 is mostly tin (weak
  to crushing, tough against slashing) with gingerbread, plush and paint mixed
  in; locks want Wits, traps Agility, hazards Might.

### Floors, falls and endings

- **Joining** puts you in at full HP. A cleared room heals everyone inside 30%.
- **Finishing a floor** carries everyone in it back to town with their loot.
  Picking a move on the next floor joins it again.
- **Falling** loses your bag (not consumables) and carried coins, and you spend
  2 rounds in the infirmary. The expedition carries on for everyone else.
- **Victory:** the boss falls, everyone inside is carried home with a bonus, and
  **the next expedition opens after a 3-minute countdown**, starting at floor 1.
- **Abandoned:** after 48 hours with nobody in the fight, the expedition ends and
  the next one counts down the same way.

### Pace (simulated)

Over 4 simulated days, with people showing up for about a third of the rounds
(more in the evening, little at night):

| Party | Rooms cleared | Reaches | Falls | Wipes |
|---|---|---|---|---|
| 1 (always there) | 4 | floor 2 | 5 | 5 |
| 1 | 1–2 | floor 1 | 7 | 7 |
| 2 (half the rounds) | 5–6 | floor 2, stalls | 7 | 3 |
| 4 | 7 | floor 3 | 4 | 1 |
| 4 (60% of rounds) | 13 | wins in ~4 days | 2–3 | 0 |
| 10 | 9 | floor 3 | 8 | 0 |

A floor 1 room takes about 4–8 rounds; deeper rooms more. A full expedition
takes about a week for a party that shows up a third of the time. The knobs are
`MONSTER_HP_SCALE`, `OBSTACLE_SCALE`, `MONSTER_DAMAGE_SCALE`, `MONSTER_ARMOR`,
`FLOOR_GROWTH` and `PARTY_EXPONENT` in `engine/expedition.py`.

## Scaling with no cap

- **Monster health** in a room scales with the party it's built for (never
  less than the floor's minimum party) to the power 0.8, and the number of blows
  monsters throw grows with the party too.
- **Rookie's luck:** a newcomer below a floor's level fights as if they were
  closer to it (+1 damage and +3 HP per level of difference), so anyone can help.
- **Veterans keep full power but earn less.** Each floor has a level (floor 1:
  1, floor 2: 3, floor 3: 5). Players more than 2 levels above it earn 20% less
  XP and loot chance per extra level, down to 25%.
- **Personal loot:** everyone who contributed to a room gets their own roll.

**Balance, from simulated drop-in play** (bots visiting about 4 times a day for
6–15 actions, retreating when hurt): 3 players win about every 5 days, 8 players
about every 2.5 days, 20 players about once a day. Falls run 1–2% of visits for
these cautious bots; real players who push their luck will fall more.

## Runs: a rogue-like (draft 4)

Every expedition is a **run** on a freshly drawn map, and the first few are expected to fail.
What carries over between runs is the rogue-lite part: levels, stashes, uniques, and every weak
spot anyone has found.

- **The map.** Each floor is `rooms` steps deep (world.yaml). A step offers 1–3 rooms, each
  linked to one or two in the next step, with no paths crossing. The last floor ends in a boss
  picked from `bosses`. Rooms are ⚔️ fight, 💀 elite (one monster with a twist, ×1.8 HP, sure
  loot, 35% chance of a unique for one helper), 🎁 treasure (opens on the way in, Slay the
  Spire style: double coins and a better item for everyone inside, no round spent; 15–25% of
  the time, by floor, it's an ambush: a fight first, then sure loot and double coins),
  🔥 hearth (heal 60%, clear effects, full ⚡, a life back; no fight), ❓ odd find (one poke: an
  item, a unique, a stat point, a life, a party heal, a nasty surprise or an ambush) and 👑 boss.
  A quarter of rooms past the first step are ❔ until someone walks in.
- **Crossroads.** Every floor opens on a fork, and so does every room with two ways on. The
  party gets the round (an hour) to vote with their move (`go:<node>`); voting joins you. Most
  votes wins, a tie is a coin flip, no votes and the lights pick. Bandages work; nothing attacks.
- **Lives** (🕯️, stored as `candle`). 6 per run (short wick: 4). A fall costs one, a hearth
  gives one back. At zero the run fails: everyone inside loses their bag, and a new run opens
  after the usual countdown. Nothing burns down by the hour any more (the candle used to: 16
  flames, one every 8 rounds; a run from then converts in proportion on the first tick).
- **Twists** (twists.yaml): one per run, sometimes two (power cut, frozen pipes, sugar rush,
  overstock, short wick, kind elves, night shift). Monsters in fights can roll armored, frenzied,
  regenerating, gilded (gold material: a new weakness) or giant.
- **Uniques** (items.yaml, `unique: true`): never random drops, one of each per player. Powers:
  flinch, sure-hands, reveal, keep-half, crush-heal, plus an aim aura.
- **The map image** is drawn by `mapdraw.py` with Pillow: the felt map board
  (art/maps/workshop) and painted medallions (art/icons), with procedural ink paths, the trail in
  red, cleared rooms stamped, unreachable rooms faded, open doors ringed gold with vote counts,
  and the candle on a plaque. The board carries it (alone, big, at a fork); 🗺️ Map shows it
  privately; a run record with the final map is posted when a run ends.

Balance (simulated, 10 days, people showing up 35–60% of hours): solo and pairs burn out on
floors 1–2; four casual players win about one run in sixteen; four keen players win from about
their third run on.

## Fights with choices: intents and stamina (phase 1)

Slay the Spire's lesson without its deck: show what the enemy will do, and give each person a
resource to spend on an answer. Gear decides your answer, so loot (and gifting it) is the
deck-building.

- **Intents.** At the end of every round each monster plans the next one, and the board shows
  it under the monster. Weights per monster in monsters.yaml (`intents:`), default single 55,
  sweep 15, windup 15, shield 15.
  - 🎯 **single:** goes for a named person (all its blows that round).
  - 🌊 **sweep:** hits everyone standing, about 1.5 blows' worth shared out (at most 0.6 a
    person). A guard only covers themselves.
  - ⏳ **windup** → 💥 **charged:** a round winding up (no attack), then a 2× blow on the named
    person. Two rounds of warning. A stun breaks it; a guard can still soak it.
  - 🛡️ **shield:** curls up: no attack, and hits on it do half (Impale goes through).
  - 📯 **summon:** a half-size monster of the floor joins, once per monster, up to 4 in a room.
  - Not the same trick twice running (shield, summon, a wind-up right after landing one).
- **Stamina ⚡.** 0–3 a person. Join a fight with 1; +1 each round you act (and at a fork);
  a hearth fills it; it's gone when you leave the floor.
- **Specials** (characters.py `SPECIALS`), one per weapon family, picked from a dropdown on the
  panel (greyed out until you can afford it):
  - 🔨 hammer **Smash** (2): +50% damage, +20 aim, stuns (a boss only loses a wind-up).
  - 🗡️ dagger **Find the Gap** (2): never misses; ×3 on something winding up, ×1.5 otherwise.
  - 〰️ whip **Lash Them All** (3): 70% of a hit on every monster.
  - 🪡 spear **Impale** (2): +50% damage, +20 aim, ignores armor and a curled-up guard.
  - 📖 tome **Recite** (2): every monster burns for 3 rounds, and their weak spots are revealed.
  - 👊 unarmed **Haymaker** (2): double damage, +20 aim.

Balance with intents and specials (simulated like above, the bots guarding against a huge blow
aimed at them and using specials when they can): about the same as before for casual groups,
better for groups that show up (four keen players: ~3.8 wins in 10 days; six at 50%: ~3).

Phase 2 (not built): breakable parts on elites and bosses, and specials from off-hands and
uniques.

## Characters: no classes

### Stats

Small numbers that grow fast. Everyone starts with 3 in each stat and **10 HP**,
and gets **3 points per level** to spend freely.

| Stat | Does |
|---|---|
| **Might** | Hammers and spears hit harder and truer; wrangling hazards |
| **Agility** | Daggers and whips hit harder and truer; dodge, crits; disarming traps |
| **Wits** | Tomes (spells) hit harder and truer; bandaging; picking locks |
| **Vitality** | Max HP (4 + 2 per point, + 1 per level) |

### Levels

- **XP to the next level** is `25 × level`: about level 2 in your first room,
  level 3–4 by the end of floor 1.
- You earn a little XP for every round you act, and more from rooms you helped
  clear, scaled by your share of the work. Level-ups are announced in the log.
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
| Hot Cocoa | Heals |
| Fruitcake | Heavy, so it doesn't stack. Throw it for big damage |
| Peppermint Bark | Cures being frozen |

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
  choices, and a merchant who sells cocoa and
  eggnog and buys junk.
- **Coins** drop in rooms and come from selling at the merchant.

## Social features

- **The story feed** in #the-dungeon: deaths, legendary drops, new depth records,
  bosses felled.
- **Gifting:** hand Hot Cocoa or items to another player.
- **The weekly Krampus raid (later):** a boss with one HP pool that everyone
  chips away at all week. Everyone who contributed gets rewards.
- **Leaderboards:** deepest floor, most rooms cleared, most generous gifter.

## The round picture (scene)

Each fight round posts **one picture and a line or two**, not a wall of text. The full
play-by-play is behind a 📜 button, shown privately.

- **The picture** (`src/dungeon/scene.py`) is drawn from the round's scene data
  (`Dungeon._scene`, stored on the round's log), so it can be drawn whenever it's posted.
  The room's painting sits blurred behind; each foe gets its own frame; the people who hit
  a foe are gathered under it with the damage they did (the biggest hitter is MVP); everyone
  else (guarding, bandaging, idle, fallen) sits in a strip along the bottom. Each portrait is
  ringed by that person's HP. With a crowd, rows stop at three per foe and the rest show as
  "+N more", so 20+ people fit.
- **Foes change as the fight goes.** Every monster has painted states besides its portrait:
  hurt, battered, winding up, attacking, stunned and defeated (`art/<folder>/states/`). The
  state comes from `Dungeon.foe_state`: defeated, then stunned, then winding up, then battered
  (30% or less left), then attacking (a sweep or a huge blow), then hurt (70% or less), else calm.
  The board's monster picture uses the same state. A state without a painting falls back to
  the portrait.
- **Damage is credited per person and foe** by comparing each problem's progress before and
  after that person's move, so splashes and specials count without bookkeeping in every move.
- **History.** Every round is kept in `dungeon_history` (who picked what and when, HP, foes,
  intents, damage per person, the log lines). `/dungeon_history` gives admins a JSON-lines file
  to look at how games go; the 📜 button reads the round's lines from it.

## How it lives in Discord

- **The room message is the lobby.** Each room is a new message in the dungeon
  channel (set with the `DUNGEON_CHANNEL_ID` variable), built with Discord's
  Components V2 layout. Picking any action joins you; the first time, you pick
  a starting weapon.
- **Buttons, not typed commands.** The board has **Pick your move** and
  🎒 Character; moves are picked in your private panel. Buttons are routed by
  their IDs, so they survive restarts. `/dungeon` opens your character anywhere.
- **Private results:** each player's action results, inventory, loot and town
  menus are ephemeral (only that player sees them).
- **One-time reset:** a `data_version` key in `dungeon_state` wipes characters
  and the expedition once when a new version needs it (the beta started fresh).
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
  news since they last looked, and every item they own with where it is (equipped, bag or stash)
- `dungeon_state`: key/value JSON: the current expedition (room, problems,
  members, this round's moves, round logs waiting to be posted, room history),
  the board message's ID, `data_version` and the one-time announcement flags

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

> A photographed miniature from a vintage 1960s-style holiday stop-motion TV
> special: handmade felt, wool, painted-wood and wire puppets with visible
> stitching, tabletop sets of cardboard, balsa, glitter and cotton-wool snow,
> warm candy colors under studio lamps. Cute and silly, but a little unhinged.
> (Full text in `prompts.json`.)

Until Dec 17, 2026 the style was dark-fairytale gouache; everything was repainted
then, and the map became a felt board. Rooms are painted empty ("no elves, people
or puppets in view") so the monsters stand out. All 84 monster state pictures were repainted the same day.

**Art naming:** `zones/<id>`, `rooms/<id>`, `monsters/<id>`, `bosses/<id>`,
`items/<id>`, `events/<id>`. The style test produced `zones/toy-workshop`,
`zones/frozen-caverns`, `monsters/nutcracker-sentry`,
`monsters/breathing-present` and `bosses/krampus`.

**Estimated art budget:** Season 1 needs about 150 images, roughly $8–10.

## Roadmap

| Phase | Target | Contents |
|---|---|---|
| **1. The Toy Workshop** | ~Dec 23 | The engine, the shared expedition, floors 1–3, about 12 monsters, about 40 base items plus bonuses, leveling, inventory, gear, gentle death, the town menu, art for all of it |
| **2. The Frozen Caverns** | ~Dec 27 | Floors 4–6, ghosts, gravestones, the merchant, gifting |
| **3. The Wrapping Depths** | ~Dec 31 | Floors 7–9, solo runs, leaderboards |
| **4. The Coal Pit** | New Year | Krampus as floor 10 and the weekly raid |

## Open questions

Decided (Dec 12): expeditions restart at floor 1; a few aura items help the
whole group; veterans keep full power but earn less. Decided (Dec 13): play is
asynchronous (every click a whole turn, no rounds); rooms advance by themselves;
a short countdown between expeditions. Decided later (Dec 13): instant play
didn't feel right, so the dungeon became a slow MUD in beta: hourly rounds, one
move per round, in for the whole floor, idle people can be hit, teammates can
bandage and hand each other eggnog. Warmth and the retreat line were dropped.

1. What happens to Season 1 gear when Season 2 starts? Keep it, retire it to a
   trophy case, or something else?
2. Is the danger right once real people play? `MONSTER_DAMAGE_SCALE` and
   `CROWD_EXPONENT` in `engine/expedition.py` are the knobs.

## Harder fights (Dec 17, 2026)

A day of history showed nobody falling and ~45% of turns idle. Changes:
monster blows ×0.8 (was ×0.6); a wound-up 💥 blow can't be dodged and lands ×3 (was
×2, dodgeable): stun it or guard the target; someone with no move swings at a random
monster at half strength (no XP or ⚡); a room grows for late joiners only by what's
left of it. Simulated over 10 days: falls about double, runs fail more often with few
people around, and more rooms get cleared thanks to the idle swings.

## Monsters match the party's level (Dec 17, 2026)

Floors are tuned for levels 1, 3 and 5, but a fresh run sends seasoned players back to
floor 1. Now, when the average level of the people in the fight is more than one above
the floor's level, each level beyond that gives monsters +10% HP and +5% damage
(traps and hazards too). It's set when a room is built and when someone joins (only
what's left grows), and noted once in the log. Simulated: a level-5 party on a fresh
run goes from much easier than a level-1 party (1.5 vs 2.8 failed runs in 10 days) to
a little easier (2.3).

## The Journey South (Dec 17, 2026)

The way down is a journey through five regions, one per floor, each with its own rooms, monsters,
boss, felt map board and region painting. The idea came from the classic holiday-film trip from the
North Pole through candy forests and gumdrop seas, with original names and art (no film references in
the prompts).

| Floor | Region | Level | Boss |
|---|---|---|---|
| 1 | The Toy Workshop | 1 | The Nutcracker Sentry (made gentler: 60 HP) |
| 2 | The Peppermint Woods | 3 | The Candy Cane Colossus |
| 3 | The Gumdrop Shallows | 5 | The Marshmallow Kraken |
| 4 | The Frozen Caverns | 7 | The Icebound Carousel |
| 5 | The Coal Pit | 9 | Krampus (the final boss; beating him wins the run) |

- **Region bosses.** Every floor ends in its boss (`floors.bosses` in world.yaml). Only the last
  floor's boss wins the run; the others pay everyone inside and open the next region
  (`Dungeon._boss_beaten`).
- **Monsters overlap neighbouring regions**: old workshop monsters drift into the Woods and Shallows,
  and the deep ones (porcelain doll, icicle bats) into the Coal Pit. 12 new monsters, 3 new bosses, 10 new materials.
- **`FLOOR_GROWTH` 0.25 → 0.12.** With five floors, 0.25 made the last regions unbeatable. Simulated
  ten days at 0.12 (4–6 players, levels 1 and 6): most runs reach floor 3, a few reach the Coal Pit,
  and an active group beats Krampus now and then (0.2–0.4 wins per ten days).
- **World level** (`Expedition.world`, carried run to run, with bosses beaten, wins and the deepest
  floor ever reached). Each won run adds one. Per level: monsters +8% HP (`WORLD_HP`) and +4% damage
  (`WORLD_DAMAGE`); XP and coins +10% (`WORLD_LOOT`). It answers "folks get stronger": level scaling
  covers who's in the fight, the world level covers how far the server has come.
- **The storybook journey map** (`mapdraw.draw_journey`, art `maps/journey` and `regions/*`): shown
  under the floor map behind 🗺️ Map. Regions the world has reached are painted, the rest grey with
  "?", a red tick on each boss beaten, the road walked this run in red, and the party's candle.
- The Nutcracker was marked beaten at launch: the server beat it when it guarded the old floor 3.
- `RUN_RESET` "2026-12-17-journey" closed run #2 so the five-region map could start.
- Art: 48 new pictures and all 90 new state pictures (the last nine were painted once the key's
  spend limit was raised).

## Moves carry over, and fights bite (Dec 19, 2026)

Three days of run #5 (`dungeon-history-3d.jsonl`, 67 rounds) showed half the hourly moves going
unpicked, so fights crawled (the Candy Cane Colossus took 13 rounds), idle players stood beside traps
and odd finds doing nothing (one sat alone in a room for six hours), monsters landed fewer than one
blow a round (mostly 0–2 damage, one fall in 52 rounds), slashing weapons did 0–1 against the
peppermint Colossus, and the level-8 party saw "veteran: reduced rewards" in 25 rooms.

- **A move repeats every round** until you change it, the room is done, or you fall (`exp.orders`
  is no longer cleared each round). A move whose target is gone becomes "fight wherever needed", as
  before. Handing over a drink is a one-off. The small per-round XP (`ACT_XP`) only goes to people
  who picked or re-picked a move that hour (`exp.picked`), so showing up still pays.
- **Someone who never picked a move in a room** still swings half-heartedly at monsters, and with no
  monsters left they now lend a hand with the hazard, trap, odd find or lock (`Dungeon._chore`).
- **Armor never takes more than half a blow** (`ARMOR_MAX` 0.5), yours or a monster's. Ordinary
  blows on well-armored players now hurt, and a resisted hit into a thick shell still does about a
  quarter instead of glancing off for nothing.
- **Monsters strike more often:** once a round per 3 people in the fight (`STRIKES_PER` 4 → 3).
- **Your panel warns you** when a monster in the room is known to resist your weapon, and says
  whether you have another kind of weapon in your bag to swap to (`Dungeon.resisted_by`).
- **The veteran cut no longer applies to coins and loot** for the levels monsters have already
  toughened to match (`level_over`). XP keeps the old cut: without it, simulated players levelled
  about twice as fast and hit level 20 within ten days. The note now reads "veteran: less XP" when
  only XP is cut.
- Simulated ten days against the code before this change (`balance8.py`, levels 3 and 8, 4–6
  players): runs reach deeper (6 players at level 8: 0 wins → 1.4 wins per ten days; 4 players
  0 → 0.2), levels grow a little faster (level 8 → 12–16 instead of 10–13), and simulated falls
  drop, because carried-over guards and bandages keep people up and fights end sooner.
