"""Discord layer for The Workshop Below: the shared room message, private turn panels,
character panels and the housekeeping loop. The game rules live in engine/."""
import asyncio
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from src import announcements
from src.config import Config

from . import render
from .db import DungeonDatabase, SqliteStore
from .engine import characters as ch
from .engine import expedition as ex
from .engine.content import load_content, validate
from .engine.expedition import Dungeon, Result

logger = logging.getLogger("dungeon")
NO_PINGS = discord.AllowedMentions.none()
BUMP_COOLDOWN = 20   # seconds between moving the room message back to the bottom
LAYOUT_FORMAT = "v2"  # Discord's Components V2 layout
STAT_BUTTONS = (("might", "💪"), ("agility", "🏃"), ("wits", "🧠"), ("vitality", "❤️"))


class DungeonCog(commands.Cog):
    def __init__(self, bot, config):
        self.bot = bot
        self.channel_id = config.dungeon_channel_id
        self.db = DungeonDatabase(config.database_path)
        self.db.create_tables()
        self.content = load_content()
        problems = validate(self.content)
        if problems:
            logger.error(f"Dungeon content problems: {problems}")
        self.dungeon = Dungeon(self.content, SqliteStore(self.db))
        self.lock = asyncio.Lock()
        self.message = None  # the current expedition message
        self.buried = False  # other messages have been posted below it since it was sent
        self.last_bump = 0.0
        self.snapshot = None  # who's here and what's in effect, to refresh the message as that changes
        self._state = {}     # dungeon_state values cached in memory, so the 2s loop doesn't hit the DB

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

    # --- the shared message ----------------------------------------------------
    @tasks.loop(seconds=2)
    async def loop(self):
        try:
            now = time.time()
            async with self.lock:
                d = self.dungeon
                d.tick(now)
                snap = self.presence_snapshot(now)
                if snap != self.snapshot:
                    self.snapshot = snap
                    d.dirty = True
            await self.post_opening()
            await self.post_notices()  # before the room message, so a new room lands below them
            await self.sync_message()
        except Exception:
            logger.exception("Dungeon loop failed")

    @loop.before_loop
    async def _before_loop(self):
        await self.bot.wait_until_ready()

    def channel(self):
        return self.bot.get_channel(self.channel_id)

    def presence_snapshot(self, now):
        d = self.dungeon
        if d.exp is None or not d.exp.active:
            return None
        tuned = sum(1 for t in d.exp.room.seen.values() if now - t < ex.HARMONY_SECONDS)
        return (tuple(d.present_ids(now)), bool(d.guard_info(now)), tuned)

    @commands.Cog.listener()
    async def on_message(self, message):
        """Anything posted below the room message pushes it up; the next update brings it back down."""
        if message.channel.id == self.channel_id and (self.message is None or message.id != self.message.id):
            self.buried = True

    async def sync_message(self):
        d = self.dungeon
        channel = self.channel()
        if channel is None or d.exp is None:
            return
        now = time.time()
        serial = str(d.exp.serial)
        message_id = self.state("message_id")
        # Messages from before the new layout are embeds, which can't be edited into it: replace those.
        current = self.state("message_format") == LAYOUT_FORMAT
        same_room = message_id and current and self.state("message_serial") == serial
        if same_room and not d.dirty:
            return
        if same_room and (self.message is None or str(self.message.id) != message_id):
            try:
                self.message = await channel.fetch_message(int(message_id))
            except discord.NotFound:
                logger.info("Dungeon message was deleted; posting a new one")
                same_room = False
        bump = same_room and self.buried and now - self.last_bump >= BUMP_COOLDOWN
        async with self.lock:
            keep = same_room and not bump
            attached = {a.filename.rsplit(".", 1)[0] for a in self.message.attachments} if keep else None
            view = render.room_layout(d, now, attached)
            files = [] if keep else render.room_files(d)
            d.dirty = False
        if keep:
            try:
                await self.message.edit(view=view)
                return
            except discord.NotFound:
                logger.info("Dungeon message was deleted; posting a new one")
                async with self.lock:
                    view = render.room_layout(d, now)
                    files = render.room_files(d)
        elif bump:
            try:  # chat pushed the battle up: bring it back to the bottom
                await self.message.delete()
            except discord.HTTPException:
                pass
            self.last_bump = now
        elif message_id:
            await self.retire(channel, message_id, current)
        self.message = await channel.send(view=view, files=files, allowed_mentions=NO_PINGS)
        self.buried = False
        self.set_state("message_id", str(self.message.id))
        self.set_state("message_serial", serial)
        self.set_state("message_format", LAYOUT_FORMAT)

    async def retire(self, channel, message_id, current):
        """Shrink the previous room's message to a one-line summary (or, for an old
        embed message, just drop its buttons)."""
        try:
            old = self.message if (self.message and str(self.message.id) == message_id) \
                else await channel.fetch_message(int(message_id))
            if not current:
                await old.edit(view=None)
                return
            serial = self.state("message_serial")
            text = self.dungeon.summary_for(int(serial)) if serial else None
            keep = [a for a in old.attachments if a.filename == "room.webp"]
            await old.edit(view=render.summary_layout(text or "*The party moved on.*", bool(keep)),
                           attachments=keep)
        except discord.HTTPException:
            logger.exception("Couldn't retire the previous dungeon message")

    async def post_opening(self):
        """The one-time "the dungeon is open" post, ahead of the first expedition message.
        Production only, and claimed before sending so it can never post twice."""
        channel = self.channel()
        if channel is None or self.state("opening_posted") or not announcements.should_announce():
            return
        self.set_state("opening_posted", str(int(time.time())))
        embed, files = render.opening_embed(self.content)
        try:
            await channel.send(embed=embed, files=files, allowed_mentions=NO_PINGS)
            logger.info("🕯️ Posted the dungeon opening announcement")
        except discord.HTTPException:
            logger.exception("Dungeon opening announcement failed (not retried)")

    async def post_notices(self):
        channel = self.channel()
        while self.dungeon.notices and channel is not None:
            await channel.send(self.dungeon.notices.pop(0), allowed_mentions=NO_PINGS)

    # --- buttons on the shared message -------------------------------------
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
        """Public buttons ("dgn:a:...") open your private turn panel; panel buttons
        ("dgn:p:...") update it in place."""
        user = interaction.user
        now = time.time()
        d = self.dungeon
        if cid == "dgn:me":
            await self.open_panel(interaction)
            return
        in_panel = cid.startswith(("dgn:p:", "dgn:pu:")) or cid == "dgn:pleave"
        async with self.lock:
            if cid.startswith(("dgn:a:", "dgn:p:")):
                result = d.act(user.id, user.display_name, cid.split(":", 2)[2], now)
            elif cid == "dgn:s":  # the "more to deal with" dropdown
                result = d.act(user.id, user.display_name, interaction.data["values"][0], now)
            elif cid.startswith("dgn:pu:"):
                result = d.use_item(user.id, int(cid[len("dgn:pu:"):]), now)
            elif cid in ("dgn:leave", "dgn:pleave"):
                result = d.leave(user.id, now)
            elif cid in ("dgn:onward", "dgn:new"):  # buttons on messages from older versions
                result = Result(False, "Rooms open by themselves now, and new expeditions start on their own.")
            else:
                return
            player = d.player(user.id)
            view = render.turn_panel(d, player, result.message, now) if player else None
        if result.needs_character or view is None:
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
                                                view=CharacterView(self, player), ephemeral=True)

    async def refresh_panel(self, interaction, note=None):
        player = self.dungeon.player(interaction.user.id)
        await interaction.response.edit_message(embed=render.character_embed(self.dungeon, player, time.time(), note),
                                                view=CharacterView(self, player))

    @app_commands.command(name="dungeon", description="Your Workshop Below character: stats, gear and bag")
    async def dungeon_command(self, interaction: discord.Interaction):
        await self.open_panel(interaction)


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
            interaction, note="Welcome, adventurer! Close this and pick an action on the dungeon message to join in.")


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

    async def _refresh(self, interaction):
        await self.cog.refresh_panel(interaction)


async def setup(bot):
    config = Config.load()
    if not config.dungeon_channel_id:
        raise RuntimeError("DUNGEON_CHANNEL_ID is not set; the dungeon stays closed.")
    await bot.add_cog(DungeonCog(bot, config))
    logger.info("✅ Dungeon cog loaded")
