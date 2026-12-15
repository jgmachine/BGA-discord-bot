"""Loads the dungeon's YAML content into simple, read-only definitions."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONTENT_DIR = Path(__file__).resolve().parent.parent / "content"
ART_DIR = Path(__file__).resolve().parent.parent / "art"

SLOTS = ("weapon", "offhand", "armor", "trinket", "consumable")
EQUIP_SLOTS = ("weapon", "offhand", "armor", "trinket1", "trinket2")
FAMILIES = {"dagger", "hammer", "whip", "spear", "tome", "shield", "lantern", "flask"}
DAMAGE_TYPES = ("slash", "pierce", "crush", "flame")
EFFECTS = ("bleed", "daze", "blind", "tangle")
MOD_KEYS = {"might", "agility", "wits", "vitality", "damage", "armor", "hp", "crit", "dodge",
            "heal", "coins", "xp", "loot", "warmth", "stun", "bag", "aim"}
POWERS = {"flinch", "sure-hands", "reveal", "keep-half", "crush-heal"}
ROOM_KINDS = ("fight", "elite", "treasure", "hearth", "odd", "boss")
# What a monster can plan to do next round (its intent), and how often by default.
INTENTS = ("single", "sweep", "windup", "shield", "summon")
DEFAULT_INTENTS = {"single": 55, "sweep": 15, "windup": 15, "shield": 15}
TWIST_KEYS = {"name", "emoji", "text", "aim", "flame", "monster_damage", "monster_hp", "loot", "coins", "xp",
              "candle", "hearth", "relight", "rooms", "lantern_aim"}


@dataclass(frozen=True)
class MonsterDef:
    id: str
    name: str
    emoji: str
    floors: tuple
    weight: int
    hp: int
    damage: tuple
    armor: int
    xp: int
    verb: str
    art: str
    flavor: str
    boss: bool = False
    elite: bool = False      # only shows up in 💀 elite rooms
    material: str = None     # materials.yaml: what it's weak to and resists
    evasion: int = 0         # % off everyone's chance to hit it
    inflicts: dict = field(default_factory=dict)  # effect -> % chance per hit
    intents: dict = field(default_factory=dict)   # intent -> weight (default DEFAULT_INTENTS)


@dataclass(frozen=True)
class MaterialDef:
    id: str
    name: str
    weak: str = None
    resist: str = None


@dataclass(frozen=True)
class ObstacleDef:
    id: str
    kind: str  # lock | trap | hazard
    name: str
    emoji: str
    floors: tuple
    weight: int
    progress: int
    xp: int
    art: str
    flavor: str
    damage: tuple = (0, 0)
    timer: int = 0


@dataclass(frozen=True)
class ItemDef:
    id: str
    name: str
    slot: str
    value: int
    weight: int
    floors: tuple
    flavor: str
    family: str = None
    damage: tuple = None
    dtype: str = None   # damage type, when it isn't the family's usual one
    mods: dict = field(default_factory=dict)
    aura: dict = field(default_factory=dict)  # bonuses for the whole party
    block: float = 0.0
    effect: str = None
    amount: int = 0
    starter: bool = False
    unique: bool = False   # one of a kind, with a power; never a random drop
    power: str = None


@dataclass(frozen=True)
class AffixDef:
    id: str
    name: str
    kind: str  # prefix | suffix
    slots: tuple
    mods: dict


@dataclass(frozen=True)
class RoomDef:
    id: str
    name: str
    art: str
    flavor: str
    zone: str


@dataclass(frozen=True)
class FloorDef:
    number: int
    zone: str
    rooms: int
    level: int = 1   # the level this floor is meant for (veterans earn less far above it)
    party: int = 1   # the fewest adventurers it's built for
    boss: str = None
    boss_room: str = None
    bosses: tuple = ()  # the last floor's boss is one of these, each run


@dataclass
class Content:
    monsters: dict
    obstacles: dict
    items: dict
    affixes: dict
    zones: dict    # zone id -> {"name", "art", "rooms": [room ids], "boss_rooms": [ids]}
    rooms: dict    # room id -> RoomDef (normal and boss rooms)
    floors: dict   # number -> FloorDef
    town: dict
    materials: dict = field(default_factory=dict)  # id -> MaterialDef
    twists: dict = field(default_factory=dict)     # id -> dict (twists.yaml)

    @property
    def last_floor(self):
        return max(self.floors)

    def starters(self):
        return [i for i in self.items.values() if i.starter]

    def art_names(self):
        """Every art name the content refers to."""
        names = {m.art for m in self.monsters.values()}
        names |= {o.art for o in self.obstacles.values()}
        names |= {r.art for r in self.rooms.values()}
        names |= {z["art"] for z in self.zones.values()}
        names.add(self.town["art"])
        return names


def _load(name, base):
    return yaml.safe_load((base / name).read_text()) or {}


def load_content(base=CONTENT_DIR):
    monsters = {
        mid: MonsterDef(id=mid, floors=tuple(m.pop("floors")), damage=tuple(m.pop("damage")),
                        inflicts=dict(m.pop("inflicts", None) or {}),
                        intents=dict(m.pop("intents", None) or DEFAULT_INTENTS), **m)
        for mid, m in _load("monsters.yaml", base).items()
    }
    materials = {mid: MaterialDef(id=mid, **m) for mid, m in _load("materials.yaml", base).items()}
    obstacles = {}
    for oid, o in _load("obstacles.yaml", base).items():
        o["floors"] = tuple(o["floors"])
        o["damage"] = tuple(o.get("damage", (0, 0)))
        obstacles[oid] = ObstacleDef(id=oid, **o)
    items = {}
    for iid, i in _load("items.yaml", base).items():
        i["floors"] = tuple(i["floors"])
        if "damage" in i:
            i["damage"] = tuple(i["damage"])
        i["mods"] = dict(i.get("mods") or {})
        i["aura"] = dict(i.get("aura") or {})
        items[iid] = ItemDef(id=iid, **i)
    affixes = {}
    for kind, group in _load("affixes.yaml", base).items():
        for aid, a in group.items():
            affixes[aid] = AffixDef(id=aid, name=a["name"],
                                    kind="prefix" if kind == "prefixes" else "suffix",
                                    slots=tuple(a["slots"]), mods=dict(a["mods"]))
    world = _load("world.yaml", base)
    zones, rooms = {}, {}
    for zid, z in world["zones"].items():
        zones[zid] = {"name": z["name"], "art": z["art"],
                      "rooms": list(z["rooms"]), "boss_rooms": list(z.get("boss_rooms", {}))}
        for rid, r in {**z["rooms"], **z.get("boss_rooms", {})}.items():
            rooms[rid] = RoomDef(id=rid, zone=zid, **r)
    floors = {}
    for n, f in world["floors"].items():
        f = dict(f)
        f["bosses"] = tuple(f.get("bosses") or ([f["boss"]] if f.get("boss") else []))
        f["boss"] = f["bosses"][0] if f["bosses"] else None
        floors[int(n)] = FloorDef(number=int(n), **f)
    twists = {tid: dict(tw) for tid, tw in _load("twists.yaml", base).items()}
    return Content(monsters=monsters, obstacles=obstacles, items=items, affixes=affixes,
                   zones=zones, rooms=rooms, floors=floors, town=world["town"], materials=materials,
                   twists=twists)


def validate(content):
    """Problems with the content, as a list of strings (empty means fine)."""
    problems = []
    for m in content.monsters.values():
        if not set(m.floors) <= set(content.floors):
            problems.append(f"monster {m.id}: floors {m.floors} not all defined")
        if m.damage[0] > m.damage[1] or m.hp <= 0:
            problems.append(f"monster {m.id}: bad hp/damage")
        if m.material not in content.materials:
            problems.append(f"monster {m.id}: unknown material {m.material}")
        if not set(m.inflicts) <= set(EFFECTS):
            problems.append(f"monster {m.id}: unknown effects {set(m.inflicts) - set(EFFECTS)}")
        if not set(m.intents) <= set(INTENTS) or not any(m.intents.get(k) for k in ("single", "sweep")):
            problems.append(f"monster {m.id}: intents must be from {INTENTS} and include single or sweep")
    for mat in content.materials.values():
        if not {mat.weak, mat.resist} <= set(DAMAGE_TYPES) or mat.weak == mat.resist:
            problems.append(f"material {mat.id}: bad weak/resist")
    for o in content.obstacles.values():
        if o.kind not in ("lock", "trap", "hazard", "odd"):
            problems.append(f"obstacle {o.id}: unknown kind {o.kind}")
        if o.kind == "hazard" and o.timer < 1:
            problems.append(f"obstacle {o.id}: hazard needs a timer")
    for i in content.items.values():
        if i.slot not in SLOTS:
            problems.append(f"item {i.id}: unknown slot {i.slot}")
        if i.slot == "weapon" and (i.family not in FAMILIES or not i.damage):
            problems.append(f"item {i.id}: weapons need a family and damage")
        if i.dtype and i.dtype not in DAMAGE_TYPES:
            problems.append(f"item {i.id}: unknown damage type {i.dtype}")
        if i.slot == "offhand" and i.family not in ("shield", "lantern", "flask"):
            problems.append(f"item {i.id}: off-hands need a shield/lantern/flask family")
        if i.slot == "consumable" and i.effect not in ("heal", "warmth", "throw"):
            problems.append(f"item {i.id}: unknown consumable effect {i.effect}")
        if not set(i.mods) <= MOD_KEYS:
            problems.append(f"item {i.id}: unknown mods {set(i.mods) - MOD_KEYS}")
        if not set(i.aura) <= MOD_KEYS - {"bag", "warmth"}:
            problems.append(f"item {i.id}: unsupported aura {set(i.aura)}")
    for a in content.affixes.values():
        if not set(a.mods) <= MOD_KEYS:
            problems.append(f"affix {a.id}: unknown mods {set(a.mods) - MOD_KEYS}")
        if not set(a.slots) <= set(SLOTS):
            problems.append(f"affix {a.id}: unknown slots")
    for f in content.floors.values():
        if f.zone not in content.zones:
            problems.append(f"floor {f.number}: unknown zone {f.zone}")
        for b in f.bosses:
            if b not in content.monsters or not content.monsters[b].boss:
                problems.append(f"floor {f.number}: unknown boss {b}")
        if f.boss_room and f.boss_room not in content.rooms:
            problems.append(f"floor {f.number}: unknown boss room {f.boss_room}")
        if not any(f.number in m.floors and not m.boss and m.weight for m in content.monsters.values()):
            problems.append(f"floor {f.number}: no monsters")
    for i in content.items.values():
        if i.power and i.power not in POWERS:
            problems.append(f"item {i.id}: unknown power {i.power}")
        if i.power and not i.unique:
            problems.append(f"item {i.id}: only uniques have powers")
    for tid, tw in content.twists.items():
        if not set(tw) <= TWIST_KEYS or not {"name", "emoji", "text"} <= set(tw):
            problems.append(f"twist {tid}: bad keys {set(tw) - TWIST_KEYS}")
        if not set(tw.get("rooms", {})) <= set(ROOM_KINDS):
            problems.append(f"twist {tid}: unknown room kinds")
    if not content.starters():
        problems.append("no starter weapons")
    return problems
