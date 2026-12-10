"""Montador: transforma roteiro + narração + mídias em um MP4.

Entrada principal é um "plano" (dict) com as cenas, já com a narração de cada
uma. A duração de cada cena vem do tempo real da fala (palavras alinhadas),
então imagem, legenda e voz ficam sincronizadas.
"""
from __future__ import annotations

import json
import math
import random
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw

from . import audio as audio_mod
from .cenas import tipos
from .cenas.base import FORMATOS, Contexto, Tema, colar, entrada, limitar
from .cenas.fonte_midia import FonteMidia, escurecer
from .legendas import Palavra, agrupar, normalizar, palavras_do_texto

TRANSICOES = ("flash", "zoom", "corte_seco", "deslize")


@dataclass
class CenaPlanejada:
    indice: int
    tipo: str
    params: dict
    inicio: float
    fim: float
    palavras: list[Palavra] = field(default_factory=list)
    transicao: str = "flash"

    @property
    def dur(self) -> float:
        return self.fim - self.inicio


def dividir_por_cena(cenas: list[dict], palavras: list[Palavra], duracao_total: float) -> list[CenaPlanejada]:
    """Cada cena começa quando sua primeira palavra é falada (a primeira começa em 0)."""
    planejadas, cursor = [], 0
    for i, c in enumerate(cenas):
        n = len(palavras_do_texto(c.get("narracao", "")))
        ws = palavras[cursor:cursor + n]
        cursor += n
        planejadas.append(CenaPlanejada(i, c["visual"]["tipo"], dict(c["visual"]), 0.0, 0.0, ws))
    for i, cp in enumerate(planejadas):
        if i == 0:
            cp.inicio = 0.0
        else:
            ant = planejadas[i - 1]
            ini = cp.palavras[0].inicio if cp.palavras else ant.inicio + 1.0
            # corta um pouco antes da palavra, no meio da pausa
            fim_ant = ant.palavras[-1].fim if ant.palavras else ini
            cp.inicio = max(ant.inicio + 0.5, (fim_ant + ini) / 2 if ini - fim_ant < 0.6 else ini - 0.15)
        if i > 0:
            planejadas[i - 1].fim = cp.inicio
    if planejadas:
        ult = planejadas[-1]
        ult.fim = max(duracao_total, (ult.palavras[-1].fim + 0.8) if ult.palavras else duracao_total)
    return planejadas


def momentos_da_cena(cp: CenaPlanejada) -> dict[str, float]:
    """Mapeia cada gatilho (palavra ou expressão) ao segundo, relativo ao início da cena."""
    gatilhos = set()

    def coletar(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.startswith("gatilho") and isinstance(v, str) and v.strip():
                    gatilhos.add(v)
                else:
                    coletar(v)
        elif isinstance(o, list):
            for v in o:
                coletar(v)

    coletar(cp.params)
    norm = [normalizar(p.texto) for p in cp.palavras]
    res = {}
    for g in gatilhos:
        alvo = [normalizar(x) for x in g.split() if normalizar(x)]
        if not alvo:
            continue
        for i in range(len(norm) - len(alvo) + 1):
            if norm[i:i + len(alvo)] == alvo:
                res[g] = max(0.0, cp.palavras[i].inicio - cp.inicio)
                break
    return res


class Fundo:
    def __init__(self, ctx: Contexto, fps: int):
        W, H = ctx.largura, ctx.altura
        t1, t2 = np.array(ctx.tema.c("fundo_topo")), np.array(ctx.tema.c("fundo_base"))
        yy = np.linspace(0, 1, H)[:, None, None]
        g = (t1 * (1 - yy) + t2 * yy) * np.ones((1, W, 1))
        Y, X = np.mgrid[0:H, 0:W]
        brilho = np.exp(-(((X - W / 2) / (0.65 * W)) ** 2 + ((Y - H * 0.42) / (0.42 * H)) ** 2))
        g = g + brilho[..., None] * np.array([10, 18, 40])
        passo = int(120 * ctx.u)
        g[(X % passo == 0) | (Y % passo == 0)] += 7
        vin = 1 - 0.45 * (((X - W / 2) / (W * 0.8)) ** 2 + ((Y - H / 2) / (H * 0.8)) ** 2)
        g *= np.clip(vin, 0.5, 1)[..., None]
        self.img = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8)).convert("RGBA")
        self.parts = tipos.particulas()
        self.ctx = ctx

    def quadro(self, t: float) -> Image.Image:
        im = self.img.copy()
        d = ImageDraw.Draw(im)
        W, H, u = self.ctx.largura, self.ctx.altura, self.ctx.u
        for x, y, vel, r in self.parts:
            py = (y * H - vel * u * t) % H
            px = x * W + 12 * u * math.sin(t * 0.7 + y * 10)
            rr = r * u
            d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(60, 80, 130, 90))
        return im


class Legenda:
    """Legenda palavra por palavra, com a palavra falada em destaque."""

    def __init__(self, ctx: Contexto, palavras: list[Palavra], estilo: dict | None = None):
        self.ctx = ctx
        self.estilo = estilo or {}
        self.grupos = agrupar(palavras, int(self.estilo.get("palavras_por_vez", 3)))

    def desenhar(self, img: Image.Image, t: float):
        ctx = self.ctx
        tam = float(self.estilo.get("tamanho", 84 if ctx.vertical else 70))
        y = ctx.altura * float(self.estilo.get("posicao", ctx.posicao_legenda))
        for gi, g in enumerate(self.grupos):
            ini = g[0].inicio
            fim = min(self.grupos[gi + 1][0].inicio if gi + 1 < len(self.grupos) else g[-1].fim + 0.4, g[-1].fim + 0.5)
            if not (ini <= t < fim):
                continue
            esc_g = 0.9 + 0.1 * entrada(t, ini, 0.12)[0]
            ims = []
            for k, p in enumerate(g):
                prox = g[k + 1].inicio if k + 1 < len(g) else fim
                ativo = p.inicio <= t < prox
                txt = p.texto.strip(".,:;!…") if not p.texto.endswith("?") else p.texto
                rgb = ctx.tema.c("destaque") if ativo else ctx.tema.c("texto")
                ims.append((ctx.texto(txt.upper(), "extrabold", tam, rgb, 7), ativo))
            esp = 22 * ctx.u
            total = sum(i.width for i, _ in ims) + esp * (len(ims) - 1)
            if total * esc_g > ctx.largura * 0.94:
                esc_g *= ctx.largura * 0.94 / (total * esc_g)
            x = ctx.largura / 2 - total * esc_g / 2
            for im, ativo in ims:
                colar(img, im, x + im.width * esc_g / 2, y, esc_g * (1.1 if ativo else 1.0))
                x += (im.width + esp) * esc_g
            return


def codificador_disponivel(preferido: str) -> str:
    """Usa o codificador de hardware (ex.: h264_amf na AMD) se o FFmpeg tiver; senão libx264."""
    if preferido in ("", "libx264", None):
        return "libx264"
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10)
        if preferido in r.stdout:
            return preferido
    except Exception:
        pass
    return "libx264"


def _args_codificador(cod: str) -> list[str]:
    if cod == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
    if cod == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21"]
    if cod == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", "21"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "19"]


class Montador:
    def __init__(self, plano: dict, pasta: Path, formato: str = "9:16", fps: int = 30, tema: Tema | None = None,
                 codificador: str = "libx264", progresso: Callable[[float, str], None] | None = None,
                 cancelado: Callable[[], bool] | None = None, semente: int = 0, escala: float = 1.0):
        self.plano = plano
        self.pasta = Path(pasta)
        fw, fh = FORMATOS[formato]
        self.W, self.H = int(fw * escala) // 2 * 2, int(fh * escala) // 2 * 2
        self.fps = fps
        self.ctx = Contexto(self.W, self.H, tema or Tema())
        self.cod = codificador_disponivel(codificador)
        self.progresso = progresso or (lambda p, m: None)
        self.cancelado = cancelado or (lambda: False)
        self.rng = random.Random(semente)

    # ---------------- planejamento ----------------
    def planejar(self, palavras: list[Palavra], duracao: float) -> list[CenaPlanejada]:
        cps = dividir_por_cena(self.plano["cenas"], palavras, duracao)
        anterior = None
        for cp in cps[1:]:
            pedida = cp.params.get("transicao")
            if pedida in TRANSICOES:
                cp.transicao = pedida
            else:
                opcoes = [t for t in TRANSICOES if t != anterior]
                cp.transicao = self.rng.choice(opcoes)
            anterior = cp.transicao
        return cps

    def eventos_sonoros(self, cps: list[CenaPlanejada]) -> list[tuple[float, str]]:
        ev = []
        for cp in cps[1:]:
            ev.append((cp.inicio, "whoosh" if cp.transicao in ("deslize", "zoom") else "pop" if cp.transicao == "corte_seco" else "whoosh"))
        for cp in cps:
            for g, tm in momentos_da_cena(cp).items():
                ev.append((cp.inicio + tm, "pop"))
            if cp.params.get("impacto"):
                ev.append((cp.inicio + float(cp.params.get("impacto_em", 0.2)), "impacto"))
        if cps:
            ev.append((cps[-1].inicio + 0.1, "sino"))
        return ev

    # ---------------- renderização ----------------
    def renderizar(self, palavras: list[Palavra], duracao: float, audio_final: Path, saida: Path,
                   inicio: float = 0.0, fim: float | None = None) -> Path:
        """Gera o MP4. `inicio`/`fim` permitem renderizar só um trecho."""
        cps = self.planejar(palavras, duracao)
        fim = duracao if fim is None else min(fim, duracao)
        W_out, H_out = self.W, self.H
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W_out}x{H_out}",
               "-r", str(self.fps), "-i", "-", "-ss", f"{inicio:.3f}", "-t", f"{fim - inicio:.3f}", "-i", str(audio_final),
               *_args_codificador(self.cod), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", "-shortest", str(saida)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        fundo = Fundo(self.ctx, self.fps)
        legenda = Legenda(self.ctx, palavras, self.plano.get("estilo_legenda"))
        objetos: dict[int, tipos.Cena] = {}
        fontes: dict[int, FonteMidia] = {}
        n_quadros = int(round((fim - inicio) * self.fps))
        try:
            for q in range(n_quadros):
                if self.cancelado():
                    raise InterruptedError("Renderização cancelada")
                t = inicio + q / self.fps
                cp = next((c for c in cps if c.inicio <= t < c.fim), cps[-1])
                if cp.indice not in objetos:
                    objetos[cp.indice] = tipos.criar(cp.tipo, cp.params, self.ctx, cp.dur, momentos_da_cena(cp))
                    for k in list(fontes):  # libera mídias de cenas que já passaram
                        if k < cp.indice:
                            fontes.pop(k).fechar()
                    if cp.tipo == "midia":
                        fontes[cp.indice] = FonteMidia(self.pasta / cp.params["arquivo"] if not Path(cp.params["arquivo"]).is_absolute()
                                                       else cp.params["arquivo"], self.W, self.H, self.fps, cp.dur,
                                                       cp.params.get("movimento", "zoom_in"))
                        if t > cp.inicio:  # prévia começando no meio da cena: avança o vídeo
                            for _ in range(int((t - cp.inicio) * self.fps)):
                                fontes[cp.indice].quadro(0)
                img = self._quadro(t, cp, cps, objetos[cp.indice], fontes.get(cp.indice), fundo, legenda)
                proc.stdin.write(img.tobytes())
                if q % 15 == 0:
                    self.progresso(q / max(1, n_quadros), f"Renderizando quadro {q}/{n_quadros}")
            proc.stdin.close()
            err = proc.stderr.read().decode(errors="replace")
            if proc.wait() != 0:
                if self.cod != "libx264":  # codificador de hardware falhou: tenta de novo na CPU
                    self.cod = "libx264"
                    return self.renderizar(palavras, duracao, audio_final, saida, inicio, fim)
                raise RuntimeError(f"FFmpeg falhou: {err[-800:]}")
        finally:
            for f in fontes.values():
                f.fechar()
            if proc.poll() is None:
                proc.kill()
        self.progresso(1.0, "Renderização concluída")
        return saida

    def _quadro(self, t, cp: CenaPlanejada, cps, cena: tipos.Cena, fonte: FonteMidia | None, fundo: Fundo, legenda: Legenda):
        tl = t - cp.inicio
        if fonte is not None:
            base = escurecer(fonte.quadro(tl), float(cp.params.get("escurecer", 0.35))).convert("RGBA")
        else:
            base = fundo.quadro(t)
        cena.desenhar(base, tl)
        # câmera: deriva lenta + "punch-in" no começo da cena
        esc = 1 + 0.035 * limitar(tl / max(0.1, cp.dur))
        if cp.indice > 0 and cp.transicao == "zoom" and tl < 0.6:
            esc *= 1 + 0.10 * math.exp(-tl * 9)
        if cp.indice > 0 and cp.transicao == "flash" and tl < 0.6:
            esc *= 1 + 0.06 * math.exp(-tl * 9)
        if esc > 1.001 and fonte is None:
            cw, ch = self.W / esc, self.H / esc
            x, y = (self.W - cw) / 2, (self.H - ch) / 2
            base = base.resize((self.W, self.H), Image.BILINEAR, box=(x, y, x + cw, y + ch))
        if cp.indice > 0 and cp.transicao == "deslize" and tl < 0.25:
            desloc = int(self.W * (1 - (tl / 0.25)) ** 3)
            novo = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 255))
            novo.alpha_composite(base, (desloc, 0))
            base = novo
        if cena.legenda and self.plano.get("legendas", True):
            legenda.desenhar(base, t)
        d = ImageDraw.Draw(base)
        dur_total = cps[-1].fim
        d.rectangle((0, 0, int(self.W * t / dur_total), int(10 * self.ctx.u)), fill=self.ctx.tema.c("destaque"))
        if self.ctx.tema.nome_canal:
            d.text((50 * self.ctx.u, 40 * self.ctx.u), "●  " + self.ctx.tema.nome_canal, font=self.ctx.fonte("bold", 30), fill=(200, 210, 235))
        if cp.indice > 0 and cp.transicao == "flash" and tl < 0.14:
            base = Image.blend(base, Image.new("RGBA", (self.W, self.H), (255, 255, 255, 255)), 0.5 * (1 - tl / 0.14))
        if t > dur_total - 0.4:
            base = Image.blend(base, Image.new("RGBA", (self.W, self.H), (0, 0, 0, 255)), limitar((t - (dur_total - 0.4)) / 0.4))
        return base.convert("RGB")


def montar(plano: dict, pasta: Path, narracao: Path | None, palavras: list[Palavra], duracao: float,
           formato: str = "9:16", tema: Tema | None = None, musica: Path | None = None, clima: str = "tensao",
           codificador: str = "libx264", progresso=None, cancelado=None, previa: bool = False, semente: int = 0) -> dict:
    """Fluxo completo de montagem. Devolve caminhos gerados e o plano de cenas usado."""
    pasta = Path(pasta)
    trab = pasta / "trabalho"
    trab.mkdir(parents=True, exist_ok=True)
    escala = 0.5 if previa else 1.0
    m = Montador(plano, pasta, formato, tema=tema, codificador=codificador, progresso=progresso, cancelado=cancelado,
                 semente=semente, escala=escala)
    cps = m.planejar(palavras, duracao)
    dur = cps[-1].fim
    cortes = [c.inicio for c in cps[1:]]
    if musica:
        mus = audio_mod.preparar_musica_arquivo(musica, dur, trab / "musica.wav")
    else:
        mus = audio_mod.salvar(trab / "musica.wav", audio_mod.gerar_musica(dur, clima, batida_de=cortes[0] if cortes else 0,
                                                                            batida_ate=cortes[-1] if cortes else None, semente=semente))
    sfx = audio_mod.salvar(trab / "efeitos.wav", audio_mod.gerar_efeitos(dur, m.eventos_sonoros(cps), semente + 1))
    final_audio = audio_mod.mixar(trab / "audio_final.wav", dur, narracao, mus, sfx)
    nome = "previa.mp4" if previa else "video_final.mp4"
    video = m.renderizar(palavras, dur, final_audio, pasta / nome)
    (trab / "plano_cenas.json").write_text(json.dumps(
        [dict(indice=c.indice, tipo=c.tipo, inicio=round(c.inicio, 3), fim=round(c.fim, 3), transicao=c.transicao) for c in cps],
        ensure_ascii=False, indent=2), encoding="utf-8")
    return {"video": video, "audio": final_audio, "cenas": cps, "duracao": dur, "codificador": m.cod}
