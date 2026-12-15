"""Teste l'assemblage du parseur sur des lignes synthétiques (polices/positions imitant le PDF)."""

from reachy_conteur.parser import YELLOW, Row, Span, _Builder

WHITE = 0xFFFFFF


def row(page, y, text, font="Calibri-Italic", size=12.0, color=WHITE, x=100.0, japanese=False):
    r = Row(page=page, y=y, spans=[Span(text, x, y, x + 200, y + size, size, font, color)])
    r.has_japanese = japanese
    return r


def build(rows):
    b = _Builder()
    for r in rows:
        b.feed(r)
    return b.finish()


def test_full_chapter_structure():
    rows = [
        row(1, 60, "VILLAGE POMME", font="AgencyFB-Bold", size=33.2, japanese=True),
        row(1, 150, "- CINÉMATIQUE -", font="AgencyFB-Bold", size=27.5),
        row(1, 200, "Vous arrivez au village.", x=150),
        row(1, 214, "Il sent bon la tarte.", x=170),
        row(1, 240, "BAST", font="AgencyFB-Bold", size=15.5, x=128),
        row(1, 262, "« On mange", font="Calibri", size=11, x=116.8),
        row(1, 275, "tout de suite ? »", font="Calibri", size=11, x=116.8),
        row(1, 300, "Edel soupire.", x=200),
        row(1, 330, "• SI VOUS VOULEZ MANGER, RENDEZ-VOUS A « ÉVÉNEMENT 1 ».", font="Calibri-BoldItalic"),
        row(1, 400, "Une seule fois", font="AgencyFB-Bold", size=14.1, color=YELLOW),
        row(1, 420, "- EXAMINER LE PUITS -", font="AgencyFB-Bold", size=21.9),
        row(1, 450, "Le puits est profond.", x=150),
        row(2, 50, "EVENEMENT 1", font="AgencyFB-Bold", size=27.5, color=YELLOW),
        row(2, 100, "ARBRE", font="AgencyFB-Bold", size=15.5),
        row(2, 122, "(Chantant faux) « La la la ! »", font="Calibri", size=11, x=116.8),
        row(2, 160, "CHAQUE HÉROS GAGNE 2G", font="Calibri-BoldItalic"),
        row(3, 60, "BOSS (RENCONTRE 03)", font="AgencyFB-Bold", size=33.2, japanese=True),
        row(3, 150, "Avant le combat, lorsque vous révélez la carte rencontre 3", font="AgencyFB-Bold",
            size=11.7, color=YELLOW),
        row(3, 168, "- SCÈNE SPÉCIALE -", font="AgencyFB-Bold", size=23.2),
        row(3, 200, "Il grogne.", x=150),
        row(3, 300, "Au moment où vous vainquez Grognard", font="AgencyFB-Bold", size=15.2, color=YELLOW),
        row(3, 320, "- SCÈNE SPÉCIALE -", font="AgencyFB-Bold", size=23.2),
        row(3, 350, "Il tombe.", x=150),
        row(4, 60, "ICÔNES", font="AgencyFB-Bold", size=20),
        row(4, 100, "Texte du glossaire à ignorer."),
    ]
    chapters = build(rows)
    assert [c.id for c in chapters] == ["village-pomme", "boss-03"]
    village, boss = chapters
    cine, puits, ev1 = village.sections
    assert cine.kind == "cinematic"
    assert [ln.kind for ln in cine.lines] == ["narration", "speech", "narration", "goto"]
    assert cine.lines[0].text == "Vous arrivez au village. Il sent bon la tarte."
    assert cine.lines[1].speaker == "BAST" and cine.lines[1].text == "« On mange tout de suite ? »"
    assert cine.gotos == [1]
    assert puits.title == "Examiner le puits" and puits.once and puits.condition == "Une seule fois"
    assert ev1.kind == "event" and ev1.event_number == 1
    assert ev1.lines[0].direction == "Chantant faux" and ev1.lines[0].text == "« La la la ! »"
    assert ev1.lines[1].kind == "rule"
    assert boss.boss_number == 3 and boss.title == "Boss 3 : Grognard"
    assert [s.trigger for s in boss.sections] == ["encounter", "victory"]
    assert boss.sections[1].target == "Grognard"
