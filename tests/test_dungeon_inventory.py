"""Slot limits, safe swaps and the real private Discord sheet with a local store."""
import asyncio
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.dungeon import inventory
from src.dungeon.cog import DungeonCog
from src.dungeon.engine import characters as ch
from src.dungeon.engine import expedition as ex
from src.dungeon.engine.content import load_content

CONTENT = load_content()
NOW = 1_800_000_000


def setup_inventory():
    d = ex.Dungeon(CONTENT, ex.MemoryStore(), random.Random(2))
    d.start_expedition(NOW)
    p = ch.new_player(CONTENT, 1, "Jesse", "workshop-hammer", NOW)
    d.store.save_player(p)
    return d, p


def test_swap_limits_and_trinket_choice():
    _, p = setup_inventory()
    bell = p.add_item(ch.Item(0, "jingle-bell", location="trinket1"))
    globe = p.add_item(ch.Item(0, "tiny-snow-globe", location="trinket2"))
    ring = p.add_item(ch.Item(0, "golden-ring", location="bag"))
    while len(p.bag()) < 10:
        p.add_item(ch.Item(0, "eggnog", location="bag"))
    before = p.to_dict()
    for item, slot in [(ring, "weapon"), (ring, "trinket2"), (globe, "stash"), (globe, "bag")]:
        assert not ch.move_item(CONTENT, p, item, slot)[0]
        assert before == p.to_dict()
    assert ch.move_item(CONTENT, p, ring, "trinket1")[0]
    assert bell.location == "bag" and p.equipped("trinket2") is globe
    assert len(p.bag()) == 10
    for _ in range(2):
        assert ch.move_item(CONTENT, p, p.bag()[0], "stash")[0]
    assert ch.move_item(CONTENT, p, bell, "trinket2")[0]
    assert p.equipped("trinket1") is ring and globe.location == "bag"
    assert len(p.bag()) == ch.stats(CONTENT, p)["bag"] == 8


def test_town_transfers_respect_caps_stale_panels_and_binding():
    d, p = setup_inventory()
    unique = p.add_item(ch.Item(0, "krampus-switch", rarity="unique"))
    for _ in range(ch.STASH_SIZE - 1):
        spare = p.add_item(ch.Item(0, "candy-cane-shiv"))
    d.store.save_player(p)
    act = d.inventory_action
    assert not act(1, p.bag()[0].id, "bag", "stash", NOW).ok
    assert not act(1, unique.id, "stash", "salvage", NOW).ok
    assert act(1, spare.id, "stash", "bag", NOW).ok
    assert not act(1, spare.id, "stash", "salvage", NOW).ok
    assert d.set_order(1, p.name, "go:" + d.exp.choices[0], NOW).ok
    assert not act(1, spare.id, "bag", "stash", NOW).ok
    assert not act(1, unique.id, "stash", "trinket1", NOW).ok
    assert not act(1, spare.id, "bag", "salvage", NOW).ok
    assert act(1, spare.id, "bag", "weapon", NOW).ok
    assert act(1, spare.id, "weapon", "bag", NOW).ok
    fresh = ex.Dungeon(CONTENT, d.store).player(1)
    assert fresh.item(spare.id).location == "bag" and fresh.equipped("weapon") is None


def test_every_item_has_an_icon_and_every_space_is_accessible():
    _, p = setup_inventory()
    for base in CONTENT.items.values():
        assert inventory.icon(base.id, base.family or base.slot).getbbox()
    for _ in range(12):
        p.add_item(ch.Item(0, "eggnog", location="bag"))
    assert inventory.shelves(p, "bag", 14, 1)[2][-1] == (14, p.bag()[-1])
    assert inventory.shelves(p, "bag", 8, 1)[2][-1] == (14, p.bag()[-1])  # legacy overflow


def test_inventory_discord_interactions():
    async def run():
        d, p = setup_inventory()
        for _ in range(ch.STASH_SIZE):
            last = p.add_item(ch.Item(0, "golden-ring"))
        d.store.save_player(p)
        cog = object.__new__(DungeonCog)
        cog.dungeon, cog.content, cog.lock = d, CONTENT, asyncio.Lock()
        interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=AsyncMock(),
                                      data={"values": [str(last.id)]})
        embed, view, file = await cog.character_panel(p, store="stash", page=4)
        assert file.fp.read(4) == b"\x89PNG" and embed.image.url == "attachment://inventory.png"
        assert len(view.to_components()) <= 5
        assert any(o.label.startswith("Stash 60") for c in view.children for o in getattr(c, "options", []))
        await view._inspect(interaction)

        def panel():
            data = interaction.response.edit_message.call_args.kwargs
            assert len(data["view"].to_components()) <= 5 and len(data["embed"]) < 6000
            return data["view"]

        def click(label):
            return next(b for b in panel().children if getattr(b, "label", None) == label).callback(interaction)

        await click("Equip Trinket II")
        assert d.player(1).equipped("trinket2").id == last.id
        await click("Unequip to pack")
        assert panel().store == "bag"
        await click("Salvage…")
        assert d.player(1).item(last.id)
        await click("Cancel")
        await click("Salvage…")
        await click(f"Salvage for {ch.item_value(CONTENT, last)} coins")
        assert d.player(1).item(last.id) is None
        assert d.player(1).coins == ch.item_value(CONTENT, last)
        await click("Stats")
        assert panel().mode == "stats"

    asyncio.run(run())


def test_comparison_includes_party_auras_without_mutating_live_gear():
    from src.dungeon.render import swap_preview

    d, p = setup_inventory()
    banner = p.add_item(ch.Item(0, "festive-banner", location="bag"))
    d.store.save_player(p)
    assert d.set_order(1, p.name, "go:" + d.exp.choices[0], NOW).ok
    player = d.player(1)
    before = player.to_dict()
    assert "+4% crit" in swap_preview(d, player, banner, "trinket2", d.stats(player))
    assert player.to_dict() == before == d.player(1).to_dict()
    assert d.inventory_action(1, banner.id, "bag", "trinket2", NOW).ok
    assert d.auras()["crit"] == 4


def test_giving_from_storage_and_using_an_item():
    async def run():
        d, p = setup_inventory()
        spare = p.add_item(ch.Item(0, "snowflake-pin"))
        d.store.save_player(p)
        d.store.save_player(ch.new_player(CONTENT, 2, "Friend", "workshop-hammer", NOW))
        cog = object.__new__(DungeonCog)
        cog.dungeon, cog.content, cog.lock = d, CONTENT, asyncio.Lock()
        interaction = SimpleNamespace(user=SimpleNamespace(id=1), response=AsyncMock(), data={"values": ["2"]})
        _, view, _ = await cog.character_panel(p, store="stash", selected=spare.id, mode="gift")
        assert await view.interaction_check(interaction)
        assert not await view.interaction_check(SimpleNamespace(user=SimpleNamespace(id=2)))
        await view._recipient(interaction)
        await view.act(interaction, "send")
        assert d.player(2).stash()[0].base == "snowflake-pin"
        assert d.player(1).item(spare.id) is None
        assert d.set_order(1, p.name, "go:" + d.exp.choices[0], NOW).ok
        player = d.player(1)
        player.hp = 1
        d.store.save_player(player)
        _, view, _ = await cog.character_panel(player, store="stash", selected=player.bag()[0].id)
        assert view.store == "bag"
        assert next(b for b in view.children if getattr(b, "label", "") == "Stash").disabled
        await view.act(interaction, "use")
        assert d.player(1).hp > 1 and len(d.player(1).bag()) == 1

    asyncio.run(run())
