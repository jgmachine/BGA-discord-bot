import json
import logging
import random
from dataclasses import asdict
import discord
from discord.ext import commands, tasks
from discord import app_commands
from src import announcements
from src.database import Database
from src.config import Config
from pathlib import Path

from . import christmas

# Mentions in event posts show names without pinging everyone each morning.
NO_PINGS = discord.AllowedMentions.none()

logger = logging.getLogger('counting_game')

class CountingGame(commands.Cog):
    """Commands and logic for the counting game."""
    
    def __init__(self, bot):
        self.bot = bot
        self.config = Config.load()
        self.database = Database(self.config.database_path)
        
        # Set target range from config
        self.target_range = (0, self.config.target_max)
        
        # Initialize database tables immediately
        logger.info("Creating database tables...")
        with self.database.transaction():
            self.database.create_tables()
        
        self.current_count = 0
        self.target_number = None
        self.last_counter = None
        self.counting_channel = None
        self.ready = False
        self.round = christmas.Round()
        self._load_game_state()
        logger.info(f"CountingGame initialized with channel ID: {self.config.counting_channel_id}")

    def _get_random_spawn_gif(self) -> str:
        """Get a random GIF URL from the spawn-gifs.txt file."""
        gif_file = Path(__file__).parent.parent / "gifs" / "spawn-gifs.txt"
        with open(gif_file, 'r') as f:
            gifs = [line.strip() for line in f if line.strip()]
        return random.choice(gifs)

    def _get_random_goose_gif(self) -> str:
        """Get a random GIF URL from the goose-gifs.txt file."""
        gif_file = Path(__file__).parent.parent / "gifs" / "goose-gifs.txt"
        with open(gif_file, 'r') as f:
            gifs = [line.strip() for line in f if line.strip()]
        return random.choice(gifs)

    def _get_random_negative_emoji(self) -> str:
        """Get a random negative emoji."""
        negative_emojis = [
            '❌', '😢', '😭', '😔', '😪', '💔', '🤦', '😑', '😓', '🙅',  # original ones
            '🤡', '🐍', '🤪', '🫠', '🫣', '🤨', '🦨', '💩',  # silly/funny ones
            '🫥', '🥴', '🤕', '😵‍💫', '🫨', '🤌', '🗿',     # goofy/dizzy ones
            '⚰️', '🎪', '🌚', '🤓', '👻', '🦆'              # chaotic ones
        ]
        return random.choice(negative_emojis)

    def _festive(self):
        """True Dec 13 through Jan 1: festive scoreboard, reactions and shout."""
        return christmas.in_season()

    def _correct_reaction(self):
        return random.choice(christmas.CORRECT_REACTIONS) if self._festive() else "🦆"

    def _wrong_reaction(self):
        return christmas.WRONG_REACTION if self._festive() else self._get_random_negative_emoji()

    def _start_value(self):
        return christmas.start_value(self.round.rules, self.target_range[1])

    def _start_new_round(self):
        """Fresh round with today's rules. Keeps last_counter (winners can't start)."""
        self.current_count = -1
        self.round = christmas.new_round(christmas.day_number(), self.target_range[1])
        self.target_number = self.round.targets[0] if self.round.targets else -1
        self._save_game_state()

    def _channel(self):
        if not self.counting_channel:
            self.counting_channel = self.bot.get_channel(self.config.counting_channel_id)
        return self.counting_channel

    async def announce_game_status(self):
        """Announce game status in counting channel."""
        if not self.counting_channel:
            self.counting_channel = self.bot.get_channel(self.config.counting_channel_id)
            if not self.counting_channel:
                logger.error("❌ Could not find counting channel")
                return False
                
        try:
            await self.counting_channel.send(self._get_random_spawn_gif())
            # Show "start at 0" message when current_count is -1
            message = (f"🎲 New game starting! Begin counting at {self._start_value()}!"
                       if self.current_count == -1
                       else f"Last number counted: `{self.current_count}`")
            await self.counting_channel.send(message)
            logger.info("✅ Game status announced successfully")
            return True
        except Exception as e:
            logger.error(f"Failed to announce game status: {e}")
            return False

    @commands.Cog.listener()
    async def on_ready(self):
        """Handle initialization when bot is ready."""
        if self.ready:  # Avoid duplicate initialization
            return
            
        try:
            logger.info("🔄 Starting counting game initialization...")
            
            logger.info("Finding counting channel...")
            self.counting_channel = self.bot.get_channel(self.config.counting_channel_id)
            if not self.counting_channel:
                logger.error(f"❌ Could not find counting channel with ID: {self.config.counting_channel_id}")
                return

            logger.info("Loading game state...")
            self._load_game_state()
            self.ready = True
            
            logger.info("Sending startup message...")
            try:
                message = ("🎲 **Counting Game is Ready!**\n"
                          "New game starting! Begin counting at 0!\n")
                await self.counting_channel.send(message)
                await self.counting_channel.send(self._get_random_spawn_gif())
                logger.info("✅ Counting game startup complete!")
            except Exception as e:
                logger.error(f"Failed to send startup message: {e}")
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize counting game: {e}", exc_info=True)
            self.ready = False

    def _generate_target(self):
        """Generate a new target number using the configured range."""
        return random.randint(*self.target_range)

    def _load_game_state(self):
        """Load game state from database."""
        state = self.database.get_game_state()
        if state:
            self.current_count, self.target_number, self.last_counter = state
            saved_round = self.database.get_round()
            if saved_round:
                self.round = christmas.Round(**json.loads(saved_round))
            else:
                # Older databases: one hidden number in the plain target column.
                self.round = christmas.Round(targets=[self.target_number])
        else:
            self.last_counter = None
            self._start_new_round()

    def _save_game_state(self):
        """Save current game state to database."""
        self.database.save_game_state(
            self.current_count, 
            self.target_number, 
            self.last_counter
        )
        self.database.save_round(json.dumps(asdict(self.round)))

    def _record_win(self, user_id):
        """Record a win for the user and update their streak."""
        # Reset all other players' streaks
        self.database.reset_other_streaks(user_id)
        # Increment this player's streak and wins
        self.database.record_win_and_increment_streak(user_id)

    def _get_rank_info(self, wins):
        """Get title, color, and progress info based on win count."""
        ranks = [
            (100, "🔱 Legendary Goose", discord.Color.gold()),
            (50, "👑 Royal Goose", discord.Color.purple()),
            (25, "⚔️ Veteran Goose", discord.Color.blue()),
            (10, "🎖️ Elite Goose", discord.Color.green()),
            (0, "🥚 Gosling", discord.Color.light_grey())
        ]
        
        # Find current rank and next rank
        current_rank = None
        next_rank = None
        
        for i, (threshold, title, color) in enumerate(ranks):
            if wins >= threshold:
                current_rank = (threshold, title, color)
                next_rank = ranks[i-1] if i > 0 else None
                break
                
        if current_rank is None:
            return "🥚 Gosling", discord.Color.light_grey(), 0, 10
            
        current_threshold, current_title, current_color = current_rank
        
        if next_rank is None:  # At max rank
            return current_title, current_color, 100, 100
            
        next_threshold = next_rank[0]
        progress = (wins - current_threshold) / (next_threshold - current_threshold) * 100
        
        return current_title, current_color, progress, next_threshold

    def _create_progress_bar(self, wins, current_progress):
        """Create a visual progress bar using block elements."""
        bar_length = 10
        filled = int(bar_length * (current_progress / 100))
        empty = bar_length - filled
        return "█" * filled + "░" * empty

    def _get_streak_message(self, streak: int, username: str) -> str:
        """Get appropriate streak message based on streak count."""
        if streak == 2:
            return f"🌟 {username} is heating up!"
        elif streak == 3:
            return f"🔥 {username} is ON FIRE!"
        elif streak > 3:
            return f"🔥 {username}'s winning streak: {streak} in a row!"
        return ""

    async def _show_leaderboard(self, channel):
        """Create and return the leaderboard embed (festive Dec 13 – Jan 1)."""
        leaders = self.database.get_leaderboard_with_streaks()

        if not leaders:
            return "No winners yet!"

        festive = self._festive()
        gifts = dict(self.database.gift_leaders(100)) if festive else {}
        total_games = sum(wins for _, wins, _ in leaders)
        top_title, top_color, _, _ = self._get_rank_info(leaders[0][1] if leaders else 0)

        if festive:
            embed = discord.Embed(
                title="🎄 Silly Goose Christmas Championship 🎄",
                description=(f"🎁 Rounds played: {total_games}\n"
                             f"🌟 Top of the tree: {christmas.festive_title(top_title)}"),
                color=discord.Color.red(),
            )
        else:
            embed = discord.Embed(
                title="🦢 Silly Goose Championship Board",
                description=f"Total Games Played: {total_games}\nCurrent Champion: {top_title}",
                color=top_color
            )

        # Medal emojis for top 3
        medals = ["🥇", "🥈", "🥉"]

        for i, (user_id, wins, streak) in enumerate(leaders, 1):
            try:
                user = await self.bot.fetch_user(user_id)
                name = user.name if user else f"Unknown User ({user_id})"
            except discord.NotFound:
                name = f"Unknown User ({user_id})"

            title, _, progress, next_threshold = self._get_rank_info(wins)

            # Format position with medal if in top 3
            position = f"{medals[i-1]} " if i <= 3 else f"#{i} "

            if festive:
                if i == 1:
                    name = f"🎅 {name} 🎅"
                lines = [
                    f"**{christmas.festive_title(title)}**",
                    f"{christmas.festive_bar(progress)} {wins}/{next_threshold} wins",
                ]
                if gifts.get(user_id):
                    lines.append(f"🎁 {gifts[user_id]} Christmas gifts")
                if streak >= 3:
                    lines.append(f"🔥 Roasting on an open fire! ({streak} streak)")
                value = "\n".join(lines)
            else:
                progress_bar = self._create_progress_bar(wins, progress)
                # Special formatting for current winner
                if i == 1:
                    name = f"👑 {name} 👑"
                value = (
                    f"**{title}**\n"
                    f"`{progress_bar}` {wins}/{next_threshold} wins ({progress:.1f}%)\n"
                    f"{'🔥 On Fire! (' + str(streak) + ' streak)' if streak >= 3 else ''}"
                )

            embed.add_field(
                name=f"{position}{name}",
                value=value,
                inline=False
            )

        if festive:
            embed.set_footer(text="🦢 HO-nk Ho-nk HO-nk! Most wins becomes Santa's Head Goose 🎅")
        else:
            embed.set_footer(text="🎯 Target: Get the most wins to become the Legendary Goose!")
        return embed

    async def _name(self, user_id):
        try:
            user = await self.bot.fetch_user(user_id)
            return user.name if user else f"Unknown User ({user_id})"
        except discord.NotFound:
            return f"Unknown User ({user_id})"

    async def _season_board(self):
        """The 12 Days of Counting scoreboard: gifts collected during the event only."""
        standings = self.database.season_standings(15)
        gifts_given, rounds_won = self.database.season_totals()
        day = christmas.day_number()
        if day:
            rules = christmas.DAYS[day]
            heading = f"Day {day} of 12"
            today = (f"{rules.emoji} Today: **{rules.gift_line}**, so every win is worth "
                     f"**{day}** gift{'s' if day > 1 else ''}")
        else:
            heading, today = "final standings", "🎅 The 12 Days are over. Merry Christmas!"
        embed = discord.Embed(
            title=f"🎄 12 Days of Counting: {heading} 🎄",
            description=(f"{today}\n🎁 Gifts given: {gifts_given} · 🪿 Rounds won: {rounds_won}\n"
                         "-# Only this event's gifts count here. The all-time board is "
                         "untouched: `/counting_leaderboard`"),
            color=discord.Color.red(),
        )
        if not standings:
            embed.add_field(name="No gifts yet", value="Be the first to find a hidden number! 🎁",
                            inline=False)
        medals = ["🥇", "🥈", "🥉"]
        for i, (user_id, gifts, wins, days) in enumerate(standings):
            name = await self._name(user_id)
            emojis = "".join(christmas.DAYS[int(d)].emoji
                             for d in sorted({int(x) for x in str(days).split(",") if x}))
            embed.add_field(
                name=f"{medals[i] if i < 3 else f'#{i + 1}'} {'🎅 ' if i == 0 else ''}{name}",
                value=f"🎁 **{gifts}** gift{'s' if gifts != 1 else ''} · "
                      f"{wins} win{'s' if wins != 1 else ''} {emojis}",
                inline=False,
            )
        embed.set_footer(text="💝 Most gifts by Christmas Eve is crowned True Love")
        return embed

    async def _reject(self, message, text):
        await message.add_reaction(self._wrong_reaction())
        await message.channel.send(text)
        if christmas.day_number():
            self.database.add_stat("mistakes")

    @commands.Cog.listener()
    async def on_message(self, message):
        """Monitor counting channel for numbers."""
        if (message.channel.id != self.config.counting_channel_id or 
            message.author.bot):
            return

        parsed = christmas.parse_count(message.content)
        if parsed is None:
            return
        number, extra, in_french = parsed
        rules = self.round.rules
        # Words only count on French day; text after a number only on emoji days.
        if in_french and not rules.french_multiple:
            return
        if extra and not rules.emoji_rule:
            return

        start = self._start_value()
        new_round = self.current_count == -1
        expected = start if new_round else self.current_count + rules.step

        if new_round:
            if number != start:
                await self._reject(message, f"❌ New round! Please start counting from {start}.")
                return
            # Prevent last winner from starting new round using last_counter
            if message.author.id == self.last_counter:
                await self._reject(message, "❌ Winners can't start the next round! Give someone else a chance!")
                return
        elif number != expected:
            await self._reject(message, f"❌ Wrong number! The last number counted was {self.current_count}.")
            return
        elif (message.author.id in self.round.recent[-rules.others_between:]
              or (not self.round.recent and message.author.id == self.last_counter)):
            if rules.others_between > 1:
                await self._reject(message, f"💃 Let {rules.others_between} other people dance first!")
            else:
                await self._reject(message, "❌ Wait your turn!")
            return

        problem = christmas.rule_problem(rules, number, extra, in_french)
        if problem:
            await self._reject(message, problem)
            return

        self.last_counter = message.author.id
        self.current_count = number
        self.round.recent = (self.round.recent + [message.author.id])[-5:]
        festive_day = christmas.day_number()
        if festive_day:
            self.database.add_count(message.author.id)

        if self.round.pear is not None and number == self.round.pear:
            self.round.pear = None
            await message.add_reaction("🍐")
            if festive_day:
                self.database.add_gift(message.author.id, festive_day, 1, kind="pear")
                total = self.database.gift_total(message.author.id)
                await message.channel.send(
                    f"🍐 {message.author.mention} found the **pear tree**! Bonus: "
                    f"{christmas.DAYS[festive_day].gift_line}. ({christmas.gifts_so_far(total)})"
                )

        if number in self.round.targets:
            self.round.targets.remove(number)
            self._record_win(message.author.id)
            await message.channel.send(
                christmas.winner_gif(festive_day) if self._festive()
                else self._get_random_goose_gif()
            )
            await message.channel.send(
                christmas.WIN_SHOUT if self._festive() else "🦢 HONK HONK! We have a winner!"
            )
            await message.channel.send(f"Congratulations {message.author.mention}, you are now the holder of the Silly Goose! 🎉")
            if festive_day:
                self.database.add_stat("wins")
                self.database.add_gift(message.author.id, festive_day, festive_day)
                total = self.database.gift_total(message.author.id)
                await message.channel.send(
                    f"🎁 {message.author.mention} receives "
                    f"**{christmas.DAYS[festive_day].gift_line}**! ({christmas.gifts_so_far(total)})"
                )

            # Get current streak and show streak message BEFORE leaderboard
            results = self.database.get_leaderboard_with_streaks(1)
            if results and len(results) > 0:
                _, _, streak = results[0]
                streak_msg = (christmas.festive_streak(streak, message.author.name)
                              if self._festive()
                              else self._get_streak_message(streak, message.author.name))
                if streak_msg:
                    await message.channel.send(streak_msg)

            if self.round.targets:
                left = len(self.round.targets)
                await message.channel.send(
                    f"🪿 {left} more hidden number{'s' if left > 1 else ''} this round. Keep counting!"
                )
                self.target_number = self.round.targets[0]
            else:
                # During the 12 Days the round-end board is the event's own scoreboard;
                # the all-time board is untouched and stays on /counting_leaderboard.
                leaderboard = (await self._season_board() if festive_day
                               else await self._show_leaderboard(message.channel))
                await message.channel.send(
                    content="" if isinstance(leaderboard, discord.Embed) else leaderboard,
                    embed=leaderboard if isinstance(leaderboard, discord.Embed) else None
                )
                # Keep last_counter to prevent winner from starting next round
                self._start_new_round()
                await message.channel.send(
                    f"New round starting! I'm a computer, so start at {self._start_value()}!"
                )
        else:
            await message.add_reaction(self._correct_reaction())
            if rules.hints and number != start:
                hint = christmas.bird_hint(number, self.round.targets)
                if hint:
                    await message.channel.send(hint)

        self._save_game_state()

    # --- 12 Days of Christmas -------------------------------------------

    async def cog_load(self):
        self.christmas_tick.start()

    async def cog_unload(self):
        self.christmas_tick.cancel()

    @tasks.loop(minutes=1)
    async def christmas_tick(self):
        """Once a day: sing the verse and start the day's rules. Christmas: the recap."""
        try:
            channel = self._channel()
            if not channel:
                return
            # Only the production bot sings, so dev and local runs never double-post.
            if not announcements.should_announce():
                return
            day = christmas.day_number()
            # Claim before sending: the teaser, each verse and the recap post at most once.
            if christmas.before_event() and self.database.claim_flag("xmas-teaser"):
                await channel.send(christmas.teaser_text())
                logger.info("🎄 Posted the 12 Days teaser")
            elif day and self.database.claim_flag(f"xmas-verse-{day}"):
                self.last_counter = None
                self._start_new_round()
                leaders = [(f"<@{uid}>", total) for uid, total in self.database.gift_leaders(3)]
                await channel.send(
                    christmas.verse_text(day, self.target_range[1], leaders),
                    allowed_mentions=NO_PINGS,
                )
                logger.info(f"🎄 Posted day {day} verse")
            elif christmas.event_over() and self.database.claim_flag("xmas-recap"):
                self.last_counter = None
                self._start_new_round()  # back to normal rules
                await channel.send(christmas.recap_text(self._recap_stats()),
                                   allowed_mentions=NO_PINGS)
                await channel.send(
                    f"🎲 Back to the regular game. Start counting at {self._start_value()}!"
                )
                logger.info("🎄 Posted Christmas recap")
        except Exception:
            logger.exception("Christmas tick failed")

    @christmas_tick.before_loop
    async def _before_christmas_tick(self):
        await self.bot.wait_until_ready()

    def _recap_stats(self):
        counted, top_id, top_count = self.database.count_totals()
        leaders = self.database.gift_leaders(1)
        return {
            "wins": self.database.get_stat("wins"),
            "mistakes": self.database.get_stat("mistakes"),
            "counted": counted,
            "top_counter": f"<@{top_id}>" if top_id else None,
            "top_counter_count": top_count,
            "true_love": f"<@{leaders[0][0]}>" if leaders else None,
            "true_love_gifts": leaders[0][1] if leaders else 0,
        }

    @app_commands.command(name="counting_gifts", description="Show who has collected the most Christmas gifts")
    async def counting_gifts(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.followup.send(embed=await self._season_board())

    @app_commands.command(name="counting_new", description="Start a new counting game")        
    @app_commands.default_permissions(administrator=True)
    async def counting_new(self, interaction: discord.Interaction):
        """Start a new counting game."""
        self.last_counter = None
        self._start_new_round()
        await interaction.response.send_message(
            f"🎲 New counting game started! Begin at {self._start_value()}!"
        )

    @app_commands.command(name="counting_leaderboard", description="Show the counting game leaderboard")
    async def counting_leaderboard(self, interaction: discord.Interaction):
        """Display the leaderboard."""
        await interaction.response.defer()
        leaderboard = await self._show_leaderboard(interaction.channel)
        await interaction.followup.send(
            content="" if isinstance(leaderboard, discord.Embed) else leaderboard,
            embed=leaderboard if isinstance(leaderboard, discord.Embed) else None
        )

async def setup(bot):
    cfg = Config.load()
    if not cfg.counting_channel_id:
        raise RuntimeError(
            "COUNTING_CHANNEL_ID is not set; counting game cannot identify its channel."
        )
    await bot.add_cog(CountingGame(bot))
    logger.info("✅ Counting game cog loaded")
