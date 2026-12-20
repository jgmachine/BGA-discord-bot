"""Builds the Discord messages for the dungeon from engine state: the room board,
the round logs, the private orders panel and the character sheet."""
import io
import logging

import discord

from . import inventory, mapdraw, scene
from .engine import characters as ch
from .engine.content import ART_DIR
from .engine.expedition import EFFECT_ICONS, EFFECT_WORDS, ROOM_KINDS, STANCES

ZONE_COLORS = {"toy-workshop": 0xB3261E, "peppermint-woods": 0xE0457B, "gumdrop-shallows": 0x2BB3C0,
               "frozen-caverns": 0x6FA8DC, "coal-pit": 0x8A2A0A}
JOURNEY = "journey"   # the storybook map of the whole journey (journey.jpg)
STATUS_TITLES = {
    "victory": "🏆 Run #{n} is victorious!",
    "failed": "🌑 Run #{n} failed: no lives left",
    "abandoned": "🕸️ Run #{n} was abandoned",
}
KIND_TEXT = {  # what each kind of room on the map holds, for the crossroads
    "fight": "monsters, maybe a lock or a trap",
    "elite": "one tough monster with a twist. Sure loot, and sometimes a unique",
    "treasure": "a chest: something for everyone inside, no fight. Usually",
    "hearth": "a warm fire: everyone heals and gets their ⚡ back, and the party gets a life back",
    "odd": "something strange to poke at. It might bless you, or not",
    "boss": "the region's boss: beat it to go on",
    "hidden": "nobody knows until you walk in",
}
BETA = "🧪 beta · work in progress"


def art_path(name):
    path = ART_DIR / f"{name}.webp"
    return path if path.exists() else None


def bar(value, cap, width=8):
    filled = 0 if cap <= 0 else max(0, min(width, round(width * value / cap)))
    return "█" * filled + "░" * (width - filled)


def _zone_color(d):
    exp = d.exp
    zone = d.content.floors[exp.room.floor].zone if exp else None
    return ZONE_COLORS.get(zone, 0x2B6CB0)


def _button(cid, emoji, label, style=discord.ButtonStyle.secondary, disabled=False):
    return discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=cid, disabled=disabled)


# --- the room board (Discord's Components V2 layout) ---------------------------

MAX_PARTY_LINES = 12
TEXT_LIMIT = 3900   # Discord allows 4000 characters across a V2 message; keep a margin


def intent_text(d, p):
    """What a monster will do next round, as the board shows it."""
    it = p.intent or {}
    kind = it.get("kind")
    who = d.player(it["target"]) if it.get("target") else None
    name = f"**{who.name}**" if who and who.user_id in d.exp.members else "someone"
    return {
        "single": f"> 🎯 **Next:** goes for {name}",
        "sweep": "> 🌊 **Next:** hits **everyone** *(a guard only covers themselves)*",
        "windup": f"> ⏳ **Next:** winds up a huge blow on {name} for the round after *(it can't be dodged: stun it, or guard them)*",
        "charged": f"> 💥 **Next: a huge blow on {name}!** *Stun it, guard them, or finish it first*",
        "shield": "> 🛡️ **Next:** curls up: no attack, and hits on it do half *(Impale goes through)*",
        "summon": "> 📯 **Next:** calls for backup",
    }.get(kind, "")


def weakness_text(d, p):
    """'tin · weak to 🔨 · resists ❔': what the server has found out about a monster."""
    mat = d.material(p)
    if mat is None:
        return ""
    known = d.exp.known.get(mat.id, {})
    weak = next((ch.DAMAGE_TYPES[t][0] for t, v in known.items() if v == "weak"), "❔")
    resist = next((ch.DAMAGE_TYPES[t][0] for t, v in known.items() if v == "resist"), "❔")
    return f"*{mat.name}* · weak to {weak} · resists {resist}"


def problem_text(d, p):
    need = d.need(p)
    if p.kind == "monster":
        if p.resolved:
            return f"~~{p.emoji} {p.name}~~ 💥 destroyed"
        left = max(0, need - p.done)
        tag = " · **BOSS**" if p.boss else ""
        marks = (["😵 dazed"] if p.stunned else []) + [f"{EFFECT_ICONS[e]} {EFFECT_WORDS[e]}" for e in p.effects]
        marks = (" · " + " · ".join(marks)) if marks else ""
        plan = intent_text(d, p)
        return (f"{p.emoji} **{p.name}**{tag}{marks}\n-# {weakness_text(d, p)}\n"
                f"`{bar(left, need, 10)}` {left}/{need}" + (f"\n{plan}" if plan else ""))
    if p.resolved:
        outcome = {"lock": "opened", "trap": "disarmed", "odd": "investigated"}.get(
            p.kind, "went off!" if p.failed else "wrangled")
        return f"~~{p.emoji} {p.name}~~ {outcome}"
    if p.kind == "odd":
        return f"{p.emoji} **{p.name}** · ❓ one poke to find out what it does\n-# {d.content.obstacles[p.ref].flavor}"
    note = {"lock": "optional, better loot" if p.optional else "open it to move on",
            "trap": "may catch anyone each round"}.get(p.kind) or \
        f"goes off in **{p.timer}** round{'s' if p.timer != 1 else ''}!"
    return f"{p.emoji} **{p.name}** · {note}\n`{bar(p.done, need, 10)}` {p.done}/{need}"


MAP = "map"   # the drawn map's attachment name (map.jpg)


log = logging.getLogger(__name__)
LIVE = "live-scene"   # the board's drawn picture of the fight as it stands


def gallery_art(d):
    """[(attachment name, art name or MAP)]: in a fight, the drawn scene (the foes in their
    states, everyone's HP); in another room, its painting; at a crossroads, or once the run is
    over, the map. One wide picture: the map is a button away (🗺️ Map) the rest of the time."""
    exp = d.exp
    if exp.phase == "crossroads" or not exp.active or exp.room.kind == "entrance":
        return [(MAP, MAP)] if exp.nodes else [("room", d.room_def().art)]
    if any(not p.resolved for p in exp.room.problems):
        return [("scene", LIVE)]
    out = [("room", d.room_def().art)]
    foes = sorted((p for p in exp.room.problems if p.kind == "monster"),
                  key=lambda p: (not p.boss, -p.size, p.pid))
    if foes:  # in the painting for how it's doing (hurt, winding up, stunned...)
        top = foes[0]
        need = d.need(top)
        state = d.foe_state(top, need, max(0, need - top.done))
        out.append(("foe1", scene.state_art(d.content.monsters[top.ref].art, state)))
    return [(key, art) for key, art in out if art_path(art)]


def _filename(key):
    return f"{key}.jpg" if key == MAP else f"{key}.webp"


def map_file(d, name=MAP):
    return discord.File(io.BytesIO(mapdraw.draw_map(d)), filename=f"{name}.jpg")


def journey_file(d):
    return discord.File(io.BytesIO(mapdraw.draw_journey(d)), filename=f"{JOURNEY}.jpg")


def journey_text(d):
    """'🏅 Bosses beaten: …': the world's record, run to run."""
    world = d.exp.world
    beaten = world.get("bosses", [])
    marks = []
    for n, f in sorted(d.content.floors.items()):
        boss = d.content.monsters.get(d.floor_boss(n)) if f.bosses else None
        if boss is None:
            continue
        marks.append(f"{boss.emoji} {boss.name} ✔️" if boss.id in beaten else "❔ ???" if n > world.get("deepest", 1)
                     else f"{boss.emoji} {boss.name}")
    lines = ["🏅 **The journey so far:** " + " · ".join(marks)]
    wins = world.get("wins", 0)
    lines.append(f"🌍 **World level {d.world_level()}** · {wins} run{'s' if wins != 1 else ''} won · "
                 f"deepest: floor {world.get('deepest', 1)} of {d.content.last_floor}"
                 + ("" if wins else " · win a run to raise the world level"))
    return "\n".join(lines)


def stage_file(snapshot):
    try:
        data = scene.draw_stage(snapshot)
    except Exception:
        log.exception("Could not draw the live scene")
        data = art_path(snapshot["art"]).read_bytes()
    return discord.File(io.BytesIO(data), filename="scene.webp")


def room_files(d):
    files = []
    for key, art in gallery_art(d):
        if art == MAP:
            files.append(map_file(d))
        elif art == LIVE:
            files.append(stage_file(d.live_scene()))
        else:
            files.append(discord.File(art_path(art), filename=_filename(key)))
    return files


def run_line(d):
    """'🕯️ 4 of 6 lives · 🌑 Power cut': the party's lives and the run's twists."""
    exp = d.exp
    parts = [f"🕯️ **{exp.candle}** of {exp.candle_max} lives"]
    if d.world_level():
        parts.append(f"🌍 World level {d.world_level()}")
    for tid in exp.twists:
        tw = d.content.twists.get(tid)
        if tw:
            parts.append(f"{tw['emoji']} {tw['name']}")
    return " · ".join(parts)


def twist_text(d):
    return "\n".join(f"-# {tw['emoji']} **{tw['name']}:** {tw['text']}"
                     for tw in (d.content.twists.get(t) for t in d.exp.twists) if tw)


def room_layout(d, now, attached=None):
    """The LayoutView for the room board (or the ended expedition). `attached` is the set
    of picture names the message already carries, when editing it: only those can be shown.
    Only the two most urgent problems are shown. The rest are in the scouting report."""
    exp = d.exp
    room = d.room_def()
    view = discord.ui.LayoutView(timeout=None)
    color = _zone_color(d)
    if not exp.active:
        color = 0xD4AF37 if exp.status == "victory" else 0x444444
    box = discord.ui.Container(accent_colour=color)

    total = d.total_rooms(exp.room.floor)
    crossroads = exp.active and (exp.phase == "crossroads" or exp.room.kind == "entrance")
    kind_emoji, kind_label = ROOM_KINDS.get(exp.room.kind, ("⚔️", "Fight"))
    where = f"{kind_emoji} {kind_label} · step {exp.room.number} of {total}"
    if getattr(exp.room, "ambush", False):
        where = f"{kind_emoji} {kind_label} · 💥 ambush · step {exp.room.number} of {total}"
    if crossroads:
        header = (f"## Floor {exp.room.floor} · 🚪 The way forks\n*Paths lead off into the dark. "
                  f"Everyone gets a vote; the doors open on the hour.*\n"
                  f"-# {d.zone_name()} · Run #{exp.number} · {BETA}")
    elif exp.active:
        header = (f"## {d.place()} · {room.name}\n*{room.flavor}*\n"
                  f"-# {where} · {d.zone_name()} · Run #{exp.number} · {BETA}")
    else:
        header = (f"## {STATUS_TITLES[exp.status].format(n=exp.number)}\n"
                  f"-# Floor {exp.room.floor} · {room.name} · {BETA}")
    box.add_item(discord.ui.TextDisplay(header))
    art = [(key, a) for key, a in gallery_art(d) if attached is None or key in attached]
    if art:
        box.add_item(discord.ui.MediaGallery(*[discord.MediaGalleryItem(f"attachment://{_filename(key)}")
                                               for key, _ in art]))
    if exp.nodes:
        box.add_item(discord.ui.TextDisplay(run_line(d)))

    if not exp.active:
        box.add_item(discord.ui.Separator())
        opens = f"<t:{int(exp.next_at)}:R>" if exp.next_at > now else "any moment now"
        box.add_item(discord.ui.TextDisplay(f"🕯️ **The next run opens {opens}**, on a new map. Levels, "
                                            f"stashes, uniques and what's been learned carry over."))
        row = discord.ui.ActionRow(_button("dgn:me", "🎒", "Character"), _button("dgn:map", "🗺️", "Map"),
                                   _button("dgn:open", "📬", "Recap"))
        if exp.round_no:
            row.add_item(_button(f"dgn:log:{exp.number}:{exp.round_no}", "📜", "History"))
        box.add_item(row)
        view.add_item(box)
        return view

    nxt = int(exp.next_round_at)
    if exp.highlights:
        box.add_item(discord.ui.TextDisplay(" ".join(exp.highlights[-2:])[:450]))
    if crossroads:
        box.add_item(discord.ui.TextDisplay(fork_text(d)[:1500]))
    else:
        # Keep immediate threats readable even with images disabled.
        problems = sorted(d.open_problems(), key=urgency)
        focus = []
        for f in problems[:2]:
            if f.kind == "monster":
                need = d.need(f)
                focus.append(f"{f.emoji} **{f.name}** · {need - f.done}/{need} · {weakness_text(d, f)}"
                             + "\n" + intent_text(d, f))
            else:
                focus.append(problem_text(d, f))
        if len(problems) > 2:
            focus.append(f"-# +{len(problems) - 2} more in Scouting report")
        if focus:
            box.add_item(discord.ui.TextDisplay("\n".join(focus)[:1400]))
        party = d.members()
        if party:
            hurt = [p.name for p in party if p.hp <= d.stats(p)["max_hp"] * .35]
            line = f"{len(party)} adventurers"
            if hurt:
                line += " · 🩹 Low HP: " + ", ".join(hurt[:5])
            if len(party) == 1:
                p = party[0]
                order = d.order_of(p.user_id)
                line = f"**{p.name}** · ⚡{p.stamina} · " + (d.order_label(order, p) if order else STANCES[p.stance][1])
            box.add_item(discord.ui.TextDisplay(line))
        else:
            box.add_item(discord.ui.TextDisplay("Pick a move to join. Your strategy takes over while you're away."))
    box.add_item(discord.ui.TextDisplay(f"⏳ **{d.next_round_label()}** <t:{nxt}:R> · <t:{nxt}:t>"))
    row = discord.ui.ActionRow(
        _button("dgn:open", "🚪" if crossroads else "⚔️", "Vote" if crossroads else "Play",
                discord.ButtonStyle.danger),
        _button("dgn:report", "🔎", "Scouting report"),
        _button("dgn:me", "🎒", "Character"),
        _button("dgn:map", "🗺️", "Map"))
    if exp.round_no:
        row.add_item(_button(f"dgn:log:{exp.number}:{exp.round_no}", "📜", "History"))
    box.add_item(row)
    view.add_item(box)
    return view


def urgency(f):
    if f.kind == "hazard":
        return 0 if f.timer <= 1 else 3
    return {"charged": 0, "sweep": 1, "windup": 2}.get((f.intent or {}).get("kind"), 4)


def scouting_report(d, now):
    lines = [problem_text(d, f) for f in sorted(d.open_problems(), key=urgency)]
    lines += [party_text(d, now, MAX_PARTY_LINES), *d.exp.between[-4:]]
    return round_details_view(d, {"title": d.room_def().name, "lines": lines, "floor": d.exp.room.floor})


def fork_text(d):
    """The doors open at a crossroads: what's behind each (as far as anyone knows) and who's
    voting for it."""
    exp = d.exp
    votes = d.votes()
    lines = []
    for nid in sorted(exp.choices, key=lambda c: exp.nodes[c]["slot"]):
        kind = d.node_kind(nid)
        emoji, label = ROOM_KINDS[kind]
        names = votes.get(nid, [])
        who = f" · **{len(names)}** vote{'s' if len(names) != 1 else ''}: {', '.join(names[:8])}" if names else ""
        place = d.door_name(nid).split(" (")[0].replace("the ", "").capitalize()
        lines.append(f"{emoji} **{place}: {label}**{who}\n-# {KIND_TEXT[kind]}")
    lines.append("-# Most votes wins; a tie is a coin flip. If nobody votes, the lights pick for you.")
    twists = twist_text(d)
    return "\n".join(lines) + (f"\n{twists}" if twists else "")


def _chunks(lines, limit):
    out, cur = [], ""
    for line in lines:
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    return out + ([cur] if cur else [])


def party_text(d, now, max_lines=MAX_PARTY_LINES):
    """Who's in the fight, their HP and their move for the next round, and who's in the infirmary."""
    exp = d.exp
    party = d.members()
    lines = []
    need = d.party_needed()
    if party:
        lines.append(f"**In the fight ({len(party)})** · in until floor {exp.room.floor} is done")
        for p in party[:max_lines]:
            s = d.stats(p)
            order = d.order_of(p.user_id)
            mark = "✅" if order else "🧭"
            marks = "".join(f" {EFFECT_ICONS[e]}" for e in p.effects)
            hp = max(0, min(p.hp, s["max_hp"]))
            lines.append(f"{mark} **{p.name}** · Lv{p.level} · `{bar(hp, s['max_hp'], 5)}` "
                         f"{hp}/{s['max_hp']} · ⚡{p.stamina}{marks} · {d.order_label(order, p) if order else STANCES[p.stance][1]}")
        if len(party) > max_lines:
            lines.append(f"-# …and {len(party) - max_lines} more")
    else:
        lines.append("**Nobody's in yet.** Pick a move to join. Your strategy works "
                     "until the floor is done.")
    if 0 < len(party) < need:  # a hint, never the number: how many it takes is for players to find out
        what = ("The monsters here look" if any(p.kind == "monster" and not p.resolved for p in exp.room.problems)
                else "This room looks")
        lines.append(f"-# ⚠️ {what} like a lot for " + ("one adventurer" if len(party) == 1 else
                     "so few") + ". More hands, and stronger ones, would help.")
    resting = []
    for key in exp.last_seen:
        p = d.player(int(key))
        if p and p.user_id not in exp.members and d.recovering(p, now):
            resting.append(f"{p.name} (back <t:{int(p.recover_until)}:R>)")
    if resting:
        lines.append("-# 🛏️ In the infirmary: " + ", ".join(resting[:6]))
    return "\n".join(lines)


# --- round logs ----------------------------------------------------------------

SCENE_FILE = "scene.webp"
NOTABLE = ("💡", "⭐", "🏁", "🎁", "➡️", "💥 **Ambush", "🕯️", "🚪 **p", "🏆")


def round_files(log):
    """The round's picture, if it has a scene (room rounds do; a crossroads is just words)."""
    if not log.get("scene"):
        return []
    return [discord.File(io.BytesIO(scene.draw_scene(log["scene"])), filename=SCENE_FILE)]


def round_summary(log):
    """A line or two for under the picture: the big hit, what went down, who fell, and the
    rare lines worth reading (discoveries, level-ups, a new room)."""
    sc = log.get("scene") or {}
    people = sc.get("people", [])
    parts = []
    totals = sorted(((sum(p.get("dealt", {}).values()), p["name"]) for p in people), reverse=True)
    if sc.get("teamwork"):
        parts.append(sc["teamwork"][-1])
    elif totals and totals[0][0] > 0:
        parts.append(f"💥 **{totals[0][1]}** hit hardest: **−{totals[0][0]}**")
    for f in sc.get("foes", []):
        if f.get("state") == "defeated":
            parts.append(f"🏆 {f['emoji']} {f['name']} is down")
        elif f.get("state") == "winding":
            parts.append(f"⏳ {f['emoji']} {f['name']} is winding up!")
        elif f.get("state") == "stunned":
            parts.append(f"😵 {f['name']} is stunned")
    fell = [p["name"] for p in people if p.get("fell") and p.get("was", 0) > 0]
    if fell:
        parts.append("🪦 " + ", ".join(f"**{n}**" for n in fell) + " fell")
    lost = sum(max(0, p.get("was", 0) - p["hp"]) for p in people)
    if lost:
        parts.append(f"🩸 the party took **−{lost}**")
    if not parts:
        parts.append("*A quiet round.*")
    notable = [line for line in log.get("lines", []) if line.startswith(NOTABLE)
               and "stands around" not in line][:4]
    return "\n".join([" · ".join(parts)] + notable)


def round_log_view(d, log, pictured=False):
    """One round as its own message in the channel. With a picture: the picture, a line or
    two, and a button for the full play-by-play. Without: the play-by-play itself."""
    if pictured:
        view = discord.ui.LayoutView(timeout=None)
        zone = d.content.floors[log.get("floor", 1)].zone if log.get("floor") in d.content.floors else None
        box = discord.ui.Container(accent_colour=ZONE_COLORS.get(zone, 0x2B6CB0))
        box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{SCENE_FILE}")))
        box.add_item(discord.ui.TextDisplay(round_summary(log)[:TEXT_LIMIT]))
        if log.get("run") and log.get("round_no"):
            box.add_item(discord.ui.ActionRow(
                _button(f"dgn:log:{log['run']}:{log['round_no']}", "📜", "Play-by-play")))
        view.add_item(box)
        return view
    return round_details_view(d, log)


def round_details_view(d, log):
    """One round's whole story, in words."""
    view = discord.ui.LayoutView(timeout=None)
    zone = d.content.floors[log.get("floor", 1)].zone if log.get("floor") in d.content.floors else None
    box = discord.ui.Container(accent_colour=ZONE_COLORS.get(zone, 0x2B6CB0))
    lines = list(log["lines"]) or ["*A quiet round. Nothing stirs.*"]
    text = f"### ⚔️ {log['title']}\n" + "\n".join(lines)
    while len(text) > TEXT_LIMIT and len(lines) > 4:
        lines = lines[:2] + ["…"] + lines[4:]  # drop from the middle, keep how it started and ended
        text = f"### ⚔️ {log['title']}\n" + "\n".join(lines)
    for chunk in _chunks(text[:TEXT_LIMIT].split("\n"), 1900):
        box.add_item(discord.ui.TextDisplay(chunk))
    run, number = log.get("run"), log.get("round_no")
    if run and number:
        row = discord.ui.ActionRow()
        if number > 1:
            row.add_item(_button(f"dgn:page:{run}:{number - 1}", "◀️", "Earlier"))
        if d.exp and d.exp.number == run and number < d.exp.round_no:
            row.add_item(_button(f"dgn:page:{run}:{number + 1}", "▶️", "Later"))
        if row.children:
            box.add_item(row)
    view.add_item(box)
    return view


# --- the private orders panel ---------------------------------------------------

def orders_panel(d, player, message, now):
    """The player's own controller: news since they last looked, their state, and their
    move for the next round. Buttons here edit this same panel."""
    exp = d.exp
    view = discord.ui.LayoutView(timeout=900)
    box = discord.ui.Container(accent_colour=_zone_color(d))
    news = d.take_news(player)
    top = []
    if news or (player.journal and not message):
        title = "Since you last looked" if news else "Your last recap"
        top.append(f"📬 **{title}**\n" + "\n".join(f"- {n}" for n in player.journal))
    if message:
        top.append(message)
    if top:
        text = "\n\n".join(top)
        box.add_item(discord.ui.TextDisplay(text if len(text) < 1800 else "…" + text[-1800:]))
        box.add_item(discord.ui.Separator())

    active = exp is not None and exp.active
    inside = d.inside(player.user_id)
    s = d.stats(player)
    bag = player.bag()
    recovering = d.recovering(player, now)
    order = d.order_of(player.user_id) if inside else None
    status = []
    if active:
        nxt = int(exp.next_round_at)
        status.append(f"⏳ **{d.next_round_label()}** <t:{nxt}:R> *(<t:{nxt}:t>)*")
    icon, word = ch.DAMAGE_TYPES[s["dtype"]]
    if inside:
        status.append(f"❤️ **{max(0, min(player.hp, s['max_hp']))}/{s['max_hp']}** HP · ⚡ **{player.stamina}**/"
                      f"{ch.STAMINA_MAX} · 🎒 {len(bag)}/{s['bag']}"
                      + (f" · 🪙 {player.run_coins} carried" if player.run_coins else ""))
        status.append(f"{icon} Your weapon does **{word}** damage · 🎯 {s['accuracy']}% to hit an easy target")
        for e in player.effects:
            status.append(f"{EFFECT_ICONS[e]} You're **{EFFECT_WORDS[e]}**"
                          + {"daze": ": you'll lose your next move.", "bleed": ": −1 HP a round. A bandage stops it.",
                             "blind": ": your aim is worse. A bandage wipes it off.",
                             "tangle": ": worse aim and no dodging next round."}[e])
        if order:
            again = "" if order.startswith(("go:", "give:")) else (
                " Just this round." if player.user_id in exp.once else " Repeating in this room.")
            status.append(f"✅ **Your move:** {d.order_label(order, player)}.{again}")
        elif exp.phase == "crossroads":
            status.append("🚪 **The way forks.** Vote for a path below (or bandage someone). The doors open "
                          "on the hour.")
        else:
            status.append(f"🧭 **{STANCES[player.stance][1]}** · {STANCES[player.stance][2]}")
        if exp.phase == "room":
            for foe in d.open_problems("monster"):
                if foe.intent.get("target") == player.user_id and foe.intent.get("kind") == "charged":
                    status.insert(0, f"💥 **{foe.name} is coming for you.** Guard or interrupt it before the hour.")
                    break
            status.append("Pick a move for one round. Choosing a strategy clears your combat order.")
        resisted, spare = d.resisted_by(player) if exp.phase == "room" else ([], False)
        if resisted:
            names = ", ".join(f"{m.emoji} {m.name}" for m in resisted)
            status.append(f"⚠️ {names} resist{'s' if len(resisted) == 1 else ''} your {icon} {word}: your hits "
                          "do half or less. " + ("Swap to the other weapon in your bag on the 🎒 Character sheet, "
                                               "or go after something else." if spare else
                                               "Go after something else, or guard and bandage. Next time, "
                                               "carry a spare weapon of another kind in your bag."))
        sp = d.special(player)
        status.append(f"{sp['emoji']} **{sp['name']}** ({sp['cost']}⚡): {sp['text']} "
                      f"*You get +1⚡ each round you act.*")
        if d.rookie_gap(player):
            status.append("🍀 Rookie's luck: you hit harder and have more HP on this floor.")
    elif recovering:
        status.append(f"🛏️ You're in the infirmary. Back in action <t:{int(recovering)}:R>.")
    elif active:
        what = "Vote on the way" if exp.phase == "crossroads" else "Pick a move"
        status.append(f"🏠 You're in town ({s['max_hp']} HP). {what} to join. Once you're in, "
                      f"you're in until floor {exp.room.floor} is done, then return to town. Your strategy plays while you’re away.")
    else:
        opens = f"<t:{int(exp.next_at)}:R>" if exp and exp.next_at > now else "shortly"
        status.append(f"🕯️ The next run opens {opens}.")
    box.add_item(discord.ui.TextDisplay("\n".join(status)[:1750]))
    if player.helpers:
        box.add_item(discord.ui.ActionRow(discord.ui.Select(
            custom_id="dgn:thanks", placeholder="☕ Leave a private thank-you…",
            options=[discord.SelectOption(label=f"Thank {name}"[:100], value=uid)
                     for uid, name in player.helpers.items()])))
    if active and not recovering:
        box.add_item(discord.ui.ActionRow(discord.ui.Select(
            custom_id="dgn:stance", placeholder=f"Strategy · {STANCES[player.stance][1]}",
            options=[discord.SelectOption(label=name, description=desc, emoji=emoji, value=key)
                     for key, (emoji, name, desc) in STANCES.items()])))

    if active:
        choices = d.order_choices(player)
        if len(choices) > 3:
            box.add_item(discord.ui.ActionRow(discord.ui.Select(
                custom_id="dgn:move", placeholder="⚔️ Choose your next move…", disabled=bool(recovering),
                options=[discord.SelectOption(label=label[:100], emoji=emoji, value=move, default=move == order)
                         for move, emoji, label in choices[:25]])))
        elif choices:
            row = discord.ui.ActionRow()
            for move, emoji, label in choices:
                style = discord.ButtonStyle.success if move == order else discord.ButtonStyle.secondary
                row.add_item(_button(f"dgn:o:{move}", emoji, label[:80], style, disabled=bool(recovering)))
            box.add_item(row)
        special = d.special_choices(player) if inside and exp.phase == "room" else None
        if special and not recovering:
            sp, options, ready = special
            if not ready:
                box.add_item(discord.ui.ActionRow(discord.ui.Select(
                    custom_id="dgn:s", disabled=True, options=[discord.SelectOption(label="-", value="-")],
                    placeholder=f"{sp['emoji']} {sp['name']}: needs {sp['cost']}⚡ (you have {player.stamina})")))
            elif len(options) == 1 and not sp["target"]:
                move = options[0][0]
                style = discord.ButtonStyle.success if move == order else discord.ButtonStyle.primary
                box.add_item(discord.ui.ActionRow(_button(f"dgn:o:{move}", sp["emoji"],
                                                          f"{sp['name']} ({sp['cost']}⚡)", style)))
            else:
                box.add_item(discord.ui.ActionRow(discord.ui.Select(
                    custom_id="dgn:s", placeholder=f"{sp['emoji']} {sp['name']} ({sp['cost']}⚡) on…", options=[
                        discord.SelectOption(label=label[:100], emoji=emoji, value=move, default=move == order)
                        for move, emoji, label in options[:25]])))
        helps = d.help_choices(player)[:25]
        if helps and not recovering:
            select = discord.ui.Select(custom_id="dgn:h", placeholder="🩹 Help a teammate…", options=[
                discord.SelectOption(label=label[:100], emoji=emoji, value=move, default=move == order)
                for move, emoji, label in helps])
            box.add_item(discord.ui.ActionRow(select))

    row = discord.ui.ActionRow()
    if inside:
        if order and player.user_id in exp.once and not order.startswith(("go:", "give:")):
            row.add_item(_button(f"dgn:repeat:{order}", "🔁", "Repeat in room"))
        for effect, emoji, verb in (("heal", "🥛", "Drink"), ("throw", "💥", "Throw")):
            found = [i for i in bag if d.content.items[i.base].effect == effect]
            if found:
                name = d.content.items[found[0].base].name
                row.add_item(_button(f"dgn:pu:{found[0].id}", emoji, f"{verb} {name} ×{len(found)}"[:80],
                                     discord.ButtonStyle.primary))
    row.add_item(_button("dgn:me", "🎒", "Character"))
    if active and exp.nodes:
        row.add_item(_button("dgn:map", "🗺️", "Map"))
    box.add_item(row)
    view.add_item(box)
    return view


def map_view(d):
    """The run's map, privately: the picture, the candle and twists, and a key to the medallions."""
    exp = d.exp
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=_zone_color(d))
    box.add_item(discord.ui.TextDisplay(f"### 🗺️ Run #{exp.number} · floor {exp.room.floor}: "
                                        f"{d.zone_name()}\n{run_line(d)}"))
    box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://map.jpg")))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay("### 📖 The journey\n" + journey_text(d)))
    box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{JOURNEY}.jpg")))
    key = " · ".join(f"{e} {label}" for k, (e, label) in ROOM_KINDS.items())
    lines = [f"-# {key}",
             "-# 🔴 the way you came · ✔️ cleared · faded: out of reach · 🕯️ where the party is",
             "-# 🕯️ The party's lives: every fall costs one, and a hearth gives one back. When they're gone, "
             "the run is over and the workshop draws a new map."]
    twists = twist_text(d)
    box.add_item(discord.ui.TextDisplay("\n".join(lines) + (f"\n{twists}" if twists else "")))
    album = exp.world.get("album", {})
    if album:
        box.add_item(discord.ui.ActionRow(discord.ui.Select(
            custom_id="dgn:album", placeholder="📸 Album · revisit a boss victory…",
            options=[discord.SelectOption(label=card["zone"], value=key, description=card["name"])
                     for key, card in album.items()])))
    view.add_item(box)
    return view


def swap_preview(d, player, item, slot, before):
    """Calculate the change using a copy, including weapon scaling and shared auras."""
    trial = ch.Player.from_dict(player.to_dict())
    ok, message = ch.move_item(d.content, trial, trial.item(item.id), slot, inside=d.inside(player.user_id))
    if not ok:
        return "⚠️ " + message
    after = d.stats(trial)
    changes = []
    damage = [sum(s["damage"]) / 2 + s["damage_bonus"] for s in (before, after)]
    if damage[1] != damage[0]:
        changes.append(f"{damage[1] - damage[0]:+g} avg dmg")
    for key, unit in (("max_hp", "HP"), ("armor", "armor"), ("bag", "slots"), ("accuracy", "% hit"),
                      ("crit", "% crit"), ("dodge", "% dodge"), ("heal", "healing"), ("stun", "% stun")):
        delta = after[key] - before[key]
        if delta:
            changes.append(f"{delta:+g}" + ("" if unit.startswith("%") else " ") + unit)
    return " · ".join(changes)


def inventory_embed(d, player, view, note=None):
    content = d.content
    inside = d.inside(player.user_id)
    item = player.item(view.selected)
    lines = [f"> {note}"] if note else []
    s = d.stats(player)
    hp = player.hp if inside else s["max_hp"]
    lines.append(f"❤️ {hp}/{s['max_hp']}   ·   🛡️ {s['armor']}   ·   🪙 {player.coins} banked"
                 + (f"   ·   {player.run_coins} carried" if inside else ""))
    if item:
        base = content.items[item.base]
        where = ch.SLOT_NAMES.get(item.location) or ch.STORES[item.location]
        lines += [f"### {ch.item_label(content, item)}",
                  f"**{item.rarity.title()}** · Item level {item.ilvl} · {where}",
                  ch.item_summary(content, item)]
        if view.mode == "confirm":
            lines.append("⚠️ **Permanently salvage this item?** You can’t undo this.")
        elif view.mode == "gift":
            lines.append("🎁 Choose who gets this item, then press Give item.")
        else:
            if base.flavor:
                lines.append(f"*{base.flavor}*")
            if not item.equipped:
                for slot in ch.fits(content, item):
                    old = player.equipped(slot)
                    comparison = (f"{ch.item_label(content, old)} · {ch.item_summary(content, old)}"
                                  if old else "Empty")
                    lines.append(f"**{ch.SLOT_NAMES[slot]}** · {comparison}")
                    delta = swap_preview(d, player, item, slot, s)
                    if delta:
                        lines.append(f"↳ {delta}")
            if item.rarity == "unique":
                lines.append("🔒 Bound · cannot be given away or salvaged.")
    else:
        lines.append("Select a numbered item or equipped piece to inspect it. Change hats in **Look**.")
    if inside:
        lines.append("🔒 Stash in town · Unequipped pack gear is at risk if you fall.")
    if len(player.bag()) >= s["bag"]:
        lines.append("⚠️ Pack full. Extra dungeon drops are salvaged for coins.")
    if len(player.stash()) >= ch.STASH_SIZE:
        lines.append("⚠️ Stash full. Extra gear is salvaged when you return to town.")
    color = int(inventory.RIMS[item.rarity][1:], 16) if item else 0xE7B45D
    embed = discord.Embed(title=f"{player.name} · Level {player.level}", description="\n".join(lines), color=color)
    embed.set_image(url="attachment://inventory.png")
    embed.set_footer(text=f"Pack {len(player.bag())}/{s['bag']}   •   Stash {len(player.stash())}/{ch.STASH_SIZE}"
                          f"   •   {sum(i.equipped for i in player.items)}/{len(ch.EQUIP_SLOTS)} equipped")
    return embed


def character_embed(d, player, now, note=None):
    content = d.content
    s = d.stats(player)
    inside = d.inside(player.user_id)
    need = ch.xp_to_next(player.level)
    title = f"{player.name} · Level {player.level}"
    desc = []
    if note:
        desc += [f"> {note}", ""]
    desc.append(f"`{bar(player.xp, need, 10)}` {player.xp}/{need} XP")
    if player.points:
        desc.append(f"✨ **{player.points} stat point{'s' if player.points != 1 else ''} to spend!**")
    until = d.recovering(player, now)
    desc.append("📍 " + ("In the dungeon" if inside else
                        f"In the infirmary (back <t:{int(until)}:R>)" if until else "In town (safe)"))
    embed = discord.Embed(title=title, description="\n".join(desc), color=0x2E7D32)
    embed.set_thumbnail(url="attachment://me.png")  # their emoji character, sent with the panel

    def stat(name):
        base = getattr(player, name)
        bonus = s[name] - base
        return f"{s[name]}" + (f" ({'+' if bonus > 0 else ''}{bonus})" if bonus else "")

    embed.add_field(name="Stats", value=(f"💪 Might {stat('might')} · hammers, spears, hazards\n"
                                         f"🏃 Agility {stat('agility')} · daggers, whips, dodging, traps\n"
                                         f"🧠 Wits {stat('wits')} · spells, bandages, locks\n"
                                         f"❤️ Vitality {stat('vitality')} · +{ch.HP_PER_VITALITY} HP each"),
                    inline=False)
    lo, hi = s["damage"]
    hp = player.hp if inside else s["max_hp"]
    icon, word = ch.DAMAGE_TYPES[s["dtype"]]
    embed.add_field(name="Combat", value=(f"❤️ {hp}/{s['max_hp']} HP · 🛡️ {s['armor']} armor\n"
                                          f"⚔️ {lo}–{hi} +{s['damage_bonus']:.1f} {icon} {word} "
                                          f"({s['family'] or 'unarmed'})\n🎯 {s['accuracy']}% to hit · "
                                          f"💥 {s['crit']}% crit · 💨 {s['dodge']}% dodge · 🩹 heals {round(s['heal'])}"))
    embed.add_field(name="Coins",
                    value=f"🪙 {player.coins} banked" + (f" · {player.run_coins} carried" if player.run_coins else ""))
    embed.set_footer(text=f"Rooms cleared: {player.rooms_cleared} · Deepest floor: {player.deepest_floor} · "
                          f"Falls: {player.deaths}")
    return embed


def beta_announcement(content):
    """(view, files) for the one-time post that the dungeon has become a slow MUD (beta)."""
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=0xB3261E)
    files = []
    path = art_path(content.zones["toy-workshop"]["art"])
    if path:
        files.append(discord.File(path, filename="opening.webp"))
        box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://opening.webp")))
    box.add_item(discord.ui.TextDisplay(
        "## 🛠️ The Workshop Below\n"
        "Join your friends on an expedition through five floors of enchanted toys and holiday mischief."))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "⏳ **One round an hour.** Press **Play** and choose a move to join. At a fork, vote for a path.\n"
        "🧭 **Going away?** Your strategy keeps earning XP. Take over for a round or repeat a move in this room.\n"
        "🩹 **Look after each other.** You can still fall while away. A fall costs a shared life and sends you "
        "to the infirmary. Clear the floor to return to town with your loot.\n"
        "📖 **History** shows earlier rounds. Open **Map** to see your journey and boss photos."))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "-# 🧪 This is a **beta** and a work in progress: expect rough edges, balance changes and "
        "maybe another reset. Say what feels off right here in the channel."))
    view.add_item(box)
    return view, files


COMBAT_TITLE = "## ⚔️ Combat overhaul: the workshop fights back"


def combat_announcement():
    """The one-time post that combat has been rebuilt (beta)."""
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=0xB3261E)
    box.add_item(discord.ui.TextDisplay(
        f"{COMBAT_TITLE}\n"
        "The first version was too easy, so fights have been rebuilt to feel real and to need a party. "
        "Everyone starts fresh once more (it's a beta!)."))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "❤️ **Small numbers, real stakes.** You start with **10 HP**, so every hit shows. You level up fast "
        "and spend 3 points a level: 💪 Might (hammers, spears, hazards), 🏃 Agility (daggers, whips, "
        "dodging, traps), 🧠 Wits (spells, bandages, locks), ❤️ Vitality (HP).\n"
        "🎯 **Not every swing lands.** You roll to hit, and so do they. Armor can turn a blow aside.\n"
        "💡 **Find their weak spots.** Weapons do 🔪 slashing, 🪡 piercing, 🔨 crushing or 🔥 flame "
        "damage, and every monster is made of something that's weak to one kind (double damage) and "
        "tough against another (half). Nobody knows which until someone lands the right hit; then the "
        "board marks it for everyone, for good.\n"
        "😵 **Hits leave marks.** Hammers daze, blades open bleeding wounds, spells set things burning. "
        "The monsters daze, cut, blind and tangle you right back. A bandage stops the bleeding.\n"
        "👥 **You can't do this alone.** The deeper you go, the tougher it gets: more people, and "
        "stronger ones, make all the difference. If everyone in the fight falls, the monsters recover. "
        "Bring friends, and bring different weapons.\n"
        "⏳ **The countdown to the next round** now sits at the top of the board."))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "-# 🧪 Still a **beta**: numbers will move as we see how real fights go. Say what feels off "
        "right here in the channel."))
    view.add_item(box)
    return view


RUNS_TITLE = "## 🗺️ Runs, maps and a candle: the workshop changes every time"


def runs_announcement(d):
    """(view, files): the one-time post about rogue-like runs, with the live map."""
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=0xB3261E)
    box.add_item(discord.ui.TextDisplay(
        f"{RUNS_TITLE}\n"
        "The Workshop Below is now a **rogue-like**. Every run draws a new map, and the first few runs "
        "probably won't make it to the bottom. That's the idea: you come back stronger, and the "
        "workshop is never the same twice."))
    files = []
    if d.exp is not None and d.exp.nodes:
        box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://map.jpg")))
        files.append(map_file(d))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "🗺️ **A new map every run.** Each floor is a few steps deep, and paths fork. At every fork the "
        "party gets **an hour to vote** on the way: ⚔️ fights, 💀 elites (one tough monster with a twist, "
        "sure loot), 🎁 treasure, 🔥 hearths (heal up, relight the candle), ❓ odd finds (they might bless "
        "you, or not) and ❔ rooms nobody can see into. The 👑 boss waits at the bottom, and it isn't always "
        "the same one.\n"
        "🕯️ **The candle.** Every run gets one. It burns down every few hours, and every fall puts out a "
        "flame (everyone falling at once, more). When it goes out, the run is over: whoever's still inside "
        "loses their bag, and the workshop redraws itself.\n"
        "🎲 **Twists.** Each run rolls a twist or two (a power cut, frozen pipes, a sugar rush…) and some "
        "monsters show up armored, frenzied, gilded or giant.\n"
        "🟣 **Uniques.** One-of-a-kind finds with powers (Krampus's Switch, Befana's Broom, the "
        "Lamplighter's Wick…). They come from elites, odd finds and bosses, and they're yours for good.\n"
        "💪 **What carries over:** your level, your stash, your uniques, and every weak spot anyone has "
        "found. Each try makes the next one easier."))
    box.add_item(discord.ui.Separator())
    box.add_item(discord.ui.TextDisplay(
        "-# 🧪 Still a **beta**. Your characters are kept. The run that was going on has been wrapped up, "
        "and everyone inside was carried home with their loot. Press **🗺️ Map** on the board any time."))
    view.add_item(box)
    return view, files


def run_record(d):
    """The record of a run that just ended, with its final map."""
    exp = d.exp
    won = exp.status == "victory"
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(accent_colour=0xD4AF37 if won else 0x444444)
    walked = len(exp.trail)
    head = STATUS_TITLES[exp.status].format(n=exp.number)
    hours = max(1, round((exp.ended_at - exp.started_at) / 3600))
    lines = [f"## {head}",
             f"Reached **floor {exp.room.floor}: {d.zone_name()}**, {walked} room{'s' if walked != 1 else ''} "
             f"along the map, "
             f"in {exp.round_no} rounds (about {hours} hours)."]
    box.add_item(discord.ui.TextDisplay("\n".join(lines)))
    box.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://map.jpg")))
    facts = [run_line(d), journey_text(d)]
    if exp.falls:
        falls = sorted(exp.falls.items(), key=lambda kv: -kv[1])
        facts.append("💀 Falls: " + ", ".join(f"{n} ×{k}" if k > 1 else n for n, k in falls[:10]))
    if exp.found:
        facts.append("🟣 Uniques found: " + "; ".join(exp.found[:8]))
    facts.append("-# A new run opens shortly, on a new map. Levels, stashes, uniques and weak spots carry over."
                 if not won else "-# A new run opens shortly. Can you do it again?")
    box.add_item(discord.ui.TextDisplay("\n".join(facts)))
    view.add_item(box)
    return view


def look_embed(player, note=None):
    """🎨 The character creator: a big preview, and how it reacts in a fight."""
    found = len(player.hats)
    lines = ([f"> {note}", ""] if note else []) + [
        "Pick a face, skin tone and hair: each pick is saved right away." if "face" in player.look else
        "This is the look you were given for now. Pick a face, skin tone and hair to make it yours: "
        "each pick is saved right away.",
        "",
        f"🎩 **Hats** are found on runs, not picked: you've found **{found}** of {len(ch.HATS)}."
        + (" Press the hat button to change." if found else " Clear rooms to find some (bosses always drop one)."),
        "",
        "Your face changes in the fight picture when something happens: 🤩 MVP, 😣 a big hit, "
        "😰 nearly down, 😴 idle, 😵 fell."]
    embed = discord.Embed(title=f"🎨 {player.name}'s character", description="\n".join(lines), color=0xDEAC3A)
    embed.set_image(url="attachment://look.png")
    return embed


def starter_embed(content):
    lines = ["Welcome to **The Workshop Below**. Something went wrong beneath the North Pole.",
             "", "There are no classes: your gear and stats decide how you fight. Monsters are weak to some "
             "kinds of damage and shrug off others, so a party with a bit of everything does best. "
             "Pick a starting weapon:", ""]
    for item in content.starters():
        icon, word = ch.DAMAGE_TYPES[item.dtype or ch.FAMILY_TYPE[item.family]]
        lines.append(f"**{item.name}** ({item.family}, {icon} {word}, {ch.FAMILY_STAT[item.family].title()}): "
                     f"{item.flavor}")
    lines += ["", "You'll also get an Elf Apron and two Eggnogs. Good luck."]
    return discord.Embed(title="🕯️ A new adventurer", description="\n".join(lines), color=0xB3261E)
