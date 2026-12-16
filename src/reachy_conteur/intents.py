"""Compréhension des demandes des joueurs (français parlé ou tapé).

Approche déterministe et rapide (mots-clés + correspondance floue) : elle suffit pour
la grande majorité des demandes à la table. Un LLM optionnel prend le relais quand
rien ne correspond (voir `llm.py`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from rapidfuzz import fuzz

from .models import Book, Chapter, Section
from .state import GameState
from .textutil import find_number, norm

STOPWORDS = {
    "avec", "dans", "pour", "vers", "les", "des", "une", "sur", "aux", "plus", "votre", "vous", "nous",
    "elle", "ils", "est", "que", "qui", "pas", "encore", "entre", "alentour", "alentours", "aller",
}
GENERIC_PLACE_WORDS = {"village", "grotte", "tour", "lac", "cabane", "arbre", "temple", "chateau", "pyramide",
                       "tombeau", "ruines", "donjon", "fond", "tente"}

YES = re.compile(r"^(oui|ouais|ouai|yes|ok|okay|d accord|daccord|vas y|allez|on y va|go|bien sur|carrement|"
                 r"exactement|c est ca|evidemment|absolument|volontiers|avec plaisir|why not|pourquoi pas|"
                 r"c est bon|c est le cas|tout a fait|affirmatif)\b")
NO = re.compile(r"^(non|nan|no|pas maintenant|plus tard|laisse tomber|une autre fois|surtout pas|jamais|"
                r"pas encore|on passe|negatif)\b")
QUIT = re.compile(r"\b(au revoir|fin de (la )?partie|quitte[rz]?|arrete (le jeu|la partie)|bonne nuit)\b")
STOP = re.compile(r"^(stop|silence|chut|tais toi|passe|suivant|ca suffit|arrete)\b")
REPEAT = re.compile(r"\b(repete|repeter|encore une fois|redis|relis|reprends|j ai pas compris|on a pas entendu)\b")
HELP = re.compile(r"\b(aide|au secours|comment ca marche|qu est ce que tu sais faire|que sais tu faire|commandes)\b")
WHERE = re.compile(r"\b(on est ou|ou est ce qu on est|ou sommes nous|ou on est|c est quoi ce lieu|ou suis je)\b")
LIST = re.compile(r"\b(qu est ce qu on peut faire|que peut on faire|quoi faire|options|actions|que faire|"
                  r"qu est ce qu il y a (a faire|ici)|on fait quoi|liste)\b")
DICE = re.compile(r"\b(lance|lances|lancer|jette|jeter|roule|rouler|tire)\b.*\b(de|des|d6|d)\b|\b\d+\s*d\s*6\b|\bd6\b")
VICTORY = re.compile(r"\b(vaincu|vaincus|vainc|vaincre|battu|battus|gagne|gagnes|gagner|victoire|tue|tues|"
                     r"elimine|eu sa peau|defait|termine le combat|on l a eu)\b")
ENCOUNTER = re.compile(r"\b(rencontre|boss|carte rencontre|on affronte|affronter|combat contre)\b")
EVENT = re.compile(r"\bevenements?\b|\bevenements?\b|\bevent\b")
CINEMATIC = re.compile(r"\bcinematique\b")
UNDO = re.compile(r"^(annule[rz]?|fausse alerte|on annule|je me suis trompee?|on s est trompes?)\b")

# --- Réaction spontanée (sans mot d'éveil) ---------------------------------------------------
# Les joueurs parlent entre eux : on ne réagit qu'à ce qui se passe *maintenant* dans la partie.
HAPPENING = re.compile(
    r"\b(?:(?:on|j|je|nous|vous)\s+(?:y\s+)?(?:arrive|arrivons|arrivez|debarque|debarquons)\b|nous (?:y )?(?:voila|voici)\b|"
    r"(?:on (?:est|va|retourne|revient|rentre|entre|se rend|s arrete|tombe|part|monte|descend|plonge|file|repart)|"
    r"je (?:suis|vais|retourne|rentre|m arrete|tombe|reviens|file)|j entre|"
    r"nous (?:sommes|allons|entrons|retournons|nous arretons))"
    r"(?:\s+(?:enfin|maintenant|donc|alors|bien|tous|directement))*\s+(?:a|au|aux|dans|sur|vers|en|devant|chez)\b|"
    r"on (?:atteint|decouvre|visite|explore|revele|rejoint)\b|direction\b|bienvenue\b|arrivee?s? (?:a|au|aux|dans)\b)")
NOT_NOW = re.compile(
    r"\b(pas|jamais|plus tard|apres|ensuite|bientot|demain|hier|tout a l heure|la derniere fois|la prochaine fois|"
    r"avant de|avant d|prochain tour|tour prochain|peut etre|si on|si tu|si vous|si je|quand on|quand tu|on pourrait|on devrait|"
    r"(?:il )?faudrait|il faut|on peut|tu peux|tu veux|vous voulez|veux tu|je veux|j aimerais|je voudrais|"
    r"on veut|on ira|on irait|j irai|j irais|est ce qu|est ce que|pourquoi|comment|"
    r"on etait|j etais|on avait|on a deja|deja (?:lu|fait|vu))\b")
BOSS_WON = re.compile(r"\b(victoire|on l a (?:eu|battu|vaincu|tue)|(?:on a|nous avons) gagne(?: le combat| contre.*)?$|"
                      r"(?:boss|il) est (?:mort|vaincu|battu)|(?:on a|nous avons) (?:vaincu|battu|tue))\b")
BOSS_STARTS = re.compile(r"\b(affront\w*|combat\w*|rencontr\w*|contre|attaque|revele|boss)\b")

ARRIVE = re.compile(r"\b(on arrive|arrive|arrivons|on va|allons|on est a|on est au|on est aux|on est dans|direction|"
                    r"on se rend|on entre|entrons|nous sommes a|on part|on rentre|on retourne|retour)\b")
QUESTION = re.compile(r"^(qui|que|quoi|pourquoi|comment|quel|quelle|quels|quelles|c est qui|c est quoi|"
                      r"est ce que|dis nous|raconte|explique)\b")


@dataclass
class Intent:
    name: str
    text: str = ""
    chapter_id: str | None = None
    section_id: str | None = None
    number: int | None = None
    target: str | None = None
    dice: tuple[int, int] | None = None  # (nombre de dés, faces)
    options: list[str] = field(default_factory=list)
    score: float = 0.0


def _stems(text: str) -> set[str]:
    return {w[:5] for w in norm(text).split() if len(w) >= 4 and w not in STOPWORDS}


class IntentParser:
    def __init__(self, book: Book, wake_words: list[str] | None = None) -> None:
        self.book = book
        self.wake_words = [norm(w) for w in (wake_words or [])]
        self.locations = [c for c in book.chapters if c.kind == "location"]
        self.bosses = [c for c in book.chapters if c.kind == "boss"]
        # noms « distinctifs » des lieux : « lac maho » -> « maho »
        self._loc_keys: list[tuple[Chapter, str, str]] = []
        for c in self.locations:
            full = norm(c.title)
            distinct = " ".join(w for w in full.split() if w not in GENERIC_PLACE_WORDS and len(w) > 2) or full
            self._loc_keys.append((c, full, distinct))

    # ------------------------------------------------------------------------------
    def strip_wake_word(self, text: str) -> tuple[str, bool]:
        n = norm(text)
        for w in self.wake_words:
            m = re.match(rf"^(?:(?:dis|eh|he|hey|ok|bon|alors)\s+)?{re.escape(w)}\b\s*", n)
            if m:
                return n[m.end():], True
        for w in self.wake_words:  # « qu'est-ce qu'on peut faire, Reachy ? »
            if len(w) >= 5 and w != "conteur" and n.endswith(f" {w}"):
                return n[:-len(w)].strip(), True
        return n, False

    def parse(self, text: str, state: GameState) -> Intent:
        n, _ = self.strip_wake_word(text)
        n = n.strip()
        if not n:
            return Intent("wake", text)

        # Réponse à une question en attente
        if state.pending is not None:
            if state.pending.kind == "clarify":
                best = self._best_location(n, restrict=state.pending.options)
                if best:
                    return Intent("location", text, chapter_id=best[0].id, score=best[1])
            if YES.match(n):
                return Intent("yes", text)
            if NO.match(n):
                return Intent("no", text)

        if QUIT.search(n):
            return Intent("quit", text)
        if UNDO.search(n):
            return Intent("undo", text)
        if STOP.match(n):
            return Intent("stop", text)
        if HELP.search(n):
            return Intent("help", text)
        if WHERE.search(n):
            return Intent("where", text)
        if REPEAT.search(n):
            return Intent("repeat", text)
        if LIST.search(n):
            return Intent("list", text)
        if DICE.search(n) and not EVENT.search(n):
            return Intent("dice", text, dice=self._dice(n))

        if EVENT.search(n):
            num = find_number(n.split("evenement", 1)[-1]) or find_number(n)
            if num is not None:
                return Intent("event", text, number=num)

        boss = self._boss_intent(n, state, text)
        if boss:
            return boss

        if CINEMATIC.search(n):
            return Intent("cinematic", text, chapter_id=state.current)

        # Lieu ou paragraphe du lieu courant ?
        loc = self._best_location(n)
        sec = self._best_section(n, state)
        explicit_move = bool(ARRIVE.search(n) or HAPPENING.search(n))
        if loc and sec and loc[0].id == state.current and sec[1] >= 0.6:
            # déjà sur place : « on entre dans la tente » désigne le paragraphe, pas le lieu
            return Intent("section", text, section_id=sec[0].id, score=sec[1])
        if loc and (loc[1] >= 90 or (explicit_move and loc[1] >= 75)) and not (sec and sec[1] > loc[1] / 100 + 0.2):
            ambiguous = self._ambiguous_locations(n, loc)
            if ambiguous:
                return Intent("clarify", text, options=[c.id for c in ambiguous])
            return Intent("location", text, chapter_id=loc[0].id, score=loc[1])
        if sec and sec[1] >= 0.5:
            return Intent("section", text, section_id=sec[0].id, score=sec[1])
        # « on va à la pyramide », « on retourne à la grotte » : seul le mot générique est dit
        said = [w for w in n.split() if w in GENERIC_PLACE_WORDS]
        if said:
            cands = [c for c, full, _ in self._loc_keys if said[0] in full.split()]
            if len(cands) == 1:
                return Intent("location", text, chapter_id=cands[0].id, score=85)
            if len(cands) > 1 and explicit_move:
                return Intent("clarify", text, options=[c.id for c in cands[:4]])

        if QUESTION.search(n) or text.strip().endswith("?"):
            return Intent("question", text)
        return Intent("unknown", text)

    def spontaneous(self, text: str, state: GameState, expect_answer: bool = False) -> Intent | None:
        """Intention à exécuter quand les joueurs n'ont *pas* interpellé Reachy, ou None.

        Plus prudent que `parse` : il faut annoncer un lieu, un paragraphe, un événement ou un boss
        au présent. Projets, négations et questions entre joueurs sont ignorés.
        `expect_answer` : Reachy vient de poser une question (un simple « oui » suffit).
        """
        whole = norm(text)
        if sum(full in whole for _, full, _ in self._loc_keys) >= 3:
            return None  # sur du bruit, Whisper récite parfois la liste de vocabulaire qu'on lui donne
        clauses = [c.strip() for c in re.findall(r"[^,;.!?…]+[,;.!?…]*", text) if norm(c)]
        for clause in [*clauses, *([text] if len(clauses) > 1 else [])]:
            it = self._spontaneous_clause(clause, state, expect_answer)
            if it is not None:
                return it
        return None

    def _spontaneous_clause(self, clause: str, state: GameState, expect_answer: bool) -> Intent | None:
        n = norm(clause)
        words = n.split()
        pending = state if expect_answer else replace(state, pending=None)
        it = self.parse(clause, pending)
        if pending.pending is not None and len(words) <= 6:
            if it.name in {"yes", "no"}:
                return it
            if pending.pending.kind == "clarify" and it.name == "location":
                return it
        if "?" in clause or NOT_NOW.search(n):
            return None
        if pending.pending is not None and pending.pending.kind == "goto":
            # « on suit le garçon vers l'auberge » vaut un « oui » à la question posée
            keys = _stems(pending.pending.question) - _stems("voulez vous est-ce que")
            if len(keys & _stems(n)) >= 2 and len(keys & _stems(n)) >= len(keys) * 0.5:
                return Intent("yes", clause)
        if re.search(r"\b(on|j) entre\b|\bentrons\b", n) and state.current:
            # « on entre dans la tente » alors qu'on est devant : c'est le paragraphe « Entrer… »
            for s in self._candidate_sections(state):
                title = norm(s.title)
                if title.startswith("entrer") and set(title.split()[1:]) <= set(words):
                    return Intent("section", clause, section_id=s.id)
        if it.name == "undo" and len(words) <= 5:
            return it
        if it.name == "location":
            if it.chapter_id == state.current:
                return None  # on y est déjà : les joueurs en parlent, tout simplement
            title = norm(self.book.chapter(it.chapter_id).title).split()
            named = len(words) <= len(title) + 1 and it.score >= 90  # « Lac Maho ! »
            return it if named or HAPPENING.search(n) else None
        if it.name == "clarify":
            return it if HAPPENING.search(n) else None
        if it.name == "section":
            sec = self.book.find_section(it.section_id)[1]
            keys = _stems(sec.title)
            return it if keys and len(keys & _stems(n)) / len(keys) >= 0.6 and len(words) <= 12 else None
        if it.name in {"event", "encounter"}:
            return it
        if it.name == "victory":
            sec = self.book.find_section(it.section_id) if it.section_id else None
            return it if sec and BOSS_WON.search(n) and \
                (state.boss == sec[0].id or self._boss_named(sec[0], n)) else None
        return None

    @staticmethod
    def _boss_named(ch: Chapter, n: str) -> bool:
        for alias in ch.aliases:
            name = re.sub(r"^l ", "", norm(alias))
            if not re.match(r"(rencontre|boss) \d", name) and \
                    IntentParser._window_score(name, n) >= 85:
                return True
        return False

    # ------------------------------------------------------------------------------
    @staticmethod
    def _dice(n: str) -> tuple[int, int]:
        m = re.search(r"\b(\d+)\s*d\s*(\d+)\b", n)
        if m:
            return max(1, min(int(m.group(1)), 10)), int(m.group(2))
        m = re.search(r"\bd\s*(\d+)\b", n)
        faces = int(m.group(1)) if m else 6
        m = re.search(r"\b(\w+)\s+(?:de|des|d6|d)\b", n)
        count = find_number(m.group(1)) if m else None
        return max(1, min(count or 1, 10)), faces

    @staticmethod
    def _window_score(key: str, n: str) -> float:
        """Similarité alignée sur les mots : compare `key` aux groupes de mots de même longueur."""
        words, k = n.split(), len(key.split())
        best = 0.0
        for size in {max(1, k - 1), k, k + 1}:
            for i in range(0, max(1, len(words) - size + 1)):
                best = max(best, fuzz.ratio(key, " ".join(words[i:i + size])))
        return best

    def _best_location(self, n: str, restrict: list[str] | None = None) -> tuple[Chapter, float] | None:
        best: tuple[Chapter, float] | None = None
        for c, full, distinct in self._loc_keys:
            if restrict and c.id not in restrict:
                continue
            score = max(self._window_score(full, n), self._window_score(distinct, n) if len(distinct) >= 4 else 0)
            # bonus si le mot générique (« grotte », « village »…) est aussi présent
            generic = [w for w in full.split() if w in GENERIC_PLACE_WORDS]
            if generic and any(g in n.split() for g in generic):
                score += 5
            # à égalité, le titre le plus précis : « fond du lac Maho » -> Fond du Lac
            if best is None or score > best[1] or (score == best[1] and len(full) > len(norm(best[0].title))):
                best = (c, score)
        return best

    def _ambiguous_locations(self, n: str, best: tuple[Chapter, float]) -> list[Chapter]:
        """« on va à Ootoro » : village ou grotte ? Ambigu si le nom distinctif est partagé
        et qu'aucun mot générique n'a été prononcé."""
        _, _, distinct = next(k for k in self._loc_keys if k[0].id == best[0].id)
        same = [c for c, _, d in self._loc_keys if d == distinct]
        if len(same) < 2:
            return []
        said_generic = any(w in GENERIC_PLACE_WORDS for w in n.split())
        return [] if said_generic else same

    def _candidate_sections(self, state: GameState) -> list[Section]:
        if not state.current:
            return []
        ch = self.book.chapter(state.current)
        return [s for s in ch.sections if s.kind in {"action", "cinematic"}] if ch else []

    def _best_section(self, n: str, state: GameState) -> tuple[Section, float] | None:
        utter = _stems(n)
        best: tuple[Section, float] | None = None
        for s in self._candidate_sections(state):
            keys = _stems(s.title)
            if not keys:
                continue
            overlap = len(keys & utter) / len(keys)
            fuzzy = fuzz.token_set_ratio(norm(s.title), n) / 100
            score = max(overlap, fuzzy * 0.9 if fuzzy >= 0.6 else 0)
            if best is None or score > best[1]:
                best = (s, score)
        return best

    def _boss_intent(self, n: str, state: GameState, text: str) -> Intent | None:
        num = find_number(n)
        if ENCOUNTER.search(n) and num is not None and not VICTORY.search(n):
            if self.book.boss(num):
                return Intent("encounter", text, number=num)
        if BOSS_STARTS.search(n) and not VICTORY.search(n):  # « on affronte Gonos »
            for ch in self.bosses:
                if self._boss_named(ch, n):
                    return Intent("encounter", text, number=ch.boss_number)
        # « on a vaincu Gonos », « on a battu Muoh phase 2 », « victoire ! »
        if VICTORY.search(n):
            best_sec, best_score = None, 0.0
            for ch in self.bosses:
                for s in ch.sections:
                    if s.trigger != "victory" or not s.target:
                        continue
                    t = norm(s.target)
                    name = re.sub(r"^l ", "", t.split(" phase")[0])
                    score = 0.0
                    if name and fuzz.partial_ratio(name, n) >= 85:
                        score = 1.0
                    elif state.boss == ch.id:
                        score = 0.6
                    if score and "phase" in t:
                        ph = find_number(t.split("phase", 1)[1])
                        said = find_number(n.split("phase", 1)[1]) if "phase" in n else None
                        if said is not None:
                            score += 0.3 if said == ph else -1
                        elif s.id in state.read:
                            score -= 0.5  # phase déjà racontée : on vise la suivante
                    if score > best_score:
                        best_sec, best_score = s, score
            if best_sec is not None and best_score > 0:
                return Intent("victory", text, section_id=best_sec.id, score=best_score)
            if ENCOUNTER.search(n) and num is not None:
                return Intent("victory", text, number=num)
        return None
