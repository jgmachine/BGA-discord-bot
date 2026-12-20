"""Read-only character sheet. Snapshot game facts before rendering the artwork in a worker."""
import io

import discord
from PIL import Image, ImageDraw, ImageOps

from . import gear_art, scene
from .engine import characters as ch
from .engine import expedition as ex
from .engine.content import ART_DIR
from .gear_art import font

PAGES = ("Overview", "Combat", "Field", "Record")
ATTRIBUTES = ("might", "agility", "wits", "vitality")
ART = {"might": ("workshop-hammer", "hammer"), "agility": ("candy-cane-shiv", "dagger"),
       "wits": ("elf-manual", "tome"), "vitality": ("mistletoe-sprig", "trinket"),
       "guard": ("cookie-tin-lid", "shield"), "light": ("carolers-lantern", "lantern"),
       "star": ("north-star-shard", "trinket"), "bell": ("jingle-bell", "trinket"),
       "flask": ("hot-cocoa", "consumable"), "bag": ("belsnickels-sack", "trinket")}
GOLD, IVORY, MINT, NIGHT = "#efc57b", "#fff2d4", "#82e2bc", "#101c22"


def progress_range(d, p, s, kind):
    trap = kind == "trap"
    double = trap and ch.has_power(d.content, p, "sure-hands")
    values = [d.skill_progress(s, [ex.SKILL_STAT[kind]], roll, trap) * (2 if double else 1)
              for roll in (2, 4)]
    return f"{values[0]}–{values[1]}"


def training(d, p, stat):
    """Show a real simulated point spend. Never mutate the live character."""
    trial = ch.Player.from_dict(p.to_dict())
    if not ch.spend_point(trial, stat):
        return "No points available."
    broom = ch.has_power(d.content, p, "sure-hands")

    def values(player):
        s = d.stats(player)
        return {stat.title(): s[stat], "Max HP": s["max_hp"], "Damage bonus": s["damage_bonus"],
                "Base aim": f"{s['accuracy']}%", "Critical": f"{s['crit']}%", "Dodge": f"{s['dodge']}%",
                "Bandage HP": d.bandage_hp(s), "Trap risk": f"{d.disarm_risk(s, broom):g}%",
                **{name: progress_range(d, player, s, key) for key, name in
                   (("hazard", "Hazards"), ("lock", "Locks"), ("trap", "Traps"))}}

    before, after = values(p), values(trial)
    changes = [f"{label} **{value} → {after[label]}**" for label, value in before.items() if value != after[label]]
    return " · ".join(changes)


def snapshot(d, p, now, page="Overview"):
    s = d.stats(p)
    inside = d.inside(p.user_id)
    gap = d.rookie_gap(p)
    maxed = p.level >= ch.LEVEL_CAP
    next_xp = ch.xp_to_next(p.level)
    location = d.zone_name() if inside else ("Infirmary" if d.recovering(p, now) else "In town")
    main = ch.FAMILY_STAT[s["family"]]
    lo, hi = (v + s["damage_bonus"] for v in s["damage"])
    damage = f"{lo:g}–{hi:g}"
    dodge = 0 if p.effects.get("tangle") else s["dodge"]
    guard = f"{s['block'] or ex.UNSHIELDED_BLOCK:.0%}"
    heal = d.bandage_hp(s)
    notes = []
    if inside and p.effects:
        notes.append(" · ".join(f"{ex.EFFECT_ICONS[e]} {ex.EFFECT_WORDS[e].title()} ×{n}"
                                for e, n in p.effects.items()))
    if d.recovering(p, now):
        notes.append(f"🛏️ Ready to rejoin <t:{int(p.recover_until)}:R>.")
    if page == "Overview":
        tiles = []
        for attr in ATTRIBUTES:
            base = getattr(p, attr)
            bonus = s[attr] - base
            detail = f"Base {base}" + (f"   {bonus:+} bonus" if bonus else "")
            tiles.append((attr, attr.title(), s[attr], detail))
        footer = [("Damage", damage), ("Armor", s["armor"]), ("Bandage", f"{heal} HP")]
        weapon = p.equipped("weapon")
        name = ch.item_label(d.content, weapon) if weapon else "Bare hands"
        notes.append(f"{name} · **{main.title()}** powers your attacks.")
        notes.append(f"{ex.STANCES[p.stance][0]} **{ex.STANCES[p.stance][1]}** · {ex.STANCES[p.stance][2]}")
        if p.points:
            notes.append(f"✨ **{p.points} unspent** · Pick an attribute to preview the change.")
    elif page == "Combat":
        sp = d.special(p)
        tiles = [("might", "Per hit", damage, ch.DAMAGE_TYPES[s["dtype"]][1].title()),
                 ("agility", "Base aim", f"{s['accuracy']}%", "Before evasion"),
                 ("guard", "Guard", guard, "While guarding"),
                 ("vitality", "Dodge", f"{dodge}%", "Normal blows")]
        footer = [("Crit", f"{s['crit']}%"), ("Armor", s["armor"]), ("Stun", f"{min(s['stun'], 100)}%")]
        notes.append(f"{sp['emoji']} **{sp['name']}** · {sp['cost']}⚡ · {sp['text']}")
        notes.append("Damage is before armor and weaknesses. " +
                     ("Daggers roll twice. " if s["family"] == "dagger" else "") +
                     "Ordinary stuns affect non-bosses.")
        if inside:
            for f in d.open_problems("monster") if d.exp.phase == "room" else []:
                known = {"weak": " · weak", "resist": " · resistant"}.get(d.known_verdict(f, s["dtype"]), "")
                notes.append(f"{f.emoji} **{f.name}** · {d.hit_chance(p, s, f)}% to hit{known}")
            if gap:
                notes.append(f"🍀 Rookie bonus included · +{gap * ex.ROOKIE_HP} HP and +{gap * ex.ROOKIE_DAMAGE} damage.")
        else:
            notes.append("Join a fight for hit chances against each enemy.")
    elif page == "Field":
        risk = d.disarm_risk(s, ch.has_power(d.content, p, "sure-hands"))
        tiles = [("flask", "Bandage", f"{heal} HP", "Flask included" if s["offhand"] == "flask" else "Per action"),
                 ("light", "Locks", progress_range(d, p, s, "lock"), "Wits"),
                 ("bell", "Traps", progress_range(d, p, s, "trap"), f"{risk:g}% snap risk"),
                 ("might", "Hazards", progress_range(d, p, s, "hazard"), "Might")]
        footer = [("Coin bonus", f"{s['coins']:+}%"), ("XP bonus", f"{s['xp']:+}%"), ("Loot bonus", f"{s['loot']:+}%")]
        notes.append("Ranges show progress per successful action. Reward bonuses exclude run and floor modifiers.")
        if inside:
            auras = d.auras()
            notes.append("🤝 **Active party bonuses** · " + (" · ".join(f"+{v} {ch.MOD_LABELS[k]}" for k, v in auras.items()) or "None"))
        for item in p.items:
            if item.equipped and (ch.item_auras(d.content, item) or d.content.items[item.base].power):
                notes.append(f"{ch.item_label(d.content, item)} · {ch.item_summary(d.content, item)}")
        if inside:
            notes.extend(f"{tw['emoji']} **{tw['name']}** · {tw['text']}" for tw in
                         (d.content.twists[t] for t in d.exp.twists if t in d.content.twists))
    else:
        record = p.career
        tiles = [("star", "Rooms", p.rooms_cleared, "Cleared"),
                 ("light", "Depth", p.deepest_floor, "Deepest floor"),
                 ("bag", "Banked", p.coins, "Coins in town"),
                 ("bell", "Hats", f"{len(p.hats)}/{len(ch.HATS)}", "Collected")]
        footer = [("Falls", p.deaths), ("Pack", f"{len(p.bag())}/{s['bag']}"), ("Carried", p.run_coins)]
        notes += ["**Since record tracking began**",
                  f"⚔️ {record.get('rounds', 0)} actions in rooms · {record.get('finishes', 0)} finishing blows",
                  f"💥 {record.get('dealt', 0)} attack damage · {record.get('taken', 0)} damage taken",
                  f"🩹 {record.get('healed', 0)} HP restored to friends · {record.get('covers', 0)} hits intercepted"]
    return dict(page=page, name=p.name, level=p.level, uid=p.user_id, look=dict(p.look), outfit=ch.outfit(d.content, p),
                art=d.room_def().art if inside else "town/infirmary" if d.recovering(p, now) else "rooms/assembly-hall", location=location, notes=notes,
                hp=(min(s["max_hp"], max(0, p.hp)) if inside else s["max_hp"], s["max_hp"]),
                stamina=(p.stamina, ch.STAMINA_MAX) if inside else None,
                xp=None if maxed else (p.xp, next_xp), tiles=tiles, footer=footer)


def describe(card):
    fields = [card["name"], f"Level {card['level']}", card["location"]]
    for key in ("hp", "stamina", "xp"):
        pair = card[key]
        if pair:
            fields.append(f"{key.upper()} {pair[0]}/{pair[1]}")
    fields.extend(f"{title} {value}, {detail}" for _, title, value, detail in card["tiles"])
    fields.extend(f"{title} {value}" for title, value in card["footer"])
    return ". ".join(fields)[:1024]


def embed(card, note=None, preview=None):
    lines = [f"**{card['name']}** · {card['page']}"]
    if note:
        lines.append(f"> {note}")
    lines.extend([preview] if preview else card["notes"])
    out = discord.Embed(description="\n".join(lines)[:4000], color=0xEFC57B)
    out.set_image(url="attachment://hero.webp")
    return out


def draw(card):
    """A landscape character portrait, three gauges, four illustrated traits and a summary strip."""
    img = Image.new("RGBA", (1080, 1030), NIGHT)
    backdrop = ART_DIR / f"{card['art']}.webp"
    if not backdrop.is_file():
        backdrop = ART_DIR / "rooms/assembly-hall.webp"
    with Image.open(backdrop) as art:
        banner = ImageOps.fit(art.convert("RGB"), (1080, 454), centering=(.5, .56))
    fade = Image.new("L", (1080, 1))
    fade.putdata([max(20, min(240, (x-100)*.64)) for x in range(1080)])
    img.paste(Image.new("RGB", banner.size, NIGHT), (0, 0))
    img.paste(banner, (0, 0), ImageOps.invert(fade.resize(banner.size)))
    pen = ImageDraw.Draw(img)

    def text(x, y, value, size, color=IVORY, width=450, anchor="lm", serif=False):
        value = str(value)
        while size > 22 and font(size, serif).getlength(value) > width:
            size -= 1
        face = font(size, serif)
        if face.getlength(value) > width:
            while value and face.getlength(value + "…") > width:
                value = value[:-1]
            value += "…"
        pen.text((x, y), value, anchor=anchor, fill=color, font=face, stroke_width=1, stroke_fill=NIGHT)

    def ornament(x, y):
        pen.polygon([(x-12, y), (x, y-12), (x+12, y), (x, y+12)], fill=GOLD)
        pen.ellipse((x-4, y-4, x+4, y+4), fill=NIGHT)

    img.alpha_composite(scene.portrait(card["look"], card["uid"], card["outfit"], 337), (49, 24))
    pen.rounded_rectangle((99, 375, 337, 436), 28, fill="#4e2030", outline=GOLD, width=4)
    text(218, 405, f"LEVEL  {card['level']}", 33, GOLD, 210, "mm")
    text(436, 64, card["name"], 55, width=574, serif=True)
    text(438, 126, card["location"], 34, GOLD, 568)
    bars = [("HEALTH", card["hp"], "#ed665c"), ("STAMINA", card["stamina"], "#5ed7ae"),
            ("EXPERIENCE", card["xp"], "#f1bd5e")]
    for i, (name, pair, color) in enumerate(bars):
        y = 189 + i*88
        text(438, y, name, 29, IVORY)
        value = f"{pair[0]} / {pair[1]}" if pair else ("At rest" if i == 1 else "Max level")
        text(1013, y, value, 32, color, 300, "rm")
        pen.rounded_rectangle((438, y+25, 1013, y+46), 10, fill="#080e12", outline="#556064", width=2)
        frac = pair[0] / max(1, pair[1]) if pair else int(i == 2)
        if frac:
            pen.rounded_rectangle((441, y+28, 441+max(13, min(569, round(frac*569))), y+43), 7, fill=color)
        if i == 1:
            for cut in range(1, ch.STAMINA_MAX):
                x = 438 + 575*cut // ch.STAMINA_MAX
                pen.line((x, y+26, x, y+45), fill=NIGHT, width=6)
    pen.line((11, 454, 1069, 454), fill=GOLD, width=3)
    for x in (60, 1020):
        ornament(x, 454)
    text(540, 501, card["page"].upper(), 35, GOLD, 520, "mm", True)
    for i, (key, title, value, detail) in enumerate(card["tiles"]):
        x, y = 39+510*(i % 2), 541+155*(i // 2)
        pen.rounded_rectangle((x, y, x+490, y+138), 18, fill="#203438", outline="#756248", width=3)
        pen.ellipse((x+16, y+15, x+124, y+123), fill="#122125", outline="#aa864a", width=3)
        img.alpha_composite(gear_art.icon(*ART[key]).resize((93, 93), Image.LANCZOS), (x+24, y+22))
        text(x+142, y+42, title, 36, IVORY, 179)
        text(x+465, y+43, value, 48, MINT, 144, "rm")
        text(x+143, y+99, detail, 31, GOLD, 322)
    pen.rounded_rectangle((38, 860, 1040, 993), 16, fill="#38242a", outline="#936e45", width=3)
    for i, (key, value) in enumerate(card["footer"]):
        x = 206+i*334
        if i:
            ornament(x-167, 925)
        text(x, 898, key, 32, GOLD, 285, "mm")
        text(x, 952, value, 44, IVORY, 286, "mm", True)
    pen.rounded_rectangle((10, 10, 1069, 1019), 25, outline=GOLD, width=4)
    out = io.BytesIO()
    img.convert("RGB").save(out, "WEBP", quality=90, method=3)
    return out.getvalue()
