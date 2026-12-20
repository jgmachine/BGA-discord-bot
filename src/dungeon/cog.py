"""Discord layer for The Workshop Below: the room board, round logs, private orders
panels, character sheets and the loop that runs rounds on the hour. The game rules
live in engine/."""
import asyncio
import io
import json
import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from src import announcements
from src.config import Config

from . import avatar, render
from .db import DungeonDatabase, SqliteStore
from .engine import characters as ch
from .engine.content import load_content, validate
from .engine.expedition import Dungeon

logger = logging.getLogger("dungeon")
NO_PINGS = discord.AllowedMentions.none()
BUMP_COOLDOWN = 20        # seconds between moving the room board back to the bottom
BURIED_REPOST = 10 * 60   # chat this long below the board brings it back down even if nothing changed
LOUD_EVERY = 55 * 60      # at most one post an hour notifies people (the round); every other post is silent
LAYOUT_FORMAT = "stage1"  # the room board with one picture: the drawn fight, with emoji characters
RUN_RESET = "2026-12-17-journey"  # change to close the current run and start a fresh one, once
RUN_RESET_WHY = "the way down now runs through five regions, all the way to Krampus."
DATA_VERSION = "mud2"     # bump to wipe the dungeon once (characters and expedition): mud2 is the combat overhaul
STAT_BUTTONS = (("might", "💪"), ("agility", "🏃"), ("wits", "🧠"), ("vitality", "❤️"))


class DungeonCog(commands.Cog):
    def __init__(self, bot, config):
        self.bot = bot
        self.channel_id = config.dungeon_channel_id
        self.db = DungeonDatabase(config.database_path)
        self.db.create_tables()
        if self.db.get_state("data_version") != DATA_VERSION:
            # A new version of the game that old saves don't fit: everyone starts fresh, once.
            self.db.reset_game()
            self.db.set_state("data_version", DATA_VERSION)
            logger.info(f"🧹 Dungeon reset for version {DATA_VERSION}")
        self.content = load_content()
        problems = validate(self.content)
        if problems:
            logger.error(f"Dungeon content problems: {problems}")
        self.dungeon = Dungeon(self.content, SqliteStore(self.db))
        if self.db.get_state("run_reset") != RUN_RESET:
            # The dungeon changed under the current run (a new map): a fresh run, once.
            self.db.set_state("run_reset", RUN_RESET)  # first, so a crash can't repeat it
            self.dungeon.restart_run(time.time(), RUN_RESET_WHY)
            beaten = self.dungeon.exp.world.setdefault("bosses", [])
            if "nutcracker-sentry" not in beaten:  # the server beat it back when it guarded floor 3
                beaten.append("nutcracker-sentry")
            self.dungeon._save()
            logger.info(f"🔄 Dungeon run restarted ({RUN_RESET})")
        self.lock = asyncio.Lock()
        self.message = None   # the room board
        self.buried_at = 0.0  # when something was first posted below the board (0 = it's at the bottom)
        self.last_bump = 0.0
        self._state = {}      # dungeon_state values cached in memory, so the 2s loop doesn't hit the DB

    def state(self, key):
        if key not in self._state:
            self._state[key] = self.db.get_state(key)
        return self._state[key]

    def set_state(self, key, value):
        self._state[key] = value
        self.db.set_state(key, value)

    async def cog_load(self):
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    # --- the loop: rounds, logs, the board ---------------------------------------
    @tasks.loop(seconds=2)
    async def loop(self):
        try:
            now = time.time()
            async with self.lock:
                self.dungeon.tick(now)
                logs = self.dungeon.take_logs() if self.dungeon.exp else []
            await self.post_beta()
            await self.post_combat()
            await self.reword_combat()
            await self.post_runs()
            await self.post_notices()
            channel = self.channel()
            milestone = False
            for log in logs:
                scene = log.get("scene") or {}
                if channel is not None and (any(p.get("fell") for p in scene.get("people", []))
                                            or any(f["boss"] and f["state"] == "defeated"
                                                   for f in scene.get("foes", []))):
                    await self.post_round(channel, log)
                    milestone = True
            await self.sync_message(repost=milestone)
            await self.post_run_record()
        except Exception:
            logger.exception("Dungeon loop failed")

    async def post_round(self, channel, log):
        """A round: its picture and a line or two (or, without a picture, its words)."""
        try:
            files = await asyncio.to_thread(render.round_files, log)
        except Exception:
            logger.exception("Couldn't draw the round's scene; posting words instead")
            files = []
        await channel.send(view=render.round_log_view(self.dungeon, log, pictured=bool(files)),
                           files=files, allowed_mentions=NO_PINGS, silent=not self.take_loud())

    def take_loud(self):
        """True (and it's spent) if a post may notify people: once an hour at most. Kept in the
        database, so a restart can't make a second one."""
        now = time.time()
        if now - float(self.state("last_loud") or 0) < LOUD_EVERY:
            return False
        self.set_state("last_loud", str(int(now)))
        return True

    @loop.before_loop
    async def _before_loop(self):
        await self.bot.wait_until_ready()

    def channel(self):
        return self.bot.get_channel(self.channel_id)

    @commands.Cog.listener()
    async def on_message(self, message):
        """Anything posted below the board pushes it up; it comes back down before long."""
        if message.channel.id == self.channel_id and (self.message is None or message.id != self.message.id):
            if not self.buried_at:
                self.buried_at = time.time()

    async def sync_message(self, repost=False):
        """Keep the room board current: edit it in place, or post it afresh at the bottom
        for a milestone, a new room, or when chat has buried it."""
        d = self.dungeon
        channel = self.channel()
        if channel is None or d.exp is None:
            return
        now = time.time()
        serial = str(d.exp.serial)
        message_id = self.state("message_id")
        fresh = (repost or not message_id or self.state("message_format") != LAYOUT_FORMAT
                 or self.state("message_serial") != serial)
        buried = self.buried_at and now - self.buried_at >= BURIED_REPOST
        if not fresh and buried and now - self.last_bump >= BUMP_COOLDOWN:
            fresh = True
            self.last_bump = now
        if not fresh and not d.dirty:
            return
        if message_id and (self.message is None or str(self.message.id) != message_id):
            try:
                self.message = await channel.fetch_message(int(message_id))
            except discord.NotFound:
                self.message, fresh = None, True
        async with self.lock:
            view = render.room_layout(d, now)
            # Refresh on actual scene changes, including mid-round joins and gear changes.
            snapshot = d.live_scene() if ("scene", render.LIVE) in render.gallery_art(d) else None
            key = (serial, d.exp.number, d.exp.round_no, snapshot)
            reuse = not fresh and snapshot and key == getattr(self, "_picture_key", None)
            if not snapshot:
                files = render.room_files(d)
            elif not reuse:
                files = [await asyncio.to_thread(render.stage_file, snapshot)]
            d.dirty = False
        try:
            if not fresh:
                try:
                    attachments = list(self.message.attachments) if reuse else files
                    self.message = await self.message.edit(view=view, attachments=attachments,
                                                           allowed_mentions=NO_PINGS)
                    self._picture_key = key
                    return
                except discord.NotFound:
                    self.message = None
                    d.dirty = True
                    self.set_state("message_id", "")
                    return
            old = self.message
            self.message = await channel.send(view=view, files=files, allowed_mentions=NO_PINGS, silent=True)
            self._picture_key = key
            if old is not None:
                try:
                    await old.delete()
                except discord.HTTPException:
                    pass
        except Exception:
            d.dirty = True
            raise
        self.buried_at = 0.0
        self.set_state("message_id", str(self.message.id))
        self.set_state("message_serial", serial)
        self.set_state("message_format", LAYOUT_FORMAT)

    async def post_beta(self):
        """The one-time "rebuilt as a slow MUD (beta)" post. Production only, and claimed
        before sending so it can never post twice."""
        channel = self.channel()
        if channel is None or self.state("beta_posted") or not announcements.should_announce():
            return
        self.set_state("beta_posted", str(int(time.time())))
        self.set_state("opening_posted", self.state("opening_posted") or "superseded")
        view, files = render.beta_announcement(self.content)
        try:
            await channel.send(view=view, files=files, allowed_mentions=NO_PINGS, silent=True)
            logger.info("🛠️ Posted the dungeon beta announcement")
        except discord.HTTPException:
            logger.exception("Dungeon beta announcement failed (not retried)")

    async def post_combat(self):
        """The one-time "combat overhaul" post. Production only, claimed before sending."""
        channel = self.channel()
        if channel is None or self.state("combat_posted") or not announcements.should_announce():
            return
        self.set_state("combat_posted", str(int(time.time())))
        self.set_state("combat_reworded", "posted with the new wording")
        try:
            await channel.send(view=render.combat_announcement(), allowed_mentions=NO_PINGS, silent=True)
            logger.info("⚔️ Posted the dungeon combat overhaul announcement")
        except discord.HTTPException:
            logger.exception("Dungeon combat announcement failed (not retried)")

    async def reword_combat(self):
        """Once: the first combat post told everyone how many people each floor takes. Edit
        that post (the bot's own) to the new wording, which keeps the numbers secret.
        Claimed before editing, never retried, and it posts nothing new."""
        channel = self.channel()
        if channel is None or not self.state("combat_posted") or self.state("combat_reworded") \
                or not announcements.should_announce():
            return
        self.set_state("combat_reworded", str(int(time.time())))
        try:
            async for message in channel.history(limit=200):
                if message.author.id == self.bot.user.id and any(
                        render.COMBAT_TITLE in text for text in _texts(message.components)):
                    await message.edit(view=render.combat_announcement())
                    logger.info("⚔️ Reworded the dungeon combat overhaul announcement")
                    return
            logger.info("Dungeon combat announcement not found to reword (left as is)")
        except discord.HTTPException:
            logger.exception("Rewording the dungeon combat announcement failed (not retried)")

    async def post_runs(self):
        """The one-time "runs and the map" post. Production only, claimed before sending."""
        channel = self.channel()
        if channel is None or self.state("runs_posted") or not announcements.should_announce():
            return
        self.set_state("runs_posted", str(int(time.time())))
        try:
            async with self.lock:
                view, files = render.runs_announcement(self.dungeon)
            await channel.send(view=view, files=files, allowed_mentions=NO_PINGS, silent=True)
            logger.info("🗺️ Posted the dungeon runs announcement")
        except discord.HTTPException:
            logger.exception("Dungeon runs announcement failed (not retried)")

    async def post_run_record(self):
        """When a run ends (won or failed), its record and final map, once per run. Claimed
        before sending, never retried."""
        d = self.dungeon
        channel = self.channel()
        exp = d.exp
        if channel is None or exp is None or exp.active or exp.status not in ("victory", "failed") \
                or not exp.nodes:
            return
        key = f"run_record_{exp.number}"
        if self.state(key):
            return
        self.set_state(key, str(int(time.time())))
        async with self.lock:
            view = render.run_record(d)
            files = [render.map_file(d)]
        try:
            await channel.send(view=view, files=files, allowed_mentions=NO_PINGS, silent=True)
        except discord.HTTPException:
            logger.exception(f"Dungeon run record for run {exp.number} failed (not retried)")

    async def post_notices(self):
        channel = self.channel()
        while self.dungeon.notices and channel is not None:
            await channel.send(self.dungeon.notices.pop(0), allowed_mentions=NO_PINGS, silent=True)

    # --- buttons -----------------------------------------------------------------
    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("dgn:"):
            return
        try:
            await self.handle(interaction, cid)
        except Exception:
            logger.exception(f"Dungeon interaction {cid} failed")
            if not interaction.response.is_done():
                await interaction.response.send_message("Something went wrong in the dungeon. Try again.",
                                                        ephemeral=True)

    async def handle(self, interaction, cid):
        """The board's button opens your private panel; moves picked there ("dgn:o:" buttons,
        the "dgn:h" help dropdown) and drinks ("dgn:pu:") update it in place."""
        user = interaction.user
        now = time.time()
        d = self.dungeon
        if cid == "dgn:me":
            await self.open_panel(interaction)
            return
        if cid.startswith(("dgn:log:", "dgn:page:")):  # a round's full play-by-play, just for you
            _, _, run, round_no = cid.split(":")
            entry = self.db.round_entry(int(run), int(round_no))
            if entry is None:
                await interaction.response.send_message("That round's play-by-play isn't kept anymore.",
                                                        ephemeral=True)
            else:
                view = render.round_details_view(d, json.loads(entry))
                if cid.startswith("dgn:page:"):
                    await interaction.response.edit_message(view=view)
                else:
                    await interaction.response.send_message(view=view, ephemeral=True)
            return
        if cid == "dgn:album" and d.exp:
            card = d.exp.world.get("album", {}).get(interaction.data["values"][0])
            if card:
                await interaction.response.defer(ephemeral=True, thinking=True)
                photo = await asyncio.to_thread(render.scene.postcard, card)
                await interaction.followup.send(
                    f"📸 **{card['zone']}** · Run #{card['run']} · We beat {card['name']}!",
                    file=discord.File(io.BytesIO(photo), filename="souvenir.webp"),
                    ephemeral=True, allowed_mentions=NO_PINGS)
            else:
                await interaction.response.send_message("That photo isn't in the album.", ephemeral=True)
            return
        if cid == "dgn:report" and d.exp:
            await interaction.response.send_message(view=render.scouting_report(d, now), ephemeral=True)
            return
        if cid == "dgn:map":
            async with self.lock:
                if d.exp is None or not d.exp.nodes:
                    view, files = None, []
                else:
                    view, files = render.map_view(d), [render.map_file(d), render.journey_file(d)]
            if view is None:
                await interaction.response.send_message("There's no map yet.", ephemeral=True)
            else:
                await interaction.response.send_message(view=view, files=files, ephemeral=True)
            return
        in_panel = cid.startswith(("dgn:o:", "dgn:pu:", "dgn:repeat:")) or cid in ("dgn:move", "dgn:h", "dgn:s", "dgn:stance", "dgn:thanks")
        async with self.lock:
            if d.player(user.id) is None:
                result = None
            elif cid == "dgn:stance":
                result = d.choose_stance(user.id, interaction.data["values"][0])
            elif cid == "dgn:thanks":
                result = d.thank(user.id, int(interaction.data["values"][0]))
            elif cid.startswith("dgn:repeat:"):
                result = d.set_order(user.id, user.display_name, cid[len("dgn:repeat:"):], now)
            elif cid.startswith("dgn:o:"):
                result = d.set_order(user.id, user.display_name, cid[len("dgn:o:"):], now, once=True)
            elif cid in ("dgn:move", "dgn:h", "dgn:s"):  # the "help a teammate" and ⚡ special dropdowns
                result = d.set_order(user.id, user.display_name, interaction.data["values"][0], now, once=True)
            elif cid.startswith("dgn:pu:"):
                result = d.use_item(user.id, int(cid[len("dgn:pu:"):]), now)
            else:  # "dgn:open", and any button on a board from an older version
                result = None
            player = d.player(user.id)
            if player is None:
                view = None
            else:
                view = render.orders_panel(d, player, result.message if result else None, now)
                d.store.save_player(player)  # the panel showed (and cleared) their news
        if view is None:
            await self.open_panel(interaction)
        elif in_panel:
            await interaction.response.edit_message(view=view)
        else:
            await interaction.response.send_message(view=view, ephemeral=True)

    # --- character panel -------------------------------------------------------
    async def open_panel(self, interaction, note=None):
        player = self.dungeon.player(interaction.user.id)
        if player is None:
            await interaction.response.send_message(embed=render.starter_embed(self.content),
                                                    view=StarterView(self), ephemeral=True)
            return
        await interaction.response.send_message(embed=render.character_embed(self.dungeon, player, time.time(), note),
                                                view=CharacterView(self, player), file=portrait(player),
                                                ephemeral=True)

    async def refresh_panel(self, interaction, note=None):
        player = self.dungeon.player(interaction.user.id)
        await interaction.response.edit_message(embed=render.character_embed(self.dungeon, player, time.time(), note),
                                                view=CharacterView(self, player), attachments=[portrait(player)])

    @app_commands.command(name="dungeon", description="Your Workshop Below character: stats, gear and bag")
    async def dungeon_command(self, interaction: discord.Interaction):
        await self.open_panel(interaction)

    @app_commands.command(name="dungeon_history", description="Admins: download the dungeon's round history")
    @app_commands.describe(days="How many days back (default 7)")
    @app_commands.default_permissions(administrator=True)
    async def dungeon_history(self, interaction: discord.Interaction, days: app_commands.Range[int, 1, 60] = 7):
        """Every round played, one JSON line each, for looking back at how games go."""
        rows = self.db.history(since=int(time.time()) - days * 86400)
        if not rows:
            await interaction.response.send_message("No rounds recorded yet.", ephemeral=True)
            return
        data = io.BytesIO("\n".join(r[2] for r in rows).encode())
        await interaction.response.send_message(
            f"📜 {len(rows)} rounds from the last {days} day{'s' if days != 1 else ''}.",
            file=discord.File(data, filename=f"dungeon-history-{days}d.jsonl"), ephemeral=True)


def _texts(components):
    """Every bit of text in a message's (Components V2) components."""
    for c in components or []:
        content = getattr(c, "content", None)
        if isinstance(content, str):
            yield content
        yield from _texts(getattr(c, "children", None) or getattr(c, "components", None))


def portrait(player):
    """Their emoji character, for the corner of the character panel."""
    return discord.File(io.BytesIO(avatar.portrait_png(avatar.look_for(player.look, player.user_id))),
                        filename="me.png")


class StarterView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=600)
        self.cog = cog
        options = [discord.SelectOption(label=i.name, value=i.id, description=f"{i.family}: {i.flavor}"[:100])
                   for i in cog.content.starters()]
        select = discord.ui.Select(placeholder="Choose your starting weapon…", options=options)
        select.callback = self.choose
        self.add_item(select)

    async def choose(self, interaction):
        starter = interaction.data["values"][0]
        async with self.cog.lock:
            store = self.cog.dungeon.store
            if store.get_player(interaction.user.id) is None:
                store.save_player(ch.new_player(self.cog.content, interaction.user.id,
                                                interaction.user.display_name, starter, time.time()))
        await self.cog.refresh_panel(
            interaction, note="Welcome, adventurer! Press 🎨 Look to make your character, then close this "
                              "and press ⚔️ Pick your move on the room board.")


class CharacterView(discord.ui.View):
    def __init__(self, cog, player):
        super().__init__(timeout=900)
        self.cog = cog
        content = cog.content
        d = cog.dungeon
        inside = d.exp is not None and player.user_id in d.exp.members
        reachable = player.bag() + ([] if inside else player.stash())

        if player.points:
            for stat, emoji in STAT_BUTTONS:
                button = discord.ui.Button(label=f"+1 {stat.title()}", emoji=emoji,
                                           style=discord.ButtonStyle.success, row=0)
                button.callback = self._spend(stat)
                self.add_item(button)

        def by_quality(items):
            order = {r: i for i, r in enumerate(ch.RARITIES)}
            return sorted(items, key=lambda i: (-order[i.rarity], -i.ilvl, i.id))

        gear = by_quality([i for i in reachable if content.items[i.base].slot != "consumable"])
        if gear:
            select = discord.ui.Select(placeholder="Equip an item…", row=1, options=[
                discord.SelectOption(label=ch.item_name(content, i)[:100], value=str(i.id),
                                     emoji=ch.RARITY_EMOJI[i.rarity],
                                     description=f"{content.items[i.base].slot}: {ch.item_summary(content, i)}"[:100])
                for i in gear[:25]])
            select.callback = self._equip
            self.add_item(select)

        usable = {}
        for i in reachable:
            if content.items[i.base].slot == "consumable":
                usable.setdefault(i.base, []).append(i)
        if usable:
            select = discord.ui.Select(placeholder="Use a consumable…", row=2, options=[
                discord.SelectOption(label=f"{content.items[base].name} ×{len(items)}", value=str(items[0].id),
                                     description=ch.item_summary(content, items[0])[:100])
                for base, items in list(usable.items())[:25]])
            select.callback = self._use
            self.add_item(select)

        if not inside:
            junk = by_quality([i for i in reachable if not i.equipped])[::-1]
            if junk:
                select = discord.ui.Select(placeholder="Salvage an item for coins…", row=3, options=[
                    discord.SelectOption(label=ch.item_name(content, i)[:100], value=str(i.id),
                                         emoji=ch.RARITY_EMOJI[i.rarity],
                                         description=f"Salvage for {ch.item_value(content, i)} coins")
                    for i in junk[:25]])
                select.callback = self._salvage
                self.add_item(select)

        if giveable(content, player, inside):
            give = discord.ui.Button(label="Give an item", emoji="🎁", row=4)
            give.callback = self._give
            self.add_item(give)

        look = discord.ui.Button(label="Look", emoji="🎨", row=4,
                                 style=discord.ButtonStyle.primary if not avatar.made(player.look) else discord.ButtonStyle.secondary)
        look.callback = self._look
        self.add_item(look)

        refresh = discord.ui.Button(label="Refresh", emoji="🔄", row=4)
        refresh.callback = self._refresh
        self.add_item(refresh)

    def _player(self, interaction):
        return self.cog.dungeon.player(interaction.user.id)

    def _spend(self, stat):
        async def callback(interaction):
            async with self.cog.lock:
                player = self._player(interaction)
                ok = ch.spend_point(player, stat)
                self.cog.dungeon.store.save_player(player)
                self.cog.dungeon.dirty = True
            await self.cog.refresh_panel(interaction, note=f"+1 {stat.title()}!" if ok else "No points to spend.")
        return callback

    async def _equip(self, interaction):
        async with self.cog.lock:
            player = self._player(interaction)
            item = player.item(int(interaction.data["values"][0]))
            inside = self.cog.dungeon.exp and player.user_id in self.cog.dungeon.exp.members
            if item is None or item.equipped or (inside and item.location == "stash"):
                note = "You can't reach that right now."
            else:
                note = ch.equip(self.cog.content, player, item)
                self.cog.dungeon.store.save_player(player)
                self.cog.dungeon.dirty = True
        await self.cog.refresh_panel(interaction, note=note)

    async def _use(self, interaction):
        async with self.cog.lock:
            result = self.cog.dungeon.use_item(interaction.user.id, int(interaction.data["values"][0]), time.time())
        await self.cog.refresh_panel(interaction, note=result.message)

    async def _salvage(self, interaction):
        async with self.cog.lock:
            d = self.cog.dungeon
            player = self._player(interaction)
            item = player.item(int(interaction.data["values"][0]))
            if item is None or item.equipped or (d.exp and player.user_id in d.exp.members):
                note = "You can only salvage in town."
            else:
                value = ch.item_value(self.cog.content, item)
                player.items.remove(item)
                player.coins += value
                d.store.save_player(player)
                note = f"Salvaged {ch.item_name(self.cog.content, item)} for {value} coins."
        await self.cog.refresh_panel(interaction, note=note)

    async def _give(self, interaction):
        player = self._player(interaction)
        if player is None:
            await self.cog.refresh_panel(interaction)
            return
        await interaction.response.edit_message(view=GiveView(self.cog, player))

    async def _refresh(self, interaction):
        await self.cog.refresh_panel(interaction)

    async def _look(self, interaction):
        player = self._player(interaction)
        if player is None:
            await self.cog.refresh_panel(interaction)
            return
        await LookView.show(self.cog, interaction, player)


def giveable(content, player, inside):
    """What someone can hand over: unequipped, not a unique, and within reach (just the bag on a run)."""
    reach = player.bag() + ([] if inside else player.stash())
    order = {r: i for i, r in enumerate(ch.RARITIES)}
    return sorted((i for i in reach if not i.equipped and i.rarity != "unique"),
                  key=lambda i: (-order[i.rarity], -i.ilvl, i.id))


class GiveView(discord.ui.View):
    """🎁 Pick an item, pick who gets it, then Give. Opened from the character panel, in its place."""

    def __init__(self, cog, player):
        super().__init__(timeout=600)
        self.cog = cog
        self.item_id = None
        self.recipient_id = None
        content = cog.content
        inside = cog.dungeon.inside(player.user_id)
        items = giveable(content, player, inside)
        if items:
            select = discord.ui.Select(placeholder="Which item?", row=0, options=[
                discord.SelectOption(label=ch.item_name(content, i)[:100], value=str(i.id),
                                     emoji=ch.RARITY_EMOJI[i.rarity],
                                     description=f"{content.items[i.base].slot}: {ch.item_summary(content, i)}"[:100])
                for i in items[:25]])
            select.callback = self._pick_item
            self.add_item(select)
        who = discord.ui.UserSelect(placeholder="Someone in your party" if inside else "Who gets it?", row=1)
        who.callback = self._pick_recipient
        self.add_item(who)
        give = discord.ui.Button(label="Give", emoji="🎁", style=discord.ButtonStyle.success, row=2)
        give.callback = self._give
        self.add_item(give)
        back = discord.ui.Button(label="Back", emoji="↩️", row=2)
        back.callback = self._back
        self.add_item(back)

    async def _pick_item(self, interaction):
        self.item_id = int(interaction.data["values"][0])
        await interaction.response.defer()

    async def _pick_recipient(self, interaction):
        self.recipient_id = int(interaction.data["values"][0])
        await interaction.response.defer()

    async def _give(self, interaction):
        if self.item_id is None or self.recipient_id is None:
            await interaction.response.send_message("Pick an item and who gets it first.", ephemeral=True)
            return
        async with self.cog.lock:
            result = self.cog.dungeon.give_item(interaction.user.id, self.item_id, self.recipient_id, time.time())
            if result.ok:
                self.cog.dungeon.dirty = True
        await self.cog.refresh_panel(interaction, note=result.message)

    async def _back(self, interaction):
        await self.cog.refresh_panel(interaction)


class LookView(discord.ui.View):
    """🎨 The character creator, in place of the character panel: menus for face, skin tone,
    hair and hair colour (each pick saved at once), a hat button for the hats they've found,
    🎲 Random and ↩️ Back."""

    def __init__(self, cog, player):
        super().__init__(timeout=900)
        self.cog = cog
        look = avatar.look_of(avatar.look_for(player.look, player.user_id))

        def menu(key, placeholder, row, options):
            select = discord.ui.Select(placeholder=placeholder, row=row, options=options)
            select.callback = self._pick(key)
            self.add_item(select)

        menu("face", "Face", 0, [discord.SelectOption(label=f["name"], value=k, emoji=f["emoji"], default=k == look["face"])
                                 for k, f in avatar.FACES.items()])
        menu("tone", "Skin tone", 1, [discord.SelectOption(label=t["name"], value=k, default=k == look["tone"])
                                      for k, t in avatar.TONES.items()])
        menu("hair", "Hair", 2, [discord.SelectOption(label=name, value=k, default=k == look["hair"])
                                 for k, name in avatar.HAIR_STYLES.items()])
        menu("hair_color", "Hair colour", 3, [discord.SelectOption(label=k.title(), value=k, default=k == look["hair_color"])
                                              for k in avatar.HAIR_COLORS])
        rand = discord.ui.Button(label="Random", emoji="🎲", row=4)
        rand.callback = self._random
        self.add_item(rand)
        if player.hats:
            hat = look["hat"]
            emoji, _, name = ch.HATS[hat].partition(" ") if hat else ("🙅", "", "No hat")
            button = discord.ui.Button(label=f"Hat: {name}", emoji=emoji, row=4, style=discord.ButtonStyle.primary)
        else:
            button = discord.ui.Button(label="No hats found yet", emoji="🎩", row=4, disabled=True)
        button.callback = self._next_hat
        self.add_item(button)
        back = discord.ui.Button(label="Back", emoji="↩️", row=4)
        back.callback = self._back
        self.add_item(back)

    @staticmethod
    async def show(cog, interaction, player, note=None):
        file = discord.File(io.BytesIO(avatar.preview_png(avatar.look_for(player.look, player.user_id))),
                            filename="look.png")
        await interaction.response.edit_message(embed=render.look_embed(player, note), view=LookView(cog, player),
                                                attachments=[file])

    async def _change(self, interaction, change):
        """Apply change(look) to their saved look, save it, and show the creator again."""
        async with self.cog.lock:
            d = self.cog.dungeon
            player = d.player(interaction.user.id)
            if player is None:
                note = None
            else:
                look = avatar.look_of(avatar.look_for(player.look, player.user_id))
                note = change(look)
                if look["hat"] not in player.hats:
                    look["hat"] = None
                player.look = look
                d.store.save_player(player)
                d.dirty = True  # the board's picture shows the new look
        if player is None:
            await self.cog.open_panel(interaction)
        else:
            await LookView.show(self.cog, interaction, player, note)

    def _pick(self, key):
        async def callback(interaction):
            value = interaction.data["values"][0]
            await self._change(interaction, lambda look: look.update({key: value}))
        return callback

    async def _random(self, interaction):
        def change(look):  # everything but their skin tone and hat
            rng = random.Random()
            look.update(face=rng.choice(list(avatar.FACES)), hair=rng.choice(list(avatar.HAIR_STYLES)),
                        hair_color=rng.choice(list(avatar.HAIR_COLORS)))
        await self._change(interaction, change)

    async def _next_hat(self, interaction):
        player = self.cog.dungeon.player(interaction.user.id)
        hats = [None] + [h for h in ch.HATS if player and h in player.hats]

        def change(look):
            look["hat"] = hats[(hats.index(look["hat"]) + 1) % len(hats) if look["hat"] in hats else 0]
        await self._change(interaction, change)

    async def _back(self, interaction):
        await self.cog.refresh_panel(interaction)


async def setup(bot):
    config = Config.load()
    if not config.dungeon_channel_id:
        raise RuntimeError("DUNGEON_CHANNEL_ID is not set; the dungeon stays closed.")
    await bot.add_cog(DungeonCog(bot, config))
    logger.info("✅ Dungeon cog loaded")
