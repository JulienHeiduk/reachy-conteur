from reachy_conteur.director import goto_question, speakable, stage
from reachy_conteur.models import Line
from reachy_conteur.textutil import find_number, norm, pretty_title, slugify, title_case_name


def test_textutil():
    assert norm("Grotte d’Ootoro !") == "grotte d ootoro"
    assert slugify("Château de Léonie") == "chateau-de-leonie"
    assert pretty_title("- PARLER AVEC LES HABITANTS -") == "Parler avec les habitants"
    assert title_case_name("GROTTE D’OOTORO") == "Grotte d'Ootoro"
    assert find_number("evenement trois") == 3
    assert find_number("rencontre 11") == 11


def test_speakable():
    text, shouted = speakable("« BONJOUR. JE NE DANSAIS PAS. »")
    assert text == "Bonjour. Je ne dansais pas." and shouted
    text, _ = speakable("Chaque héros lance 1D6 et gagne 2G")
    assert "un dé six" in text and "2 pièces d'or" in text


def test_goto_question():
    _, q = goto_question(Line("goto", "Si vous souhaitez connaître la recette, allez à l’« ÉVÉNEMENT 4 ».", event=4))
    assert q == "Voulez-vous connaître la recette ?"
    rest, q = goto_question(Line("goto", "Si votre score est supérieur, allez à l'« ÉVÉNEMENT 2 ». Sinon, rejouez.",
                                 event=2))
    assert q == "Est-ce que votre score est supérieur ?" and rest == "Sinon, rejouez."


def test_stage_roles_and_page_refs():
    cues = stage([
        Line("narration", "Il éclate de rire."),
        Line("speech", "« Ahah ! »", speaker="BAST", direction="Mort de rire"),
        Line("rule", "DÉFI À LA PAGE SUIVANTE"),
        Line("rule", "Vous recevez 3G"),
    ], read_rules=True, heroes_by_players=True)
    assert [c.role for c in cues] == ["NARRATEUR", "BAST", "MENEUR"]
    assert "laugh" in cues[0].gestures and "laugh" in cues[1].gestures
    assert cues[1].is_hero and cues[1].style == "Mort de rire"
