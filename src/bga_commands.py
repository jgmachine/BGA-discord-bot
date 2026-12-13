import logging
import re
import sqlite3
from discord.ext import commands
from discord import app_commands
import discord
import time

from . import webscraper
from src.database import Database
from . import utils
from src.config import Config
from .bga_notify import create_game_thread, display_name, mention_for, notify_turn  # noqa: F401


class BGACommands(commands.Cog):
    """Commands for managing Board Game Arena integration."""
    
    def __init__(self, bot):
        self.bot = bot
        self.config = Config.load()
        self.database = Database(self.config.database_path)
        self.notify_channel_id = self.config.notify_channel_id

    @app_commands.command(name="bga_unlink", description="Unlink your Discord account from BGA")
    async def bga_unlink(self, interaction: discord.Interaction):
        self.database.delete_user_data(interaction.user.id)
        await interaction.response.send_message("BGA account unlinked!")

    @app_commands.command(name="bga_untrack", description="Stop tracking a BGA game")
    @app_commands.describe(game_id="The ID of the BGA game to stop tracking")
    async def bga_untrack(self, interaction: discord.Interaction, game_id: str):
        try:
            game = self.database.get_game_by_id(game_id)
            self.database.delete_game_data(game_id)
            await interaction.response.send_message(f"Stopped tracking {game.name} (ID: {game.id})")
        except (AttributeError, sqlite3.Error) as e:
            # AttributeError: get_game_by_id returned None (game not found)
            logging.error(f"Error when removing game {game_id}: {e}")
            await interaction.response.send_message(f"Could not find BGA game with ID: {game_id}")
        except Exception:
            logging.exception(f"Unexpected error when removing game {game_id}")
            await interaction.response.send_message(f"Could not find BGA game with ID: {game_id}")

    @app_commands.command(name="bga_track", description="Start tracking a BGA game")
    @app_commands.describe(url="The URL of the Board Game Arena table")
    async def bga_track(self, interaction: discord.Interaction, url: str):
        # Logging in to BGA and resolving the table can take longer than the
        # 3 seconds Discord allows for a first reply.
        await interaction.response.defer()
        try:
            game_id = utils.extractGameId(url)
            game_url = await webscraper.resolveGameUrl(url)
            game_name, active_players = await webscraper.getGameInfo(game_url)

            self.database.insert_game_data(
                game_id, game_url, game_name, utils.joinPlayerIds(active_players)
            )
            self.database.start_turn(
                game_id, utils.joinPlayerIds(active_players), int(time.time())
            )
            game = self.database.get_game_by_id(game_id)
            thread = await create_game_thread(
                self.bot, self.database, game, self.notify_channel_id
            )

            where = f" Turn pings go in {thread.mention}." if thread else ""
            await interaction.followup.send(
                f"Now tracking BGA game: {display_name(game_name)} (ID: {game_id}).{where}"
            )
            await notify_turn(
                self.bot, active_players, game_id,
                self.database, self.notify_channel_id,
            )

        except webscraper.BGALoginRequired:
            logging.error(f"BGA login required to track {url} and the bot could not log in")
            await interaction.followup.send(
                "BGA only shows this game to logged-in users, and the bot couldn't log in "
                "to its BGA account. Check BGA_USERNAME / BGA_PASSWORD and the bot logs."
            )
        except (TypeError, ValueError, sqlite3.Error, RuntimeError) as e:
            # TypeError: getGameInfo returned None and was unpacked into a tuple.
            # ValueError: no table id in the URL.
            # RuntimeError: webscraper could not reach BGA or resolve the table.
            logging.error(f"Error when tracking BGA game {url}: {e}")
            await interaction.followup.send(
                f"Failed to track BGA game. Please verify the URL is correct: {url}"
            )
        except Exception:
            logging.exception(f"Unexpected error tracking BGA game {url}")
            await interaction.followup.send(
                f"Failed to track BGA game. Please verify the URL is correct: {url}"
            )

    @app_commands.command(name="bga_link", description="Link your Discord account to your BGA account")
    @app_commands.describe(
        bga_username="Your Board Game Arena username (or your BGA profile link)"
    )
    async def bga_link(self, interaction: discord.Interaction, bga_username: str):
        await interaction.response.defer(ephemeral=True)
        try:
            player = await _lookup_bga_player(bga_username)
            if not player:
                await interaction.followup.send(
                    f"I couldn't find a BGA player named **{bga_username}**. Check the "
                    "spelling: it's the name shown on your BGA profile.",
                    ephemeral=True,
                )
                return
            bga_id, username = player
            self.database.link_user(interaction.user.id, bga_id, username)
            await interaction.followup.send(
                f"Linked to BGA account **{username}**. You'll be pinged when it's your "
                "turn in tracked games.",
                ephemeral=True,
            )
        except sqlite3.IntegrityError:
            await interaction.followup.send(
                "That BGA account is already linked to another Discord member.", ephemeral=True
            )
            logging.warning(f"Failed to link user {interaction.user.id} - BGA id taken")
        except Exception:
            await interaction.followup.send(
                "An error occurred while linking your account. Please try again.", ephemeral=True
            )
            logging.exception(f"Error linking BGA account for user {interaction.user.id}")

    @app_commands.command(name="bga_users", description="Show all linked BGA users (debug)")
    async def bga_users(self, interaction: discord.Interaction):
        try:
            users = self.database.get_all_bga_ids()
            if users:
                await interaction.response.send_message(f"Linked BGA accounts: {users}")
            else:
                await interaction.response.send_message("No linked BGA accounts found.")
        except sqlite3.Error as e:
            await interaction.response.send_message(f"Database error: {e}")
            logging.error(f"Database error in bga_users: {e}")
        except Exception:
            await interaction.response.send_message("An unexpected error occurred.")
            logging.exception("Unexpected error in bga_users")

    @app_commands.command(name="bga_games", description="Show all tracked BGA games")
    async def bga_games(self, interaction: discord.Interaction):
        """Shows all games currently being tracked"""
        try:
            games = self.database.get_all_games()
            if games:
                embed = discord.Embed(
                    title="🎲 Tracked BGA Games",
                    color=discord.Color.blue()
                )
                for game in games:
                    embed.add_field(
                        name=f"{game.name} (ID: {game.id})",
                        value=f"[Game Link]({game.url})",
                        inline=False
                    )
                await interaction.response.send_message(embed=embed)
                logging.info(f"✅ Displayed {len(games)} tracked games")
            else:
                await interaction.response.send_message("No games currently being tracked.")
        except sqlite3.Error as e:
            await interaction.response.send_message(f"Database error: {e}")
            logging.error(f"Database error in bga_games: {e}")
        except Exception:
            await interaction.response.send_message("An unexpected error occurred.")
            logging.exception("Unexpected error in bga_games")

    @app_commands.command(name="bga_status", description="Show whose turn it is in every tracked BGA game")
    async def bga_status(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            games = self.database.get_all_games()
            if not games:
                await interaction.followup.send("No games currently being tracked.")
                return
            embed = discord.Embed(title="🎲 BGA games in progress", color=discord.Color.blue())
            for game in games[:25]:  # Discord allows 25 fields per embed
                players = utils.splitPlayerIds(game.activePlayerId)
                names = {}
                progress = None
                try:
                    info = await webscraper.fetchTableInfo(game.id)
                    names = {
                        str(p.get("id")): p.get("fullname")
                        for p in (info.get("players") or {}).values()
                        if isinstance(p, dict)
                    }
                    progress = info.get("progression")
                except Exception as e:  # status still shows what the database knows
                    logging.warning(f"bga_status: no table info for {game.id}: {e}")

                waiting = []
                for pid in players:
                    label = names.get(pid) or f"player {pid}"
                    mention = mention_for(self.database, pid)
                    waiting.append(f"{label} ({mention})" if mention else label)
                lines = [f"[Open game]({game.url})"]
                lines.append(f"Waiting on: {', '.join(waiting)}" if waiting else "Waiting on: nobody")
                turn_since = self.database.get_game_extras(game.id).turn_since
                if turn_since and players:
                    lines.append(f"Turn started: <t:{turn_since}:R>")
                if progress not in (None, ""):
                    lines.append(f"Progress: {progress}%")
                embed.add_field(
                    name=f"{display_name(game.name)} · {game.id}",
                    value="\n".join(lines),
                    inline=False,
                )
            await interaction.followup.send(embed=embed)
        except sqlite3.Error as e:
            await interaction.followup.send(f"Database error: {e}")
            logging.error(f"Database error in bga_status: {e}")
        except Exception:
            await interaction.followup.send("An unexpected error occurred.")
            logging.exception("Unexpected error in bga_status")

    @app_commands.command(name="bga_settings", description="Show your current BGA settings")
    async def bga_settings(self, interaction: discord.Interaction):
        """Show current user settings"""
        try:
            settings = self.database.get_user_settings(interaction.user.id)
            if not settings:
                await interaction.response.send_message(
                    "You don't have any BGA settings configured yet. Use `/bga_link` to get started!", 
                    ephemeral=True
                )
                return

            # Get notification status
            notification_status = "Disabled"
            if settings.get('channel_enabled') and settings.get('dm_enabled'):
                notification_status = "Channel and DM"
            elif settings.get('channel_enabled'):
                notification_status = "Channel only"
            elif settings.get('dm_enabled'):
                notification_status = "DM only"

            embed = discord.Embed(
                title="🎲 Your BGA Settings",
                color=discord.Color.blue()
            )
            username = settings.get('bga_username')
            embed.add_field(
                name="BGA account",
                value=f"{username} (id {settings['bga_id']})" if username else settings['bga_id'],
                inline=False
            )
            embed.add_field(
                name="Notifications", 
                value=notification_status,
                inline=False
            )
            embed.set_footer(text="Use /bga_notifications to update your notification preferences")
            await interaction.response.send_message(embed=embed, ephemeral=True)

        except sqlite3.Error as e:
            await interaction.response.send_message(
                "A database error occurred while fetching your settings.",
                ephemeral=True
            )
            logging.error(f"Database error fetching user settings for {interaction.user.id}: {e}")
        except Exception:
            await interaction.response.send_message(
                "An unexpected error occurred while fetching your settings.",
                ephemeral=True
            )
            logging.exception(f"Unexpected error fetching user settings for {interaction.user.id}")

    @app_commands.command(name="bga_notifications", description="Set your notification preferences for BGA turns")
    @app_commands.describe(setting="Choose how you want to receive notifications")
    @app_commands.choices(setting=[
        app_commands.Choice(name="Channel only", value="channel"),
        app_commands.Choice(name="DM only", value="dm"),
        app_commands.Choice(name="Both Channel and DM", value="both"),
        app_commands.Choice(name="Disabled", value="none")
    ])
    async def bga_notifications(self, interaction: discord.Interaction, setting: app_commands.Choice[str]):
        """Set notification preferences for BGA turns"""
        try:
            settings = self.database.get_user_settings(interaction.user.id)
            if not settings:
                await interaction.response.send_message(
                    "You need to link your BGA account first using `/bga_link`!",
                    ephemeral=True
                )
                return

            # Convert setting to boolean flags
            channel = setting.value in ("channel", "both")
            dm = setting.value in ("dm", "both")
            
            self.database.set_notification_preferences(interaction.user.id, channel, dm)
            
            embed = discord.Embed(
                title="🔔 Notification Settings Updated",
                description=f"Notifications set to: {setting.name}",
                color=discord.Color.green()
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            logging.info(f"User {interaction.user.id} updated notification settings to {setting.value}")

        except sqlite3.Error as e:
            await interaction.response.send_message(
                "A database error occurred while updating your preferences.",
                ephemeral=True
            )
            logging.error(f"Database error updating notification prefs for {interaction.user.id}: {e}")
        except Exception:
            await interaction.response.send_message(
                "An unexpected error occurred while updating your preferences.",
                ephemeral=True
            )
            logging.exception(f"Unexpected error updating notification prefs for {interaction.user.id}")

_PROFILE_ID_RE = re.compile(r"player\?(?:[^#]*&)?id=(\d+)")


async def _lookup_bga_player(text):
    """Resolve a username, profile link or numeric id to (bga_id, username), or None."""
    text = text.strip()
    match = _PROFILE_ID_RE.search(text)
    if match or text.isdigit():
        bga_id = match.group(1) if match else text
        return bga_id, None
    return await webscraper.findPlayer(text)


async def setup(bot):
    cfg = Config.load()
    if not cfg.notify_channel_id:
        raise RuntimeError(
            "NOTIFY_CHANNEL_ID is not set; BGA turn notifications cannot be delivered."
        )
    await bot.add_cog(BGACommands(bot))
    logging.info("✅ BGA commands loaded")
