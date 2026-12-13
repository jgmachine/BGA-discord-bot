"""Builds the Discord embeds for the dungeon from engine state."""
import discord

from .engine import characters as ch
from .engine.content import ART_DIR

ZONE_COLORS = {"toy-workshop": 0xB3261E}
STATUS_TITLES = {
    "victory": "🏆 Expedition #{n} is victorious!",
    "wiped": "☠️ Expedition #{n} was wiped out",
    "abandoned": "🕸️ Expedition #{n} was abandoned",
}


def art_path(name):
    path = ART_DIR / f"{name}.webp"
    return path if path.exists() else None


def bar(value, cap, width=8):
    filled = 0 if cap <= 0 else max(0, min(width, round(width * value / cap)))
    return "█" * filled + "░" * (width - filled)


def problem_line(d, p):
    if p.kind == "monster":
        need = d.need(p)
        if p.resolved:
            return f"~~{p.emoji} {p.name}~~ 💥"
        stun = " 😵" if p.stunned else ""
        tag = " **BOSS**" if p.boss else ""
        return f"{p.emoji} **{p.name}**{tag} `{bar(need - p.done, need)}` {max(0, need - p.done)}/{need}{stun}"
    need = d.need(p)
    if p.kind == "lock":
        if p.resolved:
            return f"{p.emoji} ~~{p.name}~~ opened!"
        return f"{p.emoji} **{p.name}** (optional, better loot) `{bar(p.done, need)}`"
    if p.kind == "trap":
        if p.resolved:
            return f"{p.emoji} ~~{p.name}~~ disarmed"
        return f"{p.emoji} **{p.name}**: catches someone every round until disarmed `{bar(p.done, need)}`"
    if p.resolved:
        return f"{p.emoji} ~~{p.name}~~ {'went off!' if p.failed else 'wrangled'}"
    return (f"{p.emoji} **{p.name}**: goes off in **{p.timer}** round{'s' if p.timer != 1 else ''}! "
            f"`{bar(p.done, need)}`")


def expedition_embed(d, now):
    """(embed, files) for the shared expedition message."""
    exp = d.exp
    content = d.content
    files = {}

    def attach(name, key):
        path = art_path(name)
        if path:
            files[key] = discord.File(path, filename=f"{key}.webp")
            return f"attachment://{key}.webp"
        return None

    room = d.room_def()
    zone = content.floors[exp.room.floor].zone
    if not exp.active:
        boss = next((p for p in exp.room.problems if p.boss), None)
        art = content.monsters[boss.ref].art if (boss and exp.status == "victory") else content.zones[zone]["art"]
        embed = discord.Embed(title=STATUS_TITLES[exp.status].format(n=exp.number),
                              description="\n".join(exp.feed[-5:]) + "\n\nPress **🕯️ New expedition** to try again.",
                              color=0xD4AF37 if exp.status == "victory" else 0x444444)
        url = attach(art, "room")
        if url:
            embed.set_image(url=url)
        return embed, list(files.values())

    total = d.total_rooms(exp.room.floor)
    title = f"Floor {exp.room.floor} · {room.name}"
    title += " · ⚔️ BOSS" if exp.room.boss else f" · room {exp.room.number}/{total}"
    lines = [f"*{room.flavor}*", ""]
    lines += [problem_line(d, p) for p in exp.room.problems]
    lines.append("")
    members = d.members()
    waiting = set(d.waiting_on())
    if members:
        lines.append(f"**In the dungeon ({len(members)})**")
        for p in members[:15]:
            s = d.stats(p)
            marks = (" 🛡️" if p.user_id in exp.guards else "") + (" ⏳" if p.user_id in waiting else "")
            lines.append(f"❤️ **{p.name}** · Lv{p.level} · `{bar(p.hp, s['max_hp'], 6)}` "
                         f"{max(0, p.hp)}/{s['max_hp']} · 🔥{p.warmth}{marks}")
        if len(members) > 15:
            lines.append(f"…and {len(members) - 15} more")
    else:
        lines.append("**Nobody's inside.** Pick an action to join the expedition.")
    lines.append("")
    if exp.room.cleared:
        lines.append("✅ **Room cleared!** Press **▶️ Onward** to go deeper, or head back to bank your loot.")
    elif exp.acted_since_tick:
        names = ", ".join(f"**{p.name}**" for p in members if p.user_id in waiting)
        ends = int(d.round_ends_at())
        lines.append(f"⏳ Round {exp.tick + 1}: waiting on {names or 'nobody'} · monsters strike <t:{ends}:R>")
    else:
        lines.append(f"⏳ Round {exp.tick + 1}: the monsters wait for your move.")
    lines += ["", "**What's happening**"] + exp.feed[-6:]
    description = "\n".join(lines)
    if len(description) > 4000:
        description = description[:3990] + "…"
    embed = discord.Embed(title=title, description=description,
                          color=ZONE_COLORS.get(zone, 0x2B6CB0))
    url = attach(room.art, "room")
    if url:
        embed.set_image(url=url)
    foes = [p for p in exp.room.problems if p.kind == "monster"]
    if foes:
        top = max(foes, key=lambda p: (p.boss, p.size))
        url = attach(content.monsters[top.ref].art, "foe")
        if url:
            embed.set_thumbnail(url=url)
    embed.set_footer(text=f"Expedition #{exp.number} · one action per round · each room costs 🔥1 Warmth")
    return embed, list(files.values())


def character_embed(d, player, now, note=None):
    content = d.content
    ch.update_warmth(content, player, now)
    s = d.stats(player)
    inside = d.exp is not None and player.user_id in d.exp.members
    need = ch.xp_to_next(player.level)
    title = f"{player.name} · Level {player.level}"
    desc = []
    if note:
        desc += [f"> {note}", ""]
    desc.append(f"`{bar(player.xp, need, 10)}` {player.xp}/{need} XP")
    if player.points:
        desc.append(f"✨ **{player.points} stat point{'s' if player.points != 1 else ''} to spend!**")
    desc.append("📍 " + ("In the dungeon" if inside else "In town (safe)"))
    embed = discord.Embed(title=title, description="\n".join(desc), color=0x2E7D32)

    def stat(name):
        base = getattr(player, name)
        bonus = s[name] - base
        return f"{s[name]}" + (f" ({'+' if bonus > 0 else ''}{bonus})" if bonus else "")

    embed.add_field(name="Stats", value=(f"💪 Might {stat('might')}\n🏃 Agility {stat('agility')}\n"
                                         f"🧠 Wits {stat('wits')}\n❤️ Vitality {stat('vitality')}"))
    lo, hi = s["damage"]
    hp = player.hp if inside else s["max_hp"]
    embed.add_field(name="Combat", value=(f"❤️ {hp}/{s['max_hp']} HP\n⚔️ {lo}–{hi} +{s['damage_bonus']:.1f} "
                                          f"({s['family'] or 'unarmed'})\n🛡️ {s['armor']} armor · "
                                          f"🎯 {s['crit']}% crit · 💨 {s['dodge']}% dodge"))
    wait = ch.next_warmth_in(content, player, now)
    warm = f"🔥 {player.warmth}/{s['warmth_max']}"
    if wait is not None:
        warm += f" (+1 in {wait // 60 + 1} min)"
    embed.add_field(name="Warmth & coins",
                    value=f"{warm}\n🪙 {player.coins} banked" + (f" · {player.run_coins} carried" if player.run_coins else ""))
    slots = {"weapon": "Weapon", "offhand": "Off-hand", "armor": "Armor",
             "trinket1": "Trinket", "trinket2": "Trinket"}
    gear = []
    for slot, label in slots.items():
        item = player.equipped(slot)
        gear.append(f"**{label}:** {ch.item_label(content, item)} — {ch.item_summary(content, item)}"
                    if item else f"**{label}:** —")
    embed.add_field(name="Equipped", value="\n".join(gear)[:1024], inline=False)
    bag = player.bag()
    embed.add_field(name=f"🎒 Bag ({len(bag)}/{s['bag']})" + (" · lost if you fall!" if inside and bag else ""),
                    value="\n".join(ch.item_label(content, i) for i in bag[:12])[:1024] or "Empty", inline=False)
    stash = player.stash()
    if stash:
        embed.add_field(name=f"🏠 Stash ({len(stash)}/{ch.STASH_SIZE})",
                        value=("\n".join(ch.item_label(content, i) for i in stash[:8])
                               + (f"\n…and {len(stash) - 8} more" if len(stash) > 8 else ""))[:1024],
                        inline=False)
    embed.set_footer(text=f"Rooms cleared: {player.rooms_cleared} · Deepest floor: {player.deepest_floor} · "
                          f"Falls: {player.deaths}")
    return embed


def opening_embed(content):
    """(embed, files) for the one-time announcement that the dungeon is open."""
    lines = [
        "Beneath the North Pole, the Toy Workshop has gone quiet. Too quiet. The toys "
        "are still being made. Nobody is making them.",
        "",
        "**The Workshop Below is open.** It's a dungeon crawler you play together, right "
        "here, with buttons. No cap on how many can join.",
        "",
        "**How it works**",
        "⚔️ **Jump in any time.** Pick an action on the expedition message below to join. "
        "The first time, you'll choose a starting weapon.",
        "⏳ **One action per round.** The round ends when everyone has acted (or after 90 "
        "seconds), then the monsters strike back. Watching is safe; acting makes you a target.",
        "🎒 **No classes.** Your gear and stats decide how you fight. Shields guard, lanterns "
        "spot traps, flasks heal. Level up, find loot, equip it with 🎒 Character or `/dungeon`.",
        "🔥 **Warmth:** each room costs 1. It comes back over time, or with hot cocoa.",
        "🏠 **Head back to town to bank your loot.** Fall in the dungeon and you wake up in the "
        "infirmary, keeping your gear but losing what's in your bag.",
        "",
        "Three floors of the Toy Workshop await, and something enormous stands guard at the "
        "bottom. More of the dungeon opens over the holidays.",
    ]
    embed = discord.Embed(title="🕯️ The Workshop Below is open", description="\n".join(lines),
                          color=0xB3261E)
    files = []
    path = art_path(content.zones["toy-workshop"]["art"])
    if path:
        files.append(discord.File(path, filename="opening.webp"))
        embed.set_image(url="attachment://opening.webp")
    embed.set_footer(text="Merry Christmas. Mind the nutcracker.")
    return embed, files


def starter_embed(content):
    lines = ["Welcome to **The Workshop Below**. Something went wrong beneath the North Pole.",
             "", "There are no classes: your gear and stats decide how you fight. Pick a starting weapon:", ""]
    for item in content.starters():
        lines.append(f"**{item.name}** ({item.family}): {item.flavor}")
    lines += ["", "You'll also get an Elf Apron and two Eggnogs. Good luck."]
    return discord.Embed(title="🕯️ A new adventurer", description="\n".join(lines), color=0xB3261E)
