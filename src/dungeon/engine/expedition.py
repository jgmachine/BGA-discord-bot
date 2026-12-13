"""The shared expedition: rooms, actions, ticks, loot and death. No Discord code here.

One expedition runs at a time and anyone can join at any moment. Play is in
rounds: each adventurer gets one action per round. A round ends when everyone
active has acted, or ROUND_TIMEOUT seconds after its first action, whichever
comes first; then monsters strike the adventurers who acted. "Active" means
acted this round or last, so people who wander off stop holding things up.
Difficulty scales with how many people are active.
"""
import random
from dataclasses import asdict, dataclass, field

from . import characters as ch

# --- tuning ------------------------------------------------------------------
ROUND_TIMEOUT = 90         # seconds a round waits for slowpokes
IDLE_RESET_SECONDS = 24 * 3600
FEED_LINES = 7
MONSTER_HP_SCALE = 0.75     # global tuning knobs for monster toughness
MONSTER_DAMAGE_SCALE = 0.6
CROWD_EXPONENT = 0.6        # monster HP and obstacle size grow with active ** this
EXTRA_PROBLEM_EVERY = 4     # +1 monster per this many active adventurers
LOOT_CHANCE = 35            # % chance of an item per contributor when a room clears
DISARM_FAIL = 20            # % chance a disarm attempt sets the trap off on you
CLEAR_HEAL = 0.25           # share of max HP everyone inside recovers when a room is cleared
VICTORY_COINS = 25          # per floor reached, to every survivor
VETERAN_GRACE = 2           # levels above a floor's level before rewards shrink
VETERAN_PENALTY = 0.2       # rewards shrink this much per level beyond the grace
VETERAN_FLOOR = 0.25        # never below this share of normal rewards


def crowd(n):
    return max(1, n) ** CROWD_EXPONENT


@dataclass
class Problem:
    pid: int
    kind: str           # monster | lock | trap | hazard
    ref: str            # content id
    name: str
    emoji: str
    size: int           # floor-scaled HP or progress needed, before crowd scaling
    done: int = 0       # damage dealt or progress made
    resolved: bool = False
    failed: bool = False
    timer: int = 0
    stunned: bool = False
    boss: bool = False
    contrib: dict = field(default_factory=dict)  # str(user_id) -> actions


@dataclass
class Room:
    floor: int
    number: int
    template: str
    problems: list
    boss: bool = False
    cleared: bool = False
    participants: dict = field(default_factory=dict)  # str(user_id) -> actions


@dataclass
class Expedition:
    number: int
    started_at: float
    room: Room
    status: str = "active"   # active | victory | wiped | abandoned
    tick: int = 0                 # the round number
    last_tick_at: float = 0.0     # when the current round's first action happened
    acted_since_tick: bool = False
    last_activity_at: float = 0.0
    serial: int = 1          # bumps every new room, so the bot posts a fresh message
    members: list = field(default_factory=list)      # user ids inside
    last_acted: dict = field(default_factory=dict)   # str(user_id) -> tick
    guards: list = field(default_factory=list)       # user ids guarding this round
    feed: list = field(default_factory=list)
    recent_rooms: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        room = dict(data["room"])
        room["problems"] = [Problem(**p) for p in room["problems"]]
        data["room"] = Room(**room)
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


class Dungeon:
    def __init__(self, content, store, rng=None):
        self.content = content
        self.store = store
        self.rng = rng or random.Random()
        data = store.load_expedition()
        self.exp = Expedition.from_dict(data) if data else None
        self.notices = []   # big moments for their own channel message
        self.dirty = True   # the shared message needs re-rendering

    # --- helpers -------------------------------------------------------------
    def _save(self):
        self.store.save_expedition(self.exp.to_dict() if self.exp else None)
        self.dirty = True

    def _log(self, line):
        self.exp.feed = (self.exp.feed + [line])[-FEED_LINES:]

    def player(self, user_id):
        return self.store.get_player(user_id)

    def members(self):
        return [p for p in (self.player(uid) for uid in self.exp.members) if p]

    def active_ids(self):
        """Members who acted this tick or the one before."""
        return [uid for uid in self.exp.members
                if self.exp.last_acted.get(str(uid), -99) >= self.exp.tick - 1]

    def active_count(self):
        return max(1, len(self.active_ids()))

    def waiting_on(self):
        """Active adventurers who haven't acted yet this round."""
        return [uid for uid in self.active_ids() if self.exp.last_acted.get(str(uid)) != self.exp.tick]

    def round_ends_at(self):
        return self.exp.last_tick_at + ROUND_TIMEOUT if self.exp.acted_since_tick else None

    def auras(self):
        """Party-wide bonuses from members' aura gear. The strongest of each applies, no stacking."""
        best = {}
        for p in self.members():
            for item in p.items:
                if item.equipped:
                    for k, v in ch.item_auras(self.content, item).items():
                        best[k] = max(best.get(k, 0), v)
        return best

    def stats(self, player):
        inside = self.exp and player.user_id in self.exp.members
        return ch.stats(self.content, player, self.auras() if inside else None)

    def reward_factor(self, player):
        """Veterans on floors far below their level earn less XP and loot."""
        floor_level = self.content.floors[self.exp.room.floor].level
        over = player.level - floor_level - VETERAN_GRACE
        return 1.0 if over <= 0 else max(VETERAN_FLOOR, 1 - VETERAN_PENALTY * over)

    def need(self, problem):
        """How much damage or progress a problem needs right now (crowd-scaled)."""
        return max(1, round(problem.size * crowd(self.active_count())))

    def open_problems(self, kind=None):
        return [p for p in self.exp.room.problems
                if not p.resolved and (kind is None or p.kind == kind)]

    def problem(self, pid):
        return next((p for p in self.exp.room.problems if p.pid == pid), None)

    def room_def(self):
        return self.content.rooms[self.exp.room.template]

    # --- expeditions and rooms ---------------------------------------------
    def start_expedition(self, now):
        number = (self.exp.number + 1) if self.exp else 1
        self.exp = Expedition(number=number, started_at=now, room=None,
                              last_tick_at=now, last_activity_at=now)
        self.exp.room = self._new_room(1, 1)
        self.exp.serial = (number * 1000)
        self.exp.feed = [f"🕯️ Expedition #{number} begins. The workshop door creaks open…"]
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

        def add_monster(mdef):
            problems.append(Problem(
                pid=len(problems) + 1, kind="monster", ref=mdef.id, name=mdef.name,
                emoji=mdef.emoji, size=max(1, round(mdef.hp * MONSTER_HP_SCALE * (1 + 0.35 * (floor - 1)))),
                boss=mdef.boss))

        def add_obstacle(kind):
            pool = [o for o in self.content.obstacles.values() if o.kind == kind and floor in o.floors]
            if pool:
                o = rng.choices(pool, weights=[x.weight for x in pool])[0]
                problems.append(Problem(
                    pid=len(problems) + 1, kind=kind, ref=o.id, name=o.name, emoji=o.emoji,
                    size=round(o.progress * (1 + 0.2 * (floor - 1))), timer=o.timer))

        pool = [m for m in self.content.monsters.values()
                if floor in m.floors and not m.boss and m.weight]
        pick = lambda: rng.choices(pool, weights=[m.weight for m in pool])[0]  # noqa: E731
        if boss:
            add_monster(self.content.monsters[f.boss])
            add_monster(pick())
            add_monster(pick())
        else:
            count = 1 + (rng.random() < 0.5) + (floor >= 2 and rng.random() < 0.35)
            for _ in range(count):
                add_monster(pick())
            if rng.random() < 0.45:
                add_obstacle("lock")
            if rng.random() < 0.30:
                add_obstacle("trap")
            if rng.random() < 0.25:
                add_obstacle("hazard")
        for _ in range(len(self.active_ids()) // EXTRA_PROBLEM_EVERY):
            add_monster(pick())
        return Room(floor=floor, number=number, template=template, problems=problems, boss=boss)

    def total_rooms(self, floor):
        f = self.content.floors[floor]
        return f.rooms + (1 if f.boss else 0)

    # --- the actions anyone can see on the shared message --------------------
    def room_actions(self):
        """[(action_id, emoji, label)] for the shared buttons."""
        if not self.exp or not self.exp.active or self.exp.room.cleared:
            return []
        out = []
        monsters = self.open_problems("monster")
        for p in monsters:
            out.append((f"attack:{p.pid}", "⚔️", f"Attack {p.name}"))
        if monsters:
            out.append(("guard", "🛡️", "Guard the party"))
        out.append(("heal", "🩹", "Patch up"))
        verbs = {"lock": ("pick", "🔓", "Pick the lock"), "trap": ("disarm", "✂️", "Disarm"),
                 "hazard": ("wrangle", "🤲", "Wrangle")}
        for p in self.exp.room.problems:
            if p.kind in verbs and not p.resolved:
                verb, emoji, label = verbs[p.kind]
                out.append((f"{verb}:{p.pid}", emoji, f"{label}: {p.name}" if p.kind != "lock"
                            else f"{label}: {p.name}"))
        return out

    # --- acting ----------------------------------------------------------------
    def act(self, user_id, name, action, now):
        exp = self.exp
        if not exp or not exp.active:
            return Result(False, "There's no expedition underway. Start a new one!")
        player = self.player(user_id)
        if player is None:
            return Result(False, "Pick a starting weapon first.", needs_character=True)
        player.name = name
        if exp.room.cleared:
            return Result(False, "This room is clear. Press **Onward** to go deeper.")
        key = str(user_id)
        if user_id in exp.members and exp.last_acted.get(key) == exp.tick:
            others = [self.player(uid) for uid in self.waiting_on()]
            names = ", ".join(p.name for p in others if p) or "the monsters"
            secs = max(1, int(self.round_ends_at() - now)) if self.round_ends_at() else ROUND_TIMEOUT
            return Result(False, f"⏳ You've acted this round. Waiting on {names} "
                                 f"(the round ends in {secs}s at most).")

        verb, _, arg = action.partition(":")
        target = self.problem(int(arg)) if arg.isdigit() else None
        problem = self._check(player, verb, target)
        if problem:
            return Result(False, problem)

        joined = user_id not in exp.members
        if joined:
            ch.update_warmth(self.content, player, now)
            if player.warmth < 1:
                return Result(False, self._too_cold(player, now))
            player.hp = self.stats(player)["max_hp"]
            player.in_expedition = True
            exp.members.append(user_id)
            self._log(f"🚪 **{name}** joins the expedition.")
        if key not in exp.room.participants:
            ch.update_warmth(self.content, player, now)
            if player.warmth < 1:
                if joined:
                    exp.members.remove(user_id)
                    player.in_expedition = False
                self.store.save_player(player)
                return Result(False, self._too_cold(player, now))
            player.warmth -= 1

        if not exp.acted_since_tick:
            exp.last_tick_at = now  # first action of the round starts its timeout
        exp.acted_since_tick = True
        exp.last_activity_at = now
        exp.last_acted[key] = exp.tick
        exp.room.participants[key] = exp.room.participants.get(key, 0) + 1
        player.deepest_floor = max(player.deepest_floor, exp.room.floor)

        message = getattr(self, f"_do_{verb}")(player, target)
        self.store.save_player(player)
        if not self.open_problems_required():
            self._clear_room(now)
        elif exp.active and not self.waiting_on():
            self._do_tick(now)  # everyone has acted: the monsters answer now
        self._save()
        return Result(True, message)

    def _too_cold(self, player, now):
        wait = ch.next_warmth_in(self.content, player, now)
        mins = (wait or 0) // 60 + 1
        return (f"🥶 You're too cold to go on (Warmth 0). Warmth comes back 1 every 20 minutes "
                f"(next in about {mins} min), or drink a Hot Cocoa.")

    def _check(self, player, verb, target):
        s = self.stats(player)
        kinds = {"attack": "monster", "pick": "lock", "disarm": "trap", "wrangle": "hazard",
                 "throw": "monster"}
        if verb in kinds:
            if target is None or target.resolved or target.kind != kinds[verb]:
                return "That's already been dealt with."
        elif verb == "guard":
            if s["offhand"] != "shield":
                return "🛡️ You need a shield in your off-hand to Guard."
            if not self.open_problems("monster"):
                return "There's nothing left to guard against."
        elif verb == "heal":
            if s["offhand"] != "flask":
                return "🩹 You need a flask in your off-hand to Patch Up others. (Drink Eggnog from 🎒 to heal yourself.)"
            if player.user_id in self.exp.members and not self._most_hurt(player):
                return "Everyone's already patched up."
        else:
            return "Unknown action."
        return None

    def open_problems_required(self):
        """Open problems that block clearing the room (locks are optional)."""
        return [p for p in self.open_problems() if p.kind != "lock"]

    def _contribute(self, player, problem, amount=1):
        key = str(player.user_id)
        problem.contrib[key] = problem.contrib.get(key, 0) + amount

    def _floor_scale(self, base, per_floor):
        return base * (1 + per_floor * (self.exp.room.floor - 1))

    def _do_attack(self, player, target, bonus=None):
        s = self.stats(player)
        mdef = self.content.monsters[target.ref]
        armor = mdef.armor + (self.exp.room.floor - 1) // 2
        lo, hi = s["damage"]
        hits = 2 if s["family"] == "dagger" else 1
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
        parts = [f"⚔️ **{player.name}** hits {target.emoji} {target.name} for **{total}**"
                 + (" (crit!)" if crit else "")]
        if bonus is None and self.rng.random() * 100 < s["stun"] and not target.boss:
            target.stunned = True
            parts.append("😵 stunned!")
        if s["family"] == "whip" and bonus is None:
            others = [p for p in self.open_problems("monster") if p.pid != target.pid]
            if others:
                other = self.rng.choice(others)
                splash = max(1, round(total * 0.5))
                other.done += splash
                self._contribute(player, other)
                parts.append(f"and lashes {other.name} for {splash}")
                self._check_kill(other)
        self._log(" ".join(parts))
        self._check_kill(target)
        return f"You hit {target.name} for {total}" + (" (crit!)" if crit else "") + "."

    def _check_kill(self, problem):
        if not problem.resolved and problem.done >= self.need(problem):
            problem.resolved = True
            self._log(f"💥 {problem.emoji} **{problem.name}** is destroyed!")

    def _do_throw(self, player, target, item=None):
        amount = self.content.items[item.base].amount if item else 18
        return self._do_attack(player, target, bonus=self._floor_scale(amount, 0.25))

    def _do_guard(self, player, target):
        if player.user_id not in self.exp.guards:
            self.exp.guards.append(player.user_id)
        self._log(f"🛡️ **{player.name}** raises a shield. Monsters will strike them this round.")
        return "You're guarding the party this round."

    def _most_hurt(self, healer):
        hurt = []
        for p in self.members():
            if p.user_id == healer.user_id:
                p = healer
            cap = self.stats(p)["max_hp"]
            if p.hp < cap:
                hurt.append((p.hp / cap, p))
        return min(hurt, key=lambda t: t[0])[1] if hurt else None

    def _do_heal(self, player, target):
        patient = self._most_hurt(player)
        amount = round(self.stats(player)["heal"])
        if patient.user_id == player.user_id:
            patient = player
        cap = self.stats(patient)["max_hp"]
        healed = min(amount, cap - patient.hp)
        patient.hp += healed
        if patient is not player:
            self.store.save_player(patient)
        self._log(f"🩹 **{player.name}** patches up **{patient.name}** (+{healed} HP).")
        return f"You patched up {patient.name} for {healed}."

    def _skill(self, player, stat_names, lantern=False):
        s = self.stats(player)
        best = max(s[n] for n in stat_names)
        amount = self.rng.randint(2, 4) + max(0, best - ch.BASE_STAT) * 0.5
        if lantern and s["offhand"] == "lantern":
            amount *= 1.5
        return max(1, round(amount))

    def _do_pick(self, player, target):
        target.done += self._skill(player, ["wits"])
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._open_chest(target)
        else:
            self._log(f"🔓 **{player.name}** works the lock ({target.done}/{self.need(target)}).")
        return "You work at the lock."

    def _open_chest(self, chest):
        self._log(f"🧰 The **{chest.name}** springs open!")
        for key in chest.contrib:
            p = self.player(int(key))
            if p and p.user_id in self.exp.members:
                self._give_item(p, ch.roll_item(self.content, self.exp.room.floor, self.rng, bump=1,
                                                consumables=False), source="the chest")
                self.store.save_player(p)

    def _do_disarm(self, player, target):
        s = self.stats(player)
        fail = DISARM_FAIL - max(0, s["wits"] - ch.BASE_STAT) * 2
        if s["offhand"] == "lantern":
            fail /= 2
        self._contribute(player, target)
        if self.rng.random() * 100 < fail:
            dmg = self._trap_damage(target, player)
            self._log(f"🔔 **{player.name}** fumbles the {target.name}! −{dmg} HP")
            self._check_death(player, target.name)
            return f"You set it off! −{dmg} HP."
        target.done += self._skill(player, ["wits"], lantern=True)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"✂️ **{player.name}** disarms the {target.emoji} {target.name}!")
        else:
            self._log(f"✂️ **{player.name}** works on the {target.name} ({target.done}/{self.need(target)}).")
        return "You work on the trap."

    def _do_wrangle(self, player, target):
        target.done += self._skill(player, ["might", "agility"])
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"🤲 **{player.name}** slams the lid on the {target.emoji} {target.name}!")
        else:
            self._log(f"🤲 **{player.name}** wrestles the {target.name} ({target.done}/{self.need(target)}).")
        return "You wrestle with it."

    def _trap_damage(self, trap, victim):
        lo, hi = self.content.obstacles[trap.ref].damage
        dmg = self._floor_scale(self.rng.randint(lo, hi), 0.25)
        if self.stats(victim)["offhand"] == "lantern":
            dmg /= 2
        dmg = max(1, round(dmg))
        victim.hp -= dmg
        return dmg

    # --- consumables -------------------------------------------------------
    def use_item(self, user_id, item_id, now):
        player = self.player(user_id)
        item = player.item(item_id) if player else None
        if not item or item.location not in ("bag", "stash"):
            return Result(False, "You don't have that.")
        base = self.content.items[item.base]
        inside = self.exp and self.exp.active and user_id in self.exp.members
        if item.location == "stash" and inside:
            return Result(False, "That's in your stash back in town.")
        if base.effect == "warmth":
            ch.update_warmth(self.content, player, now)
            cap = self.stats(player)["warmth_max"]
            player.warmth = min(cap, player.warmth + base.amount)
            player.items.remove(item)
            self.store.save_player(player)
            return Result(True, f"☕ You drink the {base.name}. Warmth {player.warmth}/{cap}.")
        if not inside:
            return Result(False, "Save that for the dungeon.")
        if base.effect == "heal":
            cap = self.stats(player)["max_hp"]
            healed = min(cap - player.hp, base.amount)
            player.hp += healed
            player.items.remove(item)
            self.store.save_player(player)
            self._log(f"🥛 **{player.name}** drinks {base.name} (+{healed} HP).")
            self._save()
            return Result(True, f"You drink the {base.name}: +{healed} HP.")
        if base.effect == "throw":
            targets = self.open_problems("monster")
            if not targets or self.exp.room.cleared:
                return Result(False, "There's nothing to throw it at.")
            result = self.act(user_id, player.name, f"throw:{max(targets, key=lambda p: p.size).pid}", now)
            if result.ok:
                player = self.player(user_id)
                player.items = [i for i in player.items if i.id != item_id]
                self.store.save_player(player)
            return result
        return Result(False, "Nothing happens.")

    # --- ticks -------------------------------------------------------------
    def tick(self, now):
        """Advance the room if a tick is due. Returns True if anything happened."""
        exp = self.exp
        if not exp or not exp.active:
            return False
        if now - exp.last_activity_at >= IDLE_RESET_SECONDS:
            self._end("abandoned", now)
            return True
        if not exp.acted_since_tick or now - exp.last_tick_at < ROUND_TIMEOUT:
            return False
        self._do_tick(now)
        return True

    def _do_tick(self, now):
        exp = self.exp
        targets_ids = [uid for uid in exp.members if exp.last_acted.get(str(uid)) == exp.tick]
        players = {p.user_id: p for p in self.members()}
        targets = [players[uid] for uid in targets_ids if uid in players]
        n = self.active_count()
        if targets and not exp.room.cleared:
            for m in self.open_problems("monster"):
                mdef = self.content.monsters[m.ref]
                if m.stunned:
                    m.stunned = False
                    self._log(f"😵 {m.emoji} {m.name} is stunned and can't attack.")
                    continue
                guards = [p for p in targets if p.user_id in exp.guards]
                hit_list = guards or targets
                total = (self._floor_scale(self.rng.randint(*mdef.damage), 0.25)
                         * MONSTER_DAMAGE_SCALE * crowd(n))
                share = total / len(hit_list)
                results = []
                for p in hit_list:
                    s = self.stats(p)
                    if self.rng.random() * 100 < s["dodge"]:
                        results.append(f"{p.name} dodged")
                        continue
                    dmg = share * (1 - s["block"]) if p.user_id in exp.guards else share
                    dmg = max(1, round(dmg - s["armor"] * 0.5))
                    p.hp -= dmg
                    results.append(f"{p.name} −{dmg}")
                self._log(f"{m.emoji} {m.name} {mdef.verb}: " + ", ".join(results))
            for trap in self.open_problems("trap"):
                victim = self.rng.choice(targets)
                dmg = self._trap_damage(trap, victim)
                self._log(f"{trap.emoji} The {trap.name} catches **{victim.name}**! −{dmg}")
            for hazard in self.open_problems("hazard"):
                hazard.timer -= 1
                if hazard.timer <= 0:
                    hazard.resolved = hazard.failed = True
                    lo, hi = self.content.obstacles[hazard.ref].damage
                    for p in targets:
                        p.hp -= max(1, round(self._floor_scale(self.rng.randint(lo, hi), 0.25)))
                    self._log(f"💥 **POP!** The {hazard.emoji} {hazard.name} goes off on everyone nearby!")
                elif hazard.timer == 1:
                    self._log(f"⚠️ The {hazard.emoji} {hazard.name} is about to go off!")
        for p in players.values():
            self._check_death(p, "the workshop's horrors")
            if p.user_id in exp.members:
                self.store.save_player(p)
        exp.tick += 1
        exp.acted_since_tick = False
        exp.last_tick_at = now
        exp.guards = []
        if exp.active and not exp.members and targets:
            self._end("wiped", now)
        elif exp.active and not exp.room.cleared and not self.open_problems_required():
            self._clear_room(now)
        self._save()

    def _check_death(self, player, cause):
        if player.hp > 0 or player.user_id not in self.exp.members:
            return False
        lost = len(player.bag())
        player.items = [i for i in player.items if i.location != "bag"]
        coins = player.run_coins
        player.run_coins = 0
        player.deaths += 1
        player.in_expedition = False
        player.hp = self.stats(player)["max_hp"]
        self.exp.members.remove(player.user_id)
        self.store.save_player(player)
        detail = f" (lost {lost} item{'s' if lost != 1 else ''} and {coins} coins)" if lost or coins else ""
        self._log(f"💀 **{player.name}** falls to {cause} and wakes in the infirmary{detail}.")
        return True

    # --- clearing, moving on, leaving ------------------------------------
    def _clear_room(self, now):
        exp = self.exp
        room = exp.room
        room.cleared = True
        floor = room.floor
        xp_pool = 0
        for p in room.problems:
            if p.resolved and not p.failed:
                if p.kind == "monster":
                    xp_pool += self.content.monsters[p.ref].xp
                else:
                    xp_pool += self.content.obstacles[p.ref].xp
        xp_pool = self._floor_scale(xp_pool, 0.3)
        best = max(room.participants.values(), default=1)
        lines = []
        for key, actions in room.participants.items():
            p = self.player(int(key))
            if not p or p.user_id not in exp.members:
                continue
            s = self.stats(p)
            share = actions / best
            factor = self.reward_factor(p)
            xp = round(xp_pool * (0.5 + 0.5 * share) * (1 + s["xp"] / 100) * factor)
            coins = round(self.rng.randint(3, 8) * floor * (1 + s["coins"] / 100))
            p.run_coins += coins
            levels = ch.grant_xp(p, xp)
            p.rooms_cleared += 1
            got = f"+{xp} XP, +{coins} coins"
            if room.boss or self.rng.random() * 100 < (LOOT_CHANCE + s["loot"]) * factor:
                item = self._give_item(p, ch.roll_item(self.content, floor, self.rng,
                                                       bump=1 if room.boss else 0), source=None)
                if item:
                    got += f", {ch.item_label(self.content, item)}"
            if factor < 1:
                got += " (veteran: reduced rewards)"
            lines.append(f"**{p.name}**: {got}")
            if levels:
                lines.append(f"🎉 **{p.name}** reached **level {p.level}**! (+{levels * ch.POINTS_PER_LEVEL} stat points)")
            self.store.save_player(p)
        for p in self.members():  # everyone inside catches their breath
            cap = self.stats(p)["max_hp"]
            p.hp = min(cap, p.hp + round(cap * CLEAR_HEAL))
            self.store.save_player(p)
        self._log("✨ **Room cleared!** Everyone catches their breath. " + " · ".join(lines))
        if room.boss:
            self._victory(now)

    def _give_item(self, player, item, source):
        s = self.stats(player)
        label = ch.item_label(self.content, item)
        if len(player.bag()) >= s["bag"]:
            value = ch.item_value(self.content, item)
            player.run_coins += value
            self._log(f"🎒 **{player.name}**'s bag is full, so {label} was salvaged for {value} coins.")
            return None
        player.add_item(item)
        if source:
            self._log(f"🎁 **{player.name}** finds {label} in {source}!")
        if item.rarity == "legendary":
            self.notices.append(f"🟠 **{player.name}** found a legendary **{ch.item_name(self.content, item)}** "
                                f"on floor {self.exp.room.floor}!")
        return item

    def onward(self, user_id, now):
        exp = self.exp
        if not exp or not exp.active:
            return Result(False, "There's no expedition underway.")
        if user_id not in exp.members:
            return Result(False, "Join in first: pick an action.")
        if not exp.room.cleared:
            return Result(False, "The way on is blocked until the room is clear.")
        player = self.player(user_id)
        floor, number = exp.room.floor, exp.room.number
        f = self.content.floors[floor]
        if number < f.rooms:
            exp.room = self._new_room(floor, number + 1)
        elif f.boss and not exp.room.boss:
            exp.room = self._new_room(floor, number + 1, boss=True)
        elif floor + 1 in self.content.floors:
            exp.room = self._new_room(floor + 1, 1)
        else:
            return Result(False, "There's no way further down… yet.")
        exp.serial += 1
        exp.tick += 1  # fresh tick window for the new room
        exp.acted_since_tick = False
        exp.last_tick_at = now
        exp.last_activity_at = now
        exp.guards = []
        room = self.room_def()
        where = f"floor {exp.room.floor}" if exp.room.number == 1 else "the next room"
        exp.feed = [f"➡️ **{player.name}** leads the way to {where}: **{room.name}**."]
        if exp.room.boss:
            exp.feed.append("🥁 Something enormous stands at attention…")
        self._save()
        return Result(True, f"Onward to {room.name}.")

    def leave(self, user_id, now):
        exp = self.exp
        if not exp or user_id not in exp.members:
            return Result(False, "You're not in the dungeon.")
        player = self.player(user_id)
        banked = self._bank(player)
        exp.members.remove(user_id)
        self.store.save_player(player)
        self._log(f"🏠 **{player.name}** heads back to town{banked}.")
        self._save()
        return Result(True, f"You made it back to town{banked}.")

    def _bank(self, player):
        items = player.bag()
        moved, salvaged = 0, 0
        for item in items:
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
        player.hp = self.stats(player)["max_hp"]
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
        names = []
        for p in self.members():
            p.run_coins += VICTORY_COINS * floor
            self._bank(p)
            self.store.save_player(p)
            names.append(p.name)
        exp.members = []
        exp.status = "victory"
        who = ", ".join(f"**{n}**" for n in names) or "the fallen"
        self._log(f"🏆 **{boss.name if boss else 'The boss'}** has fallen! Glory to {who}.")
        self.notices.append(
            f"🏆 **Expedition #{exp.number} is victorious!** {boss.name if boss else 'The boss'} has fallen "
            f"to {who}. The way down to the Frozen Caverns is sealed with ice… for now.")

    def _end(self, status, now):
        exp = self.exp
        for p in self.members():
            self._bank(p)
            self.store.save_player(p)
        exp.members = []
        exp.status = status
        if status == "wiped":
            self._log("☠️ Everyone has fallen. The workshop goes quiet.")
            self.notices.append(f"☠️ **Expedition #{exp.number}** has been wiped out on floor "
                                f"{exp.room.floor}. Who's brave enough to try again?")
        else:
            self._log("🕸️ The expedition was abandoned. Everyone still inside was rescued.")
        self._save()
