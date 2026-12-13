"""Builds the Discord embeds for the dungeon from engine state."""
import discord

from .engine import characters as ch
from .engine import expedition as ex
from .engine.content import ART_DIR

ZONE_COLORS = {"toy-workshop": 0xB3261E}
STATUS_TITLES = {
    "victory": "🏆 Expedition #{n} is victorious!",
    "abandoned": "🕸️ Expedition #{n} was abandoned",
}


def art_path(name):
    path = ART_DIR / f"{name}.webp"
    return path if path.exists() else None


def bar(value, cap, width=8):
    filled = 0 if cap <= 0 else max(0, min(width, round(width * value / cap)))
    return "█" * filled + "░" * (width - filled)


# --- the shared room message (Discord's Components V2 layout) -------------------

MAX_PROBLEM_ROWS = 7     # rows with their own button; extras go in a dropdown (Discord allows 40 components)
MAX_PARTY_LINES = 12
FEED_LINES = 5
ACTION_LABELS = {"lock": ("pick", "🔓", "Pick lock"), "trap": ("disarm", "✂️", "Disarm"),
                 "hazard": ("wrangle", "🤲", "Wrangle")}


def problem_text(d, p):
    need = d.need(p)
    if p.kind == "monster":
        if p.resolved:
            return f"~~{p.emoji} {p.name}~~ 💥 defeated"
        left = max(0, need - p.done)
        tag = " · **BOSS**" if p.boss else ""
        stun = " · 😵 stunned" if p.stunned else ""
        return f"{p.emoji} **{p.name}**{tag}{stun}\n`{bar(left, need, 10)}` {left}/{need}"
    if p.resolved:
        outcome = {"lock": "opened", "trap": "disarmed"}.get(p.kind, "went off!" if p.failed else "wrangled")
        return f"~~{p.emoji} {p.name}~~ {outcome}"
    note = {"lock": "optional, better loot",
            "trap": "may catch whoever acts"}.get(p.kind) or \
        f"goes off in **{p.timer}** more action{'s' if p.timer != 1 else ''}!"
    return f"{p.emoji} **{p.name}** · {note}\n`{bar(p.done, need, 10)}` {p.done}/{need}"


def problem_action(p):
    """(action id, emoji, label) for an open problem's button."""
    if p.kind == "monster":
        return f"attack:{p.pid}", "⚔️", "Attack"
    verb, emoji, label = ACTION_LABELS[p.kind]
    return f"{verb}:{p.pid}", emoji, label


def gallery_art(d):
    """[(attachment name, art name)]: the room, plus up to two of its monsters.
    Fixed for the whole room, so edits never need to re-upload pictures."""
    exp = d.exp
    out = [("room", d.room_def().art)]
    seen = set()
    foes = sorted((p for p in exp.room.problems if p.kind == "monster"),
                  key=lambda p: (not p.boss, -p.size, p.pid))
    for p in foes:
        if p.ref in seen or len(out) == 3:
            continue
        seen.add(p.ref)
        out.append((f"foe{len(out)}", d.content.monsters[p.ref].art))
    return [(key, art) for key, art in out if art_path(art)]


def room_files(d):
    return [discord.File(art_path(art), filename=f"{key}.webp") for key, art in gallery_art(d)]


def _button(action, emoji, label, style, disabled=False):
    return discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=action, disabled=disabled)


TEXT_LIMIT = 3900   # Discord allows 4000 characters across a V2 message; keep a margin


def room_layout(d, now, attached=None):
    """The LayoutView for the current room (or the ended expedition). `attached` is the set
    of picture names the message already carries, when editing it: only those can be shown.
    A very crowded room is rebuilt more compactly so it always fits Discord's limit."""
    for feed_lines, party_lines in ((FEED_LINES, MAX_PARTY_LINES), (3, 6), (1, 3)):
        view = _room_layout(d, now, attached, feed_lines, party_lines)
        if view.content_length() <= TEXT_LIMIT:
            break
    return view


def _room_layout(d, now, attached, feed_lines, party_lines):
    exp = d.exp
    content = d.content
    room = d.room_def()
    zone = content.floors[exp.room.floor].zone
    view = discord.ui.LayoutView(timeout=None)
    color = ZONE_COLORS.get(zone, 0x2B6CB0)
    if not exp.active:
        color = 0xD4AF37 if exp.status == "victory" else 0x444444
    box = discord.ui.Container(accent_colour=color)

    total = d.total_rooms(exp.room.floor)
    where = "⚔️ Boss room" if exp.room.boss else f"Room {exp.room.number} of {total}"
    if exp.active:
        header = (f"## Floor {exp.room.floor} · {room.name}\n*{room.flavor}*\n"
                  f"-# {where} · Expedition #{exp.number} · each room costs 🔥1 Warmth")
    else:
        header = (f"## {STATUS_TITLES[exp.status].format(n=exp.number)}\n"
                  f"-# Floor {exp.room.floor} · {room.name}")
    box.add_item(discord.ui.TextDisplay(header))
    art = [(key, a) for key, a in gallery_art(d) if attached is None or key in attached]
    if art:
        box.add_item(discord.ui.MediaGallery(*[discord.MediaGalleryItem(f"attachment://{key}.webp")
                                               for key, _ in (art if exp.active else art[:1])]))

    if not exp.active:
        box.add_item(discord.ui.TextDisplay("\n".join(exp.feed[-feed_lines:]) or "…"))
        box.add_item(discord.ui.Separator())
        opens = f"<t:{int(exp.next_at)}:R>" if exp.next_at > now else "any moment now"
        box.add_item(discord.ui.TextDisplay(f"🕯️ **The next expedition opens {opens}.**"))
        box.add_item(discord.ui.ActionRow(
            _button("dgn:me", "🎒", "Character", discord.ButtonStyle.secondary)))
        view.add_item(box)
        return view

    box.add_item(discord.ui.Separator())
    open_rows, done = [], []
    for p in exp.room.problems:
        (done if p.resolved else open_rows).append(p)
    shown, extra = open_rows[:MAX_PROBLEM_ROWS], open_rows[MAX_PROBLEM_ROWS:]
    for p in shown:
        action, emoji, label = problem_action(p)
        style = discord.ButtonStyle.danger if p.kind == "monster" else discord.ButtonStyle.primary
        box.add_item(discord.ui.Section(discord.ui.TextDisplay(problem_text(d, p)),
                                        accessory=_button(f"dgn:a:{action}", emoji, label, style)))
    if extra:
        box.add_item(discord.ui.TextDisplay("\n".join(problem_text(d, p) for p in extra)))
        select = discord.ui.Select(custom_id="dgn:s", placeholder=f"{len(extra)} more to deal with…", options=[
            discord.SelectOption(label=f"{problem_action(p)[2]}: {p.name}"[:100], emoji=problem_action(p)[1],
                                 value=problem_action(p)[0]) for p in extra[:25]])
        box.add_item(discord.ui.ActionRow(select))
    if done:
        box.add_item(discord.ui.TextDisplay("\n".join(problem_text(d, p) for p in done)))

    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(party_text(d, now, party_lines)))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay("-# What's happening\n" + "\n".join(exp.feed[-feed_lines:])))

    party = {a for a, _, _ in d.room_actions()}
    row = discord.ui.ActionRow()
    if "guard" in party:
        row.add_item(_button("dgn:a:guard", "🛡️", "Guard", discord.ButtonStyle.secondary))
    if "heal" in party:
        row.add_item(_button("dgn:a:heal", "🩹", "Patch up", discord.ButtonStyle.secondary))
    row.add_item(_button("dgn:me", "🎒", "Character", discord.ButtonStyle.secondary))
    row.add_item(_button("dgn:leave", "🏠", "Back to town", discord.ButtonStyle.secondary))
    box.add_item(row)
    view.add_item(box)
    return view


def party_text(d, now, max_lines=MAX_PARTY_LINES):
    """Who's here now, who's resting inside, and what's in effect."""
    exp = d.exp
    here = set(d.present_ids(now))
    lines = []
    present = [p for p in d.members() if p.user_id in here]
    present.sort(key=lambda p: -exp.last_seen.get(str(p.user_id), 0))
    resting = [p for p in d.members() if p.user_id not in here]
    if present:
        lines.append(f"**Here now ({len(present)})**")
        for p in present[:max_lines]:
            d.refresh(p, now)
            s = d.stats(p, now)
            when = int(exp.last_seen.get(str(p.user_id), now))
            lines.append(f"❤️ **{p.name}** · Lv{p.level} · {max(0, p.hp)}/{s['max_hp']} HP · 🔥{p.warmth}"
                         f" · <t:{when}:R>")
        if len(present) > max_lines:
            lines.append(f"-# …and {len(present) - max_lines} more")
    else:
        lines.append("**Nobody's here right now.** Pick an action to jump in: every click is a whole turn.")
    if resting:
        names = ", ".join(p.name for p in resting[:8]) + (f" and {len(resting) - 8} more" if len(resting) > 8 else "")
        lines.append(f"-# 💤 Resting inside: {names}")
    effects = []
    guard = d.guard_info(now)
    if guard:
        owner = d.player(guard["uid"])
        effects.append(f"🛡️ {owner.name if owner else 'Someone'}'s shield wall · ends <t:{int(guard['until'])}:R>")
    tuned = [k for k, t in exp.room.seen.items() if int(k) in exp.members and now - t < ex.HARMONY_SECONDS]
    if len(tuned) >= 2:
        bonus = round(min(len(tuned) - 1, ex.HARMONY_MAX) * ex.HARMONY_BONUS * 100)
        effects.append(f"🎶 **In harmony:** {len(tuned)} people acting together · +{bonus}% for each of them")
    if effects:
        lines += [""] + effects
    return "\n".join(lines)


def summary_layout(text, has_art):
    view = discord.ui.LayoutView(timeout=None)
    if has_art:
        body = discord.ui.Section(discord.ui.TextDisplay(text),
                                  accessory=discord.ui.Thumbnail("attachment://room.webp"))
    else:
        body = discord.ui.TextDisplay(text)
    view.add_item(discord.ui.Container(body, accent_colour=0x3A3A3A))
    return view


def character_embed(d, player, now, note=None):
    content = d.content
    d.refresh(player, now)
    s = d.stats(player, now)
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
        "⚡ **Every click is a whole turn.** You act, the room answers, nobody waits on anybody. "
        "Drop in for a few minutes whenever you like; nothing happens to you while you're away.",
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


# --- the private turn panel ---------------------------------------------------

def turn_panel(d, player, report, now):
    """The player's own controller: what just happened to them, their state, and their moves.
    Buttons here are "dgn:p:..." so clicks edit this panel instead of opening a new one."""
    exp = d.exp
    view = discord.ui.LayoutView(timeout=None)
    zone = d.content.floors[exp.room.floor].zone if exp else None
    box = discord.ui.Container(accent_colour=ZONE_COLORS.get(zone, 0x2B6CB0))
    report = report or "Pick a move."
    if len(report) > 1800:
        report = "…" + report[-1800:]
    box.add_item(discord.ui.TextDisplay(report))
    box.add_item(discord.ui.Separator())

    inside = exp is not None and exp.active and player.user_id in exp.members
    d.refresh(player, now)
    s = d.stats(player, now)
    bag = player.bag()
    if inside:
        status = [f"❤️ **{max(0, player.hp)}/{s['max_hp']}** HP · 🔥 {player.warmth} Warmth · "
                  f"🎒 {len(bag)}/{s['bag']}" + (f" · 🪙 {player.run_coins} carried" if player.run_coins else "")]
        gap = d.rookie_gap(player)
        if gap:
            status.append("🍀 Rookie's luck: you're fighting above your level on this floor.")
        tuned = d.harmony(player.user_id, now)
        if tuned:
            status.append(f"🎶 In harmony with {tuned} other{'s' if tuned != 1 else ''}: "
                          f"+{round(tuned * ex.HARMONY_BONUS * 100)}%")
        if player.hp <= s["max_hp"] * 0.3:
            status.append("⚠️ You're badly hurt. Falling loses what's in your bag: consider heading home.")
    elif exp is not None and exp.active:
        status = [f"🏠 You're in town. ❤️ {s['max_hp']} HP · 🔥 {player.warmth} Warmth. "
                  f"Pick a move to (re)join the expedition."]
    else:
        opens = f"<t:{int(exp.next_at)}:R>" if exp and exp.next_at > now else "shortly"
        status = [f"🕯️ The next expedition opens {opens}."]
    box.add_item(discord.ui.TextDisplay("\n".join(status)))

    if exp is not None and exp.active and not exp.room.cleared:
        problems = [p for p in exp.room.problems if not p.resolved][:10]
        for i in range(0, len(problems), 5):
            row = discord.ui.ActionRow()
            for p in problems[i:i + 5]:
                action, emoji, label = problem_action(p)
                style = discord.ButtonStyle.danger if p.kind == "monster" else discord.ButtonStyle.primary
                row.add_item(_button(f"dgn:p:{action}", emoji, f"{label} {p.name}"[:80], style))
            box.add_item(row)
    row = discord.ui.ActionRow()
    actions = {a for a, _, _ in d.room_actions()}
    if "guard" in actions and s["offhand"] == "shield":
        row.add_item(_button("dgn:p:guard", "🛡️", "Guard", discord.ButtonStyle.secondary))
    if "heal" in actions and s["offhand"] == "flask":
        row.add_item(_button("dgn:p:heal", "🩹", "Patch up", discord.ButtonStyle.secondary))
    if inside:
        heals = [i for i in bag if d.content.items[i.base].effect == "heal"]
        if heals:
            first = heals[0]
            name = d.content.items[first.base].name
            row.add_item(_button(f"dgn:pu:{first.id}", "🥛", f"{name} ×{len(heals)}"[:80],
                                 discord.ButtonStyle.success))
        row.add_item(_button("dgn:pleave", "🏠", "Back to town", discord.ButtonStyle.secondary))
    row.add_item(_button("dgn:me", "🎒", "Character", discord.ButtonStyle.secondary))
    box.add_item(row)
    view.add_item(box)
    return view
