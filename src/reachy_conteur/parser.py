"""Transforme le PDF du livre d'aventure en structure `Book`.

Le parseur s'appuie sur la mise en forme du PDF (polices, tailles, couleurs, positions)
plutôt que sur le texte brut, ce qui permet de distinguer :

* le titre d'un lieu (grand titre, page qui porte aussi un titre japonais) ;
* les titres de paragraphes « - CINÉMATIQUE - », « - PARLER AVEC LES HABITANTS - »,
  « EVENEMENT 3 »… ;
* les conditions de lecture (petits titres jaunes au-dessus d'un paragraphe) ;
* les noms des personnages et leurs répliques ;
* la narration (italique, centrée) et les règles de jeu (gras / jaune).

Aucun texte du livre n'est embarqué dans ce dépôt : il est extrait à la volée depuis
le PDF que vous possédez.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from .models import Book, Chapter, Line, Section
from .textutil import clean_spaces, norm, pretty_title, slugify, title_case_name

YELLOW = 0xFFED00
HEADING_FONT = "AgencyFB"
JAPANESE_FONT = "Koz"  # KozGoPr6N : titres japonais présents sur chaque page de lieu

RULE_PREFIX = re.compile(
    r"^(•|combattez|reportez-vous|si vous parvenez|si le groupe|pour jouer|vous recevez|lancez|payez|"
    r"placez|choisissez|recuperez|additionnez|depensez|sans toucher|une fois|apres avoir|"
    r"dans votre carnet|notez|chaque heros|etape|attention)",
)
GOTO_RE = re.compile(r"[ÉE]V[ÉE]NEMENT\s*(\d+)", re.IGNORECASE)
EVENT_TITLE_RE = re.compile(r"^[ÉE]V[ÉE]NEMENT\s*(\d+)$", re.IGNORECASE)
SECTION_TITLE_RE = re.compile(r"^-\s*(.+?)\s*-$")
BOSS_RE = re.compile(r"BOSS\s*\(\s*RENCONTRE\s*0*(\d+)\s*\)", re.IGNORECASE)
VICTORY_RE = re.compile(r"vainquez\s+(.+)$", re.IGNORECASE)
PAREN_RE = re.compile(r"^\(([^)]{1,60})\)\s*:?\s*")

SPEECH_TAIL_RE = re.compile(r"^(.*»)\s+([A-ZÀ-Ý][^«»]*)$")  # narration collée après une réplique fermée

LINE_GAP = 17.5  # écart vertical max entre deux lignes d'un même paragraphe (pt)


@dataclass
class Span:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    font: str
    color: int


@dataclass
class Row:
    page: int
    y: float
    spans: list[Span] = field(default_factory=list)

    @property
    def text(self) -> str:
        return clean_spaces(" ".join(s.text for s in self.spans))

    @property
    def x0(self) -> float:
        return min(s.x0 for s in self.spans)

    @property
    def size(self) -> float:
        return max(s.size for s in self.spans)

    def _ratio(self, pred) -> float:
        total = sum(len(s.text.strip()) for s in self.spans) or 1
        return sum(len(s.text.strip()) for s in self.spans if pred(s)) / total

    @property
    def is_heading_font(self) -> bool:
        return self._ratio(lambda s: HEADING_FONT in s.font) > 0.5

    @property
    def yellow(self) -> float:
        return self._ratio(lambda s: s.color == YELLOW)

    @property
    def bold(self) -> float:
        return self._ratio(lambda s: "Bold" in s.font)


# --------------------------------------------------------------------------------------
# 1. Extraction des lignes
# --------------------------------------------------------------------------------------

def _extract_rows(pdf_path: Path) -> list[Row]:
    import pymupdf  # import tardif : seule la commande `parse` en a besoin

    rows: list[Row] = []
    with pymupdf.open(pdf_path) as doc:
        for pno, page in enumerate(doc, start=1):
            spans: dict[tuple, Span] = {}
            has_japanese = False
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for s in line["spans"]:
                        text = s["text"]
                        if not text.strip():
                            continue
                        if JAPANESE_FONT in s["font"]:
                            has_japanese = True
                            continue
                        x0, y0, x1, y1 = s["bbox"]
                        key = (round(x0), round(y0), text.strip())
                        sp = Span(text, x0, y0, x1, y1, s["size"], s["font"], s["color"])
                        # Les titres ont une « ombre » noire superposée : on garde la version colorée.
                        if key in spans and sp.color == 0:
                            continue
                        spans[key] = sp
            kept = [sp for sp in spans.values() if not _is_noise(sp, page.rect.height)]
            # On regroupe par centre vertical : les tirets « - » d'un titre sont plus grands
            # que le texte qu'ils encadrent et n'ont donc pas le même y0.
            kept.sort(key=lambda s: ((s.y0 + s.y1) / 2, s.x0))
            page_rows: list[Row] = []
            for sp in kept:
                yc = (sp.y0 + sp.y1) / 2
                if page_rows and abs(page_rows[-1].y - yc) < max(3.5, 0.25 * sp.size):
                    page_rows[-1].spans.append(sp)
                else:
                    page_rows.append(Row(page=pno, y=yc, spans=[sp]))
            for r in page_rows:
                r.spans.sort(key=lambda s: s.x0)
                r.has_japanese = has_japanese  # type: ignore[attr-defined]
            rows.extend(page_rows)
    return rows


def _is_noise(sp: Span, page_h: float) -> bool:
    t = sp.text.strip()
    if t.upper() == "RETOUR AU SOMMAIRE":
        return True
    if t.isdigit() and (sp.y0 > page_h - 70 or (HEADING_FONT in sp.font and sp.size > 20)):
        return True  # numéros de page, numéros décoratifs autour des titres
    if t == "?" and HEADING_FONT not in sp.font:
        return True
    return False


# --------------------------------------------------------------------------------------
# 2. Classification + assemblage
# --------------------------------------------------------------------------------------

def _unclosed(text: str) -> bool:
    return text.count("«") > text.count("»")


class _Builder:
    def __init__(self) -> None:
        self.chapters: list[Chapter] = []
        self.chapter: Chapter | None = None
        self.section: Section | None = None
        self.pending_condition: list[str] = []
        # bloc de texte en cours
        self.block_kind: str | None = None
        self.block_rows: list[Row] = []
        self.speaker: str | None = None
        self.speech_anchor: float | None = None
        self.awaiting_speech = False
        self.speaker_row: Row | None = None
        self.stopped = False

    # -- helpers ------------------------------------------------------------------
    def _ensure_section(self, row: Row) -> Section | None:
        if self.chapter is None:
            return None
        if self.section is None:  # texte avant tout titre de paragraphe : rare
            self.section = Section(id=f"{self.chapter.id}/intro", kind="action", title="Introduction", page=row.page)
            self.chapter.sections.append(self.section)
        return self.section

    def flush(self) -> None:
        if not self.block_rows or self.block_kind is None:
            self.block_rows, self.block_kind = [], None
            return
        sec = self._ensure_section(self.block_rows[0])
        text = clean_spaces(" ".join(r.text for r in self.block_rows))
        text = re.sub(r"(\w)- (?=[a-zà-ÿ])", r"\1-", text)  # mot composé coupé en fin de ligne
        if sec is not None and sec.lines and norm(sec.lines[-1].text)[:30] == norm(text)[:30]:
            text = ""  # paragraphe répété d'une page à l'autre
        if sec is not None and text:
            if self.block_kind == "speech":
                direction = None
                m = PAREN_RE.match(text)
                if m:
                    direction, text = m.group(1).strip(), text[m.end():]
                tail = SPEECH_TAIL_RE.match(text)
                if tail:
                    text = tail.group(1)
                sec.lines.append(Line("speech", text, speaker=self.speaker, direction=direction))
                if tail:
                    sec.lines.append(Line("narration", tail.group(2)))
            else:
                gotos = GOTO_RE.findall(text) if "«" in text or "EVENEMENT" in text.upper() else []
                if gotos and self.block_kind != "speech":
                    sec.lines.append(Line("goto", text, event=int(gotos[-1])))
                else:
                    prev = sec.lines[-1] if sec.lines else None
                    if prev is not None and prev.kind == "speech" and _unclosed(prev.text) and \
                            text.endswith("»") and text.count("»") > text.count("«"):
                        # le personnage lit un texte à voix haute : la citation continue
                        sec.lines.append(Line("speech", text, speaker=prev.speaker))
                    else:
                        sec.lines.append(Line(self.block_kind, text))  # type: ignore[arg-type]
        self.block_rows, self.block_kind = [], None

    def end_speech(self) -> None:
        if self.block_kind == "speech":
            self.flush()
        self.speaker, self.speech_anchor, self.awaiting_speech = None, None, False

    def _close_block(self) -> None:
        self.end_speech()
        self.flush()

    def _close_to_previous(self, row: Row, gap: float = LINE_GAP) -> bool:
        if not self.block_rows:
            return False
        prev = self.block_rows[-1]
        if prev.page == row.page:
            return 0 <= row.y - prev.y <= gap
        # continuation en haut de la page suivante
        return row.page == prev.page + 1 and row.y < 130

    # -- dispatch -----------------------------------------------------------------
    def feed(self, row: Row) -> None:
        if self.stopped:
            return
        text = row.text
        if not text:
            return
        if row.is_heading_font:
            self._heading(row, text)
        else:
            self._body(row, text)

    def _heading(self, row: Row, text: str) -> None:
        upper = text.upper()
        if upper in {"ICÔNES", "ICONES"}:
            self._close_block()
            self.stopped = True
            return
        if row.size >= 30 and getattr(row, "has_japanese", False):
            self._close_block()
            self._new_chapter(row, text)
            return
        if self.chapter is None:
            return  # pages d'introduction / règles : ignorées
        m_event = EVENT_TITLE_RE.match(text.strip())
        m_sec = SECTION_TITLE_RE.match(text.strip())
        if m_event or m_sec:
            self._close_block()
            self._new_section(row, m_event, m_sec)
            return
        if row.yellow > 0.5:  # condition de lecture
            self._close_block()
            self.pending_condition.append(text)
            return
        if 14.5 <= row.size <= 16.0 and not re.search(r"[a-zà-ÿ]", text) and not upper.startswith(("ÉTAPE", "ETAPE")):
            self._close_block()
            self.speaker = text.strip()
            self.speaker_row = row
            self.awaiting_speech = True
            return
        # sous-titre de mini-jeu (« ÉTAPE 1 … », « CONCOURS DE PÊCHE »…)
        self._close_block()
        self.block_kind, self.block_rows = "rule", [row]
        self.flush()

    def _body(self, row: Row, text: str) -> None:
        if self.chapter is None:
            return
        if self.speaker is not None:
            if self.awaiting_speech:
                ref = self.speaker_row
                near = ref is not None and (
                    (ref.page == row.page and 0 <= row.y - ref.y <= 45)
                    or (row.page == ref.page + 1 and row.y < 130)
                )
                if near:
                    self.flush()
                    self.block_kind, self.block_rows = "speech", [row]
                    self.speech_anchor, self.awaiting_speech = row.x0, False
                    return
                self.end_speech()
            elif self.block_kind == "speech" and self._close_to_previous(row) and \
                    self.speech_anchor is not None and abs(row.x0 - self.speech_anchor) < 8:
                self.block_rows.append(row)
                return
            else:
                self.end_speech()

        kind = self._classify(row, text)
        close = self._close_to_previous(row) and not text.lstrip().startswith("•")
        # Une ligne qui ne termine pas sa phrase se poursuit sur la suivante, même si la
        # mise en forme change (mot en gras, en jaune…).
        unfinished = bool(self.block_rows) and not re.search(r"[.!?:…»)]\s*$", self.block_rows[-1].text)
        if close and (self.block_kind == kind or (unfinished and self.block_kind in {"rule", "narration"})):
            self.block_rows.append(row)
        else:
            self.flush()
            self.block_kind, self.block_rows = kind, [row]

    @staticmethod
    def _classify(row: Row, text: str) -> str:
        n = norm(text)
        if row.bold > 0.5 or row.yellow > 0.5 or row.size >= 13.5 or RULE_PREFIX.match(n) or \
                text.lstrip().startswith("•"):
            return "rule"
        return "narration"

    # -- structure ----------------------------------------------------------------
    def _new_chapter(self, row: Row, text: str) -> None:
        m = BOSS_RE.search(text)
        if m:
            num = int(m.group(1))
            ch = Chapter(id=f"boss-{num:02d}", title=f"Boss (rencontre {num})", kind="boss", page=row.page,
                         boss_number=num, aliases=[f"rencontre {num}", f"boss {num}"])
        else:
            title = title_case_name(text)
            ch = Chapter(id=slugify(text), title=title, kind="location", page=row.page)
        self.chapters.append(ch)
        self.chapter, self.section, self.pending_condition = ch, None, []

    def _new_section(self, row: Row, m_event, m_sec) -> None:
        assert self.chapter is not None
        condition = clean_spaces(" ".join(self.pending_condition)) or None
        self.pending_condition = []
        if m_event:
            n = int(m_event.group(1))
            sec = Section(id=f"evenement-{n}", kind="event", title=f"Événement {n}", event_number=n,
                          condition=condition, page=row.page)
        else:
            raw = m_sec.group(1)
            nraw = norm(raw)
            if nraw.startswith("cinematique"):
                kind = "cinematic"
            elif nraw.startswith("scene speciale"):
                kind = "special"
            else:
                kind = "action"
            title = pretty_title(raw)
            base = f"{self.chapter.id}/{slugify(raw)}"
            sid, i = base, 2
            while any(s.id == sid for s in self.chapter.sections):
                sid, i = f"{base}-{i}", i + 1
            sec = Section(id=sid, kind=kind, title=title, condition=condition, page=row.page)  # type: ignore[arg-type]
        if condition:
            ncond = norm(condition)
            sec.once = "une seule fois" in ncond
            if sec.kind == "special":
                if ncond.startswith("avant le combat"):
                    sec.trigger = "encounter"
                mv = VICTORY_RE.search(condition)
                if mv:
                    sec.trigger = "victory"
                    sec.target = clean_spaces(mv.group(1).strip(" .«»\"'"))
        self.chapter.sections.append(sec)
        self.section = sec

    def finish(self) -> list[Chapter]:
        self.end_speech()
        self.flush()
        for ch in self.chapters:
            if ch.kind == "boss":
                targets = [s.target for s in ch.sections if s.target]
                names = sorted({t.split(" Phase")[0].split(" phase")[0] for t in targets})
                if names:
                    ch.title = f"Boss {ch.boss_number} : {names[0]}" if len(names) == 1 else \
                        f"Boss {ch.boss_number} : {', '.join(names)}"
                ch.aliases += [n.lower() for n in names]
        return self.chapters


def parse_pdf(pdf_path: str | Path) -> Book:
    pdf_path = Path(pdf_path)
    builder = _Builder()
    for row in _extract_rows(pdf_path):
        builder.feed(row)
    chapters = builder.finish()
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    book = Book(chapters=chapters, source=pdf_path.name, sha256=digest)
    apply_supplements(book)
    return book


def apply_supplements(book: Book) -> None:
    """Ajoute les informations que le livre ne donne qu'en image (voir `supplements.yaml`)."""
    raw = resources.files("reachy_conteur").joinpath("supplements.yaml").read_text(encoding="utf-8")
    for section_id, extra in (yaml.safe_load(raw) or {}).items():
        found = book.find_section(section_id)
        if not found:
            continue
        lines = found[1].lines
        for start, label in (extra.get("prefix") or {}).items():
            for ln in lines:
                if norm(ln.text).startswith(norm(start)):
                    ln.text, ln.kind = f"{label} : {ln.text[0].lower()}{ln.text[1:]}", "rule"
        lines += [Line(**ln) for ln in extra.get("append") or []]


def summarize(book: Book) -> str:
    """Résumé lisible du livre parsé (structure seulement, pas de texte)."""
    out = [f"Livre : {book.source}  ({len(book.chapters)} chapitres)"]
    for ch in book.chapters:
        out.append(f"\n[{ch.kind}] {ch.title}  (id={ch.id}, p.{ch.page})")
        for s in ch.sections:
            n_speech = sum(1 for ln in s.lines if ln.kind == "speech")
            extra = []
            if s.condition:
                extra.append(f"condition: {s.condition[:60]}")
            if s.trigger:
                extra.append(f"trigger={s.trigger}" + (f" ({s.target})" if s.target else ""))
            if s.gotos:
                extra.append(f"→ événements {s.gotos}")
            out.append(f"   - {s.kind:9s} {s.title:32s} {len(s.lines):3d} lignes, {n_speech:2d} répliques"
                       + (("  | " + " | ".join(extra)) if extra else ""))
    out.append("\nPersonnages : " + ", ".join(f"{k} ({v})" for k, v in book.speakers.items()))
    return "\n".join(out)
