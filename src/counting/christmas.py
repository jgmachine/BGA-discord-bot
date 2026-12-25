"""The 12 Days of Christmas counting event: Dec 13–24, 2026 (Pacific time).

Every day has its own rule. At the start of each day the bot posts that day's
verse once and starts a fresh round with the day's rules. Whoever hits a hidden
number wins that day's gift (N of them on day N). Christmas morning, the bot
posts a recap verse built from the event's stats.
"""
import json
import random
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Los_Angeles")
EVENT_START = date(2026, 12, 13)
EVENT_DAYS = 12
CHRISTMAS_DAY = date(2026, 12, 25)
CHRISTMAS = 13  # Round.day on Christmas Day: no verse, gifts or badge, just presents to unwrap
# The festive look (scoreboard, reactions, HO-nk) lasts through New Year's Day.
SEASON_END = date(2027, 1, 1)

CORRECT_REACTIONS = ("🎄", "🎁")
WRONG_REACTION = "🪨"
WIN_SHOUT = "🦢 **HO-nk Ho-nk HO-nk!** We have a winner!"
EGG, HATCHED = "🥚", "🐣"
RING, COW, MILK, SPOILED = "💍", "🐄", "🥛", "🤢"
LEAD, FOLLOW = "🕺", "💃"   # day 9's dance partners: whoever hit it, and whoever counted before
# What an empty egg hatches instead of a hen. Not 🪨: that one means a wrong count.
DUDS = ("🧦", "🥔", "🧱", "🪵", "🧻", "🦴", "🥾", "🪳", "🧽", "🥫")


@dataclass(frozen=True)
class DayRules:
    ordinal: str
    gift_line: str     # verse wording: "two turtle doves"
    gift_name: str     # plural noun for totals: "turtle doves"
    emoji: str
    rule: str          # one-line rule shown in the morning post
    targets: int = 1   # hidden numbers per round
    step: int = 1      # +1 counts up from 0, -1 counts down from max, +2 leaps by twos
    target_multiple: int = 1  # hidden numbers are multiples of this
    bonus_pear: bool = False  # day 1: an extra hidden number worth one partridge
    hints: bool = False       # day 4: warm/cold hint at every multiple of 10
    emoji_rule: tuple = ()    # (multiple, emoji) the message must include
    french_multiple: int = 0  # day 3: these multiples must be typed in French
    others_between: int = 1   # people who must count before you can again
    eggs: bool = False        # day 3: counts lay eggs; tap your own to hatch a hidden number
    rings: bool = False       # day 5: a hidden number drops a ring; the first to tap it wins
    cow: int = 0              # day 8: after a win, this many people can tap the cow for a 🥛
    spoiled: int = 0          # day 8: hidden numbers that pour the round out and start over
    partners: bool = False    # day 9: whoever counted just before the winner wins too
    prize: str = ""           # the morning post's "how to win" line, when it isn't the usual


DAYS = {
    1: DayRules("first", "a partridge in a pear tree", "partridges", "🍐",
                "🍐 A secret **pear tree** number hides in every round too: hit it for a "
                "bonus partridge!", bonus_pear=True),
    2: DayRules("second", "two turtle doves", "turtle doves", "🕊️",
                "🕊️ **Two hidden numbers** every round, so two winners!", targets=2),
    3: DayRules("third", "three French hens", "French hens", "🐔",
                "🥚 **Every count lays an egg.** Tap the 🥚 on **your own** number to hatch "
                "it: three of them hide a hen! The round goes on until all three hatch.",
                targets=3, eggs=True),
    4: DayRules("fourth", "four calling birds", "calling birds", "🐦",
                "🐦 At every multiple of 10, the **birds call out** whether the hidden "
                "number is near.", hints=True),
    5: DayRules("fifth", "five golden rings", "golden rings", "💍",
                "💍 **Five golden rings** hide in every round. Count one and the ring drops: "
                "the **first person to tap the 💍** grabs it!", targets=5, rings=True,
                prize="🎁 Grab a ring to win **five golden rings** (5 gifts)."),
    6: DayRules("sixth", "six geese a-laying", "geese", "🪿",
                "🪿 **GOOSE DAY!** Six hidden numbers every round: six Silly Geese up for "
                "grabs!", targets=6),
    7: DayRules("seventh", "seven swans a-swimming", "swans", "🦢",
                "🦢 **Swim upstream!** Count **down** from the top today.", step=-1),
    8: DayRules("eighth", "eight maids a-milking", "maids a-milking", "🥛",
                "🐄 Hit the hidden number and a **cow wanders in**: the first 8 people to tap the "
                "🐄 each get a bonus 🥛. But one number every round is **spoiled milk** 🤢: count "
                "it and the round starts over!", cow=8, spoiled=1),
    9: DayRules("ninth", "nine ladies dancing", "ladies dancing", "💃",
                "💃🕺 **Dance partners!** Whoever counts a hidden number wins it **together "
                "with the person who counted right before them**.", partners=True,
                prize="🎁 Hit a hidden number and you **and your partner** each win **nine "
                      "ladies dancing** (9 gifts)."),
    10: DayRules("tenth", "ten lords a-leaping", "lords a-leaping", "🐸",
                 "🐸 **Leap by twos**: 0, 2, 4, 6…", step=2, target_multiple=2),
    11: DayRules("eleventh", "eleven pipers piping", "pipers piping", "🎶",
                 "🎶 **Multiples of 11 need a pipe tune**: type `22 🎶`, not `22`.",
                 emoji_rule=(11, "🎶")),
    12: DayRules("twelfth", "twelve drummers drumming", "drummers drumming", "🥁",
                 "🥁 **The grand finale:** twelve hidden numbers every round!", targets=12),
}

NORMAL_RULES = DayRules("", "", "", "", "")

# Christmas Day: egg rules in wrapping paper. Every count is a present, and some hide a star.
PRESENT, STAR = "🎁", "🌟"
CHRISTMAS_RULES = DayRules("", "", "", PRESENT, "", targets=5, eggs=True)
STOCKING_STUFFERS = ("🧦", "🧣", "🧤", "🍪", "🍊", "🍬", "🧸", "🚂", "🪀", "🥔", "🧀", "🪥", "🧻", "🧽", "🕯️", "🥜")
SILLY_CHANCE = 0.15  # how often a starless present is silly enough to tell everyone about
SILLY_PRESENTS = (
    "a fruitcake. The tag says 1987.",
    "socks. Inside the socks: more socks.",
    "a jar labelled *Goose Honks (Assorted)*. It's empty now. You heard them leave.",
    "a gift card with $0.38 left on it.",
    "the board game you've been asking for! In Finnish. Missing one meeple.",
    "a smaller box. Inside it, a smaller box. Inside that, a raisin.",
    "a sweater knitted for someone with three arms.",
    "a rubber duck. The goose is looking at it very quietly.",
    "batteries. Toy not included.",
    "a candle that smells like a rulebook.",
    "a coupon for one free hug from a goose. Do not redeem it.",
    "the tape. Just the tape. Somebody ran out of present.",
    "a spoon. It's a very good spoon.",
    "a puzzle: 999 of 1,000 pieces.",
    "a note: *IOU one present. Love, Santa.*",
    "half a gingerbread house. The bite marks look reindeer-ish.",
    "a snow globe. It's snowing in there too, and someone's waving.",
    "a whistle only geese can hear. There are geese outside now.",
    "a d20. It only rolls sevens.",
    "last year's calendar, lightly used.",
)


def today(now=None):
    """The current date in Pacific time."""
    return (now or datetime.now(TZ)).astimezone(TZ).date()


def day_number(now=None):
    """1–12 during the event, else None."""
    n = (today(now) - EVENT_START).days + 1
    return n if 1 <= n <= EVENT_DAYS else None


def event_over(now=None):
    return today(now) > EVENT_START + timedelta(days=EVENT_DAYS - 1)


def is_christmas(now=None):
    return today(now) == CHRISTMAS_DAY


def round_day(now=None):
    """Which day's rules a new round gets: 1-12, CHRISTMAS on Dec 25, else None."""
    return CHRISTMAS if is_christmas(now) else day_number(now)


def in_season(now=None):
    """True from Day 1 through Jan 1: the festive scoreboard and reactions."""
    return EVENT_START <= today(now) <= SEASON_END


def before_event(now=None):
    return today(now) < EVENT_START


def teaser_text():
    """Posted once the evening before Day 1: something is coming at midnight."""
    midnight = int(datetime.combine(EVENT_START, datetime.min.time(), TZ).timestamp())
    return "\n".join([
        "🔔 *jingle… jingle…* 🌙",
        "",
        "Something is stirring at the North Pole.",
        f"At the stroke of midnight (<t:{midnight}:R>), this channel will never "
        "count the same way again.",
        "",
        "🦢 *Twelve days. Twelve rules. One true love.* 🎁",
    ])


def rules_for(day):
    if day == CHRISTMAS:
        return CHRISTMAS_RULES
    return DAYS.get(day, NORMAL_RULES) if day else NORMAL_RULES


# --- rounds --------------------------------------------------------------

@dataclass
class Round:
    """One counting round's rules and hidden numbers (stored as JSON)."""
    day: int = 0
    targets: list = field(default_factory=list)
    pear: int = None
    recent: list = field(default_factory=list)  # latest counters, newest last
    eggs: dict = field(default_factory=dict)  # egg days: {message id: [user id, number]}
    spoiled: list = field(default_factory=list)  # day 8: numbers that start the round over
    taps: dict = field(default_factory=dict)  # bot posts to tap: {message id: {"kind": ring|cow, ...}}
    last_message: int = None  # the latest counted message (day 9 tags the partner's)

    @property
    def rules(self):
        return rules_for(self.day)


def start_value(rules, target_max):
    return target_max if rules.step < 0 else 0


def reachable(rules, target_max):
    """Every number a round with these rules passes through."""
    start = start_value(rules, target_max)
    end = 0 if rules.step < 0 else target_max
    return list(range(start, end + (-1 if rules.step < 0 else 1), rules.step))


def new_round(day, target_max, rng=random):
    rules = rules_for(day)
    # The opening number is never hidden: that would be a free win.
    pool = [n for n in reachable(rules, target_max)[1:] if n % rules.target_multiple == 0]
    if rules.eggs:
        pool = pool[:-1]  # the coop closes on the top number: no time to hatch it
    count = min(rules.targets, len(pool))
    targets = sorted(rng.sample(pool, count))
    rest = [n for n in pool if n not in targets]
    pear = rng.choice(rest) if rules.bonus_pear and rest else None
    spoiled = sorted(rng.sample(rest, min(rules.spoiled, len(rest))))
    return Round(day=day or 0, targets=targets, pear=pear, recent=[], spoiled=spoiled)


# --- parsing a count -----------------------------------------------------

_UNITS = ["zero", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf",
          "dix", "onze", "douze", "treize", "quatorze", "quinze", "seize",
          "dix sept", "dix huit", "dix neuf"]
_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante"}


def _french(n):
    """French words for 0–100, accents and hyphens dropped (as normalized)."""
    if n < 20:
        return [_UNITS[n]]
    if n == 100:
        return ["cent"]
    if n < 70:
        tens, unit = divmod(n, 10)
        base = _TENS[tens * 10]
        if unit == 0:
            return [base]
        if unit == 1:
            return [f"{base} et un", f"{base} un"]
        return [f"{base} {_UNITS[unit]}"]
    if n < 80:  # soixante-dix … soixante-dix-neuf, or Swiss/Belgian septante
        rest = n - 60
        forms = ["soixante et onze", "soixante onze"] if rest == 11 else [
            f"soixante {_UNITS[rest]}"]
        return forms + _regional(("septante",), n - 70)
    rest = n - 80  # quatre-vingts … quatre-vingt-dix-neuf
    forms = ["quatre vingts", "quatre vingt"] if rest == 0 else [f"quatre vingt {_UNITS[rest]}"]
    if n < 90:
        return forms + _regional(("huitante", "octante"), n - 80)
    return forms + _regional(("nonante",), n - 90)


def _regional(words, unit):
    """Swiss/Belgian forms like septante-deux, nonante et un."""
    forms = []
    for word in words:
        if unit == 0:
            forms.append(word)
        elif unit == 1:
            forms += [f"{word} et un", f"{word} un"]
        else:
            forms.append(f"{word} {_UNITS[unit]}")
    return forms


FRENCH_NUMBERS = {form: n for n in range(101) for form in _french(n)}


def normalize_words(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[-'’.,!]", " ", text)
    return " ".join(text.split())


_NUMBER_MSG = re.compile(r"^\s*(\d+)\s*(.*?)\s*$", re.DOTALL)


def parse_count(content):
    """What a message counts as: (number, extra text, typed_in_french) or None for chat."""
    match = _NUMBER_MSG.match(content)
    if match:
        return int(match.group(1)), match.group(2), False
    words = normalize_words(content)
    if words in FRENCH_NUMBERS:
        return FRENCH_NUMBERS[words], "", True
    return None


def rule_problem(rules, number, extra, in_french):
    """Why a correct number breaks today's rule, or None if it's fine.

    0, where every round starts, is exempt.
    """
    if number == 0:
        return None
    if rules.french_multiple and number % rules.french_multiple == 0 and not in_french:
        words = _french(number)[0]
        return f"🐔 Multiples of 3 must be in French today! Try **{words}**."
    if rules.emoji_rule:
        multiple, emoji = rules.emoji_rule
        if number % multiple == 0 and emoji not in extra:
            return f"{emoji} Multiples of {multiple} need a {emoji} today! Try `{number} {emoji}`."
    return None


def egg_change_text(start):
    """Posted once on Day 3 when the egg rule replaced the French rule."""
    return "\n".join([
        "🐔 **Change of plans: no more French!** Today's rule is now:",
        f"{EGG} **Every count lays an egg.** Tap the {EGG} on **your own** number to hatch it.",
        f"{HATCHED} Three eggs hide a French hen: hatch one to win **three French hens** "
        "(3 gifts). The rest hatch random junk 🧦🥔🧱.",
        "🪺 The round keeps going until all three hens hatch. If the count reaches 100 "
        "first, the coop closes and any unhatched hens are lost.",
        "",
        f"🔔 Fresh round with the new rule: start counting at **{start}**!",
    ])


def coop_closed_text(lost, start):
    """The count reached the top with hens still in their eggs."""
    where = ", ".join(str(n) for n in sorted(lost))
    hens = f"{len(lost)} hen{'s' if len(lost) != 1 else ''}"
    return (f"🪺 **The coop closes!** {hens} never hatched (hiding at {where}). "
            f"Tap the {EGG} on your own numbers next time!\n"
            f"🔔 New round: start counting at **{start}**!")


def presents_text(start):
    """Christmas morning's post: the day's one-off rule."""
    return "\n".join([
        f"{PRESENT} **It's Christmas morning, and there's a pile of presents under the tree!** 🎄",
        "",
        f"{PRESENT} **Every count is a wrapped present.** Tap the {PRESENT} on **your own** number to unwrap it.",
        f"{STAR} **Five presents every round hide a Christmas star.** Unwrap one to win, and a {STAR} shines "
        "by your name on the boards. The rest are… well, it's the thought that counts. 🧦🥔🧀",
        "🎄 The round goes on until all five stars are found. If the count reaches 100 first, Santa takes "
        "the rest back.",
        "",
        "-# Today only. The 12 Days gifts and badges are final: this one's just for fun.",
        f"🔔 Start counting at **{start}**. Merry Christmas! 🎅",
    ])


def presents_gone_text(lost, start):
    """Christmas: the count reached the top with stars still wrapped."""
    where = ", ".join(str(n) for n in sorted(lost))
    stars = f"{len(lost)} star{'s' if len(lost) != 1 else ''}"
    return (f"🎅 **Santa takes the rest back!** {stars} never got unwrapped (hiding at {where}). "
            f"Tap the {PRESENT} on your own numbers next time!\n"
            f"🔔 More presents! Start counting at **{start}**!")


def silly_present_text(name, number, rng=random):
    return f"{PRESENT} **{name}** unwraps {number}: {rng.choice(SILLY_PRESENTS)}"


def ring_text(number, grabbed_by=None):
    """Day 5: the post people tap to grab a dropped ring (edited once it's grabbed)."""
    if grabbed_by:
        return f"{RING} The golden ring from **{number}** was grabbed by {grabbed_by}!"
    return f"{RING} **A golden ring dropped at {number}!** First to tap the {RING} below grabs it!"


def cow_text(number, names, most):
    """Day 8: the post people tap to milk the cow (edited as people tap)."""
    head = f"{COW} **A cow wandered in at {number}!**"
    if len(names) >= most:
        return f"{head} The pail is full: {MILK} for " + ", ".join(names) + "."
    tap = f"First {most} to tap the {COW} below get a bonus {MILK} (1 gift)."
    got = f"\n{MILK} {len(names)}/{most}: " + ", ".join(names) if names else ""
    return f"{head} {tap}{got}"


def spoiled_text(number, start):
    return (f"{SPOILED} **Spoiled milk at {number}!** Pour it out: the hidden numbers are reshuffled "
            f"and the round starts over.\n🔔 New round: start counting at **{start}**!")


def bird_hint(number, targets):
    """Day 4 call at multiples of 10: how near the closest hidden number is."""
    if not targets or number % 10 != 0:
        return None
    distance = min(abs(t - number) for t in targets)
    if distance <= 5:
        return "🐦🔥 The birds are SCREECHING. A hidden number is very close!"
    if distance <= 15:
        return "🐦 The birds are chirping… it's getting warmer."
    return "🐦❄️ The birds are quiet. Nothing nearby."


# --- posts ---------------------------------------------------------------

def gift_total_name(day, qty):
    return f"{qty} {DAYS[day].gift_name}" if qty != 1 else DAYS[day].gift_line


def sung_verse(day):
    """The cumulative verse for a day, one gift per line, as the song goes."""
    lines = [f"🎶 *On the {DAYS[day].ordinal} day of Christmas, my true love gave to me:*"]
    for d in range(day, 0, -1):
        gift = DAYS[d].gift_line
        if d == 1 and day > 1:
            gift = f"and {gift}"
        lines.append(f"{DAYS[d].emoji} *{gift[0].upper() + gift[1:]}*")
    return "\n".join(lines)


def verse_text(day, target_max, gift_leaders):
    """The morning post for a day. gift_leaders: [(mention, gifts)] best first."""
    rules = DAYS[day]
    start = start_value(rules, target_max)
    parts = [
        f"🎄 **12 Days of Counting: Day {day} of 12!** 🎄",
        "",
        sung_verse(day),
        "",
        f"📜 **Today's rule:** {rules.rule}",
        rules.prize or f"🎁 Hit a hidden number to win **{rules.gift_line}** "
                       f"({day} gift{'s' if day > 1 else ''}).",
        f"🔔 New round: start counting at `{start}`!",
    ]
    if gift_leaders:
        board = ", ".join(f"{m} ({g})" for m, g in gift_leaders[:3])
        parts += ["", f"🏆 Most gifts so far: {board}"]
    return "\n".join(parts)


def recap_text(stats):
    """Christmas morning verse from the event's stats.

    stats: wins, mistakes, counted, top_counter (mention or None),
    top_counter_count, true_love (mention or None), true_love_gifts.
    """
    lines = ["🎄 **On the twelve days of counting, the channel gave to me:**"]
    if stats.get("top_counter"):
        lines.append(f"🔢 **{stats['top_counter_count']} numbers** from {stats['top_counter']},")
    lines += [
        f"🪿 **{stats['wins']} Silly Geese** a-honking,",
        f"🪨 **{stats['mistakes']} lumps of coal**,",
        f"🎄 **{stats['counted']} numbers counted**,",
    ]
    if stats.get("true_love"):
        lines.append(f"💝 and my **True Love: {stats['true_love']}**, with "
                     f"**{stats['true_love_gifts']} gifts!**")
    lines += ["", "Merry Christmas, everyone! 🎅"]
    return "\n".join(lines)


# --- festive scoreboard ----------------------------------------------------

FESTIVE_RANKS = [  # (wins needed, title); colors alternate red and green
    (100, "🎅 Santa's Head Goose"),
    (50, "🦌 Reindeer Royal Goose"),
    (25, "🧝 Elf Veteran Goose"),
    (10, "⛄ Snow Goose"),
    (0, "❄️ Little Snowflake"),
]


def festive_title(plain_title):
    """Swap a regular rank title for its festive version (same thresholds)."""
    order = ["🔱 Legendary Goose", "👑 Royal Goose", "⚔️ Veteran Goose",
             "🎖️ Elite Goose", "🥚 Gosling"]
    return FESTIVE_RANKS[order.index(plain_title)][1] if plain_title in order else plain_title


def festive_bar(progress, length=10):
    filled = int(length * (progress / 100))
    return "🎁" * filled + "▫️" * (length - filled)


def festive_streak(streak, name):
    if streak == 2:
        return f"🔔 {name} is jingling all the way!"
    if streak == 3:
        return f"🔥 {name} is roasting on an open fire!"
    if streak > 3:
        return f"🔥 {name}'s chestnuts are roasting: {streak} wins in a row!"
    return ""


def badge_row(days):
    """The emoji badges for the days someone won on, in day order."""
    return "".join(DAYS[d].emoji for d in sorted(days) if d in DAYS)


def badge_card(days):
    """All twelve slots: the badge where won, a blank where not (yet)."""
    return " ".join(DAYS[d].emoji if d in days else "▫️" for d in range(1, EVENT_DAYS + 1))


def gifts_so_far(total):
    return f"{total} gift{'s' if total != 1 else ''} so far"


# --- winner GIFs -----------------------------------------------------------

GIFS_FILE = Path(__file__).parent.parent / "gifs" / "christmas-gifs.json"


def winner_gif(day, rng=random):
    """A festive winner GIF: the day's gift, a Christmas goose or a movie classic."""
    gifs = json.loads(GIFS_FILE.read_text())
    day_gifs = gifs["days"].get(str(day), []) if day else []
    pools = [(gifs["movies"], 35), (gifs["geese"], 25)]
    if day_gifs:
        pools.append((day_gifs, 40))
    pool = rng.choices([p for p, _ in pools], weights=[w for _, w in pools])[0]
    return rng.choice(pool)
