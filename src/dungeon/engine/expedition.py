"""The shared expedition: rooms, actions, loot and death. No Discord code here.

Built for asynchronous play: people drop in for a few minutes, rarely at the same
time. So:
- Every click is a whole turn: you act, and the room answers you at once.
  Nobody ever waits for anyone.
- Nothing happens to you while you're away. Time only moves when someone acts,
  and only the person acting takes risks.
- There's one shared front line. Everyone's work on a room adds up, whenever it
  happens, and the next room opens by itself when one is cleared.
- Cooperation lasts in real time: a shield wall covers the room for minutes,
  bandages reach people who aren't there, aura gear helps anyone nearby, and
  people acting close together fight "in harmony".
- HP rests back over time. Falling costs your bag, not the expedition.
"""
import random
from dataclasses import asdict, dataclass, field, fields

from . import characters as ch

# --- tuning ------------------------------------------------------------------
PRESENT_SECONDS = 15 * 60       # "here now": acted this recently
HARMONY_SECONDS = 10 * 60       # others acting this recently in the room put you in harmony
HARMONY_BONUS = 0.15            # +15% damage and progress per other person in harmony
HARMONY_MAX = 4                 # counts at most this many others
GUARD_SECONDS = 10 * 60         # how long a shield wall lasts
NEARBY_SECONDS = 2 * 60         # who's close enough to get caught when a hazard goes off
IDLE_RESET_SECONDS = 48 * 3600  # an expedition nobody touches for this long is abandoned
NEXT_EXPEDITION_SECONDS = 3 * 60
FEED_LINES = 7
MONSTER_HP_SCALE = 0.75
MONSTER_DAMAGE_SCALE = 1.25
RECENT_SECONDS = 6 * 3600       # new rooms' monsters scale with how many people played this recently
CROWD_EXPONENT = 0.5            # ...as (recent players) ** this: busy servers progress at a similar pace
OTHER_ANSWER_CHANCE = 0.5       # after a non-attack action, chance some monster answers anyway
TRAP_CHANCE = 0.3               # per open trap, chance it catches whoever acts
HAZARD_ACTIONS = 2              # a hazard's timer, in actions per content "round"
LOOT_CHANCE = 35                # % chance of an item per contributor when a room clears
DISARM_FAIL = 20                # % chance a disarm attempt sets the trap off on you
CLEAR_HEAL = 0.25               # share of max HP everyone inside recovers when a room is cleared
VICTORY_COINS = 25              # per floor reached, to everyone still inside
VETERAN_GRACE = 2               # levels above a floor's level before rewards shrink
VETERAN_PENALTY = 0.2           # rewards shrink this much per level beyond the grace
VETERAN_FLOOR = 0.25            # never below this share of normal rewards
ROOKIE_DAMAGE, ROOKIE_HP = 1, 8  # per level a newcomer is below the floor's level (less one)


def _known(cls, data):
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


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
    timer: int = 0      # hazards: actions left before it goes off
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
    seen: dict = field(default_factory=dict)          # str(user_id) -> last action here


@dataclass
class Expedition:
    number: int
    started_at: float
    room: Room
    status: str = "active"   # active | victory | abandoned
    last_activity_at: float = 0.0
    serial: int = 1          # bumps every new room, so the bot posts a fresh message
    members: list = field(default_factory=list)      # user ids inside
    last_seen: dict = field(default_factory=dict)    # str(user_id) -> last action anywhere
    guard: dict = field(default_factory=dict)        # {"uid": user id, "until": time}
    ended_at: float = 0.0
    next_at: float = 0.0     # when the next expedition opens, once this one has ended
    feed: list = field(default_factory=list)
    recent_rooms: list = field(default_factory=list)
    history: list = field(default_factory=list)      # [{"serial", "text"}]: one line per finished room

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = _known(cls, data)  # older saves carry fields this version doesn't use
        room = _known(Room, data["room"])
        room["problems"] = [Problem(**_known(Problem, p)) for p in room["problems"]]
        data["room"] = Room(**room)
        if data.get("status") not in ("active", "victory", "abandoned"):
            data["status"] = "abandoned"  # e.g. "wiped", which no longer exists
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
        self._turn = None   # lines of the action being resolved, for the actor's own report

    # --- helpers -------------------------------------------------------------
    def _save(self):
        self.store.save_expedition(self.exp.to_dict() if self.exp else None)
        self.dirty = True

    def _log(self, line):
        self.exp.feed = (self.exp.feed + [line])[-FEED_LINES:]
        if self._turn is not None:
            self._turn.append(line)

    def player(self, user_id):
        return self.store.get_player(user_id)

    def members(self):
        return [p for p in (self.player(uid) for uid in self.exp.members) if p]

    def present_ids(self, now, seconds=PRESENT_SECONDS):
        """Members who acted recently: the people "here now"."""
        return [uid for uid in self.exp.members if now - self.exp.last_seen.get(str(uid), 0) < seconds]

    def recent_players(self):
        """How many different people have played lately (at least 1)."""
        latest = max(self.exp.last_seen.values(), default=0)
        return max(1, sum(1 for t in self.exp.last_seen.values() if latest - t < RECENT_SECONDS))

    def harmony(self, user_id, now):
        """How many others have acted in this room recently (capped)."""
        others = [k for k, t in self.exp.room.seen.items()
                  if k != str(user_id) and int(k) in self.exp.members and now - t < HARMONY_SECONDS]
        return min(HARMONY_MAX, len(others))

    def guard_info(self, now):
        g = self.exp.guard
        if g and now < g.get("until", 0) and g.get("uid") in self.exp.members:
            return g
        return None

    def auras(self, now):
        """Bonuses from the aura gear of everyone here now. The strongest of each applies."""
        best = {}
        for uid in self.present_ids(now):
            p = self.player(uid)
            for item in (p.items if p else []):
                if item.equipped:
                    for k, v in ch.item_auras(self.content, item).items():
                        best[k] = max(best.get(k, 0), v)
        return best

    def floor_level(self):
        return self.content.floors[self.exp.room.floor].level

    def stats(self, player, now=None):
        """Stats with party auras and rookie's luck while inside the dungeon."""
        inside = self.exp is not None and self.exp.active and player.user_id in self.exp.members
        if not inside:
            return ch.stats(self.content, player)
        mods = dict(self.auras(now if now is not None else self.exp.last_activity_at))
        gap = max(0, self.floor_level() - 1 - player.level)
        if gap:
            mods["damage"] = mods.get("damage", 0) + ROOKIE_DAMAGE * gap
            mods["hp"] = mods.get("hp", 0) + ROOKIE_HP * gap
        return ch.stats(self.content, player, mods)

    def rookie_gap(self, player):
        inside = self.exp is not None and player.user_id in self.exp.members
        return max(0, self.floor_level() - 1 - player.level) if inside else 0

    def refresh(self, player, now):
        """Bring a player's HP and Warmth up to date (they rest back over time)."""
        ch.rest(player, self.stats(player, now)["max_hp"], now)
        ch.update_warmth(self.content, player, now)
        return player

    def reward_factor(self, player):
        """Veterans on floors far below their level earn less XP and loot."""
        over = player.level - self.floor_level() - VETERAN_GRACE
        return 1.0 if over <= 0 else max(VETERAN_FLOOR, 1 - VETERAN_PENALTY * over)

    def need(self, problem):
        return max(1, problem.size)

    def open_problems(self, kind=None):
        return [p for p in self.exp.room.problems
                if not p.resolved and (kind is None or p.kind == kind)]

    def problem(self, pid):
        return next((p for p in self.exp.room.problems if p.pid == pid), None)

    def room_def(self):
        return self.content.rooms[self.exp.room.template]

    def total_rooms(self, floor):
        f = self.content.floors[floor]
        return f.rooms + (1 if f.boss else 0)

    def _floor_scale(self, base, per_floor):
        return base * (1 + per_floor * (self.exp.room.floor - 1))

    # --- expeditions and rooms ---------------------------------------------
    def _record_room(self, outcome):
        """Remember how a room ended, for the one-line summary its message shrinks to."""
        exp = self.exp
        names = [p.name for p in (self.player(int(k)) for k in exp.room.participants) if p]
        who = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
        text = (f"**Floor {exp.room.floor} · {self.room_def().name}** · {outcome}\n"
                f"-# Expedition #{exp.number}" + (f" · {who}" if who else ""))
        exp.history = (exp.history + [{"serial": exp.serial, "text": text}])[-5:]

    def summary_for(self, serial):
        return next((h["text"] for h in reversed(self.exp.history) if h["serial"] == serial), None)

    def start_expedition(self, now):
        number = (self.exp.number + 1) if self.exp else 1
        serial = (self.exp.serial + 1) if self.exp else number * 1000
        history, seen = [], {}
        if self.exp:
            seen = dict(self.exp.last_seen)  # keeps rooms sized to how busy the server has been
            outcome = {"victory": f"🏆 Expedition #{self.exp.number} was victorious",
                       "abandoned": f"🕸️ Expedition #{self.exp.number} was abandoned"}.get(
                self.exp.status, "🚪 left behind")
            self._record_room(outcome)
            history = self.exp.history
        self.exp = Expedition(number=number, started_at=now, room=None, last_activity_at=now, history=history,
                              last_seen=seen)
        self.exp.room = self._new_room(1, 1)
        self.exp.serial = max(serial, number * 1000)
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

        crowd = self.recent_players() ** CROWD_EXPONENT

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
                    size=round(o.progress * (1 + 0.2 * (floor - 1))), timer=o.timer * HAZARD_ACTIONS))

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

    # --- the actions anyone can see on the shared message --------------------
    def room_actions(self):
        """[(action_id, emoji, label)] for buttons."""
        if not self.exp or not self.exp.active or self.exp.room.cleared:
            return []
        out = []
        monsters = self.open_problems("monster")
        for p in monsters:
            out.append((f"attack:{p.pid}", "⚔️", f"Attack {p.name}"))
        if monsters:
            out.append(("guard", "🛡️", "Guard the room"))
        out.append(("heal", "🩹", "Patch up"))
        verbs = {"lock": ("pick", "🔓", "Pick the lock"), "trap": ("disarm", "✂️", "Disarm"),
                 "hazard": ("wrangle", "🤲", "Wrangle")}
        for p in self.exp.room.problems:
            if p.kind in verbs and not p.resolved:
                verb, emoji, label = verbs[p.kind]
                out.append((f"{verb}:{p.pid}", emoji, f"{label}: {p.name}"))
        return out

    # --- acting ----------------------------------------------------------------
    def act(self, user_id, name, action, now):
        """One whole turn: the action, then the room answers. Returns the actor's report."""
        exp = self.exp
        if not exp or not exp.active:
            return Result(False, "The workshop is resealing. The next expedition opens shortly.")
        player = self.player(user_id)
        if player is None:
            return Result(False, "Pick a starting weapon first.", needs_character=True)
        player.name = name
        if exp.room.cleared:
            return Result(False, "That room's already clear.")

        verb, _, arg = action.partition(":")
        target = self.problem(int(arg)) if arg.isdigit() else None
        problem = self._check(player, verb, target, now)
        if problem:
            return Result(False, problem)

        key = str(user_id)
        joined = user_id not in exp.members
        self.refresh(player, now)
        if joined or key not in exp.room.participants:
            if player.warmth < 1:
                self.store.save_player(player)
                return Result(False, self._too_cold(player, now))
            player.warmth -= 1
        self._turn = []
        news = player.news
        player.news = []
        if joined:
            exp.members.append(user_id)
            player.in_expedition = True
            player.hp = self.stats(player, now)["max_hp"]
            player.hp_at = now
            self._log(f"🚪 **{name}** joins the expedition.")
        exp.last_activity_at = now
        exp.last_seen[key] = now
        exp.room.seen[key] = now
        exp.room.participants[key] = exp.room.participants.get(key, 0) + 1
        player.deepest_floor = max(player.deepest_floor, exp.room.floor)

        message = getattr(self, f"_do_{verb}")(player, target, now)
        if player.user_id in exp.members:
            self._room_answers(player, target if verb in ("attack", "throw") else None, verb, now)
            self._check_death(player, "the workshop's horrors")
        self.store.save_player(player)
        if exp.active and not exp.room.cleared and not self.open_problems_required():
            self._clear_room(now)
        self._save()
        lines, self._turn = self._turn, None
        report = "\n".join(lines) or message
        if news:
            report = "📬 **While you were away:**\n" + "\n".join(f"- {n}" for n in news) + "\n\n" + report
        return Result(True, report)

    def _too_cold(self, player, now):
        wait = ch.next_warmth_in(self.content, player, now)
        mins = (wait or 0) // 60 + 1
        return (f"🥶 You're too cold to go on (Warmth 0). Warmth comes back 1 every 20 minutes "
                f"(next in about {mins} min), or drink a Hot Cocoa.")

    def _check(self, player, verb, target, now):
        s = self.stats(player, now)
        kinds = {"attack": "monster", "pick": "lock", "disarm": "trap", "wrangle": "hazard", "throw": "monster"}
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
                return "🩹 You need a flask in your off-hand to Patch Up. (Drink Eggnog from your bag to heal yourself.)"
            if not self._most_hurt(player, now):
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

    def _harmony_mult(self, player, now):
        return 1 + HARMONY_BONUS * self.harmony(player.user_id, now)

    def _do_attack(self, player, target, now, bonus=None):
        s = self.stats(player, now)
        mdef = self.content.monsters[target.ref]
        armor = mdef.armor + (self.exp.room.floor - 1) // 2
        lo, hi = s["damage"]
        mult = self._harmony_mult(player, now)
        hits = 2 if s["family"] == "dagger" else 1
        total, crit = 0, False
        for _ in range(hits):
            dmg = bonus if bonus is not None else self.rng.uniform(lo, hi) + s["damage_bonus"]
            if bonus is None and self.rng.random() * 100 < s["crit"]:
                dmg *= 2
                crit = True
            if s["family"] == "spear" and target.done == 0 and bonus is None:
                dmg *= 1.3
            total += max(1, round(dmg * mult - armor))
        target.done += total
        self._contribute(player, target)
        tune = " 🎶" if mult > 1 else ""
        parts = [f"⚔️ **{player.name}** hits {target.emoji} {target.name} for **{total}**"
                 + (" (crit!)" if crit else "") + tune]
        if bonus is None and self.rng.random() * 100 < s["stun"] and not target.boss:
            target.stunned = True
            parts.append("· 😵 stunned!")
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
        return f"You hit {target.name} for {total}."

    def _check_kill(self, problem):
        if not problem.resolved and problem.done >= self.need(problem):
            problem.resolved = True
            self._log(f"💥 {problem.emoji} **{problem.name}** is destroyed!")

    def _do_throw(self, player, target, now, item=None):
        return self._do_attack(player, target, now, bonus=self._floor_scale(18, 0.25))

    def _do_guard(self, player, target, now):
        self.exp.guard = {"uid": player.user_id, "until": now + GUARD_SECONDS}
        self._log(f"🛡️ **{player.name}** raises a shield wall over the room for "
                  f"{GUARD_SECONDS // 60} minutes.")
        return "You're guarding the room."

    def _most_hurt(self, healer, now):
        hurt = []
        for p in self.members():
            if p.user_id == healer.user_id:
                p = healer
            self.refresh(p, now)
            cap = self.stats(p, now)["max_hp"]
            if p.hp < cap:
                hurt.append((p.hp / cap, p))
        if not hurt and healer.user_id not in self.exp.members:
            cap = self.stats(healer, now)["max_hp"]
            return healer if healer.hp < cap else None
        return min(hurt, key=lambda t: t[0])[1] if hurt else None

    def _do_heal(self, player, target, now):
        patient = self._most_hurt(player, now)
        amount = round(self.stats(player, now)["heal"] * self._harmony_mult(player, now))
        if patient.user_id == player.user_id:
            patient = player
        cap = self.stats(patient, now)["max_hp"]
        healed = min(amount, cap - patient.hp)
        patient.hp += healed
        if patient is not player:
            away = str(patient.user_id) not in self.exp.room.seen or \
                now - self.exp.last_seen.get(str(patient.user_id), 0) >= PRESENT_SECONDS
            if away:
                ch.add_news(patient, f"🩹 {player.name} left you a bandage (+{healed} HP).")
                self._log(f"🩹 **{player.name}** leaves a bandage for **{patient.name}** (+{healed} HP).")
            else:
                self._log(f"🩹 **{player.name}** patches up **{patient.name}** (+{healed} HP).")
            self.store.save_player(patient)
        else:
            self._log(f"🩹 **{player.name}** patches themself up (+{healed} HP).")
        return f"You patched up {patient.name} for {healed}."

    def _skill(self, player, stat_names, now, lantern=False):
        s = self.stats(player, now)
        best = max(s[n] for n in stat_names)
        amount = self.rng.randint(2, 4) + max(0, best - ch.BASE_STAT) * 0.5
        if lantern and s["offhand"] == "lantern":
            amount *= 1.5
        return max(1, round(amount * self._harmony_mult(player, now)))

    def _do_pick(self, player, target, now):
        target.done += self._skill(player, ["wits"], now)
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._open_chest(target, now)
        else:
            self._log(f"🔓 **{player.name}** works the lock ({target.done}/{self.need(target)}).")
        return "You work at the lock."

    def _open_chest(self, chest, now):
        self._log(f"🧰 The **{chest.name}** springs open!")
        for key in chest.contrib:
            p = self.player(int(key))
            if p:
                self._reward_item(p, ch.roll_item(self.content, self.exp.room.floor, self.rng, bump=1,
                                                  consumables=False), now, source="the chest")
                self.store.save_player(p)

    def _do_disarm(self, player, target, now):
        s = self.stats(player, now)
        fail = DISARM_FAIL - max(0, s["wits"] - ch.BASE_STAT) * 2
        if s["offhand"] == "lantern":
            fail /= 2
        self._contribute(player, target)
        if self.rng.random() * 100 < fail:
            dmg = self._trap_damage(target, player, now)
            self._log(f"🔔 **{player.name}** fumbles the {target.name}! −{dmg} HP")
            return f"You set it off! −{dmg} HP."
        target.done += self._skill(player, ["wits"], now, lantern=True)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"✂️ **{player.name}** disarms the {target.emoji} {target.name}!")
        else:
            self._log(f"✂️ **{player.name}** works on the {target.name} ({target.done}/{self.need(target)}).")
        return "You work on the trap."

    def _do_wrangle(self, player, target, now):
        target.done += self._skill(player, ["might", "agility"], now)
        self._contribute(player, target)
        if target.done >= self.need(target):
            target.resolved = True
            self._log(f"🤲 **{player.name}** slams the lid on the {target.emoji} {target.name}!")
        else:
            self._log(f"🤲 **{player.name}** wrestles the {target.name} ({target.done}/{self.need(target)}).")
        return "You wrestle with it."

    def _trap_damage(self, trap, victim, now):
        lo, hi = self.content.obstacles[trap.ref].damage
        dmg = self._floor_scale(self.rng.randint(lo, hi), 0.25)
        if self.stats(victim, now)["offhand"] == "lantern":
            dmg /= 2
        dmg = max(1, round(dmg))
        victim.hp -= dmg
        return dmg

    # --- the room answers --------------------------------------------------
    def _room_answers(self, player, engaged, verb, now):
        """After any action: a monster strikes back, traps may catch you, hazards tick."""
        monsters = self.open_problems("monster")
        if monsters:
            m = engaged if engaged is not None and not engaged.resolved else None
            if m is None and self.rng.random() < OTHER_ANSWER_CHANCE:
                m = self.rng.choice(monsters)
            if m is not None:
                self._strike(m, player, now)
        if verb != "disarm":
            for trap in self.open_problems("trap"):
                if self.rng.random() < TRAP_CHANCE:
                    dmg = self._trap_damage(trap, player, now)
                    self._log(f"{trap.emoji} The {trap.name} catches **{player.name}**! −{dmg}")
        for hazard in self.open_problems("hazard"):
            hazard.timer -= 1
            if hazard.timer <= 0:
                hazard.resolved = hazard.failed = True
                lo, hi = self.content.obstacles[hazard.ref].damage
                caught = [player] + [p for p in self.members() if p.user_id != player.user_id
                                     and now - self.exp.room.seen.get(str(p.user_id), 0) < NEARBY_SECONDS]
                for p in caught:
                    p.hp -= max(1, round(self._floor_scale(self.rng.randint(lo, hi), 0.25)))
                    if p is not player:
                        self._check_death(p, f"the {hazard.name}")
                        self.store.save_player(p)
                names = ", ".join(f"**{p.name}**" for p in caught)
                self._log(f"💥 **POP!** The {hazard.emoji} {hazard.name} goes off on {names}!")
            elif hazard.timer <= 2:
                self._log(f"⚠️ The {hazard.emoji} {hazard.name} rattles: {hazard.timer} more "
                          f"action{'s' if hazard.timer != 1 else ''} until it goes off!")

    def _strike(self, monster, player, now):
        mdef = self.content.monsters[monster.ref]
        if monster.stunned:
            monster.stunned = False
            self._log(f"😵 {monster.emoji} {monster.name} is too dazed to strike back.")
            return
        s = self.stats(player, now)
        if self.rng.random() * 100 < s["dodge"]:
            self._log(f"{monster.emoji} {monster.name} {mdef.verb}, but **{player.name}** dodges.")
            return
        dmg = self._floor_scale(self.rng.randint(*mdef.damage), 0.25) * MONSTER_DAMAGE_SCALE
        guard = self.guard_info(now)
        note = ""
        if guard and guard["uid"] != player.user_id:
            owner = self.player(guard["uid"])
            if owner:
                self.refresh(owner, now)
                block = self.stats(owner, now)["block"] or 0.4
                soak = dmg * block
                taken = min(max(0, owner.hp - 1), max(0, round(soak - self.stats(owner, now)["armor"] * 0.5)))
                owner.hp -= taken
                dmg -= soak
                self.store.save_player(owner)
                note = f" ({owner.name}'s shield takes {round(soak)})"
        elif guard and guard["uid"] == player.user_id:
            dmg *= 1 - (s["block"] or 0.4)
            note = " (blocked)"
        dmg = max(1, round(dmg - s["armor"] * 0.5))
        player.hp -= dmg
        self._log(f"{monster.emoji} {monster.name} {mdef.verb}: **{player.name}** −{dmg}{note}")

    def _check_death(self, player, cause):
        if player.hp > 0 or player.user_id not in self.exp.members:
            return False
        lost = len([i for i in player.bag() if self.content.items[i.base].slot != "consumable"])
        player.items = [i for i in player.items
                        if i.location != "bag" or self.content.items[i.base].slot == "consumable"]
        coins = player.run_coins
        player.run_coins = 0
        player.deaths += 1
        player.in_expedition = False
        player.hp = ch.stats(self.content, player)["max_hp"]
        self.exp.members.remove(player.user_id)
        self.store.save_player(player)
        detail = f" (lost {lost} item{'s' if lost != 1 else ''} and {coins} coins)" if lost or coins else ""
        self._log(f"💀 **{player.name}** falls to {cause} and wakes in the infirmary{detail}.")
        return True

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
        self.refresh(player, now)
        if base.effect == "warmth":
            cap = self.stats(player, now)["warmth_max"]
            player.warmth = min(cap, player.warmth + base.amount)
            player.items.remove(item)
            self.store.save_player(player)
            return Result(True, f"☕ You drink the {base.name}. Warmth {player.warmth}/{cap}.")
        if not inside:
            return Result(False, "Save that for the dungeon.")
        if base.effect == "heal":
            cap = self.stats(player, now)["max_hp"]
            healed = min(cap - player.hp, base.amount)
            player.hp += healed
            player.items.remove(item)
            self.store.save_player(player)
            self._log(f"🥛 **{player.name}** drinks {base.name} (+{healed} HP).")
            self._save()
            return Result(True, f"🥛 You drink the {base.name}: +{healed} HP ({player.hp}/{cap}).")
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

    # --- time --------------------------------------------------------------
    def tick(self, now):
        """Housekeeping only: nothing in a room happens without someone acting.
        Abandons a forgotten expedition and opens the next one after an ending."""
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
        if now - exp.last_activity_at >= IDLE_RESET_SECONDS:
            self._end("abandoned", now)
            return True
        return False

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
        for key, actions in room.participants.items():
            p = self.player(int(key))
            if not p:
                continue
            inside = p.user_id in exp.members
            here = inside and now - exp.last_seen.get(key, 0) < PRESENT_SECONDS
            s = self.stats(p, now)
            factor = self.reward_factor(p)
            xp = round(xp_pool * (0.5 + 0.5 * actions / best) * (1 + s["xp"] / 100) * factor)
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
                                                         bump=1 if room.boss else 0), now, source=None)
                if item:
                    got += f", {ch.item_label(self.content, item)}"
            if factor < 1:
                got += " (veteran: reduced rewards)"
            lines.append(f"**{p.name}**: {got}")
            if levels:
                lines.append(f"🎉 **{p.name}** reached **level {p.level}**!")
            if not here:
                ch.add_news(p, f"✨ {self.room_def().name} was cleared. Your share: {got}."
                            + (f" You reached level {p.level}!" if levels else ""))
            self.store.save_player(p)
        for p in self.members():  # everyone inside catches their breath
            self.refresh(p, now)
            cap = self.stats(p, now)["max_hp"]
            p.hp = min(cap, p.hp + round(cap * CLEAR_HEAL))
            self.store.save_player(p)
        self._log("✨ **Room cleared!** " + " · ".join(lines))
        if room.boss:
            self._victory(now)
        else:
            self._advance(now)

    def _reward_item(self, player, item, now, source):
        """An item for someone who helped: into their bag if they're inside, else their stash."""
        label = ch.item_label(self.content, item)
        inside = player.user_id in self.exp.members
        where = player.bag() if inside else player.stash()
        cap = self.stats(player, now)["bag"] if inside else ch.STASH_SIZE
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
            if not inside:
                ch.add_news(player, f"🎁 Your share of {source}: {label} (sent to your stash).")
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
        carried = exp.feed[-2:]
        self._record_room("✅ cleared")
        exp.room = room
        exp.serial += 1
        exp.guard = {}
        rdef = self.room_def()
        where = f"down to **floor {room.floor}**" if room.number == 1 else "deeper"
        exp.feed = carried
        self._log(f"➡️ The way opens {where}: **{rdef.name}**.")
        if room.boss:
            self._log("🥁 Something enormous stands at attention…")
            self.notices.append(f"🥁 The expedition has reached **{rdef.name}**. Something enormous waits.")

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
        return Result(True, f"🏠 You made it back to town{banked}.")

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
        helpers = [self.player(int(k)) for k in exp.room.participants]
        names = [p.name for p in helpers if p]
        for p in self.members():
            p.run_coins += VICTORY_COINS * floor
            banked = self._bank(p)
            if now - exp.last_seen.get(str(p.user_id), 0) >= PRESENT_SECONDS:
                ch.add_news(p, f"🏆 Expedition #{exp.number} won while you were away! "
                               f"You were carried home{banked}.")
            self.store.save_player(p)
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
        self._log("🕸️ The workshop has gone quiet. Everyone still inside was carried home.")
        self._save()
