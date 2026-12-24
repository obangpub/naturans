"""Studio sessions: the design, its look, the fabrication choices, and the gallery history,
saved as one JSON file and opened again.

Designs are stored as recipe documents and validated when a session is opened, like any
recipe file, so a session made with a version of the model that grows different crystals is
refused with the reason. Gallery thumbnails are stored as they were shown, so opening a
session grows nothing.
"""

import json
from dataclasses import dataclass, field
from typing import Any

from naturans.recipe import Recipe, recipe_from_dict, recipe_to_dict

SESSION_FORMAT = 1
SESSION_SUFFIX = ".naturans.json"


@dataclass
class GalleryEntry:
    """A crystal in a gallery round: its recipe, with the design's full step budget, its
    thumbnail as a PNG data URI, and the tip radius it reached."""

    name: str
    recipe: Recipe
    thumbnail: str
    reached: int


@dataclass
class GalleryRound:
    """One round of the gallery: the crystals grown, where they came from, and the
    favorites chosen among them."""

    number: int
    source: str
    target: int
    count: int
    entries: list[GalleryEntry] = field(default_factory=list)
    favorites: dict[str, Recipe] = field(default_factory=dict)
    stopped: bool = False

    def summary(self) -> str:
        grown = len(self.entries)
        text = f"Round {self.number} (from {self.source}): "
        text += (
            f"stopped after {grown} of {self.count} crystals"
            if self.stopped
            else (f"{grown} crystals")
        )
        stalled = sum(entry.reached < self.target for entry in self.entries)
        if stalled:
            text += f", {stalled} stalled"
        chosen = len(self.favorites)
        if chosen:
            text += f"; {chosen} favorite{'' if chosen == 1 else 's'}"
        return text


@dataclass
class Session:
    """Everything the studio keeps: design is the recipe being worked on, with its look;
    make holds the choices of the Make tab by name; shown is the number of the gallery
    round on display."""

    design: Recipe
    make: dict[str, Any] = field(default_factory=dict)
    rounds: list[GalleryRound] = field(default_factory=list)
    shown: int | None = None


def session_to_bytes(session: Session) -> bytes:
    document = {
        "naturans_session": SESSION_FORMAT,
        "design": recipe_to_dict(session.design),
        "make": session.make,
        "gallery": {
            "shown": session.shown,
            "rounds": [
                {
                    "number": gallery_round.number,
                    "source": gallery_round.source,
                    "target": gallery_round.target,
                    "count": gallery_round.count,
                    "stopped": gallery_round.stopped,
                    "favorites": list(gallery_round.favorites),
                    "entries": [
                        {
                            "name": entry.name,
                            "recipe": recipe_to_dict(entry.recipe),
                            "thumbnail": entry.thumbnail,
                            "reached": entry.reached,
                        }
                        for entry in gallery_round.entries
                    ],
                }
                for gallery_round in session.rounds
            ],
        },
    }
    return (json.dumps(document, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def is_session(document: Any) -> bool:
    return isinstance(document, dict) and "naturans_session" in document


def session_from_bytes(data: bytes) -> Session:
    """Read a session; raises ValueError, naming the problem, for a file that is not one."""
    document = json.loads(data.decode("utf-8"))
    if not is_session(document):
        raise ValueError("this file is not a naturans studio session")
    if document["naturans_session"] != SESSION_FORMAT:
        raise ValueError(
            f"the session has format {document['naturans_session']}, and this naturans reads "
            f"format {SESSION_FORMAT}"
        )
    rounds = []
    for stored in document["gallery"]["rounds"]:
        entries = [
            GalleryEntry(
                entry["name"],
                recipe_from_dict(entry["recipe"]),
                entry["thumbnail"],
                int(entry["reached"]),
            )
            for entry in stored["entries"]
        ]
        by_name = {entry.name: entry.recipe for entry in entries}
        rounds.append(
            GalleryRound(
                number=int(stored["number"]),
                source=stored["source"],
                target=int(stored["target"]),
                count=int(stored["count"]),
                entries=entries,
                favorites={name: by_name[name] for name in stored["favorites"]},
                stopped=bool(stored["stopped"]),
            )
        )
    return Session(
        design=recipe_from_dict(document["design"]),
        make=dict(document.get("make", {})),
        rounds=rounds,
        shown=document["gallery"]["shown"],
    )
