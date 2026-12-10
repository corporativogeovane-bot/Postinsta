"""Ferramentas de desenho compartilhadas pelas cenas feitas em código.

Tudo aqui trabalha com Pillow em RGBA. As cenas usam medidas relativas
(`ctx.u` = 1/1080 do lado menor do quadro) para funcionar em 9:16, 16:9 e 1:1.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTES = Path(__file__).resolve().parent.parent / "recursos" / "fontes"

PESOS = {
    "black": "InterDisplay-Black.otf",
    "extrabold": "InterDisplay-ExtraBold.otf",
    "bold": "Inter-Bold.otf",
    "semibold": "Inter-SemiBold.otf",
    "medium": "Inter-Medium.otf",
}

FORMATOS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}


def cor(valor) -> tuple[int, int, int]:
    """Aceita '#RRGGBB' ou [r, g, b]."""
    if isinstance(valor, str):
        v = valor.lstrip("#")
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    return tuple(int(x) for x in valor)  # type: ignore[return-value]


@dataclass
class Tema:
    """Identidade visual de um canal."""

    fundo_topo: str = "#10162E"
    fundo_base: str = "#050710"
    primaria: str = "#2EE59D"
    destaque: str = "#FFC94D"
    secundaria: str = "#6EA0FF"
    texto: str = "#F0F4FF"
    texto_suave: str = "#808CAA"
    nome_canal: str = "SEU CANAL"
    pasta_fontes: str = ""  # vazio = fontes Inter incluídas

    @classmethod
    def de_dict(cls, d: dict | None) -> "Tema":
        d = d or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def c(self, nome: str) -> tuple[int, int, int]:
        return cor(getattr(self, nome))


@dataclass
class Contexto:
    largura: int
    altura: int
    tema: Tema
    _fontes: dict = field(default_factory=dict)
    _textos: dict = field(default_factory=dict)

    @property
    def u(self) -> float:
        return min(self.largura, self.altura) / 1080

    @property
    def vertical(self) -> bool:
        return self.altura > self.largura

    @property
    def layout(self) -> str:
        """'vertical' (9:16), 'quadrado' (1:1) ou 'horizontal' (16:9)."""
        r = self.largura / self.altura
        return "vertical" if r < 0.8 else "quadrado" if r < 1.25 else "horizontal"

    @property
    def topo(self) -> float:
        """Linha de cima segura (abaixo do nome do canal)."""
        return self.altura * {"vertical": 0.15, "quadrado": 0.15, "horizontal": 0.15}[self.layout]

    @property
    def limite_legenda(self) -> float:
        """Conteúdo da cena deve terminar acima desta linha (onde começa a legenda falada)."""
        return self.altura * {"vertical": 0.74, "quadrado": 0.78, "horizontal": 0.78}[self.layout]

    @property
    def posicao_legenda(self) -> float:
        return {"vertical": 0.80, "quadrado": 0.87, "horizontal": 0.88}[self.layout]

    def fonte(self, peso: str, tamanho: float) -> ImageFont.FreeTypeFont:
        px = max(8, int(tamanho * self.u))
        k = (peso, px)
        if k not in self._fontes:
            pasta = Path(self.tema.pasta_fontes) if self.tema.pasta_fontes else FONTES
            arq = pasta / PESOS.get(peso, PESOS["bold"])
            if not arq.exists():
                arq = FONTES / PESOS.get(peso, PESOS["bold"])
            self._fontes[k] = ImageFont.truetype(str(arq), px)
        return self._fontes[k]

    def texto(self, txt: str, peso: str, tamanho: float, cor_rgb, contorno: float = 0) -> Image.Image:
        """Imagem RGBA do texto, guardada em cache."""
        sw = int(contorno * self.u)
        k = (txt, peso, tamanho, tuple(cor_rgb), sw)
        if k not in self._textos:
            f = self.fonte(peso, tamanho)
            bb = f.getbbox(txt, stroke_width=sw)
            im = Image.new("RGBA", (bb[2] - bb[0] + 8, bb[3] - bb[1] + 8), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((-bb[0] + 4, -bb[1] + 4), txt, font=f, fill=tuple(cor_rgb),
                                    stroke_width=sw, stroke_fill=(0, 0, 0))
            if len(self._textos) > 4000:
                self._textos.clear()
            self._textos[k] = im
        return self._textos[k]

    def texto_quebrado(self, txt: str, peso: str, tamanho: float, cor_rgb, largura_max: float) -> list[Image.Image]:
        """Quebra o texto em linhas que caibam em `largura_max` pixels."""
        f = self.fonte(peso, tamanho)
        linhas, atual = [], ""
        for palavra in txt.split():
            teste = (atual + " " + palavra).strip()
            if f.getlength(teste) <= largura_max or not atual:
                atual = teste
            else:
                linhas.append(atual)
                atual = palavra
        if atual:
            linhas.append(atual)
        return [self.texto(l, peso, tamanho, cor_rgb) for l in linhas]


# ---------- animação ----------
def limitar(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return max(a, min(b, x))


def sai_com_mola(x: float) -> float:
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def suave(x: float) -> float:
    x = limitar(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def entrada(t: float, t0: float, dur: float = 0.35) -> tuple[float, float]:
    """(escala, opacidade) de um elemento que 'salta' para a tela em t0."""
    x = limitar((t - t0) / dur)
    return (sai_com_mola(x) if x > 0 else 0.0), limitar((t - t0) / 0.12)


def colar(base: Image.Image, im: Image.Image, cx: float, cy: float, escala: float = 1.0, opacidade: float = 1.0):
    """Cola `im` centralizada em (cx, cy), com escala e opacidade, recortando nas bordas."""
    if escala <= 0.02 or opacidade <= 0.02:
        return
    if abs(escala - 1) > 1e-3:
        im = im.resize((max(1, int(im.width * escala)), max(1, int(im.height * escala))), Image.BILINEAR)
    if opacidade < 0.999:
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda v: int(v * opacidade)))
    x, y = int(cx - im.width / 2), int(cy - im.height / 2)
    l, t = max(0, -x), max(0, -y)
    r, b = min(im.width, base.width - x), min(im.height, base.height - y)
    if r <= l or b <= t:
        return
    if (l, t, r, b) != (0, 0, im.width, im.height):
        im = im.crop((l, t, r, b))
    base.alpha_composite(im, (x + l, y + t))


def formatar_numero(v: float, casas: int = 0) -> str:
    """Formato brasileiro: 1.234.567,89"""
    s = f"{abs(v):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < 0 else "") + s


def abreviar(v: float, idioma: str = "pt") -> str:
    """349496 -> '349 mil'; 2_500_000 -> '2,5 mi' (pt)."""
    a = abs(v)
    if idioma.startswith("pt"):
        if a >= 1e9:
            return formatar_numero(v / 1e9, 1 if a < 1e10 else 0).replace(",0", "") + " bi"
        if a >= 1e6:
            return formatar_numero(v / 1e6, 1 if a < 1e7 else 0).replace(",0", "") + " mi"
        if a >= 1e3:
            return formatar_numero(v / 1e3, 1 if a < 1e4 else 0).replace(",0", "") + " mil"
        return formatar_numero(v)
    for lim, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= lim:
            return f"{v / lim:.1f}".rstrip("0").rstrip(".") + suf
    return f"{v:,.0f}"


def oscilar(t: float, freq: float, amp: float) -> float:
    return math.sin(t * freq) * amp
