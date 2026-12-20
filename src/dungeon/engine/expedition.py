"""The shared expedition: rooms, moves, hourly rounds, loot and death. No Discord code here.

An hourly co-op adventure:
- The world moves in rounds, one an hour, on the hour.
- Each round you pick one move for your character: attack a monster, disarm a trap,
  guard the party, bandage a teammate, hand someone your eggnog. A standing strategy takes over
  between orders. Players can repeat a move for the rest of the room.
- Once you join a floor you're in until it's done: no running home. Idle people can
  still get hit, so friends patch each other up.
- Each round everyone acts, then the room answers: monsters strike back, traps snap,
  hazards count down. Every blow, both ways, goes in that round's log, which players
  can read in History.
- Clearing a floor carries everyone in it back to town with their loot. Falling
  costs your bag and a couple of rounds in the infirmary.
- One shared front: everyone's work on a room adds up, and the next room opens by
  itself when one is cleared.

Combat is meant to feel real and to need a party:
- Every swing rolls to hit, and monsters roll to hit you. Armor can turn a blow aside.
- Weapons do slashing, piercing, crushing or flame damage. Monsters are made of
  something (tin, plush, porcelain…) that is weak to one kind and resists another.
  Nobody knows which until someone lands that kind of hit; then the board shows it
  for everyone, for good.
- Hits leave marks: hammers daze, blades open bleeding wounds, spells set things
  burning. Monsters daze, cut, blind and tangle people back.
- Monsters show what they'll do next round (their intent): go for one person, sweep
  everyone, wind up a huge blow, curl up, or call for backup. Plan around it.
- Stamina ⚡ builds a point a round you act (up to 3); your weapon's special move spends
  it: Smash, Find the Gap, Lash Them All, Impale, Recite.
- The party has a few lives for the whole run: each fall costs one, a hearth gives one
  back, and when they're gone the run is over.
- Each floor is built for a minimum party (2, 3, 4…). Fewer people still face a room
  sized for the full party. Players are never told the number: the board only hints
  that more hands would help. If everyone in the fight falls, the monsters recover.
"""
import logging
import math
import random
import time
from dataclasses import asdict, dataclass, field, fields

from . import characters as ch

# --- tuning ------------------------------------------------------------------
ROUND_SECONDS = 3600            # a round every hour, on the hour
FALL_ROUNDS = 2                 # after falling, sit out this many rounds
FLASK_BONUS = 1.75              # patching up with an eggnog flask heals this much more than a plain bandage
UNSHIELDED_BLOCK = 0.25         # guarding without a shield soaks this share of a hit
IDLE_RESET_SECONDS = 48 * 3600  # an expedition nobody's in for this long is abandoned
NEXT_EXPEDITION_SECONDS = 3 * 60
MONSTER_HP_SCALE = 0.35         # monsters' HP, for a party of one, before the party and floor scale it
OBSTACLE_SCALE = 0.4            # locks, traps and hazards, likewise
MONSTER_DAMAGE_SCALE = 0.8      # monsters' blows (0.6 until Dec 17, 2026: nobody ever fell)
MONSTER_ARMOR = 0.5             # each point of a monster's armor takes this off every hit
FLOOR_GROWTH = 0.12             # monsters' HP grows this much per region along the journey (five of them)
PARTY_EXPONENT = 0.8            # a room grows with (the party it's built for) ** this: more people always helps
STRIKES_PER = 3                 # each monster strikes once a round per this many people in the fight (4 until Dec 19)
ARMOR_MAX = 0.5                 # armor (yours or a monster's) never takes more than this share off a blow
MONSTER_ACCURACY = 80           # % a monster hits someone who can't dodge
HIT_RANGE = (20, 95)            # chance to hit never goes outside this
WEAK, RESIST = 2.0, 0.5         # damage against a weakness, and against a resistance
BLEED_CHANCE = 30               # % a slashing hit opens a bleeding wound
BURN_CHANCE = 35                # % a flame hit sets a foe burning
EFFECT_ROUNDS = {"bleed": 2, "burn": 2, "daze": 1, "blind": 2, "tangle": 1}
BLIND_AIM, TANGLE_AIM = 25, 20  # % off your chance to hit while blinded or tangled
ACT_XP = 3                      # XP for every round you act
TRAP_CHANCE = 0.3               # per open trap, per round, chance it catches someone
LOOT_CHANCE = 35                # % chance of an item per contributor when a room clears
HAT_CHANCE = 8                  # % chance of a hat (looks only) per contributor in an ordinary room
HAT_RARE = 30                   # ... in an elite or treasure room (bosses always drop one)
DISARM_FAIL = 20                # % chance a disarm attempt sets the trap off on you
CLEAR_HEAL = 0.3                # share of max HP everyone inside recovers when a room is cleared
VICTORY_COINS = 25              # per floor reached, to everyone still inside
# The world level: one more every time a run is won. Every monster is tougher for it, and
# every room pays out more, so the journey keeps a fight in it as everyone gets stronger.
WORLD_HP = 0.08                 # monsters' HP, per world level
WORLD_DAMAGE = 0.04             # monsters' damage, per world level
WORLD_LOOT = 0.10               # XP and coins, per world level
REGION_BOSS_COINS = 15          # per floor, to everyone inside, when a region's boss falls
VETERAN_GRACE = 2               # levels above a floor's level before rewards shrink
VETERAN_PENALTY = 0.2           # rewards shrink this much per level beyond the grace
VETERAN_FLOOR = 0.25            # never below this share of normal rewards
ROOKIE_DAMAGE, ROOKIE_HP = 1, 3  # per level a newcomer is below the floor's level (less one)
LEVEL_GRACE = 1                 # the fight's average level can be this far above the floor's before monsters catch up
LEVEL_HP = 0.10                 # beyond that, monsters have this much more HP per level…
LEVEL_DAMAGE = 0.05             # …and they (and traps and hazards) hit this much harder per level
LOG_KEEP = 6                    # round logs waiting to be posted, at most

# --- runs (rogue-like) ---------------------------------------------------------
LIVES = 6                       # 🕯️ the party's lives for a run: each fall costs one; none left, the run is over
HEARTH_HEAL, HEARTH_RELIGHT = 0.6, 1  # a 🔥 hearth heals this share of max HP and gives back lives
# --- monster intents and specials --------------------------------------------
SWEEP_DAMAGE = 0.6              # a 🌊 sweep hits everyone, each for up to this share of a normal blow…
SWEEP_TOTAL = 1.5               # …and all together for about this many blows' worth (big parties share it)
CHARGE_DAMAGE = 3.0             # a 💥 wound-up blow lands this many times as hard, and can't be dodged
STANCES = {
    "balanced": ("🧭", "Balanced", "Stop imminent hazards, bandage friends below 35% HP, then finish weakened foes."),
    "striker": ("🔨", "Striker", "Favor known weak spots. Smash a winding foe if your hammer is ready."),
    "guardian": ("🛡️", "Guardian", "Guard a charged blow when nobody else has it covered. Otherwise attack."),
    "medic": ("🩹", "Medic", "Bandage a friend below half health when someone else can fight."),
    "scout": ("🔎", "Scout", "Work on hazards first, then traps, then fight."),
}

SHIELD_TAKEN = 0.5              # a monster curled up 🛡️ takes this share of every hit (Impale ignores it)
MAX_MONSTERS = 4                # 📯 calls for backup stop once a room holds this many monsters
MAX_CALLS = 1                   # …and each monster calls at most this many times
BACKUP_HP = 0.5                 # a monster called in has this share of a fight monster's HP
SPECIAL_BOOST = 1.5             # Smash, Impale: damage
SPECIAL_AIM = 20                # Smash, Impale, Haymaker: added to the chance to hit
GAP_WINDUP = 3.0                # Find the Gap on something winding up
LASH_SHARE = 0.7                # Lash Them All: each monster takes this share of a hit
ELITE_HP = 1.8                  # a 💀 elite has this much more HP than its kind
FIGHT_MONSTERS = {1: (2, 3), 2: (2, 4), 3: (2, 4)}  # monsters in a ⚔️ fight, fewest and most, by floor
FIGHT_HP = 0.8                  # each monster in a fight is a bit smaller, since there are more of them
FIGHT_EXTRA = 0.7               # chance a fight also has a lock, trap or hazard (and a smaller one of two)
EXTRA_WEIGHTS = {"lock": 40, "trap": 35, "hazard": 25}
TREASURE_BUMP = 1                 # a 🎁 treasure chest: one item each, a rarity step better than a fight
TREASURE_COINS = 2                # …and double the coins a fight pays
TREASURE_AMBUSH = {1: 0.15, 2: 0.2, 3: 0.25}  # chance the chest is a setup: monsters burst out first
AMBUSH_LINES = ["The lid flies open and something inside bites back!",
                "The wrapping paper shifts. It was never wrapping paper.",
                "As the first latch clicks, things drop from the rafters!"]
ODD_GUARD = 0.7                   # a ❓ odd find usually has a monster with it, otherwise a trap or hazard
ROOM_WEIGHTS = {"fight": 45, "elite": 14, "treasure": 12, "hearth": 9, "odd": 16}
HIDDEN_CHANCE = 0.25            # rooms on the map whose kind stays ❔ until you walk in
MONSTER_TWIST_CHANCE = {1: 0.08, 2: 0.15, 3: 0.2}  # per monster in a fight, by floor
MONSTER_TWISTS = ("armored", "frenzied", "regenerating", "gilded", "giant")
TWIST_NAMES = {"armored": "Armored", "frenzied": "Frenzied", "regenerating": "Regenerating",
               "gilded": "Gilded", "giant": "Giant"}
SECOND_TWIST = 0.15             # chance a run rolls two run twists
UNIQUE_ELITE, UNIQUE_BOSS, UNIQUE_ODD = 35, 100, 6  # % chance of one unique, for one helper
ROOM_KINDS = {"fight": ("⚔️", "Fight"), "elite": ("💀", "Elite"), "treasure": ("🎁", "Treasure"),
              "hearth": ("🔥", "Hearth"), "odd": ("❓", "Odd find"), "boss": ("👑", "Boss"),
              "hidden": ("❔", "Unknown")}


def _known(cls, data):
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


def twisted_name(twist, name):
    """'Giant Feral Teddy', and 'The Giant Present That Breathes' (not 'Giant The Present…')."""
    if not twist:
        return name
    if name.startswith("The "):
        return f"The {TWIST_NAMES[twist]} {name[4:]}"
    return f"{TWIST_NAMES[twist]} {name}"


def the(problem, cap=False):
    """'the 🧸 Feral Teddy', but '🎁 The Giant Present That Breathes' (not 'the 🎁 The …')."""
    if problem.name.startswith("The "):
        return f"{problem.emoji} {problem.name}"
    return f"{'The' if cap else 'the'} {problem.emoji} {problem.name}"


def _pick_distinct(rng, weights, k):
    """k different keys, picked by weight."""
    pool, out = dict(weights), []
    while pool and len(out) < k:
        key = rng.choices(list(pool), weights=list(pool.values()))[0]
        out.append(key)
        del pool[key]
    return out


def next_round_time(now):
    """The next round: the top of the next hour."""
    return (math.floor(now / ROUND_SECONDS) + 1) * ROUND_SECONDS


@dataclass
class Problem:
    pid: int
    kind: str           # monster | lock | trap | hazard | odd
    ref: str            # content id
    name: str
    emoji: str
    size: int           # HP, or progress needed
    done: int = 0       # damage dealt or progress made
    resolved: bool = False
    failed: bool = False
    timer: int = 0      # hazards: rounds left before it goes off
    stunned: bool = False
    boss: bool = False
    contrib: dict = field(default_factory=dict)  # str(user_id) -> rounds of work
    effects: dict = field(default_factory=dict)  # monsters: bleed/burn -> rounds left
    twist: str = ""     # monsters: armored | frenzied | regenerating | gilded | giant
    optional: bool = False  # doesn't block clearing the room (ordinary chests)
    intent: dict = field(default_factory=dict)  # monsters: what it does next round {kind, target}
    calls: int = 0      # monsters: times it has called for backup


@dataclass
class Room:
    floor: int
    number: int
    template: str
    problems: list
    boss: bool = False
    cleared: bool = False
    participants: dict = field(default_factory=dict)  # str(user_id) -> rounds fought here
    sized_for: int = 1       # the party size its problems were made for
    over: float = 0.0        # how far above the floor's level the party it was made for was (see level_over)
    node: str = ""           # its place on the run's map ("" for a floor's entrance)
    kind: str = "fight"      # fight | elite | treasure | hearth | odd | boss | entrance
    ambush: bool = False     # a 🎁 treasure room whose chest turned out to be a setup
    rounds: int = 0          # rounds fought in this room ("Floor 3-2 · … · Round 3")


@dataclass
class Expedition:
    number: int
    started_at: float
    room: Room
    status: str = "active"   # active | victory | failed | abandoned
    last_activity_at: float = 0.0
    serial: int = 1          # bumps every new room
    members: list = field(default_factory=list)      # user ids in the fight, in join order
    orders: dict = field(default_factory=dict)       # str(user_id) -> move; it repeats until changed or the room's done
    once: list = field(default_factory=list)  # manual overrides for just this round
    highlights: list = field(default_factory=list)  # this round’s teamwork
    round_no: int = 0
    next_round_at: float = 0.0
    between: list = field(default_factory=list)      # what happened since the last round
    logs: list = field(default_factory=list)         # [{"title", "lines", "floor"}] rounds waiting to be posted
    ended_at: float = 0.0
    next_at: float = 0.0     # when the next expedition opens, once this one has ended
    recent_rooms: list = field(default_factory=list)
    last_seen: dict = field(default_factory=dict)    # str(user_id) -> last time they picked a move
    picked: list = field(default_factory=list)       # user ids who picked (or re-picked) a move since the last round
    known: dict = field(default_factory=dict)        # material -> {damage type: "weak" | "resist"}, found out
    # the run's map and state
    nodes: dict = field(default_factory=dict)        # node id -> {floor, layer, slot, kind, links, state, hidden}
    phase: str = "room"      # room | crossroads (an hour to vote on the way forward)
    choices: list = field(default_factory=list)      # node ids open at a crossroads
    trail: list = field(default_factory=list)        # node ids walked, in order
    candle: int = 0          # 🕯️ the party's lives left (it was a burning candle before "lives")
    candle_max: int = 0
    rounds_lit: int = 0      # rounds the run has gone on
    lives: bool = False      # candle counts lives (runs from before were a candle that burned down)
    twists: list = field(default_factory=list)       # run twist ids (twists.yaml)
    boss: str = ""           # this run's final boss
    world: dict = field(default_factory=dict)        # carried run to run: level, wins, bosses beaten, deepest
    falls: dict = field(default_factory=dict)        # name -> falls this run
    found: list = field(default_factory=list)        # uniques found this run ("name: item")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = _known(cls, data)
        room = _known(Room, data["room"])
        if "rounds" not in room:  # saved before rooms counted their own rounds
            room["rounds"] = max(room.get("participants", {}).values(), default=0)
        room["problems"] = [Problem(**_known(Problem, p)) for p in room["problems"]]
        data["room"] = Room(**room)
        if data.get("status") not in ("active", "victory", "failed", "abandoned"):
            data["status"] = "abandoned"
        return cls(**data)

    @property
    def active(self):
        return self.status == "active"


@dataclass
class Result:
    ok: bool
    message: str = ""
    needs_character: bool = False


class MemoryStore:
    """In-memory storage, for tests. The bot uses a SQLite store with the same methods."""

    def __init__(self):
        self.players = {}
        self.expedition = None
        self.history = []  # every round played, for looking back at how games go

    def get_player(self, user_id):
        data = self.players.get(user_id)
        return ch.Player.from_dict(data) if data else None

    def save_player(self, player):
        self.players[player.user_id] = player.to_dict()

    def load_expedition(self):
        return self.expedition

    def save_expedition(self, data):
        self.expedition = data

    def record_round(self, entry):
        self.history.append(entry)


ORDER_VERBS = {"attack": "monster", "pick": "lock", "disarm": "trap", "wrangle": "hazard", "investigate": "odd"}
SKILL_STAT = {"lock": "wits", "trap": "agility", "hazard": "might"}
EFFECT_ICONS = {"bleed": "🩸", "burn": "🔥", "daze": "😵", "blind": "🎨", "tangle": "🌀"}
EFFECT_WORDS = {"bleed": "bleeding", "burn": "burning", "daze": "dazed", "blind": "blinded", "tangle": "tangled"}
ORDER_WORDS = {"monster": ("attack", "⚔️", "Attack"), "lock": ("pick", "🔓", "Pick the lock on"),
               "trap": ("disarm", "✂️", "Disarm"), "hazard": ("wrangle", "🤲", "Wrangle"),
               "odd": ("investigate", "❓", "Investigate the")}


class Dungeon:
    def __init__(self, content, store, rng=None):
        self.content = content
        self.store = store
        self.rng = rng or random.Random()
        data = store.load_expedition()
        self.exp = Expedition.from_dict(data) if data else None
        self.notices = []   # big moments for their own channel message
        self.dirty = True   # the room message needs re-rendering
        self._party = None  # during a round: user id -> Player, so everyone's changes stick
        self._lines = None  # during a round: the round's log
        self._fresh = set()  # during a round: (user id, effect) put on someone this round
        self._dealt = {}    # during a round: (user id, problem id) -> damage or progress, for the scene
        self._actions = {}  # actual player moves, including automatic ones
        self._moves = {}    # during a round: monster id -> what it did (attacking, winding, ...)
        self._fell = set()  # during a round: user ids who fell in it

    # --- helpers -------------------------------------------------------------
    def _save(self):
        self.store.save_expedition(self.exp.to_dict() if self.exp else None)
        self.dirty = True

    def _log(self, line):
        (self._lines if self._lines is not None else self.exp.between).append(line)

    def player(self, user_id):
        if self._party is not None and user_id in self._party:
            return self._party[user_id]
        return self.store.get_player(user_id)

    def _save_player(self, player):
        """Save now, unless they're in the round's party (saved when the round ends)."""
        if self._party is None or player.user_id not in self._party:
            self.store.save_player(player)

    def _clamp(self, player):
        """HP never above the max (which can drop: gear off, rookie's luck fading with a level)."""
        cap = self.stats(player)["max_hp"]
        if player.hp > cap:
            player.hp = cap

    def members(self):
        return [p for p in (self.player(uid) for uid in self.exp.members) if p]

    def auras(self, preview=None):
        """Bonuses from the aura gear of everyone in the party. The strongest of each applies."""
        best = {}
        for p in self.members():
            if preview is not None and p.user_id == preview.user_id:
                p = preview
            for item in p.items:
                if item.equipped:
                    for k, v in ch.item_auras(self.content, item).items():
                        best[k] = max(best.get(k, 0), v)
        return best

    def floor_level(self):
        return self.content.floors[self.exp.room.floor].level

    def inside(self, user_id):
        return self.exp is not None and self.exp.active and user_id in self.exp.members

    def stats(self, player, now=None):
        """Stats with party auras and rookie's luck while inside the dungeon."""
        if not self.inside(player.user_id):
            return ch.stats(self.content, player)
        mods = self.auras(preview=player)
        gap = self.rookie_gap(player)
        if gap:
            mods["damage"] = mods.get("damage", 0) + ROOKIE_DAMAGE * gap
            mods["hp"] = mods.get("hp", 0) + ROOKIE_HP * gap
        return ch.stats(self.content, player, mods)

    def rookie_gap(self, player):
        if not self.inside(player.user_id):
            return 0
        return max(0, self.floor_level() - 1 - player.level)

    def level_over(self):
        """How many levels the people in the fight are, on average, above this floor's level,
        beyond a level of grace. Monsters toughen to match, so a strong party still has a fight."""
        levels = [p.level for p in self.members()]
        if not levels:
            return 0.0
        return max(0.0, round(sum(levels) / len(levels) - self.floor_level() - LEVEL_GRACE, 1))

    def level_push(self):
        """Monsters' damage, for a party this far above the floor, and the world level."""
        return (1 + LEVEL_DAMAGE * self.level_over()) * (1 + WORLD_DAMAGE * self.world_level())

    def world_level(self):
        """One more for every run ever won."""
        return int(self.exp.world.get("level", 0)) if self.exp else 0

    def world_loot(self):
        return 1 + WORLD_LOOT * self.world_level()

    def floor_boss(self, floor):
        """The boss at the end of a floor: the region's own, or this run's final boss."""
        f = self.content.floors[floor]
        if floor == self.content.last_floor and self.exp.boss:
            return self.exp.boss
        return f.bosses[0] if f.bosses else ""

    def zone_name(self, floor=None):
        floor = floor or self.exp.room.floor
        return self.content.zones[self.content.floors[floor].zone]["name"]

    def reward_factor(self, player, xp=False):
        """Veterans on floors far below their level earn less. Coins and loot don't count the
        levels the monsters have already toughened to match (level_over): that's a fair fight
        again. XP does, or levels would run away (until Dec 19, 2026 both counted them)."""
        over = player.level - self.floor_level() - VETERAN_GRACE - (0 if xp else self.level_over())
        return 1.0 if over <= 0 else max(VETERAN_FLOOR, 1 - VETERAN_PENALTY * over)

    def veteran_note(self, player):
        if self.reward_factor(player) < 1:
            return " (veteran: reduced rewards)"
        return " (veteran: less XP)" if self.reward_factor(player, xp=True) < 1 else ""

    def need(self, problem):
        return max(1, problem.size)

    def open_problems(self, kind=None):
        return [p for p in self.exp.room.problems
                if not p.resolved and (kind is None or p.kind == kind)]

    def open_problems_required(self):
        """Open problems that block clearing the room (locks are optional)."""
        return [p for p in self.open_problems() if not p.optional]

    def problem(self, pid):
        return next((p for p in self.exp.room.problems if p.pid == pid), None)

    def room_def(self):
        return self.content.rooms[self.exp.room.template]

    def total_rooms(self, floor):
        return self.floor_steps(floor)

    def _floor_scale(self, base, per_floor):
        return base * (1 + per_floor * (self.exp.room.floor - 1))

    def party_needed(self, floor=None):
        return self.content.floors[floor or self.exp.room.floor].party

    def _party_size(self, floor):
        """The party a room is built for: never fewer than the floor needs."""
        return max(self.party_needed(floor), len(self.exp.members))

    def material(self, problem):
        mdef = self.content.monsters.get(problem.ref) if problem.kind == "monster" else None
        if mdef and problem.twist == "gilded" and "gold" in self.content.materials:
            return self.content.materials["gold"]
        return self.content.materials.get(mdef.material) if mdef and mdef.material else None

    def verdict(self, problem, dtype):
        """"weak", "resist" or None: how a monster takes this kind of damage."""
        mat = self.material(problem)
        if mat is None:
            return None
        return "weak" if mat.weak == dtype else "resist" if mat.resist == dtype else None

    def known_verdict(self, problem, dtype):
        """Like verdict(), but only once somebody has found it out."""
        mat = self.material(problem)
        return self.exp.known.get(mat.id, {}).get(dtype) if mat else None

    def resisted_by(self, player):
        """Open monsters known to resist this player's weapon, and whether their bag holds
        a weapon of another damage type to swap to."""
        dtype = self.stats(player)["dtype"]
        foes = [m for m in self.open_problems("monster") if self.known_verdict(m, dtype) == "resist"]
        if not foes:
            return [], False
        spare = False
        for item in player.bag():
            base = self.content.items[item.base]
            if base.slot == "weapon" and (base.dtype or ch.FAMILY_TYPE.get(base.family)) != dtype:
                spare = True
        return foes, spare

    def hit_chance(self, player, s, problem):
        mdef = self.content.monsters[problem.ref]
        aim = s["accuracy"] - mdef.evasion
        if player.effects.get("blind"):
            aim -= BLIND_AIM
        if player.effects.get("tangle"):
            aim -= TANGLE_AIM
        dark = self.twist("aim", 0)
        if dark < 0 and self.twist("lantern_aim") and s["offhand"] == "lantern":
            dark = 0  # a lantern lights the way through a power cut
        aim += dark
        return max(HIT_RANGE[0], min(HIT_RANGE[1], aim))

    def _tally(self, player, key, amount):
        player.tally[key] = player.tally.get(key, 0) + amount
        player.career[key] = player.career.get(key, 0) + amount

    def recovering(self, player, now):
        """When a player who fell can go back in (0 if they can now)."""
        return player.recover_until if player.recover_until > now else 0

    # --- expeditions and rooms ---------------------------------------------
    def twist(self, key, default=None):
        """This run's twists, combined: multipliers multiply, bonuses add."""
        vals = [self.content.twists[t][key] for t in (self.exp.twists if self.exp else [])
                if key in self.content.twists.get(t, {})]
        if not vals:
            return default
        if key in ("aim", "candle", "relight"):
            return sum(vals)
        if key == "hearth":
            return max(vals)
        if key == "lantern_aim":
            return any(vals)
        if key == "rooms":
            merged = {}
            for v in vals:
                for k, x in v.items():
                    merged[k] = merged.get(k, 1) * x
            return merged
        out = 1.0
        for v in vals:
            out *= v
        return out

    # --- runs: the map --------------------------------------------------------
    def start_expedition(self, now):
        """A new run: a new map, a new candle, a twist or two, and a boss waiting at the bottom."""
        number = (self.exp.number + 1) if self.exp else 1
        serial = (self.exp.serial + 1) if self.exp else number * 1000
        known = dict(self.exp.known) if self.exp else {}  # what's been learned stays learned
        recent = list(self.exp.recent_rooms) if self.exp else []
        world = dict(self.exp.world) if self.exp else {}
        self.exp = Expedition(number=number, started_at=now, room=None, last_activity_at=now,
                              next_round_at=next_round_time(now), known=known, recent_rooms=recent, world=world)
        exp = self.exp
        rng = self.rng
        ids = list(self.content.twists)
        exp.twists = rng.sample(ids, 2 if rng.random() < SECOND_TWIST and len(ids) > 1 else 1) if ids else []
        last = self.content.floors[self.content.last_floor]
        exp.boss = rng.choice(last.bosses) if last.bosses else ""
        exp.candle = exp.candle_max = max(3, LIVES + self.twist("candle", 0))
        exp.lives = True
        exp.nodes = self._gen_map()
        exp.serial = max(serial, number * 1000)
        exp.between = [f"🕯️ Run #{number} begins with **{exp.candle}** lives. The workshop door creaks open…"]
        if self.world_level():
            exp.between.append(f"🌍 **World level {self.world_level()}:** the monsters are tougher, and the loot richer.")
        for tid in exp.twists:
            tw = self.content.twists[tid]
            exp.between.append(f"{tw['emoji']} **{tw['name']}:** {tw['text']}")
        self._start_floor(1)
        self._save()
        return exp

    def _gen_map(self):
        """Each floor: a few steps deep, each step offering 1-3 rooms, each room leading to one
        or two in the next step, with no paths crossing. The last floor ends in the boss."""
        rng = self.rng
        weights = dict(ROOM_WEIGHTS)
        for kind, x in (self.twist("rooms") or {}).items():
            weights[kind] = weights.get(kind, 0) * x
        nodes = {}
        for floor, f in sorted(self.content.floors.items()):
            prev = None
            for layer in range(f.rooms):
                last = layer == f.rooms - 1
                n = 2 if layer == 0 else rng.choice((1, 2)) if last and not f.bosses else rng.choice((2, 2, 3))
                ids = [f"{floor}-{layer}-{s}" for s in range(n)]
                kinds = []
                for _ in ids:
                    allowed = {k: w for k, w in weights.items()
                               if not (layer == 0 and k == "hearth") and not (floor == 1 and layer == 0 and k == "elite")}
                    kinds.append(rng.choices(list(allowed), weights=list(allowed.values()))[0])
                if len(kinds) > 1 and len(set(kinds)) == 1:  # a fork should be a real choice
                    kinds[-1] = rng.choice([k for k in allowed if k != kinds[0]])
                for s, (nid, kind) in enumerate(zip(ids, kinds)):
                    nodes[nid] = {"floor": floor, "layer": layer, "slot": s, "of": n, "kind": kind, "links": [],
                                  "state": "new", "hidden": layer > 0 and rng.random() < HIDDEN_CHANCE}
                if prev:
                    self._link(nodes, prev, ids)
                prev = ids
            if f.bosses:
                bid = f"{floor}-{f.rooms}-0"
                nodes[bid] = {"floor": floor, "layer": f.rooms, "slot": 0, "of": 1, "kind": "boss", "links": [],
                              "state": "new", "hidden": False}
                for nid in prev:
                    nodes[nid]["links"] = [bid]
        return nodes

    def _link(self, nodes, a, b):
        """Paths from one step to the next: every room gets a way on, every room a way in."""
        m, n = len(a), len(b)
        edges = set()

        def crosses(i, j):
            return any((i < i2 and j > j2) or (i > i2 and j < j2) for i2, j2 in edges)

        centers = [i * (n - 1) / (m - 1) if m > 1 else (n - 1) / 2 for i in range(m)]
        for i, center in enumerate(centers):
            edges.add((i, math.floor(center + 0.5)))
        for i, center in enumerate(centers):
            base = math.floor(center + 0.5)
            extra = base + (1 if center > base or (center == base and self.rng.random() < 0.5) else -1)
            if 0 <= extra < n and self.rng.random() < 0.5 and not crosses(i, extra):
                edges.add((i, extra))
        for j in range(n):
            if not any(e[1] == j for e in edges):
                for i in sorted(range(m), key=lambda i: abs((i * (n - 1) / (m - 1) if m > 1 else 0) - j)):
                    if not crosses(i, j):
                        edges.add((i, j))
                        break
                else:
                    edges.add((min(range(m), key=lambda i: abs(i - j)), j))
        for i, j in sorted(edges):
            nodes[a[i]]["links"].append(b[j])

    def floor_steps(self, floor):
        f = self.content.floors[floor]
        return f.rooms + (1 if f.bosses else 0)

    def _start_floor(self, floor):
        """A floor's entrance: an empty landing, then the first fork."""
        zone = self.content.zones[self.content.floors[floor].zone]
        self.exp.world["deepest"] = max(int(self.exp.world.get("deepest", 0)), floor)
        self.exp.room = Room(floor=floor, number=0, template=self.rng.choice(zone["rooms"]), problems=[],
                             cleared=True, kind="entrance", sized_for=self.party_needed(floor))
        self._offer(sorted(nid for nid, node in self.exp.nodes.items()
                           if node["floor"] == floor and node["layer"] == 0))

    def node_kind(self, nid, shown=True):
        """A room's kind, or "hidden" if it's still a ❔ (shown=True: as players see it)."""
        node = self.exp.nodes[nid]
        return "hidden" if shown and node["hidden"] and node["state"] == "new" else node["kind"]

    def door_name(self, nid):
        """'the upper path (💀 Elite)': how a fork's choice is named, by where it sits on the map."""
        node = self.exp.nodes[nid]
        options = sorted(self.exp.choices, key=lambda c: self.exp.nodes[c]["slot"])
        k = options.index(nid) if nid in options else 0
        where = ("upper", "lower") if len(options) == 2 else ("upper", "middle", "lower")
        place = where[min(k, len(where) - 1)] if len(options) > 1 else "only"
        emoji, label = ROOM_KINDS[self.node_kind(nid)]
        return f"the {place} path ({emoji} {label})" if node else "a path"

    def place(self, room=None):
        """'Floor 3-2': the floor, and how many rooms in (0 is the floor's entrance)."""
        room = room or self.exp.room
        return f"Floor {room.floor}-{room.number}" if room.number else f"Floor {room.floor}"

    def at_fork(self):
        """True while the party is choosing a way on (a crossroads, or a floor's entrance)."""
        exp = self.exp
        return exp.active and (exp.phase == "crossroads" or exp.room.kind == "entrance")

    def next_round_label(self):
        """'Round 4' of the fight in this room, or 'The vote' at a fork."""
        return "The vote" if self.at_fork() else f"Round {self.exp.room.rounds + 1}"

    def _offer(self, choices):
        """The way on: straight in if there's one, else an hour at the crossroads to vote."""
        exp = self.exp
        if len(choices) == 1:
            exp.phase, exp.choices = "room", []
            self._enter(choices[0])
            return
        exp.phase, exp.choices = "crossroads", list(choices)
        exp.serial += 1
        ways = " or ".join(self.door_name(c) for c in sorted(choices, key=lambda c: exp.nodes[c]["slot"]))
        self._log(f"🚪 **The way forks:** {ways}. Vote with your move; the doors open on the hour.")

    def votes(self):
        """node id -> [names] voting for it, at a crossroads."""
        out = {c: [] for c in self.exp.choices}
        for key, order in self.exp.orders.items():
            verb, _, arg = order.partition(":")
            p = self.player(int(key))
            if verb == "go" and arg in out and p:
                out[arg].append(p.name)
        return out

    def _enter(self, nid):
        """Walk into a room on the map."""
        exp = self.exp
        node = exp.nodes[nid]
        was_hidden = node["hidden"]
        node["state"] = "here"
        for other in exp.nodes.values():  # the rooms not taken at this step are passed by
            if other["floor"] == node["floor"] and other["layer"] == node["layer"] and other["state"] == "new":
                other["state"] = "passed"
        exp.trail.append(nid)
        exp.phase, exp.choices = "room", []
        exp.room = self._new_room(node["floor"], node["layer"] + 1, kind=node["kind"], node=nid)
        exp.serial += 1
        rdef = self.room_def()
        emoji, label = ROOM_KINDS[node["kind"]]
        reveal = " The ❔ turns out to be" if was_hidden else ""
        self._log(f"➡️{reveal} {emoji} **{label}: {rdef.name}.** *{rdef.flavor}*")
        if node["kind"] == "boss":
            boss = self.content.monsters[self.floor_boss(node["floor"])]
            region = self.zone_name(node["floor"])
            final = node["floor"] == self.content.last_floor
            self._log(f"🥁 {boss.emoji} **{boss.name}** guards the end of {region}."
                      + (" This is the end of the journey." if final else ""))
            first = "" if boss.id in exp.world.get("bosses", []) else " Nobody has ever beaten it."
            self.notices.append(f"🥁 Run #{exp.number} has reached the end of {region}: {boss.emoji} "
                                f"**{boss.name}** waits.{first}")
        elif node["kind"] == "hearth":
            self._hearth()
            return
        elif node["kind"] == "treasure":
            self._treasure()
            return
        self._reveal_with_wick()
        self._plan_all()

    def _hearth(self):
        """🔥 A warm hearth: everyone inside heals and the candle is relit a little. No fight."""
        exp = self.exp
        share = self.twist("hearth", HEARTH_HEAL)
        relight = HEARTH_RELIGHT + self.twist("relight", 0)
        before = exp.candle
        exp.candle = min(exp.candle_max, exp.candle + relight)
        for p in self.members():
            cap = self.stats(p)["max_hp"]
            p.hp = min(cap, p.hp + round(cap * share))
            p.effects = {}
            self._save_player(p)
        lit = exp.candle - before
        for p in self.members():
            p.stamina = ch.STAMINA_MAX
        self._log("🔥 The party warms up by the hearth, patches each other up and gets its wind back ⚡"
                  + (f", and finds **{lit}** more li{'ves' if lit != 1 else 'fe'}" if lit else "") + ".")
        self.exp.room.cleared = True
        self._advance(None)

    def _treasure(self):
        """🎁 A treasure room: no fight, no lockpicking. Everyone inside gets something, and on we go."""
        exp = self.exp
        floor = exp.room.floor
        if self.rng.random() < TREASURE_AMBUSH.get(floor, 0.2):
            # a surprise: it's a fight first, and the chest pays out (double coins, sure loot) once it's won
            ambush = self._new_room(floor, exp.room.number, kind="fight", node=exp.room.node)
            ambush.kind, ambush.template, ambush.ambush = "treasure", exp.room.template, True
            exp.room = ambush
            self._log(f"💥 **Ambush!** {self.rng.choice(AMBUSH_LINES)} Win the fight and the chest is yours.")
            self._reveal_with_wick()
            self._plan_all()
            return
        lines = []
        for p in self.members():
            s = self.stats(p)
            coins = round(self.rng.randint(3, 8) * floor * TREASURE_COINS * (1 + s["coins"] / 100)
                          * self.twist("coins", 1.0))
            p.run_coins += coins
            got = f"+{coins} coins"
            item = self._reward_item(p, ch.roll_item(self.content, floor, self.rng, bump=TREASURE_BUMP,
                                                     consumables=False), source=None)
            if item:
                got += f", {ch.item_label(self.content, item)}"
            got += self.veteran_note(p)
            lines.append(f"**{p.name}** {got}")
            ch.add_news(p, f"🎁 You opened a chest in {self.room_def().name}: {got}.")
            self._save_player(p)
        if lines:
            self._log("🎁 **The chests spring open!** " + " · ".join(lines))
        else:
            self._log("🎁 The chests sit open, but nobody's inside to fill their pockets. Elves cart it all off.")
        exp.room.cleared = True
        self._advance(None)

    def _reveal_with_wick(self):
        """The Lamplighter's Wick: whoever carries it sees what the room's monsters are weak to."""
        carrier = next((p for p in self.members() if ch.has_power(self.content, p, "reveal")), None)
        if carrier is None:
            return
        shown = []
        for m in self.open_problems("monster"):
            mat = self.material(m)
            if mat and self.exp.known.get(mat.id) != {mat.weak: "weak", mat.resist: "resist"}:
                self.exp.known[mat.id] = {mat.weak: "weak", mat.resist: "resist"}
                shown.append(mat.name)
        if shown:
            self._log(f"🕯️ **{carrier.name}**'s Lamplighter's Wick shows the weak spots of "
                      f"{', '.join(sorted(set(shown)))}.")

    def _new_room(self, floor, number, kind="fight", node="", boss=None):
        """A room of the given kind: ⚔️ fight, 💀 elite, 🎁 treasure, ❓ odd find, 👑 boss,
        🔥 hearth (empty). `boss` is the old flag, kept for tests: boss=True means kind "boss"."""
        if boss:
            kind = "boss"
        f = self.content.floors[floor]
        zone = self.content.zones[f.zone]
        rng = self.rng
        if kind == "boss":
            template = f.boss_room
        else:
            fresh = [r for r in zone["rooms"] if r not in self.exp.recent_rooms[-3:]]
            template = rng.choice(fresh or zone["rooms"])
            self.exp.recent_rooms = (self.exp.recent_rooms + [template])[-6:]
        problems = []
        party = self._party_size(floor)
        crowd = party ** PARTY_EXPONENT
        levels = [p.level for p in self.members()]
        over = max(0.0, round(sum(levels) / len(levels) - f.level - LEVEL_GRACE, 1)) if levels else 0.0
        hp_scale = (MONSTER_HP_SCALE * (1 + FLOOR_GROWTH * (floor - 1)) * crowd * self.twist("monster_hp", 1.0)
                    * (1 + LEVEL_HP * over) * (1 + WORLD_HP * self.world_level()))

        def add_monster(mdef, twist="", hp=1.0):
            size = mdef.hp * hp_scale * hp * (1.5 if twist == "giant" else 1)
            name = twisted_name(twist, mdef.name)
            problems.append(Problem(
                pid=len(problems) + 1, kind="monster", ref=mdef.id, name=name, emoji=mdef.emoji,
                size=max(1, round(size)), boss=mdef.boss, twist=twist))

        def add_obstacle(okind, optional=None):
            pool = [o for o in self.content.obstacles.values() if o.kind == okind and floor in o.floors]
            if pool:
                o = rng.choices(pool, weights=[x.weight for x in pool])[0]
                size = 1 if okind == "odd" else max(1, round(o.progress * OBSTACLE_SCALE * (1 + 0.2 * (floor - 1)) * crowd))
                problems.append(Problem(
                    pid=len(problems) + 1, kind=okind, ref=o.id, name=o.name, emoji=o.emoji, size=size,
                    timer=o.timer, optional=(okind == "lock") if optional is None else optional))

        pool = [m for m in self.content.monsters.values()
                if floor in m.floors and not m.boss and not m.elite and m.weight]
        pick = lambda: rng.choices(pool, weights=[m.weight for m in pool])[0]  # noqa: E731

        def maybe_twist():
            return rng.choice(MONSTER_TWISTS) if rng.random() < MONSTER_TWIST_CHANCE.get(floor, 0.2) else ""

        if kind == "boss":
            add_monster(self.content.monsters[self.floor_boss(floor)])
            add_monster(pick())
            add_monster(pick())
        elif kind == "elite":
            elites = [m for m in self.content.monsters.values() if m.elite and floor in m.floors]
            mdef = rng.choice(elites) if elites and rng.random() < 0.5 else pick()
            add_monster(mdef, twist=rng.choice(MONSTER_TWISTS), hp=ELITE_HP)
        elif kind == "odd":
            # never just the odd thing on its own: something else is in there with it
            add_obstacle("odd", optional=False)
            if rng.random() < ODD_GUARD:
                add_monster(pick(), twist=maybe_twist())
            else:
                add_obstacle(rng.choice(["trap", "hazard"]))
        elif kind == "fight":
            # always a real fight: at least two monsters, and usually something else going on
            low, high = FIGHT_MONSTERS.get(floor, FIGHT_MONSTERS[max(FIGHT_MONSTERS)])
            count = low + sum(rng.random() < 0.45 for _ in range(high - low))
            for _ in range(count):
                add_monster(pick(), twist=maybe_twist(), hp=FIGHT_HP)
            extras = (rng.random() < FIGHT_EXTRA) + (rng.random() < FIGHT_EXTRA * 0.25)
            for okind in _pick_distinct(rng, EXTRA_WEIGHTS, extras):
                add_obstacle(okind)
        return Room(floor=floor, number=number, template=template, problems=problems, boss=kind == "boss",
                    sized_for=party, node=node, kind=kind, over=over)

    def _resize_room(self):
        """More people joined than the room was built for: what's left of it grows to match
        (only what's left: the damage already done stays done)."""
        room = self.exp.room
        party = self._party_size(room.floor)
        grow = 1.0
        if party > room.sized_for:
            grow *= (party / room.sized_for) ** PARTY_EXPONENT
            room.sized_for = party
        over = self.level_over()
        if over > room.over:  # someone strong joined: the monsters size them up
            grow *= (1 + LEVEL_HP * over) / (1 + LEVEL_HP * room.over)
            if room.over == 0 and any(not p.resolved for p in room.problems if p.kind == "monster"):
                self._log("📈 The monsters size up the party and **toughen up to match** your levels.")
            room.over = over
        if grow > 1:
            for p in room.problems:
                if not p.resolved:
                    p.size = max(1, p.done + round((p.size - p.done) * grow))

    # --- moves -----------------------------------------------------------------
    def order_choices(self, player=None):
        """[(move, emoji, label)]: the room's problems, and guarding."""
        if not self.exp or not self.exp.active:
            return []
        out = []
        if self.exp.phase == "crossroads":
            for nid in sorted(self.exp.choices, key=lambda c: self.exp.nodes[c]["slot"]):
                emoji, _ = ROOM_KINDS[self.node_kind(nid)]
                out.append((f"go:{nid}", emoji, "Take " + self.door_name(nid)))
            return out
        dtype = self.stats(player)["dtype"] if player is not None else None
        for p in self.open_problems():
            verb, emoji, label = ORDER_WORDS[p.kind]
            label = f"{label} {p.name}"
            if p.kind == "monster":
                seen = self.known_verdict(p, dtype) if dtype else None
                if seen:
                    icon = ch.DAMAGE_TYPES[dtype][0]
                    label += f" ({icon} weak: 2×)" if seen == "weak" else f" ({icon} resists: ½)"
            elif p.kind in SKILL_STAT:
                label += f" ({SKILL_STAT[p.kind].title()})"
            out.append((f"{verb}:{p.pid}", emoji, label))
        if self.open_problems("monster"):
            shield = player is not None and self.stats(player)["offhand"] == "shield"
            out.append(("guard", "🛡️", "Guard the party" + (" (shield)" if shield else "")))
        return out

    def special_choices(self, player):
        """(special, [(move, emoji, label)], ready): this player's ⚡ special and what it can be
        aimed at; ready when they have the stamina for it. None outside a fight."""
        monsters = self.open_problems("monster") if self.exp and self.exp.active else []
        if not monsters:
            return None
        sp = self.special(player)
        if not sp["target"]:
            options = [("special", sp["emoji"], f"{sp['name']} ({sp['cost']}⚡)")]
        else:
            options = []
            for m in monsters:
                kind = m.intent.get("kind")
                hint = ""
                if sp["id"] == "gap" and kind in ("windup", "charged"):
                    hint = " · winding up: ×3!"
                elif sp["id"] == "smash" and kind in ("windup", "charged"):
                    hint = " · breaks its wind-up"
                elif sp["id"] == "impale" and kind == "shield":
                    hint = " · straight through its guard"
                options.append((f"special:{m.pid}", m.emoji, f"{sp['name']} {m.name}{hint}"))
        return sp, options, player.stamina >= sp["cost"]

    def help_choices(self, player):
        """[(move, emoji, label)]: bandage anyone hurt in the party, or hand them a healing drink."""
        if not self.exp or not self.exp.active:
            return []
        out = []
        drink = self._drink(player)
        party = sorted(self.members(), key=lambda p: p.hp / self.stats(p)["max_hp"])
        if player.user_id not in self.exp.members:
            party = [player] + party  # joining by bandaging yourself is allowed
        for p in party:
            cap = self.stats(p)["max_hp"]
            if p.hp < cap:
                who = "yourself" if p.user_id == player.user_id else p.name
                out.append((f"heal:{p.user_id}", "🩹", f"Bandage {who} ({max(0, p.hp)}/{cap} HP)"))
                if drink and p.user_id != player.user_id:
                    out.append((f"give:{p.user_id}", "🥛",
                                f"Give your {self.content.items[drink.base].name} to {p.name}"))
        return out

    def _drink(self, player):
        return next((i for i in player.bag() if self.content.items[i.base].effect == "heal"), None)

    def order_of(self, user_id):
        """The move someone picked for the next round, or None."""
        return self.exp.orders.get(str(user_id)) if self.exp else None

    def order_label(self, order, player=None):
        if not order:
            return "💤 no move yet"
        verb, _, arg = order.partition(":")
        if verb == "guard":
            return "🛡️ guarding the party"
        if verb == "go":
            ok = self.exp and arg in self.exp.choices
            return f"🚪 voting for {self.door_name(arg)}" if ok else "🚪 voting"
        if verb in ("heal", "give"):
            patient = self.player(int(arg)) if arg.isdigit() else None
            name = patient.name if patient else "someone"
            return f"🩹 bandaging {name}" if verb == "heal" else f"🥛 giving {name} a drink"
        target = self.problem(int(arg)) if arg.isdigit() and self.exp else None
        if verb == "special":
            sp = self.special(player) if player is not None else {"emoji": "⚡", "name": "a special move"}
            on = f" on {target.emoji} {target.name}" if target is not None and not target.resolved else ""
            return f"{sp['emoji']} {sp['name']}{on}"
        if verb not in ORDER_VERBS or target is None or target.resolved:
            return "🎯 fighting wherever needed"
        return {"attack": "⚔️ attacking", "pick": "🔓 picking the lock on", "disarm": "✂️ disarming",
                "wrangle": "🤲 wrangling", "investigate": "❓ investigating"}[verb] + f" {target.emoji} {target.name}"

    def _check_order(self, player, order):
        verb, _, arg = order.partition(":")
        if verb == "go":
            return None if self.exp.phase == "crossroads" and arg in self.exp.choices else \
                "That way isn't open."
        if self.exp.phase == "crossroads" and verb not in ("heal", "give"):
            return "The party is at a fork: vote for a path (or bandage someone)."
        if verb in ORDER_VERBS:
            target = self.problem(int(arg)) if arg.isdigit() else None
            if target is None or target.resolved or target.kind != ORDER_VERBS[verb]:
                return "That's already been dealt with."
            return None
        if verb == "guard":
            return None if self.open_problems("monster") else "There's nothing left to guard against."
        if verb == "special":
            sp = self.special(player)
            if not self.open_problems("monster"):
                return "There's nothing left to fight."
            if player.stamina < sp["cost"] and self.inside(player.user_id):
                return f"Not enough ⚡: {sp['name']} needs {sp['cost']}, and you have {player.stamina}."
            if not self.inside(player.user_id) and sp["cost"] > 1:
                return f"{sp['name']} needs {sp['cost']}⚡, and you start a fight with 1. Join with another move first."
            if sp["target"]:
                target = self.problem(int(arg)) if arg.isdigit() else None
                if target is None or target.resolved or target.kind != "monster":
                    return "That's already been dealt with."
            return None
        if verb in ("heal", "give"):
            uid = int(arg) if arg.isdigit() else None
            if uid != player.user_id and uid not in self.exp.members:
                return "They're not in the fight."
            if verb == "give" and not self._drink(player):
                return "You've nothing to give them."
            return None
        return "Unknown move."

    def choose_stance(self, uid, stance):
        p = self.player(uid)
        if not p or stance not in STANCES:
            return Result(False, "Choose an available strategy.")
        p.stance = stance
        self.store.save_player(p)
        if self.exp and self.exp.active and self.exp.phase == "room":
            self.exp.orders.pop(str(uid), None)
            if uid in self.exp.once:
                self.exp.once.remove(uid)
            self._save()
        return Result(True, f"{STANCES[stance][1]} is your standing strategy. {STANCES[stance][2]}")

    def thank(self, uid, other):
        p, friend = self.player(uid), self.player(other)
        if not p or not friend or not p.helpers.pop(str(other), None):
            return Result(False, "That thank-you has already been sent.")
        ch.add_news(friend, f"💌 **{p.name}** left a mug of cocoa by your pack. “Thanks for having my back!”")
        self.store.save_player(friend)
        self.store.save_player(p)
        return Result(True, f"☕ A thank-you is waiting for **{friend.name}**. No inventory used.")

    def _teamwork(self, helper, patient, action, icon):
        patient.helpers.pop(str(helper.user_id), None)
        patient.helpers = dict([*patient.helpers.items(), (str(helper.user_id), helper.name)][-5:])
        line = f"{icon} **{helper.name}** {action} **{patient.name}**."
        self.exp.highlights = (self.exp.highlights + [line])[-5:]
        ch.add_news(helper, f"{icon} You {action} **{patient.name}**.")
        ch.add_news(patient, f"{icon} **{helper.name}** {action} you.")

    def set_order(self, user_id, name, order, now, *, once=False):
        """Pick your move for the next round, joining the fight if you're not in it yet."""
        exp = self.exp
        if not exp or not exp.active:
            return Result(False, "The workshop is resealing. The next expedition opens shortly.")
        player = self.player(user_id)
        if player is None:
            return Result(False, "Pick a starting weapon first.", needs_character=True)
        player.name = name
        problem = self._check_order(player, order)
        if problem:
            return Result(False, problem)
        joined = user_id not in exp.members
        if joined:
            result = self._join(player, now)
            if not result.ok:
                return result
        exp.orders[str(user_id)] = order
        if user_id in exp.once:
            exp.once.remove(user_id)
        if once:
            exp.once.append(user_id)
        exp.last_seen[str(user_id)] = now
        if user_id not in exp.picked:
            exp.picked.append(user_id)
        exp.last_activity_at = now
        self.store.save_player(player)
        self._save()
        lead = (f"🚪 You're in, until floor {exp.room.floor} is done. " if joined else "")
        return Result(True, f"{lead}Your move for {self.next_round_label().lower()}: "
                            f"**{self.order_label(order, player)}**.")

    def _join(self, player, now):
        until = self.recovering(player, now)
        if until:
            return Result(False, f"🛏️ You're still in the infirmary. You can go back in <t:{int(until)}:R>.")
        self.exp.members.append(player.user_id)
        player.in_expedition = True
        player.effects = {}
        player.hp = self.stats(player)["max_hp"]
        player.stamina = 1
        self._resize_room()
        self._log(f"🚪 **{player.name}** joins the expedition.")
        return Result(True)

    def take_news(self, player):
        """What happened to you since you last looked (and clear it). Save the player after."""
        t = player.tally
        lines = []
        if t.get("rounds"):
            lines.append(f"⚔️ You fought **{t['rounds']}** round{'s' if t['rounds'] != 1 else ''}: "
                         f"dealt **{t.get('dealt', 0)}**, took **{t.get('taken', 0)}** · +{t.get('xp', 0)} XP.")
        lines += player.news
        if lines:
            player.journal = lines[:1] + lines[1:][-9:]
        player.tally, player.news = {}, []
        return lines

    # --- the round -----------------------------------------------------------
    def tick(self, now):
        """Runs the round when it's due, opens the next expedition after an ending,
        and abandons a forgotten one. Returns True when something happened."""
        exp = self.exp
        if exp is None:
            self.start_expedition(now)
            return True
        if exp.active and not exp.nodes:  # from before runs had maps: send everyone home, start a run
            self._end("abandoned", now)
            exp.between = []
            self.start_expedition(now)
            self.exp.between.insert(0, "🗺️ The workshop has been redrawn. Every run now follows a map.")
            self._save()
            return True
        changed = self._to_lives()
        for m in self.open_problems("monster") if exp.active else []:
            right = twisted_name(m.twist, self.content.monsters[m.ref].name)
            if m.twist and m.name != right and m.name == f"{TWIST_NAMES[m.twist]} {self.content.monsters[m.ref].name}":
                m.name, changed = right, True  # "Giant The Present…" from before the fix
        if exp.active and exp.phase == "room" and any(not m.intent for m in self.open_problems("monster")):
            self._plan_all(missing_only=True)  # monsters from before intents: show what they'll do
            changed = True
        if changed:
            self._save()
        if not exp.active:
            if not exp.next_at:
                exp.next_at = now + NEXT_EXPEDITION_SECONDS
                self._save()
            if now >= exp.next_at:
                self.start_expedition(now)
                return True
            return False
        if now >= exp.next_round_at:
            if exp.members:
                self.run_round(now)
            else:
                exp.next_round_at = next_round_time(now)
                if now - exp.last_activity_at >= IDLE_RESET_SECONDS:
                    self._end("abandoned", now)
                self._save()
            return True
        return False

    def _burn(self):
        """Counts the run's rounds. (The candle used to burn down with them; now it counts lives.)"""
        self.exp.rounds_lit += 1

    def _to_lives(self):
        """A run from before lives: its candle becomes lives, in proportion to what was left."""
        exp = self.exp
        if exp is None or exp.lives:
            return False
        exp.lives = True
        if exp.active and exp.candle_max:
            share = exp.candle / exp.candle_max
            exp.candle_max = max(3, LIVES + self.twist("candle", 0))
            exp.candle = max(1, min(exp.candle_max, math.ceil(share * exp.candle_max)))
            self._log(f"🕯️ **The candle now counts lives.** The party has **{exp.candle}** left: every fall "
                      f"costs one, a hearth gives one back, and when they're gone the run is over. No more "
                      f"burning down by the hour.")
        return True

    def _crossroads(self, now):
        """An hour at a fork: everyone's move is a vote (or a bandage); then the doors open."""
        exp = self.exp
        exp.highlights = []
        exp.round_no += 1
        self._burn()
        exp.last_activity_at = now
        self._lines = list(exp.between)
        exp.between = []
        self._party = {p.user_id: p for p in (self.store.get_player(uid) for uid in exp.members) if p}
        self._fresh = set()
        exp.members = [uid for uid in exp.members if uid in self._party]
        title = f"Floor {exp.room.floor} · At the crossroads"
        fork_room, before = exp.room, self._snapshot(exp.room)
        before["choices"] = {c: self.node_kind(c) for c in exp.choices}
        try:
            for player in list(self._party.values()):
                if player.user_id not in exp.members:
                    continue
                if player.effects.pop("daze", None):
                    self._log(f"😵 **{player.name}** is still seeing stars and sits this one out.")
                    continue
                order = self.order_of(player.user_id) or ""
                verb, _, arg = order.partition(":")
                if verb in ("heal", "give"):
                    v, patient = self._resolve_order(player)
                    if v:
                        getattr(self, f"_do_{v}")(player, patient)
                elif verb != "go":
                    self._log(f"💤 **{player.name}** catches their breath.")
            votes = self.votes()
            top = max((len(v) for v in votes.values()), default=0)
            leaders = [c for c, v in votes.items() if len(v) == top]
            pick = self.rng.choice(leaders or exp.choices)
            if top == 0:
                self._log(f"🕯️ Nobody chose. The lights flicker, and {self.door_name(pick)} creaks open on its own.")
            else:
                tally = ", ".join(f"{len(v)} for {self.door_name(c).split(' (')[0].replace('the ', '')}"
                                  for c, v in votes.items() if v)
                tie = " (a tie, settled by a coin flip)" if len(leaders) > 1 else ""
                self._log(f"🚪 The party takes {self.door_name(pick)}: {tally}{tie}.")
            self._tick_effects()
            for player in list(self._party.values()):
                if player.user_id in exp.members and player.hp <= 0:
                    self._fall(player, now)
                elif player.user_id in exp.members:
                    player.stamina = min(ch.STAMINA_MAX, player.stamina + 1)
            if exp.candle <= 0:
                self._fail(now)
            if exp.active:
                self._enter(pick)
            exp.logs = (exp.logs + [{"title": title, "lines": self._lines, "floor": exp.room.floor,
                                     "run": exp.number, "round_no": exp.round_no}])[-LOG_KEEP:]
            self._record("crossroads", fork_room, title, before, now)
            exp.orders, exp.picked, exp.once = {}, [], []
        finally:
            for p in self._party.values():
                self.store.save_player(p)
            self._party, self._lines, self._fresh = None, None, set()
        exp.next_round_at = next_round_time(now)
        self._save()

    def run_round(self, now):
        if self.exp.phase == "crossroads":
            self._crossroads(now)
            return
        exp = self.exp
        room = exp.room
        exp.highlights = []
        exp.round_no += 1
        room.rounds += 1
        self._burn()
        exp.last_activity_at = now
        self._lines = list(exp.between)
        exp.between = []
        self._party = {p.user_id: p for p in (self.store.get_player(uid) for uid in exp.members) if p}
        self._fresh = set()  # (user id, effect) put on someone this round: it starts counting next round
        exp.members = [uid for uid in exp.members if uid in self._party]
        title = f"{self.place(room)} · {self.room_def().name} · Round {room.rounds}"
        for p in self._party.values():
            self._clamp(p)
        before = self._snapshot(room)
        attackers = {}
        guard = None
        acted = []
        self._actions = {}
        self._dealt, self._moves, self._fell = {}, {}, set()
        try:
            for player in list(self._party.values()):
                if player.user_id not in exp.members:
                    continue
                if player.effects.pop("daze", None):
                    self._log(f"😵 **{player.name}** is still seeing stars and loses the round.")
                    continue
                progress = {f.pid: f.done for f in room.problems}
                if self.order_of(player.user_id):
                    verb, target = self._resolve_order(player)
                else:
                    verb, target = self._strategy(player, guard, acted)
                    if verb:
                        self._log(f"🧭 **{player.name}** · {STANCES[player.stance][1]} · {verb}")
                if verb is None:
                    continue
                self._actions[player.user_id] = verb
                key = str(player.user_id)
                room.participants[key] = room.participants.get(key, 0) + 1
                player.deepest_floor = max(player.deepest_floor, room.floor)
                self._tally(player, "rounds", 1)
                acted.append(player)
                if verb == "guard":
                    guard = player
                    self._log(f"🛡️ **{player.name}** raises a shield over the party.")
                elif verb == "attack":
                    attackers.setdefault(target.pid, []).append(player)
                    self._attack(player, target)
                elif verb == "special":
                    for m in ([target] if target is not None else self.open_problems("monster")):
                        attackers.setdefault(m.pid, []).append(player)
                    self._do_special(player, target)
                else:
                    getattr(self, f"_do_{verb}")(player, target)
                for f in room.problems:  # whatever this person's move did to each problem
                    gained = f.done - progress.get(f.pid, 0)
                    if gained > 0:
                        key = (player.user_id, f.pid)
                        self._dealt[key] = self._dealt.get(key, 0) + gained
                if not self.open_problems_required():
                    break
            if self.open_problems_required():
                self._room_answers(attackers, guard)
            self._tick_effects()
            fell = []
            for player in list(self._party.values()):
                if player.user_id in exp.members and player.hp <= 0:
                    self._fall(player, now)
                    fell.append(player)
            if fell and not exp.members:
                self._wipe()
            if exp.candle <= 0 and exp.active:
                self._fail(now)
            xp = round(ACT_XP * (1 + 0.3 * (room.floor - 1)))
            for player in acted:
                self._grant_xp(player, xp)
                if player.user_id in exp.members:
                    player.stamina = min(ch.STAMINA_MAX, player.stamina + 1)
            if exp.active and not room.cleared and not self.open_problems_required():
                self._clear_room(now)
            if exp.active and exp.room is room and not room.cleared:
                self._plan_all()  # what each monster does next round, for the board
            scene = self._scene(room, title, before)
            scene["teamwork"] = [h for h in exp.highlights if h.startswith(("🩹", "🛡️", "🔨"))]
            defeated = [f["name"] for f in scene["foes"] if f["kind"] == "monster" and f["state"] == "defeated"]
            if fell:
                exp.highlights.append("🕯️ " + ", ".join(p.name for p in fell) + " fell.")
            elif defeated:
                exp.highlights.append("❄️ Down goes **" + defeated[0] + "**!")
            elif not exp.highlights:
                damage = sum(before_foe["size"] - before_foe["done"] - f["left"]
                             for before_foe in before["foes"] for f in scene["foes"]
                             if f["pid"] == before_foe["pid"] and f["kind"] == "monster")
                if damage > 0:
                    exp.highlights.append(f"⚔️ The party dealt **{damage}** damage last round.")
            exp.logs = (exp.logs + [{"title": title, "lines": self._lines, "floor": room.floor,
                                     "run": exp.number, "round_no": exp.round_no, "scene": scene}])[-LOG_KEEP:]
            self._record("room", room, title, before, now)
            exp.picked = []
            if exp.phase != "room" or exp.room is not room or room.cleared:
                exp.orders = {}  # a new room, or a fork: everyone picks afresh
            else:  # a move repeats every round until you change it (and moves on once its target's gone);
                # handing over a drink is a one-off
                exp.orders = {k: v for k, v in exp.orders.items()
                              if k.isdigit() and int(k) in exp.members and int(k) not in exp.once
                              and not v.startswith("give:")}
            exp.once = []
        finally:
            for p in self._party.values():
                self.store.save_player(p)
            self._party, self._lines, self._fresh = None, None, set()
        exp.next_round_at = next_round_time(now)
        self._save()

    # --- history: every round, kept for looking back at how games go -------------

    def _snapshot(self, room):
        """Who's in, what they picked, and what they're up against, at this moment."""
        exp = self.exp
        party = []
        for uid in exp.members:
            p = (self._party or {}).get(uid) or self.player(uid)
            if not p:
                continue
            seen = exp.last_seen.get(str(uid))
            party.append({"id": uid, "name": p.name, "level": p.level, "hp": p.hp,
                          "max_hp": self.stats(p)["max_hp"], "stamina": p.stamina,
                          "effects": sorted(p.effects), "order": exp.orders.get(str(uid)),
                          "picked_at": int(seen) if seen else None})
        foes = [{"pid": f.pid, "kind": f.kind, "ref": f.ref, "name": f.name, "twist": f.twist,
                 "size": f.size, "done": f.done, "resolved": f.resolved, "failed": f.failed,
                 "intent": f.intent.get("kind") if f.intent else None}
                for f in room.problems]
        return {"party": party, "foes": foes, "lives": exp.candle}

    def _record(self, kind, room, title, before, now):
        """Save this round to the store's history (if it keeps one). Never breaks a round."""
        record = getattr(self.store, "record_round", None)
        if not record:
            return
        exp = self.exp
        try:
            record({"at": int(now), "run": exp.number, "round_no": exp.round_no, "kind": kind,
                    "floor": room.floor, "step": room.number, "room_kind": room.kind,
                    "template": room.template, "room_round": room.rounds, "title": title,
                    "before": before, "after": self._snapshot(room), "cleared": room.cleared,
                    "status": exp.status, "moved_on": exp.room is not room, "lines": list(self._lines),
                    "dealt": [[uid, pid, amount] for (uid, pid), amount in self._dealt.items()],
                    "moves": dict(self._moves)})
        except Exception:  # noqa: BLE001 - history is a nice-to-have
            logging.getLogger(__name__).exception("Couldn't record a dungeon round")

    # --- the scene: everything the round's picture needs, drawn later from this alone ---

    NEXT_WORDS = {"single": "goes for {who}", "sweep": "hits everyone", "windup": "winds up a huge blow",
                  "charged": "HUGE BLOW on {who}!", "shield": "curls up", "summon": "calls for backup"}

    def _scene(self, room, title, before):
        """What happened this round, as data: the foes (with the state their picture should
        show), and each person with what they did and the damage they dealt to which foe."""
        exp = self.exp
        was = {f["pid"]: f for f in before["foes"]}
        foes = self._scene_foes(room, {pid for pid, f in was.items() if f["resolved"]})
        hp_before = {p["id"]: p["hp"] for p in before["party"]}
        people = []
        for p in before["party"]:
            uid = p["id"]
            now_p = (self._party or {}).get(uid) or self.player(uid)
            dealt = {str(pid): amount for (who, pid), amount in self._dealt.items() if who == uid}
            hp = now_p.hp if now_p else p["hp"]
            cap = self.stats(now_p)["max_hp"] if now_p else p["max_hp"]  # a level-up mid-round raises it
            people.append({"id": uid, "name": p["name"], "hp": max(0, min(hp, cap)), "max_hp": cap,
                           "was": hp_before.get(uid, hp), "move": self._actions.get(uid, "idle"),
                           "dealt": dealt, "fell": uid in self._fell,
                           "stamina": now_p.stamina if now_p else 0,
                           "look": dict(now_p.look) if now_p else {}})
        return {"title": title, "room": room.template, "art": self.content.rooms[room.template].art,
                "lives": [exp.candle, exp.candle_max], "foes": foes, "people": people}

    def live_scene(self):
        """The fight as it stands, for the board's picture: the foes in their states, and
        everyone in the fight with their HP."""
        exp = self.exp
        room = exp.room
        people = []
        for uid in exp.members:
            p = self.player(uid)
            if p:
                cap = self.stats(p)["max_hp"]
                hp = max(0, min(p.hp, cap))
                people.append({"id": uid, "name": p.name, "hp": hp, "max_hp": cap, "was": hp,
                               "move": "hp", "dealt": {}, "fell": False, "stamina": p.stamina,
                               "look": dict(p.look), "outfit": ch.outfit(self.content, p)})
        return {"title": f"{self.place(room)} · {self.room_def().name} · Round {room.rounds + 1} next",
                "room": room.template, "art": self.room_def().art, "lives": [exp.candle, exp.candle_max],
                "foes": self._scene_foes(room, {f.pid for f in room.problems if f.resolved}),
                "people": people, "strip": "In the fight:"}

    def _scene_foes(self, room, gone):
        """The foes on the stage (all but those in gone), each with the state its picture shows."""
        foes = []
        for f in room.problems:
            if f.pid in gone:
                continue
            need = self.need(f)
            left = max(0, need - f.done)
            if f.kind == "monster":
                art = self.content.monsters[f.ref].art
            else:
                art = self.content.obstacles[f.ref].art if f.ref in self.content.obstacles else ""
            it = f.intent or {}
            target = self.player(it["target"]) if it.get("target") else None
            nxt = self.NEXT_WORDS.get(it.get("kind"), "")
            foes.append({"pid": f.pid, "kind": f.kind, "name": f.name, "emoji": f.emoji, "art": art,
                         "size": need, "left": left, "boss": f.boss,
                         "target": it.get("target") if it.get("kind") == "charged" else None,
                         "state": self.foe_state(f, need, left),
                         "next": "" if f.resolved else nxt.format(who=target.name if target else "someone")})
        return foes

    def foe_state(self, f, need, left):
        """Which picture a foe shows: defeated, stunned, winding up, attacking, battered, hurt, or calm."""
        if f.resolved:
            return "defeated"
        if f.kind != "monster":
            return "calm"
        move = self._moves.get(f.pid)
        frac = left / need if need else 1
        if f.stunned or move == "stunned":
            return "stunned"
        if (f.intent or {}).get("kind") == "charged" or move == "winding":
            return "winding"
        if frac <= 0.3:
            return "battered"
        if move == "attacking":
            return "attacking"
        return "hurt" if frac <= 0.7 else "calm"

    def _grant_xp(self, player, amount):
        """XP (with gear bonuses and the veteran cut); level-ups are announced in the log."""
        s = self.stats(player)
        amount = max(1, round(amount * (1 + s["xp"] / 100) * self.reward_factor(player, xp=True) * self.twist("xp", 1.0)
                              * self.world_loot()))
        self._tally(player, "xp", amount)
        before = s["max_hp"]
        levels = ch.grant_xp(player, amount)
        if levels:
            player.hp = min(self.stats(player)["max_hp"], player.hp + max(0, self.stats(player)["max_hp"] - before))
            self._log(f"⭐ **{player.name}** reaches **level {player.level}**! "
                      f"*(+{ch.POINTS_PER_LEVEL * levels} stat points to spend)*")
            ch.add_news(player, f"⭐ You reached level {player.level}! Spend your stat points on the "
                                f"🎒 Character sheet.")
        return amount

    def _strategy(self, player, guard, acted):
        """No consumables, votes or hidden material knowledge. Re-evaluate after each ally."""
        foes = self.open_problems("monster")
        if not foes:
            return self._chore()
        stance = player.stance
        hazards = self.open_problems("hazard")
        if hazards and (stance == "scout" or stance == "balanced" and min(h.timer for h in hazards) <= 1):
            return "wrangle", min(hazards, key=lambda h: h.timer)
        if stance == "scout" and self.open_problems("trap"):
            return "disarm", self.open_problems("trap")[0]
        charged = [m for m in foes if (m.intent or {}).get("kind") == "charged"]
        if stance == "guardian" and charged and guard is None and not any(
                self.order_of(p.user_id) == "guard" and p not in acted for p in self.members()):
            return "guard", None
        if stance in ("medic", "balanced") and "heal" not in self._actions.values():
            threshold = .5 if stance == "medic" else .35
            friends = [p for p in self.members() if p is not player and 0 < p.hp < self.stats(p)["max_hp"] * threshold]
            if friends:
                return "heal", min(friends, key=lambda p: p.hp / self.stats(p)["max_hp"])
        dtype = self.stats(player)["dtype"]
        if stance == "striker":
            sp = self.special(player)
            winding = charged or [m for m in foes if (m.intent or {}).get("kind") == "windup"]
            if winding and sp["id"] == "smash" and player.stamina >= sp["cost"]:
                return "special", winding[0]

        def priority(m):
            verdict = self.known_verdict(m, dtype)
            return (verdict == "resist", stance == "striker" and verdict != "weak", self.need(m) - m.done)

        return "attack", min(foes, key=priority)

    def _resolve_order(self, player):
        """This round's move, or (None, None) when they didn't pick one. A move aimed at
        something already dealt with becomes "fight wherever needed"."""
        order = self.order_of(player.user_id)
        if not order:
            return None, None
        verb, _, arg = order.partition(":")
        if verb in ORDER_VERBS:
            target = self.problem(int(arg)) if arg.isdigit() else None
            if target is not None and not target.resolved:
                return verb, target
        elif verb == "guard" and self.open_problems("monster"):
            return "guard", None
        elif verb == "special" and self.open_problems("monster") and player.stamina >= self.special(player)["cost"]:
            if not self.special(player)["target"]:
                return "special", None
            target = self.problem(int(arg)) if arg.isdigit() else None
            if target is None or target.resolved or target.kind != "monster":
                target = min(self.open_problems("monster"), key=lambda m: self.need(m) - m.done)
            return "special", target
        elif verb in ("heal", "give"):
            patient = self.player(int(arg)) if arg.isdigit() else None
            if patient is None or patient.user_id not in self.exp.members \
                    or patient.hp >= self.stats(patient)["max_hp"]:
                patient = self._most_hurt()
            if patient is not None and (verb == "heal" or self._drink(player)):
                return verb, patient
        monsters = self.open_problems("monster")
        if monsters:  # gang up on whatever's closest to falling
            return "attack", min(monsters, key=lambda m: self.need(m) - m.done)
        return self._chore()

    def _chore(self):
        """With nothing left to fight: the most pressing trap, hazard, odd find or lock."""
        for kind, v in (("hazard", "wrangle"), ("trap", "disarm"), ("odd", "investigate"), ("lock", "pick")):
            found = self.open_problems(kind)
            if found:
                return v, found[0]
        return None, None

    def _contribute(self, player, problem):
        key = str(player.user_id)
        problem.contrib[key] = problem.contrib.get(key, 0) + 1

    def _attack(self, player, target, thrown=None, boost=1.0, aim=0, sure=False, pierce=False, stun=False,
                splash=True):
        """One attack: roll to hit (daggers twice), crits, the target's weakness or
        resistance, its armor, then what the hit leaves behind. `thrown` is a fruitcake's
        damage: it always hits, and it crushes. Special moves add: boost (damage), aim,
        sure (never misses, one strike), pierce (no armor, no curled-up half), stun."""
        s = self.stats(player)
        mdef = self.content.monsters[target.ref]
        armor = 0 if pierce else \
            (mdef.armor + (self.exp.room.floor - 1) // 2 + (2 if target.twist == "armored" else 0)) * MONSTER_ARMOR
        dtype = "crush" if thrown is not None else s["dtype"]
        verdict = self.verdict(target, dtype)
        mult = WEAK if verdict == "weak" else RESIST if verdict == "resist" else 1.0
        if dtype == "flame":
            mult *= self.twist("flame", 1.0)
        curled = target.intent.get("kind") == "shield" and not pierce
        if curled:
            mult *= SHIELD_TAKEN
        lo, hi = s["damage"]
        tries = 2 if s["family"] == "dagger" and thrown is None and not sure else 1
        chance = 100 if thrown is not None or sure else self.hit_chance(player, s, target)
        if aim and chance < 100:
            chance = min(HIT_RANGE[1], chance + aim)
        total, crit, landed, glanced = 0, False, 0, 0
        for _ in range(tries):
            if self.rng.random() * 100 >= chance:
                continue
            dmg = (thrown if thrown is not None else self.rng.uniform(lo, hi) + s["damage_bonus"]) * boost
            if thrown is None and self.rng.random() * 100 < s["crit"]:
                dmg *= 2
                crit = True
            if s["family"] == "spear" and target.done == 0 and thrown is None:
                dmg *= 1.3
            dmg *= mult
            dmg = round(dmg - min(armor, dmg * ARMOR_MAX))
            if dmg <= 0:
                glanced += 1
                continue
            total += dmg
            landed += 1
        icon = ch.DAMAGE_TYPES[dtype][0]
        if not landed:
            if glanced:
                self._log(f"🛡️ **{player.name}**'s {icon} blow glances off {the(target)}"
                          f"{' (it resists ' + icon + ')' if verdict == 'resist' else ''}.")
            else:
                self._log(f"💨 **{player.name}** {_miss_word(s['family'])} {the(target)} "
                          f"and misses. *({chance}% to hit)*")
            if glanced:  # a plain miss teaches nothing
                self._discover(target, dtype, verdict, player)
            return
        target.done += total
        self._contribute(player, target)
        self._tally(player, "dealt", total)
        left = max(0, self.need(target) - target.done)
        how = _hit_word(total, crit, s["family"], thrown is not None)
        line = (f"⚔️ **{player.name}** {how} {target.emoji} {target.name}: **−{total}** {icon}"
                + (" *(critical!)*" if crit else "")
                + (" *(it buckles: weak spot!)*" if verdict == "weak" else "")
                + (" *(it resists)*" if verdict == "resist" else "")
                + (" *(curled up: half)*" if curled else "")
                + (" *(one hit lands)*" if tries == 2 and landed == 1 else "")
                + (f" ({left}/{self.need(target)} left)" if left else ""))
        already_stunned = target.stunned
        if left and stun:
            if not target.boss or target.intent.get("kind") in ("windup", "charged"):
                target.stunned = True
                line += " · 😵 *stunned!*"
        elif left and thrown is None:
            if ch.has_power(self.content, player, "flinch") and not target.stunned and self.rng.random() < 0.25:
                target.stunned = True
                line += " · 😖 *it flinches from the switch!*"
            else:
                line += self._mark(s, dtype, target)
        if not already_stunned and target.stunned and target.intent.get("kind") in ("charged", "windup"):
            self.exp.highlights.append(f"🔨 **{player.name}** interrupted **{target.name}** mid-swing!")
            ch.add_news(player, f"🔨 You interrupted {target.name} before the big blow landed.")
        if dtype == "crush" and thrown is None and ch.has_power(self.content, player, "crush-heal"):
            cap = s["max_hp"]
            if player.hp < cap:
                player.hp += 1
                line += " · 🩹 +1"
        self._log(line)
        self._discover(target, dtype, verdict, player)
        if s["family"] == "whip" and thrown is None and splash:
            others = [p for p in self.open_problems("monster") if p.pid != target.pid]
            if others:
                other = self.rng.choice(others)
                v2 = self.verdict(other, dtype)
                splash = max(1, round(total * 0.5 * (WEAK if v2 == "weak" else RESIST if v2 == "resist" else 1)
                                      / mult))
                other.done += splash
                self._contribute(player, other)
                self._tally(player, "dealt", splash)
                self._log(f"〰️ …and the lash catches {other.emoji} {other.name}: **−{splash}**")
                self._check_kill(other, player)
        self._check_kill(target, player)

    def special(self, player):
        """This player's ⚡ special move (from their weapon's family)."""
        return ch.SPECIALS.get(self.stats(player)["family"]) or ch.SPECIALS[None]

    def _do_special(self, player, target):
        sp = self.special(player)
        player.stamina = max(0, player.stamina - sp["cost"])
        self._log(f"{sp['emoji']} **{player.name}** uses **{sp['name']}**! *(−{sp['cost']}⚡)*")
        sid = sp["id"]
        if sid == "smash":
            self._attack(player, target, boost=SPECIAL_BOOST, aim=SPECIAL_AIM, stun=True)
        elif sid == "gap":
            winding = target.intent.get("kind") in ("windup", "charged")
            self._attack(player, target, boost=GAP_WINDUP if winding else 1.5, sure=True)
        elif sid == "impale":
            self._attack(player, target, boost=SPECIAL_BOOST, aim=SPECIAL_AIM, pierce=True)
        elif sid == "haymaker":
            self._attack(player, target, boost=2.0, aim=SPECIAL_AIM)
        elif sid == "lash":
            for m in list(self.open_problems("monster")):
                self._attack(player, m, boost=LASH_SHARE, splash=False)
        elif sid == "recite":
            names, shown = [], []
            for m in self.open_problems("monster"):
                m.effects["burn"] = 3
                names.append(f"{m.emoji} {m.name}")
                mat = self.material(m)
                if mat and self.exp.known.get(mat.id) != {mat.weak: "weak", mat.resist: "resist"}:
                    self.exp.known[mat.id] = {mat.weak: "weak", mat.resist: "resist"}
                    shown.append(mat.name)
            self._log(f"📖 The words catch fire: {', '.join(names)} {'is' if len(names) == 1 else 'are'} **burning**!"
                      + (f" And everyone now knows the weak spots of {', '.join(sorted(set(shown)))}."
                         if shown else ""))

    def _mark(self, s, dtype, target):
        """What a landed hit leaves behind: a daze, a bleeding wound, flames."""
        if s["stun"] and not target.boss and self.rng.random() * 100 < s["stun"]:
            target.stunned = True
            return " · 😵 *dazed!*"
        if dtype == "slash" and self.rng.random() * 100 < BLEED_CHANCE:
            target.effects["bleed"] = EFFECT_ROUNDS["bleed"]
            return " · 🩸 *bleeding!*"
        if dtype == "flame" and self.rng.random() * 100 < BURN_CHANCE:
            target.effects["burn"] = EFFECT_ROUNDS["burn"]
            return " · 🔥 *on fire!*"
        return ""

    def _discover(self, target, dtype, verdict, player):
        """The first hit of a kind on a weakness or resistance teaches everyone, for good."""
        mat = self.material(target)
        if mat is None or verdict is None:
            return
        known = self.exp.known.setdefault(mat.id, {})
        if dtype in known:
            return
        known[dtype] = verdict
        icon, word = ch.DAMAGE_TYPES[dtype]
        what = f"weak to {icon} {word}" if verdict == "weak" else f"tough against {icon} {word}"
        self._log(f"💡 **Discovery:** {mat.name} is **{what}**! *(Marked on the board for everyone.)*")
        if player is not None:
            self.exp.highlights.append(f"💡 **{player.name}** discovered that {mat.name} is **{what}**.")
            ch.add_news(player, f"💡 You found out that {mat.name} is {what}.")

    def _check_kill(self, problem, player=None):
        if not problem.resolved and problem.done >= self.need(problem):
            problem.resolved = True
            by = f" by **{player.name}**" if player else ""
            self._log(f"💥 {problem.emoji} **{problem.name}** is destroyed{by}!")
            if player:
                self._tally(player, "finishes", 1)
                ch.add_news(player, f"💥 You destroyed {the(problem)}.")

    def _most_hurt(self):
        hurt = []
        for p in self.members():
            cap = self.stats(p)["max_hp"]
            if p.hp < cap:
                hurt.append((p.hp / cap, p))
        return min(hurt, key=lambda t: t[0])[1] if hurt else None

    @staticmethod
    def bandage_hp(s):
        return round(s["heal"] * (FLASK_BONUS if s["offhand"] == "flask" else 1))

    def _do_heal(self, player, patient):
        s = self.stats(player)
        flask = s["offhand"] == "flask"
        self._mend(player, patient, self.bandage_hp(s),
                   "patches up" if flask else "bandages", "patches themself up" if flask else "bandages themself")

    def _do_give(self, player, patient):
        drink = self._drink(player)
        name = self.content.items[drink.base].name
        player.items.remove(drink)
        self._mend(player, patient, self.content.items[drink.base].amount,
                   f"hands their {name} to", f"drinks their {name}")

    def _mend(self, player, patient, amount, to_other, to_self):
        cap = self.stats(patient)["max_hp"]
        healed = max(0, min(amount, cap - patient.hp))
        patient.hp += healed
        cured = [EFFECT_WORDS[e] for e in ("bleed", "blind", "tangle") if patient.effects.pop(e, None)]
        extra = f" · no longer {' or '.join(cured)}" if cured else ""
        if patient is player:
            self._log(f"🩹 **{player.name}** {to_self}: **+{healed}** ({patient.hp}/{cap}){extra}")
        else:
            self._log(f"🩹 **{player.name}** {to_other} **{patient.name}**: **+{healed}** ({patient.hp}/{cap}){extra}")
            self._tally(player, "healed", healed)
            self._teamwork(player, patient, f"restored {healed} HP to", "🩹")

    def _skill(self, player, stat_names, lantern=False):
        return self.skill_progress(self.stats(player), stat_names, self.rng.randint(2, 4), lantern)

    @staticmethod
    def skill_progress(s, stat_names, roll, lantern=False):
        best = max(s[n] for n in stat_names)
        amount = roll + max(0, best - ch.BASE_STAT) * 0.8
        if lantern and s["offhand"] == "lantern":
            amount *= 1.5
        return max(1, round(amount))

    def _do_pick(self, player, target):
        target.done += self._skill(player, [SKILL_STAT["lock"]])
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"🔓 **{player.name}** picks the lock. The 🧰 **{target.name}** springs open!")
            self._open_chest(target)
        else:
            self._log(f"🔓 **{player.name}** works the lock on the {target.name} "
                      f"({target.done}/{self.need(target)})")

    def _open_chest(self, chest):
        for key in chest.contrib:
            p = self.player(int(key))
            if p:
                self._reward_item(p, ch.roll_item(self.content, self.exp.room.floor, self.rng, bump=1,
                                                  consumables=False), source="the chest")
                self._save_player(p)

    @staticmethod
    def disarm_risk(s, broom):
        fail = DISARM_FAIL - max(0, s[SKILL_STAT["trap"]] - ch.BASE_STAT) * 3
        if s["offhand"] == "lantern":
            fail /= 2
        return 0 if broom else max(0, fail)

    def _do_disarm(self, player, target):
        broom = ch.has_power(self.content, player, "sure-hands")
        fail = self.disarm_risk(self.stats(player), broom)
        self._contribute(player, target)
        if self.rng.random() * 100 < fail:
            dmg = self._trap_damage(target, player)
            self._log(f"{target.emoji} **{player.name}** fumbles the {target.name} and it snaps shut on "
                      f"them: **−{dmg}** ({max(0, player.hp)}/{self.stats(player)['max_hp']})")
            return
        target.done += self._skill(player, [SKILL_STAT["trap"]], lantern=True) * (2 if broom else 1)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"✂️ **{player.name}** disarms the {target.emoji} {target.name}!")
        else:
            self._log(f"✂️ **{player.name}** works on the {target.emoji} {target.name} "
                      f"({target.done}/{self.need(target)})")

    def _do_investigate(self, player, target):
        """❓ Poke at the odd find. It might bless you, or not."""
        self._contribute(player, target)
        target.done = target.size
        target.resolved = True
        floor = self.exp.room.floor
        roll = self.rng.random()
        what = f"{target.emoji} {target.name}"
        cap = self.stats(player)["max_hp"]
        if roll < UNIQUE_ODD / 100:
            item = self._give_unique(player, None)
            if item:
                self._log(f"❓ **{player.name}** reaches into the {what}…")
                return
            roll = 0.15  # found them all: a plain gift instead
        if roll < 0.35:
            self._log(f"❓ **{player.name}** investigates the {what}…")
            item = self._reward_item(player, ch.roll_item(self.content, floor, self.rng, bump=1, consumables=False),
                                     source=f"the {target.name}")
            if not item:
                self._log("❓ Something was in it, but there's no room to carry it.")
        elif roll < 0.45:
            player.points += 1
            self._log(f"❓ **{player.name}** investigates the {what} and learns something they won't forget: "
                      f"**+1 stat point**, for good.")
            ch.add_news(player, f"❓ The {target.name} taught you something: +1 stat point.")
        elif roll < 0.60:
            before = self.exp.candle
            self.exp.candle = min(self.exp.candle_max, self.exp.candle + 1)
            got = self.exp.candle - before
            self._log(f"❓ **{player.name}** investigates the {what}. A warm draft rises from it"
                      + (" and the party gets **a life back** 🕯️." if got else ", but the party's lives are already full."))
        elif roll < 0.75:
            for p in self.members():
                pcap = self.stats(p)["max_hp"]
                p.hp = min(pcap, p.hp + round(pcap * 0.5))
            self._log(f"❓ **{player.name}** investigates the {what}. A warmth spreads through the whole party: "
                      f"everyone heals.")
        elif roll < 0.90:
            dmg = max(1, round(cap * 0.4))
            player.hp -= dmg
            player.effects["blind"] = EFFECT_ROUNDS["blind"]
            self._fresh.add((player.user_id, "blind"))
            self._tally(player, "taken", dmg)
            self._log(f"❓ **{player.name}** investigates the {what} and it bursts in their face: **−{dmg}** "
                      f"({max(0, player.hp)}/{cap}) · 🎨 *blinded!*")
        else:
            pool = [m for m in self.content.monsters.values()
                    if floor in m.floors and not m.boss and not m.elite and m.weight]
            mdef = self.rng.choices(pool, weights=[m.weight for m in pool])[0]
            size = mdef.hp * MONSTER_HP_SCALE * (1 + FLOOR_GROWTH * (floor - 1)) * \
                self._party_size(floor) ** PARTY_EXPONENT * (1 + WORLD_HP * self.world_level())
            pid = max(p.pid for p in self.exp.room.problems) + 1
            self.exp.room.problems.append(Problem(pid=pid, kind="monster", ref=mdef.id, name=mdef.name,
                                                  emoji=mdef.emoji, size=max(1, round(size))))
            self._log(f"❓ **{player.name}** investigates the {what}. It was bait: {mdef.emoji} **{mdef.name}** "
                      f"springs out!")

    def _do_wrangle(self, player, target):
        target.done += self._skill(player, [SKILL_STAT["hazard"]])
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"🤲 **{player.name}** slams the lid on the {target.emoji} {target.name}!")
        else:
            self._log(f"🤲 **{player.name}** wrestles the {target.emoji} {target.name} "
                      f"({target.done}/{self.need(target)})")

    def _trap_damage(self, trap, victim):
        lo, hi = self.content.obstacles[trap.ref].damage
        dmg = self._floor_scale(self.rng.randint(lo, hi), 0.25) * MONSTER_DAMAGE_SCALE * self.level_push()
        if self.stats(victim)["offhand"] == "lantern":
            dmg /= 2
        dmg = max(1, round(dmg))
        victim.hp -= dmg
        self._tally(victim, "taken", dmg)
        return dmg

    # --- the room answers --------------------------------------------------
    def _room_answers(self, attackers, guard):
        """After everyone has acted: monsters strike back, traps snap, hazards count down."""
        party = self.members()
        if not party:
            return
        strikes = -(-len(party) // STRIKES_PER)  # a bigger party draws more blows
        for m in self.open_problems("monster"):
            kind = m.intent.get("kind", "single")
            self._moves[m.pid] = {"windup": "winding", "charged": "attacking", "sweep": "attacking",
                                  "shield": "shield", "summon": "summon"}.get(kind, "striking")
            if m.stunned:
                self._moves[m.pid] = "stunned"
                m.stunned = False
                broke = " **Its wind-up is broken!**" if kind in ("windup", "charged") else ""
                self._log(f"😵 {m.emoji} {m.name} is too dazed to strike back.{broke}")
                m.intent = {}
                continue
            standing = [p for p in party if p.hp > 0]
            if not standing:
                break
            if kind == "shield":
                self._log(f"🛡️ {m.emoji} {m.name} stays curled up.")
            elif kind == "windup":
                victim = self._intent_target(m, standing)
                m.intent["target"] = victim.user_id
                self._log(f"⏳ {m.emoji} {m.name} winds up… **next round it lands a huge blow on {victim.name}!** "
                          f"*(It can't be dodged: stun it, or guard them.)*")
            elif kind == "charged":
                self._strike(m, self._intent_target(m, standing), guard, scale=CHARGE_DAMAGE, big=True)
            elif kind == "sweep":
                self._log(f"🌊 {m.emoji} {m.name} lashes out at everyone!")
                share = min(SWEEP_DAMAGE, SWEEP_TOTAL * strikes / len(standing))
                for p in standing:
                    self._strike(m, p, guard, scale=share, area=True)
            elif kind == "summon" and self._can_call(m):
                self._summon(m)
            else:
                # one person, the one it was eyeing (or whoever hit it, or anyone still standing)
                for _ in range(strikes * (2 if m.twist == "frenzied" else 1)):
                    standing = [p for p in party if p.hp > 0] or party
                    pool = [p for p in attackers.get(m.pid, []) if p in standing] or standing
                    self._strike(m, self._intent_target(m, standing, pool), guard)
        for trap in self.open_problems("trap"):
            if self.rng.random() < TRAP_CHANCE:
                victim = self.rng.choice(party)
                dmg = self._trap_damage(trap, victim)
                self._log(f"{trap.emoji} The {trap.name} catches **{victim.name}**: **−{dmg}** "
                          f"({max(0, victim.hp)}/{self.stats(victim)['max_hp']})")
        for hazard in self.open_problems("hazard"):
            hazard.timer -= 1
            if hazard.timer <= 0:
                hazard.resolved = hazard.failed = True
                lo, hi = self.content.obstacles[hazard.ref].damage
                hits = []
                for p in party:
                    dmg = max(1, round(self._floor_scale(self.rng.randint(lo, hi), 0.25) * MONSTER_DAMAGE_SCALE
                                       * self.level_push()))
                    p.hp -= dmg
                    self._tally(p, "taken", dmg)
                    hits.append(f"**{p.name}** −{dmg}")
                self._log(f"💥 **POP!** The {hazard.emoji} {hazard.name} goes off: " + ", ".join(hits))
            else:
                self._log(f"⚠️ The {hazard.emoji} {hazard.name} rattles. It goes off in "
                          f"**{hazard.timer}** round{'s' if hazard.timer != 1 else ''}!")

    def _intent_target(self, m, standing, fallback=None):
        """Whoever the monster had its eye on, if they're still standing; else someone else."""
        uid = m.intent.get("target")
        found = next((p for p in standing if p.user_id == uid), None) if uid else None
        return found or self.rng.choice(fallback or standing)

    def _can_call(self, m):
        return m.calls < MAX_CALLS and len(self.open_problems("monster")) < MAX_MONSTERS

    def _summon(self, m):
        """📯 Backup arrives: a smaller monster of this floor joins the room."""
        room = self.exp.room
        floor = room.floor
        pool = [x for x in self.content.monsters.values()
                if floor in x.floors and not x.boss and not x.elite and x.weight]
        mdef = self.rng.choices(pool, weights=[x.weight for x in pool])[0]
        crowd = max(1, room.sized_for) ** PARTY_EXPONENT
        size = (mdef.hp * MONSTER_HP_SCALE * (1 + FLOOR_GROWTH * (floor - 1)) * crowd
                * self.twist("monster_hp", 1.0) * FIGHT_HP * BACKUP_HP * (1 + LEVEL_HP * room.over))
        new = Problem(pid=max(p.pid for p in room.problems) + 1, kind="monster", ref=mdef.id, name=mdef.name,
                      emoji=mdef.emoji, size=max(1, round(size)))
        room.problems.append(new)
        m.calls += 1
        self._log(f"📯 {m.emoji} {m.name} calls for backup: **a {mdef.emoji} {mdef.name} joins the fight!**")
        self._plan(new)

    def _plan(self, m):
        """What a monster does next round, shown on the board: its intent."""
        prev = m.intent.get("kind")
        if prev == "windup":  # the blow it wound up for lands next
            m.intent = {"kind": "charged", "target": m.intent.get("target", 0)}
            return
        weights = dict(self.content.monsters[m.ref].intents)
        if prev in ("shield", "summon", "charged"):
            weights.pop(prev, None)  # not the same trick twice running
            if prev == "charged":
                weights.pop("windup", None)
        if not self._can_call(m):
            weights.pop("summon", None)
        kinds = [k for k, w in weights.items() if w] or ["single"]
        kind = self.rng.choices(kinds, weights=[weights.get(k, 1) for k in kinds])[0]
        standing = [p for p in self.members() if p.hp > 0]
        target = self.rng.choice(standing).user_id if standing and kind in ("single", "windup") else 0
        m.intent = {"kind": kind, "target": target}

    def _plan_all(self, missing_only=False):
        for m in self.open_problems("monster"):
            if not missing_only or not m.intent:
                self._plan(m)

    def _strike(self, monster, player, guard, scale=1.0, area=False, big=False):
        """One monster blow at one person. area: a sweep (a guard only covers themselves);
        big: the wound-up blow landing."""
        mdef = self.content.monsters[monster.ref]
        s = self.stats(player)
        dodge = 0 if player.effects.get("tangle") else s["dodge"]
        if not big and self.rng.random() * 100 >= MONSTER_ACCURACY - dodge:  # a huge blow can't be dodged
            how = "who dodges!" if dodge and self.rng.random() < 0.6 else "and misses."
            self._log(f"{monster.emoji} {monster.name} {mdef.verb} at **{player.name}**, {how}")
            return
        dmg = (self._floor_scale(self.rng.randint(*mdef.damage), 0.25) * MONSTER_DAMAGE_SCALE
               * self.twist("monster_damage", 1.0) * (1.3 if monster.twist == "giant" else 1) * scale
               * self.level_push())
        note = ""
        if guard is not None and guard.user_id in self.exp.members and (guard is player or not area):
            g = self.stats(guard)
            block = g["block"] or UNSHIELDED_BLOCK
            if guard is player:
                dmg *= 1 - block
                note = " *(blocked)*"
            else:
                soak = dmg * block
                taken = min(max(0, guard.hp - 1), max(0, round(soak - g["armor"] * 0.5)))
                guard.hp -= taken
                self._tally(guard, "taken", taken)
                dmg -= soak
                self._tally(guard, "covers", 1)
                self._teamwork(guard, player, "stepped in front of", "🛡️")
                note = f" *({guard.name}'s shield takes {round(soak)})*"
        dmg = max(1, round(dmg - min(s["armor"] * 0.5, dmg * ARMOR_MAX)))
        player.hp -= dmg
        self._tally(player, "taken", dmg)
        cap = self.stats(player)["max_hp"]
        mark = ""
        if player.hp > 0:
            for effect, chance in mdef.inflicts.items():
                if self.rng.random() * 100 < chance:
                    player.effects[effect] = EFFECT_ROUNDS[effect]
                    if self._fresh is not None:
                        self._fresh.add((player.user_id, effect))
                    mark = f" · {EFFECT_ICONS[effect]} *{EFFECT_WORDS[effect]}!*"
                    ch.add_news(player, f"{EFFECT_ICONS[effect]} {monster.name} left you {EFFECT_WORDS[effect]}.")
                    break
        lead = "💥 " if big else ""
        self._log(f"{lead}{monster.emoji} {monster.name} {mdef.verb}{' with everything it has' if big else ''}: "
                  f"**{player.name}** **−{dmg}**{note} ({max(0, player.hp)}/{cap}){mark}")

    def _tick_effects(self):
        """End of the round: wounds bleed, fires burn, and effects wear off."""
        scale = 1 + 0.25 * (self.exp.room.floor - 1)
        for m in self.open_problems("monster"):
            if m.twist == "regenerating" and 0 < m.done:
                back = min(m.done, max(1, round(self.need(m) * 0.08)))
                m.done -= back
                self._log(f"🌱 {the(m, cap=True)} knits itself back together: **+{back}** "
                          f"({self.need(m) - m.done}/{self.need(m)} left)")
            for effect in ("bleed", "burn"):
                if not m.effects.get(effect):
                    continue
                dmg = max(1, round((1 if effect == "bleed" else self.rng.randint(1, 2)) * scale))
                m.done += dmg
                left = max(0, self.need(m) - m.done)
                verb = "bleeds" if effect == "bleed" else "burns"
                self._log(f"{EFFECT_ICONS[effect]} {the(m, cap=True)} {verb}: **−{dmg}**"
                          + (f" ({left}/{self.need(m)} left)" if left else ""))
                m.effects[effect] -= 1
                if m.effects[effect] <= 0:
                    del m.effects[effect]
                self._check_kill(m)
                if m.resolved:
                    break
        for p in self.members():
            for effect in list(p.effects):
                if effect == "daze" or (p.user_id, effect) in self._fresh:
                    continue  # a daze lasts until it costs you a move; new effects start next round
                if effect == "bleed" and p.hp > 0:
                    p.hp -= 1
                    self._tally(p, "taken", 1)
                    self._log(f"🩸 **{p.name}** bleeds: **−1** ({max(0, p.hp)}/{self.stats(p)['max_hp']})")
                p.effects[effect] -= 1
                if p.effects[effect] <= 0:
                    del p.effects[effect]

    def _wipe(self):
        """Everyone in the fight fell: the monsters get their breath back."""
        mended = []
        for m in self.open_problems("monster"):
            if m.done:
                mended.append(f"{m.emoji} {m.name}")
            m.done, m.stunned, m.effects = 0, False, {}
        lick = "licks its wounds and recovers" if len(mended) == 1 else "lick their wounds and recover"
        self._log("☠️ **Everyone in the fight has fallen.** "
                  + (f"{', '.join(mended)} {lick}. " if mended else "")
                  + "The deeper you go, the more hands it takes.")

    def _lose_bag(self, player):
        """A fall (or the dark) takes your bag, except consumables; Belsnickel's Sack keeps half.
        Returns (items lost, coins lost)."""
        gear = [i for i in player.bag() if self.content.items[i.base].slot != "consumable"]
        if ch.has_power(self.content, player, "keep-half"):
            self.rng.shuffle(gear)
            gear = gear[:len(gear) - len(gear) // 2]
        for item in gear:
            player.items.remove(item)
        coins = player.run_coins
        player.run_coins = 0
        return len(gear), coins

    def _fall(self, player, now):
        lost, coins = self._lose_bag(player)
        player.deaths += 1
        player.in_expedition = False
        player.hp = ch.stats(self.content, player)["max_hp"]
        player.recover_until = next_round_time(now) + ROUND_SECONDS * (FALL_ROUNDS - 1) + 60
        player.effects = {}
        player.stamina = 0
        exp = self.exp
        exp.falls[player.name] = exp.falls.get(player.name, 0) + 1
        exp.candle = max(0, exp.candle - 1)
        exp.members.remove(player.user_id)
        self._fell.add(player.user_id)
        detail = f" (lost {lost} item{'s' if lost != 1 else ''} and {coins} coins)" if lost or coins else ""
        self._log(f"💀 **{player.name}** falls and is dragged to the infirmary{detail}. "
                  f"🕯️ **{exp.candle}** li{'ves' if exp.candle != 1 else 'fe'} left.")
        ch.add_news(player, f"💀 You fell{detail}. Back in action <t:{int(player.recover_until)}:R>.")

    def _fail(self, now):
        """No lives left: the run is over. Everyone still inside is dragged out in the dark
        and loses their bag; levels, stashes and what's been learned are kept."""
        exp = self.exp
        for p in self.members():
            lost, coins = self._lose_bag(p)
            p.in_expedition = False
            p.effects = {}
            p.hp = ch.stats(self.content, p)["max_hp"]
            detail = f" You lost {lost} item{'s' if lost != 1 else ''} and {coins} coins." if lost or coins else ""
            ch.add_news(p, f"🌑 The party ran out of lives and run #{exp.number} failed.{detail}")
            self._save_player(p)
        exp.members = []
        exp.status = "failed"
        exp.ended_at = now
        exp.next_at = now + NEXT_EXPEDITION_SECONDS
        node = exp.nodes.get(exp.room.node)
        where = f"floor {exp.room.floor}, step {node['layer'] + 1}" if node else f"floor {exp.room.floor}"
        self._log(f"🌑 **No lives left.** The workshop goes dark and run #{exp.number} is over at {where}. "
                  f"A new run, on a new map, opens shortly.")
        self.notices.append(f"🌑 **Run #{exp.number} failed** at {where}. The workshop reshapes itself "
                            f"for the next attempt.")

    # --- inventory and consumables (instant, between rounds) ------------------------------
    def inventory_action(self, uid, item_id, source, action, now):
        """Validate even an old Discord panel against the character's current location."""
        player = self.player(uid)
        item = player.item(item_id) if player else None
        if not item or item.location != source:
            return Result(False, "That item moved. Select it again.")
        inside = self.inside(uid)
        if action == "use":
            return self.use_item(uid, item_id, now)
        if action == "salvage":
            if inside or item.equipped or item.rarity == "unique":
                return Result(False, "Only unequipped, unbound items can be salvaged in town.")
            value = ch.item_value(self.content, item)
            player.items.remove(item)
            player.coins += value
            note = f"Salvaged {ch.item_name(self.content, item)} for {value} coins."
        else:
            ok, note = ch.move_item(self.content, player, item, action, inside=inside)
            if not ok:
                return Result(False, note)
            self._clamp(player)
        self.store.save_player(player)
        self.dirty = True
        return Result(True, note)

    def give_item(self, user_id, item_id, recipient_id, now):
        """Hand an item to someone else. On a run: from your bag to a teammate's, in the party with you.
        In town: from your bag or stash to anyone's stash. Uniques stay with whoever found them."""
        player = self.player(user_id)
        item = player.item(item_id) if player else None
        if not item:
            return Result(False, "You don't have that.")
        if item.equipped:
            return Result(False, "Take it off first: you can't give away what you're wearing.")
        if item.rarity == "unique":
            return Result(False, "Uniques are bound to whoever found them.")
        if recipient_id == user_id:
            return Result(False, "You already have it.")
        other = self.player(recipient_id)
        if not other:
            return Result(False, "They don't have a character yet. They can make one with `/dungeon`.")
        label = ch.item_label(self.content, item)
        if self.inside(user_id):
            if item.location != "bag":
                return Result(False, "That's in your stash, back in town. You can give it once you're out.")
            if not self.inside(recipient_id):
                return Result(False, f"During a run you can only hand things to someone in the party with you. "
                                     f"{other.name} isn't in it.")
            if len(other.bag()) >= self.stats(other)["bag"]:
                return Result(False, f"{other.name}'s bag is full.")
            where = "bag"
        else:
            if len(other.stash()) >= ch.STASH_SIZE:
                return Result(False, f"{other.name}'s stash is full.")
            where = "stash"
        player.items.remove(item)
        item.location = where
        other.add_item(item)
        ch.add_news(other, f"🎁 {player.name} gave you {label}" + ("." if where == "bag" else " (it's in your stash)."))
        self._save_player(player)
        self._save_player(other)
        if where == "bag":
            self._log(f"🎁 **{player.name}** hands {label} to **{other.name}**.")
            self._save()
        return Result(True, f"🎁 You gave {label} to {other.name}"
                            + ("." if where == "bag" else ". It's waiting in their stash."))

    def use_item(self, user_id, item_id, now):
        player = self.player(user_id)
        item = player.item(item_id) if player else None
        if not item or item.location != "bag":
            return Result(False, "You don't have that with you.")
        base = self.content.items[item.base]
        if not self.inside(user_id):
            return Result(False, "Save that for the dungeon.")
        if base.effect == "heal":
            cap = self.stats(player)["max_hp"]
            if player.hp >= cap:
                return Result(False, "You're already at full health.")
            healed = min(cap - player.hp, base.amount)
            player.hp += healed
            player.items.remove(item)
            self._log(f"🥛 **{player.name}** drinks {base.name}: **+{healed}** ({player.hp}/{cap})")
            self.store.save_player(player)
            self._save()
            return Result(True, f"🥛 You drink the {base.name}: +{healed} HP ({player.hp}/{cap}).")
        if base.effect == "throw":
            targets = self.open_problems("monster")
            if not targets:
                return Result(False, "There's nothing to throw it at.")
            player.items.remove(item)
            self._attack(player, max(targets, key=lambda p: self.need(p) - p.done),
                         thrown=self._floor_scale(base.amount, 0.25))
            self.store.save_player(player)  # before the room's rewards load and save them afresh
            if not self.open_problems_required():
                self._clear_room(now)
            self._save()
            return Result(True, f"💥 You hurl the {base.name}!")
        return Result(False, "Nothing happens.")

    # --- clearing and moving on -------------------------------------------
    def _clear_room(self, now):
        exp = self.exp
        room = exp.room
        room.cleared = True
        floor = room.floor
        xp_pool = 0
        for p in room.problems:
            if p.resolved and not p.failed:
                defs = self.content.monsters if p.kind == "monster" else self.content.obstacles
                xp_pool += defs[p.ref].xp
        xp_pool = self._floor_scale(xp_pool, 0.3)
        best = max(room.participants.values(), default=1)
        lines = []
        chance = UNIQUE_BOSS if room.boss else UNIQUE_ELITE if room.kind == "elite" else 0
        helpers = [int(k) for k in room.participants]
        lucky = self.rng.choice(helpers) if helpers and self.rng.random() * 100 < chance else None
        for key, rounds in room.participants.items():
            p = self.player(int(key))
            if not p:
                continue
            inside = p.user_id in exp.members
            s = self.stats(p)
            factor = self.reward_factor(p)
            coins = round(self.rng.randint(3, 8) * floor * (1 + s["coins"] / 100) * self.twist("coins", 1.0)
                          * (2 if room.kind == "treasure" else 1) * self.world_loot())
            if inside:
                p.run_coins += coins
            else:
                p.coins += coins  # they already went home: it's banked for them
            xp = self._grant_xp(p, xp_pool * (0.5 + 0.5 * rounds / best))
            p.rooms_cleared += 1
            got = f"+{xp} XP, +{coins} coins"
            sure = room.boss or room.kind in ("elite", "treasure")
            chance = (LOOT_CHANCE + s["loot"]) * factor * self.twist("loot", 1.0)
            if sure or self.rng.random() * 100 < chance:
                item = self._reward_item(p, ch.roll_item(self.content, floor, self.rng,
                                                         bump=2 if room.kind == "elite" else 1 if room.boss else 0,
                                                         consumables=not sure), source=None)
                if item:
                    got += f", {ch.item_label(self.content, item)}"
            if p.user_id == lucky:
                item = self._give_unique(p, None)
                if item:
                    got += f", {ch.item_label(self.content, item)}"
            hat = self._find_hat(p, room, now)
            if hat:
                got += f", {ch.HATS[hat]}"
            got += self.veteran_note(p)
            lines.append(f"**{p.name}** {got}")
            ch.add_news(p, f"✨ {self.room_def().name} was cleared. Your share: {got}.")
            self._save_player(p)
        for p in self.members():  # everyone inside catches their breath
            cap = self.stats(p)["max_hp"]
            p.hp = min(cap, p.hp + round(cap * CLEAR_HEAL))
            self._save_player(p)
        self._log("✨ **Room cleared!** " + " · ".join(lines))
        if room.boss:
            self._boss_beaten(room)
        if room.boss and room.floor == self.content.last_floor:
            self._victory(now)
        else:
            self._advance(now)

    def _boss_beaten(self, room):
        """Mark a region's boss down in the world's record, and pay everyone inside."""
        exp = self.exp
        beaten = exp.world.setdefault("bosses", [])
        for p in room.problems:
            if not p.boss:
                continue
            mdef = self.content.monsters[p.ref]
            first = mdef.id not in beaten
            if first:
                beaten.append(mdef.id)
            album = exp.world.setdefault("album", {})
            if mdef.id not in album:
                album[mdef.id] = {
                    "run": exp.number, "zone": self.zone_name(room.floor), "name": mdef.name,
                    "art": self.room_def().art, "boss": mdef.art,
                    "party": [{"id": m.user_id, "name": m.name, "look": dict(m.look), "outfit": ch.outfit(self.content, m)}
                              for m in self.members()[:12]],
                }
                for m in self.members():
                    ch.add_news(m, f"📸 New group photo from {self.zone_name(room.floor)}! Find it in Map → Album.")
                    self._save_player(m)
            if room.floor == self.content.last_floor:
                continue  # the victory says it
            for m in self.members():
                m.run_coins += round(REGION_BOSS_COINS * room.floor * self.world_loot())
                self._save_player(m)
            nxt = self.zone_name(room.floor + 1) if room.floor + 1 in self.content.floors else ""
            self._log(f"👑 **{mdef.name}** has fallen! {self.zone_name(room.floor)} is behind you"
                      + (f"; ahead lies **{nxt}**." if nxt else "."))
            self.notices.append(f"👑 Run #{exp.number} beat {mdef.emoji} **{mdef.name}**"
                                + (" for the first time ever!" if first else "!")
                                + (f" On into **{nxt}**." if nxt else ""))

    def _find_hat(self, player, room, now):
        """Maybe a hat for someone who helped clear the room (looks only). Bosses always
        drop one, with a crown first; elite and treasure rooms often; other rooms now and
        then. In December, the first hat anyone finds is a Santa hat."""
        missing = [h for h in ch.HATS if h not in player.hats]
        if not missing:
            return None
        chance = 100 if room.boss else HAT_RARE if room.kind in ("elite", "treasure") else HAT_CHANCE
        if self.rng.random() * 100 >= chance:
            return None
        if "santa" in missing and time.localtime(now).tm_mon == 12:
            hat = "santa"
        elif room.boss and "crown" in missing:
            hat = "crown"
        else:
            hat = self.rng.choice([h for h in missing if h not in ("santa", "crown")] or missing)
        player.hats.append(hat)
        worn = not (player.look or {}).get("hat")
        if worn:  # their first hat goes straight on, so they see it in the next picture
            player.look = {**player.look, "hat": hat}
        self._log(f"🎩 **{player.name}** found a **{ch.HATS[hat]}**!")
        ch.add_news(player, f"🎩 You found a {ch.HATS[hat]}! "
                            + ("You're wearing it now. " if worn else "")
                            + "Change hats in 🎒 Character → 🎨 Look.")
        return hat

    def _give_unique(self, player, source):
        """A unique for this player, if there's one they haven't found yet."""
        item = ch.roll_unique(self.content, player, self.exp.room.floor, self.rng)
        if item is None:
            return None
        item = self._reward_item(player, item, source=None)
        if item:
            name = ch.item_name(self.content, item)
            self._log(f"🟣 **{player.name}** finds a unique: **{name}**! *{self.content.items[item.base].flavor}*")
            ch.add_news(player, f"🟣 You found a unique: {name}. It's yours for good (it goes to your stash "
                                f"when the floor is done).")
            self.exp.found.append(f"{player.name}: {name}")
            self.notices.append(f"🟣 **{player.name}** found a unique, **{name}**, on floor {self.exp.room.floor}!")
        return item

    def _reward_item(self, player, item, source):
        """An item for someone who helped: into their bag if they're inside, else their stash."""
        label = ch.item_label(self.content, item)
        inside = player.user_id in self.exp.members
        where = player.bag() if inside else player.stash()
        cap = self.stats(player)["bag"] if inside else ch.STASH_SIZE
        if len(where) >= cap:
            value = ch.item_value(self.content, item)
            if inside:
                player.run_coins += value
            else:
                player.coins += value
            self._log(f"🎒 **{player.name}** has no room, so {label} was salvaged for {value} coins.")
            return None
        item.location = "bag" if inside else "stash"
        player.add_item(item)
        if source:
            self._log(f"🎁 **{player.name}** finds {label} in {source}!")
            ch.add_news(player, f"🎁 You found {label} in {source}" + ("." if inside else " (sent to your stash)."))
        if item.rarity == "legendary":
            self.notices.append(f"🟠 **{player.name}** found a legendary **{ch.item_name(self.content, item)}** "
                                f"on floor {self.exp.room.floor}!")
        return item

    def _advance(self, now):
        """A room is done: on along the map, to a fork (an hour's vote), the next floor, or victory."""
        exp = self.exp
        node = exp.nodes.get(exp.room.node)
        if node:
            node["state"] = "cleared"
            for other in exp.nodes.values():  # the rooms not taken at this step are passed by
                if other["floor"] == node["floor"] and other["layer"] == node["layer"] and other["state"] == "new":
                    other["state"] = "passed"
        nxt = list(node["links"]) if node else []
        if nxt:
            self._offer(nxt)
            return
        floor = exp.room.floor
        if floor + 1 in self.content.floors:
            self._floor_done(floor)
            self._log(f"⬇️ The way opens on to **floor {floor + 1}: {self.zone_name(floor + 1)}**.")
            self._start_floor(floor + 1)
        else:
            self._victory(now if now is not None else exp.last_activity_at)

    def _floor_done(self, floor):
        """A floor is finished: everyone in it is carried back to town with their loot."""
        names = []
        for p in self.members():
            banked = self._bank(p)
            ch.add_news(p, f"🏁 Floor {floor} is done! You were carried back to town{banked}.")
            self._save_player(p)
            names.append(p.name)
        self.exp.members = []
        if names:
            self._log(f"🏁 **Floor {floor} is done!** {', '.join(f'**{n}**' for n in names)} "
                      f"head back to town with their loot. Pick a move to join the next floor.")

    def _bank(self, player):
        moved, salvaged = 0, 0
        for item in player.bag():
            if self.content.items[item.base].slot == "consumable":
                continue  # consumables stay in the bag for next time
            if len(player.stash()) >= ch.STASH_SIZE:
                player.run_coins += ch.item_value(self.content, item)
                player.items.remove(item)
                salvaged += 1
            else:
                item.location = "stash"
                moved += 1
        coins = player.run_coins
        player.coins += coins
        player.run_coins = 0
        player.in_expedition = False
        player.effects = {}
        player.stamina = 0
        player.hp = ch.stats(self.content, player)["max_hp"]
        bits = []
        if moved:
            bits.append(f"{moved} item{'s' if moved != 1 else ''} stashed")
        if coins:
            bits.append(f"{coins} coins banked")
        if salvaged:
            bits.append(f"{salvaged} salvaged (stash full)")
        return f" ({', '.join(bits)})" if bits else ""

    def _victory(self, now):
        exp = self.exp
        floor = exp.room.floor
        boss = next((p for p in exp.room.problems if p.boss), None)
        names = [p.name for p in (self.player(int(k)) for k in exp.room.participants) if p]
        for p in self.members():
            p.run_coins += VICTORY_COINS * floor
            banked = self._bank(p)
            ch.add_news(p, f"🏆 Run #{exp.number} was victorious! You were carried home{banked}.")
            self._save_player(p)
        exp.members = []
        exp.status = "victory"
        exp.world["wins"] = int(exp.world.get("wins", 0)) + 1
        exp.world["level"] = int(exp.world.get("level", 0)) + 1
        exp.ended_at = now
        exp.next_at = now + NEXT_EXPEDITION_SECONDS
        who = ", ".join(f"**{n}**" for n in names) or "the brave"
        name = boss.name if boss else "The boss"
        self._log(f"🏆 **{name}** has fallen! Glory to {who}.")
        tries = f" It took {exp.number} run{'s' if exp.number != 1 else ''} so far." if exp.number > 1 else ""
        self.notices.append(f"🏆 **Run #{exp.number} is victorious!** {name} has fallen to {who}, with "
                            f"{exp.candle} of {exp.candle_max} lives to spare.{tries} "
                            f"🌍 **The world level rises to {exp.world['level']}:** every monster on the "
                            f"journey is tougher now, and the loot richer.")

    def restart_run(self, now, why):
        """Close the run early and open a fresh one at once (when the dungeon itself changes):
        everyone inside is carried home with everything they carry, like a victory without the
        prize. Levels, gear, stashes and what's been learned are kept."""
        exp = self.exp
        if exp is not None and exp.active:
            for p in self.members():
                banked = self._bank(p)
                ch.add_news(p, f"🔄 Run #{exp.number} was closed early: {why} You were carried home{banked}.")
                self._save_player(p)
            exp.members = []
            exp.status = "abandoned"
            exp.ended_at = now
            self.notices.append(f"🔄 **Run #{exp.number} is closed early:** {why} Everyone inside was carried "
                                f"home with what they'd found. **Run #{exp.number + 1} starts now.**")
        self.start_expedition(now)

    def _end(self, status, now):
        exp = self.exp
        for p in self.members():
            banked = self._bank(p)
            ch.add_news(p, f"🕸️ Run #{exp.number} was abandoned. You were carried home{banked}.")
            self.store.save_player(p)
        exp.members = []
        exp.status = status
        exp.ended_at = now
        exp.next_at = now + NEXT_EXPEDITION_SECONDS
        exp.between.append("🕸️ The workshop has gone quiet. The run is abandoned.")
        self._save()

    def take_logs(self):
        """Round logs waiting to be posted (and clear them)."""
        logs, self.exp.logs = self.exp.logs, []
        if logs:
            self._save()
        return logs


def _miss_word(family):
    return {"dagger": "stabs at", "hammer": "swings at", "whip": "lashes at", "spear": "lunges at",
            "tome": "hurls a spell at"}.get(family, "swings at")


def _hit_word(total, crit, family, thrown):
    """MUD-style verbs that grow with the damage."""
    if thrown:
        return "hurls a fruitcake at"
    words = {"dagger": ("nicks", "slices", "carves into"), "hammer": ("bonks", "smashes", "flattens"),
             "whip": ("flicks", "lashes", "rips into"), "spear": ("pokes", "skewers", "runs through"),
             "tome": ("singes", "scorches", "engulfs")}
    low, mid, high = words.get(family, ("swats", "hits", "pummels"))
    return high if crit or total > 5 else mid if total > 2 else low
