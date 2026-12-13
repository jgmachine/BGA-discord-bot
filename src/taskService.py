import logging
import time

from discord.ext import tasks

from . import bga_notify, utils, webscraper
from src.database import Database
from src.config import Config

# Warn a player when their move clock drops below this many seconds.
CLOCK_WARNING_SECONDS = 3 * 3600
# ...but only once their turn has lasted at least this long (skips real-time games).
CLOCK_WARNING_MIN_TURN = 3600

class BGATaskService:
    def __init__(self):
        self.config = Config.load()  # Load config per instance
        self.database = Database(self.config.database_path)  # Create database per instance

    async def process_game(self, bot, game):
        logging.info(f"Fetching active players for game: {game.name} with id: {game.id}")
        activePlayers, clocks = await webscraper.fetchGameState(game.url)
        previousPlayers = utils.splitPlayerIds(self.database.get_active_player(game.id))
        logging.info(f"Active players: {activePlayers}")
        if not activePlayers:
            logging.info("No active players found. Checking if the game has ended")
            if await webscraper.checkIfGameEnded(game.url):
                logging.info("Game results list found, removing game from monitoring")
                await self.finish_game(bot, game)
            else:
                logging.info("Game results list not found. Keep monitoring game..")
            return

        if set(activePlayers) == set(previousPlayers):
            logging.info(f"No change of active players: {activePlayers}")
        else:
            logging.info(
                f"New active players in game: {game.id} Now: {activePlayers} "
                f"Previously: {previousPlayers}"
            )
            toNotify = utils.playersToNotify(activePlayers, previousPlayers)
            if toNotify:
                self.database.start_turn(
                    game.id, utils.joinPlayerIds(activePlayers), int(time.time())
                )
                await bga_notify.notify_turn(
                    bot, toNotify, game.id,
                    self.database, self.config.notify_channel_id,
                )
            else:
                # Someone in a simultaneous phase finished; the turn goes on.
                self.database.set_active_players(game.id, utils.joinPlayerIds(activePlayers))

        await self.check_clocks(bot, game, activePlayers, clocks)

    async def check_clocks(self, bot, game, activePlayers, clocks):
        """Warn active players once per turn when their clock drops below the limit."""
        extras = self.database.get_game_extras(game.id)
        # Real-time games have short turns; only warn once a turn has run a while.
        if extras.turn_since and time.time() - extras.turn_since < CLOCK_WARNING_MIN_TURN:
            return
        warned = set(utils.splitPlayerIds(extras.warned))
        newly_warned = []
        for pid in activePlayers:
            seconds = clocks.get(pid)
            if seconds is None or seconds >= CLOCK_WARNING_SECONDS or pid in warned:
                continue
            await bga_notify.warn_clock(
                bot, self.database, game, pid, seconds, self.config.notify_channel_id
            )
            newly_warned.append(pid)
        if newly_warned:
            self.database.set_warned(game.id, utils.joinPlayerIds(sorted(warned) + newly_warned))

    async def finish_game(self, bot, game):
        """Save and post the final results, then stop tracking the game."""
        try:
            info = await webscraper.fetchTableInfo(game.id)
            rows, reason = webscraper.parseResults(info)
            ended_at = int(time.time())
            if rows:
                self.database.save_game_results(
                    game.id, bga_notify.display_name(game.name), ended_at,
                    [(r["bga_id"], r["name"], r["rank"], r["score"], r["elo_change"])
                     for r in rows],
                )
            await bga_notify.post_results(
                bot, self.database, game, rows, reason, self.config.notify_channel_id
            )
        except Exception:
            # Results are a bonus; never keep polling a finished game because of them.
            logging.exception(f"Could not post results for game {game.id}")
        self.database.delete_game_data(game.id)

    @tasks.loop(minutes=1)
    async def process_games(self, bot):
        games = self.database.get_all_games()
        logging.info(f"Games: {games}")
        for game in games:
            await self.process_game(bot, game)

# Create instance when imported
task_service = BGATaskService()
# Export the process_games method
processGames = task_service.process_games
