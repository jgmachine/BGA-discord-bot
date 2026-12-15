from src import loggingConfig
import logging
from src.config import Config
import discord
from discord.ext import commands
from src.database import Database
from src import announcements, taskService, webscraper
from src.services import service_manager  # Add this import
import asyncio
from pathlib import Path
from typing import Optional

class BGABot:
    def __init__(self):
        self.config: Config = Config.load()
        self.bot: Optional[commands.Bot] = None
        self.database: Optional[Database] = None
        self._setup_logging()
        
    def _setup_logging(self) -> None:
        """Initialize logging configuration."""
        loggingConfig.setupLogging()
        logging.info("🚀 Starting the BGA Discord bot.")
        
    def _setup_database(self) -> None:
        """Initialize database connection."""
        try:
            self.config.data_dir.mkdir(parents=True, exist_ok=True)
            self.database = Database(self.config.database_path)
            with self.database.transaction():
                # Create tables for all database components
                self.database.create_tables()
                # Explicitly create tables for each component
                self.database.create_bga_tables()
                self.database.create_hosting_tables()
                self.database.create_counting_tables()
            logging.info(f"✅ Database initialized at {self.config.database_path}")
        except Exception as e:
            logging.error(f"❌ Failed to initialize database: {e}")
            raise
        
    def _setup_bot(self) -> None:
        """Initialize Discord bot."""
        intents = discord.Intents.default()
        intents.message_content = True
        intents.messages = True  # Make sure we can see messages
        self.bot = commands.Bot(
            command_prefix="!",
            intents=intents,
            description="BGA Discord Bot with counting game"
        )
        
    async def _load_extensions(self) -> None:
        """Load bot command extensions. Failure of one does not block others."""
        extensions = [
            "src.hosting_rotation",
            "src.bga_commands",
            "src.bga_lfg",
            "src.counting.counting_game",
            "src.events",
            "src.community_cal.cog",
            "src.dungeon.cog",
        ]
        loaded = 0
        for ext in extensions:
            try:
                await self.bot.load_extension(ext)
                loaded += 1
            except Exception as e:
                logging.warning(f"⚠️  Skipping extension {ext}: {e}")

        try:
            await self.bot.tree.sync()
            logging.info(f"✅ {loaded}/{len(extensions)} extensions loaded and commands synced.")
        except Exception as e:
            logging.error(f"❌ Failed to sync command tree: {e}")
        await self._remove_stale_guild_commands()

    async def _remove_stale_guild_commands(self) -> None:
        """All of the bot's commands are global. Server-level ones are leftovers from old
        versions (the global sync never touches them) and show up as duplicates that
        fail when used, so remove them."""
        for guild in self.bot.guilds:
            try:
                stale = await self.bot.tree.fetch_commands(guild=guild)
                if stale:
                    self.bot.tree.clear_commands(guild=guild)
                    await self.bot.tree.sync(guild=guild)
                    logging.info(f"🧹 Removed stale server commands in {guild.name}: "
                                 f"{', '.join(c.name for c in stale)}")
            except Exception:
                logging.exception(f"❌ Couldn't check server commands in {guild.name}")
            
    async def start(self) -> None:
        """Start the bot application."""
        self._setup_database()
        self._setup_bot()
        
        @self.bot.event
        async def on_ready():
            try:
                # Initialize services first
                await service_manager.init()
                # Log in to BGA up front so the first /bga_track or poll doesn't
                # have to; webscraper logs in again if the session expires.
                await webscraper.login_to_bga()

                logging.info(f"✅ Logged in as {self.bot.user}")
                await self._load_extensions()
                taskService.processGames.start(self.bot)
                
                counting_game = self.bot.get_cog('CountingGame')
                if counting_game:
                    await counting_game.announce_game_status()
                    
            except Exception as e:
                logging.error(f"❌ Failed to initialize services: {e}")

            # Last, and on its own: a problem here must not stop anything above.
            try:
                await announcements.announce_updates(
                    self.bot, self.database, {
                        "bga": self.config.notify_channel_id,
                        "counting": self.config.counting_channel_id,
                        "dungeon": self.config.dungeon_channel_id,
                    }
                )
            except Exception:
                logging.exception("❌ Failed to post update announcements")
        
        try:
            await self.bot.start(self.config.discord_token)
        except Exception as e:
            logging.error(f"❌ Failed to start bot: {e}")
        finally:
            await service_manager.cleanup()

    def run(self) -> None:
        """Run the bot application."""
        asyncio.run(self.start())

if __name__ == "__main__":
    bot = BGABot()
    bot.run()