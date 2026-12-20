"""Exercise idle play, a local SQLite restart and Discord interactions without network access."""
import asyncio
import json
import random
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from src.dungeon import render
from src.dungeon.cog import DungeonCog
from src.dungeon.db import DungeonDatabase, SqliteStore
from src.dungeon.engine import characters as ch
from src.dungeon.engine import expedition as ex
from src.dungeon.engine.content import load_content

CONTENT = load_content()
NOW = 1_800_000_000


def party(store=None):
    d = ex.Dungeon(CONTENT, store or ex.MemoryStore(), random.Random(2))
    d.start_expedition(NOW)
    nid = d.exp.choices[0]
    d.exp.nodes[nid]["kind"] = "fight"
    d._enter(nid)
    m = d.open_problems("monster")[0]
    d.exp.room.problems = [m]
    m.size = 999
    for uid in (1, 2, 3):
        name = f"Pal{uid}"
        d.store.save_player(ch.new_player(CONTENT, uid, name, "workshop-hammer", NOW))
        assert d.set_order(uid, name, f"attack:{m.pid}", NOW, once=True).ok
    return d, m


def test_guardian_then_thanks_once_after_sqlite_restart():
    with tempfile.TemporaryDirectory() as tmp:
        db = DungeonDatabase(Path(tmp) / "game.db")
        db.create_tables()
        d, m = party(SqliteStore(db))
        m.intent = {"kind": "charged", "target": 2}
        d.hit_chance = lambda *args, **kwargs: 0  # no random hammer stun before the guard can act
        assert d.choose_stance(1, "guardian").ok
        assert not d.choose_stance(1, "anything").ok
        d.tick(d.exp.next_round_at)
        d = ex.Dungeon(CONTENT, SqliteStore(db), random.Random(3))
        assert d.player(1).stance == "guardian"
        assert d.exp.orders == {} and not d.exp.once
        assert d.player(2).helpers == {"1": "Pal1"}
        assert not d.thank(3, 1).ok
        assert d.thank(2, 1).ok
        assert not d.thank(2, 1).ok
        assert any("cocoa" in line for line in d.take_news(d.player(1)))
        assert "stepped in front" in d.exp.highlights[0]
        assert json.loads(db.round_entry(1, 1))["kind"] == "room"


def test_medic_scout_and_striker_use_their_roles():
    d, m = party()
    for uid, stance in enumerate(("medic", "scout", "striker"), 1):
        d.choose_stance(uid, stance)
    p = d.player(3)
    p.hp, p.stamina = 1, 2
    d.store.save_player(p)
    m.intent = {"kind": "windup", "target": 1}
    d.exp.room.problems.append(ex.Problem(pid=98, kind="hazard", ref="jack-in-the-box",
                                          name="Jack", emoji="🎁", size=500, timer=4))
    d.tick(d.exp.next_round_at)
    assert d.player(3).hp > 1
    assert d.problem(98).done > 0
    assert [p["move"] for p in d.take_logs()[-1]["scene"]["people"]] == ["heal", "wrangle", "special"]


def test_old_data_and_fork_votes():
    d, _ = party()
    data = d.player(1).to_dict()
    for key in ("journal", "helpers", "stance"):
        data.pop(key)
    assert ch.Player.from_dict(data).stance == "balanced"
    d.start_expedition(NOW)
    vote = "go:" + d.exp.choices[0]
    assert d.set_order(1, "Pal1", vote, NOW, once=True).ok
    assert d.choose_stance(1, "scout").ok and d.order_of(1) == vote
    d.tick(d.exp.next_round_at)
    assert not d.exp.once and not d.exp.orders


def test_discord_stage_edits_and_reuses_unchanged_art():
    async def run():
        d, m = party()
        cog = object.__new__(DungeonCog)
        cog.dungeon = d
        cog.lock = asyncio.Lock()
        cog._state = {}
        cog.db = Mock()
        cog.db.get_state.return_value = None
        cog.buried_at = cog.last_bump = 0
        cog.message = None
        message = SimpleNamespace(id=13, attachments=[object()], edit=AsyncMock())
        message.edit.return_value = message
        channel = SimpleNamespace(send=AsyncMock(return_value=message))
        cog.channel = lambda: channel
        await cog.sync_message()
        assert channel.send.await_count == 1
        assert channel.send.call_args.kwargs["files"][0].filename == "scene.webp"
        interaction = SimpleNamespace(user=SimpleNamespace(id=1, display_name="Pal1"),
                                      data={"values": ["guardian"]}, response=AsyncMock())
        await cog.handle(interaction, "dgn:stance")
        assert d.player(1).stance == "guardian"
        await cog.sync_message()
        assert message.edit.call_args.kwargs["attachments"] == message.attachments
        m.intent = {"kind": "windup", "target": 2}
        d.tick(d.exp.next_round_at)
        await cog.sync_message()
        assert channel.send.await_count == 1
        assert message.edit.call_args.kwargs["attachments"][0].filename == "scene.webp"
        assert "dgn:log:1:1" in [getattr(c, "custom_id", "") for c in
                                message.edit.call_args.kwargs["view"].walk_children()]
        assert render.scouting_report(d, NOW).content_length() < 4000

    asyncio.run(run())


def test_balanced_emergency_healing_and_charged_warning():
    import io

    from PIL import Image

    d, m = party()
    for uid in (1, 2, 3):
        d.choose_stance(uid, "balanced")
    p = d.player(2)
    p.hp = 1
    d.store.save_player(p)
    m.intent = {"kind": "charged", "target": 2}
    with Image.open(io.BytesIO(render.scene.draw_stage(d.live_scene()))) as warning:
        assert warning.n_frames == 4
    m.intent = {"kind": "shield"}
    d.tick(d.exp.next_round_at)
    assert d.player(2).hp > 1
    people = d.take_logs()[-1]["scene"]["people"]
    assert [p["move"] for p in people] == ["heal", "attack", "attack"]


def test_album_photo_and_history_navigation():
    async def run():
        d, _ = party()
        d.exp.room = d._new_room(2, 4, boss=True)
        for problem in d.exp.room.problems:
            problem.resolved = True
        d._boss_beaten(d.exp.room)
        d.start_expedition(NOW)
        d = ex.Dungeon(CONTENT, d.store, random.Random(1))
        card = d.exp.world["album"]["candy-cane-colossus"]
        assert render.scene.postcard(card).startswith(b"RIFF")
        assert "dgn:album" in [getattr(c, "custom_id", "") for c in render.map_view(d).walk_children()]
        d.exp.round_no = 3
        log = {"run": d.exp.number, "round_no": 2, "lines": ["Hello"], "title": "Round two"}
        ids = [getattr(c, "custom_id", "") for c in render.round_details_view(d, log).walk_children()]
        assert f"dgn:page:{d.exp.number}:1" in ids and f"dgn:page:{d.exp.number}:3" in ids

    asyncio.run(run())
