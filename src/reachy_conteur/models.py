"""Structures de données du livre d'aventure (indépendantes du PDF source)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

LineKind = Literal["narration", "speech", "rule", "goto"]
SectionKind = Literal["cinematic", "special", "event", "action"]
ChapterKind = Literal["location", "boss"]


@dataclass
class Line:
    """Une unité de lecture : un paragraphe de narration, une réplique, une règle..."""

    kind: LineKind
    text: str
    speaker: str | None = None  # pour kind == "speech"
    direction: str | None = None  # didascalie entre parenthèses, ex. "Chantant affreusement faux"
    event: int | None = None  # pour kind == "goto" : numéro d'événement visé


@dataclass
class Section:
    """Un paragraphe du livre : cinématique, scène spéciale, événement ou action libre."""

    id: str
    kind: SectionKind
    title: str
    lines: list[Line] = field(default_factory=list)
    condition: str | None = None
    event_number: int | None = None
    trigger: Literal["encounter", "victory"] | None = None  # scènes spéciales de boss
    target: str | None = None  # ex. "Gonos", "Muoh Phase 2"
    once: bool = False
    page: int = 0

    @property
    def gotos(self) -> list[int]:
        return [ln.event for ln in self.lines if ln.kind == "goto" and ln.event is not None]

    @property
    def speakers(self) -> list[str]:
        seen: list[str] = []
        for ln in self.lines:
            if ln.speaker and ln.speaker not in seen:
                seen.append(ln.speaker)
        return seen


@dataclass
class Chapter:
    """Un lieu (ou une rencontre de boss) du livre."""

    id: str
    title: str
    kind: ChapterKind
    page: int
    sections: list[Section] = field(default_factory=list)
    boss_number: int | None = None
    aliases: list[str] = field(default_factory=list)

    def section(self, section_id: str) -> Section | None:
        return next((s for s in self.sections if s.id == section_id), None)

    @property
    def cinematic(self) -> Section | None:
        return next((s for s in self.sections if s.kind == "cinematic"), None)

    @property
    def actions(self) -> list[Section]:
        return [s for s in self.sections if s.kind == "action"]


@dataclass
class Book:
    chapters: list[Chapter]
    source: str = ""
    sha256: str = ""
    version: int = 1

    # ---- accès -------------------------------------------------------------
    def chapter(self, chapter_id: str) -> Chapter | None:
        return next((c for c in self.chapters if c.id == chapter_id), None)

    def find_section(self, section_id: str) -> tuple[Chapter, Section] | None:
        for ch in self.chapters:
            for s in ch.sections:
                if s.id == section_id:
                    return ch, s
        return None

    def event(self, number: int) -> tuple[Chapter, Section] | None:
        for ch in self.chapters:
            for s in ch.sections:
                if s.kind == "event" and s.event_number == number:
                    return ch, s
        return None

    def boss(self, number: int) -> Chapter | None:
        return next((c for c in self.chapters if c.boss_number == number), None)

    @property
    def speakers(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for ch in self.chapters:
            for s in ch.sections:
                for ln in s.lines:
                    if ln.speaker:
                        counts[ln.speaker] = counts.get(ln.speaker, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    # ---- (dé)sérialisation ---------------------------------------------------
    def to_json(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def from_json(cls, path: str | Path) -> "Book":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        chapters = []
        for c in raw["chapters"]:
            sections = []
            for s in c.pop("sections"):
                lines = [Line(**ln) for ln in s.pop("lines")]
                sections.append(Section(lines=lines, **s))
            chapters.append(Chapter(sections=sections, **c))
        return cls(chapters=chapters, source=raw.get("source", ""), sha256=raw.get("sha256", ""),
                   version=raw.get("version", 1))
