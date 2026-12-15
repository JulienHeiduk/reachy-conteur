"""Livre factice (contenu inventé) pour les tests : aucun texte du vrai livre n'est versionné."""

import pytest

from reachy_conteur.models import Book, Chapter, Line, Section


@pytest.fixture
def book() -> Book:
    pomme = Chapter(id="village-pomme", title="Village Pomme", kind="location", page=1, sections=[
        Section(id="village-pomme/cinematique", kind="cinematic", title="Cinématique", lines=[
            Line("narration", "Vous arrivez dans un village qui sent la tarte."),
            Line("speech", "« On mange d'abord ? »", speaker="BAST"),
            Line("speech", "« BAST ! »", speaker="EDEL"),
            Line("goto", "• SI VOUS VOULEZ GOÛTER LA TARTE, RENDEZ-VOUS A « ÉVÉNEMENT 1 ».", event=1),
        ]),
        Section(id="village-pomme/parler-avec-les-habitants", kind="action", title="Parler avec les habitants",
                lines=[Line("speech", "« Bienvenue ! »", speaker="MEUNIER")]),
        Section(id="village-pomme/examiner-le-puits", kind="action", title="Examiner le puits",
                condition="Une seule fois et si vous possédez la carte Item 3", once=True,
                lines=[Line("narration", "Le puits est très profond.")]),
        Section(id="evenement-1", kind="event", title="Événement 1", event_number=1, lines=[
            Line("narration", "La tarte est délicieuse."),
            Line("rule", "CHAQUE HÉROS GAGNE 2G"),
        ]),
        Section(id="evenement-2", kind="event", title="Événement 2", event_number=2, lines=[
            Line("rule", "Jackpot ! Vous recevez 10G"),
        ]),
    ])
    grotte = Chapter(id="grotte-de-pomme", title="Grotte de Pomme", kind="location", page=3, sections=[
        Section(id="grotte-de-pomme/cinematique", kind="cinematic", title="Cinématique",
                lines=[Line("narration", "Il fait noir.")]),
    ])
    lac = Chapter(id="lac-bleu", title="Lac Bleu", kind="location", page=4, sections=[
        Section(id="lac-bleu/cinematique", kind="cinematic", title="Cinématique",
                lines=[Line("narration", "L'eau est calme.")]),
        Section(id="lac-bleu/discuter-entre-vous", kind="action", title="Discuter entre vous",
                lines=[Line("speech", "« Joli. »", speaker="EDEL")]),
    ])
    boss = Chapter(id="boss-03", title="Boss 3 : Grognard", kind="boss", page=5, boss_number=3,
                   aliases=["grognard"], sections=[
        Section(id="boss-03/scene-speciale", kind="special", title="Scène spéciale", trigger="encounter",
                condition="Avant le combat, lorsque vous révélez la carte rencontre 3",
                lines=[Line("speech", "« Grrr. »", speaker="GROGNARD")]),
        Section(id="boss-03/scene-speciale-2", kind="special", title="Scène spéciale", trigger="victory",
                target="Grognard Phase 1", condition="Au moment où vous vainquez « Grognard Phase 1 »",
                lines=[Line("narration", "Il vacille.")]),
        Section(id="boss-03/scene-speciale-3", kind="special", title="Scène spéciale", trigger="victory",
                target="Grognard Phase 2", condition="Au moment où vous vainquez « Grognard Phase 2 »",
                lines=[Line("narration", "Il tombe.")]),
    ])
    return Book(chapters=[pomme, grotte, lac, boss], source="factice.pdf")


@pytest.fixture
def cfg():
    from reachy_conteur.config import default_config

    c = default_config()
    c["tts"]["backend"] = "silent"
    c["listen"]["mode"] = "keyboard"
    c["robot"]["enabled"] = False
    return c
