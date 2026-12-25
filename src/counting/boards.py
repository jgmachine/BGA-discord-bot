"""Counting-channel boards in Discord's Components V2 layout: the 12 Days board,
the all-time board and a player's own card. Pure functions: the cog gathers the data.

Buttons route by custom_id ("cnt:me", "cnt:all", "cnt:event") through the cog's
on_interaction listener, so they keep working after restarts.
"""
import discord

from . import christmas

RED = 0xC0392B
GREEN = 0x1E8449
GOOSE = 0x5865F2
MEDALS = ["🥇", "🥈", "🥉"]
MAX_LINES = 20


def _place(i):
    return MEDALS[i] if i < 3 else f"`#{i + 1}`"


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _buttons(*which):
    labels = {"me": ("My card", "🦢"), "all": ("All-time board", "🏆"), "event": ("12 Days board", "🎄")}
    row = discord.ui.ActionRow()
    for key in which:
        label, emoji = labels[key]
        row.add_item(discord.ui.Button(label=label, emoji=emoji, custom_id=f"cnt:{key}",
                                       style=discord.ButtonStyle.secondary))
    return row


def _finish(view, box, new_round):
    view.add_item(box)
    if new_round:
        view.add_item(discord.ui.TextDisplay(new_round))
    return view


def event_view(day, collectors, all_time_leader, rounds, new_round=None, stars=()):
    """The 12 Days board. collectors: [(name, days set, gifts)] best first.
    stars: names of everyone who unwrapped a Christmas star.
    all_time_leader: (name, wins) or None."""
    view = discord.ui.LayoutView(timeout=60)
    box = discord.ui.Container(accent_colour=RED if (day or 0) % 2 else GREEN)
    if day:
        rules = christmas.DAYS[day]
        gifts = _plural(day, "gift")
        box.add_item(discord.ui.TextDisplay(
            f"## 🎄 12 Days of Counting · Day {day} of 12\n"
            f"{rules.emoji} **{rules.gift_line[0].upper()}{rules.gift_line[1:]}**\n"
            f"Win a round today to earn the {rules.emoji} badge and {gifts}. Collect all 12 badges!\n"
            f"-# Today's rule: {rules.rule}"))
    else:
        box.add_item(discord.ui.TextDisplay(
            "## 🎄 12 Days of Counting · the final collection\n"
            "The twelve days are over. Here's who collected what. Merry Christmas! 🎅"))
    box.add_item(discord.ui.Separator())
    if collectors:
        lines = []
        for i, (name, days, gifts) in enumerate(collectors[:MAX_LINES]):
            crown = " 👑" if len(days) == christmas.EVENT_DAYS else ""
            lines.append(f"{_place(i)} **{name}** · {christmas.badge_row(days)}{crown} · 🎁 {gifts}")
        if len(collectors) > MAX_LINES:
            lines.append(f"-# …and {len(collectors) - MAX_LINES} more collecting")
        box.add_item(discord.ui.TextDisplay("### 🎁 Most gifts\n" + "\n".join(lines)))
    else:
        box.add_item(discord.ui.TextDisplay(
            "### 🎁 Most gifts\nNobody yet: find a hidden number to earn the first badge!"))
    if stars:
        box.add_item(discord.ui.TextDisplay(f"### {christmas.STAR} Found a Christmas star\n" + ", ".join(stars)))
    box.add_item(discord.ui.Separator())
    leader = (f"🦢 All-time: **{all_time_leader[0]}** leads with {_plural(all_time_leader[1], 'win')} · "
              if all_time_leader else "")
    box.add_item(discord.ui.TextDisplay(f"-# {leader}{_plural(rounds, 'round')} played"))
    box.add_item(_buttons("me", "all"))
    return _finish(view, box, new_round)


def alltime_view(rows, rounds, festive, new_round=None):
    """The all-time board. rows: [(name, wins, title, streak)] best first."""
    view = discord.ui.LayoutView(timeout=60)
    box = discord.ui.Container(accent_colour=RED if festive else GOOSE)
    box.add_item(discord.ui.TextDisplay(
        f"## {'🎄' if festive else '🦢'} Silly Goose Championship · all-time\n"
        f"-# {_plural(rounds, 'round')} played since the beginning"))
    box.add_item(discord.ui.Separator())
    if rows:
        lines = []
        for i, (name, wins, title, streak) in enumerate(rows[:MAX_LINES]):
            hot = f" · 🔥{streak}" if streak >= 3 else ""
            lines.append(f"{_place(i)} **{name}** · {_plural(wins, 'win')} · {title}{hot}")
        box.add_item(discord.ui.TextDisplay("\n".join(lines)))
    else:
        box.add_item(discord.ui.TextDisplay("No winners yet!"))
    box.add_item(discord.ui.Separator())
    box.add_item(_buttons("me", "event") if festive else _buttons("me"))
    return _finish(view, box, new_round)


def card_view(name, title, bar, wins, next_threshold, rank, players, streak, badges=None, gifts=0, star=False):
    """A player's own card (sent privately). badges: set of days, or None outside the season."""
    view = discord.ui.LayoutView(timeout=60)
    box = discord.ui.Container(accent_colour=RED if badges is not None else GOOSE)
    goal = (f"{wins}/{next_threshold} wins to the next title" if wins < next_threshold
            else f"{_plural(wins, 'win')}: the top title!")
    extra = f" · 🔥 {streak} in a row" if streak >= 2 else ""
    box.add_item(discord.ui.TextDisplay(
        f"## 🦢 {name}\n**{title}**\n{bar} {goal}\n"
        f"-# #{rank} of {players} on the all-time board{extra}"))
    if badges is not None:
        box.add_item(discord.ui.Separator())
        box.add_item(discord.ui.TextDisplay(
            f"### 🏅 12 Days badges: {len(badges)} of {christmas.EVENT_DAYS}\n"
            f"{christmas.badge_card(badges)}{' ' + christmas.STAR if star else ''}\n"
            f"🎁 {christmas.gifts_so_far(gifts)}"))
    view.add_item(box)
    return view
