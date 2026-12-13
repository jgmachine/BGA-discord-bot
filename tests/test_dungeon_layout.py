"""The shared room message must stay within Discord's limits for Components V2 messages
(40 components, 4000 characters), however crowded a room gets.
Run: python tests/test_dungeon_layout.py"""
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
REFS = {"monster": "porcelain-doll", "lock": "locked-toy-chest", "trap": "jingle-tripwire",
        "hazard": "jack-in-the-box"}


def crowded_room(seed):
    rng = random.Random(seed)
    d = ex.Dungeon(CONTENT, ex.MemoryStore(), rng)
    d.start_expedition(1e9)
    for k in range(rng.randint(0, 15)):
        kind = rng.choice(list(REFS))
        d.exp.room.problems.append(ex.Problem(
            pid=500 + k, kind=kind, ref=REFS[kind], name="A Very Long Monster Name Indeed " * 2, emoji="🎎",
            size=999, timer=3, boss=rng.random() < .2, resolved=rng.random() < .3))
    for uid in range(1, rng.randint(1, 60)):
        p = ch.new_player(CONTENT, uid, "Ꮇ" * 32, "workshop-hammer", 1e9)
        d.store.save_player(p)
        d.exp.members.append(uid)
        seen = 1e9 - rng.random() * 3600  # some here now, some resting
        d.exp.last_seen[str(uid)] = seen
        d.exp.room.seen[str(uid)] = seen
    if rng.random() < .5 and d.exp.members:
        d.exp.guard = {"uid": d.exp.members[0], "until": 1e9 + 300}
    d.exp.feed += ["x" * 180] * 10
    if rng.random() < .2:
        d.exp.status = rng.choice(["victory", "abandoned"])
        d.exp.next_at = 1e9 + 180
    return d


def test_room_layout_stays_within_discord_limits():
    async def run():  # discord.py views need a running event loop
        for seed in range(200):
            view = render.room_layout(crowded_room(seed), 1e9)
            count = len(list(view.walk_children()))
            assert count <= 40, f"seed {seed}: {count} components"
            assert view.content_length() <= 4000, f"seed {seed}: {view.content_length()} characters"
            view.to_components()
    asyncio.run(run())


if __name__ == "__main__":
    test_room_layout_stays_within_discord_limits()
    print("ALL PASSED")
