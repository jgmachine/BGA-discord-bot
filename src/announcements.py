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
        "id": "2026-12-13-dungeon-chests-and-gifts",
        "date": "2026-12-13",
        "channel": "dungeon",
        "title": "Quicker chests, and gifts for your party",
        "lines": [
            "🎁 **Treasure rooms open on the spot.** No more picking locks for hours: walk in and "
            "everyone inside gets coins and an item, then it's straight on to the next fork.",
            "💥 **…usually.** Now and then the chest is a setup and monsters burst out. Win the fight "
            "and the chest is still yours, with a guaranteed item for everyone who helped.",
            "🤝 **Give items to each other.** Open your character (the **Character** button) and press "
            "**🎁 Give an item**. On a run you can hand things from your bag to someone in your party; "
            "in town, anything to anyone. Uniques stay with whoever found them.",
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
