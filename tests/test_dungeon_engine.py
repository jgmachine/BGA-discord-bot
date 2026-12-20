"""Offline tests for the dungeon engine. Run: python tests/test_dungeon_engine.py"""
import dataclasses
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.dungeon.engine import characters as ch  # noqa: E402
from src.dungeon.engine import expedition as ex  # noqa: E402
from src.dungeon.engine.content import INTENTS, load_content, validate  # noqa: E402

CONTENT = load_content()
T0 = 1_800_000_000.0   # exactly on the hour
HOUR = ex.ROUND_SECONDS


def make(seed=1, intents=False):
    """A run, walked into its first room (a fight). Monsters plainly go for one person, as
    they did before intents, unless intents=True."""
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(seed))
    if not intents:
        plain(d)
    d.start_expedition(T0)
    walk_in(d)
    return d, store


def plain(d):
    """Monsters with no intents to speak of: they hit whoever hit them, or anyone."""
    d._plan = lambda m: m.intent.update(kind="single", target=0)
    if d.exp:
        for m in d.open_problems("monster"):
            m.intent = {"kind": "single", "target": 0}


def walk_in(d, kind="fight"):
    """Skip the fork: walk straight into the first room, made a room of this kind."""
    nid = d.exp.choices[0]
    d.exp.nodes[nid]["kind"] = kind
    d._enter(nid)
    d.exp.between = []
    return nid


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


def harmless(d):
    """The room never hits back (for tests about something else than surviving)."""
    d._room_answers = lambda *a, **k: None


def sure_hits(d):
    """Every swing lands (to test what happens after the roll)."""
    d.hit_chance = lambda *a, **k: 100
    return d


def only_monster(d, ref, size=10_000):
    """Make the room a single monster of this kind."""
    mdef = CONTENT.monsters[ref]
    for p in d.exp.room.problems:
        p.resolved = True
    pid = max(p.pid for p in d.exp.room.problems) + 1
    d.exp.room.problems.append(ex.Problem(pid=pid, kind="monster", ref=ref, name=mdef.name,
                                          emoji=mdef.emoji, size=size))
    return d.problem(pid)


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
    assert seen == set(ch.RARITIES) - {"unique"}, "uniques are found, never rolled"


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
    sure_hits(d)
    add_player(d, 1)
    sturdy(d)
    for i in range(20):
        move(d, 1, now=T0 + i)
    assert all(p.done == 0 for p in d.exp.room.problems)
    next_round(d)
    assert sum(p.done for p in d.exp.room.problems) > 0


def test_a_move_repeats_every_round_until_the_room_is_done():
    d, store = make(2)
    add_player(d, 1)
    sturdy(d)
    harmless(d)
    sure_hits(d)
    move(d, 1)
    order = d.order_of(1)
    next_round(d)
    assert d.order_of(1) == order, "a move carries over to the next round"
    done = sum(m.done for m in d.open_problems("monster"))
    xp = store.get_player(1).xp
    next_round(d)
    assert sum(m.done for m in d.open_problems("monster")) > done
    assert not any("half-heartedly" in line for line in lines_of(d)), "a carried move is a full one"
    assert store.get_player(1).xp == 2 * xp, "a repeated move earns normal XP"
    move(d, 1)
    next_round(d)
    assert store.get_player(1).xp > xp
    # no order: strategy acts for full XP
    d.exp.orders.clear()
    xp = store.get_player(1).xp
    next_round(d)
    assert any("Balanced · attack" in line for line in lines_of(d))
    assert store.get_player(1).xp > xp
    assert 1 in d.exp.members, "still in: you're in until the floor is done"
    # once the room's done, everyone picks afresh
    last = only_monster(d, monster(d).ref, size=1)
    move(d, 1, f"attack:{last.pid}")
    serial = d.exp.serial
    next_round(d)
    assert d.exp.serial != serial or d.exp.phase == "crossroads"
    assert d.order_of(1) is None


def test_handing_over_a_drink_is_a_one_off():
    d, store = make(2)
    add_player(d, 1)
    p2 = add_player(d, 2)
    for _ in range(2):
        p2.add_item(ch.Item(id=0, base="eggnog", location="bag"))
    store.save_player(p2)
    sturdy(d)
    harmless(d)
    move(d, 1)
    move(d, 2)
    set_hp(store, 1, 1)
    move(d, 2, "give:1")
    next_round(d)
    assert d.order_of(2) is None, "a drink is handed over once, not every round"
    assert d.order_of(1) is not None


def test_with_nothing_to_fight_idle_people_lend_a_hand():
    d, store = make(3)
    add_player(d, 1)
    move(d, 1)
    harmless(d)
    for p in d.exp.room.problems:
        p.resolved = True
    d.exp.room.problems.append(ex.Problem(pid=99, kind="hazard", ref="jack-in-the-box", name="Jack-in-the-Box",
                                          emoji="🎁", size=10_000, timer=9))
    d.exp.orders.clear()  # as if they'd never picked
    next_round(d)
    assert d.problem(99).done > 0, "they wrangle the hazard instead of standing around"
    assert any("Balanced · wrangle" in line for line in lines_of(d))


def test_veterans_keep_full_rewards_where_monsters_toughen_to_match():
    d, store = make()
    vet = add_player(d, 1, level=8)
    sturdy(d)
    move(d, 1)
    assert d.level_over() > 0, "the monsters have toughened to match"
    assert d.reward_factor(store.get_player(1)) == 1.0, "full coins and loot"
    assert d.reward_factor(store.get_player(1), xp=True) < 1, "XP still shrinks, so levels don't run away"
    assert d.veteran_note(store.get_player(1)) == " (veteran: less XP)"
    # but a lone veteran among rookies, far above the fight's average, still earns less
    for uid in range(2, 6):
        add_player(d, uid)
        move(d, uid)
    assert d.reward_factor(store.get_player(1)) < 1
    assert vet


def test_armor_never_takes_more_than_half_a_blow():
    d, store = make(5)
    sure_hits(d)
    add_player(d, 1, "candy-cane-shiv")
    soldier = only_monster(d, "wind-up-soldier")  # resists the shiv's slash
    old = d.content.monsters["wind-up-soldier"]
    d.content.monsters["wind-up-soldier"] = dataclasses.replace(old, armor=99)
    try:
        move(d, 1, f"attack:{soldier.pid}")
        next_round(d)
    finally:
        d.content.monsters["wind-up-soldier"] = old
    assert soldier.done > 0, "a resisted hit into thick armor still does something"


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
    sure_hits(d)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    next_round(d)
    logs = d.take_logs()
    assert len(logs) == 1 and logs[0]["title"].endswith("· Round 1")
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
    sure_hits(d)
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
    set_hp(store, 2, 1)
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
    set_hp(store, 2, 1)
    move(d, 1, "heal:2")
    next_round(d)
    flask = next(line for line in lines_of(d) if "patches up **p2**" in line)
    assert int(flask.split("+")[1].split("*")[0]) > plain
    assert any("restored" in n and "HP to you" in n for n in store.get_player(2).news)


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
    sure_hits(d)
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
    for _ in range(10):
        p1 = store.get_player(1)
        p1.hp, p1.effects = 999, {}
        store.save_player(p1)
        move(d, 1, f"attack:{d.open_problems('monster')[0].pid}")
        next_round(d)
        if d.exp.serial != serial:
            break
    assert d.exp.serial > serial and (d.exp.phase == "crossroads" or d.exp.room.number == 2), \
        "on to the next fork (or straight into the next room)"
    p2 = store.get_player(2)
    assert p2.xp > 0 and any("cleared" in n for n in p2.news)
    news = d.take_news(p2)
    assert news and p2.news == [] and p2.tally == {}
    assert 1 in d.exp.members and 2 in d.exp.members, "still the same floor"


def test_finishing_a_floor_carries_everyone_home_with_their_loot():
    d, store = make(9)
    sure_hits(d)
    add_player(d, 1)
    move(d, 1)
    last = next(nid for nid, n in d.exp.nodes.items() if n["floor"] == 1 and not n["links"])
    d.exp.nodes[last]["kind"] = "fight"
    d._enter(last)
    for prob in d.exp.room.problems:
        prob.size = 1
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    store.save_player(p)
    verb = {"monster": "attack", "lock": "pick", "trap": "disarm", "hazard": "wrangle", "odd": "investigate"}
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
    assert d.exp.phase == "crossroads", "every floor opens on a fork"
    assert move(d, 1, f"go:{d.exp.choices[0]}").message.startswith("🚪"), "a vote joins the next floor"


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
    p.hp = 2
    p.add_item(ch.Item(id=0, base="fruitcake", location="bag"))
    store.save_player(p)
    nog = next(i for i in p.bag() if i.base == "eggnog")
    assert d.use_item(1, nog.id, T0 + 100).ok and store.get_player(1).hp == 2 + CONTENT.items["eggnog"].amount
    cake = next(i for i in store.get_player(1).bag() if i.base == "fruitcake")
    assert d.use_item(1, cake.id, T0 + 110).ok
    assert any("fruitcake" in line for line in d.exp.between)


def test_equip_swaps_back_to_where_it_came_from():
    p = ch.new_player(CONTENT, 1, "p", "candy-cane-shiv", T0)
    new = p.add_item(ch.Item(id=0, base="workshop-hammer", location="bag"))
    ch.equip(CONTENT, p, new)
    assert p.equipped("weapon").base == "workshop-hammer"
    assert any(i.base == "candy-cane-shiv" and i.location == "bag" for i in p.items)


# --- combat that feels real ---------------------------------------------------------

def test_new_adventurers_start_small_and_level_fast():
    p = ch.new_player(CONTENT, 1, "p", "workshop-hammer", T0)
    assert ch.stats(CONTENT, p)["max_hp"] == 10 and p.hp == 10
    assert ch.grant_xp(p, ch.xp_to_next(1)) == 1 and p.level == 2 and p.points == ch.POINTS_PER_LEVEL
    ch.spend_point(p, "vitality")
    assert ch.stats(CONTENT, p)["max_hp"] == 10 + ch.HP_PER_LEVEL + ch.HP_PER_VITALITY


def test_acting_earns_xp_and_level_ups_are_announced():
    d, store = make(20)
    add_player(d, 1)
    sturdy(d)
    harmless(d)
    for _ in range(12):
        set_hp(store, 1, 99)
        move(d, 1)
        next_round(d)
        if store.get_player(1).level > 1:
            break
    assert store.get_player(1).level == 2
    assert any("reaches **level 2**" in line for line in lines_of(d))


def test_swings_can_miss():
    d, store = make(21)
    add_player(d, 1)
    sturdy(d)
    d.hit_chance = lambda *a, **k: 0
    move(d, 1)
    next_round(d)
    assert all(p.done == 0 for p in d.exp.room.problems)
    assert any("and misses" in line for line in lines_of(d))


def test_aim_depends_on_your_weapon_stat_the_foe_and_paint_in_your_eyes():
    d, store = make(22)
    p = add_player(d, 1)
    s = d.stats(p)
    teddy, mice = only_monster(d, "feral-teddy"), only_monster(d, "clockwork-mice")
    assert d.hit_chance(p, s, teddy) == ch.BASE_ACCURACY
    assert d.hit_chance(p, s, mice) < d.hit_chance(p, s, teddy), "nimble foes are harder to hit"
    p.might += 3
    assert d.hit_chance(p, d.stats(p), teddy) > ch.BASE_ACCURACY
    p.effects["blind"] = 2
    assert d.hit_chance(p, d.stats(p), teddy) < ch.BASE_ACCURACY


def test_weak_spots_double_damage_and_everyone_learns_them_for_good():
    d, store = make(23)
    sure_hits(d)
    add_player(d, 1, "workshop-hammer")   # crushing
    add_player(d, 2, "candy-cane-shiv")   # slashing
    soldier = only_monster(d, "wind-up-soldier")  # tin: weak to crush, resists slash
    assert d.known_verdict(soldier, "crush") is None
    hammer = [m for m, _, label in d.order_choices(store.get_player(1)) if "weak" in label]
    assert not hammer, "nobody knows yet"
    move(d, 1, f"attack:{soldier.pid}")
    move(d, 2, f"attack:{soldier.pid}")
    next_round(d)
    lines = lines_of(d)
    assert any("weak spot" in line for line in lines) and any("Discovery" in line for line in lines)
    assert d.known_verdict(soldier, "crush") == "weak" and d.known_verdict(soldier, "slash") == "resist"
    labels = [label for _, _, label in d.order_choices(store.get_player(1))]
    assert any("🔨 weak: 2×" in label for label in labels)
    d._end("abandoned", T0 + 5 * HOUR)
    d.start_expedition(T0 + 6 * HOUR)
    assert d.exp.known["tin"] == {"crush": "weak", "slash": "resist"}, "learned for good"


def test_weakness_and_resistance_change_the_damage():
    results = {}
    for starter in ("workshop-hammer", "candy-cane-shiv"):
        total = 0
        for seed in range(30):
            d, store = make(100 + seed)
            sure_hits(d)
            add_player(d, 1, starter)
            soldier = only_monster(d, "wind-up-soldier")
            move(d, 1, f"attack:{soldier.pid}")
            next_round(d)
            total += soldier.done
        results[starter] = total
    assert results["workshop-hammer"] > 2.5 * results["candy-cane-shiv"], results


def test_hits_leave_marks_that_tick():
    d, store = make(24)
    sure_hits(d)
    add_player(d, 1, "candy-cane-shiv")
    teddy = only_monster(d, "feral-teddy")
    teddy.effects["bleed"] = 2
    set_hp(store, 1, 99)
    move(d, 1, "guard")
    next_round(d)
    assert teddy.done >= 1 and teddy.effects.get("bleed") == 1
    assert any("bleeds" in line for line in lines_of(d))


def test_a_dazed_adventurer_loses_their_next_move_and_a_bandage_stops_bleeding():
    d, store = make(25)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2)
    p = store.get_player(1)
    p.effects = {"daze": 1}
    store.save_player(p)
    q = store.get_player(2)
    q.effects, q.hp = {"bleed": 2}, 3
    store.save_player(q)
    move(d, 1)
    move(d, 2, "heal:2")
    next_round(d)
    lines = lines_of(d)
    assert any("**p1** is still seeing stars" in line for line in lines)
    assert any("no longer bleeding" in line for line in lines)
    assert "daze" not in store.get_player(1).effects and "bleed" not in store.get_player(2).effects


def test_monsters_leave_marks_on_people():
    d, store = make(26)
    add_player(d, 1)
    only_monster(d, "paint-imp")
    seen = False
    for _ in range(40):
        set_hp(store, 1, 99)
        move(d, 1, "guard")
        next_round(d)
        if any("blinded!" in line for line in lines_of(d)):
            seen = True
            assert store.get_player(1).effects.get("blind") == ex.EFFECT_ROUNDS["blind"], "starts next round"
            break
    assert seen


def test_rooms_are_built_for_the_floors_party_and_grow_with_more():
    d, store = make(27)
    need = CONTENT.floors[1].party
    assert need >= 2 and d.exp.room.sized_for == need
    sizes = [p.size for p in d.exp.room.problems]
    for uid in range(1, need + 1):
        add_player(d, uid)
        move(d, uid)
    assert [p.size for p in d.exp.room.problems] == sizes, "up to the floor's party, nothing changes"
    add_player(d, 9)
    move(d, 9)
    assert all(p.size > s for p, s in zip(d.exp.room.problems, sizes))


def test_bigger_parties_draw_more_blows():
    d, store = make(28)
    only_monster(d, "feral-teddy")
    for uid in range(1, ex.STRIKES_PER + 2):
        add_player(d, uid)
        move(d, uid, "guard")
        set_hp(store, uid, 99)
    next_round(d)
    blows = [line for line in lines_of(d) if line.startswith("🧸 Feral Teddy")]
    assert len(blows) == 2


def test_if_everyone_falls_the_monsters_recover():
    d, store = make(29)
    add_player(d, 1)
    sturdy(d)
    teddy = only_monster(d, "feral-teddy")
    teddy.done = 50
    move(d, 1, "guard")
    for _ in range(40):
        if 1 not in d.exp.members:
            break
        set_hp(store, 1, 1)
        next_round(d)
    assert 1 not in d.exp.members and teddy.done == 0
    assert any("Everyone in the fight has fallen" in line for line in lines_of(d))


# --- runs: the map, the crossroads, the candle ------------------------------------

def test_every_run_draws_a_new_map_that_holds_together():
    shapes = set()
    for seed in range(40):
        d, _ = make(seed)
        nodes = d.exp.nodes
        shapes.add(tuple(sorted((nid, n["kind"]) for nid, n in nodes.items())))
        for nid, n in nodes.items():
            f = CONTENT.floors[n["floor"]]
            ins = [o for o, m in nodes.items() if nid in m["links"]]
            assert n["layer"] == 0 or ins, f"{nid} can't be reached"
            last = n["layer"] == d.floor_steps(n["floor"]) - 1
            assert bool(n["links"]) != last, f"{nid}: only a floor's last room is a dead end"
            for a in n["links"]:
                for m in nodes.values():
                    if m["floor"] == n["floor"] and m["layer"] == n["layer"]:
                        for b in m["links"]:
                            sa, so = n["slot"], m["slot"]
                            ta, tb = nodes[a]["slot"], nodes[b]["slot"]
                            assert not ((sa < so and ta > tb) or (sa > so and ta < tb)), "paths cross"
            if n["kind"] == "boss":
                assert f.bosses and n["layer"] == f.rooms
        boss = [nid for nid, n in nodes.items() if n["kind"] == "boss"]
        assert len(boss) == len(CONTENT.floors), "every region ends in its boss"
        assert d.exp.boss in CONTENT.floors[CONTENT.last_floor].bosses
    assert len(shapes) > 30, "maps vary from run to run"


def test_a_floor_opens_on_a_fork_and_the_vote_picks_the_door():
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(5))
    d.start_expedition(T0)
    assert d.exp.phase == "crossroads" and len(d.exp.choices) == 2
    a, b = sorted(d.exp.choices, key=lambda c: d.exp.nodes[c]["slot"])
    for uid in (1, 2, 3):
        add_player(d, uid)
    labels = [label for _, _, label in d.order_choices(store.get_player(1))]
    assert labels[0].startswith("Take the upper path") and labels[1].startswith("Take the lower path")
    assert not d.set_order(1, "p1", "guard", T0 + 60).ok, "only votes (and bandages) at a fork"
    move(d, 1, f"go:{b}", now=T0 + 60)
    move(d, 2, f"go:{b}", now=T0 + 60)
    move(d, 3, f"go:{a}", now=T0 + 60)
    assert d.votes() == {a: ["p3"], b: ["p1", "p2"]}
    assert "voting for the lower path" in d.order_label(f"go:{b}")
    next_round(d)
    assert d.exp.phase == "room" and d.exp.room.node == b and d.exp.trail == [b]
    assert d.exp.nodes[a]["state"] == "passed" and d.exp.nodes[b]["state"] == "here"
    text = "\n".join(lines_of(d))
    assert "The party takes the lower path" in text and "2 for lower" in text


def test_nobody_voting_lets_the_lights_choose():
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(6))
    d.start_expedition(T0)
    add_player(d, 1)
    move(d, 1, "heal:1", now=T0 + 60)
    next_round(d)
    assert d.exp.phase == "room" and d.exp.room.node in d.exp.nodes
    assert any("Nobody chose" in line for line in lines_of(d))


def test_hidden_rooms_show_as_unknown_until_you_walk_in():
    d, _ = make(7)
    nid = next(n for n, node in d.exp.nodes.items() if node["layer"] > 0)
    d.exp.nodes[nid]["hidden"] = True
    assert d.node_kind(nid) == "hidden" and d.node_kind(nid, shown=False) != "hidden"
    d._enter(nid)
    assert d.node_kind(nid) == d.exp.nodes[nid]["kind"]


def test_the_candle_burns_down_with_every_fall_and_the_run_can_fail():
    d, store = make(30)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2)
    p = store.get_player(2)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    store.save_player(p)
    start = d.exp.candle
    for _ in range(12):
        if 1 not in d.exp.members:
            break
        set_hp(store, 1, 1)
        set_hp(store, 2, 999)
        next_round(d)
    assert d.exp.candle == start - 1 and d.exp.falls == {"p1": 1}
    d.exp.candle = 1
    for _ in range(12):
        if not d.exp.active:
            break
        set_hp(store, 2, 1)
        next_round(d)
    assert d.exp.status == "failed" and d.exp.candle == 0
    p = store.get_player(2)
    assert not p.in_expedition and not [i for i in p.items if i.base == "jingle-bell"]
    assert any("No lives left" in line for line in lines_of(d))
    assert any("failed" in n for n in d.notices)
    assert d.tick(d.exp.next_at) and d.exp.number == 2 and d.exp.active
    assert d.exp.candle == d.exp.candle_max and store.get_player(2).level >= 1


def test_a_hearth_heals_relights_and_moves_on():
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(8))
    d.start_expedition(T0)
    add_player(d, 1)
    move(d, 1, f"go:{d.exp.choices[0]}", now=T0 + 60)
    nid = d.exp.choices[0]
    d.exp.nodes[nid]["kind"] = "hearth"
    set_hp(store, 1, 1)
    p = store.get_player(1)
    p.effects = {"blind": 2}
    store.save_player(p)
    d.exp.candle = 3
    next_round(d)
    p = store.get_player(1)
    assert p.hp > 1 and not p.effects and d.exp.candle == 3 + ex.HEARTH_RELIGHT
    assert d.exp.nodes[nid]["state"] == "cleared" and d.exp.room.node != nid or d.exp.phase == "crossroads"


def test_odd_finds_take_one_poke_and_do_something():
    outcomes = set()
    for seed in range(60):
        d, store = make(200 + seed)
        add_player(d, 1)
        for p in d.exp.room.problems:
            p.resolved = True
        d.exp.room.problems.append(ex.Problem(pid=50, kind="odd", ref="strange-punch-bowl",
                                              name="Strange Punch Bowl", emoji="🥣", size=1))
        labels = [label for _, _, label in d.order_choices(store.get_player(1))]
        assert "Investigate the Strange Punch Bowl" in labels
        set_hp(store, 1, 99)
        move(d, 1, "investigate:50")
        next_round(d)
        text = "\n".join(lines_of(d))
        assert "investigates" in text or "reaches into" in text
        for key in ("unique", "learns something", "candle takes", "everyone heals", "bursts", "It was bait",
                    "find"):
            if key in text:
                outcomes.add(key)
    assert len(outcomes) >= 5, outcomes


def test_uniques_are_found_once_each_and_have_powers():
    p = ch.new_player(CONTENT, 1, "p", "workshop-hammer", T0)
    rng = random.Random(1)
    uniques = [i for i in CONTENT.items.values() if i.unique]
    assert len(uniques) >= 5
    for _ in uniques:
        item = ch.roll_unique(CONTENT, p, 1, rng)
        assert item.rarity == "unique"
        p.add_item(item)
    assert ch.roll_unique(CONTENT, p, 1, rng) is None, "no duplicates"
    assert "🟣" in ch.item_label(CONTENT, p.items[-1])
    broom = next(i for i in p.items if i.base == "befana-broom")
    ch.equip(CONTENT, p, broom)
    assert ch.has_power(CONTENT, p, "sure-hands")


def test_run_twists_change_the_numbers():
    d, store = make(31)
    p = add_player(d, 1)
    teddy = only_monster(d, "feral-teddy")
    d.exp.twists = []
    base = d.hit_chance(p, d.stats(p), teddy)
    d.exp.twists = ["power-cut"]
    assert d.hit_chance(p, d.stats(p), teddy) == base - 10
    p.add_item(ch.Item(id=0, base="candle-stub-lantern", location="offhand"))
    assert d.hit_chance(p, d.stats(p), teddy) == base, "a lantern lights the way"
    d.exp.twists = ["short-wick", "sugar-rush"]
    assert d.twist("coins") == 2 and d.twist("candle") == -2 and d.twist("loot") == 1.5


def test_fights_always_have_a_couple_of_things_going_on():
    d, _ = make(34)
    for floor in (1, 2, 3):
        for seed in range(300):
            d.rng = random.Random(seed)
            room = d._new_room(floor, 1, kind="fight")
            monsters = [p for p in room.problems if p.kind == "monster"]
            low, high = ex.FIGHT_MONSTERS[floor]
            assert low <= len(monsters) <= high and len(monsters) >= 2



def treasure_run(seed, ambush):
    """A party of one votes into a 🎁 treasure room; the chest is (or isn't) an ambush."""
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(seed))
    d.start_expedition(T0)
    add_player(d, 1)
    nid = d.exp.choices[0]
    move(d, 1, f"go:{nid}", now=T0 + 60)
    d.exp.nodes[nid]["kind"] = "treasure"
    saved = ex.TREASURE_AMBUSH
    ex.TREASURE_AMBUSH = {f: (1.0 if ambush else 0.0) for f in saved}
    try:
        next_round(d)
    finally:
        ex.TREASURE_AMBUSH = saved
    return d, store, nid


def test_a_treasure_chest_opens_on_the_way_in():
    d, store, nid = treasure_run(9, ambush=False)
    p = store.get_player(1)
    lines = lines_of(d)
    assert d.exp.nodes[nid]["state"] == "cleared"  # no round spent on it: straight on to the next fork
    assert d.exp.room.node != nid or d.exp.phase == "crossroads"
    assert p.run_coins > 0 and len(p.bag()) >= 2  # starter weapon plus the chest's item
    assert any("chests spring open" in line for line in lines)


def test_sometimes_the_chest_is_an_ambush():
    d, store, nid = treasure_run(9, ambush=True)
    room = d.exp.room
    assert room.node == nid and room.kind == "treasure" and room.ambush and d.exp.phase == "room"
    monsters = [p for p in room.problems if p.kind == "monster"]
    assert len(monsters) >= 2 and not room.cleared
    assert any("Ambush!" in line for line in lines_of(d))
    # an ambush survives a save and load
    assert ex.Expedition.from_dict(d.exp.to_dict()).room.ambush



def test_giving_items_to_a_teammate():
    d, store = make(41)
    for uid in (1, 2, 3):
        add_player(d, uid)
    move(d, 1)
    move(d, 2)  # 1 and 2 are in the party; 3 stays in town
    giver = store.get_player(1)
    gift = giver.add_item(ch.roll_item(CONTENT, 1, random.Random(5), consumables=False))
    gift.location = "bag"
    store.save_player(giver)
    worn = next(i for i in giver.items if i.equipped)
    assert not d.give_item(1, worn.id, 2, T0).ok  # not what you're wearing
    assert not d.give_item(1, gift.id, 1, T0).ok  # not to yourself
    assert not d.give_item(1, gift.id, 3, T0).ok  # on a run: only to someone in the party
    assert not d.give_item(1, gift.id, 99, T0).ok  # nor to someone with no character
    r = d.give_item(1, gift.id, 2, T0)
    assert r.ok, r.message
    giver, taker = store.get_player(1), store.get_player(2)
    assert all(i.base != gift.base or i.rarity != gift.rarity for i in giver.bag())
    got = [i for i in taker.bag() if i.base == gift.base]
    assert got and len({i.id for i in taker.items}) == len(taker.items)  # a fresh id in their kit
    assert any("gave you" in str(n) for n in taker.news)
    assert any("hands" in line for line in d.exp.between)


def test_giving_in_town_goes_to_the_stash_and_uniques_stay_put():
    d, store = make(42)
    add_player(d, 1)
    add_player(d, 2)
    p = store.get_player(1)
    stashed = p.add_item(ch.roll_item(CONTENT, 1, random.Random(6), consumables=False))
    stashed.location = "stash"
    unique = ch.roll_unique(CONTENT, p, 1, random.Random(1))
    unique = p.add_item(unique)
    unique.location = "stash"
    store.save_player(p)
    assert not d.give_item(1, unique.id, 2, T0).ok
    assert d.give_item(1, stashed.id, 2, T0).ok
    assert [i.location for i in store.get_player(2).items if i.base == stashed.base] == ["stash"]

def test_odd_finds_never_come_alone():
    d, _ = make(35)
    for floor in (1, 2, 3):
        for seed in range(300):
            d.rng = random.Random(seed)
            kinds = [p.kind for p in d._new_room(floor, 1, kind="odd").problems]
            assert "odd" in kinds and len(kinds) >= 2


def test_monster_twists_and_elites():
    d, store = make(32)
    sure_hits(d)
    add_player(d, 1)
    elite = d._new_room(2, 2, kind="elite")
    monsters = [p for p in elite.problems if p.kind == "monster"]
    assert len(monsters) == 1 and monsters[0].twist in ex.MONSTER_TWISTS
    assert ex.TWIST_NAMES[monsters[0].twist] in monsters[0].name
    teddy = only_monster(d, "feral-teddy")
    teddy.twist, teddy.done = "regenerating", 30
    move(d, 1, "guard")
    set_hp(store, 1, 99)
    next_round(d)
    assert teddy.done < 30 and any("knits itself" in line for line in lines_of(d))
    gilded = only_monster(d, "feral-teddy")
    gilded.twist = "gilded"
    assert d.material(gilded).id == "gold"


def test_old_expeditions_without_a_map_start_a_fresh_run():
    d, store = make(33)
    add_player(d, 1)
    move(d, 1)
    d.exp.nodes = {}
    assert d.tick(T0 + 60)
    assert d.exp.number == 2 and d.exp.nodes and d.exp.active
    assert not store.get_player(1).in_expedition
    assert "redrawn" in d.exp.between[0]


# --- endings --------------------------------------------------------------------

def test_victory_then_a_short_countdown_to_the_next_expedition():
    d, store = make(13)
    sure_hits(d)
    add_player(d, 1)
    move(d, 1)
    last = CONTENT.last_floor
    d.exp.room = d._new_room(last, 5, boss=True)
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
    assert any("world level rises to 1" in n for n in d.notices)
    assert d.exp.boss in d.exp.world["bosses"]
    assert not d.tick(d.exp.next_at - 1)
    assert d.tick(d.exp.next_at)
    assert d.exp.active and d.exp.number == 2 and d.exp.room.floor == 1
    assert d.exp.world["album"][d.exp.world["bosses"][-1]]["party"][0]["name"] == "p1"
    assert d.world_level() == 1 and d.exp.world["wins"] == 1, "the world level carries into the next run"


def test_a_regions_boss_opens_the_next_region_instead_of_ending_the_run():
    d, store = make(13)
    sure_hits(d)
    add_player(d, 1)
    move(d, 1)
    d.exp.room = d._new_room(2, 4, boss=True)
    assert any(p.ref == "candy-cane-colossus" for p in d.exp.room.problems)
    for p in d.exp.room.problems:
        p.size = 1
    for _ in range(5):
        if d.exp.room.floor != 2:
            break
        set_hp(store, 1, 999)
        move(d, 1)
        next_round(d)
    assert d.exp.active and d.exp.status == "active" and d.exp.room.floor == 3
    assert "candy-cane-colossus" in d.exp.world["bosses"] and d.exp.world["deepest"] == 3
    last = [log for log in d.take_logs() if log.get("scene")][-1]["scene"]
    assert last["people"] and not any(p["fell"] for p in last["people"]), \
        "going home at a floor's end isn't falling"
    assert any("first time ever" in n for n in d.notices)
    assert d.zone_name() == "The Gumdrop Shallows"


def test_the_world_level_makes_monsters_tougher_and_rooms_richer():
    d, _ = make(4)
    add_player(d, 1)
    plain = d._new_room(2, 2, kind="fight")
    d.exp.world["level"] = 5
    d.rng = random.Random(4)
    tough = d._new_room(2, 2, kind="fight")
    d.rng = random.Random(4)
    d.exp.world["level"] = 0
    again = d._new_room(2, 2, kind="fight")
    assert [p.ref for p in again.problems] == [p.ref for p in tough.problems]
    hp = lambda room: sum(p.size for p in room.problems if p.kind == "monster")  # noqa: E731
    assert hp(tough) > hp(again) * 1.3
    d.exp.world["level"] = 5
    assert d.level_push() > 1.15 and d.world_loot() == 1.5
    del plain


def test_an_expedition_nobody_is_in_is_abandoned_after_two_days():
    d, store = make()
    t = T0
    while d.exp.active:
        t = d.exp.next_round_at
        d.tick(t)
    assert d.exp.status == "abandoned" and t - T0 >= ex.IDLE_RESET_SECONDS


# --- whole expeditions: people show up for some of the rounds ----------------------

def simulate(players, days, seed, attendance=0.35, intents=True):
    """Each round, each player shows up with the given chance (more in the evening, less
    at night). When they do, they gear up, pick a move: help a badly hurt teammate, guard
    against a huge blow aimed at them, use their ⚡ special when they can (on whatever is
    winding up, if anything), else attack the weakest monster or deal with what's left.
    Otherwise their standing strategy plays."""
    rng = random.Random(seed)
    d, store = make(seed, intents=intents)
    starters = [s.id for s in CONTENT.starters()]
    for uid in range(1, players + 1):
        add_player(d, uid, rng.choice(starters))
    stats = {"rounds": 0, "falls": 0, "victories": 0, "rooms": 0, "floors": 0, "idle": 0, "acted": 0,
             "failed": 0, "runs": 1, "uniques": 0}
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
                inside = d.inside(uid)
                aimed = inside and any(m.intent.get("kind") == "charged" and m.intent.get("target") == uid
                                       for m in d.open_problems("monster"))
                special = d.special_choices(p) if inside and d.exp.phase == "room" else None
                if hurt and rng.random() < 0.7:
                    order = hurt[0]
                elif aimed and rng.random() < 0.6:
                    order = "guard"
                elif special and special[2] and rng.random() < 0.8:
                    winding = [m for m, _, label in special[1] if "×3" in label or "wind-up" in label]
                    order = winding[0] if winding else special[1][0][0]
                else:
                    choices = [m for m, _, _ in d.order_choices(p) if m != "guard"]
                    monsters = [m for m in choices if m.startswith("attack")]
                    doors = [m for m in choices if m.startswith("go:")]
                    order = (rng.choice(doors) if doors else monsters[0] if monsters
                             else (choices[0] if choices else None))
                if order:
                    d.set_order(uid, f"p{uid}", order, t - 60, once=True)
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
            stats["failed"] += text.count("No lives left")
            stats["uniques"] += text.count("finds a unique")
        if d.exp.number != before:
            stats["runs"] += 1
        if d.exp.status == "victory" and not stats.get(f"won{d.exp.number}"):
            stats[f"won{d.exp.number}"] = True
            stats["victories"] += 1
    stats["deepest"] = max(store.get_player(u).deepest_floor for u in range(1, players + 1))
    stats["level"] = max(store.get_player(u).level for u in range(1, players + 1))
    return stats


def test_whole_expeditions_run_without_errors():
    for players in (1, 4, 10):
        s = simulate(players, days=2, seed=players)
        assert s["rounds"] > 0 and 1 <= s["deepest"] <= CONTENT.last_floor


# --- intents: what monsters will do next ------------------------------------------

class sure_blows:
    """Every monster blow lands (to test what it does, not whether it hits)."""
    def __enter__(self):
        self.saved = ex.MONSTER_ACCURACY
        ex.MONSTER_ACCURACY = 1000

    def __exit__(self, *a):
        ex.MONSTER_ACCURACY = self.saved


def intent_room(seed, players=((1, "workshop-hammer"),), ref="feral-teddy"):
    """A real-intents fight with one big monster of this kind and these people in it, who
    never fall over (their HP isn't capped)."""
    d, store = make(seed, intents=True)
    for uid, starter in players:
        add_player(d, uid, starter)
    m = only_monster(d, ref)
    for uid, _ in players:
        move(d, uid, "guard")
        set_hp(store, uid, 999)
    d._clamp = lambda p: None
    return d, store, m


def blows_on(lines, name):
    return [line for line in lines if f"**{name}** **−" in line]


def test_every_monster_plans_its_next_move():
    d, store = make(60, intents=True)
    add_player(d, 1)
    sturdy(d)
    assert all(m.intent.get("kind") in INTENTS + ("charged",) for m in d.open_problems("monster"))
    move(d, 1)
    set_hp(store, 1, 999)
    d._clamp = lambda p: None
    next_round(d)
    assert all(m.intent.get("kind") in INTENTS + ("charged",) for m in d.open_problems("monster"))
    singles = [m for m in d.open_problems("monster") if m.intent["kind"] in ("single", "windup")]
    assert all(m.intent["target"] == 1 for m in singles), "it names who it's after"


def test_a_huge_blow_cant_be_dodged_and_lands_three_times_as_hard():
    d, store = make(31)
    add_player(d, 1)
    sturdy(d)
    m = monster(d)
    d.stats = (lambda real: lambda p: {**real(p), "dodge": 95})(d.stats)
    d.rng.random = lambda: 0.99  # a roll that misses anyone this nimble
    p = store.get_player(1)
    p.hp = 20
    d._strike(m, p, None)
    assert p.hp == 20, "an ordinary blow can be dodged"
    d._strike(m, p, None, scale=ex.CHARGE_DAMAGE, big=True)
    assert p.hp < 20, "a huge blow can't"


def test_a_wind_up_lands_a_huge_blow_the_round_after():
    d, store, m = intent_room(61, players=((1, "workshop-hammer"), (2, "workshop-hammer")))
    m.intent = {"kind": "windup", "target": 2}
    d.hit_chance = lambda *a, **k: 0
    with sure_blows():
        move(d, 1, f"attack:{m.pid}")
        move(d, 2, f"attack:{m.pid}")
        next_round(d)
        lines = lines_of(d)
        assert any("winds up" in line and "p2" in line for line in lines)
        assert not blows_on(lines, "p1") and not blows_on(lines, "p2"), "no blow while it winds up"
        assert m.intent == {"kind": "charged", "target": 2}
        move(d, 1, f"attack:{m.pid}")
        move(d, 2, f"attack:{m.pid}")
        next_round(d)
        big = [line for line in blows_on(lines_of(d), "p2") if "with everything it has" in line]
        assert big
        assert m.intent.get("kind") not in ("charged", "windup"), "no wind-up straight after"


def test_a_smash_stuns_and_breaks_a_wind_up():
    d, store, m = intent_room(62, players=((1, "workshop-hammer"), (2, "workshop-hammer")))
    sure_hits(d)
    store.get_player(1).stamina = 2
    p = store.get_player(1)
    p.stamina = 2
    store.save_player(p)
    m.intent = {"kind": "charged", "target": 2}
    with sure_blows():
        move(d, 1, f"special:{m.pid}")
        move(d, 2, "guard")
        next_round(d)
    lines = lines_of(d)
    assert any("uses **Smash**" in line for line in lines) and any("stunned!" in line for line in lines)
    assert any("wind-up is broken" in line for line in lines)
    assert not any("with everything it has" in line for line in lines)
    assert store.get_player(1).stamina == 1, "spent 2, then +1 for acting"


def test_a_sweep_hits_everyone_and_a_guard_only_covers_themselves():
    d, store, m = intent_room(63, players=((1, "workshop-hammer"), (2, "workshop-hammer"), (3, "workshop-hammer")))
    m.intent = {"kind": "sweep", "target": 0}
    d.hit_chance = lambda *a, **k: 0
    with sure_blows():
        move(d, 1, "guard")
        move(d, 2, f"attack:{m.pid}")
        move(d, 3, f"attack:{m.pid}")
        next_round(d)
    lines = lines_of(d)
    assert any("lashes out at everyone" in line for line in lines)
    for name in ("p1", "p2", "p3"):
        assert blows_on(lines, name), name
    assert all("shield takes" not in line for line in lines), "a guard can't cover anyone else from a sweep"
    assert any("(blocked)" in line for line in blows_on(lines, "p1"))


def test_curled_up_takes_half_and_impale_goes_straight_through():
    d, store, m = intent_room(66, players=((1, "workshop-hammer"), (2, "peppermint-pole")))
    sure_hits(d)
    m.intent = {"kind": "shield", "target": 0}
    p = store.get_player(2)
    p.stamina = 2
    store.save_player(p)
    with sure_blows():
        move(d, 1, f"attack:{m.pid}")
        move(d, 2, f"special:{m.pid}")
        next_round(d)
    lines = lines_of(d)
    hammer = [line for line in lines if line.startswith("⚔️ **p1**")]
    spear = [line for line in lines if line.startswith("⚔️ **p2**")]
    assert hammer and "curled up: half" in hammer[0]
    assert spear and "curled up" not in spear[0]
    assert any("stays curled up" in line for line in lines)
    assert not blows_on(lines, "p1") and not blows_on(lines, "p2")


def test_a_call_for_backup_brings_in_another_monster_but_not_forever():
    d, store, m = intent_room(65)
    m.intent = {"kind": "summon", "target": 0}
    d.hit_chance = lambda *a, **k: 0
    move(d, 1, f"attack:{m.pid}")
    next_round(d)
    assert len(d.open_problems("monster")) == 2 and m.calls == 1
    assert any("calls for backup" in line for line in lines_of(d))
    assert all(x.intent for x in d.open_problems("monster")), "the newcomer has a plan too"
    m.calls = ex.MAX_CALLS
    for _ in range(30):
        d._plan(m)
        assert m.intent["kind"] != "summon"


# --- stamina and special moves --------------------------------------------------

def test_stamina_builds_a_point_a_round_and_specials_cost_it():
    d, store, m = intent_room(66)
    d._plan = lambda x: x.intent.update(kind="shield", target=0)  # nobody gets hurt
    m.intent = {"kind": "shield", "target": 0}
    assert store.get_player(1).stamina == 1, "you join with 1"
    r = d.set_order(1, "p1", f"special:{m.pid}", T0)
    assert not r.ok and "needs 2" in r.message
    for want in (2, 3, 3):
        move(d, 1, "guard")
        next_round(d)
        assert store.get_player(1).stamina == want
    assert d.special_choices(store.get_player(1))[2], "ready"
    move(d, 1, f"special:{m.pid}")
    next_round(d)
    assert store.get_player(1).stamina == 2


def test_find_the_gap_never_misses_and_hits_a_wind_up_three_times_as_hard():
    d, store, m = intent_room(67, players=((1, "candy-cane-shiv"),))
    d.hit_chance = lambda *a, **k: 0
    m.intent = {"kind": "windup", "target": 1}
    p = store.get_player(1)
    p.stamina = 2
    store.save_player(p)
    choices = d.special_choices(p)[1]
    assert any("×3" in label for _, _, label in choices)
    move(d, 1, f"special:{m.pid}")
    next_round(d)
    assert m.done > 0 and any("Find the Gap" in line for line in lines_of(d))


def test_lash_them_all_and_recite_reach_every_monster():
    d, store = make(68, intents=True)
    add_player(d, 1, "tinsel-whip")
    add_player(d, 2, "elf-manual")
    sure_hits(d)
    sturdy(d)
    d._clamp = lambda p: None
    for uid, cost in ((1, 3), (2, 2)):
        move(d, uid, "guard")
        p = store.get_player(uid)
        p.stamina, p.hp = cost, 999
        store.save_player(p)
    move(d, 1, "special")
    move(d, 2, "special")
    monsters = d.open_problems("monster")
    assert len(monsters) >= 2
    next_round(d)
    lines = lines_of(d)
    assert all(m.done > 0 for m in monsters), "the lash reached them all, and they burned"
    assert any("Lash Them All" in line for line in lines) and any("are **burning**" in line for line in lines)
    for m in monsters:
        mat = d.material(m)
        assert d.exp.known.get(mat.id) == {mat.weak: "weak", mat.resist: "resist"}


# --- lives ---------------------------------------------------------------------

def test_a_run_has_lives_and_a_hearth_gives_one_back():
    d, store = make(69)
    assert d.exp.lives and d.exp.candle == d.exp.candle_max == ex.LIVES + (d.twist("candle", 0) or 0)
    d.exp.rounds_lit = 7
    d._burn()
    assert d.exp.candle == d.exp.candle_max, "nothing burns down by the hour any more"


def test_a_run_from_before_turns_its_candle_into_lives():
    d, store = make(70)
    d.exp.lives, d.exp.candle, d.exp.candle_max, d.exp.twists = False, 9, 16, []
    for m in d.open_problems("monster"):
        m.intent = {}
    d.tick(T0 + 60)
    assert d.exp.lives and d.exp.candle_max == ex.LIVES and d.exp.candle == 4
    assert any("now counts lives" in line for line in d.exp.between)
    assert all(m.intent for m in d.open_problems("monster")), "monsters from before get a plan"


def test_hp_never_shows_above_the_max_and_twisted_names_read_right():
    d, store = make(71)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    set_hp(store, 1, 50)
    next_round(d)
    p = store.get_player(1)
    assert p.hp <= d.stats(p)["max_hp"]
    assert ex.twisted_name("giant", "The Present That Breathes") == "The Giant Present That Breathes"
    assert ex.twisted_name("armored", "Feral Teddy") == "Armored Feral Teddy"
    m = monster(d)
    m.twist, m.name = "giant", "Giant The Present That Breathes"
    m.ref = "breathing-present"
    d.tick(T0 + 61)
    assert m.name == "The Giant Present That Breathes"



def test_rounds_count_per_room_and_rooms_are_named_floor_dash_step():
    d, store = make(3)
    add_player(d, 1)
    sturdy(d)
    harmless(d)
    for _ in range(2):
        move(d, 1)
        next_round(d)
    titles = [log["title"] for log in d.take_logs()]
    name = d.room_def().name
    assert titles == [f"Floor 1-1 · {name} · Round 1", f"Floor 1-1 · {name} · Round 2"], titles
    assert d.place() == "Floor 1-1" and d.next_round_label() == "Round 3"
    assert d.exp.round_no == 2  # the whole run still keeps its total
    nxt = next(nid for nid, n in d.exp.nodes.items() if n["floor"] == 1 and n["layer"] == 1)
    d._enter(nxt)
    assert d.place() == "Floor 1-2" and d.exp.room.rounds == 0 and d.next_round_label() == "Round 1"
    # a save from before rooms counted rounds picks up from the longest fighter there
    data = json.loads(json.dumps(d.exp.to_dict()))
    del data["room"]["rounds"]
    data["room"]["participants"] = {"1": 5, "2": 3}
    assert ex.Expedition.from_dict(data).room.rounds == 5
    data["room"]["participants"] = {}
    assert ex.Expedition.from_dict(data).room.rounds == 0



def test_every_round_is_kept_in_the_history():
    d, store = make(4)
    add_player(d, 1)
    add_player(d, 2)
    sturdy(d)
    move(d, 1)
    move(d, 2, "guard")
    next_round(d)
    d.exp.orders.clear()  # as if nobody had picked: their strategies take over
    next_round(d)
    h = store.history
    assert len(h) == 2 and [e["room_round"] for e in h] == [1, 2], h
    first = h[0]
    assert first["kind"] == "room" and first["floor"] == 1 and first["step"] == 1
    orders = {p["id"]: p["order"] for p in first["before"]["party"]}
    assert orders[1].startswith("attack:") and orders[2] == "guard", orders
    assert all(p["order"] is None for p in h[1]["before"]["party"])
    assert first["before"]["foes"] and "lines" in first and json.dumps(first)
    assert any("Balanced · attack" in line for line in h[1]["lines"])
    # a store without a history is fine, and a broken one never stops the game
    del store.history
    store.record_round = lambda e: 1 / 0
    move(d, 1)
    next_round(d)
    assert d.exp.room.rounds == 3



def test_a_run_can_be_restarted_and_everyone_inside_keeps_their_loot():
    d, store = make(5)
    add_player(d, 1)
    sturdy(d)
    move(d, 1)
    next_round(d)
    p = store.get_player(1)
    loot = p.add_item(ch.roll_item(d.content, 1, random.Random(2), consumables=False))
    loot.location = "bag"
    p.run_coins = 40
    store.save_player(p)
    number = d.exp.number
    known = dict(d.exp.known)
    d.restart_run(1_800_000_000, "new art.")
    p = store.get_player(1)
    assert d.exp.number == number + 1 and d.exp.active and not d.exp.members
    assert d.exp.room.rounds == 0 and d.exp.known == known
    assert any(i.base == loot.base and i.location == "stash" for i in p.items), "the bag goes home safe"
    assert p.run_coins == 0 and p.coins >= 40 and not p.in_expedition
    assert any("closed early" in n for n in d.notices) and any("closed early" in n for n in p.news)
    d.restart_run(1_800_000_100, "again.")  # with nobody inside, it just opens the next run
    assert d.exp.number == number + 2


def test_monsters_toughen_for_a_party_well_above_the_floor():
    weak, _ = make(12)
    strong, store = make(12)
    add_player(weak, 1, level=1)
    add_player(strong, 1, level=6)  # floor 1 is level 1: 4 levels beyond the grace
    weak.set_order(1, "p1", f"attack:{monster(weak).pid}", T0)
    strong.set_order(1, "p1", f"attack:{monster(strong).pid}", T0)
    assert weak.level_over() == 0 and strong.level_over() == 4
    sizes = [m.size for m in strong.open_problems("monster")]
    base = [m.size for m in weak.open_problems("monster")]
    assert all(s > b for s, b in zip(sizes, base)), (sizes, base)
    assert strong.exp.room.over == 4 and any("toughen up" in line for line in strong.exp.between)
    assert abs(strong.level_push() - (1 + 4 * ex.LEVEL_DAMAGE)) < 1e-9 and weak.level_push() == 1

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
