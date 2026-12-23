#!/usr/bin/env python3
"""Turns an Army Forge share link into an army the full-game programs can play.

A share link ("Share as link" in Army Forge) names a saved list. Army Forge serves that
list with every unit's final equipment and points, which is what is read here: nothing is
worked out again from the army book.

    python scripts/army_forge_list.py <link> [<link> ...] [-o lists.txt]
    python scripts/army_forge_list.py <link a> <link b> --game <folder>

Without --game the lists are written as text, in the format scripts/army_games.py reads.
With --game the two lists become units.txt and armies.txt for army_referee.

Only the standard library is used.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from build_armies import ONE_MODEL

API = "https://army-forge.onepagerules.com/api"
USER_AGENT = "science-battle-simulator-importer/1.0"
GRIMDARK_FUTURE = "gf"
# What the full game cannot play yet: such a unit stops the list.
REFUSED = ("Aircraft", "Spawn", "Split")
# Rules that count model by model when only some models carry them (as src/pipeline/legal_loadouts.cpp).
PER_MODEL = {"Impact", "Heavy Impact", "Vengeance", "Melee Slayer", "Fortified", "Precision Spotter", "Piercing Spotter"} | set(ONE_MODEL)


class ListError(Exception):
    """A list that cannot be read or played, with a message for the person."""


def list_id(link):
    """The list's id from a share link, or the text itself when it already is an id."""
    link = link.strip()
    found = re.search(r"[?&]id=([^&#\s]+)", link)
    if found:
        return found[1]
    if re.fullmatch(r"[A-Za-z0-9_-]{6,}", link):
        return link
    raise ListError('This is not an Army Forge share link. In Army Forge open the list, choose "Share as link" '
                    "and paste the whole link, which has id=... in it.")


def get_json(url, opener=urllib.request.urlopen):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with opener(request, timeout=40) as answer:
        return json.loads(answer.read().decode("utf-8"))


def fetch_list(link, opener=urllib.request.urlopen):
    """The saved list behind a share link, as Army Forge serves it."""
    ident = list_id(link)
    try:
        data = get_json(f"{API}/tts?id={ident}", opener)
    except urllib.error.HTTPError as e:
        raise ListError(f"Army Forge has no list for this link (it answered {e.code}). "
                        "Share the list again and paste the new link.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ListError(f"Army Forge could not be reached: {getattr(e, 'reason', e)}") from e
    except ValueError as e:
        raise ListError("Army Forge sent something that is not a list.") from e
    if not isinstance(data, dict) or not isinstance(data.get("units"), list):
        raise ListError("Army Forge sent something that is not a list.")
    return data


def book_names(data, known=None, opener=urllib.request.urlopen):
    """{army book id: name} for the books a list uses. A book that cannot be read is left out."""
    names = dict(known or {})
    for unit in data["units"]:
        book = unit.get("armyId")
        if book and book not in names:
            try:
                names[book] = str(get_json(f"{API}/army-books/{book}?gameSystem=2", opener)["name"])
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
                pass
    return names


def rule_label(rule):
    rating = rule.get("rating")
    return rule["name"] if rating in (None, "") else f"{rule['name']}({rating})"


def weapon_text(weapon):
    reach = int(weapon.get("range") or 0)
    rules = [f"A{int(weapon.get('attacks') or 0)}"] + [rule_label(r) for r in weapon.get("specialRules") or []]
    return (f'{reach}" ' if reach else "") + f"{weapon['name'].lower()} ({', '.join(rules)})"


def option_cost(chosen, unit_id):
    option = chosen.get("option") or {}
    for cost in option.get("costs") or []:
        if cost.get("unitId") == unit_id:
            return int(cost.get("cost") or 0)
    return int(option.get("cost") or 0)


def convert_unit(halves):
    """One unit of the list as a head line and a weapons line. `halves` are the Army Forge units
    it is made of: one, or the two squads of a combined unit."""
    first = halves[0]
    size = sum(int(h.get("size") or 1) for h in halves)
    points = sum(int(h.get("cost") or 0) + sum(option_cost(c, h.get("id")) for c in h.get("selectedUpgrades") or [])
                 for h in halves)
    weapons, plain, ratings, tougher, some = {}, [], {}, {}, {}

    def add_rule(rule, holders):
        whole = holders >= size
        label, name = rule_label(rule), rule["name"]
        rating = str(rule.get("rating") if rule.get("rating") is not None else "").lstrip("+ ")
        if not whole and (name == "Defense" or name in PER_MODEL):
            some[label] = some.get(label, 0) + holders
        elif not rating.isdigit() or name == "Defense":
            if name != "Tough" and label not in plain:
                plain.append(label)
        elif not whole and name == "Tough":
            tougher[int(rating)] = tougher.get(int(rating), 0) + holders
        else:
            ratings[name] = ratings.get(name, 0) + int(rating) * (holders if size == 1 else 1)

    def add_gear(gear, holders):
        kind = gear.get("type")
        if kind == "ArmyBookWeapon":
            text = weapon_text(gear)
            weapons[text] = weapons.get(text, 0) + holders
        elif kind == "ArmyBookItem":
            for part in gear.get("content") or []:
                add_gear(part, holders * int(part.get("count") or 1) if part.get("type") == "ArmyBookWeapon" else holders)
        elif kind in ("ArmyBookRule", "ArmyBookDefense"):
            add_rule(gear, holders)
        else:
            raise ListError(f"{first['name']}: equipment of a kind this tool does not know ({kind}).")

    for rule in first.get("rules") or []:
        add_rule(rule, size)
    for half in halves:
        for gear in half.get("loadout") or []:
            add_gear(gear, int(gear.get("count") or 1))
    if not weapons:
        raise ListError(f"{first['name']} has no weapons in this list.")

    tough = ratings.get("Tough", 0)
    rules = plain + [f"{name}({value})" for name, value in sorted(ratings.items())]
    rules += [f"{models}x Tough({tough + value})" for value, models in sorted(tougher.items())]
    rules += [f"{models}x {label}" for label, models in sorted(some.items())]
    name = re.sub(r"[|\[\]\x1f\n]", " ", first["name"]).strip()
    head = f"{name} [{size}] Q{int(first['quality'])}+ D{int(first['defense'])}+ | {points}pts | {', '.join(rules)}"
    line = ", ".join((f"{count}x " if count > 1 else "") + text for text, count in weapons.items())
    refused = sorted({r.split("(")[0] for r in plain + list(ratings)} & set(REFUSED))
    return dict(head=head, weapons=line, points=points, name=name, size=size, book=first.get("armyId"), refused=refused,
                hero=any(r.get("name") == "Hero" for r in first.get("rules") or []))


def convert(data, names=None):
    """A fetched list as dict(name, faction, points, units, notes). Each unit has head, weapons,
    joined (a Hero that goes with the unit before it), points and faction."""
    system = data.get("gameSystem")
    if system != GRIMDARK_FUTURE:
        raise ListError(f"This list is for another game ({system}). Only Grimdark Future lists can be played.")
    names = names or {}
    by_id = {u.get("selectionId"): u for u in data["units"]}
    halves, heroes, order = {}, {}, []
    for u in data["units"]:
        host = by_id.get(u.get("joinToUnit")) if u.get("joinToUnit") else None
        if host is not None and u.get("combined") and host.get("combined") and host.get("id") == u.get("id"):
            halves.setdefault(host["selectionId"], [host]).append(u)       # the second squad of a combined unit
        elif host is not None:
            heroes.setdefault(host["selectionId"], []).append(u)
        else:
            order.append(u)
            halves.setdefault(u["selectionId"], [u])
    for u in data["units"]:                         # a Hero joined to the second squad goes with the whole unit
        for first, group in halves.items():
            if u in group[1:] and u["selectionId"] in heroes:
                heroes.setdefault(first, []).extend(heroes.pop(u["selectionId"]))

    units, refused = [], []
    for u in order:
        made = [convert_unit(halves[u["selectionId"]]) | dict(joined=False)]
        made += [convert_unit([h]) | dict(joined=True) for h in heroes.get(u["selectionId"], [])]
        for m in made:
            m["faction"] = names.get(m["book"], "")
            refused += [f"{m['name']} ({', '.join(m['refused'])})"] if m["refused"] else []
        units += made
    if not units:
        raise ListError("This list has no units.")
    if refused:
        raise ListError("These units cannot be played yet: " + "; ".join(refused) + ". Take them out of the list and share it again.")

    factions = [f for f in dict.fromkeys(u["faction"] for u in units) if f]
    for u in units:
        u["faction"] = u["faction"] or (factions[0] if factions else str(data.get("name") or "Army"))
    points = sum(u["points"] for u in units)
    notes = []
    stated = data.get("listPoints")
    if isinstance(stated, (int, float)) and int(stated) != points:
        notes.append(f"Army Forge counts {int(stated)} points for this list and its units add up to {points}. "
                     "Campaign upgrades are not played.")
    if len(factions) > 1:
        notes.append("The list mixes army books: " + ", ".join(factions) + ".")
    title = re.sub(r"[=\n\x1f]", " ", str(data.get("name") or "Army")).strip() or "Army"
    return dict(name=title, faction=u["faction"] if not factions else factions[0], points=points, units=units, notes=notes)


def as_text(army):
    """The list in the text format of scripts/army_games.py."""
    lines = [f"== {army['faction']}, {army['name']}"]
    for u in army["units"]:
        lines += [("+ " if u["joined"] else "") + u["head"], u["weapons"]]
    return "\n".join(lines) + "\n"


def write_game(armies, folder):
    """units.txt and armies.txt for army_referee, from two converted lists. Returns their paths."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    known, loadouts, rows = {}, [], []
    for army in armies:
        words, host = [], -1
        for u in army["units"]:
            text = f"{u.get('faction') or army['faction']}\x1f{u['head']}\n{u['weapons']}\n"
            if text not in known:
                known[text] = len(loadouts)
                loadouts.append(text)
            if not u["joined"]:
                host = len(words)
            words.append(f"{known[text]}>{host}" if u["joined"] else str(known[text]))
        rows.append(" ".join(words))
    units, lists = folder / "units.txt", folder / "armies.txt"
    units.write_text("\n".join(loadouts), encoding="utf-8")
    lists.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return units, lists


def read(link, known_books=None, opener=urllib.request.urlopen):
    """Fetches and converts one share link."""
    data = fetch_list(link, opener)
    return convert(data, book_names(data, known_books, opener))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("links", nargs="+", help="Army Forge share links")
    parser.add_argument("-o", "--output", help="write the lists as text to this file (default: print them)")
    parser.add_argument("--game", help="write units.txt and armies.txt for army_referee into this folder (needs two links)")
    args = parser.parse_args(argv)
    try:
        armies = [read(link) for link in args.links]
        if args.game:
            if len(armies) != 2:
                raise ListError("A game needs two lists.")
            write_game(armies, args.game)
    except ListError as e:
        print(e, file=sys.stderr)
        return 1
    text = "\n".join(as_text(a) for a in armies)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    elif not args.game:
        print(text)
    for a in armies:
        for note in a["notes"]:
            print(f"{a['name']}: {note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
