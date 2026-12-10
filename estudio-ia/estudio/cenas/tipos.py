"""Tipos de cena feitos em código.

Cada cena recebe os parâmetros escritos pelo roteirista (JSON) e desenha um
quadro no tempo `t` (segundos desde o início da cena). Momentos importantes
são marcados por "gatilhos": palavras da narração. O motor converte cada
gatilho no segundo em que a palavra é falada (`self.momento(...)`).
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .base import Contexto, abreviar, colar, cor, entrada, formatar_numero, limitar, oscilar, suave

REGISTRO: dict[str, type["Cena"]] = {}


def registrar(nome: str):
    def deco(cls):
        cls.tipo = nome
        REGISTRO[nome] = cls
        return cls
    return deco


class Cena:
    tipo = "base"
    #: se False, o motor não mostra a legenda (a própria cena já mostra o texto falado)
    legenda = True

    def __init__(self, params: dict, ctx: Contexto, duracao: float, momentos: dict[str, float] | None = None):
        self.p = params or {}
        self.ctx = ctx
        self.dur = max(0.5, duracao)
        self._momentos = momentos or {}
        if "legenda" in self.p:
            self.legenda = bool(self.p["legenda"])

    # tempo em que um gatilho é falado; se não houver, distribui ao longo da cena
    def momento(self, gatilho: str | None, padrao: float) -> float:
        if gatilho and gatilho in self._momentos:
            return self._momentos[gatilho]
        return padrao

    def saida(self, t: float, dur: float = 0.2) -> float:
        return 1 - limitar((t - (self.dur - dur)) / dur)

    def desenhar(self, img: Image.Image, t: float) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def c(self, chave: str, padrao: str):
        v = self.p.get(chave)
        return cor(v) if v else self.ctx.tema.c(padrao)


def _cor_item(item: dict, ctx: Contexto, padrao: str):
    return cor(item["cor"]) if item.get("cor") else ctx.tema.c(padrao)


@registrar("texto_cinetico")
class TextoCinetico(Cena):
    """Frases grandes que saltam na tela, uma por linha.

    params: linhas: [{texto, cor?: primaria|destaque|texto|texto_suave|#hex, tamanho?, gatilho?}]
    """
    legenda = False

    def desenhar(self, img, t):
        ctx, H = self.ctx, self.ctx.altura
        linhas = self.p.get("linhas") or [{"texto": self.p.get("texto", "")}]
        n = len(linhas)
        blocos = []
        for i, l in enumerate(linhas):
            tam = float(l.get("tamanho", 150 if n <= 2 else 120)) * (1.0 if ctx.vertical else 0.72)
            nome_cor = str(l.get("cor", "texto"))
            rgb = cor(nome_cor) if nome_cor.startswith("#") else ctx.tema.c(nome_cor if hasattr(ctx.tema, nome_cor) else "texto")
            ims = ctx.texto_quebrado(str(l.get("texto", "")).upper(), "black", tam, rgb, ctx.largura * 0.88)
            blocos.append((l, ims, tam * ctx.u * 1.22))
        total = sum(len(ims) * h for _, ims, h in blocos)
        meio = (ctx.topo + ctx.limite_legenda) / 2 if self.legenda else H * 0.5
        y = meio - total / 2
        sai = self.saida(t)
        for i, (l, ims, h) in enumerate(blocos):
            t0 = self.momento(l.get("gatilho"), i * self.dur * 0.6 / max(1, n))
            e, a = entrada(t, t0)
            tremor = oscilar(t, 18, 4 * ctx.u) * limitar(1 - (t - t0) / 0.6) if l.get("tremer") and t > t0 else 0
            for im in ims:
                colar(img, im, ctx.largura / 2 + tremor, y + h / 2, e, a * sai)
                y += h


@registrar("contador")
class Contador(Cena):
    """Número grande que conta até o valor final.

    params: de, ate, prefixo?, sufixo?, casas?, rotulo?, gatilho_inicio?, gatilho_fim?
    """

    def desenhar(self, img, t):
        ctx = self.ctx
        t0 = self.momento(self.p.get("gatilho_inicio"), 0.2)
        t1 = self.momento(self.p.get("gatilho_fim"), max(t0 + 0.5, self.dur * 0.7))
        x = suave((t - t0) / max(0.1, t1 - t0))
        v = float(self.p.get("de", 0)) + (float(self.p.get("ate", 0)) - float(self.p.get("de", 0))) * x
        txt = f"{self.p.get('prefixo', '')}{formatar_numero(v, int(self.p.get('casas', 0)))}{self.p.get('sufixo', '')}"
        sai = self.saida(t)
        e, a = entrada(t, 0.0)
        pulso = 1 + 0.06 * math.exp(-max(0, t - t1) * 8) if t >= t1 else 1
        colar(img, ctx.texto(txt, "black", 170, self.c("cor", "primaria")), ctx.largura / 2, ctx.altura * 0.42, e * pulso, a * sai)
        if self.p.get("rotulo"):
            for i, im in enumerate(ctx.texto_quebrado(self.p["rotulo"], "bold", 60, ctx.tema.c("texto"), ctx.largura * 0.85)):
                colar(img, im, ctx.largura / 2, ctx.altura * 0.42 + (140 + i * 75) * ctx.u, 1, limitar((t - 0.3) / 0.25) * sai)


@registrar("grafico_linha")
class GraficoLinha(Cena):
    """Gráfico de linha que se desenha acompanhando a narração.

    params: pontos: [y0, y1, ...] (igualmente espaçados), rotulos_x?: {indice: texto},
            marcadores?: [{indice, rotulo, gatilho?, destaque?}], prefixo?, titulo?,
            linha_base?: [y...] (ex.: total investido, tracejada), unidade_idioma?
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        pts_y = [float(v) for v in self.p.get("pontos", [0, 1])]
        n = len(pts_y) - 1
        marc = sorted(self.p.get("marcadores", []), key=lambda m: m.get("indice", 0))
        # quadros-chave: o "progresso" chega a cada marcador quando o gatilho é falado
        chaves = [(0.25, 0.0)]
        for i, m in enumerate(marc):
            chaves.append((self.momento(m.get("gatilho"), self.dur * (0.3 + 0.55 * (i + 1) / len(marc))), m["indice"] / max(1, n)))
        if chaves[-1][1] < 1:
            chaves.append((self.dur * 0.9, 1.0))
        prog = 0.0
        for (ta, pa), (tb, pb) in zip(chaves, chaves[1:]):
            if t >= ta:
                prog = pa + (pb - pa) * suave((t - ta) / max(0.05, tb - ta))
        sai = self.saida(t)
        x0, x1 = W * 0.12, W * 0.88
        yb = ctx.limite_legenda - 70 * u
        yt = ctx.topo + 260 * u
        ymax = max(pts_y + self.p.get("linha_base", [0])) * 1.04 or 1

        def P(idx, v):
            return x0 + (x1 - x0) * idx / max(1, n), yb - (yb - yt) * v / ymax

        def valor(idx):
            i = int(idx)
            if i >= n:
                return pts_y[-1]
            return pts_y[i] + (pts_y[i + 1] - pts_y[i]) * (idx - i)

        cam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(cam)
        ga = int(255 * limitar(t / 0.3) * sai)
        cinza = ctx.tema.c("texto_suave")
        for v in passos_eixo(ymax):
            y = yb - (yb - yt) * v / ymax
            d.line((x0, y, x1, y), fill=(60, 72, 110, ga // 2), width=max(1, int(2 * u)))
            d.text((x0 + 8 * u, y - 44 * u), abreviar(v), font=ctx.fonte("semibold", 32), fill=cinza + (ga,))
        d.line((x0, yb, x1, yb), fill=(90, 100, 140, ga), width=max(1, int(3 * u)))
        for idx, rot in (self.p.get("rotulos_x") or {}).items():
            x, _ = P(int(idx), 0)
            w = d.textlength(rot, font=ctx.fonte("semibold", 34))
            d.text((min(x - w / 2, x1 - w), yb + 20 * u), rot, font=ctx.fonte("semibold", 34), fill=cinza + (ga,))
        idx_atual = prog * n
        if idx_atual > 0.01:
            amostras = list(np.arange(0, idx_atual, max(0.25, n / 400))) + [idx_atual]
            pts = [P(i, valor(i)) for i in amostras]
            prim = ctx.tema.c("primaria")
            d.polygon(pts + [(pts[-1][0], yb), (x0, yb)], fill=prim + (int(45 * sai),))
            base = self.p.get("linha_base")
            if base:
                bp = [P(i, base[min(int(i), len(base) - 1)]) for i in amostras]
                for i in range(0, len(bp) - 1, 2):
                    d.line((bp[i], bp[i + 1]), fill=(150, 160, 190, int(200 * sai)), width=max(1, int(5 * u)))
            brilho = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(brilho).line(pts, fill=prim + (int(255 * sai),), width=int(26 * u), joint="curve")
            cam.alpha_composite(brilho.filter(ImageFilter.GaussianBlur(14 * u)))
            d.line(pts, fill=prim + (int(255 * sai),), width=max(2, int(10 * u)), joint="curve")
            hx, hy = pts[-1]
            r = (18 + 4 * math.sin(t * 10)) * u
            d.ellipse((hx - r - 14 * u, hy - r - 14 * u, hx + r + 14 * u, hy + r + 14 * u), fill=prim + (int(60 * sai),))
            d.ellipse((hx - r, hy - r, hx + r, hy + r), fill=ctx.tema.c("texto") + (int(255 * sai),))
        img.alpha_composite(cam)
        a = limitar(t / 0.25) * sai
        topo = ctx.topo
        if self.p.get("titulo"):
            colar(img, ctx.texto(self.p["titulo"], "semibold", 46, cinza), W / 2, topo, 1, a)
        pref = self.p.get("prefixo", "")
        colar(img, ctx.texto(pref + formatar_numero(valor(idx_atual)), "black", 140, ctx.tema.c("primaria")), W / 2, topo + 130 * u, 1, a)
        for i, m in enumerate(marc):
            tm = self.momento(m.get("gatilho"), chaves[i + 1][0])
            if t >= tm:
                x, y = P(m["indice"], pts_y[m["indice"]])
                e, al = entrada(t, tm)
                dest = m.get("destaque", m is marc[-1])
                im = ctx.texto(m["rotulo"], "extrabold", 72 if dest else 52, ctx.tema.c("destaque" if dest else "texto"), 4)
                cx = min(max(x, im.width / 2 + 20 * u), W - im.width / 2 - 20 * u)
                cy = y - 80 * u if y - 80 * u > topo + 220 * u else y + 70 * u
                colar(img, im, cx, cy, e, al * sai)


@registrar("barras")
class Barras(Cena):
    """Comparação em barras horizontais que crescem uma a uma.

    params: titulo?, itens: [{rotulo, valor, texto_valor?, cor?, gatilho?}]
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        itens = self.p.get("itens", [])
        if not itens:
            return
        vmax = max(float(i["valor"]) for i in itens) or 1
        sai = self.saida(t)
        d = ImageDraw.Draw(img)
        topo = ctx.topo + 20 * u
        if self.p.get("titulo"):
            e, a = entrada(t, 0)
            colar(img, ctx.texto(self.p["titulo"], "black", 90, ctx.tema.c("texto")), W / 2, topo, e, a * sai)
        area_t, area_b = topo + 130 * u, ctx.limite_legenda
        passo = (area_b - area_t) / len(itens)
        alt = min(110 * u, passo * 0.45)
        x0, larg = W * 0.08, W * 0.84
        for k, it in enumerate(itens):
            t0 = self.momento(it.get("gatilho"), 0.4 + k * (self.dur * 0.6) / len(itens))
            g = suave((t - t0) / 0.8)
            y = area_t + passo * k + passo * 0.25
            rgb = _cor_item(it, ctx, ["primaria", "destaque", "secundaria"][k % 3])
            a = limitar((t - t0 + 0.2) / 0.2) * sai
            colar(img, ctx.texto(it["rotulo"], "bold", 48, ctx.tema.c("texto")), x0 + ctx.texto(it["rotulo"], "bold", 48, (0, 0, 0)).width / 2, y - 40 * u, 1, a)
            d.rounded_rectangle((x0, y, x0 + larg, y + alt), radius=alt / 2, fill=(30, 38, 64, int(255 * a)))
            w = larg * float(it["valor"]) / vmax * g
            if w > alt:
                d.rounded_rectangle((x0, y, x0 + w, y + alt), radius=alt / 2, fill=rgb + (int(255 * sai),))
            if g > 0:
                txt = it.get("texto_valor") or abreviar(float(it["valor"]) * g)
                im = ctx.texto(txt, "extrabold", 50, ctx.tema.c("texto"), 3)
                colar(img, im, max(x0 + im.width / 2 + 20 * u, x0 + w - im.width / 2 - 24 * u), y + alt / 2, 1, a)


@registrar("grade_proporcao")
class GradeProporcao(Cena):
    """Grade 10x10 que mostra proporções ("90 de cada 100...").

    params: titulo?, subtitulo?, grupos: [{rotulo, quantidade, cor?, gatilho?}]  (soma <= 100)
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        sai = self.saida(t)
        topo = ctx.topo + 10 * u
        horiz = ctx.layout == "horizontal"
        tam_tit = 120 if ctx.vertical else 90
        if self.p.get("titulo"):
            e, a = entrada(t, 0.1)
            colar(img, ctx.texto(self.p["titulo"], "black", tam_tit, ctx.tema.c("texto")), W / 2, topo, e, a * sai)
        if self.p.get("subtitulo"):
            colar(img, ctx.texto(self.p["subtitulo"], "semibold", 48 if ctx.vertical else 40, ctx.tema.c("texto_suave")),
                  W / 2, topo + tam_tit * 0.85 * u, 1, limitar((t - 0.5) / 0.3) * sai)
        n_grupos = len(self.p.get("grupos", []))
        gy0 = topo + (tam_tit * 0.85 + 110) * u
        legendas_embaixo = 0 if horiz else (50 + 64 * n_grupos) * u
        cel = min(84 * u, (ctx.limite_legenda - gy0 - legendas_embaixo) / 9.6)
        gx0 = (W * 0.32 if horiz else W / 2) - 4.5 * cel
        if not ctx.vertical:
            gx0 = W * 0.30 - 4.5 * cel
        d = ImageDraw.Draw(img)
        r0 = cel * 0.38
        ba = limitar(t / 0.4) * sai
        for i in range(100):
            cx, cy = gx0 + (i % 10) * cel, gy0 + (i // 10) * cel
            d.ellipse((cx - r0, cy - r0, cx + r0, cy + r0), outline=(45, 55, 90, int(255 * ba)), width=max(1, int(3 * u)))
        inicio = 0
        grupos = self.p.get("grupos", [])
        n_g = max(1, len(grupos))
        ly = gy0 + 9.4 * cel + 50 * u if not horiz else gy0 + 3 * cel
        for gi, g in enumerate(grupos):
            q = int(g["quantidade"])
            t0 = self.momento(g.get("gatilho"), 0.6 + gi * self.dur * 0.7 / n_g)
            janela = max(0.4, min(2.5, self.dur * 0.6 / n_g))
            rgb = _cor_item(g, ctx, ["secundaria", "destaque", "primaria"][gi % 3])
            for k in range(q):
                e, a = entrada(t, t0 + janela * k / max(1, q), 0.25)
                if a > 0:
                    i = inicio + k
                    cx, cy = gx0 + (i % 10) * cel, gy0 + (i // 10) * cel
                    r = r0 * 0.95 * e
                    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=rgb + (int(255 * a * sai),))
            if t >= t0:
                im = ctx.texto("●  " + g["rotulo"], "bold", 50 if ctx.vertical else 44, rgb)
                lx = W * 0.58 + im.width / 2 if horiz else W / 2
                colar(img, im, lx, ly + gi * (80 if horiz else 64) * u, 1, limitar((t - t0) / 0.2) * sai)
            inicio += q


@registrar("linha_do_tempo")
class LinhaDoTempo(Cena):
    """Linha do tempo vertical (9:16) ou horizontal (16:9) com eventos que aparecem.

    params: titulo?, eventos: [{marco (ex.: '1500'), texto, gatilho?}]
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        ev = self.p.get("eventos", [])
        if not ev:
            return
        sai = self.saida(t)
        d = ImageDraw.Draw(img)
        topo = ctx.topo + 20 * u
        if self.p.get("titulo"):
            e, a = entrada(t, 0)
            colar(img, ctx.texto(self.p["titulo"], "black", 90, ctx.tema.c("texto")), W / 2, topo, e, a * sai)
        n = len(ev)
        tempos = [self.momento(e_.get("gatilho"), 0.3 + k * self.dur * 0.75 / n) for k, e_ in enumerate(ev)]
        prog = 0.0
        for k, tk in enumerate(tempos):
            if t >= tk:
                prog = (k + suave((t - tk) / 0.6)) / n
        dest = ctx.tema.c("destaque")
        if ctx.vertical:
            x = W * 0.22
            y0, y1 = topo + 140 * u, ctx.limite_legenda
            d.line((x, y0, x, y1), fill=(45, 55, 90, int(255 * sai)), width=int(6 * u))
            d.line((x, y0, x, y0 + (y1 - y0) * prog), fill=dest + (int(255 * sai),), width=int(6 * u))
            for k, e_ in enumerate(ev):
                y = y0 + (y1 - y0) * (k + 0.5) / n
                es, a = entrada(t, tempos[k])
                r = 18 * u * es
                d.ellipse((x - r, y - r, x + r, y + r), fill=dest + (int(255 * a * sai),))
                if a > 0:
                    im = ctx.texto(str(e_.get("marco", "")), "black", 64, dest)
                    colar(img, im, x + 40 * u + im.width / 2, y - 36 * u, es, a * sai)
                    for j, li in enumerate(ctx.texto_quebrado(e_.get("texto", ""), "semibold", 44, ctx.tema.c("texto"), W * 0.68)):
                        colar(img, li, x + 40 * u + li.width / 2, y + 26 * u + j * 52 * u, 1, a * sai)
        else:
            y = H * 0.42
            x0, x1 = W * 0.08, W * 0.92
            d.line((x0, y, x1, y), fill=(45, 55, 90, int(255 * sai)), width=int(6 * u))
            d.line((x0, y, x0 + (x1 - x0) * prog, y), fill=dest + (int(255 * sai),), width=int(6 * u))
            for k, e_ in enumerate(ev):
                x = x0 + (x1 - x0) * (k + 0.5) / n
                es, a = entrada(t, tempos[k])
                r = 18 * u * es
                d.ellipse((x - r, y - r, x + r, y + r), fill=dest + (int(255 * a * sai),))
                if a > 0:
                    colar(img, ctx.texto(str(e_.get("marco", "")), "black", 64, dest), x, y - 80 * u, es, a * sai)
                    for j, li in enumerate(ctx.texto_quebrado(e_.get("texto", ""), "semibold", 36, ctx.tema.c("texto"), (x1 - x0) / n * 0.9)):
                        colar(img, li, x, y + 70 * u + j * 44 * u, 1, a * sai)


@registrar("ranking")
class Ranking(Cena):
    """Ranking revelado de baixo para cima (o 1º lugar por último).

    params: titulo?, itens: [{posicao, nome, valor?, gatilho?}]  (em qualquer ordem)
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        itens = sorted(self.p.get("itens", []), key=lambda i: int(i.get("posicao", 0)))
        if not itens:
            return
        sai = self.saida(t)
        topo = ctx.topo + 20 * u
        if self.p.get("titulo"):
            e, a = entrada(t, 0)
            for j, li in enumerate(ctx.texto_quebrado(self.p["titulo"], "black", 84, ctx.tema.c("texto"), W * 0.9)):
                colar(img, li, W / 2, topo + j * 95 * u, e, a * sai)
        n = len(itens)
        area_t = topo + 140 * u
        passo = min(150 * u, (ctx.limite_legenda - area_t) / n)
        y0 = (area_t + ctx.limite_legenda) / 2 - passo * (n - 1) / 2
        ordem_revelar = list(reversed(range(n)))
        d = ImageDraw.Draw(img)
        for ordem, k in enumerate(ordem_revelar):
            it = itens[k]
            t0 = self.momento(it.get("gatilho"), 0.4 + ordem * self.dur * 0.75 / n)
            x_off = (1 - suave((t - t0) / 0.45)) * W * 0.6
            a = limitar((t - t0) / 0.15) * sai
            if a <= 0:
                continue
            y = y0 + passo * k
            primeiro = int(it.get("posicao", 0)) == 1
            rgb = ctx.tema.c("destaque" if primeiro else "primaria")
            d.rounded_rectangle((W * 0.06 + x_off, y - passo * 0.4, W * 0.94 + x_off, y + passo * 0.4), radius=passo * 0.2,
                                fill=(25, 32, 58, int(230 * a)), outline=rgb + (int(255 * a),), width=max(1, int(3 * u)))
            colar(img, ctx.texto(f"{it.get('posicao')}º", "black", 70, rgb), W * 0.14 + x_off, y, 1, a)
            nome = ctx.texto(str(it.get("nome", "")), "bold", 54, ctx.tema.c("texto"))
            colar(img, nome, W * 0.22 + nome.width / 2 + x_off, y, 1, a)
            if it.get("valor"):
                v = ctx.texto(str(it["valor"]), "extrabold", 50, rgb)
                colar(img, v, W * 0.90 - v.width / 2 + x_off, y, 1, a)


@registrar("comparacao_tamanho")
class ComparacaoTamanho(Cena):
    """Dois ou mais objetos lado a lado em escala real (círculos ou barras verticais).

    params: titulo?, forma: circulo|coluna, itens: [{rotulo, valor, texto_valor?, cor?, gatilho?}]
    """

    def desenhar(self, img, t):
        ctx, W, H, u = self.ctx, self.ctx.largura, self.ctx.altura, self.ctx.u
        itens = self.p.get("itens", [])
        if not itens:
            return
        sai = self.saida(t)
        d = ImageDraw.Draw(img)
        topo = ctx.topo + 20 * u
        if self.p.get("titulo"):
            e, a = entrada(t, 0)
            for j, li in enumerate(ctx.texto_quebrado(self.p["titulo"], "black", 84, ctx.tema.c("texto"), W * 0.9)):
                colar(img, li, W / 2, topo + j * 95 * u, e, a * sai)
        vmax = max(float(i["valor"]) for i in itens) or 1
        n = len(itens)
        base_y = ctx.limite_legenda - 110 * u
        alt_max = base_y - (topo + 260 * u)
        larg_col = W * 0.8 / n
        for k, it in enumerate(itens):
            t0 = self.momento(it.get("gatilho"), 0.4 + k * self.dur * 0.6 / n)
            g = suave((t - t0) / 0.9)
            a = limitar((t - t0) / 0.15) * sai
            if a <= 0:
                continue
            cx = W * 0.1 + larg_col * (k + 0.5)
            rgb = _cor_item(it, ctx, ["secundaria", "destaque", "primaria"][k % 3])
            if self.p.get("forma", "circulo") == "circulo":
                r_max = min(larg_col * 0.48, alt_max / 2)
                r = r_max * math.sqrt(float(it["valor"]) / vmax) * g  # área proporcional
                d.ellipse((cx - r, base_y - 2 * r, cx + r, base_y), fill=rgb + (int(255 * a),))
                topo_obj = base_y - 2 * r
            else:
                h = alt_max * float(it["valor"]) / vmax * g
                d.rounded_rectangle((cx - larg_col * 0.32, base_y - h, cx + larg_col * 0.32, base_y), radius=12 * u, fill=rgb + (int(255 * a),))
                topo_obj = base_y - h
            colar(img, ctx.texto(it.get("texto_valor") or abreviar(float(it["valor"])), "extrabold", 52, ctx.tema.c("texto"), 3), cx, topo_obj - 45 * u, 1, a)
            for j, li in enumerate(ctx.texto_quebrado(it["rotulo"], "bold", 44, ctx.tema.c("texto"), larg_col * 0.95)):
                colar(img, li, cx, base_y + 50 * u + j * 52 * u, 1, a)


@registrar("midia")
class Midia(Cena):
    """Vídeo ou imagem (banco de mídia, biblioteca local ou IA) com movimento de câmera.

    O quadro da mídia é fornecido pelo motor (`self.quadro_midia`). Aqui só vão
    os elementos por cima: título opcional e escurecimento para a legenda ler bem.
    params: arquivo, movimento?: zoom_in|zoom_out|pan_esquerda|pan_direita|parado,
            titulo?, escurecer? (0-1)
    """

    def desenhar(self, img, t):
        ctx = self.ctx
        if self.p.get("titulo"):
            e, a = entrada(t, 0.15)
            for j, li in enumerate(ctx.texto_quebrado(str(self.p["titulo"]).upper(), "black", 110, ctx.tema.c("texto"), ctx.largura * 0.88)):
                colar(img, li, ctx.largura / 2, ctx.altura * 0.22 + j * 125 * ctx.u, e, a * self.saida(t))


def passos_eixo(vmax: float) -> list[float]:
    """Valores "redondos" para as linhas de grade (ex.: 100 mil, 200 mil, 300 mil)."""
    if vmax <= 0:
        return []
    bruto = vmax / 4.5
    mag = 10 ** math.floor(math.log10(bruto))
    passo = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= bruto), default=mag * 10)
    return [passo * k for k in range(1, int(vmax / passo) + 1)]


def criar(tipo: str, params: dict, ctx: Contexto, duracao: float, momentos: dict[str, float] | None = None) -> Cena:
    cls = REGISTRO.get(tipo)
    if cls is None:
        raise ValueError(f"Tipo de cena desconhecido: {tipo!r}. Tipos: {', '.join(sorted(REGISTRO))}")
    return cls(params, ctx, duracao, momentos)


def particulas(seed: int = 7, n: int = 45):
    rng = random.Random(seed)
    return [(rng.random(), rng.random(), rng.uniform(15, 45), rng.uniform(2, 5)) for _ in range(n)]
