"""/bga_lfg: post a "looking for players" call with Join / Leave / Close buttons.

Posts are kept in the database and the buttons use fixed custom ids, so they keep
working after the bot restarts.
"""
import logging

import discord
from discord import app_commands
from discord.ext import commands

from src.config import Config
from src.database import Database


def lfg_embed(post, host_name):
    members = post["members"]
    full = len(members) >= post["seats"]
    if post["closed"] and full:
        title, color = f"✅ Table full: {post['game']}", discord.Color.green()
    elif post["closed"]:
        title, color = f"🚫 Closed: {post['game']}", discord.Color.dark_grey()
    else:
        title, color = f"🎲 Looking for players: {post['game']}", discord.Color.blue()
    embed = discord.Embed(title=title, description=post["note"] or None, color=color)
    embed.add_field(
        name=f"Players ({len(members)}/{post['seats']})",
        value="\n".join(f"<@{m}>" for m in members) or "Nobody yet",
        inline=False,
    )
    embed.set_footer(text=f"Hosted by {host_name}")
    return embed


class LFGView(discord.ui.View):
    """Buttons for every LFG post. State lives in the database, keyed by message id."""

    def __init__(self, database: Database):
        super().__init__(timeout=None)
        self.database = database

    async def _load(self, interaction):
        post = self.database.get_lfg(interaction.message.id)
        if not post:
            await interaction.response.send_message("This post has expired.", ephemeral=True)
        return post

    async def _refresh(self, interaction, post):
        host = interaction.guild.get_member(post["host_id"]) if interaction.guild else None
        host_name = host.display_name if host else "someone"
        view = None if post["closed"] else self
        await interaction.response.edit_message(embed=lfg_embed(post, host_name), view=view)

    @discord.ui.button(label="Join", style=discord.ButtonStyle.success, custom_id="bga_lfg:join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        post = await self._load(interaction)
        if not post:
            return
        if post["closed"]:
            await interaction.response.send_message("This table is closed.", ephemeral=True)
            return
        if interaction.user.id in post["members"]:
            await interaction.response.send_message("You're already in!", ephemeral=True)
            return
        post["members"].append(interaction.user.id)
        post["closed"] = len(post["members"]) >= post["seats"]
        self.database.update_lfg(post["message_id"], post["members"], post["closed"])
        await self._refresh(interaction, post)
        if post["closed"]:
            mentions = " ".join(f"<@{m}>" for m in post["members"])
            await interaction.followup.send(
                f"🎉 **{post['game']}** is full! {mentions}\n"
                f"<@{post['host_id']}>, create the table on BGA and invite everyone, "
                "then use `/bga_track` with its link."
            )

    @discord.ui.button(label="Leave", style=discord.ButtonStyle.secondary, custom_id="bga_lfg:leave")
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        post = await self._load(interaction)
        if not post:
            return
        if interaction.user.id == post["host_id"]:
            await interaction.response.send_message(
                "You're hosting; use **Close** to cancel the post.", ephemeral=True
            )
            return
        if interaction.user.id not in post["members"] or post["closed"]:
            await interaction.response.send_message("You're not on this table.", ephemeral=True)
            return
        post["members"].remove(interaction.user.id)
        self.database.update_lfg(post["message_id"], post["members"], post["closed"])
        await self._refresh(interaction, post)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, custom_id="bga_lfg:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        post = await self._load(interaction)
        if not post:
            return
        if interaction.user.id != post["host_id"]:
            await interaction.response.send_message(
                "Only the host can close this post.", ephemeral=True
            )
            return
        post["closed"] = True
        self.database.update_lfg(post["message_id"], post["members"], True)
        await self._refresh(interaction, post)


class BGALookingForPlayers(commands.Cog):
    def __init__(self, bot, database: Database):
        self.bot = bot
        self.database = database
        self.view = LFGView(database)
        bot.add_view(self.view)  # keep buttons on old posts working after restarts

    @app_commands.command(name="bga_lfg", description="Look for players for a BGA game")
    @app_commands.describe(
        game="The game you want to play, e.g. Agricola",
        seats="How many players in total, including you",
        note="Optional details, e.g. turn-based, 2 moves a day, start tonight",
    )
    async def bga_lfg(
        self,
        interaction: discord.Interaction,
        game: app_commands.Range[str, 1, 80],
        seats: app_commands.Range[int, 2, 12],
        note: app_commands.Range[str, 0, 300] = None,
    ):
        post = {
            "game": game, "seats": seats, "note": note,
            "members": [interaction.user.id], "closed": False,
            "host_id": interaction.user.id,
        }
        await interaction.response.send_message(
            embed=lfg_embed(post, interaction.user.display_name), view=self.view
        )
        message = await interaction.original_response()
        self.database.create_lfg(
            message.id, message.channel.id, interaction.user.id, game, seats, note
        )
        logging.info(f"LFG post {message.id}: {game} for {seats} by {interaction.user.id}")


async def setup(bot):
    config = Config.load()
    await bot.add_cog(BGALookingForPlayers(bot, Database(config.database_path)))
    logging.info("✅ BGA looking-for-players loaded")
