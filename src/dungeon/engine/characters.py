"""Adventurers and their gear: stats, item rolls, leveling and Warmth."""
import math
from dataclasses import asdict, dataclass, field

from .content import EQUIP_SLOTS

# --- tuning ------------------------------------------------------------------
BASE_STAT = 5
POINTS_PER_LEVEL = 3
LEVEL_CAP = 20
BASE_HP = 20
HP_PER_VITALITY = 4
HP_PER_LEVEL = 2
BASE_WARMTH = 10
WARMTH_REGEN_SECONDS = 20 * 60
REST_FULL_SECONDS = 60 * 60   # resting brings HP from 0 to full in this long
NEWS_KEEP = 10                # "since you last looked" notes kept per player
BASE_BAG = 8
STASH_SIZE = 60
STARTING_KIT = ("elf-apron", "eggnog", "eggnog")

RARITIES = ("common", "uncommon", "rare", "legendary")
RARITY_WEIGHTS = (62, 27, 9, 2)
RARITY_EMOJI = {"common": "⚪", "uncommon": "🟢", "rare": "🔵", "legendary": "🟠"}
RARITY_VALUE = {"common": 1, "uncommon": 2, "rare": 4, "legendary": 10}
LEGENDARY_BOOST = 1.5
SCALING_MODS = {"might", "agility", "wits", "vitality", "damage", "armor", "hp", "heal"}

# Weapon family -> the stat that powers it.
FAMILY_STAT = {"dagger": "agility", "hammer": "might", "whip": "agility",
               "spear": "might", "tome": "wits", None: "might"}
UNARMED_DAMAGE = (1, 3)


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
              "warmth": "max Warmth", "stun": "% stun", "bag": "bag slots"}


def item_summary(content, item):
    """Short stat line: '3–5 dmg · +2 Might · +5% crit'"""
    base = content.items[item.base]
    parts = []
    if base.slot == "weapon":
        lo, hi = weapon_damage(content, item)
        parts.append(f"{base.family} {lo}–{hi} dmg")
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
            if floor in i.floors and (consumables or i.slot != "consumable")]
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


# --- derived stats -----------------------------------------------------------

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
    s.update(
        max_hp=max(1, BASE_HP + HP_PER_VITALITY * s["vitality"]
                   + HP_PER_LEVEL * (player.level - 1) + mods.get("hp", 0)),
        armor=max(0, mods.get("armor", 0)),
        damage=weapon_damage(content, weapon),
        damage_bonus=max(0.0, (s[FAMILY_STAT[family]] - BASE_STAT) * 0.6) + mods.get("damage", 0),
        family=family,
        offhand=off_family,
        block=content.items[offhand.base].block if offhand else 0.0,
        crit=min(50, s["agility"] + mods.get("crit", 0)),
        dodge=min(40, 2 * s["agility"] - 5 + mods.get("dodge", 0)),
        stun=mods.get("stun", 0) + (25 if family == "hammer" else 0),
        heal=5 + s["wits"] * 0.6 + mods.get("heal", 0),
        coins=mods.get("coins", 0),
        xp=mods.get("xp", 0),
        loot=mods.get("loot", 0),
        warmth_max=BASE_WARMTH + s["vitality"] // 2 - 2 + mods.get("warmth", 0),
        bag=BASE_BAG + mods.get("bag", 0),
    )
    return s


# --- progression -------------------------------------------------------------

def xp_to_next(level):
    return 100 * level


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


def equip(content, player, item):
    """Equip an item from the bag or stash. Returns a message."""
    base = content.items[item.base]
    if base.slot == "consumable":
        return "You can't equip that."
    back_to = item.location if item.location in ("bag", "stash") else "stash"
    if base.slot == "trinket":
        slot = next((s for s in ("trinket1", "trinket2") if not player.equipped(s)), "trinket1")
    else:
        slot = base.slot
    old = player.equipped(slot)
    if old:
        old.location = back_to
    item.location = slot
    cap = stats(content, player)["max_hp"]
    player.hp = min(player.hp, cap)
    swapped = f" ({item_name(content, old)} went to your {back_to})" if old else ""
    return f"Equipped **{item_name(content, item)}**{swapped}."


def spend_point(player, stat):
    if player.points <= 0 or stat not in ("might", "agility", "wits", "vitality"):
        return False
    setattr(player, stat, getattr(player, stat) + 1)
    player.points -= 1
    if stat == "vitality":
        player.hp += HP_PER_VITALITY
    return True
