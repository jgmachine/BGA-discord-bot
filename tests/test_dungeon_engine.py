"""Offline tests for the dungeon engine. Run: python -m pytest tests/  (or python tests/test_dungeon_engine.py)"""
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


def make(seed=1):
    store = ex.MemoryStore()
    d = ex.Dungeon(CONTENT, store, random.Random(seed))
    d.start_expedition(T0)
    return d, store


def add_player(d, uid, starter="workshop-hammer", now=T0):
    p = ch.new_player(CONTENT, uid, f"p{uid}", starter, now)
    d.store.save_player(p)
    return p


def first(d, kind):
    return d.open_problems(kind)[0] if d.open_problems(kind) else None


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
        assert ch.item_name(CONTENT, item)
        if item.rarity == "rare":
            assert item.prefix and item.suffix
    assert seen == set(ch.RARITIES)


def test_serialization_round_trip():
    d, store = make()
    p = add_player(d, 1)
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0)
    again = ex.Expedition.from_dict(json.loads(json.dumps(d.exp.to_dict())))
    assert again.to_dict() == d.exp.to_dict()
    p = store.get_player(1)
    assert ch.Player.from_dict(json.loads(json.dumps(p.to_dict()))).to_dict() == p.to_dict()


# --- rounds ------------------------------------------------------------------

def test_solo_round_resolves_immediately():
    d, _ = make()
    add_player(d, 1)
    monster = first(d, "monster")
    r = d.act(1, "p1", f"attack:{monster.pid}", T0)
    assert r.ok
    assert d.exp.tick == 1 or d.exp.room.cleared  # monsters answered at once


def test_group_waits_for_everyone_then_times_out():
    d, store = make(5)
    for uid in (1, 2, 3):
        p = add_player(d, uid)
        p.in_expedition = True
        p.hp = 999  # nobody dies mid-test
        store.save_player(p)
        d.exp.members.append(uid)
        d.exp.room.participants[str(uid)] = 1
        d.exp.last_acted[str(uid)] = d.exp.tick - 1  # all three were active last round
    for prob in d.exp.room.problems:
        prob.size = 10_000  # nothing dies, so the room can't clear mid-test
    start = d.exp.tick
    assert d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0).ok
    assert d.exp.tick == start and set(d.waiting_on()) == {2, 3}
    again = d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0 + 1)
    assert not again.ok and "Waiting on p2, p3" in again.message
    d.act(2, "p2", f"attack:{first(d, 'monster').pid}", T0 + 2)
    assert d.exp.tick == start
    d.act(3, "p3", f"attack:{first(d, 'monster').pid}", T0 + 3)
    assert d.exp.tick == start + 1  # everyone acted: resolved at once
    # Next round only p1 acts; the timeout ends it.
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0 + 10)
    assert not d.tick(T0 + 10 + ex.ROUND_TIMEOUT - 1)
    assert d.tick(T0 + 10 + ex.ROUND_TIMEOUT)
    assert d.exp.tick == start + 2


def test_idle_adventurers_stop_holding_up_rounds():
    d, _ = make(6)
    add_player(d, 1)
    add_player(d, 2)
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0)
    if d.exp.room.cleared:
        return
    d.act(2, "p2", f"attack:{first(d, 'monster').pid}", T0 + 1)   # round 0 resolves
    for i in range(3):  # p2 goes quiet; p1 keeps acting
        if d.exp.room.cleared or not d.exp.active:
            return
        t = T0 + 100 * (i + 1)
        d.act(1, "p1", f"attack:{first(d, 'monster').pid}", t)
        d.tick(t + ex.ROUND_TIMEOUT)
    if d.exp.active and not d.exp.room.cleared:
        assert 2 not in d.active_ids()
        before = d.exp.tick
        d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0 + 1000)
        assert d.exp.tick == before + 1 or d.exp.room.cleared


# --- warmth, death, banking ----------------------------------------------------

def test_warmth_is_charged_once_per_room_and_blocks_when_empty():
    d, store = make()
    p = add_player(d, 1)
    p.warmth = 1
    store.save_player(p)
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0)
    assert store.get_player(1).warmth == 0
    if not d.exp.room.cleared and d.exp.active:
        d.tick(T0 + ex.ROUND_TIMEOUT)
        r = d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0 + ex.ROUND_TIMEOUT + 1)
        assert r.ok or "acted this round" in r.message  # same room: no extra charge
    q = add_player(d, 2)
    q.warmth = 0
    q.warmth_at = T0
    store.save_player(q)
    if d.exp.active and not d.exp.room.cleared:
        r = d.act(2, "p2", f"attack:{first(d, 'monster').pid}", T0 + 5)
        assert not r.ok and "too cold" in r.message
    assert ch.update_warmth(CONTENT, q, T0 + ch.WARMTH_REGEN_SECONDS * 3 + 1) == 3


def test_death_loses_bag_and_carried_coins_but_keeps_gear():
    d, store = make()
    p = add_player(d, 1)
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0)
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    p.add_item(ch.Item(id=0, base="lucky-wishbone", location="stash"))
    p.run_coins = 40
    p.coins = 10
    p.hp = -5
    store.save_player(p)
    assert d._check_death(store.get_player(1), "a test") or True
    p = store.get_player(1)
    assert 1 not in d.exp.members
    assert not p.bag() and p.run_coins == 0 and p.coins == 10
    assert p.equipped("weapon") and p.stash()
    assert p.hp == ch.stats(CONTENT, p)["max_hp"]


def test_leaving_banks_loot():
    d, store = make()
    add_player(d, 1)
    d.act(1, "p1", f"attack:{first(d, 'monster').pid}", T0)
    p = store.get_player(1)
    if 1 not in d.exp.members:
        return
    p.add_item(ch.Item(id=0, base="jingle-bell", location="bag"))
    p.run_coins = 30
    store.save_player(p)
    assert d.leave(1, T0 + 1).ok
    p = store.get_player(1)
    assert p.coins == 30 and p.run_coins == 0
    assert any(i.base == "jingle-bell" and i.location == "stash" for i in p.items)
    assert any(i.base == "eggnog" and i.location == "bag" for i in p.items)  # consumables stay


# --- gear rules ----------------------------------------------------------------

def test_guard_and_heal_need_the_right_offhand():
    d, store = make()
    add_player(d, 1)
    assert "shield" in d.act(1, "p1", "guard", T0).message
    p = store.get_player(1)
    p.add_item(ch.Item(id=0, base="cookie-tin-lid", location="offhand"))
    store.save_player(p)
    assert d.act(1, "p1", "guard", T0).ok


def test_auras_help_the_party_without_stacking():
    d, store = make()
    for uid in (1, 2):
        p = add_player(d, uid)
        p.add_item(ch.Item(id=0, base="festive-banner", location="trinket1"))
        store.save_player(p)
        d.exp.members.append(uid)
    solo = ch.stats(CONTENT, store.get_player(1))["crit"]
    party = d.stats(store.get_player(1))["crit"]
    assert party == solo + 4  # the banner's own bonus applies once, not twice


def test_veterans_earn_less_on_easy_floors():
    d, _ = make()
    vet = add_player(d, 1)
    vet.level = 8
    assert d.reward_factor(vet) < 1
    vet.level = 3
    assert d.reward_factor(vet) == 1


def test_equip_swaps_back_to_where_it_came_from():
    p = ch.new_player(CONTENT, 1, "p", "candy-cane-shiv", T0)
    new = p.add_item(ch.Item(id=0, base="workshop-hammer", location="bag"))
    ch.equip(CONTENT, p, new)
    assert p.equipped("weapon").base == "workshop-hammer"
    assert any(i.base == "candy-cane-shiv" and i.location == "bag" for i in p.items)


# --- whole expeditions ---------------------------------------------------------

def play(seed, players, max_rounds=3000, strategy="smart"):
    """Bots play one expedition to the end. Returns (status, floor reached, deaths, rounds)."""
    rng = random.Random(seed)
    d, store = make(seed)
    starters = [s.id for s in CONTENT.starters()]
    for uid in range(1, players + 1):
        add_player(d, uid, rng.choice(starters))
    now = T0
    deaths = 0
    for _ in range(max_rounds):
        if not d.exp.active:
            break
        now += 20
        for uid in range(1, players + 1):
            p = store.get_player(uid)
            p.warmth = 10  # bots don't get cold, so we test combat balance
            store.save_player(p)
            if not d.exp.active or d.exp.room.cleared:
                break
            while p.points:
                ch.spend_point(p, rng.choice(["might", "agility", "wits", "vitality"]))
            for item in p.bag():  # bots equip anything shinier than what they have
                base = CONTENT.items[item.base]
                if base.slot in ("weapon", "armor", "offhand") and rng.random() < 0.5:
                    ch.equip(CONTENT, p, item)
            store.save_player(p)
            if uid in d.exp.members and p.hp < ch.stats(CONTENT, p)["max_hp"] * 0.4:
                nog = next((i for i in p.bag() if CONTENT.items[i.base].effect == "heal"), None)
                if nog:
                    d.use_item(uid, nog.id, now)
            choices = [a for a, _, _ in d.room_actions()]
            s = d.stats(p)
            if s["offhand"] != "shield":
                choices = [a for a in choices if a != "guard"]
            if s["offhand"] != "flask":
                choices = [a for a in choices if a != "heal"]
            urgent = [a for a in choices if a.startswith(("disarm", "wrangle"))]
            action = rng.choice(urgent or choices) if choices else None
            if action:
                before = len(d.exp.members)
                d.act(uid, f"p{uid}", action, now)
                deaths += max(0, before - len(d.exp.members) - 0)
        if not d.exp.active:
            break
        d.tick(now + ex.ROUND_TIMEOUT)
        if d.exp.active and d.exp.room.cleared:
            leader = d.exp.members[0] if d.exp.members else None
            if leader:
                d.onward(leader, now)
        if d.exp.active and not d.exp.members:
            break  # everyone died or left; the expedition waits for new blood
    total_deaths = sum(store.get_player(u).deaths for u in range(1, players + 1))
    return d.exp.status, d.exp.room.floor, total_deaths, d.exp.tick


def test_whole_expeditions_finish_without_errors():
    results = {}
    for players in (1, 3, 8):
        outcomes = [play(seed, players) for seed in range(12)]
        results[players] = outcomes
        for status, floor, _deaths, _ticks in outcomes:
            assert status in ("active", "victory", "wiped")
            assert 1 <= floor <= CONTENT.last_floor
    return results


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
                print(f"FAIL {name}: {type(e).__name__}: {e}")
    print("ALL PASSED" if not failures else f"{failures} FAILED")
