"""Every dungeon message must stay within Discord's limits for Components V2 messages
(40 components, 4000 characters), however crowded a room gets: the room board, the
private panel and the round log. Run: python tests/test_dungeon_layout.py"""
import asyncio
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.dungeon import render  # noqa: E402
from src.dungeon.engine import characters as ch  # noqa: E402
from src.dungeon.engine import expedition as ex  # noqa: E402
from src.dungeon.engine.content import load_content  # noqa: E402

CONTENT = load_content()
NOW = 1_800_000_000.0
REFS = {"monster": "porcelain-doll", "lock": "locked-toy-chest", "trap": "jingle-tripwire",
        "hazard": "jack-in-the-box"}


def crowded_room(seed):
    rng = random.Random(seed)
    d = ex.Dungeon(CONTENT, ex.MemoryStore(), rng)
    d.start_expedition(NOW)
    d.exp.twists = list(CONTENT.twists)[:2]
    at_fork = rng.random() < .4
    if not at_fork:
        d._enter(d.exp.choices[0])
    for k in range(rng.randint(0, 15) if not at_fork else 0):
        kind = rng.choice(list(REFS))
        d.exp.room.problems.append(ex.Problem(
            pid=500 + k, kind=kind, ref=REFS[kind], name="A Very Long Monster Name Indeed " * 2, emoji="🎎",
            size=999, timer=3, boss=rng.random() < .2, resolved=rng.random() < .3,
            stunned=rng.random() < .3, effects={"bleed": 2, "burn": 1} if rng.random() < .5 else {},
            intent={"kind": rng.choice(["single", "sweep", "windup", "charged", "shield", "summon"]), "target": 1}))
    if rng.random() < .5:  # everything found out: the longest weakness lines
        d.exp.known = {m: {mat.weak: "weak", mat.resist: "resist"} for m, mat in CONTENT.materials.items()}
    for uid in range(1, rng.randint(1, 60)):
        p = ch.new_player(CONTENT, uid, "Ꮇ" * 32, "workshop-hammer", NOW)
        p.hp = rng.randint(1, 40)
        p.stamina = rng.randint(0, 3)
        if rng.random() < .5:
            p.effects = {"bleed": 2, "daze": 1, "blind": 2, "tangle": 1}
        for _ in range(rng.randint(0, 6)):
            p.add_item(ch.Item(id=0, base=rng.choice(["eggnog", "fruitcake", "hot-cocoa"]), location="bag"))
        ch.add_news(p, "x" * 300)
        d.store.save_player(p)
        if rng.random() < .8:
            d.exp.members.append(uid)
            if rng.random() < .6:
                d.exp.orders[str(uid)] = rng.choice(
                    [f"go:{c}" for c in d.exp.choices] if at_fork else ["guard", f"heal:{uid}", "attack:500", "attack:1"])
        else:
            p.recover_until = NOW + 7200
            d.store.save_player(p)
        d.exp.last_seen[str(uid)] = NOW - rng.random() * 3600
    d.exp.between += ["y" * 200] * rng.randint(0, 12)
    if rng.random() < .2:
        d.exp.status = rng.choice(["victory", "abandoned", "failed"])
        d.exp.ended_at = NOW
        d.exp.falls = {f"{'Ꮇ' * 32}{i}": i for i in range(30)}
        d.exp.found = [f"{'Ꮇ' * 32}: Krampus's Switch"] * 12
        d.exp.next_at = NOW + 180
    return d, rng


def check(view, what):
    count = len(list(view.walk_children()))
    assert count <= 40, f"{what}: {count} components"
    assert view.content_length() <= 4000, f"{what}: {view.content_length()} characters"
    view.to_components()


def test_every_message_stays_within_discord_limits():
    async def run():  # discord.py views need a running event loop
        for seed in range(200):
            d, rng = crowded_room(seed)
            check(render.room_layout(d, NOW), f"board {seed}")
            player = d.player(rng.choice(d.exp.members)) if d.exp.members else d.player(1)
            if player:
                check(render.orders_panel(d, player, "z" * 500, NOW), f"panel {seed}")
            log = {"title": "Round 99 · Floor 3 · " + "Long Room " * 10,
                   "lines": ["⚔️ " + "w" * 150] * rng.randint(0, 120), "floor": 1}
            check(render.round_log_view(d, log), f"round log {seed}")
            if d.exp.active:
                check(render.map_view(d), f"map {seed}")
            elif d.exp.status in ("victory", "failed"):
                check(render.run_record(d), f"run record {seed}")
            if seed % 20 == 0:
                view, files = render.runs_announcement(d)
                check(view, "runs announcement")
                assert render.mapdraw.draw_map(d)[:2] == b"\xff\xd8", "a JPEG"
    asyncio.run(run())


def text_of(view):
    out = []
    for c in view.walk_children():
        if isinstance(getattr(c, "content", None), str):
            out.append(c.content)
        if getattr(c, "placeholder", None):
            out.append(c.placeholder)
        if getattr(c, "label", None):
            out.append(c.label)
    return "\n".join(out)


def test_the_board_shows_intents_stamina_and_lives_and_the_panel_a_special():
    async def run():
        d = ex.Dungeon(CONTENT, ex.MemoryStore(), random.Random(3))
        d.start_expedition(NOW)
        d.exp.nodes[d.exp.choices[0]]["kind"] = "fight"
        d._enter(d.exp.choices[0])
        p = ch.new_player(CONTENT, 1, "Lemon", "workshop-hammer", NOW)
        d.store.save_player(p)
        m = d.open_problems("monster")[0]
        assert d.set_order(1, "Lemon", f"attack:{m.pid}", NOW).ok
        m.intent = {"kind": "charged", "target": 1}
        board = text_of(render.room_layout(d, NOW))
        assert "huge blow on **Lemon**" in board and "⚡1" in board and "lives" in board
        panel = text_of(render.orders_panel(d, d.player(1), None, NOW))
        assert "Smash: needs 2⚡ (you have 1)" in panel and "**Smash** (2⚡)" in panel
        p = d.player(1)
        p.stamina = 2
        d.store.save_player(p)
        panel = text_of(render.orders_panel(d, d.player(1), None, NOW))
        assert "🔨 Smash (2⚡) on…" in panel
        d.exp.room.problems = [m]
        assert d.set_order(1, "Lemon", f"special:{m.pid}", NOW).ok
        assert "🔨 Smash on" in text_of(render.room_layout(d, NOW))
    asyncio.run(run())


if __name__ == "__main__":
    test_every_message_stays_within_discord_limits()
    test_the_board_shows_intents_stamina_and_lives_and_the_panel_a_special()
    print("ALL PASSED")
