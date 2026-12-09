"""A origem do cafezinho: teste curto, studio look, só código."""
from engine import BigText, Card, Counter, Film, PenMark, Route, Stamp

ACCENT = (150, 82, 40)
INK = (34, 32, 30)
CARD_W, CARD_H, GAP = 3200, 1800, 4400
XS = [i * GAP for i in range(4)]
MID = (XS[0] + XS[-1]) / 2


def build_film(doc):
    L, E, W = doc.L, doc.E, doc.W
    film = Film(doc.duration, fps=30, look="studio")

    film.add(BigText("A ORIGEM DO CAFEZINHO", MID, -2300, 700, L(1) - 0.1, rgb=INK, shadow=False, grunge=False, type_on=0.8))
    film.add(PenMark("underline", MID, -2080, 6200, 60, t_in=W(1, "cafezinho") - 0.2, dur=0.5, width=34, rgb=ACCENT))
    film.add(BigText("1727", MID, -3250, 900, W(1, "mil") - 0.15, rgb=ACCENT, shadow=False, grunge=False, type_on=0.6))

    steps = [("CAIENA", ["Guiana Francesa", "Missão de fronteira"], 2),
             ("PROIBIDO", ["Sementes de café", "guardadas a sete chaves"], 3),
             ("O BUQUÊ", ["Mudas escondidas", "entre as flores (lenda)"], 4),
             ("BELÉM", ["Pará, 1727", "O café chega ao Brasil"], 5)]
    for (title, lines, line), x in zip(steps, XS):
        film.add(Card(x, 0, CARD_W, CARD_H, L(line) + 0.05, title=title, lines=lines, accent=ACCENT, title_size=300, body_size=150))
    for a, b, line in zip(XS, XS[1:], (3, 4, 5)):
        film.add(Route((a + CARD_W / 2 + 80, 0), (b - CARD_W / 2 - 80, 0), t_in=L(line) - 0.2, dur=0.5, bend=-0.3, width=24, rgb=INK))
    film.add(Stamp("PROIBIDO", XS[1] + 500, 700, size=220, t_in=W(3, "sete") - 0.05))
    film.add(PenMark("ellipse", XS[2] - 520, -540, 1900, 520, t_in=W(4, "buquê") - 0.2, dur=0.6, width=26, rgb=ACCENT))

    film.add(BigText("Nº 1 DO MUNDO", MID, 2700, 760, W(6, "maior") - 0.2, rgb=ACCENT, shadow=False, grunge=False, type_on=0.5))

    film.shot(0.0, MID, -2600, 0.42)
    film.shot(W(1, "mil") + 0.3, MID, -2800, 0.40)
    film.shot(E(1) + 0.4, MID, -1100, 0.34)
    for (title, lines, line), x in zip(steps, XS):
        film.shot(L(line) + 0.45, x, 350, 0.62, rot=-0.4 if line % 2 else 0.4)
        film.shot(E(line) - 0.1, x + 350, 500, 0.58)
    film.shot(L(6) + 0.6, MID, 300, 0.26)
    film.shot(film.duration, MID, 200, 0.215, radius=20000, strength=0.1)
    return film
