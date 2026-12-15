"""Mise en scène : transforme les lignes du livre en « répliques » à jouer
(qui parle, quoi dire exactement, où regarder, quel geste faire)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import Line
from .textutil import norm

NARRATOR = "NARRATEUR"
HOST = "MENEUR"  # la voix « méta » de Reachy : règles, questions, annonces


@dataclass
class Cue:
    role: str  # nom du personnage (clé de `characters`) ou NARRATEUR / MENEUR
    text: str  # texte à prononcer
    display: str  # texte à afficher
    style: str | None = None  # indication de jeu (backend openai)
    gestures: list[str] = field(default_factory=list)
    pause_after: float = 0.25
    is_hero: bool = False


# mots-clés (forme normalisée) -> geste
GESTURE_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(rit|rire|ahah|mouahah|ricane|amuse)"), "laugh"),
    (re.compile(r"\b(trembl|frisson|sanglot|larmes)"), "tremble"),
    (re.compile(r"\b(hurl|explos|onde de choc|deflagration|fracas|eclate|rugiss|projet|percute)"), "recoil"),
    (re.compile(r"\b(silence|se fige|fige|immobile)\b"), "freeze"),
    (re.compile(r"\b(soupir|las|baisse les yeux|detourne)"), "sigh"),
    (re.compile(r"\b(sourit|sourire)"), "smile"),
    (re.compile(r"\b(chant|danse|dandine|rythme)"), "dance"),
    (re.compile(r"\b(observe|fixe|scrute|plisse|examine|inspecte)"), "peer"),
    (re.compile(r"\b(murmur|chuchot|voix basse)"), "lean_in"),
    (re.compile(r"\bhoche"), "nod"),
    (re.compile(r"\bsecoue la tete"), "shake"),
    (re.compile(r"\b(degaine|posture de combat|en garde|le combat commence)"), "battle"),
    (re.compile(r"\b(eclair|leve les yeux|vers le ciel|lueur bleutee|lumiere descend)"), "look_up"),
]

# Abréviations de jeu -> forme prononçable
SPOKEN = [
    (re.compile(r"\b1D6\b"), "un dé six"),
    (re.compile(r"\b(\d+)D6\b"), r"\1 dés six"),
    (re.compile(r"\bXP-LV\b"), "points d'expérience"),
    (re.compile(r"\b(\d+)\s?XP\b"), r"\1 points d'expérience"),
    (re.compile(r"\b1G\b"), "une pièce d'or"),
    (re.compile(r"\b(\d+)G\b"), r"\1 pièces d'or"),
    (re.compile(r"\b(\d+) \+(?=\s*:)"), r"\1 ou plus"),
    (re.compile(r"(?<!\S)\+\s?(\d+)"), r"plus \1"),
    (re.compile(r"\b(\d{1,3}) (\d{3})\b"), r"\1\2"),
    (re.compile(r"\bHP\b"), "points de vie"),
    (re.compile(r"\bMP\b"), "points de magie"),
    (re.compile(r"\bSP\b"), "points d'endurance"),
    (re.compile(r"\bDP\b"), "D.P."),
]


PAGE_REF = re.compile(r"(?i)^[^.]{0,40}\bpage suivante\s*\.?$")


def gestures_for(text: str) -> list[str]:
    n = norm(text)
    found: list[str] = []
    for pat, g in GESTURE_RULES:
        if pat.search(n) and g not in found:
            found.append(g)
    return found[:2]


def speakable(text: str) -> tuple[str, bool]:
    """Nettoie un texte pour la synthèse vocale. Retourne (texte, crié ?)."""
    t = text.replace("«", " ").replace("»", " ").replace('"', " ").replace("•", " ")
    for pat, rep in SPOKEN:
        t = pat.sub(rep, t)
    letters = [c for c in t if c.isalpha()]
    upper_ratio = sum(c.isupper() for c in letters) / max(1, len(letters))
    shouted = upper_ratio > 0.6 and len(letters) > 6

    keep = {"D.P.", "PV", "XP", "KO", "OK"}

    def low(m: re.Match) -> str:
        w = m.group(0)
        return w if w in keep or (len(w) == 1) else w.lower()

    # Les mots en capitales sont souvent épelés par les TTS : on les passe en minuscules.
    t = re.sub(r"\b[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ'\-]+\b", low, t)
    t = re.sub(r"(^|[.!?…]\s+)([a-zà-ÿ])", lambda m: m.group(1) + m.group(2).upper(), t.strip())
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([.,])", r"\1", t).strip(" ,;")
    return t, shouted


def goto_question(line: Line) -> tuple[str, str]:
    """Transforme « Si vous souhaitez…, allez à l'ÉVÉNEMENT 6 » en question orale.
    Retourne (texte avant la question, question)."""
    text = line.text.lstrip("• ").strip()
    parts = re.split(r",?\s*(?:rendez-vous|allez|(?:à|a|de) l['’]\s*«)\s*", text, maxsplit=1, flags=re.IGNORECASE)
    clause = parts[0].strip(" ,.")
    rest = ""
    if len(parts) > 1:
        rest = re.sub(r"^.*?»\s*\.?", "", parts[1]).strip()
        rest = re.sub(r"^(à|a) la page suivante\.?", "", rest, flags=re.IGNORECASE).strip()
    if clause.isupper():
        clause = clause.lower().capitalize()
    m = re.match(r"(?i)si vous (?:souhaitez|voulez|désirez|decidez de|décidez de)\s+(.+)", clause)
    if m:
        question = f"Voulez-vous {m.group(1)} ?"
    elif re.match(r"(?i)si\s+", clause):
        question = f"Est-ce que {clause[3:]} ?"
    else:
        question = f"{clause}. On y va ?"
    return rest, question


def stage(lines: list[Line], read_rules: bool = True, heroes_by_players: bool = False) -> list[Cue]:
    """Prépare la liste des répliques d'un paragraphe."""
    cues: list[Cue] = []
    for ln in lines:
        if ln.kind == "speech":
            spoken, shouted = speakable(ln.text)
            style = ln.direction
            if shouted:
                style = ((style + ", ") if style else "") + "en criant"
            g = gestures_for(ln.direction or "")
            if shouted and "recoil" not in g:
                g.append("recoil")
            hero = (ln.speaker or "").upper() in {"BAST", "EDEL"}
            cues.append(Cue(role=ln.speaker or NARRATOR, text=spoken, display=ln.text, style=style, gestures=g,
                            pause_after=0.2, is_hero=hero and heroes_by_players))
        elif ln.kind == "narration":
            spoken, _ = speakable(ln.text)
            cues.append(Cue(role=NARRATOR, text=spoken, display=ln.text, gestures=gestures_for(ln.text),
                            pause_after=0.35))
        elif ln.kind == "rule":
            if PAGE_REF.match(ln.text):
                continue  # « DÉFI À LA PAGE SUIVANTE » : sans objet à l'oral
            if read_rules:
                spoken, _ = speakable(ln.text)
                cues.append(Cue(role=HOST, text=spoken, display=ln.text, pause_after=0.3))
        elif ln.kind == "goto":
            rest, _q = goto_question(ln)
            if rest and read_rules:
                spoken, _ = speakable(rest)
                cues.append(Cue(role=HOST, text=spoken, display=rest, pause_after=0.3))
            # la question elle-même est posée par le Conteur (voir game.py)
    return cues
