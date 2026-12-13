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
T0 = 1_800_000_000.0   # exactly on the hour
HOUR = ex.ROUND_SECONDS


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


def monster(d):
    return d.open_problems("monster")[0]


def move(d, uid, order=None, now=None):
    """Pick a move for the next round (attacking the first monster by default)."""
    order = order or f"attack:{monster(d).pid}"
    r = d.set_order(uid, f"p{uid}", order, now if now is not None else d.exp.next_round_at - 600)
    assert r.ok, r.message
    return r


def sturdy(d):
    """Make the current room's problems huge so nothing clears mid-test."""
    for p in d.exp.room.problems:
        p.size = 10_000


def next_round(d):
    assert d.tick(d.exp.next_round_at)


def set_hp(store, uid, hp):
    p = store.get_player(uid)
    p.hp = hp
    store.save_player(p)


def lines_of(d):
    return [line for log in d.take_logs() for line in log["lines"]]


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
    move(d, 1)
    next_round(d)
    again = ex.Expedition.from_dict(json.loads(json.dumps(d.exp.to_dict())))
    assert again.to_dict() == d.exp.to_dict()
    p = store.get_player(1)
    assert ch.Player.from_dict(json.loads(json.dumps(p.to_dict()))).to_dict() == p.to_dict()


# --- the clock and moves ---------------------------------------------------------

def test_rounds_run_on_the_hour_and_only_then():
    d, store = make()
    assert d.exp.next_round_at == T0 + HOUR
    add_player(d, 1)
    sturdy(d)
    move(d, 1, now=T0 + 600)
    for t in (T0 + 700, T0 + 1800, T0 + HOUR - 1):
        assert not d.tick(t)
    assert d.exp.round_no == 0
    assert d.tick(T0 + HOUR + 5)
    assert d.exp.round_no == 1 and d.exp.next_round_at == T0 + 2 * HOUR
    assert ex.next_round_time(T0 + 2 * HOUR + 1234) == T0 + 3 * HOUR


def test_clicking_more_does_nothing_until_the_round():
    d, store = make()
    add_player(d, 1)
    sturdy(d)
    for i in range(20):
        move(d, 1, now=T0 + i)
    assert all(p.done == 0 for p in d.exp.room.problems)
    next_round(d)
    assert sum(p.done for p in d.exp.room.problems) > 0


def test_a_move_counts_for_one_round_then_you_stand_around():
    d, store = make(2)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    next_round(d)
    assert d.order_of(1) is None, "moves are cleared after the round"
    done = monster(d).done
    set_hp(store, 1, 999)
    next_round(d)
    assert monster(d).done == done
    assert any("stands around" in line for line in lines_of(d))
    assert 1 in d.exp.members, "still in: you're in until the floor is done"


def test_idle_people_still_get_hit():
    d, store = make(3)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    hits = 0
    for _ in range(6):
        set_hp(store, 1, 999)
        next_round(d)
        hits += sum(1 for line in lines_of(d) if "**p1** **−" in line or "who dodges" in line)
    assert hits >= 4, "monsters keep swinging at an idle player"


def test_a_round_is_logged_both_ways():
    d, store = make(2)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    next_round(d)
    logs = d.take_logs()
    assert len(logs) == 1 and logs[0]["title"].startswith("Round 1")
    text = "\n".join(logs[0]["lines"])
    assert "joins the expedition" in text and "⚔️ **p1**" in text
    assert "**p1** **−" in text or "who dodges" in text, text
    assert d.take_logs() == []


def test_empty_rounds_post_nothing():
    d, store = make()
    for _ in range(3):
        next_round(d)
    assert d.exp.round_no == 0 and d.take_logs() == []


def test_a_move_on_something_already_dealt_with_still_fights():
    d, store = make(4)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    first = monster(d)
    move(d, 1, f"attack:{first.pid}")
    move(d, 2, f"attack:{first.pid}")
    first.size = 1
    next_round(d)
    assert first.resolved
    assert sum(p.done for p in d.exp.room.problems if p is not first) > 0 or not d.open_problems("monster")


# --- helping each other ----------------------------------------------------------

def test_anyone_can_bandage_a_teammate_and_a_flask_heals_more():
    d, store = make(5)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2)
    set_hp(store, 2, 10)
    choices = [m for m, _, _ in d.help_choices(store.get_player(1))]
    assert "heal:2" in choices and "give:2" in choices
    move(d, 1, "heal:2")
    next_round(d)
    lines = lines_of(d)
    bandage = next(line for line in lines if "bandages **p2**" in line)
    plain = int(bandage.split("+")[1].split("*")[0])
    medic = store.get_player(1)
    medic.add_item(ch.Item(id=0, base="eggnog-flask", location="offhand"))
    store.save_player(medic)
    set_hp(store, 2, 10)
    move(d, 1, "heal:2")
    next_round(d)
    flask = next(line for line in lines_of(d) if "patches up **p2**" in line)
    assert int(flask.split("+")[1].split("*")[0]) > plain
    assert any("helped you" in n for n in store.get_player(2).news)


def test_handing_over_eggnog_uses_yours():
    d, store = make(6)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2)
    set_hp(store, 2, 5)
    nogs = len([i for i in store.get_player(1).bag() if i.base == "eggnog"])
    move(d, 1, "give:2")
    next_round(d)
    assert len([i for i in store.get_player(1).bag() if i.base == "eggnog"]) == nogs - 1
    assert any("hands their Eggnog to **p2**" in line for line in lines_of(d))


def test_anyone_can_guard_and_a_shield_soaks_more_but_never_kills_its_owner():
    d, store = make(8)
    g = add_player(d, 1)
    g.add_item(ch.Item(id=0, base="cookie-tin-lid", location="offhand"))
    store.save_player(g)
    add_player(d, 2)
    add_player(d, 3)
    assert "guard" in [m for m, _, _ in d.order_choices(store.get_player(3))], "no shield needed"
    target = monster(d)
    for p in d.exp.room.problems:  # one monster, which only swings at whoever attacks it (p2)
        if p is not target:
            p.resolved = True
    target.size = 10_000
    soaked = False
    for _ in range(12):
        move(d, 1, "guard")
        move(d, 2, f"attack:{target.pid}")
        set_hp(store, 1, 2)
        set_hp(store, 2, 999)
        next_round(d)
        soaked = soaked or any("shield takes" in line for line in lines_of(d))
        assert store.get_player(1).hp >= 1
    assert soaked


# --- floors, falls -------------------------------------------------------------------

def test_clearing_a_room_pays_everyone_who_helped_and_opens_the_next():
    d, store = make(7)
    add_player(d, 1)
    add_player(d, 2)
    for p in d.exp.room.problems:
        if p.kind != "monster":
            p.resolved = True
    for p in d.open_problems("monster"):
        p.size = 10_000
    move(d, 1)
    move(d, 2)
    next_round(d)
    for p in d.open_problems("monster"):
        p.size = p.done + 1
    serial = d.exp.serial
    set_hp(store, 1, 999)
    for p in d.open_problems("monster"):
        move(d, 1, f"attack:{p.pid}")
        next_round(d)
        if d.exp.serial != serial:
            break
    assert d.exp.serial == serial + 1 and d.exp.room.number == 2, "next room opens by itself"
    p2 = store.get_player(2)
    assert p2.xp > 0 and any("cleared" in n for n in p2.news)
    news = d.take_news(p2)
    assert news and p2.news == [] and p2.tally == {}
    assert 1 in d.exp.members and 2 in d.exp.members, "still the same floor"


def test_finishing_a_floor_carries_everyone_home_with_their_loot():
    d, store = make(9)
    add_player(d, 1)
    move(d, 1)
    f = CONTENT.floors[1]
    d.exp.room = d._new_room(1, f.rooms + 1, boss=True) if f.boss else d._new_room(1, f.rooms)
    for prob in d.exp.room.problems:
        prob.size = 1
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    store.save_player(p)
    verb = {"monster": "attack", "lock": "pick", "trap": "disarm", "hazard": "wrangle"}
    for _ in range(12):
        if d.exp.room.floor != 1:
            break
        set_hp(store, 1, 999)
        first = d.open_problems()[0]
        move(d, 1, f"{verb[first.kind]}:{first.pid}")
        next_round(d)
    p = store.get_player(1)
    assert d.exp.room.floor == 2 and 1 not in d.exp.members
    assert any(i.base == "jingle-bell" and i.location == "stash" for i in p.items)
    assert any("Floor 1 is done" in n for n in p.news)
    assert any("Floor 1 is done" in line for line in lines_of(d))
    assert move(d, 1, f"attack:{monster(d).pid}").message.startswith("🚪"), "a move joins the next floor"


def test_falling_loses_the_bag_and_sits_you_out():
    d, store = make(10)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2)
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    p.run_coins, p.coins = 40, 10
    store.save_player(p)
    for _ in range(12):
        if 1 not in d.exp.members:
            break
        set_hp(store, 1, 1)
        set_hp(store, 2, 999)
        next_round(d)
    p = store.get_player(1)
    assert 1 not in d.exp.members and 2 in d.exp.members and d.exp.active
    assert not [i for i in p.bag() if i.base == "jingle-bell"] and p.run_coins == 0 and p.coins == 10
    assert any(i.base == "eggnog" for i in p.bag()), "consumables survive a fall"
    assert p.deaths == 1 and p.recover_until > d.exp.next_round_at
    r = d.set_order(1, "p1", f"attack:{monster(d).pid}", d.exp.next_round_at - 60)
    assert not r.ok and "infirmary" in r.message


def test_auras_and_rookies_and_veterans():
    d, store = make()
    p1 = add_player(d, 1)
    p1.add_item(ch.Item(id=0, base="festive-banner", location="trinket1"))
    store.save_player(p1)
    add_player(d, 2)
    sturdy(d)
    base = ch.stats(CONTENT, store.get_player(2))["crit"]
    move(d, 2)
    assert d.stats(store.get_player(2))["crit"] == base
    move(d, 1)
    assert d.stats(store.get_player(2))["crit"] == base + 4
    d.exp.room.floor = 3
    assert d.rookie_gap(store.get_player(2)) == 3
    vet = add_player(d, 3, level=8)
    d.exp.room.floor = 1
    assert d.reward_factor(vet) < 1


def test_hazards_count_rounds_and_hit_everyone():
    d, store = make(11)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    d.exp.room.problems.append(ex.Problem(pid=99, kind="hazard", ref="jack-in-the-box", name="Jack-in-the-Box",
                                          emoji="🎁", size=10_000, timer=2))
    move(d, 1)
    move(d, 2)
    for _ in range(2):
        set_hp(store, 1, 999)
        set_hp(store, 2, 999)
        next_round(d)
    assert d.problem(99).failed
    pop = [line for line in lines_of(d) if "POP" in line]
    assert pop and "**p1**" in pop[0] and "**p2**" in pop[0]


def test_drinks_and_fruitcake_are_instant():
    d, store = make(12)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    p = store.get_player(1)
    p.hp = 10
    p.add_item(ch.Item(id=0, base="fruitcake", location="bag"))
    store.save_player(p)
    nog = next(i for i in p.bag() if i.base == "eggnog")
    assert d.use_item(1, nog.id, T0 + 100).ok and store.get_player(1).hp == 25
    cake = next(i for i in store.get_player(1).bag() if i.base == "fruitcake")
    assert d.use_item(1, cake.id, T0 + 110).ok
    assert any("fruitcake" in line for line in d.exp.between)


def test_equip_swaps_back_to_where_it_came_from():
    p = ch.new_player(CONTENT, 1, "p", "candy-cane-shiv", T0)
    new = p.add_item(ch.Item(id=0, base="workshop-hammer", location="bag"))
    ch.equip(CONTENT, p, new)
    assert p.equipped("weapon").base == "workshop-hammer"
    assert any(i.base == "candy-cane-shiv" and i.location == "bag" for i in p.items)


# --- endings --------------------------------------------------------------------

def test_victory_then_a_short_countdown_to_the_next_expedition():
    d, store = make(13)
    add_player(d, 1)
    move(d, 1)
    d.exp.room = d._new_room(3, 5, boss=True)
    for p in d.exp.room.problems:
        p.size = 1
    for _ in range(5):
        if not d.exp.active:
            break
        set_hp(store, 1, 999)
        move(d, 1)
        next_round(d)
    assert d.exp.status == "victory" and d.exp.next_at == d.exp.ended_at + ex.NEXT_EXPEDITION_SECONDS
    assert any("victorious" in n for n in d.notices)
    assert not d.tick(d.exp.next_at - 1)
    assert d.tick(d.exp.next_at)
    assert d.exp.active and d.exp.number == 2 and d.exp.room.floor == 1


def test_an_expedition_nobody_is_in_is_abandoned_after_two_days():
    d, store = make()
    t = T0
    while d.exp.active:
        t = d.exp.next_round_at
        d.tick(t)
    assert d.exp.status == "abandoned" and t - T0 >= ex.IDLE_RESET_SECONDS


# --- whole expeditions: people show up for some of the rounds ----------------------

def simulate(players, days, seed, attendance=0.35):
    """Each round, each player shows up with the given chance (more in the evening, less
    at night). When they do, they gear up, pick a move: help a badly hurt teammate, else
    attack the weakest monster or deal with what's left. Otherwise they stand around."""
    rng = random.Random(seed)
    d, store = make(seed)
    starters = [s.id for s in CONTENT.starters()]
    for uid in range(1, players + 1):
        add_player(d, uid, rng.choice(starters))
    stats = {"rounds": 0, "falls": 0, "victories": 0, "rooms": 0, "floors": 0, "idle": 0, "acted": 0}
    end = T0 + days * 24 * HOUR
    while True:
        t = d.exp.next_round_at if d.exp.active else d.exp.next_at
        if t >= end:
            break
        if d.exp.active:
            hour = int((t - T0) // HOUR) % 24
            chance = attendance * (1.6 if 17 <= hour <= 22 else 0.25 if hour < 7 else 1.0)
            for uid in range(1, players + 1):
                if rng.random() >= chance:
                    continue
                p = store.get_player(uid)
                while p.points:
                    ch.spend_point(p, rng.choice(["might", "agility", "wits", "vitality"]))
                if uid not in d.exp.members:
                    for item in p.stash():
                        base = CONTENT.items[item.base]
                        if base.slot in ("weapon", "armor") and ch.RARITIES.index(item.rarity) >= 1:
                            ch.equip(CONTENT, p, item)
                store.save_player(p)
                d.take_news(p)
                store.save_player(p)
                helps = [m for m, _, _ in d.help_choices(p)]
                hurt = [m for m in helps if m.startswith("heal:")
                        and (lambda q: q.hp < d.stats(q)["max_hp"] * 0.5)(store.get_player(int(m[5:])))]
                if p.user_id in d.exp.members and p.hp < d.stats(p)["max_hp"] * 0.4:
                    nog = d._drink(p)
                    if nog:
                        d.use_item(uid, nog.id, t - 60)
                if hurt and rng.random() < 0.7:
                    order = hurt[0]
                else:
                    choices = [m for m, _, _ in d.order_choices(p) if m != "guard"]
                    monsters = [m for m in choices if m.startswith("attack")]
                    order = monsters[0] if monsters else (choices[0] if choices else None)
                if order:
                    d.set_order(uid, f"p{uid}", order, t - 60)
        before = d.exp.number
        d.tick(t)
        for log in d.take_logs():
            stats["rounds"] += 1
            text = "\n".join(log["lines"])
            stats["falls"] += text.count("falls and is dragged")
            stats["rooms"] += text.count("Room cleared")
            stats["floors"] += text.count("is done!**")
            stats["idle"] += text.count("stands around")
            stats["acted"] += text.count("⚔️ **") + text.count("🩹 **")
        if d.exp.status == "victory" or d.exp.number != before:
            stats["victories"] += 1 if d.exp.status == "victory" else 0
    stats["deepest"] = max(store.get_player(u).deepest_floor for u in range(1, players + 1))
    stats["level"] = max(store.get_player(u).level for u in range(1, players + 1))
    return stats


def test_whole_expeditions_run_without_errors():
    for players in (1, 4, 10):
        s = simulate(players, days=2, seed=players)
        assert s["rounds"] > 0 and 1 <= s["deepest"] <= CONTENT.last_floor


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
