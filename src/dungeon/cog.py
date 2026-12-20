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

from . import avatar, inventory, render, sheet
from .db import DungeonDatabase, SqliteStore
from .engine import characters as ch
from .engine.content import load_content, validate
from .engine.expedition import Dungeon

logger = logging.getLogger("dungeon")
NO_PINGS = discord.AllowedMentions.none()
BUMP_COOLDOWN = 20        # seconds between moving the room board back to the bottom
BURIED_REPOST = 10 * 60   # chat this long below the board brings it back down even if nothing changed
LOUD_EVERY = 55 * 60      # at most one post an hour notifies people (the round); every other post is silent
LAYOUT_FORMAT = "puppets1"  # redraw the live party after upgrading the artwork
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
        embed, view, file = await self.character_panel(player, note, mode="stats")
        await interaction.response.send_message(embed=embed, view=view, file=file, ephemeral=True)

    async def character_panel(self, player, note=None, **options):
        view = CharacterView(self, player, **options)
        if view.mode == "stats":
            card = sheet.snapshot(self.dungeon, player, time.time(), view.section)
            preview = sheet.training(self.dungeon, player, view.preview) if view.preview else None
            data = await asyncio.to_thread(sheet.draw, card)
            file = discord.File(io.BytesIO(data), filename="hero.webp", description=sheet.describe(card))
            return sheet.embed(card, note, preview), view, file
        embed = render.inventory_embed(self.dungeon, player, view, note)
        snapshot = ch.Player.from_dict(player.to_dict())
        data = await asyncio.to_thread(inventory.draw, self.content, snapshot, view.store, view.capacity,
                                       view.page, view.selected)
        return embed, view, discord.File(io.BytesIO(data), filename="inventory.png")

    async def refresh_panel(self, interaction, note=None, **options):
        player = self.dungeon.player(interaction.user.id)
        embed, view, file = await self.character_panel(player, note, **options)
        await interaction.response.edit_message(embed=embed, view=view, attachments=[file])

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
                              "and press ⚔️ Play on the room board.")


class CharacterView(discord.ui.View):
    """One private sheet. Actions refer to item IDs and locations, never grid offsets."""

    def __init__(self, cog, player, store="bag", page=0, selected=None, mode="browse",
                 section="Overview", preview=None):
        super().__init__(timeout=900)
        self.cog = cog
        self.uid = player.user_id
        self.section = section
        self.points = player.points
        self.preview = preview if player.points and preview in sheet.ATTRIBUTES else None
        d = cog.dungeon
        inside = d.inside(self.uid)
        self.store = "bag" if inside else store
        self.capacity = d.stats(player)["bag"] if self.store == "bag" else ch.STASH_SIZE
        self.page, pages, cells = inventory.shelves(player, self.store, self.capacity, page)
        worn = [(label, player.equipped(slot)) for slot, label in ch.SLOT_NAMES.items()]
        stock = [(f"{ch.STORES[self.store]} {n}", item) for n, item in cells]
        item = next((i for _, i in worn + stock if i and i.id == selected), None)
        self.selected = item.id if item else None
        self.source = item.location if item else None
        self.mode = mode if item or mode == "stats" else "browse"
        primary, success, danger = discord.ButtonStyle.primary, discord.ButtonStyle.success, discord.ButtonStyle.danger

        if self.mode in ("confirm", "gift"):
            if self.mode == "gift":
                who = discord.ui.UserSelect(placeholder="Choose a teammate" if inside else "Choose a friend", row=0)
                who.callback = self._recipient
                self.add_item(who)
                self.recipient = None
                self.button("Give item", "send", 1, success)
            else:
                self.button(f"Salvage for {ch.item_value(cog.content, item)} coins", "salvage", 1, danger)
            self.button("Cancel", "cancel", 1)
            return

        for key, label in ch.STORES.items():
            active = key == self.store and self.mode != "stats"
            self.button(label, "tab:" + key, 0, primary if active else discord.ButtonStyle.secondary,
                        disabled=inside and key == "stash")
        self.button(f"Stats +{player.points}" if player.points else "Stats", "stats", 0,
                    success if player.points else primary if self.mode == "stats" else discord.ButtonStyle.secondary)
        self.button("Look", "look", 0)
        self.button("Refresh", "refresh", 0)
        if self.mode == "stats":
            for name in sheet.PAGES:
                self.button(name, "section:" + name, 1, primary if name == section else discord.ButtonStyle.secondary)
            if self.preview:
                self.button(f"Spend 1 · {self.preview.title()}", "spend:" + self.preview, 2, success)
                self.button("Cancel", "section:Overview", 2)
            elif player.points and section == "Overview":
                for stat, emoji in STAT_BUTTONS:
                    self.button(f"{emoji} {stat.title()}", "preview:" + stat, 2)
            return

        self.picker("Inspect equipped gear…", worn, 1)
        self.picker(f"Inspect {ch.STORES[self.store].lower()} item…", stock, 2)
        if pages > 1:
            self.button("‹ Previous", "prev", 3, disabled=self.page == 0)
            self.button("Next ›", "next", 3, disabled=self.page == pages - 1)
        if not item:
            return
        if item.equipped:
            self.button("Unequip to pack", "bag", 4)
            if not inside:
                self.button("Unequip to stash", "stash", 4)
            return
        for slot in ch.fits(cog.content, item):
            self.button("Equip " + ch.SLOT_NAMES[slot], slot, 4, success)
        base = cog.content.items[item.base]
        if inside and base.slot == "consumable":
            self.button("Throw" if base.effect == "throw" else "Consume", "use", 4, success)
        if not inside:
            if self.store == "bag":
                self.button("Store", "stash", 4)
            else:
                self.button("Take", "bag", 4)
        if item.rarity != "unique":
            self.button("Give", "gift", 4)
            if not inside:
                self.button("Salvage…", "confirm", 4, danger)

    async def interaction_check(self, interaction):
        return interaction.user.id == self.uid

    def button(self, label, action, row, style=discord.ButtonStyle.secondary, disabled=False):
        button = discord.ui.Button(label=label, style=style, row=row, disabled=disabled)

        async def click(interaction):
            await self.act(interaction, action)

        button.callback = click
        self.add_item(button)

    def picker(self, placeholder, pairs, row):
        content = self.cog.content
        options = [discord.SelectOption(label=f"{label} · {ch.item_name(content, i)}"[:100],
                                        value=str(i.id), emoji=ch.RARITY_EMOJI[i.rarity],
                                        description=ch.item_summary(content, i)[:100] or None,
                                        default=i.id == self.selected) for label, i in pairs if i]
        if options:
            select = discord.ui.Select(placeholder=placeholder, row=row, options=options)
            select.callback = self._inspect
            self.add_item(select)

    async def _inspect(self, interaction):
        await self.cog.refresh_panel(interaction, store=self.store, page=self.page,
                                     selected=int(interaction.data["values"][0]))

    async def _recipient(self, interaction):
        self.recipient = int(interaction.data["values"][0])
        await interaction.response.defer()

    async def act(self, interaction, action):
        d = self.cog.dungeon
        store, page, selected, mode = self.store, self.page, self.selected, "browse"
        note = None
        if action == "send" and not self.recipient:
            await interaction.response.send_message("Choose a recipient first.", ephemeral=True)
            return
        if action == "look":
            await LookView.show(self.cog, interaction, d.player(self.uid))
            return
        section, preview = "Overview", None
        if action.startswith("section:"):
            mode, section = "stats", action[8:]
        elif action.startswith("preview:"):
            mode, preview = "stats", action[8:]
        elif action.startswith("tab:"):
            store, page, selected = action[4:], 0, None
        elif action in ("prev", "next"):
            page += 1 if action == "next" else -1
            selected = None
        elif action in ("stats", "gift", "confirm"):
            mode = action
        elif action == "refresh":
            mode, section = self.mode, self.section
        elif action != "cancel":
            async with self.cog.lock:
                player = d.player(self.uid)
                if action.startswith("spend:"):
                    stat = action[6:]
                    if self.preview != stat or self.points != player.points:
                        note = "Your points changed. Preview the upgrade again."
                    elif ch.spend_point(player, stat):
                        d.store.save_player(player)
                        d.dirty = True
                        note = f"+1 {stat.title()}!"
                    else:
                        note = "No points to spend."
                    mode = "stats"
                elif action == "send":
                    item = player.item(selected)
                    if not item or item.location != self.source:
                        note = "That item moved. Select it again."
                    else:
                        result = d.give_item(self.uid, selected, self.recipient, time.time())
                        note = result.message
                        if result.ok:
                            d.dirty = True
                else:
                    result = d.inventory_action(self.uid, selected, self.source, action, time.time())
                    note = result.message
                    if result.ok and action in ch.STORES:
                        store = action
                        # Fetch again for stores that return a fresh player for each read.
                        current = d.player(self.uid)
                        items = current.bag() if store == "bag" else current.stash()
                        page = next(k for k, i in enumerate(items) if i.id == selected) // inventory.PAGE_SIZE
        await self.cog.refresh_panel(interaction, note, store=store, page=page, selected=selected, mode=mode,
                                     section=section, preview=preview)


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

        menu("face", "Face", 0, [discord.SelectOption(label=f["name"], value=k, default=k == look["face"])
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
        data = await asyncio.to_thread(avatar.preview_png, avatar.look_for(player.look, player.user_id),
                                       ch.outfit(cog.content, player), player.user_id)
        file = discord.File(io.BytesIO(data), filename="look.png")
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
