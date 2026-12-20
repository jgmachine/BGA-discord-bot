"""Character panels use the same rules as a live expedition."""
import asyncio
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.dungeon import avatar, sheet
from src.dungeon.cog import DungeonCog
from src.dungeon.engine import characters as ch
from src.dungeon.engine import expedition as ex
from src.dungeon.engine.content import load_content

CONTENT = load_content()
NOW = 1_800_000_000


def setup_hero():
    d = ex.Dungeon(CONTENT, ex.MemoryStore(), random.Random(2))
    d.start_expedition(NOW)
    p = ch.new_player(CONTENT, 1, "Jesse", "workshop-hammer", NOW)
    p.points = 2
    d.store.save_player(p)
    return d, p


def test_live_stats_and_rendering():
    d, p = setup_hero()
    nid = d.exp.choices[0]
    d.exp.nodes[nid]["kind"] = "fight"
    d._enter(nid)
    m = d.open_problems("monster")[0]
    assert d.set_order(1, p.name, f"attack:{m.pid}", NOW).ok
    p = d.player(1)
    p.add_item(ch.Item(0, "eggnog-flask", location="offhand"))
    p.effects = {"tangle": 1, "blind": 2}
    d.store.save_player(p)
    before = p.to_dict()
    cards = {page: sheet.snapshot(d, p, NOW, page) for page in sheet.PAGES}
    s = d.stats(p)
    assert f"{d.hit_chance(p, s, m)}% to hit" in " ".join(cards["Combat"]["notes"])
    assert cards["Combat"]["tiles"][3][2] == "0%"
    assert cards["Field"]["tiles"][0][2] == f"{d.bandage_hp(s)} HP"
    for card in cards.values():
        assert sheet.draw(card).startswith(b"RIFF")
        assert "Jesse" in sheet.describe(card)
    assert before == p.to_dict()


def test_legacy_character_and_record_survives_news():
    d, p = setup_hero()
    raw = p.to_dict()
    raw.pop("career", None)
    p = ch.Player.from_dict(raw)
    p.level = ch.LEVEL_CAP
    assert sheet.snapshot(d, p, NOW)["xp"] is None
    d._tally(p, "covers", 1)
    d.take_news(p)
    assert ch.Player.from_dict(p.to_dict()).career["covers"] == 1


def test_existing_looks_render_without_emoji_assets():
    for key, choices in (("tone", avatar.TONES), ("hat", ch.HATS), ("hair", avatar.HAIR_STYLES)):
        for value in choices:
            assert avatar.draw({key: value}, size=96).getbbox()


def test_preview_confirm_and_repeat():
    async def run():
        d, p = setup_hero()
        cog = object.__new__(DungeonCog)
        cog.dungeon, cog.content, cog.lock = d, CONTENT, asyncio.Lock()
        interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=AsyncMock())
        await cog.open_panel(interaction)
        view = interaction.response.send_message.call_args.kwargs["view"]
        assert view.mode == "stats" and len(view.to_components()) <= 5
        await view.act(interaction, "preview:vitality")
        preview = interaction.response.edit_message.call_args.kwargs["view"]
        assert d.player(1).points == 2
        assert "Max HP" in sheet.training(d, p, "vitality")
        await preview.act(interaction, "spend:vitality")
        await preview.act(interaction, "spend:vitality")
        assert d.player(1).points == 1
        assert d.player(1).vitality == p.vitality + 1

    asyncio.run(run())
