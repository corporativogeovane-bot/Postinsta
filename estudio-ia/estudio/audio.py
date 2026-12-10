"""Trilha sonora: música gerada em código (sem direitos de terceiros), efeitos
sonoros e mixagem final com a narração.

A mixagem usa o FFmpeg: a música abaixa sozinha quando a narração fala
(sidechain) e o resultado é normalizado para cerca de -14 LUFS, o nível
usado por YouTube, Instagram e TikTok.
"""
from __future__ import annotations

import math
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48000

# progressões (graus em Hz da fundamental) por clima
CLIMAS = {
    "tensao": [[220, 261.63, 329.63], [174.61, 220, 261.63], [196, 261.63, 329.63], [196, 246.94, 293.66]],
    "epico": [[146.83, 220, 293.66], [116.54, 174.61, 233.08], [130.81, 196, 261.63], [110, 164.81, 220]],
    "inspirador": [[261.63, 329.63, 392], [196, 246.94, 293.66], [220, 261.63, 329.63], [174.61, 220, 261.63]],
    "misterio": [[220, 261.63, 311.13], [207.65, 246.94, 311.13], [174.61, 207.65, 261.63], [164.81, 207.65, 246.94]],
}


def _salvar_wav(caminho: Path, mono: np.ndarray):
    pcm = (np.clip(np.stack([mono, mono], 1), -1, 1) * 32767).astype(np.int16)
    with wave.open(str(caminho), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def gerar_musica(duracao: float, clima: str = "tensao", bpm: float = 100, batida_de: float = 0.0,
                 batida_ate: float | None = None, semente: int = 0) -> np.ndarray:
    """Pad de acordes + baixo + bumbo + chimbal, tudo sintetizado."""
    rng = np.random.default_rng(semente)
    n = int(duracao * SR)
    t = np.arange(n) / SR
    mus = np.zeros(n)
    acordes = CLIMAS.get(clima, CLIMAS["tensao"])
    if semente:
        desloc = int(rng.integers(0, len(acordes)))
        acordes = acordes[desloc:] + acordes[:desloc]
    beat = 60 / bpm
    compasso = beat * 4
    batida_ate = duracao if batida_ate is None else batida_ate
    for b in range(int(duracao / compasso) + 1):
        c = acordes[b % len(acordes)]
        a0, a1 = int(b * compasso * SR), min(n, int(((b + 1) * compasso + 0.3) * SR))
        if a0 >= n:
            break
        tt = t[a0:a1] - b * compasso
        env = np.minimum(1, tt / 0.4) * np.exp(-tt * 0.25)
        for f in c:
            mus[a0:a1] += 0.05 * env * (np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(2 * np.pi * f * 1.003 * tt)
                                        + 0.2 * np.sin(4 * np.pi * f * tt))
        raiz = c[0] / 4
        for k in range(4):
            bs = b * compasso + k * beat
            if not (batida_de <= bs < batida_ate):
                continue
            i0 = int(bs * SR)
            i1 = min(n, i0 + int(0.5 * SR))
            if i0 >= n:
                continue
            tb = t[i0:i1] - bs
            mus[i0:i1] += 0.18 * np.exp(-tb * 6) * np.sin(2 * np.pi * raiz * 2 * tb)
            if k in (0, 2):
                fk = 45 + 75 * np.exp(-tb * 30)
                mus[i0:i1] += 0.35 * np.exp(-tb * 12) * np.sin(2 * np.pi * np.cumsum(fk) / SR)
            hs = bs + beat / 2
            h0 = int(hs * SR)
            h1 = min(n, h0 + int(0.05 * SR))
            if h0 < n and h1 > h0:
                ruido = np.diff(rng.standard_normal(h1 - h0 + 1))
                mus[h0:h1] += 0.03 * ruido * np.exp(-(t[h0:h1] - hs) * 80)
    pico = np.abs(mus).max() or 1
    mus *= 0.5 / pico
    mus *= np.clip((duracao - t) / 0.8, 0, 1) * np.clip(t / 0.3, 0, 1)
    return mus


# ---------- efeitos ----------
def _whoosh(rng, d=0.5):
    m = int(d * SR)
    x = rng.standard_normal(m)
    y = np.zeros(m)
    s = 0.0
    for i in range(m):
        a = 0.02 + 0.3 * math.sin(math.pi * i / m)
        s += a * (x[i] - s)
        y[i] = s
    return 0.9 * y * np.sin(np.pi * np.arange(m) / m)


def _pop(f=900, d=0.07):
    tt = np.arange(int(d * SR)) / SR
    return 0.25 * np.sin(2 * np.pi * f * tt) * np.exp(-tt * 50)


def _impacto(rng):
    tt = np.arange(int(1.0 * SR)) / SR
    return 0.7 * np.sin(2 * np.pi * (40 + 40 * np.exp(-tt * 8)) * tt) * np.exp(-tt * 4) + 0.15 * rng.standard_normal(len(tt)) * np.exp(-tt * 20)


def _subida(rng, d=2.0):
    tt = np.arange(int(d * SR)) / SR
    return 0.12 * (tt / d) ** 2 * (rng.standard_normal(len(tt)) * 0.5 + np.sin(2 * np.pi * np.cumsum(200 + 600 * tt / d) / SR))


def _sino():
    tt = np.arange(int(1.6 * SR)) / SR
    return 0.18 * (np.sin(2 * np.pi * 880 * tt) + 0.6 * np.sin(2 * np.pi * 1318.5 * tt)) * np.exp(-tt * 3)


def gerar_efeitos(duracao: float, eventos: list[tuple[float, str]], semente: int = 1) -> np.ndarray:
    """eventos: [(segundo, tipo)] com tipo em whoosh|pop|impacto|subida|sino."""
    rng = np.random.default_rng(semente)
    n = int(duracao * SR)
    out = np.zeros(n)
    agudo = 700
    for t, tipo in sorted(eventos):
        if tipo == "whoosh":
            sig, t = _whoosh(rng), t - 0.35
        elif tipo == "pop":
            sig = _pop(agudo)
            agudo = 700 if agudo > 1300 else agudo + 120
        elif tipo == "impacto":
            sig = _impacto(rng)
        elif tipo == "subida":
            sig, t = _subida(rng), t - 2.0
        elif tipo == "sino":
            sig = _sino()
        else:
            continue
        i0 = max(0, int(t * SR))
        i1 = min(n, i0 + len(sig))
        if i0 < n:
            out[i0:i1] += sig[: i1 - i0]
    return out


def preparar_musica_arquivo(arquivo: Path, duracao: float, destino: Path) -> Path:
    """Usa uma música da biblioteca (com licença registrada): repete/corta e faz fade."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(arquivo), "-t", f"{duracao:.3f}",
                    "-af", f"afade=t=in:d=0.5,afade=t=out:st={max(0, duracao - 1.2):.3f}:d=1.2",
                    "-ar", str(SR), "-ac", "2", str(destino)], check=True)
    return destino


def mixar(destino: Path, duracao: float, narracao: Path | None, musica: Path | None, efeitos: Path | None,
          volume_musica: float = 0.35, lufs: float = -14.0) -> Path:
    """Mistura narração + música (com ducking) + efeitos e normaliza o volume final."""
    entradas, filtros, rotulos = [], [], []
    idx = 0
    if narracao:
        entradas += ["-i", str(narracao)]
        filtros.append(f"[{idx}:a]aresample={SR},aformat=channel_layouts=stereo,apad,atrim=0:{duracao:.3f},"
                       f"loudnorm=I=-16:TP=-2:LRA=11,asplit=2[voz][chave]")
        rotulos.append("[voz]")
        idx += 1
    if musica:
        entradas += ["-i", str(musica)]
        filtros.append(f"[{idx}:a]aresample={SR},aformat=channel_layouts=stereo,volume={volume_musica}[mus0]")
        if narracao:
            filtros.append("[mus0][chave]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[mus]")
        else:
            filtros.append("[mus0]anull[mus]")
        rotulos.append("[mus]")
        idx += 1
    elif narracao:
        filtros.append("[chave]anullsink")
    if efeitos:
        entradas += ["-i", str(efeitos)]
        filtros.append(f"[{idx}:a]aresample={SR},aformat=channel_layouts=stereo,volume=0.8[sfx]")
        rotulos.append("[sfx]")
        idx += 1
    if not rotulos:
        raise ValueError("Nada para mixar")
    filtros.append(f"{''.join(rotulos)}amix=inputs={len(rotulos)}:normalize=0:duration=longest,"
                   f"atrim=0:{duracao:.3f},loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample={SR}[saida]")
    cmd = ["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex", ";".join(filtros), "-map", "[saida]",
           "-ar", str(SR), "-ac", "2", str(destino)]
    subprocess.run(cmd, check=True)
    return destino


def salvar(caminho: Path, sinal: np.ndarray) -> Path:
    _salvar_wav(caminho, sinal)
    return caminho


def medir_volume(arquivo: Path) -> dict:
    """Mede loudness integrado (LUFS) e pico verdadeiro com o filtro ebur128."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(arquivo), "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    txt = r.stderr
    res = {}
    try:
        bloco = txt[txt.rindex("Summary:"):]
        for linha in bloco.splitlines():
            linha = linha.strip()
            if linha.startswith("I:"):
                res["lufs"] = float(linha.split()[1])
            elif linha.startswith("Peak:"):
                res["pico_db"] = float(linha.split()[1])
    except ValueError:
        pass
    return res
