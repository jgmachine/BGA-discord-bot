import asyncio
import json
import logging
import random
import time
from dataclasses import asdict
import discord
from discord.ext import commands, tasks
from discord import app_commands
from src import announcements
from src.database import Database
from src.config import Config
from pathlib import Path

from . import boards, christmas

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
        # (number, until): the next number of a round that just ended, ignored for a few
        # seconds so someone typing it while the win is celebrated doesn't get coal
        self.late = None
        self.names = {}  # user id -> name, so boards don't look everyone up every time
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
        old = self.round
        self.round = christmas.new_round(christmas.round_day(), self.target_range[1])
        if old.day and old.day == self.round.day:  # a cow still in the barn stays tappable today
            self.round.taps = {k: t for k, t in old.taps.items() if t.get("kind") == "cow"}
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

    async def _name(self, user_id):
        if user_id in self.names:
            return self.names[user_id]
        user = self.bot.get_user(user_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(user_id)
            except discord.HTTPException:
                return f"Unknown User ({user_id})"
        self.names[user_id] = user.name
        return user.name

    async def _names(self, user_ids):
        """Names for many players at once (looked up in parallel, then remembered)."""
        return await asyncio.gather(*(self._name(uid) for uid in user_ids))

    def _badge_note(self, user_id, day):
        """'🏅 New badge: 🍐 (3 of 12)' the first time someone wins a gift on a day."""
        if self.database.has_badge(user_id, day):
            return ""
        have = len(self.database.badges().get(user_id, set())) + 1
        return f"🏅 **New badge:** {christmas.DAYS[day].emoji} ({have} of {christmas.EVENT_DAYS})"

    async def _event_view(self, new_round=None):
        """The 12 Days board: most gifts first, then badges, all-time wins in the background."""
        badges = self.database.badges()
        standings = self.database.season_standings(200)
        standings.sort(key=lambda r: (-r[1], -len(badges.get(r[0], ()))))  # gifts, then badges
        top_rows = standings[:boards.MAX_LINES]
        names = await self._names([uid for uid, _, _, _ in top_rows])
        collectors = [(name, badges.get(uid, set()), gifts)
                      for name, (uid, gifts, _, _) in zip(names, top_rows)]
        collectors += [("", set(), 0)] * max(0, len(standings) - boards.MAX_LINES)
        top = self.database.get_leaderboard_with_streaks(1)
        leader = (await self._name(top[0][0]), top[0][1]) if top else None
        stars = await self._names(sorted(self.database.star_holders()))
        return boards.event_view(christmas.day_number(), collectors, leader,
                                 self.database.total_wins(), new_round, stars)

    async def _alltime_view(self, new_round=None):
        festive = self._festive()
        leaders = self.database.get_leaderboard_with_streaks(boards.MAX_LINES)
        names = await self._names([uid for uid, _, _ in leaders])
        rows = []
        for name, (_, wins, streak) in zip(names, leaders):
            title = self._get_rank_info(wins)[0]
            rows.append((name, wins, christmas.festive_title(title) if festive else title, streak))
        return boards.alltime_view(rows, self.database.total_wins(), festive, new_round)

    async def _board(self, new_round=None):
        """The board posted after each round: the 12 Days board during the event and
        its afterglow (through Jan 1), the all-time board otherwise."""
        if self._festive():
            return await self._event_view(new_round)
        return await self._alltime_view(new_round)

    def _card_view(self, user):
        wins, streak, rank, players = self.database.player_score(user.id)
        title, _, progress, next_threshold = self._get_rank_info(wins)
        festive = self._festive()
        bar = (christmas.festive_bar(progress) if festive
               else f"`{self._create_progress_bar(wins, progress)}`")
        badges = self.database.badges().get(user.id, set()) if festive else None
        return boards.card_view(user.display_name,
                                christmas.festive_title(title) if festive else title,
                                bar, wins, next_threshold, rank, players, streak,
                                badges, self.database.gift_total(user.id) if festive else 0,
                                festive and user.id in self.database.star_holders())

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        """The board's buttons: My card, All-time board, 12 Days board (private replies)."""
        if interaction.type != discord.InteractionType.component:
            return
        cid = (interaction.data or {}).get("custom_id", "")
        if not cid.startswith("cnt:"):
            return
        if cid not in ("cnt:me", "cnt:all", "cnt:event"):
            return
        try:
            # Answer Discord at once (it allows 3 seconds), then build the board
            await interaction.response.defer(ephemeral=True, thinking=True)
            if cid == "cnt:me":
                view = self._card_view(interaction.user)
            elif cid == "cnt:all":
                view = await self._alltime_view()
            else:
                view = await self._event_view()
            await interaction.followup.send(view=view, ephemeral=True)
        except Exception:
            logger.exception("Counting board button failed")

    async def _reject(self, message, text):
        await message.add_reaction(self._wrong_reaction())
        await message.channel.send(text)
        if christmas.day_number():
            self.database.add_stat("mistakes")

    async def _win(self, user, channel, number, rules, festive_day, headline="", partner=None):
        """Someone found a hidden number: gifts, celebration, and a new round once
        every hidden number of this round is found. partner: (user id, message id) of
        day 9's dance partner, who wins the gifts too."""
        presents = self.round.day == christmas.CHRISTMAS
        self.round.targets.remove(number)
        self._record_win(user.id)
        first_star = presents and self.database.claim_flag(f"xmas-star-{user.id}")
        badge = self._badge_note(user.id, festive_day) if festive_day else ""
        partner_badge = self._badge_note(partner[0], festive_day) if festive_day and partner else ""
        if festive_day:
            self.database.add_stat("wins")
            self.database.add_gift(user.id, festive_day, festive_day)
            if partner:
                self.database.add_gift(partner[0], festive_day, festive_day, kind="partner")
        round_over = not self.round.targets
        if round_over:
            # Start the next round now, before the celebration posts: numbers typed
            # meanwhile can't continue the finished round. The winner can't start it.
            late = (self.current_count + rules.step, time.monotonic() + 15)
            self.last_counter = user.id
            self._start_new_round()
            self.late = late
        else:
            self.target_number = self.round.targets[0]
            self._save_game_state()
        await channel.send(
            christmas.winner_gif(festive_day) if self._festive()
            else self._get_random_goose_gif()
        )
        # One message for the celebration (fewer posts, less lag)
        lines = [headline] if headline else []
        lines += [
            christmas.WIN_SHOUT if self._festive() else "🦢 HONK HONK! We have a winner!",
            f"Congratulations {user.mention}, you are now the holder of the Silly Goose! 🎉",
        ]
        if festive_day:
            total = self.database.gift_total(user.id)
            lines.append(f"🎁 You receive **{christmas.DAYS[festive_day].gift_line}**! "
                         f"({christmas.gifts_so_far(total)})")
            if badge:
                lines.append(badge)
            if partner:
                lines.append(f"{christmas.FOLLOW}{christmas.LEAD} **Dance partners!** <@{partner[0]}> "
                             f"counted right before, so they get **{christmas.DAYS[festive_day].gift_line}** "
                             f"too! ({christmas.gifts_so_far(self.database.gift_total(partner[0]))})")
                if partner_badge:
                    lines.append(f"<@{partner[0]}>: {partner_badge}")
        if first_star:
            lines.append(f"{christmas.STAR} A **Christmas star** now shines on your card and the board!")
        streak = self.database.player_score(user.id)[1]
        streak_msg = (christmas.festive_streak(streak, user.name)
                      if self._festive()
                      else self._get_streak_message(streak, user.name))
        if streak_msg:
            lines.append(streak_msg)
        if not round_over:
            left = len(self.round.targets)
            if rules.rings:
                lines.append(f"{christmas.RING} {left} more ring{'s' if left > 1 else ''} hidden "
                             f"this round. Keep counting!")
            elif presents:
                lines.append(f"{christmas.PRESENT} {left} more star{'s' if left > 1 else ''} still wrapped. Keep "
                             f"counting, and tap the {christmas.PRESENT} on your own numbers!")
            elif rules.eggs:
                lines.append(f"{christmas.EGG} {left} more hen{'s' if left > 1 else ''} still in "
                             f"{'their eggs' if left > 1 else 'its egg'}. Keep counting, and tap "
                             f"the {christmas.EGG} on your own numbers!")
            else:
                lines.append(f"🪿 {left} more hidden number{'s' if left > 1 else ''} this round. Keep counting!")
        await channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions(users=True))
        if rules.cow and festive_day:
            post = await channel.send(christmas.cow_text(number, [], rules.cow))
            self.round.taps[str(post.id)] = {"kind": "cow", "number": number, "most": rules.cow,
                                             "by": [], "names": []}
            self._save_game_state()
            await post.add_reaction(christmas.COW)
        if round_over:
            board = await self._board(
                f"🔔 **New round starting!** I'm a computer, so start at **{self._start_value()}**!")
            await channel.send(view=board, allowed_mentions=discord.AllowedMentions.none())

    async def _close_coop(self, channel, rules):
        """Egg days: the count reached the top with hens unhatched. New round."""
        lost = list(self.round.targets)
        gone = (christmas.presents_gone_text if self.round.day == christmas.CHRISTMAS
                else christmas.coop_closed_text)
        late = (self.current_count + rules.step, time.monotonic() + 15)
        self.last_counter = None  # nobody won, so anyone may start the next round
        self._start_new_round()
        self.late = late
        await channel.send(gone(lost, self._start_value()))

    async def _spoil(self, message, number, rules):
        """Day 8: someone counted the spoiled milk. New hidden numbers, start over."""
        late = (self.current_count + rules.step, time.monotonic() + 15)
        self.last_counter = None  # nobody won, so anyone may start the next round
        self._start_new_round()
        self.late = late
        await message.add_reaction(christmas.SPOILED)
        await message.channel.send(christmas.spoiled_text(number, self._start_value()))

    async def _drop_ring(self, channel, number):
        """Day 5: a hidden number was counted; its ring waits for the first tap."""
        post = await channel.send(christmas.ring_text(number))
        self.round.taps[str(post.id)] = {"kind": "ring", "number": number}
        self._save_game_state()
        await post.add_reaction(christmas.RING)

    async def _tap(self, payload, emoji):
        """Day 5 rings and day 8 cows: taps on the bot's own posts."""
        key = str(payload.message_id)
        tap = self.round.taps.get(key)
        if not tap:
            return
        channel = self._channel()
        post = channel.get_partial_message(payload.message_id)
        if tap["kind"] == "ring" and emoji == christmas.RING:
            del self.round.taps[key]  # before any await: only the first tap grabs it
            if tap["number"] not in self.round.targets:
                self._save_game_state()
                return
            user = payload.member or await self.bot.fetch_user(payload.user_id)
            await self._win(user, channel, tap["number"], self.round.rules, christmas.day_number(),
                            headline=f"{christmas.RING} **{user.name} grabbed the golden ring from "
                                     f"{tap['number']}!**")
            await post.edit(content=christmas.ring_text(tap["number"], user.mention),
                            allowed_mentions=discord.AllowedMentions.none())
        elif tap["kind"] == "cow" and emoji == christmas.COW:
            if payload.user_id in tap["by"] or len(tap["by"]) >= tap["most"]:
                return
            tap["by"].append(payload.user_id)
            user = payload.member or await self.bot.fetch_user(payload.user_id)
            tap["names"].append(getattr(user, "display_name", None) or user.name)
            if len(tap["by"]) >= tap["most"]:
                del self.round.taps[key]
            day = christmas.day_number()
            if day:
                self.database.add_gift(payload.user_id, day, 1, kind="milk")
            self._save_game_state()
            await post.edit(content=christmas.cow_text(tap["number"], tap["names"], tap["most"]),
                            allowed_mentions=discord.AllowedMentions.none())

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        """Egg days: tapping the egg on your own number hatches it. Ring and cow days:
        tapping the bot's post grabs the ring or milks the cow."""
        if payload.channel_id != self.config.counting_channel_id or payload.user_id == self.bot.user.id:
            return
        emoji = str(payload.emoji)
        if emoji in (christmas.RING, christmas.COW):
            try:
                await self._tap(payload, emoji)
            except Exception:
                logger.exception("Counting tap failed")
            return
        presents = self.round.day == christmas.CHRISTMAS
        if emoji != (christmas.PRESENT if presents else christmas.EGG):
            return
        egg = self.round.eggs.get(str(payload.message_id))
        if not egg or egg[0] != payload.user_id:
            return
        del self.round.eggs[str(payload.message_id)]
        number = egg[1]
        channel = self._channel()
        message = channel.get_partial_message(payload.message_id)
        if number in self.round.targets:
            user = payload.member or await self.bot.fetch_user(payload.user_id)
            await message.add_reaction(christmas.STAR if presents else christmas.HATCHED)
            await self._win(user, channel, number, self.round.rules, christmas.day_number(),
                            headline=(f"{christmas.STAR} **{number} was hiding a Christmas star!**" if presents
                                      else f"{christmas.HATCHED} **{number} hatched a French hen!**"))
        else:
            self._save_game_state()
            await message.add_reaction(random.choice(christmas.STOCKING_STUFFERS if presents else christmas.DUDS))
            if presents and random.random() < christmas.SILLY_CHANCE:
                name = getattr(payload.member, "display_name", None) or await self._name(payload.user_id)
                await channel.send(christmas.silly_present_text(name, number), silent=True,
                                   allowed_mentions=discord.AllowedMentions.none())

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

        if (self.late and time.monotonic() < self.late[1] and number == self.late[0]
                and number != expected):
            await message.add_reaction("⌛")  # too late: that round just ended
            return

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

        self.names[message.author.id] = message.author.name
        self.last_counter = message.author.id
        self.current_count = number
        before = (self.round.recent[-1], self.round.last_message) if self.round.recent else None
        self.round.recent = (self.round.recent + [message.author.id])[-5:]
        self.round.last_message = message.id
        festive_day = christmas.day_number()
        if festive_day:
            self.database.add_count(message.author.id)

        if self.round.pear is not None and number == self.round.pear:
            self.round.pear = None
            await message.add_reaction("🍐")
            if festive_day:
                badge = self._badge_note(message.author.id, festive_day)
                self.database.add_gift(message.author.id, festive_day, 1, kind="pear")
                total = self.database.gift_total(message.author.id)
                await message.channel.send(
                    f"🍐 {message.author.mention} found the **pear tree**! Bonus: "
                    f"{christmas.DAYS[festive_day].gift_line}. ({christmas.gifts_so_far(total)})"
                    + (f"\n{badge}" if badge else "")
                )

        if number in self.round.spoiled:
            await self._spoil(message, number, rules)
            return
        if number in self.round.targets and rules.rings:
            await message.add_reaction(self._correct_reaction())
            await self._drop_ring(message.channel, number)
        elif number in self.round.targets and not rules.eggs:
            partner = before if rules.partners and before and before[0] != message.author.id else None
            if partner:
                await message.add_reaction(christmas.LEAD)
                if partner[1]:
                    await message.channel.get_partial_message(partner[1]).add_reaction(christmas.FOLLOW)
            await self._win(message.author, message.channel, number, rules, festive_day, partner=partner)
        else:
            if rules.eggs:
                # The win waits until its owner taps the egg (on_raw_reaction_add).
                self.round.eggs[str(message.id)] = [message.author.id, number]
                await message.add_reaction(christmas.PRESENT if self.round.day == christmas.CHRISTMAS
                                           else christmas.EGG)
            else:
                await message.add_reaction(self._correct_reaction())
            if rules.hints and number != start:
                hint = christmas.bird_hint(number, self.round.targets)
                if hint:
                    await message.channel.send(hint)
            if rules.eggs and number == christmas.reachable(rules, self.target_range[1])[-1]:
                await self._close_coop(message.channel, rules)
                return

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
            elif day == 3 and self.database.claim_flag("xmas-day3-eggs"):
                # The French rule was too much: Day 3 switched to eggs mid-day.
                self._start_new_round()
                await channel.send(christmas.egg_change_text(self._start_value()))
                logger.info("🥚 Posted the Day 3 egg rule change")
            elif christmas.event_over() and self.database.claim_flag("xmas-recap"):
                self.last_counter = None
                self._start_new_round()  # Christmas rules on the 25th, normal ones after
                await channel.send(christmas.recap_text(self._recap_stats()),
                                   allowed_mentions=NO_PINGS)
                if not christmas.is_christmas():
                    await channel.send(
                        f"🎲 Back to the regular game. Start counting at {self._start_value()}!"
                    )
                logger.info("🎄 Posted Christmas recap")
            # Christmas Day's own rule, then back to normal on the 26th. Both on their own
            # flags, so this also works if the recap went out before this was deployed.
            if christmas.is_christmas() and self.database.claim_flag("xmas-presents"):
                self.last_counter = None
                self._start_new_round()
                await channel.send(view=await self._event_view(), allowed_mentions=NO_PINGS)
                await channel.send(christmas.presents_text(self._start_value()))
                logger.info("🎁 Posted the Christmas presents rule")
            elif self.round.day == christmas.CHRISTMAS and not christmas.is_christmas():
                self.last_counter = None
                self._start_new_round()  # no longer a Christmas round, so this runs once
                await channel.send("🎄 The presents are all unwrapped! 🎲 Back to the regular game. "
                                   f"Start counting at {self._start_value()}!")
                logger.info("🎲 Back to normal counting after Christmas")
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

    @app_commands.command(name="counting_gifts", description="Show the 12 Days of Counting board: badges and gifts")
    async def counting_gifts(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.followup.send(view=await self._event_view(),
                                        allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="counting_me", description="Your Silly Goose rank, progress and 12 Days badges")
    async def counting_me(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=self._card_view(interaction.user), ephemeral=True)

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
        await interaction.followup.send(view=await self._alltime_view(),
                                        allowed_mentions=discord.AllowedMentions.none())

async def setup(bot):
    cfg = Config.load()
    if not cfg.counting_channel_id:
        raise RuntimeError(
            "COUNTING_CHANNEL_ID is not set; counting game cannot identify its channel."
        )
    await bot.add_cog(CountingGame(bot))
    logger.info("✅ Counting game cog loaded")
