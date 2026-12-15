"""État de la partie : où sont les héros, ce qui a déjà été lu, ce qui est débloqué."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

PendingKind = Literal["goto", "confirm", "clarify"]


@dataclass
class Pending:
    """Question posée par Reachy, en attente d'une réponse des joueurs."""

    kind: PendingKind
    question: str
    event: int | None = None  # goto
    section_id: str | None = None  # confirm
    options: list[str] = field(default_factory=list)  # clarify : ids de chapitres


@dataclass
class GameState:
    current: str | None = None  # id du chapitre (lieu) courant
    boss: str | None = None  # id du chapitre de boss en cours de combat
    visited: list[str] = field(default_factory=list)
    read: list[str] = field(default_factory=list)  # ids de sections lues
    unlocked_events: list[int] = field(default_factory=list)
    last_section: str | None = None
    pending: Pending | None = None

    def mark_read(self, section_id: str) -> None:
        if section_id not in self.read:
            self.read.append(section_id)
        self.last_section = section_id

    def visit(self, chapter_id: str) -> bool:
        """Retourne True si c'est la première visite."""
        self.current = chapter_id
        if chapter_id in self.visited:
            return False
        self.visited.append(chapter_id)
        return True

    def unlock(self, events: list[int]) -> None:
        for e in events:
            if e not in self.unlocked_events:
                self.unlocked_events.append(e)

    # ---- persistance ---------------------------------------------------------
    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "GameState":
        p = Path(path)
        if not p.exists():
            return cls()
        raw = json.loads(p.read_text(encoding="utf-8"))
        pending = raw.pop("pending", None)
        st = cls(**raw)
        st.pending = Pending(**pending) if pending else None
        return st
