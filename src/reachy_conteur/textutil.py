"""Petites fonctions de normalisation de texte (français)."""

from __future__ import annotations

import re
import unicodedata

_APOS = str.maketrans({"’": "'", "‘": "'", "`": "'", "“": '"', "”": '"', " ": " ", " ": " "})


def clean_spaces(text: str) -> str:
    text = text.translate(_APOS)
    text = re.sub(r"\s+", " ", text)
    # « texte » : garder une seule espace autour des guillemets
    text = re.sub(r"«\s*", "« ", text)
    text = re.sub(r"\s*»", " »", text)
    text = re.sub(r"\s+([.,])", r"\1", text)
    text = re.sub(r"'\s+«", "'«", text)
    return text.strip()


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def norm(text: str) -> str:
    """Forme canonique pour la comparaison : minuscules, sans accents ni ponctuation."""
    text = strip_accents(text.translate(_APOS)).lower()
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    text = text.replace("'", " ")
    return re.sub(r"\s+", " ", text).strip()


def slugify(text: str) -> str:
    return re.sub(r"\s+", "-", norm(text)).strip("-")


def pretty_title(text: str) -> str:
    """'PARLER AVEC LES HABITANTS' -> 'Parler avec les habitants'."""
    text = clean_spaces(text).strip("- ").strip()
    if text.isupper():
        text = text.lower()
        text = text[:1].upper() + text[1:]
    return text


def title_case_name(text: str) -> str:
    """'REINE LÉONIE' -> 'Reine Léonie' (pour les noms de lieux / personnages)."""
    words = clean_spaces(text).lower().split(" ")
    small = {"de", "du", "des", "la", "le", "les", "d'", "l'"}
    out = []
    for i, w in enumerate(words):
        if i > 0 and w in small:
            out.append(w)
        elif "'" in w:
            head, tail = w.split("'", 1)
            out.append(f"{head}'{tail[:1].upper()}{tail[1:]}")
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


FR_NUMBERS = {
    "zero": 0, "un": 1, "une": 1, "premier": 1, "premiere": 1, "deux": 2, "trois": 3, "quatre": 4,
    "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12,
    "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20,
}


def find_number(text: str) -> int | None:
    """Premier nombre (en chiffres ou en lettres) trouvé dans un texte normalisé."""
    m = re.search(r"\b(\d{1,3})\b", text)
    if m:
        return int(m.group(1))
    for tok in text.split():
        if tok in FR_NUMBERS:
            return FR_NUMBERS[tok]
    return None
