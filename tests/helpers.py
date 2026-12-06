"""Synthetic test data: MTGO log files, log lines and a tiny card database.

Nothing here comes from real games, so tests can run anywhere (no MTGO needed).
"""
from __future__ import annotations

import datetime as dt
import struct
from pathlib import Path

from mtgo_replay.carddb import CardDB
from mtgo_replay.events import parse_events
from mtgo_replay.gamelog import Record

T0 = dt.datetime(2026, 1, 1, 12, 0, 0)

CARDS = {
    "Island": {"types": ["Land", "Basic"]},
    "Swamp": {"types": ["Land", "Basic"]},
    "Watery Grave": {"types": ["Land"], "text": "({T}: Add {U} or {B}.)\nAs this land enters, you may pay 2 life. "
                                                "If you don't, it enters tapped."},
    "Meticulous Archive": {"types": ["Land"], "text": "({T}: Add {W} or {U}.)\nThis land enters tapped.\n"
                                                      "When this land enters, surveil 1."},
    "Polluted Delta": {"types": ["Land"], "text": "{T}, Pay 1 life, Sacrifice this land: Search your library for an "
                                                  "Island or Swamp card, put it onto the battlefield, then shuffle."},
    "Psychic Frog": {"types": ["Creature"], "power": "1", "toughness": "2", "mv": 2, "cost": "UB"},
    "Monk Token": {"types": ["Creature", "Token"], "power": "1", "toughness": "1"},
    "Grizzly Bears": {"types": ["Creature"], "power": "2", "toughness": "2", "mv": 2, "cost": "1G",
                      "keywords": []},
    "Avenging Hunter": {"types": ["Creature"], "power": "5", "toughness": "4", "mv": 5, "cost": "4G",
                        "text": "Trample\nWhen this creature enters, you take the initiative.", "keywords": ["TRAMPLE"]},
    "Tolarian Terror": {"types": ["Creature"], "power": "5", "toughness": "5", "mv": 7, "cost": "6U",
                        "text": "Ward {2}", "keywords": []},
    "Lead the Stampede": {"types": ["Sorcery"], "mv": 3, "cost": "2G", "text": "Look at the top five cards of your library."},
    "Temur Battle Rage": {"types": ["Instant"], "mv": 2, "cost": "1R",
                          "text": "Target creature gains double strike until end of turn.\nFerocious \u2014 That "
                                  "creature also gains trample until end of turn if you control a creature with "
                                  "power 4 or greater."},
    "Fatal Push": {"types": ["Instant"], "mv": 1, "cost": "B",
                   "text": "Destroy target creature if it has mana value 2 or less."},
    "Thoughtseize": {"types": ["Sorcery"], "mv": 1, "cost": "B",
                     "text": "Target player reveals their hand. You choose a nonland card from it. That player "
                             "discards that card. You lose 2 life."},
    "Teferi, Time Raveler": {"types": ["Planeswalker", "Legendary"], "loyalty": "4", "mv": 3, "cost": "1WU",
                             "text": "+1: Until your next turn, you may cast sorcery spells as though they had flash.\n"
                                     "-3: Return up to one target artifact, creature, or enchantment to its owner's "
                                     "hand. Draw a card."},
    "Cori-Steel Cutter": {"types": ["Artifact"], "mv": 2, "cost": "1R",
                          "text": "Equipped creature gets +1/+1 and has trample and haste.\nFlurry — Whenever you "
                                  "cast your second spell each turn, create a 1/1 white Monk creature token with "
                                  "prowess. You may attach this Equipment to it.\nEquip {1R}"},
}


def card_db() -> CardDB:
    cards = {}
    for name, d in CARDS.items():
        cards[name] = {"types": d["types"], "power": d.get("power"), "toughness": d.get("toughness"),
                       "loyalty": d.get("loyalty"), "mv": d.get("mv", 0), "text": d.get("text", ""),
                       "keywords": d.get("keywords", []), "cost": d.get("cost", "")}
    return CardDB({"cat": {}, "tex": {}, "cards": cards})


def ref(name: str, iid: int, texture: int = 1000) -> str:
    """A card reference as MTGO writes it in the game log."""
    return f"@[{name}@:{texture},{iid}:@]"


def records(lines: list[str]) -> list[Record]:
    return [Record(T0 + dt.timedelta(seconds=i), f"@P{line}" if not line.startswith("@P") else line)
            for i, line in enumerate(lines)]


def events(lines: list[str], players=("Alice", "Bob")):
    return parse_events(records(lines), list(players))


# ------------------------------------------------------------ .dat writer
def _string(s: str) -> bytes:
    data = s.encode("utf-8")
    n, out = len(data), bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes(out) + data


def write_dat(path: Path, match_id: str, lines: list[str]) -> Path:
    """Write a Match_GameLog-style binary file (see gamelog.py for the layout)."""
    buf = bytearray(struct.pack("<h", 1) + _string(match_id) + struct.pack("<h", 4) + _string(match_id))
    for i, line in enumerate(lines):
        ticks = int((T0 + dt.timedelta(seconds=i) - dt.datetime(1, 1, 1)).total_seconds() * 10_000_000)
        buf += struct.pack("<q", ticks) + _string("") + _string(line)
    path.write_bytes(bytes(buf))
    return path


# ------------------------------------------------------------ fake MTGO install in a Wine prefix
def card_cache(data_dir: Path) -> Path:
    """data/cards.json built from CARDS, so no MTGO CardDataSource folder is needed."""
    import json
    from mtgo_replay.carddb import CACHE_VERSION
    db = card_db()
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "cards.json"
    path.write_text(json.dumps({"version": CACHE_VERSION, "stamp": None, "cat": {}, "tex": {},
                                "cards": db._cards}), encoding="utf-8")
    return path


def fake_prefix(base: Path, user: str = "someone", install: str = "a1b2") -> Path:
    """A Wine prefix laid out like MTGO-Mac's (hashed ClickOnce folders). Returns its Apps/2.0 folder."""
    apps = base / "drive_c" / "users" / user / "AppData" / "Local" / "Apps" / "2.0"
    (apps / "Data" / install / "c3d4" / f"mtgo..tion_{install}" / "Data" / "AppFiles" / "e5f6").mkdir(parents=True)
    (apps / install / "c3d4" / f"mtgo..tion_{install}" / "Logs").mkdir(parents=True)
    return apps


def match_dir_in(apps: Path, install: str = "a1b2") -> Path:
    return apps / "Data" / install / "c3d4" / f"mtgo..tion_{install}" / "Data" / "AppFiles" / "e5f6"


def mtgo_log_in(apps: Path, install: str = "a1b2") -> Path:
    return apps / install / "c3d4" / f"mtgo..tion_{install}" / "Logs" / "mtgo.log"


MATCH_START = [
    "@P@PAlice joined the game.", "@P@PBob joined the game.",
    "@PAlice chooses to play first.",
    "@PAlice begins the game with seven cards in hand.", "@PBob begins the game with seven cards in hand.",
    "@PTurn 1: Alice", "@PAlice plays " + ref("Island", 100) + ".",
    "@PBob has conceded from the game.", "@PAlice wins the game.",
    "@P@PAlice joined the game.", "@P@PBob joined the game.",
    "@PBob chooses to play first.",
    "@PBob begins the game with seven cards in hand.", "@PAlice begins the game with seven cards in hand.",
    "@PTurn 1: Bob",
]
MATCH_END = ["@PAlice wins the game.", "@PAlice wins the match 2-0"]


def mtgo_log_text(session: str = "11111111-2222-3333-4444-555555555555", match_id: str = "abcdef01-0000-0000-0000-000000000001") -> str:
    """A few mtgo.log lines in the shapes clientlog.py keeps (session, game→match, one snapshot)."""
    snap = '{"Players":[{"Name":"Alice","Life":20,"HandCount":7}],"Cards":[]}'
    return "\n".join([
        f"12:00:00 [INF] (Initialization|SessionStarted) ID: {session}",
        "12:00:01 [INF] noise that is not kept",
        f"12:00:02 [INF] Game State Changed for {match_id}:9001",
        f"12:00:03 [INF] (Twitch Info|Game Play Status Update for Game ID: 9001, Turn 1) {snap}",
    ]) + "\n"
