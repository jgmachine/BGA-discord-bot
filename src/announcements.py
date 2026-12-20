"""Update announcements the bot posts in its channel after a deploy.

To announce a change, add an entry at the END of ANNOUNCEMENTS with a new unique
id, today's date, and the channel it belongs in: "bga" (the BGA notifications
channel) for BGA features, "counting" for the counting game, "dungeon" for the
dungeon. (Big dungeon changes post their own announcement from src/dungeon/cog.py.) Write it for server
members, not developers: what they can now do, in plain words. Skip the entry
when the feature already announces itself where members will see it.

Each entry is published once:
- only the production bot posts (Railway's RAILWAY_ENVIRONMENT_NAME), unless
  ANNOUNCE_UPDATES=1 is set, so dev and local runs never post;
- an entry is recorded in the database before it is sent, so restarts,
  redeploys and failed sends never repost it;
- entries older than MAX_AGE_DAYS are recorded without posting, so a fresh
  database doesn't replay old news.
"""
import logging
import os
from datetime import date

import discord

MAX_AGE_DAYS = 14

ANNOUNCEMENTS = [
    {
        "id": "2026-12-13-bga-upgrades",
        "date": "2026-12-13",
        "channel": "bga",
        "title": "BGA tracking is back, plus new features",
        "lines": [
            "**`/bga_track` works again.** BGA started requiring a login, so the bot "
            "now has its own BGA account. Any table link works, including `tableview` links.",
            "**`/bga_link` takes your BGA username** — no more hunting for your player "
            "ID. If your turn pings never showed up, run it again.",
            "**Each tracked game gets its own thread** for turn pings, so this channel "
            "stays readable.",
            "**⏰ Timeout warnings:** you'll get a heads-up when you have under 3 hours "
            "left on your move.",
            "**🏆 Results:** when a game ends, the final standings are posted here.",
            "**`/bga_status`** shows whose turn it is in every tracked game.",
            "**`/bga_lfg`** finds players for a game: others click Join, and everyone "
            "gets pinged when the table is full.",
            "**Drafts and other simultaneous phases:** everyone who needs to act is "
            "pinged together in one message.",
        ],
    },
    {
        "id": "2026-12-13-12-days-of-counting",
        "date": "2026-12-13",
        "channel": "counting",
        "title": "🔔 Something is stirring…",
        "lines": [
            "Strange things are happening in <#968369030194929706>. Twelve days. "
            "Twelve rules. One true love. 🎁",
            "Go see for yourself.",
        ],
    },
    {
        "id": "2026-12-14-dungeon-fights-with-choices",
        "date": "2026-12-14",
        "channel": "dungeon",
        "title": "Fights with choices, lives, quicker chests and gifts",
        "lines": [
            "👀 **Monsters show what they'll do next round**, right on the board: go for someone by name, "
            "🌊 hit everyone, ⏳ wind up a huge blow, 🛡️ curl up, or 📯 call for backup. Plan around it: guard "
            "whoever's about to get flattened, or stop it first.",
            "⚡ **Stamina and special moves.** You build up to 3⚡, one a round you act, and your weapon "
            "has a special that spends it: 🔨 Smash stuns (and breaks a wind-up), 🗡️ Find the Gap never "
            "misses and hits a wind-up three times as hard, 〰️ Lash Them All hits every monster, "
            "🪡 Impale goes straight through armor and a curled-up guard, 📖 Recite sets them all on fire. "
            "Pick it from **⚔️ Pick your move**.",
            "🕯️ **The candle is now just lives.** Each run has 6: a fall costs one, a hearth gives one "
            "back, and when they're gone the run is over. Nothing burns down by the hour any more.",
            "🎁 **Treasure rooms open on the spot**: everyone inside gets coins and an item, and it's "
            "straight on to the next fork. Now and then it's an ambush, though.",
            "🤝 **Give items to each other**: **🎒 Character** → **🎁 Give an item**. On a run, to someone "
            "in your party; in town, to anyone. Uniques stay with whoever found them.",
        ],
    },
    {
        "id": "2026-12-15-dungeon-round-pictures",
        "date": "2026-12-15",
        "channel": "dungeon",
        "title": "Every round is a picture now",
        "lines": [
            "🖼️ **Each round posts one picture** instead of a wall of text: every monster in its own "
            "frame, and under it the people who hit it, with their damage. The biggest hitter gets **MVP**.",
            "🎭 **Monsters change as the fight goes.** They look hurt, then battered, glow red as they "
            "wind up, lunge when they attack, see stars when stunned, and lie broken when they're beaten.",
            "📜 Want every swing? Tap **Play-by-play** under the picture.",
            "🗺️ Rooms are named by where they are now, like **Floor 3-2**, and the round count starts "
            "over in each room. Eight new rooms to fight through, too.",
        ],
    },
    {
        "id": "2026-12-16-dungeon-characters",
        "date": "2026-12-16",
        "channel": "dungeon",
        "title": "Make your own emoji character",
        "lines": [
            "🎨 **You have a face now.** Everyone shows up in the round picture as an emoji character. "
            "Make yours in **🎒 Character → 🎨 Look**: pick a face, skin tone, hair and hair colour.",
            "😣 **Your face reacts to the fight:** 🤩 when you're the MVP, 😣 when you take a big hit, "
            "😰 when you're nearly down, 😴 when you sit a round out, 😵 when you fall.",
            "🎩 **Hats are found, not picked.** Clear rooms to find them (every boss drops one), then wear "
            "the one you like. It's December, so the first hat anyone finds is a 🎅 **Santa hat**.",
        ],
    },
    {
        "id": "2026-12-17-dungeon-harder",
        "date": "2026-12-17",
        "channel": "dungeon",
        "title": "The dungeon bites back",
        "lines": [
            "🩸 **Monsters hit harder.** Expect to fall now and then: watch your HP, bandage, and guard.",
            "💥 **Huge blows can't be dodged** and land three times as hard. When a monster winds up, "
            "**stun it** or **guard** whoever it's aiming at.",
            "💤 **Forgot to pick a move?** You still swing, half as hard (no XP for it). Pick a move to do better.",
            "📈 When someone joins mid-fight, monsters only grow by **what's left** of them, not what you "
            "already knocked off.",
        ],
    },
    {
        "id": "2026-12-17-dungeon-stop-motion",
        "date": "2026-12-17",
        "channel": "dungeon",
        "title": "The workshop is rebuilt, puppets and all",
        "lines": [
            "🧸 **The whole dungeon has a new look:** handmade felt-and-wood puppets, cotton-wool snow, "
            "and toys that have clearly lost their minds. Every monster, room and the map are repainted.",
            "🗺️ **The map is a felt board now**, with button-and-spool scenery and felt room tokens.",
            "🔄 **A fresh run starts now.** Anyone who was inside was carried home with everything they'd "
            "found: levels, gear, stashes and hats are all kept.",
        ],
    },
    {
        "id": "2026-12-17-dungeon-level-scaling",
        "date": "2026-12-17",
        "channel": "dungeon",
        "title": "Monsters size you up",
        "lines": [
            "📈 **Monsters now match the party's level.** When the people in a fight are well above the "
            "floor's level, the monsters get tougher and hit harder, so high levels still get a real fight.",
            "🧮 It goes by the **average level of who's fighting**, and when someone strong joins mid-fight, "
            "only what's left of the monsters toughens up.",
            "🌱 Newcomers still get their rookie's luck on floors above their level.",
        ],
    },
    {
        "id": "2026-12-17-dungeon-journey",
        "date": "2026-12-17",
        "channel": "dungeon",
        "title": "The Journey South: five regions, all the way to Krampus",
        "lines": [
            "🗺️ **The way down is now a journey through five regions:** 🧸 the Toy Workshop, 🍭 the Peppermint "
            "Woods, 🍬 the Gumdrop Shallows, 🧊 the Frozen Caverns and, at the very bottom, 🔥 the Coal Pit.",
            "👑 **Every region ends in its own boss:** the Nutcracker Sentry, the Candy Cane Colossus, the "
            "Marshmallow Kraken, the Icebound Carousel, and Krampus himself. Beat Krampus to win the run.",
            "👾 **Twelve new monsters and three new bosses** to meet along the way, from Sugarplum Sprites to "
            "the Naughty List.",
            "📖 **🗺️ Map now shows the whole journey** on a storybook map: the regions the server has reached, "
            "a tick on every boss it has beaten, and ❔ where nobody has been yet.",
            "🌍 **World level:** every time a run is won, the world level goes up for good. Monsters get "
            "tougher and loot gets richer, so the journey keeps up as everyone gets stronger.",
            "🔄 The run that was going on was closed so the new map could start. Everyone inside was carried "
            "home with all their loot, and levels, gear and stashes are kept.",
        ],
    },
    {
        "id": "2026-12-19-dungeon-moves-carry",
        "date": "2026-12-19",
        "channel": "dungeon",
        "title": "The Workshop Below · Your party keeps going while you’re away",
        "lines": [
            "🧭 **Press Play** and choose a move to join, or vote at a fork. Balanced takes over while you’re "
            "away. Switch to Guardian, Medic, Scout or Striker any time. Automatic actions earn normal XP.",
            "🔁 Pick a move for one round or tap **Repeat in room**. Choose a strategy to stop repeating.",
            "📖 Open **History** for earlier rounds and **Scouting report** for party stats and threats. "
            "Check **Map** after beating a boss for a group photo.",
            "☕ Someone guarded or healed you? Leave them a private thank-you in **Play**.",
            "💥 **Monsters strike more often, and armor only takes off up to half a blow**, so ordinary hits "
            "matter again. Guard and bandage each other.",
            "🛡️ **A resisted weapon still does something** (no more glancing off for nothing), and your panel "
            "warns you when a monster resists your weapon, so you can swap to the spare in your bag.",
            "🎖️ **Veterans keep full coins and loot** in fights where the monsters have toughened to match. "
            "XP still shrinks on floors far below your level.",
        ],
    },
]


def announcement_embed(entry):
    embed = discord.Embed(
        title=f"📣 RAGE Bot update: {entry['title']}",
        description="\n".join(f"• {line}" for line in entry["lines"]),
        color=discord.Color.blurple(),
    )
    return embed


def should_announce():
    if os.getenv("ANNOUNCE_UPDATES", "").lower() in ("1", "true", "yes"):
        return True
    return os.getenv("RAILWAY_ENVIRONMENT_NAME") == "production"


async def announce_updates(bot, database, channels, today=None):
    """Post every announcement not yet published (production only).

    channels maps an entry's "channel" key ("bga", "counting", "dungeon") to a channel ID.
    """
    if not should_announce():
        logging.info("📣 Not the production bot; skipping update announcements")
        return
    today = today or date.today()
    for entry in ANNOUNCEMENTS:
        if database.is_announced(entry["id"]):
            continue
        channel = bot.get_channel(channels.get(entry["channel"], 0))
        if channel is None:
            logging.error(f"📣 No {entry['channel']} channel for {entry['id']}; "
                          "it waits for the next start")
            continue
        # Record before sending: a failed or interrupted send loses the post
        # rather than ever posting it twice.
        database.mark_announced(entry["id"])
        if (today - date.fromisoformat(entry["date"])).days > MAX_AGE_DAYS:
            logging.info(f"📣 Skipping old announcement {entry['id']}")
            continue
        try:
            await channel.send(embed=announcement_embed(entry))
            logging.info(f"📣 Posted announcement {entry['id']} in {entry['channel']}")
        except discord.HTTPException as e:
            logging.error(f"📣 Failed to post announcement {entry['id']} (not retried): {e}")
