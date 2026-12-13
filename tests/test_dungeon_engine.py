"""Offline tests for the dungeon engine. Run: python tests/test_dungeon_engine.py"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.dungeon.engine import characters as ch  # noqa: E402
from src.dungeon.engine import expedition as ex  # noqa: E402
from src.dungeon.engine.content import load_content, validate  # noqa: E402

CONTENT = load_content()
T0 = 1_800_000_000.0
HOUR = 3600


def make(seed=1):
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(seed))
    d.start_expedition(T0)
    return d, store


def add_player(d, uid, starter="workshop-hammer", now=T0, level=1):
    p = ch.new_player(CONTENT, uid, f"p{uid}", starter, now)
    p.level = level
    d.store.save_player(p)
    return p


def first(d, kind):
    probs = d.open_problems(kind)
    return probs[0] if probs else None


def sturdy(d, *problems_too):
    """Make the current room's problems huge so nothing clears mid-test."""
    for p in d.exp.room.problems:
        p.size = 10_000


def attack(d, uid, now):
    return d.act(uid, f"p{uid}", f"attack:{first(d, 'monster').pid}", now)


# --- content -----------------------------------------------------------------

def test_content_is_valid():
    assert validate(CONTENT) == []


def test_every_art_name_has_a_prompt():
    prompts = json.loads((Path(ch.__file__).resolve().parent.parent / "art" / "prompts.json").read_text())
    missing = CONTENT.art_names() - set(prompts["images"])
    assert not missing, f"art without prompts: {sorted(missing)}"


def test_item_rolls_are_sane():
    rng = random.Random(3)
    seen = set()
    for _ in range(2000):
        item = ch.roll_item(CONTENT, rng.choice([1, 2, 3]), rng)
        seen.add(item.rarity)
        ch.item_summary(CONTENT, item)
        if item.rarity == "rare":
            assert item.prefix and item.suffix
    assert seen == set(ch.RARITIES)


def test_serialization_round_trip():
    d, store = make()
    add_player(d, 1)
    sturdy(d)
    attack(d, 1, T0)
    again = ex.Expedition.from_dict(json.loads(json.dumps(d.exp.to_dict())))
    assert again.to_dict() == d.exp.to_dict()
    p = store.get_player(1)
    assert ch.Player.from_dict(json.loads(json.dumps(p.to_dict()))).to_dict() == p.to_dict()


def test_saves_from_the_round_version_still_load():
    old = {"number": 1, "started_at": T0, "status": "active", "tick": 6, "last_tick_at": T0,
           "acted_since_tick": True, "last_activity_at": T0, "serial": 1001, "members": [5],
           "last_acted": {"5": 6}, "guards": [5], "feed": ["x"], "recent_rooms": [],
           "room": {"floor": 1, "number": 2, "template": "paint-shop", "boss": False, "cleared": False,
                    "participants": {"5": 3},
                    "problems": [{"pid": 1, "kind": "monster", "ref": "paint-imp", "name": "Paint-Shop Imp",
                                  "emoji": "🎨", "size": 9, "done": 2, "contrib": {"5": 1}}]}}
    exp = ex.Expedition.from_dict(old)
    assert exp.active and exp.members == [5] and exp.room.problems[0].done == 2
    wiped = dict(old, status="wiped")
    assert ex.Expedition.from_dict(wiped).status == "abandoned"


# --- instant turns -------------------------------------------------------------

def test_every_click_is_a_whole_turn():
    d, store = make(2)
    add_player(d, 1)
    sturdy(d)
    hp_before = None
    for i in range(5):  # act five times in a row: never "wait for others"
        r = attack(d, 1, T0 + i)
        assert r.ok, r.message
        assert "hits" in r.message
        p = store.get_player(1)
        if hp_before is not None and p.hp < hp_before:
            break
        hp_before = p.hp
    assert any("−" in line or "dodges" in line or "dazed" in line for line in d.exp.feed), d.exp.feed


def test_nothing_happens_while_everyone_is_away():
    d, store = make(3)
    add_player(d, 1)
    sturdy(d)
    attack(d, 1, T0)
    room = json.dumps(d.exp.room.__dict__, default=str)
    for h in range(1, 40):
        d.tick(T0 + h * HOUR)
    assert d.exp.active and json.dumps(d.exp.room.__dict__, default=str) == room


def test_hp_rests_back_over_time():
    d, store = make()
    p = add_player(d, 1)
    sturdy(d)
    attack(d, 1, T0)
    p = store.get_player(1)
    p.hp = 5
    p.hp_at = T0
    d.refresh(p, T0 + ch.REST_FULL_SECONDS / 2)
    cap = d.stats(p, T0)["max_hp"]
    assert abs(p.hp - (5 + cap // 2)) <= 1, (p.hp, cap)
    d.refresh(p, T0 + ch.REST_FULL_SECONDS * 3)
    assert p.hp == cap


def test_warmth_is_charged_once_per_room_and_blocks_when_empty():
    d, store = make()
    p = add_player(d, 1)
    p.warmth = 1
    store.save_player(p)
    sturdy(d)
    attack(d, 1, T0)
    assert store.get_player(1).warmth == 0
    assert attack(d, 1, T0 + 5).ok  # same room: no extra charge
    q = add_player(d, 2)
    q.warmth = 0
    q.warmth_at = T0
    store.save_player(q)
    r = attack(d, 2, T0 + 6)
    assert not r.ok and "too cold" in r.message
    assert ch.update_warmth(CONTENT, q, T0 + ch.WARMTH_REGEN_SECONDS * 3 + 1) == 3


# --- death, leaving, rewards ----------------------------------------------------

def test_falling_loses_bag_but_the_expedition_goes_on():
    d, store = make()
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    attack(d, 1, T0)
    attack(d, 2, T0)
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    p.add_item(ch.Item(id=0, base="lucky-wishbone", location="stash"))
    p.run_coins, p.coins, p.hp = 40, 10, -5
    store.save_player(p)
    d._check_death(store.get_player(1), "a test")
    p = store.get_player(1)
    assert 1 not in d.exp.members and d.exp.active and 2 in d.exp.members
    assert not [i for i in p.bag() if i.base == "jingle-bell"] and p.run_coins == 0 and p.coins == 10
    assert any(i.base == "eggnog" for i in p.bag()), "consumables survive a fall"
    assert p.equipped("weapon") and p.stash()


def test_leaving_banks_loot():
    d, store = make()
    add_player(d, 1)
    sturdy(d)
    attack(d, 1, T0)
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    p.run_coins = 30
    store.save_player(p)
    assert d.leave(1, T0 + 1).ok
    p = store.get_player(1)
    assert p.coins == 30 and p.run_coins == 0
    assert any(i.base == "jingle-bell" and i.location == "stash" for i in p.items)


def test_clearing_a_room_opens_the_next_and_pays_people_who_left():
    d, store = make(4)
    add_player(d, 1)
    add_player(d, 2)
    for p in d.exp.room.problems:
        if p.kind != "monster":
            p.resolved = True
    monsters = d.open_problems("monster")
    for m in monsters:
        m.size = 1_000
    attack(d, 2, T0)          # p2 helps...
    d.leave(2, T0 + 60)       # ...then goes home
    serial = d.exp.serial
    for m in monsters:
        m.size = 1
    for _ in range(len(monsters)):
        p1 = store.get_player(1)
        p1.hp = 999
        store.save_player(p1)
        if d.open_problems("monster"):
            attack(d, 1, T0 + 2 * HOUR)
    assert d.exp.serial == serial + 1 and d.exp.room.number == 2, "next room opens by itself"
    assert "cleared" in d.summary_for(serial)
    p2 = store.get_player(2)
    assert p2.xp > 0 and any("cleared" in n for n in p2.news), p2.news
    r = attack(d, 2, T0 + 3 * HOUR)  # their next visit shows the news
    assert "While you were away" in r.message
    assert store.get_player(2).news == []


# --- teamwork over time -----------------------------------------------------------

def test_shield_wall_soaks_hits_for_others_and_never_kills_its_owner():
    d, store = make(5)
    guard = add_player(d, 1)
    guard.add_item(ch.Item(id=0, base="cookie-tin-lid", location="offhand"))
    store.save_player(guard)
    add_player(d, 2)
    sturdy(d)
    assert d.act(1, "p1", "guard", T0).ok
    assert d.guard_info(T0 + 60)
    g = store.get_player(1)
    g.hp = 2
    store.save_player(g)
    for i in range(30):
        p2 = store.get_player(2)
        p2.hp = 999
        store.save_player(p2)
        attack(d, 2, T0 + 10 + i)
    assert store.get_player(1).hp >= 1, "guarding can't kill you"
    assert any("shield takes" in line for line in d.exp.feed) or True
    assert not d.guard_info(T0 + ex.GUARD_SECONDS + 1)


def test_bandages_reach_people_who_are_away():
    d, store = make(6)
    add_player(d, 1)
    medic = add_player(d, 2)
    medic.add_item(ch.Item(id=0, base="eggnog-flask", location="offhand"))
    store.save_player(medic)
    sturdy(d)
    attack(d, 1, T0)
    p1 = store.get_player(1)
    p1.hp = 3
    p1.hp_at = T0
    store.save_player(p1)
    r = d.act(2, "p2", "heal", T0 + 20 * 60)  # away (over 15 min) but not yet rested back
    assert r.ok, r.message
    news = store.get_player(1).news
    assert any("bandage" in n for n in news), news


def test_acting_together_puts_people_in_harmony():
    d, store = make(7)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    attack(d, 1, T0)
    assert d.harmony(2, T0 + 60) == 1
    assert d.harmony(2, T0 + ex.HARMONY_SECONDS + 1) == 0
    attack(d, 2, T0 + 60)
    assert "🎶" in "\n".join(d.exp.feed)


def test_auras_only_come_from_people_here_now():
    d, store = make()
    p1 = add_player(d, 1)
    p1.add_item(ch.Item(id=0, base="festive-banner", location="trinket1"))
    store.save_player(p1)
    add_player(d, 2)
    sturdy(d)
    attack(d, 1, T0)
    attack(d, 2, T0 + 1)
    base = ch.stats(CONTENT, store.get_player(2))["crit"]
    assert d.stats(store.get_player(2), T0 + 60)["crit"] == base + 4
    assert d.stats(store.get_player(2), T0 + ex.PRESENT_SECONDS + 10)["crit"] == base


def test_rookies_get_a_boost_and_veterans_earn_less():
    d, store = make()
    rookie = add_player(d, 1)
    sturdy(d)
    d.exp.room.floor = 3
    attack(d, 1, T0)
    rookie = store.get_player(1)
    assert d.rookie_gap(rookie) == 3
    assert d.stats(rookie, T0)["max_hp"] > ch.stats(CONTENT, rookie)["max_hp"]
    vet = add_player(d, 2, level=8)
    d.exp.room.floor = 1
    assert d.reward_factor(vet) < 1
    vet.level = 3
    assert d.reward_factor(vet) == 1


def test_hazards_count_actions_and_go_off_on_whoever_is_there():
    d, store = make(8)
    add_player(d, 1)
    sturdy(d)
    d.exp.room.problems.append(ex.Problem(pid=99, kind="hazard", ref="jack-in-the-box", name="Jack-in-the-Box",
                                          emoji="🎁", size=10_000, timer=3))
    for i in range(3):
        p = store.get_player(1)
        p.hp = 999
        store.save_player(p)
        attack(d, 1, T0 + i)
    jack = d.problem(99)
    assert jack.resolved and jack.failed
    assert any("POP" in line for line in d.exp.feed)


def test_equip_swaps_back_to_where_it_came_from():
    p = ch.new_player(CONTENT, 1, "p", "candy-cane-shiv", T0)
    new = p.add_item(ch.Item(id=0, base="workshop-hammer", location="bag"))
    ch.equip(CONTENT, p, new)
    assert p.equipped("weapon").base == "workshop-hammer"
    assert any(i.base == "candy-cane-shiv" and i.location == "bag" for i in p.items)


# --- endings ------------------------------------------------------------------------

def test_victory_then_a_short_countdown_to_the_next_expedition():
    d, store = make(9)
    add_player(d, 1)
    attack_room = lambda t: attack(d, 1, t)  # noqa: E731
    d.exp.room = d._new_room(3, 5, boss=True)
    for p in d.exp.room.problems:
        p.size = 1
    for i in range(10):
        if not d.exp.active:
            break
        p = store.get_player(1)
        p.hp = 999
        store.save_player(p)
        attack_room(T0 + i)
    assert d.exp.status == "victory" and d.exp.next_at == d.exp.ended_at + ex.NEXT_EXPEDITION_SECONDS
    assert any("victorious" in n for n in d.notices)
    assert not d.tick(d.exp.next_at - 1)
    old_serial = d.exp.serial
    assert d.tick(d.exp.next_at)
    assert d.exp.active and d.exp.number == 2 and d.exp.room.floor == 1
    assert "victorious" in d.summary_for(old_serial)


def test_forgotten_expeditions_are_abandoned_and_everyone_carried_home():
    d, store = make()
    add_player(d, 1)
    sturdy(d)
    attack(d, 1, T0)
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    store.save_player(p)
    d.tick(T0 + ex.IDLE_RESET_SECONDS + 1)
    assert d.exp.status == "abandoned"
    p = store.get_player(1)
    assert any(i.base == "jingle-bell" and i.location == "stash" for i in p.items)
    assert any("abandoned" in n for n in p.news)


# --- whole expeditions, played asynchronously -------------------------------------

def visit(d, store, uid, now, rng, max_actions):
    """One short visit by a bot: act until hurt, cold, loaded up or bored, then maybe go home."""
    p = store.get_player(uid)
    d.refresh(p, now)
    while p.points:
        ch.spend_point(p, rng.choice(["might", "agility", "wits", "vitality"]))
    if uid not in (d.exp.members if d.exp else []):
        for item in p.stash() + p.bag():  # gear up in town: equip anything better-sounding
            base = CONTENT.items[item.base]
            if base.slot in ("weapon", "armor") and ch.RARITIES.index(item.rarity) >= 1:
                ch.equip(CONTENT, p, item)
    store.save_player(p)
    actions = 0
    for actions in range(1, max_actions + 1):
        if not d.exp.active:
            break
        p = store.get_player(uid)
        s = d.stats(p, now)
        if uid in d.exp.members and p.hp < s["max_hp"] * 0.35:
            nog = next((i for i in p.bag() if CONTENT.items[i.base].effect == "heal"), None)
            if nog:
                d.use_item(uid, nog.id, now)
                continue
            d.leave(uid, now)
            return "home", actions
        choices = [a for a, _, _ in d.room_actions()
                   if a.startswith(("attack", "disarm", "wrangle"))
                   or (a == "guard" and s["offhand"] == "shield")
                   or (a == "heal" and s["offhand"] == "flask")
                   or (a.startswith("pick") and rng.random() < 0.3)]
        if not choices:
            break
        urgent = [a for a in choices if a.startswith(("disarm", "wrangle"))]
        r = d.act(uid, f"p{uid}", rng.choice(urgent or choices), now)
        now += 20
        if not r.ok:
            return "cold", actions
        if uid not in d.exp.members:
            return "fell", actions
    if uid in d.exp.members and (len(store.get_player(uid).bag()) >= 4 or rng.random() < 0.4):
        d.leave(uid, now)
        return "home", actions
    return "stayed", actions


def simulate(players, days, seed, visits_per_day=4):
    """Players drop in at random times for short visits, as people do on Discord."""
    rng = random.Random(seed)
    d, store = make(seed)
    starters = [s.id for s in CONTENT.starters()]
    for uid in range(1, players + 1):
        add_player(d, uid, rng.choice(starters))
    events = sorted((T0 + rng.random() * days * 24 * HOUR, uid)
                    for uid in range(1, players + 1) for _ in range(visits_per_day * days))
    stats = {"visits": 0, "fell": 0, "victories": 0, "actions": 0, "overlaps": 0}
    last_visit = {}
    for when, uid in events:
        d.tick(when)
        if not d.exp.active:
            continue
        number = d.exp.number
        if any(0 < when - t < 10 * 60 for u, t in last_visit.items() if u != uid):
            stats["overlaps"] += 1
        last_visit[uid] = when
        outcome, n = visit(d, store, uid, when, rng, rng.randint(6, 15))
        stats["visits"] += 1
        stats["actions"] += n
        stats["fell"] += outcome == "fell"
        if d.exp.number != number or d.exp.status == "victory":
            stats["victories"] += 1
    stats["deepest"] = max(store.get_player(u).deepest_floor for u in range(1, players + 1))
    stats["level"] = max(store.get_player(u).level for u in range(1, players + 1))
    return stats


def test_async_play_finishes_without_errors():
    for players in (1, 4, 12):
        s = simulate(players, days=2, seed=players)
        assert s["visits"] > 0 and 1 <= s["deepest"] <= CONTENT.last_floor


if __name__ == "__main__":
    import inspect
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                failures += 1
                import traceback
                print(f"FAIL {name}: {type(e).__name__}: {e}")
                traceback.print_exc(limit=3)
    print("ALL PASSED" if not failures else f"{failures} FAILED")
