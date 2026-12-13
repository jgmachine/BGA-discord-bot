"""Update announcements the bot posts in its channel after a deploy.

To announce a change, add an entry at the END of ANNOUNCEMENTS with a new unique
id and today's date. Write it for server members, not developers: what they can
now do, in plain words.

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
        "title": "The 12 Days of Counting 🎄",
        "lines": [
            "**From Dec 13 to Dec 24, <#968369030194929706> gets a new rule every day**, "
            "from counting in French to counting down to Goose Day with six hidden numbers.",
            "**Win gifts:** hit a hidden number on day N to win N of that day's gift. "
            "`/counting_gifts` shows who's collected the most.",
            "**Christmas morning:** the bot sings the channel's recap and crowns the "
            "top collector its True Love 💝",
            "The scoreboard is dressed up for the holidays through New Year's Day.",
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


async def announce_updates(bot, database, channel_id, today=None):
    """Post every announcement not yet published (production only)."""
    if not should_announce():
        logging.info("📣 Not the production bot; skipping update announcements")
        return
    channel = bot.get_channel(channel_id)
    if channel is None:
        logging.error(f"📣 Channel {channel_id} not found; announcements wait for next start")
        return
    today = today or date.today()
    for entry in ANNOUNCEMENTS:
        if database.is_announced(entry["id"]):
            continue
        # Record before sending: a failed or interrupted send loses the post
        # rather than ever posting it twice.
        database.mark_announced(entry["id"])
        if (today - date.fromisoformat(entry["date"])).days > MAX_AGE_DAYS:
            logging.info(f"📣 Skipping old announcement {entry['id']}")
            continue
        try:
            await channel.send(embed=announcement_embed(entry))
            logging.info(f"📣 Posted announcement {entry['id']}")
        except discord.HTTPException as e:
            logging.error(f"📣 Failed to post announcement {entry['id']} (not retried): {e}")
