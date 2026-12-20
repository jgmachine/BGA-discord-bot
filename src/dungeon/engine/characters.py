"""Adventurers and their gear: stats, item rolls and leveling.

Small numbers that grow fast: a new adventurer has 10 HP and low stats, levels up
within a fight or two, and spends 3 points a level. Each stat has a job:
- Might: hammers and spears hit harder and truer; wrangling hazards.
- Agility: daggers and whips; dodging and critical hits; disarming traps.
- Wits: tomes (spells); bandaging; picking locks.
- Vitality: HP.
"""
import math
from dataclasses import asdict, dataclass, field

from .content import EQUIP_SLOTS

# --- tuning ------------------------------------------------------------------
BASE_STAT = 3
POINTS_PER_LEVEL = 3
LEVEL_CAP = 20
BASE_HP = 4                   # + Vitality x 2: a new adventurer has 10 HP
HP_PER_VITALITY = 2
HP_PER_LEVEL = 1
BASE_ACCURACY = 75            # % to hit an average foe; +3 per point of your weapon's stat
XP_PER_LEVEL = 25             # level n -> n+1 takes this x n
BASE_WARMTH = 10
WARMTH_REGEN_SECONDS = 20 * 60
REST_FULL_SECONDS = 60 * 60   # resting brings HP from 0 to full in this long
NEWS_KEEP = 10                # "since you last looked" notes kept per player
BASE_BAG = 8
STASH_SIZE = 60
STARTING_KIT = ("elf-apron", "eggnog", "eggnog")

RARITIES = ("common", "uncommon", "rare", "legendary", "unique")
RARITY_WEIGHTS = (62, 27, 9, 2, 0)   # uniques never roll: they're found (roll_unique)
RARITY_EMOJI = {"common": "⚪", "uncommon": "🟢", "rare": "🔵", "legendary": "🟠", "unique": "🟣"}
RARITY_VALUE = {"common": 1, "uncommon": 2, "rare": 4, "legendary": 10, "unique": 6}
LEGENDARY_BOOST = 1.5
SCALING_MODS = {"might", "agility", "wits", "vitality", "damage", "armor", "hp", "heal"}

# Weapon family -> the stat that powers it.
FAMILY_STAT = {"dagger": "agility", "hammer": "might", "whip": "agility",
               "spear": "might", "tome": "wits", None: "might"}
# Weapon family -> the kind of damage it does (an item can override it).
FAMILY_TYPE = {"dagger": "slash", "whip": "slash", "spear": "pierce", "hammer": "crush",
               "tome": "flame", None: "crush"}
# ⚡ Special moves: one per weapon family. cost in stamina; target: aimed at one monster.
STAMINA_MAX = 3
SPECIALS = {
    "hammer": dict(id="smash", name="Smash", emoji="🔨", cost=2, target=True,
                   text="+50% damage and better aim, and it stuns: the target loses its next move "
                        "(a boss only loses a wind-up)."),
    "dagger": dict(id="gap", name="Find the Gap", emoji="🗡️", cost=2, target=True,
                   text="Never misses. Triple damage on something winding up a big hit, half again otherwise."),
    "whip": dict(id="lash", name="Lash Them All", emoji="〰️", cost=3, target=False,
                 text="Hits every monster in the room."),
    "spear": dict(id="impale", name="Impale", emoji="🪡", cost=2, target=True,
                  text="+50% damage, straight through armor and a curled-up guard."),
    "tome": dict(id="recite", name="Recite", emoji="📖", cost=2, target=False,
                 text="Sets every monster on fire and reads out their weak spots."),
    None: dict(id="haymaker", name="Haymaker", emoji="👊", cost=2, target=True,
               text="Double damage, with better aim."),
}

DAMAGE_TYPES = {"slash": ("🔪", "slashing"), "pierce": ("🪡", "piercing"),
                "crush": ("🔨", "crushing"), "flame": ("🔥", "flame")}
UNARMED_DAMAGE = (1, 2)


@dataclass
class Item:
    id: int
    base: str
    rarity: str = "common"
    ilvl: int = 1
    prefix: str = None
    suffix: str = None
    location: str = "stash"  # stash | bag | weapon | offhand | armor | trinket1 | trinket2

    @property
    def equipped(self):
        return self.location in EQUIP_SLOTS


@dataclass
class Player:
    user_id: int
    name: str
    level: int = 1
    xp: int = 0
    might: int = BASE_STAT
    agility: int = BASE_STAT
    wits: int = BASE_STAT
    vitality: int = BASE_STAT
    points: int = 0
    coins: int = 0          # banked, safe
    run_coins: int = 0      # carried this expedition, lost on death
    warmth: int = BASE_WARMTH
    warmth_at: float = 0.0  # when warmth was last brought up to date
    hp: int = 0
    hp_at: float = 0.0      # when HP was last brought up to date (it rests back over time)
    in_expedition: bool = False
    next_item_id: int = 1
    items: list = field(default_factory=list)
    deaths: int = 0
    rooms_cleared: int = 0
    deepest_floor: int = 0
    news: list = field(default_factory=list)  # "since you last looked" notes, shown on the next visit
    tally: dict = field(default_factory=dict)  # rounds fought, damage dealt/taken since you last looked
    recover_until: float = 0.0  # in the infirmary until then (after falling)
    effects: dict = field(default_factory=dict)  # bleed/daze/blind/tangle -> rounds left
    stamina: int = 0            # ⚡ for special moves, on a run: +1 a round you act, up to STAMINA_MAX
    look: dict = field(default_factory=dict)  # their puppet (see src/dungeon/avatar.py); {} = not made yet
    hats: list = field(default_factory=list)  # hats they've found, to wear in the 🎨 Look panel

    career: dict = field(default_factory=dict)  # personal totals since the record book was introduced
    stance: str = "balanced"
    helpers: dict = field(default_factory=dict)  # recent teammates eligible for a thank-you
    journal: list = field(default_factory=list)  # latest personal recap, kept between panel edits

    # -- serialization --
    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["items"] = [Item(**i) for i in data.get("items", [])]
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    # -- item helpers --
    def item(self, item_id):
        return next((i for i in self.items if i.id == item_id), None)

    def equipped(self, slot):
        return next((i for i in self.items if i.location == slot), None)

    def bag(self):
        return [i for i in self.items if i.location == "bag"]

    def stash(self):
        return [i for i in self.items if i.location == "stash"]

    def add_item(self, item):
        item.id = self.next_item_id
        self.next_item_id += 1
        self.items.append(item)
        return item


# --- items -------------------------------------------------------------------

def item_mods(content, item):
    """All stat bonuses an item gives, scaled for its level and rarity."""
    base = content.items[item.base]
    mods = dict(base.mods)
    for affix_id in (item.prefix, item.suffix):
        if affix_id:
            for k, v in content.affixes[affix_id].mods.items():
                mods[k] = mods.get(k, 0) + v
    level_scale = 1 + 0.25 * (item.ilvl - 1)
    boost = LEGENDARY_BOOST if item.rarity == "legendary" else 1
    out = {}
    for k, v in mods.items():
        if v > 0 and k in SCALING_MODS:
            v = math.floor(v * level_scale * boost + 0.5)
        elif v > 0 and item.rarity == "legendary":
            v = math.floor(v * boost + 0.5)
        out[k] = v
    return out


def item_auras(content, item):
    """Party-wide bonuses an item gives, scaled like its other bonuses."""
    aura = content.items[item.base].aura
    if not aura:
        return {}
    level_scale = 1 + 0.25 * (item.ilvl - 1)
    boost = LEGENDARY_BOOST if item.rarity == "legendary" else 1
    return {k: math.floor(v * (level_scale if k in SCALING_MODS else 1) * boost + 0.5)
            for k, v in aura.items()}


def weapon_damage(content, item):
    """(low, high) damage for a weapon item, or unarmed damage."""
    if item is None:
        return UNARMED_DAMAGE
    lo, hi = content.items[item.base].damage
    scale = (1 + 0.15 * (item.ilvl - 1)) * (1.3 if item.rarity == "legendary" else 1)
    return max(1, round(lo * scale)), max(1, round(hi * scale))


def item_name(content, item):
    parts = []
    if item.prefix:
        parts.append(content.affixes[item.prefix].name)
    parts.append(content.items[item.base].name)
    if item.suffix:
        parts.append(content.affixes[item.suffix].name)
    return " ".join(parts)


def item_label(content, item):
    """'🔵 Sharp Candy Cane Shiv of Haste'"""
    return f"{RARITY_EMOJI[item.rarity]} {item_name(content, item)}"


MOD_LABELS = {"might": "Might", "agility": "Agility", "wits": "Wits", "vitality": "Vitality",
              "damage": "dmg", "armor": "armor", "hp": "HP", "crit": "% crit", "dodge": "% dodge",
              "heal": "healing", "coins": "% coins", "xp": "% XP", "loot": "% loot",
              "warmth": "max Warmth", "stun": "% stun", "bag": "bag slots", "aim": "% to hit"}


def item_summary(content, item):
    """Short stat line: '3–5 dmg · +2 Might · +5% crit'"""
    base = content.items[item.base]
    parts = []
    if base.slot == "weapon":
        lo, hi = weapon_damage(content, item)
        emoji, _ = DAMAGE_TYPES[base.dtype or FAMILY_TYPE[base.family]]
        parts.append(f"{base.family} {emoji} {lo}–{hi} dmg")
    elif base.slot == "offhand":
        parts.append(base.family)
    elif base.slot == "consumable":
        verb = {"heal": "heals", "warmth": "+Warmth", "throw": "throw for"}[base.effect]
        return f"{verb} {base.amount}"
    if base.block:
        parts.append(f"blocks {int(base.block * 100)}%")
    for k, v in item_mods(content, item).items():
        label = MOD_LABELS[k]
        sign = "+" if v > 0 else "−"
        parts.append(f"{sign}{abs(v)}{label}" if label.startswith("%") else f"{sign}{abs(v)} {label}")
    for k, v in item_auras(content, item).items():
        label = MOD_LABELS[k]
        parts.append(f"party +{v}{label}" if label.startswith("%") else f"party +{v} {label}")
    if base.power:
        parts.append(POWER_TEXT[base.power])
    return " · ".join(parts)


def item_value(content, item):
    """Coins from salvaging an item."""
    base = content.items[item.base]
    return max(1, base.value * RARITY_VALUE[item.rarity] * item.ilvl // 2)


def roll_rarity(rng, bump=0):
    """bump > 0 rolls that many extra times and keeps the best (chests)."""
    best = 0
    for _ in range(1 + bump):
        best = max(best, RARITIES.index(rng.choices(RARITIES, weights=RARITY_WEIGHTS)[0]))
    return RARITIES[best]


def roll_item(content, floor, rng, bump=0, consumables=True):
    pool = [i for i in content.items.values()
            if floor in i.floors and not i.unique and (consumables or i.slot != "consumable")]
    base = rng.choices(pool, weights=[i.weight for i in pool])[0]
    if base.slot == "consumable":
        return Item(id=0, base=base.id, ilvl=floor, location="bag")
    rarity = roll_rarity(rng, bump)
    item = Item(id=0, base=base.id, rarity=rarity, ilvl=floor, location="bag")
    want = {"common": (), "uncommon": (rng.choice(("prefix", "suffix")),),
            "rare": ("prefix", "suffix"), "legendary": ("prefix", "suffix")}[rarity]
    for kind in want:
        options = [a.id for a in content.affixes.values()
                   if a.kind == kind and base.slot in a.slots]
        if options:
            setattr(item, kind, rng.choice(options))
    return item


POWER_TEXT = {  # a unique's power, in a few words (the item's flavor tells the rest)
    "flinch": "✴️ hits can make foes flinch",
    "sure-hands": "✴️ disarms never misfire, twice as fast",
    "reveal": "✴️ shows weak spots",
    "keep-half": "✴️ keep half your bag if you fall",
    "crush-heal": "✴️ crushing hits heal you",
}


def roll_unique(content, player, floor, rng):
    """A unique this player doesn't have yet, or None when they've found them all."""
    owned = {i.base for i in player.items}
    pool = [i for i in content.items.values() if i.unique and i.id not in owned]
    if not pool:
        return None
    base = rng.choices(pool, weights=[i.weight for i in pool])[0]
    return Item(id=0, base=base.id, rarity="unique", ilvl=floor, location="bag")


def has_power(content, player, power):
    return any(i.equipped and content.items[i.base].power == power for i in player.items)


# --- derived stats -----------------------------------------------------------

def outfit(content, player):
    """Snapshot the art keys while we still know what the player wore."""
    return {i.location: (i.base, content.items[i.base].family or i.location)
            for i in player.items if i.location in ("weapon", "armor", "offhand")}


def stats(content, player, auras=None):
    """Everything combat needs, with gear (and party auras, inside the dungeon) included."""
    mods = dict(auras or {})
    for item in player.items:
        if item.equipped:
            for k, v in item_mods(content, item).items():
                mods[k] = mods.get(k, 0) + v
    s = {k: getattr(player, k) + mods.get(k, 0) for k in ("might", "agility", "wits", "vitality")}
    weapon = player.equipped("weapon")
    offhand = player.equipped("offhand")
    family = content.items[weapon.base].family if weapon else None
    off_family = content.items[offhand.base].family if offhand else None
    wbase = content.items[weapon.base] if weapon else None
    main = s[FAMILY_STAT[family]] - BASE_STAT  # points in your weapon's stat
    agi = s["agility"] - BASE_STAT
    s.update(
        max_hp=max(1, BASE_HP + HP_PER_VITALITY * s["vitality"]
                   + HP_PER_LEVEL * (player.level - 1) + mods.get("hp", 0)),
        armor=max(0, mods.get("armor", 0)),
        damage=weapon_damage(content, weapon),
        damage_bonus=max(0.0, main * 0.5) + mods.get("damage", 0),
        dtype=(wbase.dtype if wbase and wbase.dtype else FAMILY_TYPE[family]),
        accuracy=BASE_ACCURACY + 3 * main + mods.get("aim", 0),
        family=family,
        offhand=off_family,
        block=content.items[offhand.base].block if offhand else 0.0,
        crit=max(0, min(40, 4 + 2 * agi + mods.get("crit", 0))),
        dodge=max(0, min(40, 5 + 3 * agi + mods.get("dodge", 0))),
        stun=mods.get("stun", 0) + (25 if family == "hammer" else 0),
        heal=3 + max(0, s["wits"] - BASE_STAT) * 0.6 + mods.get("heal", 0),
        coins=mods.get("coins", 0),
        xp=mods.get("xp", 0),
        loot=mods.get("loot", 0),
        warmth_max=BASE_WARMTH + s["vitality"] // 2 - 2 + mods.get("warmth", 0),
        bag=BASE_BAG + mods.get("bag", 0),
    )
    return s


# --- progression -------------------------------------------------------------

def xp_to_next(level):
    return XP_PER_LEVEL * level


def grant_xp(player, amount):
    """Add XP; returns the levels gained (each gives stat points)."""
    gained = 0
    player.xp += amount
    while player.level < LEVEL_CAP and player.xp >= xp_to_next(player.level):
        player.xp -= xp_to_next(player.level)
        player.level += 1
        player.points += POINTS_PER_LEVEL
        gained += 1
    if player.level >= LEVEL_CAP:
        player.xp = 0
    return gained


def update_warmth(content, player, now):
    """Bring Warmth up to date with regeneration since warmth_at."""
    cap = stats(content, player)["warmth_max"]
    if player.warmth >= cap or not player.warmth_at:
        player.warmth = min(player.warmth, cap) if player.warmth_at else cap
        player.warmth_at = now
        return player.warmth
    gained = int((now - player.warmth_at) // WARMTH_REGEN_SECONDS)
    if gained:
        player.warmth = min(cap, player.warmth + gained)
        player.warmth_at = now if player.warmth >= cap else player.warmth_at + gained * WARMTH_REGEN_SECONDS
    return player.warmth


def rest(player, max_hp, now):
    """Bring HP up to date: it comes back steadily over time, in the dungeon or out."""
    if not player.hp_at or player.hp >= max_hp:
        player.hp = min(player.hp, max_hp) if player.hp_at else player.hp
        player.hp_at = now
        return player.hp
    gained = int((now - player.hp_at) * max_hp / REST_FULL_SECONDS)
    if gained:
        player.hp = min(max_hp, player.hp + gained)
        player.hp_at = now
    return player.hp


# Hats: found on runs, then worn on your puppet. Looks only, no stats.
HATS = {"santa": "🎅 Santa hat", "wizard": "🧙 Wizard hat", "tophat": "🎩 Top hat",
        "crown": "👑 Crown", "grad": "🎓 Scholar's cap", "cap": "🧢 Cap", "helmet": "🪖 Helmet",
        "rescue": "⛑️ Rescue helmet", "sunhat": "👒 Sun hat"}


def add_news(player, line):
    player.news = (player.news + [line])[-NEWS_KEEP:]


def next_warmth_in(content, player, now):
    """Seconds until the next point of Warmth, or None when full."""
    if player.warmth >= stats(content, player)["warmth_max"]:
        return None
    return max(0, int(player.warmth_at + WARMTH_REGEN_SECONDS - now))


def new_player(content, user_id, name, starter, now):
    player = Player(user_id=user_id, name=name, warmth_at=now, hp_at=now)
    player.add_item(Item(id=0, base=starter, location="weapon"))
    for base in STARTING_KIT:
        slot = content.items[base].slot
        player.add_item(Item(id=0, base=base, location=slot if slot == "armor" else "bag"))
    player.warmth = stats(content, player)["warmth_max"]
    player.hp = stats(content, player)["max_hp"]
    return player


SLOT_NAMES = {"weapon": "Main hand", "offhand": "Off hand", "armor": "Armor",
              "trinket1": "Trinket I", "trinket2": "Trinket II"}
STORES = {"bag": "Pack", "stash": "Stash"}


def fits(content, item):
    slot = content.items[item.base].slot
    if slot == "trinket":
        return ("trinket1", "trinket2")
    return (slot,) if slot in EQUIP_SLOTS else ()


def move_item(content, player, item, destination, *, inside=False):
    """Move or swap one item. Check the resulting capacity before changing either location."""
    source = item.location
    if player.item(item.id) is not item or source == destination:
        return False, "That item has moved. Choose it again."
    if inside and "stash" in (source, destination):
        return False, "Your stash is in town."
    if destination in STORES:
        old = None
    elif destination in fits(content, item) and source in STORES:
        old = player.equipped(destination)
    else:
        return False, "That item doesn't fit there."
    # A full pack can swap pieces one for one. Legacy overfull packs may still unload.
    used = len(player.bag())
    occupied = used + int(destination == "bag") - int(source == "bag" and old is None)
    previous = stats(content, player)["bag"]
    capacity = previous
    if item.equipped:
        capacity -= item_mods(content, item).get("bag", 0)
    if destination in EQUIP_SLOTS:
        capacity += item_mods(content, item).get("bag", 0)
    if old:
        capacity -= item_mods(content, old).get("bag", 0)
    if occupied > capacity and (occupied > used or capacity < previous):
        needed = occupied - capacity
        return False, f"Free {needed} pack slot{'s' if needed != 1 else ''} first. This would leave {occupied}/{capacity}."
    if destination == "stash" and len(player.stash()) >= STASH_SIZE:
        return False, "Your stash is full."
    if old:
        old.location = source
    item.location = destination
    label = item_name(content, item)
    if destination in STORES:
        return True, f"Moved **{label}** to your {STORES[destination].lower()}."
    swapped = f" {item_name(content, old)} returned to your {STORES[source].lower()}." if old else ""
    return True, f"Equipped **{label}** in {SLOT_NAMES[destination]}.{swapped}"


def equip(content, player, item):
    """Auto-select an empty compatible slot for callers without the slot picker."""
    slots = fits(content, item)
    if not slots:
        return "You can't equip that."
    slot = next((s for s in slots if not player.equipped(s)), slots[0])
    ok, note = move_item(content, player, item, slot, inside=player.in_expedition)
    if ok:
        player.hp = min(player.hp, stats(content, player)["max_hp"])
    return note


def spend_point(player, stat):
    if player.points <= 0 or stat not in ("might", "agility", "wits", "vitality"):
        return False
    setattr(player, stat, getattr(player, stat) + 1)
    player.points -= 1
    if stat == "vitality":
        player.hp += HP_PER_VITALITY
    return True
