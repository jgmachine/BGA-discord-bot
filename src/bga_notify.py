"""Discord messages about tracked BGA games: turn pings, threads, results, clock warnings."""
import logging

import discord

from src.database import Database

# Threads auto-archive after a week without messages; posting reopens them.
THREAD_ARCHIVE_MINUTES = 10080
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def display_name(game_name):
    """Game names are stored as scraped, with quotes ('"Agricola"')."""
    return (game_name or "BGA game").strip().strip('"')


def mention_for(database: Database, bga_id):
    """Discord mention for a linked BGA player, or None."""
    discord_id = database.get_discord_id_by_bga_id(str(bga_id))
    return f"<@{int(discord_id)}>" if discord_id else None


async def create_game_thread(bot, database: Database, game, notify_channel_id):
    """Post a starter message in the notify channel and open a thread for the game."""
    channel = bot.get_channel(notify_channel_id)
    if channel is None:
        logging.error(f"Channel {notify_channel_id} not found; no thread for game {game.id}")
        return None
    name = display_name(game.name)
    try:
        starter = await channel.send(f"🎲 Now tracking **[{name}]({game.url})** (table {game.id})")
        thread = await starter.create_thread(
            name=f"{name} · {game.id}"[:100], auto_archive_duration=THREAD_ARCHIVE_MINUTES
        )
    except discord.HTTPException as e:
        logging.error(f"Could not create a thread for game {game.id}: {e}")
        return None
    database.set_game_thread(game.id, thread.id)
    logging.info(f"Created thread {thread.id} for game {game.id}")
    return thread


async def get_game_thread(bot, database: Database, game, notify_channel_id):
    """The game's thread, creating one if it has none or it was deleted."""
    thread_id = database.get_game_extras(game.id).thread_id
    if thread_id:
        thread = bot.get_channel(thread_id)
        if thread is None:
            try:
                thread = await bot.fetch_channel(thread_id)
            except (discord.NotFound, discord.Forbidden):
                thread = None
            except discord.HTTPException as e:
                logging.error(f"Could not fetch thread {thread_id}: {e}")
                return None
        if thread is not None:
            return thread
    return await create_game_thread(bot, database, game, notify_channel_id)


async def send_to_game(bot, database: Database, game, notify_channel_id, content=None, embed=None):
    """Send to the game's thread, falling back to the notify channel."""
    target = await get_game_thread(bot, database, game, notify_channel_id)
    if target is None:
        target = bot.get_channel(notify_channel_id)
    if target is None:
        logging.error(f"Channel {notify_channel_id} not found or bot lacks access")
        return None
    try:
        return await target.send(content=content, embed=embed)
    except discord.HTTPException as e:
        logging.error(f"Failed to send message for game {game.id}: {e}")
        return None


async def notify_turn(bot, bga_ids, game_id, database: Database, notify_channel_id: int):
    """Tell every player in bga_ids that it's their turn in a BGA game.

    Players with channel notifications on are mentioned together in one message
    in the game's thread; players with DMs on get their own DM.
    """
    logging.info(f"Notifying turn for BGA game {game_id}, players {bga_ids}")
    game = database.get_game_by_id(game_id)
    if not game:
        logging.error(f"Game {game_id} not found; cannot notify")
        return

    channel_mentions = []
    dm_users = []
    for bga_id in bga_ids:
        discord_id = database.get_discord_id_by_bga_id(str(bga_id))
        if not discord_id:
            continue
        discord_id = int(discord_id)
        prefs = database.get_notification_preferences(discord_id)
        if not prefs:
            logging.error(f"No notification preferences found for user {discord_id}")
            continue
        if prefs['channel_enabled']:
            channel_mentions.append(f"<@{discord_id}>")
        if prefs['dm_enabled']:
            dm_users.append(discord_id)

    name = display_name(game.name)
    if channel_mentions:
        sent = await send_to_game(
            bot, database, game, notify_channel_id,
            content=f"🎲 It's your turn {' '.join(channel_mentions)} in [{name}]({game.url})!",
        )
        if sent:
            logging.info("Turn notification sent successfully")

    for discord_id in dm_users:
        logging.info(f"Attempting to send DM to user {discord_id}")
        try:
            user = await bot.fetch_user(discord_id)
            dm_channel = await user.create_dm()
            await dm_channel.send(f"🎲 It's your turn in [{name}]({game.url})!")
            logging.info("Turn notification sent via DM successfully")
        except discord.Forbidden:
            logging.error(f"Could not send DM - user {discord_id} has DMs disabled")
        except discord.HTTPException as e:
            logging.error(f"Failed to send DM notification: {e}")
        except Exception:
            logging.exception(f"Unexpected error sending DM to {discord_id}")


async def warn_clock(bot, database: Database, game, bga_id, seconds_left, notify_channel_id):
    """Warn a linked player that their clock is running low."""
    mention = mention_for(database, bga_id)
    if not mention:
        return
    hours, rem = divmod(max(seconds_left, 0), 3600)
    left = f"{hours}h {rem // 60}m" if hours else f"{rem // 60} minutes"
    await send_to_game(
        bot, database, game, notify_channel_id,
        content=(
            f"⏰ {mention}, you have **{left}** left for your move in "
            f"[{display_name(game.name)}]({game.url}) before BGA counts it as a timeout!"
        ),
    )
    logging.info(f"Clock warning sent for game {game.id}, player {bga_id} ({seconds_left}s)")


def results_embed(database: Database, game, rows, endgame_reason):
    """Build the end-of-game embed from parsed results (best first)."""
    name = display_name(game.name)
    scored = [r for r in rows if r["rank"] is not None and r["score"] is not None]
    timed_out = "timeout" in (endgame_reason or "")
    if scored and not timed_out:
        winners = [r for r in scored if r["rank"] == scored[0]["rank"]]
        who = " & ".join(r["name"] or "?" for r in winners)
        title = f"🏆 {who} {'win' if len(winners) > 1 else 'wins'} {name}!"
        color = discord.Color.gold()
    elif timed_out:
        title = f"⌛ {name} ended: a player ran out of time"
        color = discord.Color.dark_grey()
    else:
        title = f"🏁 {name} has ended"
        color = discord.Color.dark_grey()

    lines = []
    for r in rows:
        place = MEDALS.get(r["rank"], f"#{r['rank']}") if r["rank"] is not None else "•"
        who = r["name"] or "?"
        mention = mention_for(database, r["bga_id"])
        if mention:
            who = f"{who} ({mention})"
        extra = []
        if r["score"] is not None:
            extra.append(f"{r['score']} pts")
        if r["elo_change"]:
            extra.append(f"{r['elo_change']:+d} ELO")
        lines.append(f"{place} {who}" + (f": {', '.join(extra)}" if extra else ""))

    embed = discord.Embed(title=title, url=game.url, description="\n".join(lines) or None,
                          color=color)
    embed.set_footer(text=f"Table {game.id}")
    return embed


async def post_results(bot, database: Database, game, rows, endgame_reason, notify_channel_id):
    """Post the results in the notify channel, then close the game's thread."""
    embed = results_embed(database, game, rows, endgame_reason)
    channel = bot.get_channel(notify_channel_id)
    if channel is not None:
        try:
            await channel.send(embed=embed)
        except discord.HTTPException as e:
            logging.error(f"Failed to post results for game {game.id}: {e}")

    thread_id = database.get_game_extras(game.id).thread_id
    if not thread_id:
        return
    try:
        thread = bot.get_channel(thread_id) or await bot.fetch_channel(thread_id)
        await thread.send(f"🏁 Game over! Results are posted in <#{notify_channel_id}>.")
        await thread.edit(archived=True)
    except discord.HTTPException as e:
        logging.error(f"Could not close thread {thread_id} for game {game.id}: {e}")
