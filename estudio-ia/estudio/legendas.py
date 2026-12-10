"""Tempo de cada palavra da narração e arquivos de legenda.

Ordem de preferência para saber quando cada palavra é falada:
1. tempos devolvidos pelo próprio TTS (quando o serviço informa);
2. transcrição local com faster-whisper (no seu PC, CPU), alinhada ao texto
   do roteiro para manter a ortografia correta;
3. estimativa pela duração das falas (detecção de silêncio do FFmpeg).
"""
from __future__ import annotations

import difflib
import re
import subprocess
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Palavra:
    texto: str
    inicio: float
    fim: float


def normalizar(p: str) -> str:
    p = unicodedata.normalize("NFKD", p.lower())
    p = "".join(c for c in p if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", p)


def palavras_do_texto(texto: str) -> list[str]:
    return [p for p in re.split(r"\s+", texto.strip()) if p]


def duracao_audio(arquivo: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(arquivo)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def trechos_de_fala(arquivo: Path, limiar_db: float = -35, silencio_min: float = 0.18) -> list[tuple[float, float]]:
    """Intervalos com fala, a partir do silencedetect do FFmpeg."""
    dur = duracao_audio(arquivo)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(arquivo), "-af",
                        f"silencedetect=noise={limiar_db}dB:d={silencio_min}", "-f", "null", "-"], capture_output=True, text=True)
    inicios = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    fins = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    silencios = list(zip(inicios, fins + [dur] * (len(inicios) - len(fins))))
    fala, cursor = [], 0.0
    for a, b in silencios:
        if a > cursor + 0.05:
            fala.append((cursor, a))
        cursor = b
    if dur > cursor + 0.05:
        fala.append((cursor, dur))
    return fala or [(0.0, dur)]


def alinhar_estimado(arquivo: Path, texto: str) -> list[Palavra]:
    """Distribui as palavras pelos trechos de fala, proporcional ao tamanho de cada palavra."""
    palavras = palavras_do_texto(texto)
    trechos = trechos_de_fala(arquivo)
    total_fala = sum(b - a for a, b in trechos)
    pesos = [len(normalizar(p)) + 2 for p in palavras]
    soma = sum(pesos) or 1

    def tempo(frac: float, comeco: bool) -> float:
        # uma palavra que começaria nos últimos 80 ms de um trecho começa, na verdade,
        # depois do silêncio; um fim pode ficar até o limite do trecho
        alvo = frac * total_fala
        for i, (a, b) in enumerate(trechos):
            dentro = alvo < (b - a) - 0.08 if comeco and i < len(trechos) - 1 else alvo <= (b - a) + 1e-9
            if dentro:
                return a + alvo
            alvo -= b - a
        return trechos[-1][1]

    res, acum = [], 0
    for p, w in zip(palavras, pesos):
        ini = tempo(acum / soma, True)
        acum += w
        res.append(Palavra(p, round(ini, 3), round(tempo(acum / soma, False), 3)))
    return res


def alinhar_whisper(arquivo: Path, texto: str, idioma: str = "pt", modelo: str = "small") -> list[Palavra]:
    """Transcreve com faster-whisper (CPU, int8) e casa com as palavras do roteiro."""
    from faster_whisper import WhisperModel  # importação tardia: dependência opcional

    m = WhisperModel(modelo, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(str(arquivo), language=idioma[:2], word_timestamps=True, vad_filter=False)
    ouvidas = [(w.word.strip(), w.start, w.end) for s in segs for w in (s.words or [])]
    return casar_com_roteiro(texto, ouvidas)


def casar_com_roteiro(texto: str, ouvidas: list[tuple[str, float, float]]) -> list[Palavra]:
    """Mantém o texto do roteiro e pega os tempos das palavras ouvidas que combinam."""
    roteiro = palavras_do_texto(texto)
    a = [normalizar(p) for p in roteiro]
    b = [normalizar(p[0]) for p in ouvidas]
    tempos: list[tuple[float, float] | None] = [None] * len(roteiro)
    for bloco in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(bloco.size):
            _, ini, fim = ouvidas[bloco.b + k]
            tempos[bloco.a + k] = (ini, fim)
    # interpola as que não casaram (números escritos de outro jeito, etc.)
    conhecidos = [i for i, x in enumerate(tempos) if x]
    if not conhecidos:
        raise ValueError("A transcrição não combinou com o roteiro")
    res = []
    for i, p in enumerate(roteiro):
        if tempos[i]:
            ini, fim = tempos[i]
        else:
            antes = max((j for j in conhecidos if j < i), default=None)
            depois = min((j for j in conhecidos if j > i), default=None)
            t0 = tempos[antes][1] if antes is not None else 0.0
            t1 = tempos[depois][0] if depois is not None else (tempos[antes][1] + 0.4 * (i - antes))
            ja = antes if antes is not None else -1
            jd = depois if depois is not None else len(roteiro)
            passo = (t1 - t0) / max(1, jd - ja - 1)
            ini = t0 + passo * (i - ja - 1)
            fim = ini + passo
        res.append(Palavra(p, round(ini, 3), round(fim, 3)))
    return res


def alinhar(arquivo: Path, texto: str, idioma: str = "pt", tempos_tts: list[dict] | None = None,
            usar_whisper: bool = True, modelo_whisper: str = "small") -> tuple[list[Palavra], str]:
    """Devolve (palavras, método usado)."""
    if tempos_tts:
        ouvidas = [(d["texto"], d["inicio"], d["fim"]) for d in tempos_tts]
        return casar_com_roteiro(texto, ouvidas), "tts"
    if usar_whisper:
        try:
            return alinhar_whisper(arquivo, texto, idioma, modelo_whisper), "whisper"
        except Exception:  # sem faster-whisper ou sem modelo baixado
            pass
    return alinhar_estimado(arquivo, texto), "estimado"


# ---------- grupos de legenda e SRT ----------
def agrupar(palavras: list[Palavra], max_palavras: int = 3) -> list[list[Palavra]]:
    grupos, atual = [], []
    for p in palavras:
        atual.append(p)
        if len(atual) >= max_palavras or p.texto[-1:] in ".,:;?!…":
            grupos.append(atual)
            atual = []
    if atual:
        grupos.append(atual)
    return grupos


def _ts(x: float) -> str:
    ms = int(round(x * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def escrever_srt(palavras: list[Palavra], destino: Path, max_palavras: int = 6) -> Path:
    linhas = []
    for i, g in enumerate(agrupar(palavras, max_palavras), 1):
        linhas.append(f"{i}\n{_ts(g[0].inicio)} --> {_ts(g[-1].fim)}\n{' '.join(p.texto for p in g)}\n")
    destino.write_text("\n".join(linhas), encoding="utf-8")
    return destino


def para_json(palavras: list[Palavra]) -> list[dict]:
    return [asdict(p) for p in palavras]
