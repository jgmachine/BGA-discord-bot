"""The shared expedition: rooms, moves, hourly rounds, loot and death. No Discord code here.

A slow MUD you have to show up for:
- The world moves in rounds, one an hour, on the hour.
- Each round you pick one move for your character: attack a monster, disarm a trap,
  guard the party, bandage a teammate, hand someone your eggnog. A move counts for
  the next round only. Miss a round and your character just stands there.
- Once you join a floor you're in until it's done: no running home. Idle people can
  still get hit, so friends patch each other up.
- Each round everyone acts, then the room answers: monsters strike back, traps snap,
  hazards count down. Every blow, both ways, goes in that round's log, which the bot
  posts in the channel.
- Clearing a floor carries everyone in it back to town with their loot. Falling
  costs your bag and a couple of rounds in the infirmary.
- One shared front: everyone's work on a room adds up, and the next room opens by
  itself when one is cleared.
"""
import math
import random
from dataclasses import asdict, dataclass, field, fields

from . import characters as ch

# --- tuning ------------------------------------------------------------------
ROUND_SECONDS = 3600            # a round every hour, on the hour
FALL_ROUNDS = 2                 # after falling, sit out this many rounds
FLASK_BONUS = 1.75              # patching up with an eggnog flask heals this much more than a plain bandage
UNSHIELDED_BLOCK = 0.25         # guarding without a shield soaks this share of a hit
IDLE_RESET_SECONDS = 48 * 3600  # an expedition nobody's in for this long is abandoned
NEXT_EXPEDITION_SECONDS = 3 * 60
MONSTER_HP_SCALE = 0.45          # tuned for one move per round with about a third of people there
OBSTACLE_SCALE = 0.6             # locks, traps and hazards
MONSTER_DAMAGE_SCALE = 0.55      # idle people get hit too, so blows are lighter than when everyone acted every round
CROWD_EXPONENT = 0.5            # a new room's monsters scale with (people in the party) ** this
TRAP_CHANCE = 0.3               # per open trap, per round, chance it catches someone
LOOT_CHANCE = 35                # % chance of an item per contributor when a room clears
DISARM_FAIL = 20                # % chance a disarm attempt sets the trap off on you
CLEAR_HEAL = 0.3                # share of max HP everyone inside recovers when a room is cleared
VICTORY_COINS = 25              # per floor reached, to everyone still inside
VETERAN_GRACE = 2               # levels above a floor's level before rewards shrink
VETERAN_PENALTY = 0.2           # rewards shrink this much per level beyond the grace
VETERAN_FLOOR = 0.25            # never below this share of normal rewards
ROOKIE_DAMAGE, ROOKIE_HP = 1, 8  # per level a newcomer is below the floor's level (less one)
LOG_KEEP = 6                    # round logs waiting to be posted, at most


def _known(cls, data):
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


def next_round_time(now):
    """The next round: the top of the next hour."""
    return (math.floor(now / ROUND_SECONDS) + 1) * ROUND_SECONDS


@dataclass
class Problem:
    pid: int
    kind: str           # monster | lock | trap | hazard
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


@dataclass
class Room:
    floor: int
    number: int
    template: str
    problems: list
    boss: bool = False
    cleared: bool = False
    participants: dict = field(default_factory=dict)  # str(user_id) -> rounds fought here


@dataclass
class Expedition:
    number: int
    started_at: float
    room: Room
    status: str = "active"   # active | victory | abandoned
    last_activity_at: float = 0.0
    serial: int = 1          # bumps every new room
    members: list = field(default_factory=list)      # user ids in the fight, in join order
    orders: dict = field(default_factory=dict)       # str(user_id) -> move for the next round only
    round_no: int = 0
    next_round_at: float = 0.0
    between: list = field(default_factory=list)      # what happened since the last round
    logs: list = field(default_factory=list)         # [{"title", "lines", "floor"}] rounds waiting to be posted
    ended_at: float = 0.0
    next_at: float = 0.0     # when the next expedition opens, once this one has ended
    recent_rooms: list = field(default_factory=list)
    last_seen: dict = field(default_factory=dict)    # str(user_id) -> last time they picked a move

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = _known(cls, data)
        room = _known(Room, data["room"])
        room["problems"] = [Problem(**_known(Problem, p)) for p in room["problems"]]
        data["room"] = Room(**room)
        if data.get("status") not in ("active", "victory", "abandoned"):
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

    def get_player(self, user_id):
        data = self.players.get(user_id)
        return ch.Player.from_dict(data) if data else None

    def save_player(self, player):
        self.players[player.user_id] = player.to_dict()

    def load_expedition(self):
        return self.expedition

    def save_expedition(self, data):
        self.expedition = data


ORDER_VERBS = {"attack": "monster", "pick": "lock", "disarm": "trap", "wrangle": "hazard"}
ORDER_WORDS = {"monster": ("attack", "⚔️", "Attack"), "lock": ("pick", "🔓", "Pick the lock on"),
               "trap": ("disarm", "✂️", "Disarm"), "hazard": ("wrangle", "🤲", "Wrangle")}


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

    def members(self):
        return [p for p in (self.player(uid) for uid in self.exp.members) if p]

    def auras(self):
        """Bonuses from the aura gear of everyone in the party. The strongest of each applies."""
        best = {}
        for p in self.members():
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
        mods = dict(self.auras())
        gap = self.rookie_gap(player)
        if gap:
            mods["damage"] = mods.get("damage", 0) + ROOKIE_DAMAGE * gap
            mods["hp"] = mods.get("hp", 0) + ROOKIE_HP * gap
        return ch.stats(self.content, player, mods)

    def rookie_gap(self, player):
        if not self.inside(player.user_id):
            return 0
        return max(0, self.floor_level() - 1 - player.level)

    def reward_factor(self, player):
        """Veterans on floors far below their level earn less XP and loot."""
        over = player.level - self.floor_level() - VETERAN_GRACE
        return 1.0 if over <= 0 else max(VETERAN_FLOOR, 1 - VETERAN_PENALTY * over)

    def need(self, problem):
        return max(1, problem.size)

    def open_problems(self, kind=None):
        return [p for p in self.exp.room.problems
                if not p.resolved and (kind is None or p.kind == kind)]

    def open_problems_required(self):
        """Open problems that block clearing the room (locks are optional)."""
        return [p for p in self.open_problems() if p.kind != "lock"]

    def problem(self, pid):
        return next((p for p in self.exp.room.problems if p.pid == pid), None)

    def room_def(self):
        return self.content.rooms[self.exp.room.template]

    def total_rooms(self, floor):
        f = self.content.floors[floor]
        return f.rooms + (1 if f.boss else 0)

    def _floor_scale(self, base, per_floor):
        return base * (1 + per_floor * (self.exp.room.floor - 1))

    def _tally(self, player, key, amount):
        player.tally[key] = player.tally.get(key, 0) + amount

    def recovering(self, player, now):
        """When a player who fell can go back in (0 if they can now)."""
        return player.recover_until if player.recover_until > now else 0

    # --- expeditions and rooms ---------------------------------------------
    def start_expedition(self, now):
        number = (self.exp.number + 1) if self.exp else 1
        serial = (self.exp.serial + 1) if self.exp else number * 1000
        self.exp = Expedition(number=number, started_at=now, room=None, last_activity_at=now,
                              next_round_at=next_round_time(now))
        self.exp.room = self._new_room(1, 1)
        self.exp.serial = max(serial, number * 1000)
        self.exp.between = [f"🕯️ Expedition #{number} begins. The workshop door creaks open…"]
        self._save()
        return self.exp

    def _new_room(self, floor, number, boss=False):
        f = self.content.floors[floor]
        zone = self.content.zones[f.zone]
        rng = self.rng
        if boss:
            template = f.boss_room
        else:
            fresh = [r for r in zone["rooms"] if r not in self.exp.recent_rooms[-3:]]
            template = rng.choice(fresh or zone["rooms"])
            self.exp.recent_rooms = (self.exp.recent_rooms + [template])[-6:]
        problems = []
        crowd = max(1, len(self.exp.members)) ** CROWD_EXPONENT

        def add_monster(mdef):
            problems.append(Problem(
                pid=len(problems) + 1, kind="monster", ref=mdef.id, name=mdef.name, emoji=mdef.emoji,
                size=max(1, round(mdef.hp * MONSTER_HP_SCALE * (1 + 0.35 * (floor - 1)) * crowd)),
                boss=mdef.boss))

        def add_obstacle(kind):
            pool = [o for o in self.content.obstacles.values() if o.kind == kind and floor in o.floors]
            if pool:
                o = rng.choices(pool, weights=[x.weight for x in pool])[0]
                problems.append(Problem(
                    pid=len(problems) + 1, kind=kind, ref=o.id, name=o.name, emoji=o.emoji,
                    size=max(1, round(o.progress * OBSTACLE_SCALE * (1 + 0.2 * (floor - 1)) * crowd)),
                    timer=o.timer))

        pool = [m for m in self.content.monsters.values() if floor in m.floors and not m.boss and m.weight]
        pick = lambda: rng.choices(pool, weights=[m.weight for m in pool])[0]  # noqa: E731
        if boss:
            add_monster(self.content.monsters[f.boss])
            add_monster(pick())
            add_monster(pick())
        else:
            for _ in range(1 + (rng.random() < 0.5) + (floor >= 2 and rng.random() < 0.35)):
                add_monster(pick())
            if rng.random() < 0.45:
                add_obstacle("lock")
            if rng.random() < 0.30:
                add_obstacle("trap")
            if rng.random() < 0.25:
                add_obstacle("hazard")
        return Room(floor=floor, number=number, template=template, problems=problems, boss=boss)

    # --- moves -----------------------------------------------------------------
    def order_choices(self, player=None):
        """[(move, emoji, label)]: the room's problems, and guarding."""
        if not self.exp or not self.exp.active:
            return []
        out = []
        for p in self.open_problems():
            verb, emoji, label = ORDER_WORDS[p.kind]
            out.append((f"{verb}:{p.pid}", emoji, f"{label} {p.name}"))
        if self.open_problems("monster"):
            shield = player is not None and self.stats(player)["offhand"] == "shield"
            out.append(("guard", "🛡️", "Guard the party" + (" (shield)" if shield else "")))
        return out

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

    def order_label(self, order):
        if not order:
            return "💤 no move yet"
        verb, _, arg = order.partition(":")
        if verb == "guard":
            return "🛡️ guarding the party"
        if verb in ("heal", "give"):
            patient = self.player(int(arg)) if arg.isdigit() else None
            name = patient.name if patient else "someone"
            return f"🩹 bandaging {name}" if verb == "heal" else f"🥛 giving {name} a drink"
        target = self.problem(int(arg)) if arg.isdigit() and self.exp else None
        if verb not in ORDER_VERBS or target is None or target.resolved:
            return "🎯 fighting wherever needed"
        return {"attack": "⚔️ attacking", "pick": "🔓 picking the lock on", "disarm": "✂️ disarming",
                "wrangle": "🤲 wrangling"}[verb] + f" {target.emoji} {target.name}"

    def _check_order(self, player, order):
        verb, _, arg = order.partition(":")
        if verb in ORDER_VERBS:
            target = self.problem(int(arg)) if arg.isdigit() else None
            if target is None or target.resolved or target.kind != ORDER_VERBS[verb]:
                return "That's already been dealt with."
            return None
        if verb == "guard":
            return None if self.open_problems("monster") else "There's nothing left to guard against."
        if verb in ("heal", "give"):
            uid = int(arg) if arg.isdigit() else None
            if uid != player.user_id and uid not in self.exp.members:
                return "They're not in the fight."
            if verb == "give" and not self._drink(player):
                return "You've nothing to give them."
            return None
        return "Unknown move."

    def set_order(self, user_id, name, order, now):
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
        exp.last_seen[str(user_id)] = now
        exp.last_activity_at = now
        self.store.save_player(player)
        self._save()
        lead = (f"🚪 You're in, until floor {exp.room.floor} is done. " if joined else "")
        return Result(True, f"{lead}Your move for round {exp.round_no + 1}: **{self.order_label(order)}**.")

    def _join(self, player, now):
        until = self.recovering(player, now)
        if until:
            return Result(False, f"🛏️ You're still in the infirmary. You can go back in <t:{int(until)}:R>.")
        self.exp.members.append(player.user_id)
        player.in_expedition = True
        player.hp = self.stats(player)["max_hp"]
        self._log(f"🚪 **{player.name}** joins the expedition.")
        return Result(True)

    def take_news(self, player):
        """What happened to you since you last looked (and clear it). Save the player after."""
        t = player.tally
        lines = []
        if t.get("rounds"):
            lines.append(f"⚔️ You fought **{t['rounds']}** round{'s' if t['rounds'] != 1 else ''}: "
                         f"dealt **{t.get('dealt', 0)}**, took **{t.get('taken', 0)}**.")
        lines += player.news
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

    def run_round(self, now):
        exp = self.exp
        room = exp.room
        exp.round_no += 1
        exp.last_activity_at = now
        self._lines = list(exp.between)
        exp.between = []
        self._party = {p.user_id: p for p in (self.store.get_player(uid) for uid in exp.members) if p}
        exp.members = [uid for uid in exp.members if uid in self._party]
        title = f"Round {exp.round_no} · Floor {room.floor} · {self.room_def().name}"
        attackers = {}
        guard = None
        try:
            for player in list(self._party.values()):
                if player.user_id not in exp.members:
                    continue
                verb, target = self._resolve_order(player)
                if verb is None:
                    self._log(f"💤 **{player.name}** stands around, waiting for orders.")
                    continue
                key = str(player.user_id)
                room.participants[key] = room.participants.get(key, 0) + 1
                player.deepest_floor = max(player.deepest_floor, room.floor)
                self._tally(player, "rounds", 1)
                if verb == "guard":
                    guard = player
                    self._log(f"🛡️ **{player.name}** raises a shield over the party.")
                elif verb == "attack":
                    attackers.setdefault(target.pid, []).append(player)
                    self._attack(player, target)
                elif verb in ("heal", "give"):
                    getattr(self, f"_do_{verb}")(player, target)
                else:
                    getattr(self, f"_do_{verb}")(player, target)
                if not self.open_problems_required():
                    break
            if self.open_problems_required():
                self._room_answers(attackers, guard)
            for player in list(self._party.values()):
                if player.user_id in exp.members:
                    self._after_round(player, now)
            if exp.active and not room.cleared and not self.open_problems_required():
                self._clear_room(now)
            exp.logs = (exp.logs + [{"title": title, "lines": self._lines, "floor": room.floor}])[-LOG_KEEP:]
            exp.orders = {}  # a move counts for one round
        finally:
            for p in self._party.values():
                self.store.save_player(p)
            self._party, self._lines = None, None
        exp.next_round_at = next_round_time(now)
        self._save()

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
        for kind, v in (("hazard", "wrangle"), ("trap", "disarm"), ("lock", "pick")):
            found = self.open_problems(kind)
            if found:
                return v, found[0]
        return None, None

    def _contribute(self, player, problem):
        key = str(player.user_id)
        problem.contrib[key] = problem.contrib.get(key, 0) + 1

    def _attack(self, player, target, bonus=None):
        s = self.stats(player)
        mdef = self.content.monsters[target.ref]
        armor = mdef.armor + (self.exp.room.floor - 1) // 2
        lo, hi = s["damage"]
        hits = 2 if s["family"] == "dagger" and bonus is None else 1
        total, crit = 0, False
        for _ in range(hits):
            dmg = bonus if bonus is not None else self.rng.uniform(lo, hi) + s["damage_bonus"]
            if bonus is None and self.rng.random() * 100 < s["crit"]:
                dmg *= 2
                crit = True
            if s["family"] == "spear" and target.done == 0 and bonus is None:
                dmg *= 1.3
            total += max(1, round(dmg - armor))
        target.done += total
        self._contribute(player, target)
        self._tally(player, "dealt", total)
        left = max(0, self.need(target) - target.done)
        how = _hit_word(total, crit, s["family"], bonus is not None)
        line = (f"⚔️ **{player.name}** {how} {target.emoji} {target.name}: **−{total}**"
                + (" *(critical!)*" if crit else "") + (f" ({left}/{self.need(target)} left)" if left else ""))
        if bonus is None and not target.boss and left and self.rng.random() * 100 < s["stun"]:
            target.stunned = True
            line += " · 😵 *dazed!*"
        self._log(line)
        if s["family"] == "whip" and bonus is None:
            others = [p for p in self.open_problems("monster") if p.pid != target.pid]
            if others:
                other = self.rng.choice(others)
                splash = max(1, round(total * 0.5))
                other.done += splash
                self._contribute(player, other)
                self._tally(player, "dealt", splash)
                self._log(f"〰️ …and the lash catches {other.emoji} {other.name}: **−{splash}**")
                self._check_kill(other, player)
        self._check_kill(target, player)

    def _check_kill(self, problem, player=None):
        if not problem.resolved and problem.done >= self.need(problem):
            problem.resolved = True
            by = f" by **{player.name}**" if player else ""
            self._log(f"💥 {problem.emoji} **{problem.name}** is destroyed{by}!")
            if player:
                ch.add_news(player, f"💥 You destroyed the {problem.emoji} {problem.name}.")

    def _most_hurt(self):
        hurt = []
        for p in self.members():
            cap = self.stats(p)["max_hp"]
            if p.hp < cap:
                hurt.append((p.hp / cap, p))
        return min(hurt, key=lambda t: t[0])[1] if hurt else None

    def _do_heal(self, player, patient):
        s = self.stats(player)
        flask = s["offhand"] == "flask"
        amount = s["heal"] * FLASK_BONUS if flask else s["heal"]
        self._mend(player, patient, round(amount),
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
        if patient is player:
            self._log(f"🩹 **{player.name}** {to_self}: **+{healed}** ({patient.hp}/{cap})")
        else:
            self._log(f"🩹 **{player.name}** {to_other} **{patient.name}**: **+{healed}** ({patient.hp}/{cap})")
            ch.add_news(patient, f"🩹 {player.name} helped you (+{healed} HP).")

    def _skill(self, player, stat_names, lantern=False):
        s = self.stats(player)
        best = max(s[n] for n in stat_names)
        amount = self.rng.randint(3, 5) + max(0, best - ch.BASE_STAT) * 0.6
        if lantern and s["offhand"] == "lantern":
            amount *= 1.5
        return max(1, round(amount))

    def _do_pick(self, player, target):
        target.done += self._skill(player, ["wits"])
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

    def _do_disarm(self, player, target):
        s = self.stats(player)
        fail = DISARM_FAIL - max(0, s["wits"] - ch.BASE_STAT) * 2
        if s["offhand"] == "lantern":
            fail /= 2
        self._contribute(player, target)
        if self.rng.random() * 100 < fail:
            dmg = self._trap_damage(target, player)
            self._log(f"{target.emoji} **{player.name}** fumbles the {target.name} and it snaps shut on "
                      f"them: **−{dmg}** ({max(0, player.hp)} HP)")
            return
        target.done += self._skill(player, ["wits"], lantern=True)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"✂️ **{player.name}** disarms the {target.emoji} {target.name}!")
        else:
            self._log(f"✂️ **{player.name}** works on the {target.emoji} {target.name} "
                      f"({target.done}/{self.need(target)})")

    def _do_wrangle(self, player, target):
        target.done += self._skill(player, ["might", "agility"])
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"🤲 **{player.name}** slams the lid on the {target.emoji} {target.name}!")
        else:
            self._log(f"🤲 **{player.name}** wrestles the {target.emoji} {target.name} "
                      f"({target.done}/{self.need(target)})")

    def _trap_damage(self, trap, victim):
        lo, hi = self.content.obstacles[trap.ref].damage
        dmg = self._floor_scale(self.rng.randint(lo, hi), 0.25)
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
        for m in self.open_problems("monster"):
            if m.stunned:
                m.stunned = False
                self._log(f"😵 {m.emoji} {m.name} is too dazed to strike back.")
                continue
            # monsters go for whoever hit them, else anyone
            pool = [p for p in attackers.get(m.pid, []) if p.user_id in self.exp.members] or party
            self._strike(m, self.rng.choice(pool), guard)
        for trap in self.open_problems("trap"):
            if self.rng.random() < TRAP_CHANCE:
                victim = self.rng.choice(party)
                dmg = self._trap_damage(trap, victim)
                self._log(f"{trap.emoji} The {trap.name} catches **{victim.name}**: **−{dmg}** "
                          f"({max(0, victim.hp)} HP)")
        for hazard in self.open_problems("hazard"):
            hazard.timer -= 1
            if hazard.timer <= 0:
                hazard.resolved = hazard.failed = True
                lo, hi = self.content.obstacles[hazard.ref].damage
                hits = []
                for p in party:
                    dmg = max(1, round(self._floor_scale(self.rng.randint(lo, hi), 0.25)))
                    p.hp -= dmg
                    self._tally(p, "taken", dmg)
                    hits.append(f"**{p.name}** −{dmg}")
                self._log(f"💥 **POP!** The {hazard.emoji} {hazard.name} goes off: " + ", ".join(hits))
            else:
                self._log(f"⚠️ The {hazard.emoji} {hazard.name} rattles. It goes off in "
                          f"**{hazard.timer}** round{'s' if hazard.timer != 1 else ''}!")

    def _strike(self, monster, player, guard):
        mdef = self.content.monsters[monster.ref]
        s = self.stats(player)
        if self.rng.random() * 100 < s["dodge"]:
            self._log(f"{monster.emoji} {monster.name} {mdef.verb} at **{player.name}**, who dodges!")
            return
        dmg = self._floor_scale(self.rng.randint(*mdef.damage), 0.25) * MONSTER_DAMAGE_SCALE
        note = ""
        if guard is not None and guard.user_id in self.exp.members:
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
                note = f" *({guard.name}'s shield takes {round(soak)})*"
        dmg = max(1, round(dmg - s["armor"] * 0.5))
        player.hp -= dmg
        self._tally(player, "taken", dmg)
        cap = self.stats(player)["max_hp"]
        self._log(f"{monster.emoji} {monster.name} {mdef.verb}: **{player.name}** **−{dmg}**{note} "
                  f"({max(0, player.hp)}/{cap})")

    def _after_round(self, player, now):
        """Falls, once the round's blows have landed."""
        if player.hp <= 0:
            self._fall(player, now)

    def _fall(self, player, now):
        lost = len([i for i in player.bag() if self.content.items[i.base].slot != "consumable"])
        player.items = [i for i in player.items
                        if i.location != "bag" or self.content.items[i.base].slot == "consumable"]
        coins = player.run_coins
        player.run_coins = 0
        player.deaths += 1
        player.in_expedition = False
        player.hp = ch.stats(self.content, player)["max_hp"]
        player.recover_until = next_round_time(now) + ROUND_SECONDS * (FALL_ROUNDS - 1) + 60
        self.exp.members.remove(player.user_id)
        detail = f" (lost {lost} item{'s' if lost != 1 else ''} and {coins} coins)" if lost or coins else ""
        self._log(f"💀 **{player.name}** falls and is dragged to the infirmary{detail}.")
        ch.add_news(player, f"💀 You fell{detail}. Back in action <t:{int(player.recover_until)}:R>.")

    # --- consumables (instant, between rounds) ------------------------------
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
                         bonus=self._floor_scale(base.amount, 0.25))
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
        for key, rounds in room.participants.items():
            p = self.player(int(key))
            if not p:
                continue
            inside = p.user_id in exp.members
            s = self.stats(p)
            factor = self.reward_factor(p)
            xp = round(xp_pool * (0.5 + 0.5 * rounds / best) * (1 + s["xp"] / 100) * factor)
            coins = round(self.rng.randint(3, 8) * floor * (1 + s["coins"] / 100))
            if inside:
                p.run_coins += coins
            else:
                p.coins += coins  # they already went home: it's banked for them
            levels = ch.grant_xp(p, xp)
            p.rooms_cleared += 1
            got = f"+{xp} XP, +{coins} coins"
            if room.boss or self.rng.random() * 100 < (LOOT_CHANCE + s["loot"]) * factor:
                item = self._reward_item(p, ch.roll_item(self.content, floor, self.rng,
                                                         bump=1 if room.boss else 0), source=None)
                if item:
                    got += f", {ch.item_label(self.content, item)}"
            if factor < 1:
                got += " (veteran: reduced rewards)"
            lines.append(f"**{p.name}** {got}")
            ch.add_news(p, f"✨ {self.room_def().name} was cleared. Your share: {got}."
                        + (f" 🎉 You reached level {p.level}!" if levels else ""))
            if levels:
                lines.append(f"🎉 **{p.name}** reached **level {p.level}**!")
            self._save_player(p)
        for p in self.members():  # everyone inside catches their breath
            cap = self.stats(p)["max_hp"]
            p.hp = min(cap, p.hp + round(cap * CLEAR_HEAL))
            self._save_player(p)
        self._log("✨ **Room cleared!** " + " · ".join(lines))
        if room.boss:
            self._victory(now)
        else:
            self._advance(now)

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
        """The next room opens by itself once one is cleared."""
        exp = self.exp
        floor, number = exp.room.floor, exp.room.number
        f = self.content.floors[floor]
        if number < f.rooms:
            room = self._new_room(floor, number + 1)
        elif f.boss and not exp.room.boss:
            room = self._new_room(floor, number + 1, boss=True)
        elif floor + 1 in self.content.floors:
            room = self._new_room(floor + 1, 1)
        else:
            self._victory(now)
            return
        if room.floor != floor:
            self._floor_done(floor)
        exp.room = room
        exp.serial += 1
        rdef = self.room_def()
        where = f"down to **floor {room.floor}**" if room.number == 1 else "deeper"
        self._log(f"➡️ The way opens {where}: **{rdef.name}**. *{rdef.flavor}*")
        if room.boss:
            self._log("🥁 Something enormous stands at attention…")
            self.notices.append(f"🥁 The expedition has reached **{rdef.name}**. Something enormous waits.")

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
            ch.add_news(p, f"🏆 Expedition #{exp.number} was victorious! You were carried home{banked}.")
            self._save_player(p)
        exp.members = []
        exp.status = "victory"
        exp.ended_at = now
        exp.next_at = now + NEXT_EXPEDITION_SECONDS
        who = ", ".join(f"**{n}**" for n in names) or "the brave"
        name = boss.name if boss else "The boss"
        self._log(f"🏆 **{name}** has fallen! Glory to {who}.")
        self.notices.append(f"🏆 **Expedition #{exp.number} is victorious!** {name} has fallen to {who}. "
                            f"The way down to the Frozen Caverns is sealed with ice… for now.")

    def _end(self, status, now):
        exp = self.exp
        for p in self.members():
            banked = self._bank(p)
            ch.add_news(p, f"🕸️ Expedition #{exp.number} was abandoned. You were carried home{banked}.")
            self.store.save_player(p)
        exp.members = []
        exp.status = status
        exp.ended_at = now
        exp.next_at = now + NEXT_EXPEDITION_SECONDS
        exp.between.append("🕸️ The workshop has gone quiet. The expedition is abandoned.")
        self._save()

    def take_logs(self):
        """Round logs waiting to be posted (and clear them)."""
        logs, self.exp.logs = self.exp.logs, []
        if logs:
            self._save()
        return logs


def _hit_word(total, crit, family, thrown):
    """MUD-style verbs that grow with the damage."""
    if thrown:
        return "hurls a fruitcake at"
    if crit:
        return "lands a crushing blow on"
    words = {"dagger": ("nicks", "slices", "carves into"), "hammer": ("bonks", "smashes", "flattens"),
             "whip": ("flicks", "lashes", "rips into"), "spear": ("pokes", "skewers", "runs through")}
    low, mid, high = words.get(family, ("swats", "hits", "pummels"))
    return low if total <= 3 else mid if total <= 7 else high
